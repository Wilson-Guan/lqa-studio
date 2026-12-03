---
type: feedback
title: Manual verification scripts bypass test isolation
description: Ad-hoc GUI scripts write the real history.db and leave screenshots; check the baseline and clean up
updatedAt: "2026-12-03T10:20:00.000Z"
---
`tests/conftest.py` redirects `index.DB_PATH` and terminology caches to `tmp_path`, but scripts run by hand (or by the upgrade run) import the real modules and therefore write the **real** `workspace/history.db` and `captures/`.

Observed 2026-12-03: a throwaway script called `history.add_judgments()` 80 times to screenshot the ledger dialog → 80 rows appeared in the user's real judgments table (baseline was 0). Cleaned with a targeted DELETE after checking the count; items stayed at the user's 55.

**How to apply:**
- Before an ad-hoc script that calls `history.add*` or terminology loaders, point it at a temp path (`index.DB_PATH = tmp`) or use read-only calls.
- Screenshots taken for layout checks go to a temp or `visual-evidence/` area, never `captures/`; delete them before finishing and leave `git status` clean.
- After the run, verify user data: `SELECT COUNT(*) FROM items` / `judgments` against the count you recorded before starting, and confirm `settings.json` (`ui_scale`, `theme`, `win_w/h`) is unchanged.

**Editing lesson (2026-12-03):** rewriting a block via `s.index("anchor")` slicing deleted 60 lines of a neighbouring method (`_batch_transcribe_worker`) because the anchor text occurred earlier in the file; `py_compile` passed and the app only failed when constructed (`Studio()` → AttributeError). Use the edit tool with unique multi-line context, or assert `s.count(anchor) == 1`, and always construct the app before committing.
