---
type: feedback
title: Manual verification scripts bypass test isolation
description: Ad-hoc GUI scripts write the real history.db and leave screenshots — how to verify without polluting user data
updatedAt: "2026-12-03T10:20:00.000Z"
---
`tests/conftest.py` redirects `index.DB_PATH` and terminology caches to `tmp_path`, but scripts run by hand (or by the upgrade run) import the real modules and therefore write the **real** `workspace/history.db` and `captures/`.

Observed 2026-12-03: a throwaway script called `history.add_judgments()` 80 times to screenshot the ledger dialog → 80 rows appeared in the user's real judgments table (baseline was 0). Cleaned afterwards with a targeted DELETE after checking the count; items stayed at the user's 55.

**How to apply:**
- Before any ad-hoc script that calls `history.add*` / `terminology` loaders, point them at a temp path (`index.DB_PATH = tmp`) or pass only read-only calls.
- Screenshots taken for layout checks go to `captures/_*.png` and must be deleted before finishing; `git status` must be clean.
- After the run, verify user data: `SELECT COUNT(*) FROM items` / `judgments` against the known baseline (items 55, judgments 0 as of 2026-12-03) and `settings.json` unchanged (`ui_scale`, `theme`, `win_w/h`).

**Editing lesson (2026-12-03):** rewriting a block by `s.index("anchor")` slicing deleted 60 lines of a neighbouring method (`_batch_transcribe_worker`) because the anchor text occurred earlier in the file; `py_compile` passed and the app only failed when constructed (`Studio()` → AttributeError). Use the edit tool with unique multi-line context, or verify `s.count(anchor) == 1`, and always construct the app (`hasattr` + one GUI smoke) before committing.
