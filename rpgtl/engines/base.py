"""What every engine shares: database field tables and the walk over files."""

from __future__ import annotations

import re
from pathlib import Path

from .events import Dialect, TL, is_suffix_message, process_list, translate_field

# Database file -> [(field, kind)]. The same names from XP to MZ; fields a
# version lacks are skipped.
DB_FIELDS: dict[str, list[tuple[str, str]]] = {
    "actors": [("name", "name"), ("nickname", "name"), ("profile", "desc"),
               ("description", "desc")],
    "classes": [("name", "name")],
    "skills": [("name", "name"), ("description", "desc"),
               ("message1", "msg"), ("message2", "msg")],
    "items": [("name", "name"), ("description", "desc")],
    "weapons": [("name", "name"), ("description", "desc")],
    "armors": [("name", "name"), ("description", "desc")],
    "enemies": [("name", "name")],
    "states": [("name", "name"), ("message1", "msg"), ("message2", "msg"),
               ("message3", "msg"), ("message4", "msg")],
}

SYSTEM_LISTS = ["elements", "skillTypes", "weaponTypes", "armorTypes", "equipTypes",
                "skill_types", "weapon_types", "armor_types"]
SYSTEM_STRINGS = ["gameTitle", "currencyUnit", "game_title", "currency_unit"]

MAP_RE = re.compile(r"^map\d+$", re.I)

DATA_STEMS = set(DB_FIELDS) | {"troops", "commonevents", "system"}


def wanted(stem: str) -> bool:
    s = stem.lower()
    return s in DATA_STEMS or bool(MAP_RE.match(s))


def msg_kind(src: str) -> str:
    return "suffix" if is_suffix_message(src) else "msg"


class Engine:
    """Base class. Subclasses define how files are found, read and written."""

    name = "?"
    dialect: Dialect

    def __init__(self, root: Path, dialect: Dialect):
        self.root = root
        self.dialect = dialect

    # Files ------------------------------------------------------------------
    def data_dir(self) -> Path:
        raise NotImplementedError

    def data_files(self) -> list[Path]:
        d = self.data_dir()
        return sorted(p for p in d.iterdir()
                      if p.is_file() and p.suffix.lower() == self.ext and wanted(p.stem))

    ext = ""

    def prepare(self, state: dict) -> None:
        """Make the data files writable as loose files (unpack archives)."""

    def restore_extra(self, state: dict) -> None:
        """Undo what :meth:`prepare` did."""

    def load(self, path: Path):
        raise NotImplementedError

    def save(self, path: Path, obj) -> None:
        raise NotImplementedError

    # Walk -------------------------------------------------------------------
    adapter = None

    def field(self, obj, name):
        raise NotImplementedError

    def set_field(self, obj, name, value) -> None:
        raise NotImplementedError

    def has_field(self, obj, name) -> bool:
        raise NotImplementedError

    def iter_values(self, container):
        """Elements of an array or hash."""
        raise NotImplementedError

    def process(self, stem: str, obj, tl: TL) -> bool:
        """Translate ``obj`` (one data file) in place. True if anything changed."""
        s = stem.lower()
        changed = False
        d = self.dialect
        ad = self.adapter

        def do_list(holder, name="list"):
            nonlocal changed
            new = process_list(self.field(holder, name), ad, d, tl)
            if new is not None:
                self.set_field(holder, name, new)
                changed = True

        def do_field(holder, name, kind):
            nonlocal changed
            if not self.has_field(holder, name):
                return
            v = self.field(holder, name)
            if kind == "msg" and ad.is_str(v):
                kind = msg_kind(ad.get_str(v))
            new = translate_field(v, ad, tl, kind, d)
            if new is not None:
                self.set_field(holder, name, new)
                changed = True

        if s in DB_FIELDS:
            for row in self.iter_values(obj):
                if row is None:
                    continue
                for name, kind in DB_FIELDS[s]:
                    do_field(row, name, kind)
        elif s == "commonevents":
            for ev in self.iter_values(obj):
                if ev is not None:
                    do_list(ev)
        elif s == "troops":
            for troop in self.iter_values(obj):
                if troop is None:
                    continue
                for page in self.iter_values(self.field(troop, "pages")):
                    if page is not None:
                        do_list(page)
        elif MAP_RE.match(s):
            for name in ("displayName", "display_name"):
                do_field(obj, name, "name")
            for ev in self.iter_values(self.field(obj, "events")):
                if ev is None:
                    continue
                for page in self.iter_values(self.field(ev, "pages")):
                    if page is not None:
                        do_list(page)
        elif s == "system":
            changed |= self.process_system(obj, tl)
        return changed

    def process_system(self, obj, tl: TL) -> bool:
        raise NotImplementedError
