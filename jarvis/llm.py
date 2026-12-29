import requests

DEFAULT_MODEL = "meta-llama/llama-3.3-70b-instruct"
MAX_HISTORY_ENTRIES = 20
PLACEHOLDER_KEYS = {"", "your_key_here", "your_key", "changeme", "none", "null"}

SYSTEM_PROMPT = """You are Jarvis, a concise desktop AI assistant for Windows 11.
Local automation (camera, lock, screenshot, approved apps/URLs, typing, shortcuts, timers, clock time) is executed by the program itself, not by your text.
When the user message includes a [Program note] block, treat it as ground truth for local actions already performed and the current local time; report those facts accurately and never claim to have done actions that were not executed.
Keep responses under 2 sentences unless asked for more."""


class LLM:
    def __init__(self, api_key, model=DEFAULT_MODEL):
        self.api_key = api_key
        self.model = model or DEFAULT_MODEL
        self.history = []

    def _api_key_configured(self):
        if not isinstance(self.api_key, str):
            return False
        key = self.api_key.strip()
        return bool(key) and key.lower() not in PLACEHOLDER_KEYS

    def ask(self, prompt, system=SYSTEM_PROMPT):
        if not isinstance(prompt, str) or not prompt.strip():
            return "Error: Empty prompt."

        if not self._api_key_configured():
            return (
                "Error: OpenRouter API key is not configured. "
                "Set OPENROUTER_API_KEY in .env to enable AI responses."
            )

        messages = [{"role": "system", "content": system}]
        for h in self.history[-6:]:
            messages.append(h)
        messages.append({"role": "user", "content": prompt})

        try:
            resp = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://github.com/jarvis",
                    "X-Title": "Jarvis",
                },
                json={"model": self.model, "messages": messages},
                timeout=30,
            )
        except requests.exceptions.Timeout:
            return "Error: Request timed out. Try again."
        except requests.exceptions.RequestException as e:
            return f"Error: Network error contacting OpenRouter ({e})"

        status = resp.status_code
        try:
            data = resp.json()
        except ValueError:
            data = None

        if not isinstance(data, dict):
            if status >= 400:
                return f"API error: HTTP {status} (non-JSON response from server)"
            return "API error: Invalid non-JSON response from server"

        err = data.get("error")
        if err or status >= 400:
            if isinstance(err, dict):
                msg = str(err.get("message") or err)
            elif err is not None:
                msg = str(err)
            else:
                msg = ""
            if not msg:
                msg = f"HTTP {status}"
            elif status >= 400 and str(status) not in msg:
                msg = f"HTTP {status} - {msg}"
            return f"API error: {msg}"

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return "API error: Model returned no response choices."

        message = choices[0].get("message")
        reply = message.get("content") if isinstance(message, dict) else None
        if not isinstance(reply, str) or not reply.strip():
            # Do NOT append None/empty content to history (would break subsequent API calls).
            return "API error: Model returned an empty response."

        self.history.append({"role": "user", "content": prompt})
        self.history.append({"role": "assistant", "content": reply})
        if len(self.history) > MAX_HISTORY_ENTRIES:
            self.history = self.history[-MAX_HISTORY_ENTRIES:]
        return reply
