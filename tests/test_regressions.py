"""
Security and runtime regression tests for Jarvis.

All side-effecting subsystems (keyboard, mouse, screenshots, lock, subprocesses,
web browser, microphone, speaker, camera, network) are mocked. Nothing here can
lock the machine, type keys, take photos, open apps, or make API calls.
"""

import base64
import importlib
import os
import subprocess
import threading
import time
from datetime import datetime

import numpy as np
import pytest

from jarvis import actions as actions_module
from jarvis.actions import Actions
from jarvis import voice as voice_module
from jarvis.voice import VoiceEngine
from jarvis import vision as vision_module
from jarvis.vision import Camera
from jarvis import llm as llm_module
from jarvis.llm import LLM
from jarvis.agent import Agent
from jarvis import config as config_module


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_agent(monkeypatch):
    monkeypatch.setattr(config_module, "OPENROUTER_API_KEY", "", raising=False)
    monkeypatch.setattr(config_module, "SILENCE_THRESHOLD", 500, raising=False)
    agent = Agent()
    calls = {
        "ask": [], "speak": [], "lock": [], "screenshot": 0, "capture": 0,
        "app": [], "url": [], "type": [], "keys": [], "beep": 0,
    }
    monkeypatch.setattr(agent.llm, "ask", lambda prompt, *a, **k: calls["ask"].append(prompt) or "LLM reply")
    monkeypatch.setattr(agent.voice, "speak", lambda t: calls["speak"].append(t))
    monkeypatch.setattr(agent.voice, "beep", lambda: calls.__setitem__("beep", calls["beep"] + 1))
    monkeypatch.setattr(agent.actions, "lock", lambda: calls["lock"].append(1) or "PC locked")
    monkeypatch.setattr(agent.actions, "screenshot", lambda: calls.__setitem__("screenshot", calls["screenshot"] + 1) or "Screenshot saved")
    monkeypatch.setattr(agent.actions, "app", lambda name: calls["app"].append(name) or f"Opened {name}")
    monkeypatch.setattr(agent.actions, "url", lambda u: calls["url"].append(u) or f"Opened {u}")
    monkeypatch.setattr(agent.actions, "type_text", lambda t: calls["type"].append(t) or f"Typed: {t[:30]}")
    monkeypatch.setattr(agent.actions, "keys", lambda c: calls["keys"].append(c) or f"Pressed {c}")
    monkeypatch.setattr(agent.camera, "capture", lambda: calls.__setitem__("capture", calls["capture"] + 1) or "C:/fake/cam.jpg")
    return agent, calls


# ---------------------------------------------------------------------------
# 1. Actions: command injection, allowlists, safe process launching
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_url", [
    "https://example.com & calc.exe",
    "https://example.com&shutdown /s /t 0",
    "https://example.com | whoami",
    "https://example.com; calc",
    "file:///C:/Windows/System32/cmd.exe",
    "javascript:alert(1)",
    "cmd.exe /c calc",
])
def test_url_rejects_shell_and_scheme_injection(bad_url, side_effects):
    actions = Actions()
    with pytest.raises(ValueError):
        actions.url(bad_url)
    assert side_effects["popen"] == []
    assert side_effects["run"] == []
    assert side_effects["browser"] == []


def test_url_opens_safe_http_urls_via_webbrowser(side_effects):
    actions = Actions()
    actions.url("https://www.youtube.com/watch?v=abc")
    assert side_effects["browser"] == ["https://www.youtube.com/watch?v=abc"]
    assert side_effects["popen"] == []

    # Bare domain convenience
    side_effects["browser"].clear()
    actions.url("example.com")
    assert side_effects["browser"] == ["https://example.com"]
    assert side_effects["popen"] == []


@pytest.mark.parametrize("bad_app", [
    "notepad & calc",
    "notepad.exe && shutdown /s",
    "notepad | whoami",
    "..\\evil.exe",
    "C:\\Windows\\System32\\cmd.exe",
    "powershell",
    "powershell.exe",
    "cmd",
    "cmd.exe",
    "notepad /p C:\\secret.txt",
])
def test_app_rejects_shell_injection_shells_and_paths(bad_app, side_effects):
    actions = Actions()
    with pytest.raises(ValueError):
        actions.app(bad_app)
    assert side_effects["popen"] == []
    assert side_effects["run"] == []


