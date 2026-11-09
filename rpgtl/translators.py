"""Translation backends and the pipeline around them.

The pipeline (:class:`Translator`) does everything that is the same for every
backend: skips text with no Japanese, applies the glossary, looks lines up in
the translation memory, hides control codes behind ``{0}`` placeholders,
batches requests, tidies punctuation and stores the results.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Iterable

from .cache import MANUAL, TranslationMemory
from .text import (has_japanese, join_japanese_lines, protect, tidy_english,
                   unprotect)

USER_AGENT = "rpgtl/0.1"


class BackendError(RuntimeError):
    pass


def http_json(url: str, payload=None, headers: dict | None = None,
              timeout: float = 120, retries: int = 3, method: str | None = None):
    data = None
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
            return json.loads(body)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            last = BackendError(f"HTTP {e.code} from {url}: {detail}")
            if e.code in (400, 401, 403, 404):
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            last = BackendError(f"{url}: {e}")
        time.sleep(2 ** attempt)
    raise last or BackendError(url)


# --------------------------------------------------------------------------
# Backends


class Backend:
    name = "base"
    batch_size = 20

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.target = cfg.get("translate", {}).get("target", "en")

    def translate_batch(self, texts: list[str], kinds: list[str],
                        glossary: dict[str, str]) -> list[str]:
        raise NotImplementedError


class DummyBackend(Backend):
    """Marks text instead of translating it. For tests and dry runs."""

    name = "dummy"
    batch_size = 100

    def translate_batch(self, texts, kinds, glossary):
        return ["EN<" + t + ">" for t in texts]


class GoogleBackend(Backend):
    """Google Translate's free web endpoint. No key, but rate limited."""

    name = "google"
    batch_size = 40
    URL = "https://translate.googleapis.com/translate_a/single"

    def _one(self, text: str) -> str:
        q = urllib.parse.urlencode({"client": "gtx", "sl": "ja", "tl": self.target,
                                    "dt": "t", "q": text})
        data = http_json(f"{self.URL}?{q}", timeout=30)
        return "".join(seg[0] for seg in data[0] if seg and seg[0])

    def translate_batch(self, texts, kinds, glossary):
        flat = [t.replace("\n", " ") for t in texts]
        joined = "\n".join(flat)
        if len(joined) < 4500 and len(flat) > 1:
            try:
                out = self._one(joined).split("\n")
                if len(out) == len(flat):
                    time.sleep(0.3)
                    return out
            except BackendError:
                pass
        res = []
        for t in flat:
            res.append(self._one(t))
            time.sleep(0.2)
        return res


class DeepLBackend(Backend):
    name = "deepl"
    batch_size = 50

    def __init__(self, cfg):
        super().__init__(cfg)
        env = cfg.get("deepl", {}).get("api_key_env", "DEEPL_API_KEY")
        self.key = os.environ.get(env, "")
        if not self.key:
            raise BackendError(f"DeepL needs an API key in the {env} environment variable")
        host = "api-free.deepl.com" if self.key.endswith(":fx") else "api.deepl.com"
        self.url = f"https://{host}/v2/translate"

    def translate_batch(self, texts, kinds, glossary):
        tgt = {"en": "EN-US"}.get(self.target.lower(), self.target.upper())
        data = http_json(self.url, {"text": texts, "source_lang": "JA", "target_lang": tgt},
                         headers={"Authorization": f"DeepL-Auth-Key {self.key}"})
        return [t["text"] for t in data["translations"]]


class SugoiBackend(Backend):
    """Sugoi Translator's offline server (start it from the Sugoi toolkit)."""

    name = "sugoi"
    batch_size = 30

    def __init__(self, cfg):
        super().__init__(cfg)
        self.url = cfg.get("sugoi", {}).get("url", "http://127.0.0.1:14366").rstrip("/") + "/"

    def translate_batch(self, texts, kinds, glossary):
        try:
            out = http_json(self.url, {"content": texts, "message": "translate batch"})
            if isinstance(out, list) and len(out) == len(texts):
                return [str(x) for x in out]
        except BackendError:
            if len(texts) == 1:
                raise
        return [str(http_json(self.url, {"content": t, "message": "translate sentences"}))
                for t in texts]


