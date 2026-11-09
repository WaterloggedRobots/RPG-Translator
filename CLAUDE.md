# RPG-Translator: context for Claude

`rpgtl` translates Japanese games into English. **File mode** rewrites RPG Maker XP/VX/VX Ace/MV/MZ data files. **Overlay mode** OCRs a screen region and draws translations on top, for any game. Both modes share one SQLite translation memory. User docs are in [README.md](README.md); keep them in step with behaviour changes.

The user plays on Windows (games may also run in a Windows VM or under Wine). Development happens on Linux. Everything Windows-specific must degrade cleanly elsewhere.

## Layout

| Path | Role |
|---|---|
| `rpgtl/cli.py` | argparse commands; config overrides from flags |
| `rpgtl/config.py` | `config.toml` defaults (`DEFAULT_CONFIG`), data dir (`RPGTL_HOME` overrides) |
| `rpgtl/project.py` | per-game flow: detect → backup → collect → translate → write; `apply`, `restore` |
| `rpgtl/text.py` | control-code regex, `protect`/`unprotect` placeholders, Japanese detection, line joining, speaker detection, width-aware `wrap` |
| `rpgtl/translators.py` | backends (`google`, `deepl`, `ollama`, `openai`, `sugoi`, `dummy`) and the `Translator` pipeline |
| `rpgtl/cache.py` | `TranslationMemory`, keyed by `(backend, src)`; backend `manual` always wins |
| `rpgtl/engines/rmarshal.py` | Ruby Marshal 4.8 reader/writer |
| `rpgtl/engines/rgssad.py` | RGSSAD v1 (XP/VX) and v3 (VX Ace) archive reader, plus test-only packers |
| `rpgtl/engines/events.py` | event-command processing shared by all versions; `JsonAdapter` / `MarshalAdapter` |
| `rpgtl/engines/base.py` | `DB_FIELDS` table and the generic walk over data files |
| `rpgtl/engines/mvmz.py`, `rgss.py` | format-specific load/save, field access, System terms |
| `rpgtl/engines/detect.py` | engine detection, `Dialect` (wrap widths, XP quirks) |
| `rpgtl/overlay/` | `capture.py` (mss, Win32 window tracking, capture exclusion), `ocr.py` (Windows OCR / Tesseract / manga-ocr, line grouping), `app.py` (PySide6 UI, worker thread) |
| `windows/*.bat` | double-click launchers (CRLF enforced by `.gitattributes`) |
| `tests/` | pytest; Ruby fixture builder `make_rgss_game.rb`, Ruby checker `dump_rgss.rb` |

## How file mode works

1. Detect the engine and back up the original data files to `<game>/rpgtl/backup/`.
2. For RGSS archives, `prepare()` first extracts the **whole** archive into the game folder and renames it `*.rpgtl-off`, because RGSS prefers the archive over loose files. The extracted paths go in `state.json` so `restore` can delete them.
3. **Every later run reads sources from the backup**, never from the already-translated files.
4. One walk serves both collecting and writing. `Engine.process(stem, obj, tl)` calls `tl(src, kind)`: the collector records the source and returns `None`, the writer returns a translation or `None`. Don't add a second walker.
5. Kinds: `dialogue`, `scroll`, `choice`, `name`, `desc`, `msg`, `suffix`, `term`.
   - `suffix` marks battle/state messages appended to a name (`は毒にかかった！`). The pipeline adds a `{n}` subject placeholder for the translator and strips it afterwards, giving `" was poisoned!"`.
6. Messages (101 + 401…):
   - The lines are joined, an optional speaker first line is split off, and the result is translated as one paragraph.
   - It is re-wrapped and **re-paginated into new 101 headers** of at most `lines_per_page` lines. The speaker line is repeated on each page.
   - XP is different: the first text line lives in the 101 itself (`Dialect.xp_text_in_101`).
7. `strings.json` maps source to translation and is the hand-edit surface. `apply` records edits that differ from the machine translation in the memory as `manual`.

## Invariants: don't break these

