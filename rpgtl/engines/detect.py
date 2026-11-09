"""Work out which engine a game folder uses."""

from __future__ import annotations

from pathlib import Path

from .events import Dialect
from .mvmz import MvMzEngine
from .rgss import ARCHIVES, EXTS, RgssEngine


class UnsupportedGame(Exception):
    pass


def _find(root: Path, *names: str) -> Path | None:
    for name in names:
        p = root / name
        if p.exists():
            return p
    return None


def _ci_child(d: Path, name: str) -> Path | None:
    if not d.is_dir():
        return None
    for p in d.iterdir():
        if p.name.lower() == name.lower():
            return p
    return None


def make_dialect(name: str, wrap_cfg: dict) -> Dialect:
    w, wf = wrap_cfg.get(name, [44, 34])
    lpp = int(wrap_cfg.get("lines_per_page", 4))
    if name in ("mv", "mz"):
        return Dialect(name, w, wf, lpp, speaker_param=(name == "mz"),
                       desc_width=w + 2, desc_lines=2)
    if name == "vxace":
        return Dialect(name, w, wf, lpp, desc_width=w, desc_lines=2)
    if name == "vx":
        return Dialect(name, w, wf, lpp, desc_width=w, desc_lines=1)
    return Dialect(name, w, wf, lpp, xp_text_in_101=True, desc_width=w, desc_lines=1)


def detect(root: Path, wrap_cfg: dict | None = None):
    root = Path(root)
    wrap_cfg = wrap_cfg or {}
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        raise UnsupportedGame(f"{root} is not a folder")

    # MV keeps the game in www/, MZ at the top level.
    for base in (root / "www", root):
        data = _ci_child(base, "data")
        if data and (data / "System.json").exists():
            js = _ci_child(base, "js")
            is_mz = bool(js and ((js / "rmmz_core.js").exists() or (js / "rmmz_objects.js").exists()))
            name = "mz" if is_mz else "mv"
            return MvMzEngine(root, make_dialect(name, wrap_cfg), data)

    for name in ("vxace", "vx", "xp"):
        arc = ARCHIVES[name].lower()
        ext = EXTS[name]
        has_arc = any(p.name.lower() == arc for p in root.iterdir())
        data = _ci_child(root, "Data")
        has_data = bool(data and any(p.suffix.lower() == ext for p in data.iterdir()))
        has_off = any(p.name.lower() == arc + ".rpgtl-off" for p in root.iterdir())
        if has_arc or has_data or has_off:
            return RgssEngine(root, make_dialect(name, wrap_cfg))

    if _find(root, "RPG_RT.ldb", "RPG_RT.lmt"):
        raise UnsupportedGame(
            "RPG Maker 2000/2003 game: file translation is not supported yet. "
            "Use `rpgtl overlay` instead.")
    if _find(root, "Data.wolf", "Data/BasicData", "Game.wolf"):
        raise UnsupportedGame("Wolf RPG Editor game: use `rpgtl overlay` instead.")
    raise UnsupportedGame(
        f"No RPG Maker XP/VX/VX Ace/MV/MZ data found in {root}. "
        "Point at the folder that holds Game.exe. For other engines use `rpgtl overlay`.")
