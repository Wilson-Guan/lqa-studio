---
type: project
title: LQA Studio
description: What this workspace builds, where current state is documented, and how it ships
updatedAt: "2026-11-22T00:00:00.000Z"
---
LQA Studio is this workspace's product: a desktop localization-QA toolkit for screenshot / audio / screen recording, offline transcription (faster-whisper), OCR + language-pack comparison, and a local history index. Python + tkinter; ffmpeg and tesseract are external; packaged with PyInstaller.

- Modules: `lqa_studio.py` (UI and flows), `osutil.py` (platform layer), `utils.py` (settings, update check, helpers), `i18n.py`, `theme.py`, `widgets.py`, `audio.py`, `index.py`.
- Current feature set and todo list live in `UPGRADE_PLAN.md`; user-facing feature list, shortcuts and build command live in `README.md`. Read them instead of keeping copies here.
- `APP_VER` in `utils.py` is the single version source (v1.7.2 on 2026-11-22). Builds land in `dist/LQA Studio/` (~280 MB).
- Code host: `https://github.com/xindong/lqa-studio` (private, company org).
- Product position: the tool captures evidence and compares it; testers paste results into the Feishu Buglist themselves. It does not claim rows or write them automatically.
