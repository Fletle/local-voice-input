import ctypes
from ctypes import wintypes

import numpy as np
from PIL import Image


class _Size(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class _BlendFunction(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


class LayeredBitmapSurface:
    """Present premultiplied RGBA frames through native per-pixel alpha."""

    def __init__(self, hwnd: int, width: int, height: int) -> None:
        self.hwnd = wintypes.HWND(hwnd)
        self.width = width
        self.height = height
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._configure_api()

        self._screen_dc = self._user32.GetDC(None)
        self._memory_dc = self._gdi32.CreateCompatibleDC(self._screen_dc)
        info = _BitmapInfo()
        info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        self._bits = ctypes.c_void_p()
        self._bitmap = self._gdi32.CreateDIBSection(
            self._screen_dc, ctypes.byref(info), 0, ctypes.byref(self._bits), None, 0
        )
        if not self._screen_dc or not self._memory_dc or not self._bitmap or not self._bits.value:
            self.close()
            raise ctypes.WinError()
        self._previous_bitmap = self._gdi32.SelectObject(self._memory_dc, self._bitmap)

    def _configure_api(self) -> None:
        handle = ctypes.c_void_p
        self._user32.GetDC.argtypes = [wintypes.HWND]
        self._user32.GetDC.restype = handle
        self._user32.ReleaseDC.argtypes = [wintypes.HWND, handle]
        self._gdi32.CreateCompatibleDC.argtypes = [handle]
        self._gdi32.CreateCompatibleDC.restype = handle
        self._gdi32.CreateDIBSection.argtypes = [
            handle,
            ctypes.POINTER(_BitmapInfo),
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            handle,
            wintypes.DWORD,
        ]
        self._gdi32.CreateDIBSection.restype = handle
        self._gdi32.SelectObject.argtypes = [handle, handle]
        self._gdi32.SelectObject.restype = handle
        self._gdi32.DeleteObject.argtypes = [handle]
        self._gdi32.DeleteDC.argtypes = [handle]
        self._user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND,
            handle,
            ctypes.POINTER(wintypes.POINT),
            ctypes.POINTER(_Size),
            handle,
            ctypes.POINTER(wintypes.POINT),
            wintypes.COLORREF,
            ctypes.POINTER(_BlendFunction),
            wintypes.DWORD,
        ]
        self._user32.UpdateLayeredWindow.restype = wintypes.BOOL

    def present(self, image: Image.Image) -> None:
        if image.size != (self.width, self.height):
            raise ValueError("Layered frame size does not match the native surface")
        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        alpha = rgba[:, :, 3:4].astype(np.uint16)
        rgb = ((rgba[:, :, :3].astype(np.uint16) * alpha + 127) // 255).astype(np.uint8)
        bgra = np.empty_like(rgba)
        bgra[:, :, 0] = rgb[:, :, 2]
        bgra[:, :, 1] = rgb[:, :, 1]
        bgra[:, :, 2] = rgb[:, :, 0]
        bgra[:, :, 3] = rgba[:, :, 3]
        ctypes.memmove(self._bits.value, bgra.ctypes.data, bgra.nbytes)

        rect = wintypes.RECT()
        self._user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        destination = wintypes.POINT(rect.left, rect.top)
        source = wintypes.POINT(0, 0)
        size = _Size(self.width, self.height)
        blend = _BlendFunction(0, 0, 255, 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        if not self._user32.UpdateLayeredWindow(
            self.hwnd,
            self._screen_dc,
            ctypes.byref(destination),
            ctypes.byref(size),
            self._memory_dc,
            ctypes.byref(source),
            0,
            ctypes.byref(blend),
            2,  # ULW_ALPHA
        ):
            raise ctypes.WinError()

    def close(self) -> None:
        if getattr(self, "_memory_dc", None) and getattr(self, "_previous_bitmap", None):
            self._gdi32.SelectObject(self._memory_dc, self._previous_bitmap)
        if getattr(self, "_bitmap", None):
            self._gdi32.DeleteObject(self._bitmap)
            self._bitmap = None
        if getattr(self, "_memory_dc", None):
            self._gdi32.DeleteDC(self._memory_dc)
            self._memory_dc = None
        if getattr(self, "_screen_dc", None):
            self._user32.ReleaseDC(None, self._screen_dc)
            self._screen_dc = None
