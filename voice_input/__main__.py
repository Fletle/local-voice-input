import ctypes
import sys
from ctypes import wintypes

from .app import TrayVoiceApp


_MUTEX_NAME = "Local\\LocalVoiceInputTray-v2"


def _single_instance() -> wintypes.HANDLE | None:
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Голосовой ввод уже запущен в трее.", "Voice Input", 0x40)
        return None
    return handle


def main() -> int:
    mutex = _single_instance()
    if mutex is None:
        return 0
    TrayVoiceApp().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