LLM_SYSTEM = """\
You translate Japanese text from video games (mostly RPG Maker games) into natural, \
fluent {lang}. Rules:
- Translate the meaning and tone, including slang, honorific nuance and sound effects.
- Keep placeholders such as {{0}} or {{1}} exactly as they are, in a sensible position.
- Keep line breaks between sentences.
- Character, item and skill names: use the glossary if given, otherwise romanize \
or translate them consistently.
- Output only the translation, never notes, romaji or the original."""

LLM_BATCH = """\
Translate every value of this JSON object. Reply with a JSON object with exactly \
the same keys and the translations as values. The lines are consecutive, so use \
earlier lines as context.{hint}

{payload}"""

KIND_HINTS = {
    "name": " These are names of characters, items, skills or places.",
    "term": " These are short menu and battle terms.",
}


class _LLMBackend(Backend):
    batch_size = 15

    def system_prompt(self, glossary: dict[str, str], texts: list[str]) -> str:
        lang = {"en": "English"}.get(self.target, self.target)
        prompt = LLM_SYSTEM.format(lang=lang)
        used = {k: v for k, v in glossary.items() if any(k in t for t in texts)}
        if used:
            prompt += "\n\nGlossary:\n" + "\n".join(f"{k} = {v}" for k, v in used.items())
        return prompt

    def chat(self, system: str, user: str, json_mode: bool) -> str:
        raise NotImplementedError

    def translate_batch(self, texts, kinds, glossary):
        system = self.system_prompt(glossary, texts)
        if len(texts) > 1:
            hint = KIND_HINTS.get(kinds[0], "") if len(set(kinds)) == 1 else ""
            payload = json.dumps({str(i + 1): t for i, t in enumerate(texts)},
                                 ensure_ascii=False, indent=1)
            try:
                reply = self.chat(system, LLM_BATCH.format(hint=hint, payload=payload), True)
                obj = _parse_json_object(reply)
                out = [obj.get(str(i + 1)) for i in range(len(texts))]
                if all(isinstance(x, str) and x.strip() for x in out):
                    return out
            except (BackendError, ValueError):
                pass
        res = []
        for t, k in zip(texts, kinds):
            hint = KIND_HINTS.get(k, "")
            res.append(self.chat(system, f"Translate:{hint}\n\n{t}", False).strip())
        return res


def _parse_json_object(reply: str) -> dict:
    reply = re.sub(r"^```(?:json)?|```$", "", reply.strip(), flags=re.M)
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in reply")
    obj = json.loads(reply[start:end + 1])
    if not isinstance(obj, dict):
        raise ValueError("reply is not a JSON object")
    return {str(k): v for k, v in obj.items()}


class OllamaBackend(_LLMBackend):
    name = "ollama"

    def __init__(self, cfg):
        super().__init__(cfg)
        c = cfg.get("ollama", {})
        self.url = c.get("url", "http://127.0.0.1:11434").rstrip("/")
        self.model = c.get("model", "qwen2.5:7b")
        self.name = f"ollama:{self.model}"

    def chat(self, system, user, json_mode):
        payload = {"model": self.model, "stream": False,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}],
                   "options": {"temperature": 0.2}}
        if json_mode:
            payload["format"] = "json"
        data = http_json(f"{self.url}/api/chat", payload, timeout=600, retries=2)
        return data["message"]["content"]


class OpenAIBackend(_LLMBackend):
    name = "openai"

    def __init__(self, cfg):
        super().__init__(cfg)
        c = cfg.get("openai", {})
        self.url = c.get("url", "http://127.0.0.1:1234/v1").rstrip("/")
        self.model = c.get("model", "local-model")
        self.key = os.environ.get(c.get("api_key_env", "OPENAI_API_KEY"), "")
        self.name = f"openai:{self.model}"

    def chat(self, system, user, json_mode):
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        payload = {"model": self.model, "temperature": 0.2,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}]}
        data = http_json(f"{self.url}/chat/completions", payload, headers=headers,
                         timeout=600, retries=2)
        return data["choices"][0]["message"]["content"]


