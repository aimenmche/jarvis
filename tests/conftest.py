"""
Safety-first test fixtures.

Hard fake modules are placed in sys.modules BEFORE importing any jarvis modules so
that importing/testing code can never lock the real workstation, type on the real
keyboard, install real global hotkey hooks, open the real microphone, or touch the
webcam. Network calls (requests.post, speech recognition) are mocked per test.
"""

import os
import subprocess
import sys
import tempfile
import types
import webbrowser
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Isolated fake home for ~/Pictures/Jarvis creation during tests.
_FAKE_HOME = Path(tempfile.mkdtemp(prefix="jarvis_test_home_"))
os.environ["USERPROFILE"] = str(_FAKE_HOME)
os.environ["HOME"] = str(_FAKE_HOME)
os.environ["OPENROUTER_API_KEY"] = ""  # never use a real key from user .env
os.environ["MODE"] = "ptt"


# --- Fake pyautogui -------------------------------------------------------
class _FakePyAutoGUI(types.ModuleType):
    def __init__(self):
        super().__init__("pyautogui")
        self.FAILSAFE = True
        self.write_calls = []
        self.hotkey_calls = []
        self.screenshot_calls = []

    def reset(self):
        self.write_calls.clear()
        self.hotkey_calls.clear()
        self.screenshot_calls.clear()

    def write(self, text, **kwargs):
        self.write_calls.append((text, kwargs))
        return None

    def hotkey(self, *keys):
        self.hotkey_calls.append(keys)
        return None

    def screenshot(self, path=None):
        self.screenshot_calls.append(path)
        if path:
            Path(path).touch()
        return None


# --- Fake pynput ----------------------------------------------------------
class _FakeHotKey:
    instances = []

    def __init__(self, keys, callback):
        self.keys = tuple(keys)
        self.callback = callback
        _FakeHotKey.instances.append(self)

    @staticmethod
    def parse(combo):
        return tuple(part.strip("<>") for part in combo.split("+"))

    def canonical(self, k):
        return k

    def press(self, k):
        # Simulate pynput firing callback when activating key is pressed.
        self.callback()

    def release(self, k):
        pass


class _FakeListener:
    instances = []

    def __init__(self, on_press=None, on_release=None):
        self.on_press = on_press
        self.on_release = on_release
        self.stopped = False
        _FakeListener.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stopped = True
        return False

    def join(self):
        return None

    def stop(self):
        self.stopped = True


_fake_pynput = types.ModuleType("pynput")
_fake_pynput_kb = types.ModuleType("pynput.keyboard")
_fake_pynput_kb.HotKey = _FakeHotKey
_fake_pynput_kb.Listener = _FakeListener
_fake_pynput.keyboard = _fake_pynput_kb

# --- Fake sounddevice -----------------------------------------------------
_fake_sd = types.ModuleType("sounddevice")
_fake_sd.ambient_level = 10
_fake_sd.rec_calls = []
_fake_sd.streams = []


def _sd_rec(frames, samplerate=None, channels=1, dtype=None, device=None):
    _fake_sd.rec_calls.append((frames, device))
    level = _fake_sd.ambient_level
    arr = np.full((int(frames), int(channels)), level, dtype=np.int16)
    return arr


class _FakeInputStream:
    def __init__(self, device=None, samplerate=None, channels=1, dtype=None, blocksize=None):
        self.blocksize = blocksize or 512
        self.channels = channels
        _fake_sd.streams.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        return np.full((n, self.channels), _fake_sd.ambient_level, dtype=np.int16), False


_fake_sd.rec = _sd_rec
_fake_sd.wait = lambda: None
_fake_sd.InputStream = _FakeInputStream

# --- Fake speech_recognition ----------------------------------------------
_fake_sr = types.ModuleType("speech_recognition")


class _UnknownValueError(Exception):
    pass


class _RequestError(Exception):
    pass


class _FakeAudioFile:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeRecognizer:
    def __init__(self):
        self.results = []
        self.raise_error = None
        self.recorded_paths = []

    def reset(self):
        self.results = []
        self.raise_error = None

    def record(self, source):
        return getattr(source, "path", source)

    def recognize_google(self, audio):
        if self.raise_error is not None:
            raise self.raise_error
        if self.results:
            item = self.results.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return ""


_fake_sr.UnknownValueError = _UnknownValueError
_fake_sr.RequestError = _RequestError
_fake_sr.AudioFile = _FakeAudioFile
_fake_sr.Recognizer = _FakeRecognizer

# Install fakes BEFORE importing jarvis modules.
sys.modules["pyautogui"] = _FakePyAutoGUI()
sys.modules["pynput"] = _fake_pynput
sys.modules["pynput.keyboard"] = _fake_pynput_kb
sys.modules["sounddevice"] = _fake_sd
sys.modules["speech_recognition"] = _fake_sr


_SIDE_EFFECTS = {"run": [], "popen": [], "browser": []}


@pytest.fixture()
def side_effects():
    return _SIDE_EFFECTS


@pytest.fixture(autouse=True)
def safe_environment(monkeypatch, tmp_path):
    _SIDE_EFFECTS["run"].clear()
    _SIDE_EFFECTS["popen"].clear()
    _SIDE_EFFECTS["browser"].clear()

    def fake_run(*args, **kwargs):
        _SIDE_EFFECTS["run"].append((args, kwargs))
        return subprocess.CompletedProcess(args[0] if args else None, 0, stdout="", stderr="")

    def fake_popen(*args, **kwargs):
        _SIDE_EFFECTS["popen"].append((args, kwargs))
        return types.SimpleNamespace(pid=12345, poll=lambda: 0, wait=lambda *a, **k: 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: _SIDE_EFFECTS["browser"].append(url) or True)
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda url, *a, **k: _SIDE_EFFECTS["browser"].append(url) or True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    real_expanduser = os.path.expanduser

    def fake_expanduser(path):
        if isinstance(path, str) and (path == "~" or path.startswith("~/") or path.startswith("~\\")):
            return str(home) + path[1:]
        return real_expanduser(path)

    monkeypatch.setattr(os.path, "expanduser", fake_expanduser)
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    sys.modules["pyautogui"].reset()
    _FakeHotKey.instances.clear()
    _FakeListener.instances.clear()
    _fake_sd.rec_calls.clear()
    _fake_sd.streams.clear()
    _fake_sd.ambient_level = 10

    import speech_recognition as sr
    if hasattr(sr, "Recognizer") and sr.Recognizer is _FakeRecognizer:
        sr._last_instances = []
        orig_init = _FakeRecognizer.__init__

        def tracking_init(self):
            orig_init(self)
            sr._last_instances.append(self)

        monkeypatch.setattr(_FakeRecognizer, "__init__", tracking_init)
        yield
        monkeypatch.setattr(_FakeRecognizer, "__init__", orig_init)
    else:
        yield


@pytest.fixture()
def fakes():
    return {
        "pyautogui": sys.modules["pyautogui"],
        "sd": _fake_sd,
        "HotKey": _FakeHotKey,
        "Listener": _FakeListener,
    }
