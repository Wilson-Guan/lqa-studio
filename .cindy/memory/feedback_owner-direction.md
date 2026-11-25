---
type: feedback
title: Product direction for LQA Studio
description: The owner's bar and the chosen business path — i18n, visual polish, enterprise distribution, both platforms, unambiguous naming
updatedAt: "2026-11-25T19:30:00.000Z"
---
The owner called the early build "too prototype" and set the direction: make it distributable inside the company, worth open-sourcing, built on an i18n architecture, and visually good. Asked on 2026-11-22 whether the future is enterprise distribution, open source or commercialization; the working answer, acted on since, is: **enterprise internal release is the main line, keep the code open-source ready (secrets externalized, MIT), defer commercialization** until judgment automation is deep enough to be a platform. The owner has not contradicted this.

**Why:** capture buttons alone do not make the tool valuable; the tester's real cost is comparing screen text with the language pack. The owner also treats arbitrary naming and half-translated UI as prototype signals.

**How to apply:**
- Every user-facing string goes through `i18n.t()`; all four languages (zh/en/ja/ko) are complete and in key parity (332 keys each on 2026-11-25) — add a key to all four, not just zh/en. Runtime text (toasts, logs, placeholders) counts.
- Output folders stay semantically disjoint: `screenshots/` (images), `audio/` (sound), `videos/` (video). Never `screen`/`screens`; `recordings` was rejected because it also covers audio.
- Visual polish is a requirement, not a later nicety: colors come from the active theme, cards have rounded corners, buttons have hover/press states, light theme must look intentional.
- Keep the distribution surface current: `README.md`, `requirements.txt`, `LICENSE` (MIT), `build.py`, `build_mac.py`, `installer.iss`.
- Windows and Mac both have to be testable. Platform-specific work belongs in `osutil.py`; do not scatter `sys.platform` branches through the UI.
- When choosing what to build, judgment automation (word diff, terminology, format checks, scoring) outranks another capture option.
