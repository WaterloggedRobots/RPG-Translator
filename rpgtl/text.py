"""Text helpers: RPG Maker control codes, Japanese detection, wrapping."""

from __future__ import annotations

import re
import unicodedata

# \V[1] \N[2] \C[3] \I[64] \FS[20] \OC[...]  plugin codes like \pop<...>,
# single-letter codes \G \. \| \! \> \< \^ \$ \{ \} \\ .
CONTROL_RE = re.compile(
    r"\\[A-Za-z]+\[[^\]\n]*\]"      # \X[...]
    r"|\\[A-Za-z]+<[^>\n]*>"        # \X<...>
    r"|\\[A-Za-z]+"                 # \G, \AF, plugin words
    r"|\\[{}\\$.|!><^]"             # punctuation codes
    r"|%\d+|%s"                    # format arguments: %1, %s
)

JP_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f\u3005\u30fc]")
KANA_KANJI = JP_RE

PLACEHOLDER_RE = re.compile(r"\{\s*(\d+)\s*\}")


def has_japanese(s: str) -> bool:
    return bool(JP_RE.search(s or ""))


def visible(s: str) -> str:
    """The text with control codes removed."""
    return CONTROL_RE.sub("", s)


def protect(s: str) -> tuple[str, str, str, list[str]]:
    """Split control codes out of ``s`` for translation.

    Returns ``(prefix, body, suffix, codes)``: leading and trailing control
    codes are kept outside the text sent to the translator, codes in the middle
    become ``{0}``, ``{1}``... placeholders.
    """
    parts = CONTROL_RE.split(s)
    codes = CONTROL_RE.findall(s)
    # parts[i] is text, codes[i] sits between parts[i] and parts[i+1].
    lead = []
    i = 0
    while i < len(codes) and parts[i].strip() == "":
        lead.append(parts[i] + codes[i])
        i += 1
    j = len(codes)
    trail = []
    while j > i and parts[j].strip() == "":
        trail.insert(0, codes[j - 1] + parts[j])
        j -= 1
    prefix = "".join(lead)
    suffix = "".join(trail)
    inner: list[str] = []
    body = parts[i]
    for k in range(i, j):
        body += "{%d}" % len(inner) + parts[k + 1]
        inner.append(codes[k])
    if not codes:
        body = s
    return prefix, body, suffix, inner


def unprotect(prefix: str, body: str, suffix: str, codes: list[str]) -> str:
    used = set()

    def sub(m: re.Match) -> str:
        n = int(m.group(1))
        if 0 <= n < len(codes):
            used.add(n)
            return codes[n]
        return m.group(0)

    out = PLACEHOLDER_RE.sub(sub, body)
    missing = [c for n, c in enumerate(codes) if n not in used]
    if missing:
        # The translator dropped a code: keep it rather than lose a colour
        # reset or a variable.
        out = out.rstrip() + " " + "".join(missing) if any(
            not _is_format_code(c) for c in missing) else out + "".join(missing)
    return prefix + out + suffix


def _is_format_code(code: str) -> bool:
    return bool(re.match(r"\\(C|c|\{|\}|\.|\||!|>|<|\^|FS|fs)", code))


_FW_PUNCT = {
    "「": "\"", "」": "\"", "『": "\"", "』": "\"", "（": "(", "）": ")",
    "！": "!", "？": "?", "：": ":", "；": ";", "，": ",", "．": ".",
    "、": ",", "。": ".", "～": "~", "〜": "~", "　": " ", "【": "[", "】": "]",
    "＜": "<", "＞": ">", "・": "-", "”": "\"", "“": "\"", "’": "'", "‘": "'",
    "…": "...", "‥": "..", "―": "-", "─": "-", "ー": "-",
}


