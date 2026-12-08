---
type: feedback
title: Manual verification scripts bypass test isolation
description: Ad-hoc GUI scripts write the real history.db and leave screenshots; check the baseline and clean up
updatedAt: "2026-12-04T14:05:00.000Z"
---
`tests/conftest.py` redirects `index.DB_PATH` and terminology caches to `tmp_path`, but scripts run by hand (or by the upgrade run) import the real modules and therefore write the **real** `workspace/history.db` and `captures/`.

Observed 2026-12-03: a throwaway script called `history.add_judgments()` 80 times to screenshot the ledger dialog → 80 rows appeared in the user's real judgments table (baseline was 0). Cleaned with a targeted DELETE after checking the count; items stayed at the user's 55.

Observed 2026-12-04: `conftest.py` did not isolate `utils.SETTINGS_PATH`, so a test that saved settings overwrote the **real** `workspace/settings.json` — `langpack_db` ended up pointing at a `%TEMP%/pytest-of-…` three-row database (self-check then reported "语言包条目 3 条"). Fixed in v1.8.227 by redirecting `SETTINGS_PATH`/`SECRETS_PATH` in conftest; the polluted value was cleared and the original file kept as `settings.json.bak-20261204_212206`.

**How to apply:**
- Before an ad-hoc script that calls `history.add*` or terminology loaders, point it at a temp path (`index.DB_PATH = tmp`) or use read-only calls.
- Screenshots taken for layout checks go to a temp or `visual-evidence/` area, never `captures/`; delete them before finishing and leave `git status` clean.
- **Do not leave windows or processes behind.** On 2026-12-04 the owner complained "你们测时候开了一堆，也从来不帮我关上": pytest's diagnostics cases exercised `_export_diagnostics()`, which calls `reveal_in_folder()`, and the tests only stubbed `open_path` — every full run opened two Explorer windows. Stub the reveal/open helpers in tests (not just one of them), close anything a test opens, and check for leftover windows and temp directories after a GUI or smoke run.
- After the run, verify user data: `SELECT COUNT(*) FROM items` / `judgments` against the count you recorded before starting, and confirm `settings.json` (`ui_scale`, `theme`, `win_w/h`, `langpack_db`) is unchanged — `langpack_db` must point at a real language pack, not `%TEMP%/pytest-of-…`.
- Anything in `utils` that names a path on disk (`SETTINGS_PATH`, `SECRETS_PATH`, `DB_PATH`, cache paths) must be redirected in `conftest.py`; otherwise one `save_settings()` call rewrites the owner's real config.

**Editing lesson (2026-12-03):** rewriting a block via `s.index("anchor")` slicing deleted 60 lines of a neighbouring method (`_batch_transcribe_worker`) because the anchor text occurred earlier in the file; `py_compile` passed and the app only failed when constructed (`Studio()` → AttributeError). Use the edit tool with unique multi-line context, or assert `s.count(anchor) == 1`, and always construct the app before committing.
