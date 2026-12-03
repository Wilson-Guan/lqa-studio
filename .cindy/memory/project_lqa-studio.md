---
type: project
title: LQA Studio
description: What this workspace builds, where current state is documented, and how it ships
updatedAt: "2026-11-25T19:30:00.000Z"
---
LQA Studio is this workspace's product: a desktop localization-QA toolkit covering screenshot / audio / screen recording, offline transcription (faster-whisper), OCR + language-pack judgment (word diff, terminology, placeholder and length checks, optional LLM review), a judgment ledger, and a local history index. Python + tkinter; ffmpeg and tesseract are external; PyInstaller one-dir build.

- Modules: `lqa_studio.py` (UI and flows), `osutil.py` (platform layer), `utils.py` (settings, update check, helpers), `i18n.py`, `theme.py`, `widgets.py`, `audio.py`, `index.py`, `terminology.py`, `annotate.py`; `tests/` holds the pytest suite.
- `APP_VER` in `utils.py` is the single version source (v1.8.25 on 2026-11-25). `git log` and `APP_VER` are authoritative; the header of `UPGRADE_PLAN.md` can lag behind.
- Docs: `UPGRADE_PLAN.md` (topic history, todo, lessons) and `README.md` (features, shortcuts, build, release). Read them instead of keeping copies here.
- Shipping: private repo `Wilson-Guan/lqa-studio` (old `xindong/lqa-studio` is legacy, keep releases readable until all installs migrate). A `v*` tag pushed to GitHub triggers Actions, which runs pytest and then publishes an installer plus a portable zip (details in `reference_release-and-mac`). Local builds land in `dist/LQA Studio/`.
- Sensitive values (Feishu token, sheet, langpack path) live in gitignored `secrets.json`; `utils.default_settings()` only holds placeholders, and settings export redacts the token.
- Judgment output caliber adopted 2026-11-23: a 0–100 score in four tiers (fatal / must fix / acceptable / shippable) with a reason, not a bare verdict.
- Product position: capture evidence, point at the problem, and export suggested updates for the tester to apply. It does not claim rows in the Feishu Buglist or silently write the shared language-pack DB.
