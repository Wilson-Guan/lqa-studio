---
type: feedback
title: Product direction for LQA Studio
description: The owner's bar for this product — i18n, visual polish, open-source/enterprise distribution, both platforms, unambiguous naming
updatedAt: "2026-11-22T00:00:00.000Z"
---
The owner called the early build "too prototype" and set the direction: make it distributable inside the company, worth open-sourcing, built on an i18n architecture, and visually good.

**Why:** capture buttons alone do not make the tool valuable; testers' real cost is comparing screen text with the language pack. The owner also rejected arbitrary naming and half-translated UI as signs of a prototype.

**How to apply:**
- Every user-facing string goes through `i18n.t()`; zh and en must both be complete, ja/ko may fall back to English. Runtime text (toasts, logs, placeholders) counts, not just labels.
- Output folders stay semantically disjoint: `screenshots/` (images), `audio/` (sound), `videos/` (video). Never `screen`/`screens`; `recordings` was rejected because it also covers audio.
- Visual polish is a requirement, not a later nicety: colors come from the active theme, cards have rounded corners, buttons have hover/press states, light theme must look intentional.
- Keep the distribution surface current: `README.md`, `requirements.txt`, `LICENSE` (MIT), `build.py`.
- Windows and Mac both have to be testable eventually. Platform-specific work belongs in `osutil.py`; do not scatter `sys.platform` branches through the UI.
- When choosing what to build, the highest-value automation is judgment (word-level diff against the language pack), not more capture options.
