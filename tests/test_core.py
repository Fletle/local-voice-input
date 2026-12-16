import numpy as np

from voice_input.core import (
    AudioChunker,
    TranscriptDeduplicator,
    UtteranceSegmenter,
    input_devices,
    level_to_scale,
    preferred_microphones,
)


def test_audio_chunker_emits_overlapping_chunks_and_flushes_tail():
    chunker = AudioChunker(sample_rate=10, chunk_seconds=1.0, overlap_seconds=0.2, minimum_seconds=0.3)

    assert chunker.push(np.arange(8, dtype=np.float32)) == []
    chunks = chunker.push(np.arange(8, 14, dtype=np.float32))

    assert len(chunks) == 1
    np.testing.assert_array_equal(chunks[0], np.arange(10, dtype=np.float32))
    np.testing.assert_array_equal(chunker.flush(), np.arange(8, 14, dtype=np.float32))


def test_audio_chunker_drops_quiet_chunks():
    chunker = AudioChunker(
        sample_rate=10,
        chunk_seconds=1.0,
        overlap_seconds=0.2,
        minimum_seconds=0.3,
        minimum_rms=0.05,
    )

    assert chunker.push(np.zeros(10, dtype=np.float32)) == []
    assert chunker.flush().size == 0


def test_transcript_deduplicator_removes_overlap_but_keeps_new_words():
    dedupe = TranscriptDeduplicator()

    assert dedupe.add("Привет, это проверка") == "Привет, это проверка"
    assert dedupe.add("это проверка русского текста") == "русского текста"


def test_transcript_deduplicator_ignores_exact_repeat():
    dedupe = TranscriptDeduplicator()

    assert dedupe.add("один два три") == "один два три"
    assert dedupe.add("один два три") == ""


def test_input_devices_filters_outputs_and_labels_duplicates():
    devices = [
        {"name": "Mic", "max_input_channels": 2, "hostapi": 0},
        {"name": "Speakers", "max_input_channels": 0, "hostapi": 0},
        {"name": "Mic", "max_input_channels": 1, "hostapi": 1},
    ]
    hostapis = [{"name": "MME"}, {"name": "WASAPI"}]

    result = input_devices(devices, hostapis)

    assert result == [(0, "Mic — MME"), (2, "Mic — WASAPI")]


def test_preferred_microphones_collapses_windows_duplicates_to_two_devices():
    devices = [
        {"name": "Microsoft Sound Mapper - Input", "max_input_channels": 2, "hostapi": 0},
        {"name": "Microphone (Wireless microphone", "max_input_channels": 2, "hostapi": 0},
        {"name": "Microphone Array (Built-in Audio)", "max_input_channels": 2, "hostapi": 0},
        {"name": "Microphone (Built-in Audio)", "max_input_channels": 2, "hostapi": 0},
        {"name": "Microphone (Wireless microphone)", "max_input_channels": 2, "hostapi": 1},
        {"name": "Microphone Array (Built-in Audio)", "max_input_channels": 2, "hostapi": 1},
        {"name": "Stereo Mix", "max_input_channels": 2, "hostapi": 1},
    ]
    hostapis = [{"name": "MME"}, {"name": "Windows DirectSound"}]

    result = preferred_microphones(devices, hostapis)

    assert result == [
        (1, "Беспроводной микрофон"),
        (2, "Встроенный микрофон"),
    ]


def test_level_to_scale_is_clamped_and_monotonic():
    values = [level_to_scale(level) for level in (0.0, 0.01, 0.05, 0.2, 1.0)]

    assert values[0] == 0.0
    assert values == sorted(values)
    assert values[-1] == 1.0


def test_utterance_segmenter_emits_only_after_a_real_pause():
    segmenter = UtteranceSegmenter(
        sample_rate=1000,
        silence_seconds=0.6,
        pre_roll_seconds=0.2,
        minimum_speech_seconds=0.3,
        minimum_rms=0.05,
    )
    silence = np.zeros(100, dtype=np.float32)
    speech = np.full(100, 0.2, dtype=np.float32)

    output = []
    output += segmenter.push(silence)
    output += segmenter.push(silence)
    for _ in range(5):
        output += segmenter.push(speech)
    for _ in range(4):
        output += segmenter.push(silence)
    assert output == []

    for _ in range(2):
        output += segmenter.push(silence)

    assert len(output) == 1
    assert np.isclose(np.max(output[0]), 0.2)
    assert output[0].size >= 1000


def test_utterance_segmenter_default_detects_a_quiet_microphone_phrase():
    segmenter = UtteranceSegmenter(
        sample_rate=1000,
        silence_seconds=0.6,
        pre_roll_seconds=0.2,
        minimum_speech_seconds=0.3,
    )
    quiet_speech = np.full(100, 0.002, dtype=np.float32)
    silence = np.zeros(100, dtype=np.float32)

    output = []
    for _ in range(4):
        output += segmenter.push(quiet_speech)
    for _ in range(6):
        output += segmenter.push(silence)

    assert len(output) == 1


def test_utterance_segmenter_flushes_spoken_tail_on_stop():
    segmenter = UtteranceSegmenter(
        sample_rate=1000,
        silence_seconds=0.6,
        pre_roll_seconds=0.2,
        minimum_speech_seconds=0.3,
        minimum_rms=0.05,
    )
    speech = np.full(100, 0.2, dtype=np.float32)
    for _ in range(4):
        assert segmenter.push(speech) == []

    tail = segmenter.flush()

    assert tail.size == 400
    assert segmenter.flush().size == 0


def test_utterance_segmenter_caps_continuous_speech_buffer():
    segmenter = UtteranceSegmenter(
        sample_rate=1000,
        silence_seconds=0.6,
        pre_roll_seconds=0.2,
        minimum_speech_seconds=0.3,
        maximum_utterance_seconds=1.0,
        minimum_rms=0.05,
    )
    speech = np.full(100, 0.2, dtype=np.float32)

    output = []
    for _ in range(10):
        output += segmenter.push(speech)

    assert len(output) == 1
    assert output[0].size == 1000