- **Never touch** script calls (355/655), comments (108/408), plugin commands (356/357), conditional branches, notes, event/map-info/common-event/troop names, `Scripts.*`, `MapInfos.*`, `plugins.js`. Games and plugins parse them.
- **Marshal must round-trip byte-identically.** This covers symbol and object link tables, `I` ivar wrappers, the original float text (`_Float.raw`) and `_dump` user types (`Table`, `Color`, `Tone`, kept as raw bytes). The tests compare against real Ruby output.
- **Strings:**
  - RGSS strings are `RString` (bytes + ivars). Create new ones with `copy_with()` so the encoding ivars carry over.
  - XP/VX strings carry no encoding ivar and are UTF-8.
  - MV/MZ JSON is written compact, UTF-8, with `ensure_ascii=False`.
- **Control codes** (`CONTROL_RE`, including `%1`/`%s`) never reach a backend raw: leading and trailing codes stay outside, inner ones become `{n}`. Codes the backend drops are re-appended by `unprotect`, never silently lost.
- **Text width** is measured with `display_width()`, which ignores codes but reserves room for expansions (`\N`, `\V`, `\I`). Never measure with `len()`.
- **Unchanged text stays byte-identical.** If a translation equals its source, or the source has no Japanese, the original lines are kept untouched (no re-wrap).
- **`restore` must reproduce the original folder exactly.** Only `rpgtl/strings.json` may remain.
- **Partial progress survives a failure.** The translation memory is written after every batch, so a crash or Ctrl+C resumes on the next run.

## Overlay notes

- The worker thread polls every `interval`. It runs OCR only after the frame changed **and then settled**, which waits for typewriter text to finish, and it skips text identical to the last read.
- Coordinates are physical pixels in the worker and logical in Qt. Convert with `_dpr()`, and call `make_dpi_aware()` first on Windows.
- Windows: `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` keeps the overlay out of captures. Elsewhere, or if that fails, the overlay is hidden for each capture through a `BlockingQueuedConnection`.
- `--window` (Win32 `EnumWindows`) is Windows-only and refused elsewhere.
- Tesseract quirks: pad images before OCR (`PAD`), and keep words with confidence `>= 0`. It reports correct kanji with confidence 0.
- **Not run so far:** the Windows-only paths (winocr, window tracking, capture exclusion). Verify on Windows before claiming they work.

## Testing

```bash
pip install -e ".[dev,overlay]"
python -m pytest -q
```

- Ruby is required for the RGSS tests, which skip without it. `make_rgss_game.rb <dir> <vxace|vx|xp>` builds a game; `dump_rgss.rb <file>` prints it as JSON via real `Marshal.load`.
- Game tests check that untouched files stay byte-identical, that Ruby loads the output, and that `restore` gives back the original snapshot.
- Backends are tested against a local fake HTTP server (`tests/test_backends.py`). The cloud sandbox's network blocks Google and other translation hosts, so live backend runs can only happen on the user's machine.
- To smoke-test the overlay on Linux:
  - packages: `xvfb-run`, `tesseract-ocr-jpn`, and Qt's system libraries (`libegl1`, `libxkbcommon-x11-0`, `libxcb-cursor0`, …);
  - run: `rpgtl overlay --backend dummy --ocr tesseract --region …`;
  - check: take a screenshot with mss.
- Always use `RPGTL_HOME` pointing at a temp dir when running the CLI manually, so the user's real memory and config aren't touched. `tests/conftest.py` does this automatically.

## Conventions

- Python 3.11+ (`tomllib`). File mode has **no third-party dependencies**: HTTP uses `urllib`. Overlay dependencies are an optional extra and imported lazily (`cli.cmd_overlay` reports a missing package).
- Never commit game files, extracted data or translations of a game. Test fixtures are generated at test time.
- **New backend:** subclass `Backend` (or `_LLMBackend` for chat models), implement `translate_batch(texts, kinds, glossary)` returning one string per input, register it in `BACKENDS`, add a fake-server test, and document it in README section 4.
- **New database field:** add it to `DB_FIELDS` in `engines/base.py` under its camelCase name. RGSS maps it to `@snake_case` automatically.
- **Versions:** bump `rpgtl/__init__.py` `__version__` with user-visible changes.

## Not supported yet (ideas, roughly by value)

- RPG Maker 2000/2003 file mode: LCF chunk format, Shift-JIS, codes 10110/20110 (message), 10140/20140 (choices).
- Wolf RPG Editor file mode.
- Translating plugin parameters in `plugins.js` / custom-script UI strings. Risky; would need an opt-in allowlist.
