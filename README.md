# RPG-Translator (`rpgtl`)

Play Japanese RPG Maker games in English, without decompiling each game by hand.

It has two modes:

| Mode | Works with | How | Quality |
|---|---|---|---|
| **`rpgtl translate`** (file mode) | RPG Maker **XP, VX, VX Ace, MV, MZ** | Reads the game's data files, translates every line once, writes them back (originals are backed up). | Best: the whole game, menus included, no lag, no OCR mistakes. |
| **`rpgtl overlay`** (screen mode) | **Any game**: RPG Maker 2000/2003, Wolf RPG, visual novels... | Watches the game's text box, reads it with OCR and draws the translation on top. | Depends on OCR; good on clean fonts. |

Use file mode whenever it supports the game, and the overlay for everything else.

Both modes share one **translation memory** (`memory.sqlite`). A line translated once is never sent to a translator again, in any game. Menu terms, common phrases and recurring names come back for free.

| Item | Version |
|---|---|
| rpgtl | 0.1.0 (`rpgtl/__init__.py`) |
| Python | 3.11+ |

## Install

```bash
pip install -e .              # file mode only: no dependencies
pip install -e ".[overlay]"   # plus the screen overlay (PySide6, mss, OCR bindings)
```

On Windows, double-click `windows\install.bat`.

## File mode

```bash
rpgtl info      "D:\Games\SomeGame"     # engine and how much text there is
rpgtl translate "D:\Games\SomeGame"     # translate and write the game
```

Point it at the folder that contains `Game.exe`. On Windows you can also drag the folder onto `windows\Translate game (drop folder here).bat`.

What it does:

1. Detects the engine: `www/data/*.json` (MV), `data/*.json` + `rmmz_*.js` (MZ), `*.rvdata2` / `Game.rgss3a` (VX Ace), `*.rvdata` / `Game.rgss2a` (VX), `*.rxdata` / `Game.rgssad` (XP).
2. Backs up the original data files to `<game>/rpgtl/backup/`. Encrypted RGSS archives are unpacked into the game folder and the archive is renamed to `*.rpgtl-off`, because the game prefers the archive over loose files.
3. Collects the text:
   - dialogue (`Show Text`), choices, scrolling text, name/nickname/profile changes, and the MZ speaker name;
   - database names, descriptions, battle and state messages;
   - system terms and the game title.
4. Translates the lines that are not in the translation memory, then writes the data files.

Text handling:

- **Control codes** (`\C[2]`, `\N[1]`, `\V[3]`, `\I[64]`, `\{`, `%1`, plugin codes) never reach the translator. They become `{0}` placeholders and are put back afterwards. A code the translator drops is appended rather than lost.
- **Line breaks:** Japanese lines are joined before translation, because a Japanese sentence wraps anywhere. The English is then word-wrapped to the message window, and a narrower width is used when a face graphic is shown. Text longer than one window continues on a new page.
- **Speaker lines** such as `【アリス】` or `アリス：` on the first line are translated on their own and repeated at the top of each page.
- **Battle messages** that follow a name (`は毒にかかった！`) come out as ` was poisoned!`.
- **Left alone:** script calls, comments, plugin commands, conditional branches, notes, event names and `Scripts.*`. Games and plugins parse these, so translating them would break the game.

### Fixing lines by hand

Every run writes `<game>/rpgtl/strings.json`, with the original text as the key and the translation as the value. Edit any value, then run:

```bash
rpgtl apply "D:\Games\SomeGame"
```

Your edits are stored in the translation memory as `manual`. They beat machine translations in this game and in any other game that has the same line.

### Undo

```bash
rpgtl restore "D:\Games\SomeGame"
```

This puts the original files back, removes anything that was unpacked, and renames the archive back. `strings.json` is kept, so translating again later is instant.

### Message width

The defaults fit the stock fonts:

| Engine | Width (half-width characters) | With a face |
|---|---|---|
| MV | 54 | 42 |
| MZ | 58 | 46 |
| VX / VX Ace | 44 | 34 |
| XP | 42 | — |

If a game uses a bigger font or a wider window, override them per run with `--width 48 --face-width 38`, or in `config.toml` under `[wrap]`.

## Translators

Pick one with `-b`, or set `backend` in `config.toml`. Check that one works with `rpgtl test -b ollama`.

