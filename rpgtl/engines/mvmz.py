"""RPG Maker MV and MZ: plain JSON in ``www/data`` (MV) or ``data`` (MZ)."""

from __future__ import annotations

import json
from pathlib import Path

from .base import SYSTEM_LISTS, SYSTEM_STRINGS, Engine
from .events import JsonAdapter, translate_field


class MvMzEngine(Engine):
    ext = ".json"
    adapter = JsonAdapter()

    def __init__(self, root: Path, dialect, data_dir: Path):
        super().__init__(root, dialect)
        self.name = dialect.name
        self._data = data_dir

    def data_dir(self) -> Path:
        return self._data

    def load(self, path: Path):
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)

    def save(self, path: Path, obj) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        tmp.replace(path)

    def field(self, obj, name):
        return obj.get(name) if isinstance(obj, dict) else None

    def has_field(self, obj, name) -> bool:
        return isinstance(obj, dict) and name in obj

    def set_field(self, obj, name, value) -> None:
        obj[name] = value

    def iter_values(self, container):
        if isinstance(container, list):
            return container
        if isinstance(container, dict):
            return list(container.values())
        return []

    def process_system(self, obj, tl) -> bool:
        changed = False
        ad, d = self.adapter, self.dialect
        for key in SYSTEM_STRINGS:
            if key in obj:
                new = translate_field(obj[key], ad, tl, "term", d)
                if new is not None:
                    obj[key] = new
                    changed = True
        for key in SYSTEM_LISTS:
            arr = obj.get(key)
            if isinstance(arr, list):
                for i, v in enumerate(arr):
                    new = translate_field(v, ad, tl, "term", d)
                    if new is not None:
                        arr[i] = new
                        changed = True
        terms = obj.get("terms")
        if isinstance(terms, dict):
            for group in ("basic", "commands", "params"):
                arr = terms.get(group)
                if isinstance(arr, list):
                    for i, v in enumerate(arr):
                        new = translate_field(v, ad, tl, "term", d)
                        if new is not None:
                            arr[i] = new
                            changed = True
            msgs = terms.get("messages")
            if isinstance(msgs, dict):
                for k, v in msgs.items():
                    new = translate_field(v, ad, tl, "term", d)
                    if new is not None:
                        msgs[k] = new
                        changed = True
        return changed
