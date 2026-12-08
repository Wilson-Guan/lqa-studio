# Verification recipes

Patterns proven on this machine (Windows, Python 3.13, tkinter).

## Compile every module

```bash
cd <workspace>
python -m compileall -q .
python -m pytest tests/ -q
```

The codebase is 14 modules; `compileall` also covers `tests/`. The pytest suite has 867 tests (2026-12-09) and a full run can take tens of minutes under load — run the touched test files first, then the whole suite before committing. If you changed a pure function, extend the suite rather than relying on the smoke run.

## Lint for leftovers

```bash
python -m pyflakes lqa_studio.py utils.py
```

Unused imports and undefined names show up here; the suite will not catch them. A re-export removed by refactoring fails only at import time in the GUI — the smoke run catches that.

`utils.py` intentionally re-exports names from `osutil.py`, so pyflakes reports those as unused; keep them, and judge each line instead of clearing the whole list.

## GUI smoke without touching real settings

Stub settings *before* importing the app, shorten `mainloop`, and print a marker only on success:

```python
import tkinter as tk, utils
utils.load_settings = lambda: dict(utils.default_settings(), theme="light")  # also run "dark"
utils.save_settings = lambda s: None
_orig = tk.Tk.mainloop
def _short(self, n=0):
    self.after(8000, self.destroy)
    _orig(self, n)
tk.Tk.mainloop = _short
import lqa_studio
lqa_studio.main()
print("SMOKE_OK")
```

Run it once per theme, and once per UI language when you touched `i18n.py`. Run it in both editions: keep `sys.argv = ["lqa_studio.py"]` for Pro, and set `sys.argv = ["lqa_studio.py", "--lite"]` before importing for Lite. Missing `SMOKE_OK` or a non-zero exit is a failure. This catches construction errors (bad widget options, missing i18n keys causing exceptions, style lookups on the wrong theme, a Pro-only widget leaking into Lite).

## Encoding in this environment

The Windows console is GBK: Japanese/Korean and some Chinese output turns into mojibake or raises. Write results to a UTF-8 file and read the file back, or print ASCII markers only. Do not judge a feature broken because the terminal cannot render its text.

CI is stricter: the GitHub Actions Windows runner decodes process output as cp1252, so a Chinese `print()` in `build.py` fails the build with `UnicodeEncodeError`. Keep build-script output ASCII (docstrings can stay Chinese).

## Functional checks used before

- **Video output:** `ffprobe -v error -show_entries format=duration,size -of default=nw=1 <file>` proves the recording is playable, not just that ffmpeg exited.
- **Guard logic** (disk space, clipboard contention, capture conflict): monkeypatch the low-level function (`utils.disk_free`, `OpenClipboard`, `_capture_conflict`) to return a small value or fail N times, then assert the user-visible outcome and that no subprocess was started.
- **Transcription cancel:** a fake model that yields N segments; cancel partway; assert no partial `.txt` is written and the busy flag cleared.
- **i18n key parity:** load `i18n.STRINGS` and compare key sets across `zh`/`en`/`ja`/`ko`. Missing keys fall back silently, so assert equality instead of eyeballing the UI.
- **Release pipeline:** `git tag` + push only; a non-ASCII print or a failing test stops the release, so run the same commands locally first.

## Visual checks

Code assertions do not catch layout. Real defects (clipped switches, a missing bottom bar, an OCR toggle left in Lite, `--lite` persisting, system overlay windows in a dropdown, a one-pixel-wide button, a card 160 px too tall) were found only by running the app and looking at screenshots plus measuring request heights.

- Capture at 1000×700 (minimum) and the default 1180×820.
- **Short screen:** also create 1024×768 and 1024×728 (taskbar deducted) windows, and sweep 700/660/620/580/560/500 px when touching a dense page. Scrolling starts only below roughly 600 px.
- Set the window size **after** `Studio(root)` is constructed — `_build()` calls `root.geometry("1180x820")` (Pro) or `1000x700` (Lite) and overrides an earlier request. Update idletasks/update a few times before asserting.
- A Canvas container requests 7 cm (~265 px) by default and inflates its parent; `ThinScroll` must use `height=1`. 
- A screenshot cannot prove that nothing is clipped: content outside the window is never rendered. Compare requested height with available height, and check that each control's measured text width fits its widget width.
- Cover Pro and Lite, light and dark, and all four languages; look for missing bottom bars, dropdowns containing system overlay/IME windows, wrong gallery counts, and Pro controls in Lite.
- Keep evidence outside `captures/` (for example `visual-evidence/<topic>/`) and delete throwaway shots before finishing.

## CI pipeline gotchas

- The test job needs the full `requirements.txt`; some tests import faster-whisper.
- Pro and Lite builds must remove only their own `dist` subfolder — an `rmtree("dist")` erased the other package.
- The runner decodes output as cp1252: non-ASCII `print()` fails, so degrade with `errors="replace"` or print ASCII.
- CI has no `secrets.json`; tests must stub tokens and table ids explicitly.

## Mac checks

- The Mac copy is read-only: `~/lqa-studio` is not a git repo and has no credentials. Sync with `sync_to_mac.sh` (every module). A partial `scp` produced `ImportError` twice; never copy a subset.
- The verifier kills GUI processes after ~15 s, so use `--smoke-shot`, `--smoke-win-shot` or `--smoke-video`; each prints `SMOKE_*_OK`/`FAIL` and exits. Button-level behaviour still needs a desktop session.
- Screen Recording, Microphone and Accessibility permissions are granted once by the owner; a missing permission looks like an empty result, not an error.

## Leave the workspace as found

- No `settings.json` may be created by tests; stub `save_settings` and assert the file still does not exist when it did not before. Path globals (`SETTINGS_PATH`, `SECRETS_PATH`, `index.DB_PATH`, caches) belong in `tests/conftest.py`.
- Delete only artifacts the test created (temp wav/txt/mp4), and check `captures/` ends as it started.
- **Close what you open.** Stub both `open_path` and `reveal_in_folder` in tests; a diagnostics test that only stubbed one opened two Explorer windows per full run and the owner noticed. After a GUI or smoke run, check for leftover app processes, Explorer windows and temp directories, and remove only those the run created.
- `git status` should show nothing new except files that were already dirty when you began.
