## Setup

1. Install Python 3.10+
2. Clone and install:
```powershell
git clone https://github.com/aimenmche/jarvis
cd jarvis
pip install -r requirements.txt
```
3. Copy `.env.example` to `.env` and add your OpenRouter API key:
```
OPENROUTER_API_KEY=your_key_here
```

## Run

**Push-to-talk mode** (press `Ctrl+Win+Space`):
Set `MODE=ptt` in `.env` (default) and run:
```powershell
python main.py
```

**Wake word mode** (say "Jarvis" then your command):
Set `MODE=wake` in `.env` and run:
```powershell
python main.py
```

## What runs locally vs. via the LLM

Local automation commands are parsed and executed directly by the program (`Agent._run_actions`), and the results are given to the LLM as ground truth (`[Program note]`) so it does not hallucinate what happened. If `OPENROUTER_API_KEY` is missing/placeholder or the OpenRouter API call fails, local commands still run and their results are printed and spoken.

### Local commands

| Example phrase | Behavior |
| --- | --- |
| `camera` / `take a photo` / `selfie` / `webcam` | Captures a photo from `CAMERA_INDEX` into `~/Pictures/Jarvis` |
| `lock` / `lockdown` | Locks the Windows workstation (`rundll32.exe` invoked directly with `shell=False`) |
| `screenshot` / `capture screen` | Saves a screenshot into `~/Pictures/Jarvis` |
| `what time is it` / `time` | Reads the local time (and passes it to the LLM) |
| `open <allowlisted app>` (e.g. `open notepad`, `open calculator`) | Launches an allowlisted app without a shell |
| `open <http(s) URL or domain>` (e.g. `open https://example.com`, `open youtube.com`) | Opens `http://` or `https://` URLs via `webbrowser.open` (bare domains get `https://`) |
| `type hello world` (command must **start** with `type `) | Types the text via `pyautogui.write` |
| `press ctrl + c` / `hotkey alt + tab` | Presses a keyboard shortcut (1–4 simple key tokens) |
| `timer for 5 minutes` (also seconds / hours, max 12h) | Sets a background daemon timer that beeps and speaks when done |

Phrases without an explicit command pattern (e.g. `"what type of bird is that"`, `"who is the president"`, `"clock"`, `"can you see..."`) do **not** trigger typing, opening, camera capture, or locking.

### App allowlist (security boundary)

Only these built-in apps can be launched — arbitrary paths, shells, executables, and extra arguments are rejected with an error:
- Notepad (`notepad`, `notepad.exe`)
- Calculator (`calculator`, `calc`)
- Paint (`paint`, `mspaint`)
- File Explorer (`explorer`, `file explorer`)
- Task Manager (`task manager`, `taskmgr`)
- Snipping Tool (`snipping tool`, `snippingtool`)
- Microsoft Edge (`edge`, `msedge`)

URLs must use `http://` or `https://` with a valid hostname (`file:`, `javascript:`, `data:` and shell metacharacters/whitespace are rejected). Text-to-speech passes text to PowerShell via `-EncodedCommand` (UTF-16LE base64) using a literal single-quoted string with `shell=False` and a 60-second timeout, so LLM-generated text cannot execute shell commands.

## Config

Edit `.env` (see `.env.example`):
- `OPENROUTER_API_KEY`: OpenRouter API key (required for conversational/LLM replies; local actions still work without it)
- `OPENROUTER_MODEL`: model ID (default `meta-llama/llama-3.3-70b-instruct`)
- `MODE`: `ptt` (push to talk) or `wake` (hands-free); invalid values fall back to `ptt`
- `MIC_INDEX`: integer ≥ 0 (run `python -c "import sounddevice as sd; print(sd.query_devices())"` to list devices)
- `CAMERA_INDEX`: integer ≥ 0 (`0` for built-in webcam)
- `WAKE_WORD`: wake word (default `jarvis`, must be non-empty; matched on word boundaries)
- `SILENCE_THRESHOLD`: integer ≥ 0 (default `500`; set `0` to auto-calibrate ambient noise at startup)

Invalid numbers or negative device indices safely fall back to defaults instead of crashing on startup.

## Known limitations

- Local intent detection is rule/keyword-based, not full natural-language understanding; unmatched requests are forwarded to the LLM (which itself cannot trigger PC actions directly — it only returns text).
- Speech-to-text uses Google's online recognition service via `SpeechRecognition` (requires internet and sends audio to Google).
- `pyautogui.write` works best with standard ASCII keyboard layouts; hotkey (`Ctrl+Win+Space`) is fixed in code.

## Tests

```powershell
python -m pytest tests/ -v
```

All hardware and OS side effects (microphone, webcam, keyboard, screenshots, workstation lock, subprocesses, PowerShell TTS, browser, HTTP) are mocked in `tests/conftest.py`, so running tests never locks your PC, types keys, captures photos, or makes network calls.
