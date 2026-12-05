---
type: feedback
title: Product direction for LQA Studio
description: The owner's bar, the two-edition split, and the narrowed goal — a single-user tool that keeps improving
updatedAt: "2026-12-03T19:30:00.000Z"
---
The owner called the early build "too prototype" and set the direction: i18n, visual polish, unambiguous naming, judgment automation over more capture buttons.

**Business path:** on 2026-11-22 the working answer was enterprise internal release as the main line, code kept open-source ready, commercialization deferred. On 2026-12-03 the owner narrowed it: "没人用，只有我用，已能继续开发为唯一目标，不用考虑我以外的用户" — the public repo is just the release channel, and continuous improvement for his own use is the goal. Do not spend effort on multi-user rollout concerns.

**Two editions (2026-11-30):** Pro = "无限进化版", keeps growing big; Lite = "极速版", the basic four (screenshot/audio/video/transcription) plus history, self-check and auto-update, polished and then frozen — explicitly without judgment. One codebase and a mode switch, not two forks.

**Visual work is delegated with full design freedom:** the owner asked for a separate aesthetics teammate and said not to prescribe designs ("完全不要告诉它具体怎么设计，任由它自由发挥"). Judge its output; do not dictate style.

**Why:** capture buttons alone do not make the tool valuable; the tester's real cost is comparing screen text with the language pack. Arbitrary naming and half-translated UI read as prototype.

**How to apply:**
- Every user-facing string goes through `i18n.t()`; all four languages (zh/en/ja/ko) are complete and in key parity (332 keys on 2026-11-25) — add a key to all four. Runtime text counts.
- Output folders stay disjoint: `screenshots/` (images), `audio/` (sound), `videos/` (video). Never `screen`/`screens`; `recordings` was rejected for overlapping audio.
- Visual polish is required: colors from the active theme, rounded cards, hover/press states, intentional light theme, no clipped controls at 1000×700.
- Keep the distribution surface current: `README.md`, `requirements.txt`, `LICENSE` (MIT), `build.py`, `build_mac.py`, `installer.iss`.
- Windows and Mac both have to be testable; platform work belongs in `osutil.py`, mode work behind `is_lite`, never scattered.
- Judgment automation (diff, terminology, format, score) outranks another capture option.

**Model discipline (2026-12-05):** the owner said both lines and every sub-task they spawn go on `byok-openai-codex/gpt-6.2-sol` with the highest reasoning and speed tier from now on — that connection reports `supportsFastMode: false`, so `effort: max` is the top. 无限开发 schedule `7984a9e4` carries model `byok-openai-codex/gpt-6.2-sol`, provider `byok-3250dde4-dc70-4c41-bce0-3539541cd568`, `effort: max`. Spawn sub-tasks with the same three values; never downgrade to save time or money.
