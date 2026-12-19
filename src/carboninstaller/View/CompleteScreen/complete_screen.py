from __future__ import annotations

from View.base_screen import BaseScreenView


class CompleteScreenView(BaseScreenView):

    def on_launch_toggle(self, active: bool) -> None:
        if self.view_model:
            self.view_model.launch_on_finish = bool(active)

    def model_is_changed(self, *args) -> None:
        cb = self.ids.get("launch_cb")
        if cb is not None and self.view_model is not None:
            if cb.active != bool(self.view_model.launch_on_finish):
                cb.active = bool(self.view_model.launch_on_finish)
