import ctypes
import tkinter as tk
from ctypes import wintypes

from voice_input.app import VoiceOrb


def test_voice_orb_shows_and_hides_native_top_level_without_main_window():
    root = tk.Tk()
    root.withdraw()
    try:
        orb = VoiceOrb(root)
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        top_level = user32.GetAncestor(orb.hwnd, 2)

        orb.show()
        root.update()
        assert user32.IsWindowVisible(top_level)

        orb.hide()
        root.update()
        assert not user32.IsWindowVisible(top_level)
    finally:
        root.destroy()
