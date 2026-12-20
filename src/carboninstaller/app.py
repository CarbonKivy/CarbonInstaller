from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import sys
import threading
import weakref
from pathlib import Path

os.environ.setdefault("KIVY_NO_FILELOG", "1")
os.environ.setdefault("KIVY_NO_CONFIG", "1")
os.environ.setdefault("KIVY_NO_ARGS", "1")


if platform.system() == "Windows":
    user32 = ctypes.windll.user32
    try:
        # Must run before importing Kivy/SDL2 so metrics and window sizing use true monitor DPI.
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            raise OSError("SetProcessDpiAwarenessContext failed")
    except Exception:
        try:
            if hasattr(ctypes.windll.shcore, "SetProcessDpiAwareness"):
                try:
                    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
                except Exception:
                    ctypes.windll.shcore.SetProcessDpiAwareness(1)
            else:
                user32.SetProcessDPIAware()
        except Exception:
            pass

    try:
        user32.GetDpiForSystem.argtypes = []
        user32.GetDpiForSystem.restype = ctypes.c_uint
        sys_dpi = user32.GetDpiForSystem() or 96
    except Exception:
        sys_dpi = 96
    # Ensure Kivy initializes Metrics with real DPI even when window_state="hidden".
    os.environ.setdefault("KIVY_DPI", str(sys_dpi))
    os.environ.setdefault("KIVY_METRICS_DENSITY", f"{sys_dpi / 96.0:g}")

sys.path.insert(0, os.path.dirname(__file__))

from kivy.config import Config
from kivy.resources import resource_add_path

resource_add_path(os.path.dirname(__file__))


Config.set("graphics", "window_state", "hidden")
Config.set("graphics", "maxfps", "60")
Config.set("graphics", "vsync", "1")
Config.set("graphics", "multisamples", "4")
Config.set("graphics", "width", "860")
Config.set("graphics", "height", "560")
Config.set("graphics", "minimum_width", "720")
Config.set("graphics", "minimum_height", "480")
Config.set("graphics", "resizable", "1")
Config.set("graphics", "borderless", "0")
Config.set("graphics", "fullscreen", "0")
Config.set("input", "mouse", "mouse,multitouch_on_demand")

import registers  # noqa: E402, F401
from carbonkivy.app import CarbonApp
from carbonkivy.uix.fileuploader import CFileUploader
from carbonkivy.uix.notification import CNotificationToast
from carbonkivy.uix.screen import CScreen
from carbonkivy.uix.screenmanager import CScreenManager
from carbonkivy.utils import update_system_ui
from kivy.clock import Clock, mainthread
from kivy.core.window import Window
from kivy.logger import Logger
from kivy.properties import ObjectProperty
from libs.config_handler import config_handler
from libs.installer_engine import launch_installed_app
from libs.metadata import parse_installer_args
from libs.native_frame import NativeFrame
from Model.installer_model import InstallerModel
from View.base_screen import BanLayout, LoadingLayout

Clock.max_iteration = 60


class UI(CScreenManager):
    pass


class MainScreen(CScreen):
    pass