@pytest.mark.parametrize("alias,expected", [
    ("notepad", "notepad"),
    ("calculator", "calc"),
    ("calc", "calc"),
    ("paint", "mspaint"),
    ("mspaint", "mspaint"),
])
def test_app_allowlisted_apps_launch_without_shell(alias, expected, side_effects):
    actions = Actions()
    actions.app(alias)
    assert len(side_effects["popen"]) == 1
    args, kwargs = side_effects["popen"][0]
    cmd = args[0]
    assert isinstance(cmd, list), f"Expected list argv, got {type(cmd)}"
    assert kwargs.get("shell", False) is False
    exe = cmd[0].lower().replace(".exe", "")
    assert exe == expected


def test_lock_does_not_use_shell(side_effects):
    actions = Actions()
    actions.lock()
    assert len(side_effects["run"]) == 1
    args, kwargs = side_effects["run"][0]
    assert isinstance(args[0], list)
    assert kwargs.get("shell", False) is False


def test_keys_strips_whitespace_and_validates_tokens(fakes):
    actions = Actions()
    actions.keys("ctrl + c")
    assert fakes["pyautogui"].hotkey_calls == [("ctrl", "c")]

    for bad in ("", "   ", "ctrl +", "+c", "a+b+c+d+e"):
        fakes["pyautogui"].reset()
        with pytest.raises(ValueError):
            actions.keys(bad)
        assert fakes["pyautogui"].hotkey_calls == []


def test_screenshot_and_camera_filenames_do_not_collide(monkeypatch, fakes):
    class FrozenDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 1, 12, 0, 0)

    monkeypatch.setattr(actions_module, "datetime", FrozenDatetime)
    actions = Actions()
    msg1 = actions.screenshot()
    msg2 = actions.screenshot()
    shots = fakes["pyautogui"].screenshot_calls
    assert len(shots) == 2
    assert shots[0] != shots[1], "Two screenshots in the same second overwrote each other"
    assert str(shots[0]) in msg1 or Path_name(shots[0]) in msg1


def Path_name(p):
    import os
    return os.path.basename(str(p))


def test_camera_releases_on_open_failure_and_checks_imwrite(monkeypatch, side_effects):
    class FakeCapture:
        def __init__(self, index, is_open=True, read_ok=True):
            self._is_open = is_open
            self._read_ok = read_ok
            self.released = False
            FakeCapture.last = self

        def isOpened(self):
            return self._is_open

        def read(self):
            return (self._read_ok, np.zeros((10, 10, 3), dtype=np.uint8))

        def release(self):
            self.released = True

    # Case 1: camera fails to open -> must still release handle.
    monkeypatch.setattr(vision_module.cv2, "VideoCapture", lambda idx: FakeCapture(idx, is_open=False))
    cam = Camera(0)
    assert cam.capture() is None
    assert FakeCapture.last.released is True, "VideoCapture leaked when isOpened() was False"

    # Case 2: cv2.imwrite fails -> must not claim a saved file path.
    monkeypatch.setattr(vision_module.cv2, "VideoCapture", lambda idx: FakeCapture(idx, is_open=True))
    monkeypatch.setattr(vision_module.cv2, "imwrite", lambda path, frame: False)
    assert cam.capture() is None
    assert FakeCapture.last.released is True

    # Case 3: same-second filenames unique.
    class FrozenDatetime:
        @staticmethod
        def now():
            return datetime(2026, 5, 1, 12, 0, 0)

    monkeypatch.setattr(vision_module, "datetime", FrozenDatetime)
    monkeypatch.setattr(vision_module.cv2, "imwrite", lambda path, frame: True)
    p1 = cam.capture()
    p2 = cam.capture()
    assert p1 and p2 and p1 != p2


