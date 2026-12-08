---
name: lqa-studio-upgrade
description: Run one verified upgrade cycle on the LQA Studio desktop app in this workspace — choose a topic, change the code, prove it on Windows, commit and push, and record it in the blueprint. Use for the "无限开发" schedule, or whenever this project needs a single improvement landed safely.
---

# LQA Studio upgrade cycle

One topic per cycle. Finish, verify and commit before reporting.

## 0. Model discipline

Everything this project runs uses `byok-openai-codex/gpt-6.2-sol` on provider `byok-3250dde4-dc70-4c41-bce0-3539541cd568` with `effort: max` — the schedule and every sub-task it spawns (`cindy_subagent` takes `model`, `provider`, `thinking`). That connection reports `supportsFastMode: false`: max effort is the highest and fastest it goes, so never switch models or dial effort down to save time or money. The owner set this on 2026-12-05.

Sub-task spawns that cannot carry the model (for example a tool that has no model parameter) inherit the parent — check before assuming. The repo copy of `.cindy/automations/schedules.json` can lag the live scheduler; verify the schedule's actual model in Cindy before reporting it.

## 1. Look before touching

- `git status` and `git log --oneline -10`. If files are dirty that you did not write, another run is editing this workspace: stop, leave them alone, report. Details in memory `feedback_concurrent-writes`.
- Read `UPGRADE_PLAN.md`: the 待做 and 协作排程 sections are the live queue and lane rules, and the newest 最近一次升级 entries show what just landed. Items listed as done are done; do not redo them, and do not take an item owned by another lane.
- Pick one topic you can finish and verify in this run, touching as few shared files as possible. Order of preference: a real bug, an item from 待做, then polish.

## 2. Change

- All user-facing text goes through `i18n.t("key")`; add the key to all four languages (`zh`/`en`/`ja`/`ko`) in `i18n.py`. `t()` falls back to English, then Chinese, so a missing key shows the wrong language silently.
- Colors come from the active theme (`T.*`); never hardcode a color that must flip between light and dark.
- UI code must work in both editions. Guard Pro-only blocks with `is_lite`; Lite is deliberately frozen (no judgment, LLM, ledger or watch automation), so polish it instead of adding modules.
- Every secret goes into `SECRET_KEYS` (and `secrets.json`), never into source. Export must remove those keys outright; diagnostics redact them.
- Platform operations belong in `osutil.py` (`IS_WIN` / `IS_MAC` branches), not in UI code.
- Widget state stores a stable value or key, never the localized label; re-render the label through `t()`. Storing the label silently drops the setting when the UI language changes.
- Error text comes from a code returned by the lower layer (`need_token`, `fetch_failed`…), mapped in the UI through `t()`; the raw message goes to `logs/failures.log`, never into a dialog.
- Bump `APP_VER` in `utils.py` — patch for fixes, minor for features.
- Append one dated entry under 最近一次升级 in `UPGRADE_PLAN.md`: topic, cause, how verified. No diffs, no step log.

Do not write the Feishu Buglist or the shared language-pack DB: export a CSV the tester applies. That boundary needs the owner's explicit approval.

## 3. Prove it

- `python -m compileall -q .` (or `py_compile` every module) — the codebase is 14 modules; compileall also covers tests.
- `python -m pytest tests/ -q` — 867 tests on 2026-12-09 and a full run takes many minutes. Run the files you touched first, then the full suite before committing; do not use `-x` when the change touches shared UI code. A lone transient failure (history paging, Tk timing) may pass on re-run — say so rather than calling it green.
- The stubbed GUI smoke run in `references/verification.md`, in **both** Pro and Lite mode, plus a functional check for the behavior you changed.
- For anything visual, run the app and look at real screenshots at 1000×700 **and** a short screen (1024×728), not just code assertions (`references/verification.md`).

Tests must not write `settings.json` and must not delete user files; remove only artifacts the test created.

## 4. Commit, then release

- `git add` only the files you changed, commit in Chinese in the existing style (`主题：一句话原因`) and push to `main`.
- `git show --stat HEAD` to confirm your files are in. If another commit absorbed them, verify content and add only what is missing.
- Report in one short block: conclusion, what changed and why, how it was verified (with time), what remains.
- To publish: bump `APP_VER`, then `git tag vX.Y.Z && git push origin vX.Y.Z`. GitHub Actions runs pytest and publishes four assets (Pro/Lite setup + zip); the daily install smoke checks silent install/uninstall. Do not hand-build and hand-upload a release.
- Aesthetic work arrives as `aesthetic/*` branches from the separate line. Merge only after the four checks: four languages not clipped, nothing squeezed at 1000×700 (and short screens), i18n keys complete, business logic untouched. Do not bump `APP_VER` for an aesthetic merge, and resolve conflicts by asking that line to rebase.

## Reference

- `references/verification.md` — smoke skeleton (Pro + Lite), visual matrix, pytest and pyflakes, CI gotchas, Mac checks, cleanup.
