# RPG-Translator (`rpgtl`)

Play Japanese RPG Maker games in English, without decompiling each game by hand.

| Mode | Use it for | What it does |
|---|---|---|
| **File mode** (`rpgtl translate`) | RPG Maker **XP, VX, VX Ace, MV, MZ** | Translates the game's data files once, menus included. Best quality, no lag. |
| **Overlay mode** (`rpgtl overlay`) | **Any other game**: RPG Maker 2000/2003, Wolf RPG, visual novels... | Reads the game's text box from the screen (OCR) and shows the English on top. |

Use file mode whenever it supports the game, and the overlay for everything else.

Both modes share one **translation memory**. A line translated once is never translated again, in any game, so similar games and sequels get faster and cheaper over time.

## 1. Install

You need **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/). Tick "Add Python to PATH" when installing.

**Windows:** double-click `windows\install.bat`.

**Any system:**

```bash
pip install -e ".[overlay]"
```

Run this in this folder. Leave out `[overlay]` if you only want file mode, which needs no extra packages.

Check it works:

```bash
rpgtl test
```

This translates one sample line with the default translator (Google, free, needs internet).

## 2. Translate an RPG Maker game (file mode)

**Easiest (Windows):** drag the game's folder, the one containing `Game.exe`, onto `windows\Translate game (drop folder here).bat`. Wait for it to finish, then start the game as usual.

**Command line:**

```bash
rpgtl info      "D:\Games\SomeGame"
rpgtl translate "D:\Games\SomeGame"
```

`info` shows which RPG Maker version the game uses and how much Japanese text it has. `translate` translates the game and writes the English into it.

The first run of a big game can take a while. If it stops (internet drops, you press Ctrl+C), run the same command again: it continues where it left off.

What gets translated:

- dialogue and choices;
- item, skill, actor and enemy names, and descriptions;
- battle messages, menu terms and the game title.

What is left alone on purpose: script code, plugin commands and notes. Changing those would break the game.

### Fix a bad line

1. Open `<game folder>\rpgtl\strings.json` in a text editor. Each entry is `"Japanese original": "English translation"`.
2. Change the English you don't like and save.
3. Run:

```bash
rpgtl apply "D:\Games\SomeGame"
```

Your fixes are remembered and reused in every other game that has the same line.

### Undo everything

```bash
rpgtl restore "D:\Games\SomeGame"
```

Or drag the folder onto `windows\Restore game (drop folder here).bat`. The game goes back exactly to how it was. Your `strings.json` is kept, so translating again later is instant.

### Text runs off the edge of the message box

Some games use a bigger font or a different window. Translate again with a smaller width:

```bash
rpgtl translate "D:\Games\SomeGame" --width 46 --face-width 36
```

`--width` is the line length in characters; `--face-width` is used when a character portrait is shown. The defaults are:

| Engine | Width | With a face |
|---|---|---|
| MV | 54 | 42 |
| MZ | 58 | 46 |
| VX / VX Ace | 44 | 34 |
| XP | 42 | — |

## 3. Translate any game on screen (overlay mode)

1. Start the game and get to a screen with text.
2. Run `windows\Overlay (select text box).bat`, or:

```bash
rpgtl overlay --select
```

3. Drag a box tightly around the game's text window.
4. Play. The English appears over the text box about a second after each line finishes typing.

Next time, `rpgtl overlay` (or `windows\Overlay (last box).bat`) reuses the same box.

A tray icon (**訳**) lets you pause, translate again now, hide the overlay, show the Japanese too, copy the Japanese text, or quit. Mouse clicks go straight through the overlay to the game.

Useful options:

| Option | What it does |
|---|---|
| `--window "title"` | Windows only: the box follows the game window when you move it. Use part of the window's title. |
| `--mode full` | Translate every piece of text in the box in place, not just one text window. |
| `--position below` | Show the English under the text box instead of over it. |
| `--interval 10` | Check the screen every 10 seconds instead of every second. |
| `--font-size 22` | Bigger or smaller English text. |

### OCR setup

The overlay needs an OCR engine to read Japanese:

