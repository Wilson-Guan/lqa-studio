---
type: feedback
title: Product direction for LQA Studio
description: The owner's bar, the two-edition split, quality-over-quantity aesthetics, and the narrowed single-user goal
updatedAt: "2026-12-09T19:30:00.000Z"
---
The owner called the early build "too prototype" and set the direction: i18n, visual polish, unambiguous naming, judgment automation over more capture buttons.

**Business path:** on 2026-11-22 the working answer was enterprise internal release as the main line, code kept open-source ready, commercialization deferred. On 2026-12-03 the owner narrowed it: "没人用，只有我用，已能继续开发为唯一目标，不用考虑我以外的用户" — the public repo is just the release channel, and continuous improvement for his own use is the goal. Do not spend effort on multi-user rollout concerns.

**Two editions (2026-11-30):** Pro = "无限进化版", keeps growing big; Lite = "极速版", the basic four (screenshot/audio/video/transcription) plus history, self-check and auto-update, polished and then frozen — explicitly without judgment. One codebase and a mode switch, not two forks.

**Quality over quantity (2026-12-04):** after a run of theme variants the owner said "质不是量，单套皮肤好看比十个丑皮肤强" and "默认主题就像旧时代的产物". The default theme is the product; no more skin variants, no cosmetic churn. The target is the feel of a mature brand, not decoration. Visual direction is his: he drives the aesthetics line personally, so the engineering line judges output (clipping, squeeze, missing keys, tests) instead of prescribing styles.

**Model discipline (2026-12-05):** the owner said both lines and every sub-task they spawn go on `byok-openai-codex/gpt-6.2-sol` with the highest reasoning and speed tier from now on ("你们自己和你们派的子任务，未来都按 6.2-sol 最高规格走"). That connection reports `supportsFastMode: false`, so `effort: max` is the top. Spawn sub-tasks with the same model/provider/effort; never downgrade to save time or money.

**Why:** capture buttons alone do not make the tool valuable; the tester's real cost is comparing screen text with the language pack. Arbitrary naming and half-translated UI read as prototype.

**How to apply:**
- Every user-facing string goes through `i18n.t()`; all four languages (zh/en/ja/ko) are complete and in key parity — add a key to all four. Runtime text counts.
- Error text comes from a code, not a raw exception message: the lower layer returns a code, the UI maps it through `t()`, and the original text goes to `logs/failures.log`. A Chinese exception surfaced in the en/ja/ko UI is a bug.
- Output folders stay disjoint: `screenshots/` (images), `audio/` (sound), `videos/` (video). Never `screen`/`screens`; `recordings` was rejected for overlapping audio.
- Visual polish is judged at the minimum window and on short screens, not just the default size; no clipped controls, no squeezed bars, four languages.
- Keep the distribution surface current: `README.md`, `requirements.txt`, `LICENSE` (MIT), `build.py`, `build_mac.py`, `installer*.iss`.
- Windows and Mac both have to be testable; platform work belongs in `osutil.py`, mode work behind `is_lite`, never scattered.
- Judgment automation (diff, terminology, format, score) outranks another capture option.
