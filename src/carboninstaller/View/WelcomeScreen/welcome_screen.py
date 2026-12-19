from __future__ import annotations

from View.base_screen import BaseScreenView


class WelcomeScreenView(BaseScreenView):

    def go_next(self) -> None:
        if not self.view_model or not self.view_model.payload_ready:
            return
        self.app.referrer(self.view_model.next_after_welcome())

    def model_is_changed(self, *args) -> None:
        pass
