"""Sharp IBM Carbon-styled progress bar widget."""

from __future__ import annotations

from kivy.properties import BooleanProperty, NumericProperty
from kivy.uix.widget import Widget


class InstallerProgressBar(Widget):
    value = NumericProperty(0.0)
    max_value = NumericProperty(100.0)
    has_error = BooleanProperty(False)
