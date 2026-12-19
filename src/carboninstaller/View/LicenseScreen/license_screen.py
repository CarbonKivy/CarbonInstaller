from __future__ import annotations

from carbonkivy.uix.tab import CTab, CTabHeaderItem
from kivy.properties import StringProperty
from View.base_screen import BaseScreenView


_AGREEMENT_ICONS: dict[str, str] = {
    "license": "license",
    "privacy": "security",
    "terms": "document",
}


def _icon_for_title(title: str) -> str:
    lower = title.lower()
    for key, icon in _AGREEMENT_ICONS.items():
        if key in lower:
            return icon
    return "document"


class AgreementTabContent(CTab):
    text = StringProperty("")


class LicenseScreenView(BaseScreenView):

    def __init__(self, *args, **kwargs) -> None:
        self._built_docs: tuple[tuple[str, str], ...] = ()
        super().__init__(*args, **kwargs)

    def on_accept_toggle(self, active: bool) -> None:
        if self.view_model:
            self.view_model.license_accepted = bool(active)

    def _rebuild_tabs(self) -> None:
        tab_header = self.ids.get("tab_header")
        tab_manager = self.ids.get("tab_manager")
        if tab_header is None or tab_manager is None or self.view_model is None:
            return

        docs = list(self.view_model.agreements)
        if not docs and self.view_model.license_text:
            docs = [("License", self.view_model.license_text)]

        docs_key = tuple((title, content) for title, content in docs)
        if docs_key == self._built_docs:
            return
        self._built_docs = docs_key

        tab_header.clear_widgets()
        tab_manager.clear_widgets()

        if not docs:
            return

        tab_names: list[str] = []
        for idx, (title, content) in enumerate(docs):
            tab_name = f"agreement_{idx}"
            tab_names.append(tab_name)
            tab_manager.add_widget(AgreementTabContent(name=tab_name, text=content))

        tab_manager.current = tab_names[0]

        if len(docs) > 1:
            for idx, (title, _content) in enumerate(docs):
                item = CTabHeaderItem(
                    primary_text=title,
                    icon=_icon_for_title(title),
                    name_tab=tab_names[idx],
                    adaptive=[True, True],
                    selected=(idx == 0),
                )
                tab_header.add_widget(item)

    def on_kv_post(self, base_widget) -> None:
        super().on_kv_post(base_widget)
        self.model_is_changed()

    def on_pre_enter(self, *args) -> None:
        super().on_pre_enter(*args)
        self.model_is_changed()

    def on_kv_post(self, base_widget) -> None:
        super().on_kv_post(base_widget)
        self.model_is_changed()

    def on_pre_enter(self, *args) -> None:
        super().on_pre_enter(*args)
        self.model_is_changed()

    def go_back(self) -> None:
        self.app.referrer("welcome screen")

    def go_next(self) -> None:
        if self.view_model and self.view_model.license_accepted:
            self.app.referrer("options screen")

    def model_is_changed(self, *args) -> None:
        if self.view_model is None:
            return
        cb = self.ids.get("accept_cb")
        if cb is not None and cb.active != bool(self.view_model.license_accepted):
            cb.active = bool(self.view_model.license_accepted)
        self._rebuild_tabs()
