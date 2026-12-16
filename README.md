# Local Voice Input

![Windows](https://img.shields.io/badge/OS-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Whisper](https://img.shields.io/badge/Engine-faster--whisper%20large--v3--turbo-10a37f)
![License](https://img.shields.io/badge/License-MIT-blue)

A lightweight, privacy-first **local voice dictation** tray app for Windows powered by `faster-whisper` (`large-v3-turbo`).

Press **`Ctrl + Alt + Space`**, speak naturally, and recognized text is typed directly into whichever window is focused — with a smooth, non-activating floating orb reacting to your voice level.

---

## Features

- **100% Local & Offline** — runs `faster-whisper` (`large-v3-turbo`) on CUDA GPU with automatic fallback to CPU (`int8`).
- **Zero Cloud, Zero Logs, Zero Clipboard** — audio is never saved to disk or sent anywhere; text is injected directly via native Win32 `SendInput` Unicode events without touching your clipboard.
- **Accuracy-First Segmentation** — waits for a natural ~0.6s pause before transcribing the full phrase (~1–2s latency) and carries context across phrases for cleaner punctuation and phrasing.
- **Floating Animated Orb** — layered, supersampled, non-activating Win32 overlay (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`) at the bottom-center of your screen that pulses with live microphone RMS without stealing focus.
- **Resilient Microphone Switching** — tracks microphones by device label (not fragile PortAudio indices), refreshes PortAudio on start so USB/Bluetooth hotplugging doesn't break capture, and exposes a clean tray menu.
- **Single-Instance Guard** — Windows named mutex prevents duplicate tray instances.

---

## Controls

| Action | How |
| --- | --- |
| **Start / Stop dictation** | `Ctrl + Alt + Space` |
| **Select microphone** | Right-click tray icon → **Устройство ввода** |
| **Toggle / Exit** | Right-click tray icon |

> **Windows UAC note:** Windows blocks `SendInput` from a standard process into an elevated (Administrator) window. Regular apps (browsers, Telegram, VS Code, Word, Notepad) work without admin rights.

---

## Quick Start

### Prerequisites
- Windows 10 / 11 (64-bit)
- Python 3.11+
- Optional: NVIDIA GPU with CUDA 12 support for fast GPU inference (falls back to CPU automatically)

### Setup

```powershell
git clone https://github.com/Fletle/local-voice-input.git
cd local-voice-input

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Run

Double-click **`Start Voice Input.bat`**, or run from terminal:

```powershell
.\.venv\Scripts\pythonw.exe -E -s -m voice_input
```

On first launch, `faster-whisper` downloads and warms up `large-v3-turbo` once. After that, dictation runs completely offline.

---

## Architecture

```text
voice_input/
├── __main__.py   # Entry point + Windows single-instance mutex
├── app.py        # System tray, global hotkey (Ctrl+Alt+Space), VoiceOrb overlay
├── session.py    # Audio capture worker, pause-based phrase segmentation, Whisper inference
├── runtime.py    # ConfigStore (label-based mic persistence), SessionGate, GPU/CPU model loader
├── core.py       # UtteranceSegmenter, AudioChunker, transcript overlap deduplication, mic filtering
├── wininput.py   # Native Win32 SendInput UTF-16 Unicode injector (no clipboard)
├── layered.py    # Win32 UpdateLayeredWindow alpha-blended bitmap surface
└── visuals.py    # Supersampled antialiased orb & tray icon renderer
tests/            # 30 unit & integration tests (pytest)
```

---

## Privacy

- Audio buffers live strictly in RAM and are discarded immediately after transcription.
- Transcripts are never written to disk or copied to the clipboard.
- Technical error log (no audio, no transcripts): `%LOCALAPPDATA%\LocalVoiceInput\voice-input.log`.
- Saved mic preference: `%LOCALAPPDATA%\LocalVoiceInput\config.json`.

---

## Development & Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -E -s -m pytest tests -q
```

---

## License

[MIT](LICENSE)
