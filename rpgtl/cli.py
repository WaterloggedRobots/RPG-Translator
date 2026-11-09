"""Command line: ``rpgtl <command> ...``"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .cache import MANUAL, TranslationMemory
from .config import config_path, data_dir, load_config
from .engines.detect import UnsupportedGame
from .translators import BACKENDS, BackendError, Translator, make_backend


def _progress():
    start = time.time()
    last = [0.0]

    def cb(done: int, total: int) -> None:
        now = time.time()
        if done != total and now - last[0] < 0.5:
            return
        last[0] = now
        if total == 0:
            return
        rate = done / max(now - start, 1e-6)
        eta = (total - done) / rate if rate > 0 else 0
        sys.stderr.write(f"\r  translating {done}/{total}  ({eta:5.0f}s left)   ")
        if done == total:
            sys.stderr.write("\n")
        sys.stderr.flush()
    return cb


def _apply_overrides(cfg: dict, args) -> dict:
    if getattr(args, "backend", None):
        cfg["translate"]["backend"] = args.backend
    if getattr(args, "model", None):
        b = cfg["translate"]["backend"]
        cfg.setdefault(b, {})["model"] = args.model
    if getattr(args, "url", None):
        b = cfg["translate"]["backend"]
        cfg.setdefault(b, {})["url"] = args.url
    w = getattr(args, "width", None)
    fw = getattr(args, "face_width", None)
    if w or fw:
        for k in ("mv", "mz", "vxace", "vx", "xp"):
            cur = list(cfg["wrap"].get(k, [44, 34]))
            gap = cur[0] - cur[1]  # room the face graphic takes
            if w:
                cur[0] = w
            cur[1] = fw if fw else max(10, cur[0] - gap)
            cfg["wrap"][k] = cur
    return cfg


def _translator(cfg: dict, args) -> Translator:
    backend = make_backend(cfg["translate"]["backend"], cfg)
    tm = TranslationMemory(data_dir() / "memory.sqlite")
    return Translator(backend, tm, cfg.get("glossary", {}),
                      use_cache=not getattr(args, "no_cache", False))


ENGINE_NAMES = {"mv": "MV", "mz": "MZ", "vxace": "VX Ace", "vx": "VX", "xp": "XP"}


def _engine_name(proj) -> str:
    return "RPG Maker " + ENGINE_NAMES.get(proj.engine.name, proj.engine.name)


def _project(args, cfg):
    from .project import Project
    return Project(Path(args.game), cfg.get("wrap"))


def cmd_info(args, cfg) -> int:
    proj = _project(args, cfg)
    found = proj.collect()
    kinds: dict[str, int] = {}
    for k in found.values():
        kinds[k] = kinds.get(k, 0) + 1
    state = proj.load_state()
    print(f"Game:    {proj.root}")
    print(f"Engine:  {_engine_name(proj)}")
    print(f"Data:    {proj.engine.data_dir()}")
    print(f"Strings: {len(found)} with Japanese text "
          + "(" + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())) + ")")
    print(f"Status:  {'translated (backup kept in rpgtl/backup)' if state.get('backed_up') else 'original'}")
    return 0


def cmd_translate(args, cfg) -> int:
    proj = _project(args, cfg)
    tr = _translator(cfg, args)
    print(f"{proj.root.name}: {_engine_name(proj)}, backend {tr.backend.name}")
    res = proj.translate(tr, write=not args.no_write, progress=_progress())
    print(f"  {res['translated']}/{res['strings']} strings translated")
    if args.no_write:
        print(f"  Not written to the game. Review {proj.strings_path}, then run `rpgtl apply`.")
    else:
        print(f"  {res['files']} data files written. Originals are in {proj.backup}.")
        print(f"  Fix lines in {proj.strings_path} and run `rpgtl apply` to update the game.")
    return 0


def cmd_extract(args, cfg) -> int:
    proj = _project(args, cfg)
    found = proj.collect()
    mapping = proj.read_strings()
    proj.write_strings(found, mapping)
    print(f"{len(found)} strings written to {proj.strings_path}")
    return 0


def cmd_apply(args, cfg) -> int:
    proj = _project(args, cfg)
    tr = None if args.offline else _translator(cfg, args)
    res = proj.apply(tr)
    print(f"{res['files']} data files written from {proj.strings_path} "
          f"({res['edited']} of {res['strings']} strings have a translation)")
    return 0


def cmd_restore(args, cfg) -> int:
    proj = _project(args, cfg)
    if proj.restore():
        print(f"Restored the original files of {proj.root.name}. "
              f"{proj.strings_path.name} was kept.")
    else:
        print("Nothing to restore: this game was not translated by rpgtl.")
    return 0


def cmd_overlay(args, cfg) -> int:
    try:
        from .overlay.app import run_overlay
    except ImportError as e:
        print(f"The overlay needs extra packages ({e.name}). Install them with:\n"
              f"  pip install \"rpgtl[overlay]\"", file=sys.stderr)
        return 2
    ocfg = cfg.get("overlay", {})
    for key in ("ocr", "interval", "font_size", "opacity"):
        v = getattr(args, key, None)
        if v is not None:
            ocfg[key] = v
    tr = _translator(cfg, args)
    return run_overlay(tr, ocfg, region=args.region, window=args.window, mode=args.mode,
                       position=args.position, select=args.select)


def cmd_cache(args, cfg) -> int:
    tm = TranslationMemory(data_dir() / "memory.sqlite")
    if args.action == "stats":
        print(f"Translation memory: {tm.path}")
        rows = tm.stats()
        if not rows:
            print("  empty")
        for backend, n in rows:
            print(f"  {backend:30} {n}")
    elif args.action == "clear":
        print(f"Removed {tm.delete_backend(args.backend_name)} entries.")
    elif args.action == "export":
        rows = tm.dump(args.backend_name)
        out = [{"backend": b, "src": s, "tl": t} for b, s, t in rows]
        Path(args.file).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Exported {len(out)} entries to {args.file}")
    elif args.action == "import":
        rows = json.loads(Path(args.file).read_text(encoding="utf-8"))
        by: dict[str, dict[str, str]] = {}
        if isinstance(rows, dict):
            # A strings.json: import as hand edits.
            rows.pop("_comment", None)
            by[MANUAL] = {k: v for k, v in rows.items() if isinstance(v, str) and v}
        else:
            for r in rows:
                by.setdefault(r.get("backend", MANUAL), {})[r["src"]] = r["tl"]
        for b, pairs in by.items():
            tm.put_many(pairs, b)
        print(f"Imported {sum(len(p) for p in by.values())} entries.")
    return 0


def cmd_test(args, cfg) -> int:
    tr = _translator(cfg, args)
    text = args.text or "こんにちは、勇者よ。\\C[2]魔王\\C[0]を倒してくれ！"
    print(f"{tr.backend.name}: {text}")
    print("  ->", tr.translate(text))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rpgtl",
        description="Translate Japanese RPG Maker games into English, or overlay "
                    "translations on any game's screen.")
    p.add_argument("--version", action="version", version=f"rpgtl {__version__}")
    p.add_argument("--config", type=Path, help=f"config file (default {config_path()})")
    sub = p.add_subparsers(dest="cmd", required=True)

    def backend_opts(sp):
        sp.add_argument("-b", "--backend", choices=sorted(BACKENDS),
                        help="translation backend (default from config: google)")
        sp.add_argument("-m", "--model", help="model name for ollama/openai backends")
        sp.add_argument("--url", help="server URL for ollama/openai/sugoi backends")
        sp.add_argument("--no-cache", action="store_true",
                        help="translate again instead of reusing the translation memory")

    def wrap_opts(sp):
        sp.add_argument("--width", type=int, help="message line width in characters")
        sp.add_argument("--face-width", type=int, help="line width when a face is shown")

    sp = sub.add_parser("info", help="show the engine and how much text a game has")
    sp.add_argument("game", help="game folder (the one with Game.exe)")
    sp.set_defaults(func=cmd_info)

    sp = sub.add_parser("translate", help="translate a game's files in place (with backup)")
    sp.add_argument("game")
    backend_opts(sp)
    wrap_opts(sp)
    sp.add_argument("--no-write", action="store_true",
                    help="only fill rpgtl/strings.json, do not change the game")
    sp.set_defaults(func=cmd_translate)

    sp = sub.add_parser("extract", help="write all source text to rpgtl/strings.json")
    sp.add_argument("game")
    sp.set_defaults(func=cmd_extract)

    sp = sub.add_parser("apply", help="write the game from an edited rpgtl/strings.json")
    sp.add_argument("game")
    backend_opts(sp)
    wrap_opts(sp)
    sp.add_argument("--offline", action="store_true",
                    help="do not translate lines missing from strings.json")
    sp.set_defaults(func=cmd_apply)

    sp = sub.add_parser("restore", help="put the original game files back")
    sp.add_argument("game")
    sp.set_defaults(func=cmd_restore)

    sp = sub.add_parser("overlay", help="OCR the screen and show translations on top (any game)")
    backend_opts(sp)
    sp.add_argument("--select", action="store_true",
                    help="drag a rectangle around the game's text box first")
    sp.add_argument("--region", help="screen region x,y,width,height (default: last selection)")
    sp.add_argument("--window", help="follow the window whose title contains this text "
                                     "(Windows only); the region is relative to it")
    sp.add_argument("--mode", choices=["box", "full"], default="box",
                    help="box: translate the selected text box into one panel; "
                         "full: translate every text block in the region in place")
    sp.add_argument("--position", choices=["over", "below", "above"], default=None,
                    help="where the panel goes in box mode (default: over on Windows, "
                         "below elsewhere)")
    sp.add_argument("--ocr", choices=["auto", "windows", "tesseract", "manga-ocr"])
    sp.add_argument("--interval", type=float, help="seconds between screen checks")
    sp.add_argument("--font-size", type=int)
    sp.add_argument("--opacity", type=float)
    sp.set_defaults(func=cmd_overlay)

    sp = sub.add_parser("cache", help="translation memory: stats, clear, export, import")
    csub = sp.add_subparsers(dest="action", required=True)
    c = csub.add_parser("stats", help="entries per backend")
    c.set_defaults(func=cmd_cache)
    c = csub.add_parser("clear", help="delete one backend's entries")
    c.add_argument("backend_name", help="e.g. google, ollama:qwen2.5:7b, manual")
    c.set_defaults(func=cmd_cache)
    c = csub.add_parser("export", help="save entries to a JSON file")
    c.add_argument("file")
    c.add_argument("--backend", dest="backend_name", help="only this backend")
    c.set_defaults(func=cmd_cache)
    c = csub.add_parser("import", help="load entries (or a game's strings.json) from a file")
    c.add_argument("file")
    c.set_defaults(func=cmd_cache)

    sp = sub.add_parser("test", help="translate one line to check a backend works")
    sp.add_argument("text", nargs="?")
    backend_opts(sp)
    sp.set_defaults(func=cmd_test)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    cfg = _apply_overrides(cfg, args)
    try:
        return args.func(args, cfg)
    except UnsupportedGame as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BackendError as e:
        print(f"\nerror: translation backend failed: {e}", file=sys.stderr)
        print("Lines translated so far are saved; run the same command again to resume.",
              file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("\ninterrupted; translated lines are saved in the translation memory.",
              file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