# ---------------------------------------------------------------------------
# 2. Voice: PowerShell / cmd.exe injection, recognition error safety
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spoken", [
    "Hello world",
    "I'm Jarvis, how's it going?",
    'Breakout "; & Start-Process calc.exe & "',
    "$(Get-Process) ; Start-Process notepad; 'quoted'",
    "Line one\nLine two",
])
def test_speak_is_not_vulnerable_to_cmd_or_powershell_injection(spoken, monkeypatch):
    captured = []

    def fake_run(*args, **kwargs):
        captured.append((args, kwargs))
        return subprocess.CompletedProcess(args[0] if args else None, 0, stdout="", stderr="")

    monkeypatch.setattr(voice_module.subprocess, "run", fake_run)
    engine = VoiceEngine(mic_index=0, silence_threshold=500)
    engine.speak(spoken)

    assert len(captured) == 1
    args, kwargs = captured[0]
    argv = args[0]
    assert kwargs.get("shell", False) is False, "speak() must never use shell=True (cmd.exe parses quotes)"
    assert isinstance(argv, list)
    assert kwargs.get("timeout") is not None, "speak() should have a timeout so TTS cannot hang forever"

    # Decode PowerShell payload to verify text is passed as a literal single-quoted string.
    if "-EncodedCommand" in argv:
        enc = argv[argv.index("-EncodedCommand") + 1]
        script = base64.b64decode(enc).decode("utf-16-le")
    else:
        script = argv[argv.index("-Command") + 1]

    expected_literal = spoken.replace("'", "''")
    assert f"$s.Speak('{expected_literal}')" in script


# ---------------------------------------------------------------------------
# 3. Config: resilient int parsing, non-empty wake word, mode normalization
# ---------------------------------------------------------------------------

