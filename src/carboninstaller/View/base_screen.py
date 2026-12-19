"""Shared base view and overlay layouts (matching NfsBrowser conventions)."""

from __future__ import annotations

from typing import Literal

from carbonkivy.uix.loading import CLoadingLayout
from carbonkivy.uix.notification import CNotificationInline, CNotificationToast
from carbonkivy.uix.screen import CScreen
from kivy.app import App
from kivy.input.providers.mouse import MouseMotionEvent
from kivy.properties import ObjectProperty
from Utility.observer import Observer


class BanLayout(CLoadingLayout):

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            super().on_touch_down(touch)
            return True
        return False

    def on_touch_up(self, touch):
        if self.collide_point(*touch.pos):
            super().on_touch_up(touch)
            return True
        return False


class LoadingLayout(CLoadingLayout):

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch: MouseMotionEvent) -> Literal[True] | None:
        if self.collide_point(*touch.pos):
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch: MouseMotionEvent) -> Literal[True] | None:
        if self.collide_point(*touch.pos):
            return True
        return super().on_touch_up(touch)


class BaseScreenView(CScreen, Observer):

    manager_screens = ObjectProperty()
    view_model = ObjectProperty(None, allownone=True)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.app = App.get_running_app()

    def on_kv_post(self, base_widget) -> None:
        self.notificationt = CNotificationToast()
        self.notificationl = CNotificationInline()
        return super().on_kv_post(base_widget)

    def notify(
        self,
        variant: str = "Inline",
        title: str = "",
        subtitle: str = "",
        status: str = "Info",
        time_caption_enabled: bool = True,
        *args,
    ) -> None:
        notification = self.notificationl if variant == "Inline" else self.notificationt
        notification.title = title
        notification.subtitle = subtitle
        notification.status = status
        notification.time_caption_enabled = time_caption_enabled
        notification.open()
