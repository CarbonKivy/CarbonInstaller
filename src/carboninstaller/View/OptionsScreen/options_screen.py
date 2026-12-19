from __future__ import annotations

from View.base_screen import BaseScreenView


class OptionsScreenView(BaseScreenView):

    def on_install_dir_text(self, value: str) -> None:
        if self.view_model and self.view_model.install_dir != value:
            self.view_model.install_dir = value

    def on_desktop_toggle(self, active: bool) -> None:
        if self.view_model:
            self.view_model.create_desktop_shortcut = bool(active)

    def on_start_menu_toggle(self, active: bool) -> None:
        if self.view_model:
            self.view_model.create_start_menu_shortcut = bool(active)

    def go_back(self) -> None:
        if not self.view_model:
            return
        self.app.referrer(self.view_model.prev_before_options())

    def start_install(self) -> None:
        if not self.view_model:
            return
        if not self.view_model.install_dir.strip():
            self.notify(
                variant="Toast",
                title="Missing Install Location",
                subtitle="Choose a destination folder before installing.",
                status="Warning",
            )
            return
        self.app.referrer("install screen")
        self.view_model.start_install(
            on_complete=lambda _result: self.app.referrer("complete screen")
        )

    def model_is_changed(self, *args) -> None:
        if not self.view_model:
            return
        inp = self.ids.get("install_dir_input")
        if inp is not None and inp.text != self.view_model.install_dir:
            inp.text = self.view_model.install_dir
        desktop_cb = self.ids.get("desktop_cb")
        if desktop_cb is not None and desktop_cb.active != bool(
            self.view_model.create_desktop_shortcut
        ):
            desktop_cb.active = bool(self.view_model.create_desktop_shortcut)
        menu_cb = self.ids.get("menu_cb")
        if menu_cb is not None and menu_cb.active != bool(
            self.view_model.create_start_menu_shortcut
        ):
            menu_cb.active = bool(self.view_model.create_start_menu_shortcut)
