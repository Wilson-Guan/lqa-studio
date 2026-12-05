---
name: lqa-studio-upgrade
description: Run one verified upgrade cycle on the LQA Studio desktop app in this workspace — choose a topic, change the code, prove it on Windows, commit and push, and record it in the blueprint. Use for the "无限开发" schedule, or whenever this project needs a single improvement landed safely.
---

# LQA Studio upgrade cycle

One topic per cycle. Finish, verify and commit before reporting.

## 0. Model discipline

Everything this project runs uses `byok-openai-codex/gpt-6.2-sol` on provider `byok-3250dde4-dc70-4c41-bce0-3539541cd568` with `effort: max` — the schedule and every sub-task it spawns (`cindy_subagent` takes `model`, `provider`, `thinking`). That connection reports `supportsFastMode: false`: max effort is the highest and fastest it goes, so never switch models or dial effort down to save time or money. The owner set this on 2026-12-05.

Sub-task spawns that cannot carry the model (for example a tool that has no model parameter) inherit the parent — check before assuming.

## 1. Look before touching

- `git status` and `git log --oneline -10`. If files are dirty that you did not write, another run is editing this workspace: stop, leave them alone, report. Details in memory `feedback_concurrent-writes`.
- Read the last sections of `UPGRADE_PLAN.md` (已完成 / 待做 / 最近一次升级). Items listed as done are done; do not redo them.
- Pick one topic you can finish and verify in this run, touching as few shared files as possible. Order of preference: a real bug, an item from 待做, then polish.

## 2. Change

- All user-facing text goes through `i18n.t("key")`; add the key to all four languages (`zh`/`en`/`ja`/`ko`) in `i18n.py`. `t()` falls back to English, then Chinese, so a missing key shows the wrong language silently.
- Colors come from the active theme (`T.*`); never hardcode a color that must flip between light and dark.
- UI code must work in both editions. Guard Pro-only blocks with `is_lite`; Lite is deliberately frozen (no judgment, LLM, ledger or watch automation), so polish it instead of adding modules.
- Every secret goes into `SECRET_KEYS` (and `secrets.json`), never into source. Export must remove those keys outright; diagnostics redact them.
- Platform operations belong in `osutil.py` (`IS_WIN` / `IS_MAC` branches), not in UI code.
- Bump `APP_VER` in `utils.py` — patch for fixes, minor for features.
- Append one dated entry under 最近一次升级 in `UPGRADE_PLAN.md`: topic, cause, how verified. No diffs, no step log.

Do not write the Feishu Buglist or the shared language-pack DB: export a CSV the tester applies. That boundary needs the owner's explicit approval.

## 3. Prove it

- `python -m py_compile` every module.
- `python -m pytest tests/ -q` — the suite guards the pure functions and the CLI paths. Expect several minutes on Windows; a single failure in the history-paging test is usually transient, re-run that file before calling it broken.
- The stubbed GUI smoke run in `references/verification.md`, in **both** Pro and Lite mode, plus a functional check for the behavior you changed.
- For anything visual, run the app and look at real screenshots at 1000×700, not just code assertions (`references/verification.md`).

Tests must not write `settings.json` and must not delete user files; remove only artifacts the test created.

## 4. Commit, then release

- `git add` only the files you changed, commit in Chinese in the existing style (`主题：一句话原因`) and push to `main`.
- `git show --stat HEAD` to confirm your files are in. If another commit absorbed them, verify content and add only what is missing.
- Report in one short block: conclusion, what changed and why, how it was verified (with time), what remains.
- To publish: bump `APP_VER`, then `git tag vX.Y.Z && git push origin vX.Y.Z`. GitHub Actions runs pytest and publishes four assets (Pro/Lite setup + zip). Do not hand-build and hand-upload a release.
- Aesthetic work arrives as `aesthetic/*` branches from the separate line; review and merge those into `main` instead of editing that branch.

## Reference

- `references/verification.md` — smoke skeleton (Pro + Lite), visual matrix, pytest and pyflakes, CI gotchas, Mac checks, cleanup.