BACKENDS = {
    "google": GoogleBackend,
    "deepl": DeepLBackend,
    "ollama": OllamaBackend,
    "openai": OpenAIBackend,
    "sugoi": SugoiBackend,
    "dummy": DummyBackend,
}


def make_backend(name: str, cfg: dict) -> Backend:
    try:
        cls = BACKENDS[name]
    except KeyError:
        raise BackendError(f"unknown backend {name!r}; choose from {', '.join(BACKENDS)}")
    return cls(cfg)


# --------------------------------------------------------------------------
# Pipeline


SUBJECT = "\x00SUBJECT\x00"


def _strip_subject(out: str, n: int) -> str:
    m = re.search(r"\{\s*%d\s*\}" % n, out)
    if not m:
        return " " + out.lstrip() if out[:1].isalpha() else out
    rest = (out[:m.start()] + out[m.end():]).strip()
    if m.start() > 0 and out[:m.start()].strip():
        # The subject was not at the start; keep the sentence readable.
        rest = out.replace(m.group(0), "").strip()
    if rest[:2] in ("'s",) or rest[:1] in ",.!?":
        return rest
    return " " + rest


class Translator:
    def __init__(self, backend: Backend, tm: TranslationMemory | None,
                 glossary: dict[str, str] | None = None, use_cache: bool = True,
                 log: Callable[[str], None] | None = None):
        self.backend = backend
        self.tm = tm
        self.glossary = dict(glossary or {})
        self.use_cache = use_cache
        self.log = log or (lambda m: print(m, file=sys.stderr))

    def translate(self, src: str, kind: str = "dialogue") -> str:
        return self.translate_many([(src, kind)])[src]

    def translate_many(self, items: Iterable[tuple[str, str]],
                       progress: Callable[[int, int], None] | None = None) -> dict[str, str]:
        result: dict[str, str] = {}
        todo: dict[str, str] = {}  # src -> kind, in first-seen order
        for src, kind in items:
            if src in result or src in todo:
                continue
            if not has_japanese(src):
                result[src] = src
            elif src in self.glossary:
                result[src] = self.glossary[src]
            else:
                todo[src] = kind
        if self.tm and todo:
            if self.use_cache:
                hits = self.tm.get_many(list(todo), self.backend.name)
            else:
                # Hand edits always count, even with the cache bypassed.
                hits = self.tm.get_many(list(todo), MANUAL)
            for src, tl in hits.items():
                result[src] = tl
                todo.pop(src, None)

        # Prepare: join window lines, hide control codes.
        prepared = []
        for src, kind in todo.items():
            text = join_japanese_lines(src.split("\n")) if "\n" in src else src
            prefix, body, suffix, codes = protect(text)
            if not has_japanese(body):
                result[src] = src
                continue
            if kind == "suffix":
                # "は毒にかかった！" follows a name in game; give the translator
                # a subject so the sentence makes sense, then take it out.
                body = "{%d}" % len(codes) + body
                codes = codes + [SUBJECT]
            prepared.append((src, kind, prefix, body, suffix, codes))

        total = len(prepared)
        done = 0
        if progress:
            progress(0, total)
        bs = max(1, self.backend.batch_size)
        i = 0
        while i < total:
            # Keep a batch to one kind so LLM prompts get the right hint.
            batch = [prepared[i]]
            while len(batch) < bs and i + len(batch) < total and \
                    prepared[i + len(batch)][1] == batch[0][1]:
                batch.append(prepared[i + len(batch)])
            i += len(batch)
            texts = [b[3] for b in batch]
            kinds = [b[1] for b in batch]
            outs = self.backend.translate_batch(texts, kinds, self.glossary)
            new = {}
            for (src, kind, prefix, _body, suffix, codes), out in zip(batch, outs):
                out = tidy_english(out or "")
                if not out:
                    continue
                if kind == "suffix":
                    out = _strip_subject(out, len(codes) - 1)
                    codes = codes[:-1]
                tl = unprotect(prefix, out, suffix, codes)
                new[src] = tl
            result.update(new)
            if self.tm and new:
                self.tm.put_many(new, self.backend.name)
            done += len(batch)
            if progress:
                progress(done, total)
        return result
