"""User configuration (``config.toml`` in the data folder)."""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

DEFAULT_CONFIG = """\
# rpgtl configuration. Command-line options override these values.

[translate]
# google | deepl | ollama | openai | sugoi | dummy
backend = "google"
# Translations go into this language (Google/DeepL/LLM prompts).
target = "en"

[ollama]
url = "http://127.0.0.1:11434"
model = "qwen2.5:7b"

[openai]
# Any OpenAI-compatible server: LM Studio (http://127.0.0.1:1234/v1),
# llama.cpp server, KoboldCpp, text-generation-webui, OpenRouter...
url = "http://127.0.0.1:1234/v1"
model = "local-model"
# Name of the environment variable holding the API key, if one is needed.
api_key_env = "OPENAI_API_KEY"

[deepl]
# The key is read from this environment variable.
api_key_env = "DEEPL_API_KEY"

[sugoi]
url = "http://127.0.0.1:14366"

[wrap]
# Message window width in half-width characters, with and without a face.
mv = [54, 42]
mz = [58, 46]
vxace = [44, 34]
vx = [44, 34]
xp = [42, 42]
lines_per_page = 4

[overlay]
ocr = "auto"          # auto | windows | tesseract | manga-ocr
interval = 1.0        # seconds between screen checks
font_size = 18
opacity = 0.85

[glossary]
# Fixed translations, used as-is and given to LLM backends as a glossary.
# "アリス" = "Alice"
"""


def data_dir() -> Path:
    env = os.environ.get("RPGTL_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "rpgtl"


def config_path() -> Path:
    return data_dir() / "config.toml"


def load_config(path: Path | None = None) -> dict:
    path = path or config_path()
    defaults = tomllib.loads(DEFAULT_CONFIG)
    if not path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(DEFAULT_CONFIG, encoding="utf-8")
        except OSError:
            pass
        return defaults
    with open(path, "rb") as f:
        user = tomllib.load(f)
    return _merge(defaults, user)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out
