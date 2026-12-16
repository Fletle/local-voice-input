import threading

import numpy as np

from voice_input.session import AudioInbox, DictationSession, transcribe_russian


def test_audio_inbox_drops_oldest_block_when_full():
    inbox = AudioInbox(max_blocks=2)

    inbox.put(np.array([1], dtype=np.float32))
    inbox.put(np.array([2], dtype=np.float32))
    inbox.put(np.array([3], dtype=np.float32))

    np.testing.assert_array_equal(inbox.get(), np.array([2], dtype=np.float32))
    np.testing.assert_array_equal(inbox.get(), np.array([3], dtype=np.float32))


def test_transcribe_russian_uses_quality_settings_and_previous_context():
    captured = {}

    class Segment:
        def __init__(self, text):
            self.text = text

    class Model:
        def transcribe(self, audio, **kwargs):
            captured.update(kwargs)
            return iter((Segment(" Привет "), Segment(" мир "))), object()

    result = transcribe_russian(
        Model(),
        threading.Lock(),
        np.ones(16000, dtype=np.float32),
        previous_text="До этого речь шла о косметической химии",
    )

    assert result == "Привет мир"
    assert captured["language"] == "ru"
    assert captured["beam_size"] == 5
    assert captured["condition_on_previous_text"] is True
    assert captured["initial_prompt"] == "До этого речь шла о косметической химии"
    assert captured["without_timestamps"] is True


def test_dictation_session_carries_recognized_context_between_phrases():
    prompts = []
    outputs = iter(("Первая фраза", "Вторая фраза"))
    typed = []

    class Segment:
        def __init__(self, text):
            self.text = text

    class Model:
        def transcribe(self, audio, **kwargs):
            prompts.append(kwargs["initial_prompt"])
            return iter((Segment(next(outputs)),)), object()

    session = DictationSession(
        token=1,
        model=Model(),
        model_lock=threading.Lock(),
        device_index=0,
        on_level=lambda *args: None,
        on_text=lambda token, text: typed.append(text),
        on_error=lambda *args: None,
        on_done=lambda *args: None,
    )

    session._emit_transcript(np.ones(16000, dtype=np.float32))
    session._emit_transcript(np.ones(16000, dtype=np.float32))

    assert prompts == [None, "Первая фраза"]
    assert typed == ["Первая фраза ", "Вторая фраза "]


def test_stop_closes_stream_and_inbox_even_when_driver_stop_fails():
    class BrokenStream:
        closed = False

        def stop(self):
            raise RuntimeError("driver failed")

        def close(self):
            self.closed = True

    session = DictationSession(
        token=1,
        model=object(),
        model_lock=threading.Lock(),
        device_index=0,
        on_level=lambda *args: None,
        on_text=lambda *args: None,
        on_error=lambda *args: None,
        on_done=lambda *args: None,
    )
    stream = BrokenStream()
    session.stream = stream

    session.stop()

    assert stream.closed
    assert session.stream is None
    assert session.inbox.get() is not None