| Backend | Needs | Notes |
|---|---|---|
| `google` (default) | internet | Free web endpoint, no key. Fine for a first pass; rate limited on huge games. |
| `deepl` | `DEEPL_API_KEY` env var | Good quality. The free API tier allows 500k characters a month. |
| `ollama` | [Ollama](https://ollama.com) running locally | **Offline, best for slang and context.** Sends batches of consecutive lines so it sees the conversation. Try `ollama pull qwen2.5:7b` (or a 14b/32b model if your GPU fits it), then `-b ollama -m qwen2.5:7b`. |
| `openai` | any OpenAI-compatible server | LM Studio, llama.cpp `server`, KoboldCpp, text-generation-webui, OpenRouter... Set `url`/`model` in config, with the key in the env var named by `api_key_env`. |
| `sugoi` | Sugoi Translator offline server | A popular offline Japanese→English model, port 14366. |
| `dummy` | nothing | Wraps text in `EN<...>`. For testing. |

The glossary in `config.toml` pins names, for example `"アリス" = "Alice"`. Exact matches are used as-is, and LLM backends get the glossary in their prompt.

If a run is interrupted or the translator fails, everything translated so far is already in the memory. Run the same command again to resume.

```bash
rpgtl cache stats                       # entries per backend
rpgtl cache export memory.json          # back up / share
rpgtl cache import memory.json          # also accepts a game's strings.json
rpgtl cache clear google                # forget one backend's translations
rpgtl translate GAME --no-cache -b ollama   # retranslate with a better backend
```

## Overlay mode

```bash
rpgtl overlay --select           # start the game, then drag a box around its text window
rpgtl overlay                    # reuse the last box
rpgtl overlay --window "ゲーム" --select   # Windows: the box follows the game window
rpgtl overlay --mode full --window "Game"  # translate every text block in the window in place
```

Every `--interval` seconds (default 1) it compares the box with the last frame. It only runs OCR once the picture has changed and then stopped changing, which waits for typewriter text to finish. The translation therefore appears about a second after a line finishes, and nothing is redone while the text sits still. `--interval 10` checks less often.

Box mode draws one panel over the text box on Windows, and below it elsewhere (`--position over|below|above`). The overlay is click-through, and on Windows 10 2004+ it is hidden from screen capture, so it can cover the Japanese text it reads. A tray icon (訳) has Pause, Translate again, Hide, Show Japanese too, Copy Japanese text and Quit.

OCR engines (`--ocr`, default `auto`):

| Engine | Setup | Notes |
|---|---|---|
| `windows` | Windows 10/11 Japanese OCR feature. In an admin PowerShell: `Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"` | Fast, offline, gives text positions. Default on Windows. |
| `tesseract` | [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) with Japanese data (Linux: `apt install tesseract-ocr tesseract-ocr-jpn`) | Works everywhere. |
| `manga-ocr` | `pip install -e ".[manga-ocr]"` (downloads a ~400 MB model) | Most accurate on stylised fonts. Slower, box mode only. |

Tips:

- Make the box tight around the text, not the whole window frame.
- Pixel fonts at 1x scale OCR poorly. Run the game at 2x/fullscreen where you can.
- OCR text varies a little between reads, so the overlay hits the translation memory less often than file mode does.

## Not supported in file mode (use the overlay)

- RPG Maker 2000/2003 (`RPG_RT.ldb`), Wolf RPG Editor, and other engines.
- Games packed into a single exe with Enigma Virtual Box: unpack them first, for example with EVBunpack.
- Text drawn by custom scripts or plugins from `Scripts.rvdata2` / `plugins.js` (custom menus, plugin parameters). It stays Japanese; the overlay covers it.
- A plugin or script that looks something up by its Japanese name, such as a notetag naming an element, stops finding it once the name is translated. Keep such a name by mapping it to itself in the glossary: `"炎" = "炎"`.

## Development

```bash
pip install -e ".[dev,overlay]"
pytest
```

The tests build fake XP/VX/VX Ace games with real Ruby `Marshal` output (Ruby must be installed) and check that:

- untouched files stay byte-identical;
- Ruby can load what rpgtl writes;
- `restore` gives back exactly the original folder.

Translator backends are tested against a local fake server.

Layout:

| Path | What |
|---|---|
| `rpgtl/engines/rmarshal.py` | Ruby Marshal reader/writer (byte-identical round trip) |
| `rpgtl/engines/rgssad.py` | RGSSAD v1/v3 archive reader |
| `rpgtl/engines/events.py` | event commands, shared by XP–MZ |
| `rpgtl/engines/{mvmz,rgss}.py` | file formats per engine |
| `rpgtl/project.py` | backup, collect, write, restore |
| `rpgtl/translators.py` | backends and the translation pipeline |
| `rpgtl/overlay/` | screen capture, OCR, Qt overlay |
| `windows/` | double-click launchers |
