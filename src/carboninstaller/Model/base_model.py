"""Base model implementing the Observer pattern (matching NfsBrowser)."""

from __future__ import annotations

from kivy.clock import Clock
from kivy.event import EventDispatcher
from kivy.properties import ListProperty, StringProperty


class BaseScreenModel(EventDispatcher):
    """Implements a base class for model modules."""

    _observers = ListProperty()
    error = StringProperty(None, allownone=True)

    def add_observer(self, observer: object) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def remove_observer(self, observer: object) -> None:
        if observer in self._observers:
            self._observers.remove(observer)

    def notify_observers(self, name_screen: str | None = None) -> None:
        for observer in list(self._observers):
            if name_screen is None or getattr(observer, "name", None) == name_screen:
                Clock.schedule_once(observer.model_is_changed)
