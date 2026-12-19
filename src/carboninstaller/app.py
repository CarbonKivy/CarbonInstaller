from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import sys
import weakref
from pathlib import Path

os.environ.setdefault("KIVY_NO_FILELOG", "1")
os.environ.setdefault("KIVY_NO_CONFIG", "1")
os.environ.setdefault("KIVY_NO_ARGS", "1")

sys.path.insert(0, os.path.dirname(__file__))

from kivy.config import Config
from kivy.resources import resource_add_path

resource_add_path(os.path.dirname(__file__))

Config.set("graphics", "maxfps", "60")
Config.set("graphics", "width", "860")
Config.set("graphics", "height", "560")
Config.set("graphics", "minimum_width", "720")
Config.set("graphics", "minimum_height", "480")
Config.set("graphics", "resizable", "1")
Config.set("graphics", "borderless", "0")
Config.set("graphics", "fullscreen", "0")
Config.set("input", "mouse", "mouse,multitouch_on_demand")

if platform.system() == "Windows":
    user32 = ctypes.windll.user32
    try:
        if hasattr(ctypes.windll.shcore, "SetProcessDpiAwareness"):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        else:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import registers  # noqa: E402, F401
from carbonkivy.app import CarbonApp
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
        self.theme = config_handler.get("theme", "Gray100")
        self.native_frame = NativeFrame(border_width=5, min_width=720, min_height=480)
        super().__init__(**kwargs)
        self.title = "CarbonInstaller"
        self.load_all_kv_files(os.path.join(self.directory, "View"))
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
                self.icon = str(self.installer_model.bundle.icon_path)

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

    def _pick_directory(self, title: str, initial_dir: str = "") -> str | None:
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            chosen = filedialog.askdirectory(
                title=title, initialdir=initial_dir or os.path.expanduser("~")
            )
            root.destroy()
            return chosen or None
        except Exception as exc:
            Logger.warning(f"CarbonInstaller: Directory picker unavailable: {exc}")
            self.notify(
                title="Folder Picker Unavailable",
                subtitle="Enter the path directly in the text field.",
                status="Warning",
            )
            return None

    def browse_for_bundle(self) -> None:
        start = (
            self.installer_model.bundle_path_display
            if self.installer_model and self.installer_model.bundle_path_display
            else os.getcwd()
        )
        folder = self._pick_directory(
            "Select ksproject payload folder (containing metadata.toml)", start
        )
        if not folder or not self.installer_model:
            return
        ok = self.installer_model.load_bundle_from_dir(Path(folder))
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

    def browse_for_install_dir(self) -> None:
        if not self.installer_model:
            return
        folder = self._pick_directory(
            "Select installation directory", self.installer_model.install_dir
        )
        if folder:
            self.installer_model.install_dir = folder
            self.installer_model.notify_observers("options screen")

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
