import re
import time
import threading
from pynput import keyboard as pynput_kb
from jarvis.voice import VoiceEngine
from jarvis.vision import Camera
from jarvis.llm import LLM
from jarvis.actions import Actions
from jarvis import config


MAX_TIMER_SECONDS = 12 * 3600
ERROR_PREFIXES = ("Error", "API error", "Request timed out")


class Agent:
    def __init__(self):
        self.voice = VoiceEngine(config.MIC_INDEX, config.SILENCE_THRESHOLD)
        self.camera = Camera(config.CAMERA_INDEX)
        self.llm = LLM(config.OPENROUTER_API_KEY, config.OPENROUTER_MODEL)
        self.actions = Actions()
        self.running = True
        self._ptt_lock = threading.Lock()
        self._timers = []

    @staticmethod
    def _strip_wake_word(text):
        pattern = rf"^\s*{re.escape(config.WAKE_WORD)}\b[,:\s]*"
        stripped = re.sub(pattern, "", text, count=1, flags=re.IGNORECASE).strip()
        return stripped or text.strip()

    def _start_timer(self, seconds, description):
        def fire():
            try:
                self.voice.beep()
                self.voice.speak(f"Your {description} timer is done.")
            except Exception as exc:
                print(f"[Timer] {exc}")

        timer = threading.Timer(seconds, fire)
        timer.daemon = True
        self._timers = [t for t in self._timers[-19:] if t.is_alive()] if hasattr(timer, "is_alive") else []
        self._timers.append(timer)
        timer.start()

    def _run_actions(self, text):
        results = []

        def run_safely(fn):
            try:
                out = fn()
                if out:
                    results.append(str(out))
            except Exception as exc:
                results.append(f"[Action] Rejected/failed: {exc}")

        # Explicit intent patterns (word boundaries prevent "clock" -> "lock", etc.).
        if re.search(r"\b(?:camera|webcam|selfie)\b|\btake a (?:photo|picture)\b", text, re.IGNORECASE):
            def do_camera():
                path = self.camera.capture()
                return f"[Camera] Photo taken: {path}" if path else "[Camera] Could not capture photo"
            run_safely(do_camera)

        if re.search(r"\block\b|\blockdown\b", text, re.IGNORECASE):
            run_safely(lambda: f"[Action] {self.actions.lock()}")

        if re.search(r"\bscreenshot\b|\bcapture (?:the |my )?screen\b", text, re.IGNORECASE):
            run_safely(lambda: f"[Action] {self.actions.screenshot()}")

        if re.search(r"\b(?:time|clock)\b", text, re.IGNORECASE):
            run_safely(lambda: f"[Action] It's {self.actions.get_time()}")

        # Only commands *starting* with "type ..." trigger keyboard typing.
        m_type = re.match(r"^\s*type\s+(\S.*?)\s*$", text, re.IGNORECASE | re.DOTALL)
        if m_type:
            run_safely(lambda: f"[Action] {self.actions.type_text(m_type.group(1))}")

        m_keys = re.match(r"^\s*(?:press|hotkey)\s+([A-Za-z0-9+ ]+?)\s*$", text, re.IGNORECASE)
        if m_keys:
            run_safely(lambda: f"[Action] {self.actions.keys(m_keys.group(1))}")

        m_open = re.match(r"^\s*open\s+(.+?)\s*$", text, re.IGNORECASE)
        if m_open:
            target = re.sub(r"\s+please$", "", m_open.group(1), flags=re.IGNORECASE).strip().strip('"')
            is_url = target.lower().startswith(("http://", "https://")) or " " not in target and "." in target
            if is_url:
                run_safely(lambda: f"[Action] {self.actions.url(target)}")
            else:
                run_safely(lambda: f"[Action] {self.actions.app(target)}")

        if re.search(r"\btimer\b", text, re.IGNORECASE):
            m_timer = re.search(
                r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b",
                text,
                re.IGNORECASE,
            )
            if m_timer:
                amount = float(m_timer.group(1))
                unit = m_timer.group(2).lower()
                if unit.startswith(("h",)):
                    seconds = amount * 3600
                elif unit.startswith(("m",)):
                    seconds = amount * 60
                else:
                    seconds = amount
                seconds = max(1.0, min(seconds, MAX_TIMER_SECONDS))
                run_safely(lambda s=seconds: self._timer_result(s))

        for r in results:
            print(r)
        return results

    def _timer_result(self, seconds):
        if seconds % 3600 == 0:
            label = f"{int(seconds // 3600)}-hour"
        elif seconds % 60 == 0:
            label = f"{int(seconds // 60)}-minute"
        else:
            label = f"{int(seconds)}-second"
        self._start_timer(seconds, label)
        return f"[Action] Timer set for {label.replace('-', ' ')}"

    def process(self, text):
        if not isinstance(text, str) or not text.strip():
            return None

        command = self._strip_wake_word(text)
        print(f"[You] {command}")
        action_results = self._run_actions(command)

        llm_prompt = command
        if action_results:
            llm_prompt += (
                "\n\n[Program note — local program results already executed, treat as ground truth: "
                + "; ".join(action_results)
                + "]"
            )

        response = self.llm.ask(llm_prompt)
        is_error = (
            not isinstance(response, str)
            or not response.strip()
            or response.startswith(ERROR_PREFIXES)
        )

        if is_error:
            # Local command results remain useful even when the LLM is unreachable/unconfigured.
            reply = "; ".join(action_results) if action_results else (
                response if isinstance(response, str) and response else "Error: No response from assistant."
            )
        else:
            reply = response

        print(f"[Jarvis] {reply}")
        self.voice.speak(reply)
        return reply

    def start_push_to_talk(self):
        print("[Jarvis] Ready. Press Ctrl+Win+Space to talk. Ctrl+C to quit.")

        def _worker():
            try:
                print("\n[System] Listening... (speak now)")
                text = self.voice.listen(timeout=10)
                self.process(text)
            except Exception as exc:
                print(f"[Jarvis] Error handling command: {exc}")
            finally:
                self._ptt_lock.release()

        def on_activate():
            if not self._ptt_lock.acquire(blocking=False):
                print("\n[System] Still processing previous command, ignoring hotkey.")
                return
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()

        hotkey = pynput_kb.HotKey(
            pynput_kb.HotKey.parse("<ctrl>+<win>+<space>"),
            on_activate,
        )

        def for_canonical(f):
            return lambda k: f(hotkey.canonical(k))

        with pynput_kb.Listener(
            on_press=for_canonical(hotkey.press),
            on_release=for_canonical(hotkey.release),
        ) as listener:
            try:
                listener.join()
            except KeyboardInterrupt:
                pass
            finally:
                self.running = False

    def start_wake_word(self):
        wake_re = re.compile(rf"\b{re.escape(config.WAKE_WORD)}\b", re.IGNORECASE)
        print(f"[Jarvis] Listening for '{config.WAKE_WORD}'... Ctrl+C to quit.")
        while self.running:
            try:
                text = self.voice.listen_wake(duration=2)
                if text and wake_re.search(text):
                    self.voice.beep()
                    print("\n[System] Wake word detected. Listening for command...")
                    cmd = self.voice.listen(timeout=8)
                    self.process(cmd)
                time.sleep(0.1)
            except KeyboardInterrupt:
                break
            except Exception as exc:
                print(f"[Jarvis] Wake loop error: {exc}")
                time.sleep(0.5)

    def run(self):
        try:
            if config.MODE == "wake":
                self.start_wake_word()
            else:
                self.start_push_to_talk()
        except KeyboardInterrupt:
            pass
        finally:
            self.voice.cleanup()
            print("[Jarvis] Shutdown complete.")
