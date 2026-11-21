# Verification recipes

Patterns proven on this machine (Windows, Python 3.13, tkinter).

## Compile every module

```bash
cd <workspace>
python -m py_compile lqa_studio.py osutil.py utils.py i18n.py theme.py widgets.py audio.py index.py
```

A new module means adding it to this list.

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

Run it once per theme, and once per UI language when you touched `i18n.py`. Missing `SMOKE_OK` or a non-zero exit is a failure. This catches construction errors (bad widget options, missing i18n keys causing exceptions, style lookups on the wrong theme).

## Encoding in this environment

The Windows console is GBK: Japanese/Korean and some Chinese output turns into mojibake or raises. Write results to a UTF-8 file and read the file back, or print ASCII markers only. Do not judge a feature broken because the terminal cannot render its text.

## Functional checks used before

- **Video output:** `ffprobe -v error -show_entries format=duration,size -of default=nw=1 <file>` proves the recording is playable, not just that ffmpeg exited.
- **Guard logic** (disk space, clipboard contention, capture conflict): monkeypatch the low-level function (`utils.disk_free`, `OpenClipboard`, `_capture_conflict`) to return a small value or fail N times, then assert the user-visible outcome and that no subprocess was started.
- **Transcription cancel:** a fake model that yields N segments; cancel partway; assert no partial `.txt` is written and the busy flag cleared.
- **i18n key parity:** load `i18n.STRINGS` and compare key sets between `zh` and `en` (and `ja`/`ko` when touched). Missing keys fall back silently, so assert equality instead of eyeballing the UI.

## Leave the workspace as found

- No `settings.json` may be created by tests; stub `save_settings` and assert the file still does not exist when it did not before.
- Delete only artifacts the test created (temp wav/txt/mp4), and check `captures/` ends as it started.
- `git status` should show nothing new except files that were already dirty when you began.