@pytest.fixture()
def reload_config(monkeypatch):
    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)

    def _reload(**env):
        for k in ("MIC_INDEX", "CAMERA_INDEX", "SILENCE_THRESHOLD", "WAKE_WORD", "MODE"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return importlib.reload(config_module)

    yield _reload
    # Pop test vars before monkeypatch teardown so reload sees clean environment.
    for k in ("MIC_INDEX", "CAMERA_INDEX", "SILENCE_THRESHOLD", "WAKE_WORD", "MODE"):
        os.environ.pop(k, None)
    importlib.reload(config_module)


def test_config_handles_invalid_numbers(reload_config):
    cfg = reload_config(MIC_INDEX="abc", CAMERA_INDEX="", SILENCE_THRESHOLD="nope")
    assert cfg.MIC_INDEX == 0
    assert cfg.CAMERA_INDEX == 0
    assert cfg.SILENCE_THRESHOLD == 500

    cfg = reload_config(SILENCE_THRESHOLD="-100")
    assert cfg.SILENCE_THRESHOLD >= 0


def test_config_empty_wake_word_falls_back_and_mode_normalized(reload_config):
    cfg = reload_config(WAKE_WORD="   ", MODE="WAKE")
    assert cfg.WAKE_WORD == "jarvis"
    assert cfg.MODE == "wake"

    cfg = reload_config(WAKE_WORD="Computer", MODE="invalid")
    assert cfg.WAKE_WORD == "computer"
    assert cfg.MODE == "ptt"


# ---------------------------------------------------------------------------
# 4. LLM: non-JSON errors, string error payloads, None/empty content, API key check
# ---------------------------------------------------------------------------

class _FakeResp:
    def __init__(self, status_code=200, data=None, raise_json=False):
        self.status_code = status_code
        self._data = data
        self._raise_json = raise_json

    def json(self):
        if self._raise_json:
            raise ValueError("No JSON found in response")
        return self._data


def test_llm_non_json_response_reports_status_code(monkeypatch):
    monkeypatch.setattr(llm_module.requests, "post", lambda *a, **k: _FakeResp(502, raise_json=True))
    out = LLM("sk-test-key").ask("hi")
    assert isinstance(out, str)
    assert "502" in out


def test_llm_error_field_string_or_dict(monkeypatch):
    monkeypatch.setattr(llm_module.requests, "post", lambda *a, **k: _FakeResp(401, {"error": "Invalid API key"}))
    out = LLM("sk-bad").ask("hi")
    assert "Invalid API key" in out

    monkeypatch.setattr(llm_module.requests, "post", lambda *a, **k: _FakeResp(500, {"error": {"message": "Provider exploded"}}))
    out = LLM("sk-key").ask("hi")
    assert "Provider exploded" in out


@pytest.mark.parametrize("bad_payload", [
    {"choices": [{"message": {"role": "assistant", "content": None}}]},
    {"choices": []},
    {},
])
def test_llm_bad_content_does_not_poison_history(bad_payload, monkeypatch):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        if len(calls) == 1:
            return _FakeResp(200, bad_payload)
        return _FakeResp(200, {"choices": [{"message": {"content": "Real answer"}}]})

    monkeypatch.setattr(llm_module.requests, "post", fake_post)
    llm = LLM("sk-test")
    first = llm.ask("first")
    assert isinstance(first, str) and first, f"Expected non-empty error string, got {first!r}"
    assert llm.history == [], f"History polluted by invalid reply: {llm.history}"

    second = llm.ask("second")
    assert second == "Real answer"
    # Every message sent to the API must have non-None string content.
    for payload in calls:
        for m in payload["messages"]:
            assert isinstance(m.get("content"), str) and m["content"]


def test_llm_missing_or_placeholder_api_key_skips_network(monkeypatch):
    posts = []
    monkeypatch.setattr(llm_module.requests, "post", lambda *a, **k: posts.append((a, k)))
    for bad_key in (None, "", "   ", "your_key_here"):
        llm = LLM(bad_key)
        out = llm.ask("hello")
        assert isinstance(out, str) and "API key" in out
    assert posts == [], "Network call made despite missing API key"


def test_llm_history_bounded(monkeypatch):
    monkeypatch.setattr(
        llm_module.requests, "post",
        lambda *a, **k: _FakeResp(200, {"choices": [{"message": {"content": "ok"}}]})
    )
    llm = LLM("sk-test")
    for i in range(25):
        llm.ask(f"msg {i}")
    assert len(llm.history) <= 20


# ---------------------------------------------------------------------------
# 5. Agent: substring false positives, missing commands, fallback, timers, hotkey
# ---------------------------------------------------------------------------

def test_clock_does_not_lock_pc(monkeypatch):
    agent, calls = make_agent(monkeypatch)
    agent.process("what time does the clock chime")
    assert calls["lock"] == [], "'clock' triggered PC lock because 'lock' is a substring of 'clock'"


def test_who_or_see_questions_do_not_snap_webcam(monkeypatch):
    agent, calls = make_agent(monkeypatch)
    agent.process("who is the president of France")
    agent.process("can you see the logic error in this code")
    assert calls["capture"] == 0, "Ordinary conversation silently took a webcam photo"

    # Explicit camera intent still works.
    agent.process("take a photo with the camera")
    assert calls["capture"] == 1


def test_readme_documented_commands_are_executed(monkeypatch):
    agent, calls = make_agent(monkeypatch)

    agent.process("open notepad")
    assert len(calls["app"]) == 1 and "notepad" in calls["app"][0].lower()

    agent.process("open youtube.com")
    assert len(calls["url"]) == 1

    agent.process("type hello world")
    assert calls["type"] == ["hello world"]

    agent.process("press ctrl + c")
    assert len(calls["keys"]) == 1

    # Phrases merely containing words shouldn't falsely trigger type/open.
    calls["type"].clear()
    agent.process("what type of bird is that")
    assert calls["type"] == []


def test_local_results_returned_and_spoken_when_llm_fails(monkeypatch):
    agent, calls = make_agent(monkeypatch)
    monkeypatch.setattr(agent.actions, "get_time", lambda: "03:45 PM")
    monkeypatch.setattr(agent.llm, "ask", lambda prompt, *a, **k: "Error: connection failed")

    result = agent.process("what time is it")
    assert "03:45 PM" in result
    assert any("03:45 PM" in s for s in calls["speak"])

    # Also ground-truth passed to LLM when it does respond, so LLM doesn't invent time.
    seen_prompts = []
    monkeypatch.setattr(agent.llm, "ask", lambda prompt, *a, **k: seen_prompts.append(prompt) or "It is 3:45 PM.")
    agent.process("what time is it")
    assert seen_prompts and "03:45 PM" in seen_prompts[0]


def test_timer_command_schedules_daemon_timer(monkeypatch):
    agent, calls = make_agent(monkeypatch)
    timers = []

    class FakeTimer:
        def __init__(self, interval, function):
            self.interval = interval
            self.function = function
            self.daemon = False
            timers.append(self)

        def start(self):
            pass

    monkeypatch.setattr("threading.Timer", FakeTimer)
    agent.process("set a timer for 5 minutes")
    assert len(timers) == 1
    assert timers[0].interval == pytest.approx(300)
    assert timers[0].daemon is True


def test_open_injection_blocked_through_agent(monkeypatch, side_effects):
    import webbrowser
    agent = Agent()
    monkeypatch.setattr(agent.llm, "ask", lambda prompt, *a, **k: "ok")
    monkeypatch.setattr(agent.voice, "speak", lambda t: None)

    url_calls = []
    orig_url = agent.actions.url

    def spy_url(u):
        url_calls.append(u)
        return orig_url(u)

    monkeypatch.setattr(agent.actions, "url", spy_url)
    result = agent.process("open https://example.com & calc.exe")
    assert len(url_calls) == 1, "Agent never dispatched open URL to Actions.url"
    assert side_effects["popen"] == []
    assert side_effects["browser"] == []
    assert isinstance(result, str)


def test_wake_word_requires_word_boundary(monkeypatch):
    monkeypatch.setattr(config_module, "WAKE_WORD", "jarvis", raising=False)
    agent, calls = make_agent(monkeypatch)
    transcripts = ["jarvistic analysis of politics", "hey jarvis what time is it"]
    listened_cmd = {"count": 0}

    def fake_listen_wake(duration=2):
        return transcripts.pop(0) if transcripts else ""

    def fake_listen(timeout=8):
        listened_cmd["count"] += 1
        if len(transcripts) == 0 and listened_cmd["count"] >= 1:
            agent.running = False
        return "what time is it"

    monkeypatch.setattr(agent.voice, "listen_wake", fake_listen_wake)
    monkeypatch.setattr(agent.voice, "listen", fake_listen)
    agent.running = True
    agent.start_wake_word()

    # "jarvistic" must NOT have woken Jarvis; "hey jarvis ..." must have.
    assert calls["beep"] == 1, f"Expected exactly 1 wake-word activation, got {calls['beep']}"
    assert listened_cmd["count"] == 1


def test_push_to_talk_dispatch_is_async_and_non_overlapping(monkeypatch, fakes):
    agent, calls = make_agent(monkeypatch)
    entered_listen = threading.Event()
    release_listen = threading.Event()
    listen_threads = []
    listen_count = 0

    def blocking_listen(timeout=10):
        nonlocal listen_count
        listen_count += 1
        listen_threads.append(threading.get_ident())
        entered_listen.set()
        release_listen.wait(timeout=3)
        return "what time is it"

    monkeypatch.setattr(agent.voice, "listen", blocking_listen)
    agent.start_push_to_talk()

    assert len(fakes["Listener"].instances) == 1
    listener = fakes["Listener"].instances[0]
    main_tid = threading.get_ident()

    t0 = time.perf_counter()
    listener.on_press("space")
    elapsed = time.perf_counter() - t0

    try:
        assert entered_listen.wait(timeout=2), "Hotkey activation never started listening"
        assert elapsed < 0.2, f"on_press blocked the listener callback for {elapsed:.3f}s"
        assert listen_threads[0] != main_tid, "Voice capture ran synchronously on the caller/listener thread"

        # Second hotkey press while still listening must not start a concurrent listen.
        listener.on_press("space")
        time.sleep(0.1)
        assert listen_count == 1
    finally:
        release_listen.set()
        deadline = time.monotonic() + 2.0
        while agent._ptt_lock.locked() and time.monotonic() < deadline:
            time.sleep(0.02)
