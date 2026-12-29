import os
from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "meta-llama/llama-3.3-70b-instruct"


def _get_int(name, default, min_value=None):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    if min_value is not None and value < min_value:
        return default
    return value


OPENROUTER_API_KEY = (os.getenv("OPENROUTER_API_KEY") or "").strip() or None
OPENROUTER_MODEL = (os.getenv("OPENROUTER_MODEL") or "").strip() or DEFAULT_MODEL
MIC_INDEX = _get_int("MIC_INDEX", 0, min_value=0)
CAMERA_INDEX = _get_int("CAMERA_INDEX", 0, min_value=0)
SILENCE_THRESHOLD = _get_int("SILENCE_THRESHOLD", 500, min_value=0)
WAKE_WORD = (os.getenv("WAKE_WORD") or "").strip().lower() or "jarvis"
MODE = (os.getenv("MODE") or "").strip().lower()
if MODE not in ("ptt", "wake"):
    MODE = "ptt"
