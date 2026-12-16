import queue
import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from .core import AudioChunker, UtteranceSegmenter


_STOP = object()


class AudioInbox:
    """Bounded queue that favors recent microphone audio over stale backlog."""

    def __init__(self, max_blocks: int = 96) -> None:
        self._queue: queue.Queue[object] = queue.Queue(maxsize=max_blocks)

    def put(self, block: np.ndarray) -> None:
        try:
            self._queue.put_nowait(block)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(block)

    def get(self, timeout: float | None = None) -> object:
        return self._queue.get(timeout=timeout)

    def close(self) -> None:
        try:
            self._queue.put_nowait(_STOP)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(_STOP)


def transcribe_russian(
    model: Any,
    model_lock: threading.Lock,
    audio: np.ndarray,
    previous_text: str = "",
) -> str:
    with model_lock:
        segments, _ = model.transcribe(
            audio,
            language="ru",
            beam_size=5,
            vad_filter=False,
            condition_on_previous_text=True,
            initial_prompt=previous_text[-400:] or None,
            without_timestamps=True,
            temperature=0.0,
        )
        return " ".join(segment.text.strip() for segment in segments if segment.text.strip())


class DictationSession:
    SAMPLE_RATE = 16000
    BLOCK_SIZE = 480

    def __init__(
        self,
        *,
        token: int,
        model: Any,
        model_lock: threading.Lock,
        device_index: int,
        on_level: Callable[[int, float], None],
        on_text: Callable[[int, str], None],
        on_error: Callable[[int, Exception], None],
        on_done: Callable[[int], None],
    ) -> None:
        self.token = token
        self.model = model
        self.model_lock = model_lock
        self.device_index = device_index
        self.on_level = on_level
        self.on_text = on_text
        self.on_error = on_error
        self.on_done = on_done
        self.inbox = AudioInbox()
        self.stream: Any | None = None
        self.worker: threading.Thread | None = None
        self._stopped = threading.Event()
        self._stop_lock = threading.Lock()
        self._context = ""

    def start(self) -> None:
        import sounddevice as sd

        sd.check_input_settings(
            device=self.device_index,
            channels=1,
            dtype="float32",
            samplerate=self.SAMPLE_RATE,
        )
        self.worker = threading.Thread(target=self._run, name=f"dictation-{self.token}", daemon=True)
        self.worker.start()
        try:
            self.stream = sd.InputStream(
                device=self.device_index,
                channels=1,
                samplerate=self.SAMPLE_RATE,
                dtype="float32",
                blocksize=self.BLOCK_SIZE,
                callback=self._audio_callback,
            )
            self.stream.start()
        except Exception:
            self.inbox.close()
            raise

    def _audio_callback(self, indata: np.ndarray, frames: int, timing: object, status: object) -> None:
        if self._stopped.is_set():
            return
        block = np.asarray(indata[:, 0], dtype=np.float32).copy()
        level = AudioChunker.rms(block)
        self.on_level(self.token, level)
        self.inbox.put(block)

    def stop(self) -> None:
        with self._stop_lock:
            if self._stopped.is_set():
                return
            self._stopped.set()
            stream = self.stream
            self.stream = None
            if stream is not None:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            self.inbox.close()

    def _run(self) -> None:
        segmenter = UtteranceSegmenter(
            sample_rate=self.SAMPLE_RATE,
            silence_seconds=0.6,
            pre_roll_seconds=0.2,
            minimum_speech_seconds=0.3,
        )
        try:
            while True:
                item = self.inbox.get()
                if item is _STOP:
                    tail = segmenter.flush()
                    if tail.size:
                        self._emit_transcript(tail)
                    break
                for utterance in segmenter.push(item):
                    self._emit_transcript(utterance)
        except Exception as error:
            self.on_error(self.token, error)
        finally:
            self.on_done(self.token)

    def _emit_transcript(self, audio: np.ndarray) -> None:
        transcript = transcribe_russian(
            self.model,
            self.model_lock,
            audio,
            previous_text=self._context,
        )
        if transcript:
            self._context = f"{self._context} {transcript}".strip()[-400:]
            self.on_text(self.token, transcript + " ")
