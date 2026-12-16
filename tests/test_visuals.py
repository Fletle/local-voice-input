from voice_input.visuals import make_tray_icon, render_voice_orb


def test_tray_icon_has_windows_tray_size_and_changes_when_active():
    idle = make_tray_icon(active=False)
    active = make_tray_icon(active=True)

    assert idle.size == (64, 64)
    assert idle.mode == "RGBA"
    assert idle.tobytes() != active.tobytes()


def test_voice_orb_is_supersampled_with_antialiased_transparent_edges():
    quiet = render_voice_orb(level=0.0, phase=0.0)
    speaking = render_voice_orb(level=0.8, phase=1.2)

    assert quiet.size == (132, 132)
    assert quiet.mode == "RGBA"
    alpha_values = set(quiet.getchannel("A").get_flattened_data())
    assert 0 in alpha_values
    assert 255 in alpha_values
    assert any(0 < alpha < 255 for alpha in alpha_values)
    assert quiet.tobytes() != speaking.tobytes()
