"""Carbon left-rail step indicator for the installer wizard."""

from __future__ import annotations

from carbonkivy.uix.boxlayout import CBoxLayout
from kivy.properties import BooleanProperty, StringProperty
from Utility.observer import Observer


class StepRow(CBoxLayout):
    label = StringProperty("")
    state = StringProperty("pending")  # "done" | "active" | "pending"
    is_active = BooleanProperty(False)


class StepIndicator(CBoxLayout, Observer):
    name = "stepindicator"
    current_screen = StringProperty("welcome screen")

    def model_is_changed(self, *args) -> None:
        container = self.ids.get("steps_container")
        if container is None or self.view_model is None:
            return

        steps = self.view_model.wizard_steps()
        names = [name for name, _ in steps]
        active_idx = (
            names.index(self.current_screen) if self.current_screen in names else 0
        )

        container.clear_widgets()
        for idx, (screen_name, label) in enumerate(steps):
            if idx < active_idx or (
                screen_name == "complete screen" and self.view_model.install_done
            ):
                state = "done"
            elif idx == active_idx:
                state = "active"
            else:
                state = "pending"
            container.add_widget(
                StepRow(label=label, state=state, is_active=(idx == active_idx))
            )
