from pathlib import Path

import numpy as np

from voice_input.runtime import ConfigStore, SessionGate, load_whisper_model, warmup_audio


def test_session_gate_rejects_text_after_stop_or_new_session():
    gate = SessionGate()
    first = gate.start()
    assert gate.accepts(first)

    gate.stop()
    assert not gate.accepts(first)

    second = gate.start()
    assert gate.accepts(second)
    assert not gate.accepts(first)


def test_config_store_round_trips_selected_device(tmp_path: Path):
    store = ConfigStore(tmp_path / "config.json")

    assert store.load_device() is None
    store.save_device(17)
    assert store.load_device() == 17


def test_config_store_ignores_invalid_data(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text("not json", encoding="utf-8")

    assert ConfigStore(path).load_device() is None


def test_warmup_audio_is_non_silent_and_long_enough_to_run_decoder():
    audio = warmup_audio(sample_rate=16000, seconds=1.0)

    assert audio.shape == (16000,)
    assert audio.dtype == np.float32
    assert np.sqrt(np.mean(np.square(audio))) > 0.01


def test_model_loader_falls_back_when_gpu_fails_during_first_inference():
    calls = []

    class FakeModel:
        def __init__(self, device):
            self.device = device

        def transcribe(self, audio, **kwargs):
            if self.device == "cuda":
                raise RuntimeError("missing CUDA DLL")
            return iter(()), object()

    def factory(name, *, device, compute_type):
        calls.append((name, device, compute_type))
        return FakeModel(device)

    model, label = load_whisper_model(factory, np.zeros(1600, dtype=np.float32))

    assert model.device == "cpu"
    assert label == "CPU"
    assert calls == [
        ("large-v3-turbo", "cuda", "float16"),
        ("large-v3-turbo", "cpu", "int8"),
    ]
