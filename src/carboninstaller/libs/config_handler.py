from __future__ import annotations

import json
import os


class ConfigHandler:
    def __init__(
        self,
        filepath: str = os.path.join(
            os.path.expanduser("~"), ".carboninstaller", "config.json"
        ),
    ) -> None:
        self.filepath = filepath
        self._ensure_file_exists()

    def _ensure_file_exists(self) -> None:
        if not os.path.exists(self.filepath):
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump({}, f)

    def load(self) -> dict:
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self, data: dict) -> None:
        os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def get(self, key: str | None = None, default=None):
        config = self.load()
        if key is None:
            return config
        return config.get(key, default)

    def update(self, new_data: dict) -> None:
        if not isinstance(new_data, dict):
            raise ValueError("Data passed to update() must be a dictionary.")
        config = self.load()
        config.update(new_data)
        self.save(config)


config_handler = ConfigHandler()
