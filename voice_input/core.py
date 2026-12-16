import math
import re
from collections.abc import Iterable, Mapping, Sequence

import numpy as np


_WORD_EDGE = re.compile(r"(^\W+|\W+$)", re.UNICODE)


def _normalized_words(text: str) -> list[str]:
    return [_WORD_EDGE.sub("", word).casefold() for word in text.split() if _WORD_EDGE.sub("", word)]


class TranscriptDeduplicator:
    """Remove text repeated because consecutive audio windows overlap."""

    def __init__(self) -> None:
        self._previous = ""

    def add(self, transcript: str) -> str:
        transcript = " ".join(transcript.split())
        if not transcript:
            return ""
        previous_words = _normalized_words(self._previous)
        current_tokens = transcript.split()
        current_words = _normalized_words(transcript)
        overlap = 0
        for length in range(min(len(previous_words), len(current_words)), 0, -1):
            if previous_words[-length:] == current_words[:length]:
                overlap = length
                break
        self._previous = transcript
        return " ".join(current_tokens[overlap:]).strip()


class AudioChunker:
    """Create fixed-size overlapping speech windows from microphone samples."""

    def __init__(
        self,
        sample_rate: int,
        chunk_seconds: float,
        overlap_seconds: float,
        minimum_seconds: float = 0.35,
        minimum_rms: float = 0.008,
    ) -> None:
        self.chunk_samples = max(1, round(sample_rate * chunk_seconds))
        self.overlap_samples = max(0, round(sample_rate * overlap_seconds))
        if self.overlap_samples >= self.chunk_samples:
            raise ValueError("overlap must be shorter than a chunk")
        self.minimum_samples = max(1, round(sample_rate * minimum_seconds))
        self.minimum_rms = minimum_rms
        self._samples = np.empty(0, dtype=np.float32)

    @staticmethod
    def rms(samples: np.ndarray) -> float:
        if samples.size == 0:
            return 0.0
        return float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))

    def _audible(self, samples: np.ndarray) -> bool:
        return samples.size >= self.minimum_samples and self.rms(samples) >= self.minimum_rms

    def push(self, samples: np.ndarray | Sequence[float]) -> list[np.ndarray]:
        incoming = np.asarray(samples, dtype=np.float32).reshape(-1)
        if incoming.size:
            self._samples = np.concatenate((self._samples, incoming))
        chunks: list[np.ndarray] = []
        step = self.chunk_samples - self.overlap_samples
        while self._samples.size >= self.chunk_samples:
            chunk = self._samples[: self.chunk_samples].copy()
            self._samples = self._samples[step:]
            if self._audible(chunk):
                chunks.append(chunk)
        return chunks

    def flush(self) -> np.ndarray:
        remainder = self._samples
        self._samples = np.empty(0, dtype=np.float32)
        if self._audible(remainder):
            return remainder
        return np.empty(0, dtype=np.float32)


class UtteranceSegmenter:
    """Collect speech into complete phrases and emit after a short pause."""

    def __init__(
        self,
        sample_rate: int,
        silence_seconds: float = 0.6,
        pre_roll_seconds: float = 0.2,
        minimum_speech_seconds: float = 0.3,
        maximum_utterance_seconds: float = 25.0,
        minimum_rms: float = 0.001,
    ) -> None:
        self.silence_samples = max(1, round(sample_rate * silence_seconds))
        self.pre_roll_samples = max(0, round(sample_rate * pre_roll_seconds))
        self.minimum_speech_samples = max(1, round(sample_rate * minimum_speech_seconds))
        self.maximum_utterance_samples = max(1, round(sample_rate * maximum_utterance_seconds))
        self.minimum_rms = minimum_rms
        self._pre_roll = np.empty(0, dtype=np.float32)
        self._current: list[np.ndarray] = []
        self._current_samples = 0
        self._speech_samples = 0
        self._trailing_silence = 0

    def push(self, samples: np.ndarray | Sequence[float]) -> list[np.ndarray]:
        block = np.asarray(samples, dtype=np.float32).reshape(-1)
        if not block.size:
            return []
        audible = AudioChunker.rms(block) >= self.minimum_rms

        if not self._current:
            if not audible:
                self._remember_pre_roll(block)
                return []
            if self._pre_roll.size:
                self._current.append(self._pre_roll.copy())
                self._current_samples += self._pre_roll.size
            self._pre_roll = np.empty(0, dtype=np.float32)

        self._current.append(block.copy())
        self._current_samples += block.size
        if audible:
            self._speech_samples += block.size
            self._trailing_silence = 0
        else:
            self._trailing_silence += block.size

        reached_pause = self._trailing_silence >= self.silence_samples
        reached_limit = self._current_samples >= self.maximum_utterance_samples
        if not reached_pause and not reached_limit:
            return []

        utterance = np.concatenate(self._current)
        valid = self._speech_samples >= self.minimum_speech_samples
        self._reset(utterance[-self.pre_roll_samples :] if self.pre_roll_samples else None)
        return [utterance] if valid else []

    def flush(self) -> np.ndarray:
        if not self._current:
            self._reset()
            return np.empty(0, dtype=np.float32)
        utterance = np.concatenate(self._current)
        valid = self._speech_samples >= self.minimum_speech_samples
        self._reset()
        return utterance if valid else np.empty(0, dtype=np.float32)

    def _remember_pre_roll(self, block: np.ndarray) -> None:
        if not self.pre_roll_samples:
            return
        self._pre_roll = np.concatenate((self._pre_roll, block))[-self.pre_roll_samples :]

    def _reset(self, pre_roll: np.ndarray | None = None) -> None:
        self._current = []
        self._current_samples = 0
        self._speech_samples = 0
        self._trailing_silence = 0
        self._pre_roll = (
            np.asarray(pre_roll, dtype=np.float32).copy()
            if pre_roll is not None
            else np.empty(0, dtype=np.float32)
        )


def input_devices(
    devices: Iterable[Mapping[str, object]], hostapis: Sequence[Mapping[str, object]]
) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    for index, device in enumerate(devices):
        if int(device.get("max_input_channels", 0)) <= 0:
            continue
        host_index = int(device.get("hostapi", 0))
        host_name = str(hostapis[host_index].get("name", "Audio")) if host_index < len(hostapis) else "Audio"
        result.append((index, f"{device.get('name', 'Microphone')} — {host_name}"))
    return result


def preferred_microphones(
    devices: Iterable[Mapping[str, object]],
    hostapis: Sequence[Mapping[str, object]],
) -> list[tuple[int, str]]:
    """Collapse Windows audio host duplicates into clean wireless and built-in microphone entries."""
    del hostapis  # Kept in the signature alongside input_devices for call-site symmetry.
    selected: dict[str, tuple[int, str]] = {}
    for index, device in enumerate(devices):
        if int(device.get("max_input_channels", 0)) <= 0:
            continue
        name = str(device.get("name", "")).casefold()
        if "wireless microphone" in name:
            selected.setdefault("wireless", (index, "Беспроводной микрофон"))
        elif "microphone array" in name:
            selected.setdefault("builtin", (index, "Встроенный микрофон"))
    return [selected[key] for key in ("wireless", "builtin") if key in selected]


def level_to_scale(level: float) -> float:
    """Map microphone RMS to a smooth 0..1 visual intensity."""
    if level <= 0:
        return 0.0
    return min(1.0, math.sqrt(level / 0.18))
