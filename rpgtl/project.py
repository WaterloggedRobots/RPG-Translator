"""Translate a game folder: back up, collect text, translate, write, restore.

Everything rpgtl keeps for a game lives in ``<game>/rpgtl/``:

* ``backup/``     the original data files; later runs always read from here
* ``strings.json`` every source line and its translation, for hand editing
* ``state.json``  what was changed (unpacked archive files, renamed archive)
"""

from __future__ import annotations

import json
import shutil
from collections import OrderedDict
from pathlib import Path
from typing import Callable

from .cache import MANUAL
from .engines import rgssad
from .engines.base import wanted
from .engines.detect import detect
from .engines.rgss import RgssEngine
from .text import has_japanese
from .translators import Translator

WORK = "rpgtl"
STRINGS_HEADER = ("Edit the values, then run `rpgtl apply`. Keys are the original text; "
                  "\\n in a key is a line break in the game. Leave a value empty to keep "
                  "the original.")


class Project:
    def __init__(self, root: Path, wrap_cfg: dict | None = None,
                 log: Callable[[str], None] = print):
        self.engine = detect(Path(root), wrap_cfg)
        self.root = self.engine.root
        self.work = self.root / WORK
        self.backup = self.work / "backup"
        self.log = log

    # State --------------------------------------------------------------------
    def _state_path(self) -> Path:
        return self.work / "state.json"

    def load_state(self) -> dict:
        p = self._state_path()
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return {}

    def save_state(self, state: dict) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        self._state_path().write_text(json.dumps(state, indent=1, ensure_ascii=False),
                                      encoding="utf-8")

    @property
    def strings_path(self) -> Path:
        return self.work / "strings.json"

    # Sources ------------------------------------------------------------------
    def data_rel(self) -> Path:
        try:
            return self.engine.data_dir().relative_to(self.root)
        except ValueError:
            return Path("Data")

    def sources(self) -> list[tuple[str, Callable[[], object]]]:
        """``(file name, loader)`` for every original data file."""
        eng = self.engine
        bdir = self.backup / self.data_rel()
        if bdir.is_dir() and any(bdir.iterdir()):
            files = sorted(p for p in bdir.iterdir() if p.is_file())
            return [(p.name, (lambda p=p: eng.load(p))) for p in files
                    if p.suffix.lower() == eng.ext and wanted(p.stem)]
        if isinstance(eng, RgssEngine) and eng.archive() is not None:
            arc = eng.archive()
            buf = arc.read_bytes()
            out = []
            for e in rgssad.read_index(buf):
                parts = e.name.split("/")
                if len(parts) == 2 and parts[0].lower() == "data":
                    p = Path(parts[1])
                    if p.suffix.lower() == eng.ext and wanted(p.stem):
                        from .engines import rmarshal as rm
                        out.append((p.name, (lambda e=e: rm.loads(rgssad.read_entry(buf, e)))))
            return sorted(out)
        return [(p.name, (lambda p=p: eng.load(p))) for p in eng.data_files()]

    # Collect ------------------------------------------------------------------
    def collect(self) -> "OrderedDict[str, str]":
        """Every translatable source string, in game order, with its kind."""
        found: "OrderedDict[str, str]" = OrderedDict()

        def rec(src, kind):
            if has_japanese(src) and src not in found:
                found[src] = kind
            return None

        for name, loader in self._ordered(self.sources()):
            obj = loader()
            self.engine.process(Path(name).stem, obj, rec)
        return found

    @staticmethod
    def _ordered(srcs):
        # Database and system first (names, terms), then common events, maps.
        def key(item):
            stem = Path(item[0]).stem.lower()
            if stem.startswith("map"):
                return (2, item[0])
            if stem in ("commonevents", "troops"):
                return (1, item[0])
            return (0, item[0])
        return sorted(srcs, key=key)

    # Strings file -------------------------------------------------------------
    def read_strings(self) -> dict[str, str]:
        if not self.strings_path.exists():
            return {}
        data = json.loads(self.strings_path.read_text(encoding="utf-8"))
        data.pop("_comment", None)
        return {k: v for k, v in data.items() if isinstance(v, str) and v != ""}

    def write_strings(self, found, mapping: dict[str, str]) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        out = {"_comment": STRINGS_HEADER}
        for src in found:
            out[src] = mapping.get(src, "")
        self.strings_path.write_text(json.dumps(out, indent=1, ensure_ascii=False),
                                     encoding="utf-8")

    # Write --------------------------------------------------------------------
    def ensure_backup(self) -> dict:
        state = self.load_state()
        if state.get("backed_up"):
            return state
        self.engine.prepare(state)
        bdir = self.backup / self.data_rel()
        bdir.mkdir(parents=True, exist_ok=True)
        for p in self.engine.data_files():
            shutil.copy2(p, bdir / p.name)
        state["backed_up"] = True
        state["engine"] = self.engine.name
        self.save_state(state)
        return state

    def write(self, mapping: dict[str, str]) -> int:
        """Write translated data files. Returns how many files changed."""
        self.ensure_backup()
        ddir = self.engine.data_dir()

        def tl(src, kind):
            return mapping.get(src)

        changed = 0
        for name, loader in self.sources():
            obj = loader()
            dest = ddir / name
            if self.engine.process(Path(name).stem, obj, tl):
                self.engine.save(dest, obj)
                changed += 1
            else:
                shutil.copy2(self.backup / self.data_rel() / name, dest)
        return changed

    def restore(self) -> bool:
        state = self.load_state()
        if not state.get("backed_up"):
            return False
        bdir = self.backup / self.data_rel()
        ddir = self.engine.data_dir()
        if bdir.is_dir():
            for p in bdir.iterdir():
                shutil.copy2(p, ddir / p.name)
        # Files unpacked from an archive are removed and the archive put back.
        self.engine.restore_extra(state)
        shutil.rmtree(self.backup, ignore_errors=True)
        self._state_path().unlink(missing_ok=True)
        return True

    # High level ---------------------------------------------------------------
    def translate(self, translator: Translator, write: bool = True,
                  progress: Callable[[int, int], None] | None = None) -> dict:
        found = self.collect()
        edited = self.read_strings()
        mapping = dict(edited)
        todo = [(s, k) for s, k in found.items() if s not in mapping]
        mapping.update(translator.translate_many(todo, progress=progress))
        self.write_strings(found, mapping)
        files = self.write(mapping) if write else 0
        return {"strings": len(found), "translated": sum(1 for s in found if mapping.get(s, s) != s),
                "files": files}

    def apply(self, translator: Translator | None = None) -> dict:
        """Write the game from ``strings.json`` (after hand edits)."""
        found = self.collect()
        edited = self.read_strings()
        if translator and translator.tm:
            backend = translator.backend.name
            manual = {}
            for src, tl in edited.items():
                if translator.tm.get(src, backend) != tl:
                    manual[src] = tl
            if manual:
                translator.tm.put_many(manual, MANUAL)
        mapping = dict(edited)
        missing = [(s, k) for s, k in found.items() if s not in mapping]
        if translator and missing:
            mapping.update(translator.translate_many(missing))
        self.write_strings(found, mapping)
        files = self.write(mapping)
        return {"strings": len(found), "edited": len(edited), "files": files}
