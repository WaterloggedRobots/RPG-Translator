"""Event command lists, shared by every RPG Maker version from XP to MZ.

The command codes are the same from XP to MZ:

* ``101`` Show Text (VX and later: face settings; XP: the first text line)
* ``401`` a text line of the message above
* ``102`` Show Choices, ``402`` When [choice]
* ``105``/``405`` Show Scrolling Text
* ``320``/``324``/``325`` Change Name / Nickname / Profile

Script calls (355/655), comments (108/408), plugin commands (356/357) and
conditional branches are never touched: games and plugins parse them.

Every function takes a ``tl(source, kind)`` callback. During collection it
records the source and returns ``None``; while writing it returns the
translation (or ``None`` to leave the text alone).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..text import has_japanese, split_speaker, wrap
from . import rmarshal as rm

TL = Callable[[str, str], Optional[str]]


@dataclass
class Dialect:
    name: str
    width: int                 # message width without a face, in half-width chars
    width_face: int            # with a face graphic
    lines_per_page: int = 4
    xp_text_in_101: bool = False
    speaker_param: bool = False  # MZ: 101 parameters[4] is the speaker name
    desc_width: int = 54
    desc_lines: int = 2        # 1 = the game squeezes one line, do not wrap
    extra: dict = field(default_factory=dict)


class JsonAdapter:
    """MV/MZ: commands are dicts, strings are ``str``."""

    def code(self, c):
        return c.get("code") if isinstance(c, dict) else None

    def indent(self, c):
        return c.get("indent", 0)

    def params(self, c) -> list:
        p = c.get("parameters")
        return p if isinstance(p, list) else []

    def is_str(self, v) -> bool:
        return isinstance(v, str)

    def get_str(self, v) -> str:
        return v

    def new_str(self, template, s: str):
        return s

    def new_cmd(self, template, code: int, params: list):
        return {"code": code, "indent": template.get("indent", 0), "parameters": params}

    def with_params(self, c, params: list):
        d = dict(c)
        d["parameters"] = params
        return d


class MarshalAdapter:
    """XP/VX/VX Ace: commands are ``RPG::EventCommand`` objects."""

    def code(self, c):
        return c.get("@code") if isinstance(c, rm.RObject) else None

    def indent(self, c):
        return c.get("@indent", 0)

    def params(self, c) -> list:
        p = c.get("@parameters")
        return p if isinstance(p, list) else []

    def is_str(self, v) -> bool:
        return isinstance(v, rm.RString)

    def get_str(self, v) -> str:
        return v.text

    def new_str(self, template, s: str):
        if isinstance(template, rm.RString):
            return template.copy_with(s)
        return rm.RString(s.encode("utf-8"), {"E": True})

    def new_cmd(self, template, code: int, params: list):
        return rm.RObject(template.cls, {"@code": code,
                                         "@indent": template.get("@indent", 0),
                                         "@parameters": params})

    def with_params(self, c, params: list):
        return rm.RObject(c.cls, {**c.ivars, "@parameters": params})


def _changed(src: str, out: Optional[str]) -> bool:
    return out is not None and out != src


def translate_message(lines: list[str], tl: TL, width: int, per_page: int,
                      kind: str = "dialogue") -> Optional[list[list[str]]]:
    """Translate one message. Returns pages of lines, or ``None`` if unchanged."""
    speaker, body = split_speaker(lines)
    body_src = "\n".join(body)
    body_tl = tl(body_src, kind) if has_japanese(body_src) else None
    spk_tl = tl(speaker, "name") if speaker is not None and has_japanese(speaker) else None
    if not _changed(body_src, body_tl) and not _changed(speaker or "", spk_tl):
        return None
    new_body = wrap(body_tl, width) if _changed(body_src, body_tl) else list(body)
    spk = (spk_tl if _changed(speaker or "", spk_tl) else speaker)
    if spk is not None:
        per = max(1, per_page - 1)
        chunks = [new_body[i:i + per] for i in range(0, len(new_body), per)] or [[]]
        return [[spk] + c for c in chunks]
    if per_page <= 0:
        return [new_body]
    return [new_body[i:i + per_page] for i in range(0, len(new_body), per_page)] or [[""]]


def process_list(cmds: list, ad, d: Dialect, tl: TL) -> Optional[list]:
    """Translate an event command list. Returns a new list, or ``None``."""
    if not isinstance(cmds, list):
        return None
    out = []
    changed = False
    i = 0
    n = len(cmds)
    while i < n:
        c = cmds[i]
        code = ad.code(c)
        if code == 101:
            p = ad.params(c)
            j = i + 1
            if d.xp_text_in_101:
                strs = [p[0] if p else ad.new_str(None, "")]
            else:
                strs = []
            while j < n and ad.code(cmds[j]) == 401 and ad.params(cmds[j]) and \
                    ad.is_str(ad.params(cmds[j])[0]):
                strs.append(ad.params(cmds[j])[0])
                j += 1
            lines = [ad.get_str(s) if ad.is_str(s) else "" for s in strs]
            header = c
            # MZ speaker name (101 parameters[4]).
            if d.speaker_param and len(p) > 4 and ad.is_str(p[4]) and has_japanese(ad.get_str(p[4])):
                name_src = ad.get_str(p[4])
                name_tl = tl(name_src, "name")
                if _changed(name_src, name_tl):
                    np_ = list(p)
                    np_[4] = ad.new_str(p[4], name_tl)
                    header = ad.with_params(c, np_)
                    changed = True
            has_face = (not d.xp_text_in_101 and p and ad.is_str(p[0]) and ad.get_str(p[0]) != "")
            width = d.width_face if has_face else d.width
            pages = translate_message(lines, tl, width, d.lines_per_page)
            if pages is None:
                out.append(header)
                out.extend(cmds[i + 1:j])
            else:
                changed = True
                tmpl = strs[0] if strs else None
                line_cmd = cmds[i + 1] if j > i + 1 else c
                for page in pages:
                    if d.xp_text_in_101:
                        np_ = list(ad.params(header))
                        if not np_:
                            np_ = [None]
                        np_[0] = ad.new_str(tmpl, page[0] if page else "")
                        out.append(ad.with_params(header, np_))
                        rest = page[1:]
                    else:
                        out.append(header)
                        rest = page
                    for line in rest:
                        out.append(ad.new_cmd(line_cmd, 401, [ad.new_str(tmpl, line)]))
            i = j
            continue

        if code == 105:
            j = i + 1
            strs = []
            while j < n and ad.code(cmds[j]) == 405 and ad.params(cmds[j]) and \
                    ad.is_str(ad.params(cmds[j])[0]):
                strs.append(ad.params(cmds[j])[0])
                j += 1
            lines = [ad.get_str(s) for s in strs]
            src = "\n".join(lines)
            res = tl(src, "scroll") if has_japanese(src) else None
            out.append(c)
            if _changed(src, res) and strs:
                changed = True
                tmpl_cmd = cmds[i + 1]
                for line in wrap(res, d.width + 4):
                    out.append(ad.new_cmd(tmpl_cmd, 405, [ad.new_str(strs[0], line)]))
            else:
                out.extend(cmds[i + 1:j])
            i = j
            continue

        if code == 102:
            p = ad.params(c)
            if p and isinstance(p[0], list):
                choices = p[0]
                new_choices = list(choices)
                ch = False
                for k, s in enumerate(choices):
                    if ad.is_str(s) and has_japanese(ad.get_str(s)):
                        r = tl(ad.get_str(s), "choice")
                        if _changed(ad.get_str(s), r):
                            new_choices[k] = ad.new_str(s, r)
                            ch = True
                if ch:
                    np_ = list(p)
                    np_[0] = new_choices
                    c = ad.with_params(c, np_)
                    changed = True
            out.append(c)
            i += 1
            continue

        if code in (402, 320, 324, 325):
            p = ad.params(c)
            if len(p) > 1 and ad.is_str(p[1]) and has_japanese(ad.get_str(p[1])):
                src = ad.get_str(p[1])
                kind = {402: "choice", 325: "desc"}.get(code, "name")
                r = tl(src, kind)
                if _changed(src, r):
                    if code == 325:
                        r = "\n".join(wrap(r, d.desc_width)[:2])
                    np_ = list(p)
                    np_[1] = ad.new_str(p[1], r)
                    c = ad.with_params(c, np_)
                    changed = True
            out.append(c)
            i += 1
            continue

        out.append(c)
        i += 1
    return out if changed else None


def translate_field(value, ad, tl: TL, kind: str, d: Dialect):
    """Translate one database string. Returns the new value or ``None``."""
    if not ad.is_str(value):
        return None
    src = ad.get_str(value)
    if not has_japanese(src):
        return None
    r = tl(src, kind)
    if not _changed(src, r):
        return None
    if kind == "desc":
        if d.desc_lines > 1:
            r = "\n".join(wrap(r.replace("\n", " "), d.desc_width)[:d.desc_lines + 1])
        else:
            r = r.replace("\n", " ")
    return ad.new_str(value, r)


def is_suffix_message(s: str) -> bool:
    """Battle/state messages appended to a name, e.g. ``は毒にかかった！``."""
    s = s.lstrip()
    return bool(s) and s[0] in "はがのをにもへと"


def deep_copy(obj):
    return copy.deepcopy(obj)