class CarbonInstaller(CarbonApp):

    installer_model = ObjectProperty(None, allownone=True)

    def __init__(self, cli_args=None, **kwargs) -> None:
        self.cli_args = cli_args or parse_installer_args([])
        self.defaults = False
        self._finishing = False
        self._folder_picker_open = False
        self.theme = config_handler.get("theme", "Gray100")
        self.native_frame = NativeFrame(border_width=5, min_width=720, min_height=480)
        super().__init__(**kwargs)
        self.title = "CarbonInstaller"
        self.load_all_kv_files(os.path.join(self.directory, "View"))
        self.file_uploader = CFileUploader(
            filters={"Installer Metadata": ["metadata.toml", "*.toml"]}
        )
        self.file_uploader.bind(file=self._on_bundle_file_selected)
        self.manager_screens = UI()
        self.notification = CNotificationToast()
        self.loading_layout = LoadingLayout()
        self.ban_layout = BanLayout()

    def on_theme(self, *args) -> None:
        config_handler.update({"theme": self.theme})
        super(CarbonApp, self).on_theme(*args)
        self.apply_styles()

    def toggle_theme(self, *args) -> None:
        self.theme = "White" if self.theme in ("Gray90", "Gray100") else "Gray100"

    def apply_styles(self, *args) -> None:
        Window.clearcolor = self.background
        icon_style = "Dark" if self.theme in ("White", "Gray10") else "Light"
        update_system_ui(
            self.background, self.background, icon_style=icon_style, pad_nav=True
        )

    def build(self) -> MainScreen:
        self.installer_model = InstallerModel()
        self.installer_model.load_initial_bundle(
            explicit_metadata=self.cli_args.metadata,
            explicit_payload=self.cli_args.payload,
            bundle_dir=self.cli_args.bundle_dir,
        )
        self.installer_model.add_observer(self)

        if self.installer_model.bundle is not None:
            self.title = f"{self.installer_model.app_name} Setup"
            if self.installer_model.bundle.icon_path is not None:
                icon_p = self.installer_model.bundle.icon_path
                if platform.system() != "Windows" or icon_p.suffix.lower() != ".ico":
                    self.icon = str(icon_p)

        self.main_screen = MainScreen(name="main screen")
        self.apply_styles()
        self._center_window()
        return self.main_screen

    def _center_window(self) -> None:
        if platform.system() != "Windows":
            return
        try:
            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            Window.left = max(0, (sw - Window.width) // 2)
            Window.top = max(0, (sh - Window.height) // 2)
        except Exception:
            pass

    def generate_application_screens(self) -> None:
        import View.screens

        screens = View.screens.screens
        for name_screen, cfg in screens.items():
            view = cfg["object"](view_model=self.installer_model)
            self.installer_model.add_observer(view)
            view.manager_screens = self.manager_screens
            view.name = name_screen
            self.manager_screens.add_widget(view)

    def on_start(self) -> None:
        self.generate_application_screens()
        if "content_area" in self.main_screen.ids:
            self.main_screen.ids.content_area.add_widget(self.manager_screens)
        if "step_indicator" in self.main_screen.ids:
            self.main_screen.ids.step_indicator.view_model = self.installer_model
            self.manager_screens.bind(
                current=lambda _inst, val: self._sync_steps(val)
            )
            self._sync_steps(self.manager_screens.current)
        if "toolbar" in self.main_screen.ids:
            self.main_screen.ids.toolbar.view_model = self.installer_model
        self.model_is_changed()
        if platform.system() == "Windows":
            self.native_frame.apply()
            self._apply_window_icon()
        Clock.schedule_once(lambda _dt: self.native_frame.show(), 0)

    def _apply_window_icon(self, _dt=None) -> None:
        """Apply .ico directly via Win32 WM_SETICON so taskbar/Alt-Tab previews show the app icon."""
        if platform.system() != "Windows":
            return
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32_local = ctypes.windll.user32

        user32_local.GetActiveWindow.restype = wintypes.HWND
        user32_local.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32_local.FindWindowW.restype = wintypes.HWND
        user32_local.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32_local.GetSystemMetrics.restype = ctypes.c_int
        user32_local.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32_local.LoadImageW.restype = wintypes.HANDLE
        user32_local.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        hwnd = (
            self.native_frame.get_hwnd()
            or user32_local.FindWindowW(None, self.title)
        )
        if not hwnd:
            Clock.schedule_once(self._apply_window_icon, 0.05)
            return

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        cx_small = user32_local.GetSystemMetrics(49) or 16
        cy_small = user32_local.GetSystemMetrics(50) or 16
        cx_big = user32_local.GetSystemMetrics(11) or 32
        cy_big = user32_local.GetSystemMetrics(12) or 32

        icon_path = (
            self.installer_model.bundle.icon_path
            if self.installer_model and self.installer_model.bundle
            else None
        )
        h_small = None
        h_big = None
        if icon_path is not None and icon_path.suffix.lower() == ".ico" and icon_path.is_file():
            h_small = user32_local.LoadImageW(
                None, str(icon_path), IMAGE_ICON, cx_small, cy_small, LR_LOADFROMFILE
            )
            h_big = user32_local.LoadImageW(
                None, str(icon_path), IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE
            )

        if not h_small or not h_big:
            hinst = kernel32.GetModuleHandleW(None)
            res_id = ctypes.cast(ctypes.c_void_p(1), wintypes.LPCWSTR)
            if not h_small:
                h_small = user32_local.LoadImageW(
                    hinst, res_id, IMAGE_ICON, cx_small, cy_small, 0
                )
            if not h_big:
                h_big = user32_local.LoadImageW(
                    hinst, res_id, IMAGE_ICON, cx_big, cy_big, 0
                )

        if h_small:
            self._hicon_small = h_small
            user32_local.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        if h_big:
            self._hicon_big = h_big
            user32_local.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)

    def _sync_steps(self, current_screen: str) -> None:
        if "step_indicator" in self.main_screen.ids:
            self.main_screen.ids.step_indicator.current_screen = current_screen
            self.main_screen.ids.step_indicator.model_is_changed()

    def model_is_changed(self, *args) -> None:
        if not self.installer_model:
            return
        if self.installer_model.bundle is not None:
            self.title = f"{self.installer_model.app_name} Setup"
        if "step_indicator" in self.main_screen.ids:
            self.main_screen.ids.step_indicator.model_is_changed()
        if "toolbar" in self.main_screen.ids:
            self.main_screen.ids.toolbar.model_is_changed()

    def referrer(self, destination: str) -> None:
        if self.manager_screens.current != destination:
            self.manager_screens.current = destination

    def notify(
        self,
        title: str = "",
        subtitle: str = "",
        status: str = "Info",
        time_caption_enabled: bool = True,
        *args,
    ) -> None:
        self.notification.title = title
        self.notification.subtitle = subtitle
        self.notification.status = status
        self.notification.time_caption_enabled = time_caption_enabled
        self.notification.open()

    def _on_bundle_file_selected(self, _instance, value: str | None) -> None:
        if not value or not self.installer_model:
            return
        folder = Path(value).parent
        ok = self.installer_model.load_bundle_from_dir(folder)
        if ok:
            self.notify(
                title="Bundle Loaded",
                subtitle=f"{self.installer_model.app_name} {self.installer_model.app_version}",
                status="Success",
            )
        else:
            self.notify(
                title="Invalid Bundle",
                subtitle=self.installer_model.bundle_error,
                status="Error",
            )

    def _pick_directory_windows(
        self, title: str, initial_dir: str = "", hwnd_owner: int | None = None
    ) -> str | None:
        """Open a native Win32 folder picker (SHBrowseForFolderW) without tkinter."""
        from ctypes import wintypes

        class BROWSEINFOW(ctypes.Structure):
            _fields_ = [
                ("hwndOwner", wintypes.HWND),
                ("pidlRoot", ctypes.c_void_p),
                ("pszDisplayName", wintypes.LPWSTR),
                ("lpszTitle", wintypes.LPCWSTR),
                ("ulFlags", wintypes.UINT),
                ("lpfn", ctypes.c_void_p),
                ("lParam", wintypes.LPARAM),
                ("iImage", ctypes.c_int),
            ]

        BFFM_INITIALIZED = 1
        BFFM_SETSELECTIONW = 0x0400 + 103
        BIF_RETURNONLYFSDIRS = 0x00000001
        BIF_USENEWUI = 0x00000050
        COINIT_APARTMENTTHREADED = 0x2

        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        user32_local = ctypes.windll.user32

        shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BROWSEINFOW)]
        shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
        shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        user32_local.GetActiveWindow.restype = wintypes.HWND
        user32_local.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]

        hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        com_initialized = hr in (0, 1)  # S_OK or S_FALSE
        try:
            display_buf = ctypes.create_unicode_buffer(260)
            init_buf = None
            cb = None
            bi = BROWSEINFOW()
            bi.hwndOwner = hwnd_owner
            bi.pszDisplayName = ctypes.cast(display_buf, wintypes.LPWSTR)
            bi.lpszTitle = title
            bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_USENEWUI

            if initial_dir and Path(initial_dir).is_dir():
                init_buf = ctypes.create_unicode_buffer(initial_dir)
                BFFCALLBACK = ctypes.WINFUNCTYPE(
                    ctypes.c_int,
                    wintypes.HWND,
                    wintypes.UINT,
                    wintypes.LPARAM,
                    wintypes.LPARAM,
                )

                def _callback(hwnd, msg, _lparam, data):
                    if msg == BFFM_INITIALIZED and data:
                        user32_local.SendMessageW(hwnd, BFFM_SETSELECTIONW, 1, data)
                    return 0

                cb = BFFCALLBACK(_callback)
                bi.lpfn = ctypes.cast(cb, ctypes.c_void_p)
                bi.lParam = ctypes.cast(init_buf, ctypes.c_void_p).value

            pidl = shell32.SHBrowseForFolderW(ctypes.byref(bi))
            if not pidl:
                return None
            try:
                path_buf = ctypes.create_unicode_buffer(32768)
                if shell32.SHGetPathFromIDListW(pidl, path_buf):
                    return path_buf.value or None
                return None
            finally:
                ole32.CoTaskMemFree(pidl)
        finally:
            if com_initialized:
                ole32.CoUninitialize()

    def _pick_directory_async(self, title: str, initial_dir: str, on_selected) -> None:
        if self._folder_picker_open:
            return
        self._folder_picker_open = True

        hwnd_owner = (
            user32.GetActiveWindow() if platform.system() == "Windows" else None
        )

        def _worker() -> None:
            chosen = None
            error: Exception | None = None
            try:
                if platform.system() == "Windows":
                    chosen = self._pick_directory_windows(
                        title, initial_dir, hwnd_owner=hwnd_owner
                    )
                else:
                    import tkinter as tk
                    from tkinter import filedialog

                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    chosen = filedialog.askdirectory(
                        title=title, initialdir=initial_dir or os.path.expanduser("~")
                    ) or None
                    root.destroy()
            except Exception as exc:
                error = exc

            def _done(_dt) -> None:
                self._folder_picker_open = False
                if error is not None:
                    Logger.warning(f"CarbonInstaller: Directory picker unavailable: {error}")
                    self.notify(
                        title="Folder Picker Unavailable",
                        subtitle="Enter the path directly in the text field.",
                        status="Warning",
                    )
                elif chosen:
                    on_selected(chosen)

            Clock.schedule_once(_done, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def browse_for_bundle(self) -> None:
        """Select a bundle by picking its metadata.toml via CarbonKivy's CFileUploader."""
        self.file_uploader.upload_file(
            filters={"Installer Metadata": ["metadata.toml", "*.toml"]}
        )

    def browse_for_install_dir(self) -> None:
        if not self.installer_model:
            return

        def _apply(folder: str) -> None:
            if self.installer_model:
                self.installer_model.install_dir = folder
                self.installer_model.notify_observers("options screen")

        self._pick_directory_async(
            "Select installation directory",
            self.installer_model.install_dir,
            _apply,
        )

    def open_install_folder(self) -> None:
        if not self.installer_model or not self.installer_model.result:
            return
        target = self.installer_model.result.install_dir
        if not target.exists():
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as exc:
            Logger.error(f"CarbonInstaller: Failed to open folder: {exc}")

    def finish_installer(self) -> None:
        if self._finishing:
            return
        self._finishing = True
        model = self.installer_model
        if model and model.launch_on_finish and model.result and model.result.launcher_path:
            exe = model.result.launcher_path
            if exe.is_file():
                args = [str(exe)]
                if exe.name in ("pythonw.exe", "python.exe") and model.bundle:
                    args.extend(["-m", model.bundle.app.entrypoint])
                app_requires_admin = bool(
                    model.bundle and model.bundle.installer.require_admin
                )
                try:
                    launch_installed_app(
                        args,
                        cwd=model.result.install_dir,
                        require_admin=app_requires_admin,
                    )
                except Exception as exc:
                    Logger.error(f"CarbonInstaller: Failed to launch app: {exc}")
        self.stop()

    def close_window(self, *args) -> None:
        if self.installer_model and self.installer_model.installing:
            self.installer_model.cancel_install()
        self.stop()

    def minimize_window(self, *args) -> None:
        if platform.system() == "Windows":
            hwnd = user32.GetActiveWindow()
            user32.ShowWindow(hwnd, 6)
        else:
            Window.minimize()

    def toggle_maximize(self, *args) -> None:
        btn_max = None
        if "toolbar" in self.main_screen.ids:
            btn_max = self.main_screen.ids.toolbar.ids.get("btn_max")
        if platform.system() == "Windows":
            hwnd = user32.GetActiveWindow()
            if user32.IsZoomed(hwnd):
                user32.ShowWindow(hwnd, 9)
                if btn_max:
                    btn_max.icon = "maximize"
            else:
                user32.ShowWindow(hwnd, 3)
                if btn_max:
                    btn_max.icon = "copy"
            Clock.schedule_once(lambda _dt: Window.canvas.ask_update(), 0.05)
        else:
            if Window.fullscreen:
                Window.fullscreen = False
                if btn_max:
                    btn_max.icon = "maximize"
            else:
                Window.maximize()
                if btn_max:
                    btn_max.icon = "copy"

    @mainthread
    def ban_state(self, state: bool = False, master: object = Window, *args) -> None:
        try:
            if state and not getattr(master, "ban_layout", None):
                master.ban_layout = BanLayout()
                _ref = weakref.ref(master.ban_layout)
                master.add_widget(master.ban_layout)
                _ref = None
            elif not state and getattr(master, "ban_layout", None):
                master.remove_widget(master.ban_layout)
                master.ban_layout = None
        except Exception:
            pass

    @mainthread
    def loading_state(
        self, state: bool = False, master: object = Window, *args
    ) -> None:
        try:
            if state and not getattr(master, "loading_layout", None):
                master.loading_layout = LoadingLayout()
                _ref = weakref.ref(master.loading_layout)
                master.add_widget(master.loading_layout)
                _ref = None
            elif not state and getattr(master, "loading_layout", None):
                master.remove_widget(master.loading_layout)
                master.loading_layout = None
        except Exception as exc:
            Logger.error(f"CarbonInstaller: Loading state error: {exc}")


def main(*args) -> None:
    cli_args = parse_installer_args(list(args) if args else None)
    CarbonInstaller(cli_args=cli_args).run()


if __name__ == "__main__":
    main()
