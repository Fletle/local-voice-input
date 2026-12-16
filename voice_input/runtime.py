import json
import threading
from pathlib import Path
from typing import Any, Callable

import numpy as np


class SessionGate:
    """Issue generation tokens so stale transcription callbacks cannot type text."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._generation = 0
        self._active: int | None = None

    def start(self) -> int:
        with self._lock:
            self._generation += 1
            self._active = self._generation
            return self._generation

    def stop(self) -> None:
        with self._lock:
            self._active = None

    def accepts(self, token: int) -> bool:
        with self._lock:
            return self._active == token


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load_device(self, devices: list[tuple[int, str]] | None = None) -> int | None:
        try:
            settings = json.loads(self.path.read_text(encoding="utf-8"))
            label = settings.get("input_device_label")
            if label and devices is not None:
                return next((index for index, name in devices if name == label), None)
            value = settings.get("input_device")
            return int(value) if value is not None else None
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def save_device(self, device_index: int, label: str | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        settings = {"input_device": int(device_index)}
        if label is not None:
            settings["input_device_label"] = label
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        temporary.replace(self.path)


def warmup_audio(sample_rate: int = 16000, seconds: float = 1.0) -> np.ndarray:
    """Deterministic voice-band signal that forces Whisper's decoder to initialize."""
    count = max(1, round(sample_rate * seconds))
    timeline = np.arange(count, dtype=np.float32) / float(sample_rate)
    signal = 0.08 * np.sin(2 * np.pi * 180 * timeline)
    signal += 0.04 * np.sin(2 * np.pi * 360 * timeline)
    return signal.astype(np.float32)


def _smoke_transcription(model: Any, audio: np.ndarray) -> None:
    segments, _ = model.transcribe(
        audio,
        language="ru",
        beam_size=5,
        vad_filter=False,
        condition_on_previous_text=True,
        without_timestamps=True,
        no_speech_threshold=None,
        log_prob_threshold=None,
        compression_ratio_threshold=None,
    )
    list(segments)


def load_whisper_model(
    factory: Callable[..., Any], smoke_audio: np.ndarray
) -> tuple[Any, str]:
    """Load and actually exercise GPU; fall back to CPU on any CUDA/runtime failure."""
    try:
        model = factory("large-v3-turbo", device="cuda", compute_type="float16")
        _smoke_transcription(model, smoke_audio)
        return model, "GPU"
    except Exception:
        model = factory("large-v3-turbo", device="cpu", compute_type="int8")
        _smoke_transcription(model, smoke_audio)
        return model, "CPU"
