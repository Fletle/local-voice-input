from voice_input.app import build_device_menu_items


def test_device_menu_callbacks_have_pystray_compatible_signatures():
    selected = {"value": 1}
    chosen = []

    items = build_device_menu_items(
        [(1, "Mic A"), (2, "Mic B")],
        selected_device=lambda: selected["value"],
        on_select=chosen.append,
    )

    assert len(items) == 2
    assert items[0].checked is True
    items[1](None)
    assert chosen == [2]
