from kivy.event import EventDispatcher
from kivy.properties import ObjectProperty


class Observer(EventDispatcher):
    """Abstract superclass for all observers."""

    view_model = ObjectProperty(None, allownone=True)

    def on_view_model(self, instance: object, value: object) -> None:
        if value is not None:
            if self.view_model is not None and (self not in self.view_model._observers):
                value.add_observer(self)
                self.model_is_changed()

    def model_is_changed(self, *args) -> None:
        pass