def tidy_english(s: str) -> str:
    """Replace full-width punctuation the translator left behind."""
    out = []
    for ch in s:
        if ch in _FW_PUNCT and not has_japanese(ch):
            out.append(_FW_PUNCT[ch])
        elif "\uff01" <= ch <= "\uff5e":
            out.append(unicodedata.normalize("NFKC", ch))
        else:
            out.append(ch)
    s = "".join(out)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def join_japanese_lines(lines: list[str]) -> str:
    """Join message-window lines into one paragraph for the translator.

    Japanese has no spaces, so a sentence broken across window lines is joined
    without one. Lines that end a sentence or a quote start a new line, which
    translators keep as a sentence boundary.
    """
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if not out:
            out = line
        elif out[-1] in "。！？!?」』）)…♪" or line[0] in "「『（(":
            out += "\n" + line
        elif has_japanese(out[-1]) or has_japanese(line[0]):
            out += line
        else:
            out += " " + line
    return out


_SPEAKER_RE = re.compile(
    r"^\s*(?:"
    r"[【\[［<＜《].{1,20}[】\]］>＞》]"      # 【Name】 [Name] <Name>
    r"|[^\s「『（(。、！？!?]{1,12}[:：]"        # Name:
    r")\s*$"
)


def split_speaker(lines: list[str]) -> tuple[str | None, list[str]]:
    """Detect a name-only first line such as ``【アリス】`` or ``アリス：``.

    Many games put the speaker on the first line of the message window. It is
    translated on its own so the name stays on its own line.
    """
    if len(lines) >= 2:
        first = visible(lines[0]).strip()
        if first and _SPEAKER_RE.match(first):
            return lines[0], lines[1:]
        # \N[1] or a bare short name with the dialogue starting on line 2.
        if lines[1].lstrip().startswith(("「", "『", "（")) and first and \
                len(first) <= 12 and not re.search(r"[。、！？!?「」]", first):
            return lines[0], lines[1:]
    return None, lines


# Room that codes take once the game expands them.
_CODE_WIDTH = {"I": 2, "V": 4, "N": 7, "P": 7, "G": 1, "1": 6, "2": 6, "S": 6}


def display_width(s: str) -> int:
    """Width in half-width cells, ignoring control codes."""
    w = 0
    for m in re.finditer(CONTROL_RE.pattern + r"|.", s, re.S):
        tok = m.group(0)
        if len(tok) > 1 and CONTROL_RE.fullmatch(tok):
            w += _CODE_WIDTH.get(tok[1:2].upper() if tok[2:3] in "[<" else tok[1:].upper(), 0)
            continue
        w += 2 if unicodedata.east_asian_width(tok) in "WF" else 1
    return w


def wrap(text: str, width: int) -> list[str]:
    """Word-wrap ``text`` to ``width`` cells, keeping control codes intact.

    Explicit newlines in ``text`` are kept as line breaks.
    """
    lines: list[str] = []
    for para in text.split("\n"):
        tokens = re.findall(r"\S+|\s+", para)
        cur = ""
        for tok in tokens:
            if tok.isspace():
                if cur:
                    cur += " "
                continue
            cand = cur + tok if cur else tok
            if display_width(cand.rstrip()) <= width or not cur.strip():
                if display_width(tok) > width and not cur.strip():
                    # A single word wider than the window: hard split it.
                    for piece in _hard_split(tok, width):
                        if cur.strip():
                            lines.append(cur.rstrip())
                        cur = piece
                    continue
                cur = cand
            else:
                lines.append(cur.rstrip())
                cur = tok
        if cur.strip() or not lines or para == "":
            lines.append(cur.rstrip())
    while len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return lines


def _hard_split(tok: str, width: int) -> list[str]:
    out, cur = [], ""
    for m in re.finditer(CONTROL_RE.pattern + r"|.", tok, re.S):
        piece = m.group(0)
        if cur and display_width(cur + piece) > width:
            out.append(cur)
            cur = ""
        cur += piece
    if cur:
        out.append(cur)
    return out
