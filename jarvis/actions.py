import itertools
import os
import re
import subprocess
import webbrowser
from datetime import datetime
from urllib.parse import urlparse

import pyautogui


# Explicit allowlist of safe built-in applications (no shells, scripts or arguments).
APP_ALLOWLIST = {
    "notepad": "notepad.exe",
    "notepad.exe": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "calc.exe": "calc.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "mspaint.exe": "mspaint.exe",
    "explorer": "explorer.exe",
    "explorer.exe": "explorer.exe",
    "file explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "taskmgr.exe": "taskmgr.exe",
    "snipping tool": "snippingtool.exe",
    "snippingtool": "snippingtool.exe",
    "snippingtool.exe": "snippingtool.exe",
    "edge": "msedge.exe",
    "msedge": "msedge.exe",
    "msedge.exe": "msedge.exe",
}

_HOSTNAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]*\.)+[A-Za-z]{2,}(?::\d+)?(?:/[^\s]*)?$")


_counter = itertools.count()


class Actions:
    def __init__(self):
        self.screenshot_dir = os.path.expanduser("~/Pictures/Jarvis")
        os.makedirs(self.screenshot_dir, exist_ok=True)

    def _unique_path(self, prefix, ext):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        # time.time_ns() alone is coarse on Windows (~15ms tick); counter guarantees uniqueness.
        return os.path.join(self.screenshot_dir, f"{prefix}_{stamp}_{next(_counter):06d}{ext}")

    def lock(self):
        subprocess.run(
            ["rundll32.exe", "user32.dll,LockWorkStation"],
            shell=False,
            timeout=15,
        )
        return "PC locked"

    def screenshot(self):
        path = self._unique_path("screen", ".png")
        pyautogui.screenshot(path)
        return f"Screenshot saved to {path}"

    def type_text(self, text):
        if not isinstance(text, str) or not text:
            raise ValueError("Text to type must be a non-empty string")
        pyautogui.write(text, interval=0.01)
        return f"Typed: {text[:30]}"

    def keys(self, combo):
        if not isinstance(combo, str):
            raise ValueError("Key combination must be a string")
        tokens = [part.strip().lower() for part in combo.split("+")]
        if (
            not tokens
            or len(tokens) > 4
            or any(not t or not re.fullmatch(r"[a-z0-9]{1,15}", t) for t in tokens)
        ):
            raise ValueError(f"Invalid key combination: {combo!r}")
        pyautogui.hotkey(*tokens)
        return f"Pressed {'+'.join(tokens)}"

    def url(self, url):
        if not isinstance(url, str):
            raise ValueError("URL must be a string")
        raw = url.strip()
        if not raw or any(ch.isspace() for ch in raw):
            raise ValueError(f"Invalid URL (empty or contains whitespace): {url!r}")

        if "://" not in raw.lower():
            if raw.lower().startswith(("javascript:", "file:", "data:", "vbscript:")):
                raise ValueError(f"Disallowed URL scheme: {url!r}")
            if not _DOMAIN_RE.match(raw):
                raise ValueError(f"Not a valid http(s) URL or domain: {url!r}")
            raw = "https://" + raw

        parsed = urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError(f"Only http:// and https:// URLs are allowed: {url!r}")
        hostname = parsed.hostname or ""
        if not hostname or not _HOSTNAME_RE.match(hostname):
            raise ValueError(f"Invalid URL hostname: {url!r}")
        try:
            _ = parsed.port
        except ValueError as exc:
            raise ValueError(f"Invalid URL port: {url!r}") from exc

        # webbrowser.open invokes the OS handler directly without cmd.exe parsing.
        webbrowser.open(raw)
        return f"Opened {raw}"

    def app(self, name):
        if not isinstance(name, str):
            raise ValueError("Application name must be a string")
        key = " ".join(name.strip().lower().split())
        if key not in APP_ALLOWLIST:
            raise ValueError(
                f"Application {name!r} is not in the allowed apps list "
                f"(allowed: {', '.join(sorted(set(APP_ALLOWLIST.values())))})"
            )
        exe = APP_ALLOWLIST[key]
        subprocess.Popen([exe], shell=False)
        return f"Opened {key}"

    def get_time(self):
        return datetime.now().strftime("%I:%M %p")
