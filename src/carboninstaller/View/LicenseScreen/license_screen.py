from __future__ import annotations

from View.base_screen import BaseScreenView


class LicenseScreenView(BaseScreenView):

    def on_accept_toggle(self, active: bool) -> None:
        if self.view_model:
            self.view_model.license_accepted = bool(active)

    def go_back(self) -> None:
        self.app.referrer("welcome screen")

    def go_next(self) -> None:
        if self.view_model and self.view_model.license_accepted:
            self.app.referrer("options screen")

    def model_is_changed(self, *args) -> None:
        cb = self.ids.get("accept_cb")
        if cb is not None and self.view_model is not None:
            if cb.active != bool(self.view_model.license_accepted):
                cb.active = bool(self.view_model.license_accepted)