| Engine | How to get it | Notes |
|---|---|---|
| **Windows OCR** (default on Windows) | In PowerShell, run as administrator: `Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"` | Fast, offline. |
| **Tesseract** | Windows: [installer](https://github.com/UB-Mannheim/tesseract/wiki), and tick Japanese. Linux: `sudo apt install tesseract-ocr tesseract-ocr-jpn` | Works everywhere. |
| **manga-ocr** | `pip install -e ".[manga-ocr]"` (about 400 MB download) | Most accurate on fancy fonts, slower. Use with `--ocr manga-ocr`. |

Tips for better OCR:

- Keep the box tight around the text.
- Run the game at 2x size or fullscreen; tiny pixel fonts read badly.

## 4. Choosing a translator

Add `-b <name>` to any command, or set it once in the config file (section 5).

| Translator | What you need | Good for |
|---|---|---|
| `google` (default) | internet | Free, no account. Fine for most games. |
| `deepl` | a free [DeepL API key](https://www.deepl.com/pro-api) in the `DEEPL_API_KEY` environment variable | Better quality. 500,000 characters a month free. |
| `ollama` | [Ollama](https://ollama.com) installed, then `ollama pull qwen2.5:7b` | **Offline, best for dialogue and slang.** Larger models (14b, 32b) are better if your graphics card can run them. |
| `openai` | LM Studio, KoboldCpp or another OpenAI-compatible server | Any local AI model. Set its address in the config. |
| `sugoi` | Sugoi Translator's offline server running | A popular offline Japanese→English translator. |

Examples:

```bash
rpgtl translate "D:\Games\SomeGame" -b ollama -m qwen2.5:14b
rpgtl overlay -b deepl
```

To redo a game with a better translator, add `--no-cache`. Your hand-made fixes are still kept.

```bash
rpgtl translate "D:\Games\SomeGame" -b ollama --no-cache
```

## 5. Settings

On first run a config file is created at:

| System | Path |
|---|---|
| Windows | `%APPDATA%\rpgtl\config.toml` |
| Linux | `~/.local/share/rpgtl/config.toml` |
| macOS | `~/Library/Application Support/rpgtl/config.toml` |

You can set there:

- the default translator and the Ollama/LM Studio model and address;
- message widths;
- overlay font size and opacity;
- a **glossary**.

Glossary entries fix how names are translated:

```toml
[glossary]
"アリス" = "Alice"
"魔王" = "Demon Lord"
```

The translation memory (`memory.sqlite`) is in the same folder. Commands for it:

```bash
rpgtl cache stats                 # how many lines are remembered
rpgtl cache export memory.json    # back it up or share it
rpgtl cache import memory.json    # also accepts a game's strings.json
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `No RPG Maker ... data found` | Point at the folder that contains `Game.exe`. For RPG Maker 2000/2003 or other engines, use the overlay. |
| The game crashes or a menu breaks after translating | Run `rpgtl restore`. A plugin may look things up by their Japanese name; add that name to the glossary mapped to itself (`"炎" = "炎"`) and translate again. |
| Some menus are still Japanese | They are drawn by the game's own scripts or plugins, which file mode leaves alone. Use the overlay for those screens. |
| `translation backend failed: HTTP 429` | Google is rate limiting you. Wait and run again (it resumes), or switch to `ollama`/`deepl`. |
| `OCR unavailable` | Install one of the OCR engines in section 3. |
| Overlay shows nothing | Make sure the box covers the text and that the text is Japanese. Use the tray icon's "Translate again now". |
| Game packed as a single exe | Unpack it first (for example with EVBunpack), then translate the unpacked folder. |

## All commands

| Command | What it does |
|---|---|
| `rpgtl info GAME` | engine and amount of text |
| `rpgtl translate GAME` | translate the game (keeps a backup) |
| `rpgtl translate GAME --no-write` | only fill `strings.json`, don't change the game |
| `rpgtl extract GAME` | write all Japanese text to `strings.json`, untranslated, for translating by hand |
| `rpgtl apply GAME` | write the game from your edited `strings.json` |
| `rpgtl restore GAME` | put the original files back |
| `rpgtl overlay` | screen translation for any game |
| `rpgtl cache ...` | manage the translation memory |
| `rpgtl test "テキスト"` | check that a translator works |

Run any command with `--help` for every option.
