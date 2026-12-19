from __future__ import annotations

from kivy.properties import StringProperty
from View.base_screen import BaseScreenView


class InstallScreenView(BaseScreenView):

    log_text = StringProperty("")

    def cancel_install(self) -> None:
        if self.view_model:
            self.view_model.cancel_install()

    def retry_install(self) -> None:
        if not self.view_model:
            return
        self.view_model.start_install(
            on_complete=lambda _result: self.app.referrer("complete screen")
        )

    def go_back(self) -> None:
        if self.view_model and not self.view_model.installing:
            self.app.referrer("options screen")

    def model_is_changed(self, *args) -> None:
        if not self.view_model:
            return
        self.log_text = "\n".join(self.view_model.log_lines)
        scroll = self.ids.get("log_scroll")
        if scroll is not None:
            scroll.scroll_y = 0
