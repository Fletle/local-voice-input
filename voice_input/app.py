import ctypes
import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from typing import Any

import pystray
import sounddevice as sd
from pynput import keyboard

from .core import level_to_scale, preferred_microphones
from .layered import LayeredBitmapSurface
from .runtime import ConfigStore, SessionGate, load_whisper_model, warmup_audio
from .session import DictationSession
from .visuals import make_tray_icon, render_voice_orb
from .wininput import send_unicode_text


HOTKEY = "<ctrl>+<alt>+<space>"
APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LocalVoiceInput"
CONFIG_PATH = APP_DATA / "config.json"
LOG_PATH = APP_DATA / "voice-input.log"
_DLL_HANDLES: list[Any] = []


def build_device_menu_items(devices, selected_device, on_select):
    def action_for(selected_index):
        def choose(icon, item):
            on_select(selected_index)

        return choose

    def checked_for(selected_index):
        def is_checked(item):
            return selected_device() == selected_index

        return is_checked

    return [
        pystray.MenuItem(
            label,
            action_for(index),
            checked=checked_for(index),
            radio=True,
        )
        for index, label in devices
    ]


class VoiceOrb:
    """Non-activating transparent overlay animated by microphone RMS."""

    WIDTH = 132
    HEIGHT = 132
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.configure(bg="#000000")
        self.window.attributes("-topmost", True)
        x = (self.window.winfo_screenwidth() - self.WIDTH) // 2
        y = self.window.winfo_screenheight() - self.HEIGHT - 92
        self.window.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")
        self.visible = False
        self.target_level = 0.0
        self.display_level = 0.0
        self.phase = 0.0
        self.window.update_idletasks()
        self._make_non_activating()
        self.surface = LayeredBitmapSurface(self.hwnd, self.WIDTH, self.HEIGHT)
        self._native_hide()
        self._animate()

    @property
    def hwnd(self) -> int:
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        child = wintypes.HWND(self.window.winfo_id())
        top_level = user32.GetAncestor(child, 2)  # GA_ROOT: Tk's native wrapper window
        return int(top_level or child.value or 0)

    def _make_non_activating(self) -> None:
        user32 = ctypes.windll.user32
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_style.argtypes = [wintypes.HWND, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t
        style = get_style(self.hwnd, -20)
        set_style(self.hwnd, -20, style | 0x00000080 | 0x08000000)  # TOOLWINDOW | NOACTIVATE
        self._reset_layered_style()

    def _reset_layered_style(self) -> None:
        user32 = ctypes.windll.user32
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_style.argtypes = [wintypes.HWND, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t
        layered = 0x00080000
        style = get_style(self.hwnd, -20)
        if style & layered:
            set_style(self.hwnd, -20, style & ~layered)
        set_style(self.hwnd, -20, style | layered)

    def _native_hide(self) -> None:
        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.ShowWindow(self.hwnd, 0)

    def show(self) -> None:
        self.visible = True
        self.target_level = 0.0
        # Tk calls SetLayeredWindowAttributes during its own window lifecycle.
        # Reset the style immediately before the first UpdateLayeredWindow call.
        self._reset_layered_style()
        self._draw()
        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
        user32.SetWindowPos(
            self.hwnd,
            wintypes.HWND(-1),
            0,
            0,
            0,
            0,
            0x0001 | 0x0002 | 0x0010 | 0x0040,
        )

    def hide(self) -> None:
        self.visible = False
        self.target_level = 0.0
        self.display_level = 0.0
        self._native_hide()

    def set_level(self, rms: float) -> None:
        self.target_level = level_to_scale(rms)

    def _animate(self) -> None:
        if self.visible:
            self.display_level += (self.target_level - self.display_level) * 0.28
            self.target_level *= 0.91
            self.phase += 0.24 + self.display_level * 0.28
            self._draw()
        self.root.after(33, self._animate)

    def _draw(self) -> None:
        image = render_voice_orb(level=self.display_level, phase=self.phase, size=self.WIDTH)
        self.surface.present(image)

    def close(self) -> None:
        self.surface.close()


class TrayVoiceApp:
    def __init__(self) -> None:
        APP_DATA.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=LOG_PATH,
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
        )
        self.root = tk.Tk()
        self.root.withdraw()
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.gate = SessionGate()
        self.config = ConfigStore(CONFIG_PATH)
        self.model: Any | None = None
        self.model_label = ""
        self.model_lock = threading.Lock()
        self.session: DictationSession | None = None
        self.listening = False
        self.exiting = False
        self.status = "Загрузка русской модели…"
        self.orb = VoiceOrb(self.root)

        raw_devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        self.devices = preferred_microphones(raw_devices, hostapis)
        available = {index for index, _ in self.devices}
        saved = self.config.load_device(self.devices)
        default_input = int(sd.default.device[0]) if sd.default.device[0] is not None else -1
        self.device_index = saved if saved in available else default_input
        if self.device_index not in available and self.devices:
            self.device_index = self.devices[0][0]
        self.device_label = next((label for index, label in self.devices if index == self.device_index), None)

        self.tray = pystray.Icon("LocalVoiceInput", make_tray_icon(), "Голосовой ввод", self._build_menu())
        threading.Thread(target=self.tray.run, name="tray", daemon=True).start()
        self._start_hotkey()
        threading.Thread(target=self._load_model, name="model-loader", daemon=True).start()
        self.root.after(25, self._poll_events)

    def _build_menu(self) -> pystray.Menu:
        device_items = build_device_menu_items(
            self.devices,
            selected_device=lambda: self.device_index,
            on_select=lambda index: self.events.put(("device", index)),
        )
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: "Остановить диктовку" if self.listening else "Начать диктовку",
                lambda icon, item: self.events.put(("toggle",)),
                enabled=lambda item: self.model is not None,
                default=True,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Устройство ввода", pystray.Menu(*device_items)),
            pystray.MenuItem(lambda item: self.status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda icon, item: self.events.put(("exit",))),
        )

    def _start_hotkey(self) -> None:
        hotkey = keyboard.HotKey(
            keyboard.HotKey.parse(HOTKEY),
            lambda: self.events.put(("toggle",)),
        )

        def canonical(callback):
            return lambda key: callback(self.listener.canonical(key))

        self.listener = keyboard.Listener(
            on_press=canonical(hotkey.press),
            on_release=canonical(hotkey.release),
        )
        self.listener.daemon = True
        self.listener.start()

    def _load_model(self) -> None:
        try:
            _configure_cuda_dlls()
            from faster_whisper import WhisperModel

            model, label = load_whisper_model(WhisperModel, warmup_audio())
            self.events.put(("model-ready", model, label))
        except Exception as error:
            logging.exception("Model loading failed")
            self.events.put(("model-error", error))

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        if not self.exiting:
            self.root.after(25, self._poll_events)

    def _handle_event(self, event: tuple[Any, ...]) -> None:
        kind = event[0]
        if kind == "toggle":
            self.toggle()
        elif kind == "device":
            self.select_device(int(event[1]))
        elif kind == "model-ready":
            self.model, self.model_label = event[1], str(event[2])
            logging.info("Model ready on %s", self.model_label)
            self._set_status(f"Готово · {self.model_label} · Ctrl+Alt+Space")
            self._notify("Голосовой ввод готов", f"Русский Whisper работает на {self.model_label}")
        elif kind == "model-error":
            self._set_status("Ошибка загрузки модели")
            self.tray.icon = make_tray_icon(error=True)
            self._notify("Не удалось загрузить модель", str(event[1]))
        elif kind == "level":
            token, level = int(event[1]), float(event[2])
            if self.gate.accepts(token):
                self.orb.set_level(level)
        elif kind == "text":
            token, text = int(event[1]), str(event[2])
            if self.gate.accepts(token) and not send_unicode_text(text):
                self._set_status("Windows заблокировал ввод текста")
                self._notify("Текст не вставлен", "Попробуй обычное, не администраторское окно")
        elif kind == "session-error":
            token, error = int(event[1]), event[2]
            if self.gate.accepts(token):
                logging.error(
                    "Dictation failed",
                    exc_info=(type(error), error, error.__traceback__),
                )
                self._stop_visuals()
                self.gate.stop()
                self._set_status("Ошибка микрофона или распознавания")
                self._notify("Диктовка остановлена", str(error))
        elif kind == "session-done":
            token = int(event[1])
            if self.session is not None and self.session.token == token:
                self.session = None
                if not self.listening:
                    self.gate.stop()
                    self._set_status(f"Готово · {self.model_label} · Ctrl+Alt+Space")
        elif kind == "exit":
            self.exit()

    def toggle(self) -> None:
        if self.listening:
            self.stop_dictation()
        else:
            self.start_dictation()

    def start_dictation(self) -> None:
        if self.model is None:
            self._notify("Модель ещё загружается", "Подожди уведомление о готовности")
            return
        try:
            # PortAudio caches Windows device indices until reinitialized after hotplug.
            sd._terminate()
            sd._initialize()
            self.devices = preferred_microphones(sd.query_devices(), sd.query_hostapis())
            self.device_index = next(
                (index for index, label in self.devices if label == self.device_label), -1
            )
            if self.device_label is None and self.devices:
                self.device_index, self.device_label = self.devices[0]
            self.tray.menu = self._build_menu()
            self.tray.update_menu()
        except Exception as error:
            logging.exception("Refreshing microphones failed")
            self._notify("Микрофон недоступен", str(error))
            return
        if self.device_index < 0:
            self._notify("Нет микрофона", "Выбранный микрофон отключён. Подключи его или выбери другой в трее.")
            return
        self.config.save_device(self.device_index, self.device_label)

        token = self.gate.start()
        session = DictationSession(
            token=token,
            model=self.model,
            model_lock=self.model_lock,
            device_index=self.device_index,
            on_level=lambda tok, value: self.events.put(("level", tok, value)),
            on_text=lambda tok, text: self.events.put(("text", tok, text)),
            on_error=lambda tok, error: self.events.put(("session-error", tok, error)),
            on_done=lambda tok: self.events.put(("session-done", tok)),
        )
        self.session = session
        try:
            session.start()
        except Exception as error:
            logging.exception("Opening microphone failed on input device %s", self.device_index)
            self.session = None
            self.gate.stop()
            self._set_status("Не удалось открыть выбранный микрофон")
            self._notify("Микрофон недоступен", str(error))
            return

        self.listening = True
        self.orb.show()
        self.tray.icon = make_tray_icon(active=True)
        logging.info("Dictation started on input device %s", self.device_index)
        self._set_status("Слушаю · Ctrl+Alt+Space чтобы остановить")

    def stop_dictation(self) -> None:
        if not self.listening:
            return
        self.listening = False
        self._stop_visuals()
        logging.info("Dictation stop requested")
        self._set_status("Завершаю последнюю фразу…")
        if self.session is not None:
            try:
                self.session.stop()
            except Exception as error:
                logging.exception("Stopping microphone failed")
                self._notify("Ошибка остановки микрофона", str(error))

    def _stop_visuals(self) -> None:
        self.listening = False
        self.orb.hide()
        self.tray.icon = make_tray_icon(active=False)
        self.tray.update_menu()

    def select_device(self, index: int) -> None:
        if index not in {device_index for device_index, _ in self.devices}:
            return
        if self.listening:
            self.stop_dictation()
        self.device_index = index
        label = next(label for device_index, label in self.devices if device_index == index)
        self.device_label = label
        self.config.save_device(index, label)
        self._set_status(f"Микрофон: {label}")
        self._notify("Устройство ввода выбрано", label)

    def _set_status(self, status: str) -> None:
        self.status = status
        try:
            self.tray.update_menu()
        except Exception:
            pass

    def _notify(self, title: str, message: str) -> None:
        try:
            self.tray.notify(message, title)
        except Exception:
            logging.info("Notification: %s — %s", title, message)

    def exit(self) -> None:
        self.exiting = True
        self.gate.stop()
        if self.session is not None:
            try:
                self.session.stop()
            except Exception:
                logging.exception("Session shutdown failed")
        try:
            self.listener.stop()
        except Exception:
            pass
        self.orb.hide()
        self.orb.close()
        self.tray.stop()
        self.root.quit()

    def run(self) -> None:
        self.root.mainloop()


def _configure_cuda_dlls() -> None:
    site_packages = Path(sys.prefix) / "Lib" / "site-packages"
    candidates = [
        site_packages / "nvidia" / "cublas" / "bin",
        site_packages / "nvidia" / "cudnn" / "bin",
        site_packages / "nvidia" / "cuda_nvrtc" / "bin",
    ]
    for directory in candidates:
        if not directory.is_dir():
            continue
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            _DLL_HANDLES.append(os.add_dll_directory(directory))
