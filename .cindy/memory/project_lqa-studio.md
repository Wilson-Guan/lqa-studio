---
type: project
title: LQA Studio
description: What this workspace builds, its two editions, the lanes that work on it, and how it ships
updatedAt: "2026-12-09T19:30:00.000Z"
---
LQA Studio is this workspace's product: a desktop localization-QA toolkit covering screenshot / audio / screen recording, offline transcription (faster-whisper), OCR + language-pack judgment (word and term diff, placeholder and length checks, four-tier score, optional LLM review), a judgment ledger, and a local history index. Python + tkinter; ffmpeg and tesseract are external; PyInstaller one-dir build.

- Two editions from one codebase: **Pro** (everything, keeps growing) and **Lite** (capture / transcription / history / self-check / auto-update only — no language-pack judgment, LLM, ledger or watch automation). Switch with the settings mode or `--lite`; `build.py --lite` trims judgment-only modules. Lite is fixed in scope: polish it, do not add modules.
- Code: `lqa_studio.py`, `osutil.py`, `utils.py`, `i18n.py`, `theme.py`, `widgets.py`, `audio.py`, `index.py`, `terminology.py`, `annotate.py`, plus `build.py`, `build_mac.py`, `installer*.iss`; `tests/` holds the pytest suite (867 tests on 2026-12-09).
- `APP_VER` in `utils.py` is the single version source (v1.8.389 on 2026-12-09); `git log` and `APP_VER` beat the `UPGRADE_PLAN.md` header. Docs: `README.md`, and `UPGRADE_PLAN.md` — its 待做 and 协作排程 sections are the live queue and lane rules.
- Lanes: this project owns features and gates; the aesthetics line owns pixels on `aesthetic/*` branches; the Mac verifier checks the Mac copy; a Localizer inspects the four-language UI. Same spot, one writer.
- Shipping: public repo `Wilson-Guan/lqa-studio`. A `v*` tag triggers CI, which publishes Pro/Lite × Setup/zip (four assets) and is checked by a daily silent install/uninstall smoke (details in `reference_release-and-mac`).
- Security invariant: every secret lives in gitignored `secrets.json` and in the `SECRET_KEYS` list, which settings export removes entirely and diagnostics packs redact. No internal token is hardcoded in source.
- Judgment output caliber: 0–100 in four tiers (fatal / must fix / acceptable / shippable) with a reason, not a bare verdict.
- Product position: capture evidence, point at the problem, export suggested updates. It never claims rows in the Feishu Buglist or writes the shared language-pack DB.
