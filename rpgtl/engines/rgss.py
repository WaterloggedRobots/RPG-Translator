"""RPG Maker XP, VX and VX Ace: Ruby Marshal data, often in an RGSS archive."""

from __future__ import annotations

from pathlib import Path

from . import rgssad
from . import rmarshal as rm
from .base import SYSTEM_LISTS, SYSTEM_STRINGS, Engine
from .events import MarshalAdapter, translate_field

ARCHIVES = {"xp": "Game.rgssad", "vx": "Game.rgss2a", "vxace": "Game.rgss3a"}
EXTS = {"xp": ".rxdata", "vx": ".rvdata", "vxace": ".rvdata2"}
DISABLED_SUFFIX = ".rpgtl-off"


def _snake(name: str) -> str:
    out = ""
    for ch in name:
        out += "_" + ch.lower() if ch.isupper() else ch
    return out


class RgssEngine(Engine):
    adapter = MarshalAdapter()

    def __init__(self, root: Path, dialect):
        super().__init__(root, dialect)
        self.name = dialect.name
        self.ext = EXTS[dialect.name]

    def archive(self) -> Path | None:
        name = ARCHIVES[self.name]
        for p in self.root.iterdir():
            if p.name.lower() == name.lower():
                return p
        return None

    def data_dir(self) -> Path:
        for p in self.root.iterdir():
            if p.is_dir() and p.name.lower() == "data":
                return p
        return self.root / "Data"

    def prepare(self, state: dict) -> None:
        arc = self.archive()
        if arc is None:
            return
        # The game prefers its archive over loose files, so unpack everything
        # and move the archive aside. `restore` undoes both.
        written = rgssad.extract(arc, self.root)
        prev = state.setdefault("extracted", [])
        prev.extend(str(p.relative_to(self.root)) for p in written)
        off = arc.with_name(arc.name + DISABLED_SUFFIX)
        arc.rename(off)
        state["archive"] = arc.name

    def restore_extra(self, state: dict) -> None:
        name = state.get("archive")
        if name:
            off = self.root / (name + DISABLED_SUFFIX)
            for rel in state.get("extracted", []):
                p = self.root / rel
                if p.is_file():
                    p.unlink()
            if off.exists():
                off.rename(self.root / name)
            _prune_empty_dirs(self.root, state.get("extracted", []))

    def load(self, path: Path):
        return rm.loads(path.read_bytes())

    def save(self, path: Path, obj) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(rm.dumps(obj))
        tmp.replace(path)

    # RGSS ivars are snake_case with an @: profile -> @description is handled
    # by DB_FIELDS listing both.
    def _ivar(self, name: str) -> str:
        return "@" + _snake(name)

    def field(self, obj, name):
        if isinstance(obj, rm.RObject):
            return obj.ivars.get(self._ivar(name))
        return None

    def has_field(self, obj, name) -> bool:
        return isinstance(obj, rm.RObject) and self._ivar(name) in obj.ivars

    def set_field(self, obj, name, value) -> None:
        obj.ivars[self._ivar(name)] = value

    def iter_values(self, container):
        if isinstance(container, list):
            return container
        if isinstance(container, rm.RHash):
            return container.values()
        return []

    def process_system(self, obj, tl) -> bool:
        if not isinstance(obj, rm.RObject):
            return False
        changed = False
        ad, d = self.adapter, self.dialect
        for key in SYSTEM_STRINGS:
            iv = self._ivar(key)
            if iv in obj.ivars:
                new = translate_field(obj.ivars[iv], ad, tl, "term", d)
                if new is not None:
                    obj.ivars[iv] = new
                    changed = True
        for key in SYSTEM_LISTS:
            arr = obj.ivars.get(self._ivar(key))
            if isinstance(arr, list):
                changed |= self._terms(arr, tl)
        for key in ("@terms", "@words"):
            if key in obj.ivars:
                changed |= self._terms(obj.ivars[key], tl)
        return changed

    def _terms(self, node, tl, depth: int = 0) -> bool:
        """Translate every string under a Terms/Words object."""
        if depth > 4:
            return False
        ad, d = self.adapter, self.dialect
        changed = False
        if isinstance(node, list):
            for i, v in enumerate(node):
                if isinstance(v, rm.RString):
                    new = translate_field(v, ad, tl, "term", d)
                    if new is not None:
                        node[i] = new
                        changed = True
                else:
                    changed |= self._terms(v, tl, depth + 1)
        elif isinstance(node, rm.RObject):
            for k, v in list(node.ivars.items()):
                if isinstance(v, rm.RString):
                    new = translate_field(v, ad, tl, "term", d)
                    if new is not None:
                        node.ivars[k] = new
                        changed = True
                else:
                    changed |= self._terms(v, tl, depth + 1)
        return changed


def _prune_empty_dirs(root: Path, rels: list[str]) -> None:
    dirs = sorted({(root / r).parent for r in rels}, key=lambda p: len(p.parts), reverse=True)
    for d in dirs:
        while d != root and d.is_dir():
            try:
                d.rmdir()
            except OSError:
                break
            d = d.parent
