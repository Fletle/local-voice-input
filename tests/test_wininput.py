import ctypes

from voice_input.wininput import INPUT, build_unicode_inputs, utf16_code_units


def test_input_structure_matches_native_windows_size():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28

    assert ctypes.sizeof(INPUT) == expected


def test_utf16_code_units_support_cyrillic_and_surrogate_pairs():
    assert utf16_code_units("Я") == [0x42F]
    assert utf16_code_units("🙂") == [0xD83D, 0xDE42]


def test_unicode_input_builds_key_down_and_key_up_per_code_unit():
    events = build_unicode_inputs("Да")

    assert len(events) == 4
    assert [event.union.ki.wScan for event in events] == [ord("Д"), ord("Д"), ord("а"), ord("а")]
    assert events[0].union.ki.dwFlags != events[1].union.ki.dwFlags


def test_empty_text_builds_no_input_events():
    assert build_unicode_inputs("") == []
