"""Draggable borderless window toolbar with theme toggle and window controls."""

from __future__ import annotations

import ctypes
import platform

from carbonkivy.uix.relativelayout import CRelativeLayout
from kivy.app import App
from kivy.properties import StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.relativelayout import RelativeLayout
from Utility.observer import Observer

if platform.system() == "Windows":
    user32 = ctypes.windll.user32


class InstallerToolbar(CRelativeLayout, Observer):
    name = "installertoolbar"
    title_text = StringProperty("CarbonInstaller")
    subtitle_text = StringProperty("Setup")

    def model_is_changed(self, *args) -> None:
        if not self.view_model:
            return
        if self.view_model.bundle is not None:
            self.title_text = self.view_model.app_name
            self.subtitle_text = f"Setup {self.view_model.app_version}"
        else:
            self.title_text = "CarbonInstaller"
            self.subtitle_text = "Setup"

    def _hit_interactive_child(self, widget, x: float, y: float) -> bool:
        if not widget.collide_point(x, y):
            return False
        if (
            widget is self.ids.get("btn_group")
            or isinstance(widget, ButtonBehavior)
            or (hasattr(widget, "on_press") and hasattr(widget, "state"))
        ):
            return True
        child_x, child_y = (
            widget.to_local(x, y) if isinstance(widget, RelativeLayout) else (x, y)
        )
        for child in widget.children:
            if self._hit_interactive_child(child, child_x, child_y):
                return True
        return False

    def collide_point(self, x: float, y: float) -> bool:
        if not super().collide_point(x, y):
            return False
        local_x, local_y = self.to_local(x, y)
        for child in self.children:
            if self._hit_interactive_child(child, local_x, local_y):
                return False
        return True

    def on_touch_down(self, touch):
        if super().on_touch_down(touch):
            return True
        if super().collide_point(*touch.pos):
            if touch.is_double_tap:
                app = App.get_running_app()
                if hasattr(app, "toggle_maximize"):
                    app.toggle_maximize()
                return True
            if platform.system() == "Windows":
                user32.ReleaseCapture()
                hwnd = user32.GetActiveWindow()
                user32.SendMessageW(hwnd, 0x00A1, 2, 0)
            return True
        return False
