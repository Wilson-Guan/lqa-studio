---
type: reference
title: The aesthetics line
description: Who owns visual work, the boundaries it runs under, and how its branches reach main
updatedAt: "2026-12-03T19:30:00.000Z"
---
On 2026-12-03 the owner created a separate teammate, `LQA Studio 美学专家`, and delegated all visual design to it: make the product beautiful and premium, keep going without asking, and **do not prescribe the design** — its taste is the authority.

The product engineer (this project) set these boundaries and keeps them:
- Visual layer only: palette, type, spacing, radius, hierarchy, motion, icons, whitespace. No business logic, no new features.
- Both editions must look right (Pro and Lite); four languages without truncation; no clipped control at the 1000×700 minimum window; `pytest` green before reporting.
- Commit only on `aesthetic/<topic>` branches in an isolated worktree; never push `main`, never tag or release. Report the branch, what changed, key before/after differences, and test results.
- This project reviews and merges those branches into `main` (example merge: `f3120ee`, card/button hierarchy). Resolve conflicts by asking the line to rebase, not by editing its branch.

Operational facts: its schedule is `*/20 * * * *`, silent when idle, running `openai/gpt-6-luna` through the `xd` provider — vision-capable and cheap enough (~¥0.02–0.10 per round). `GPT-6.2 Sol` stays unusable until the owner files the company GPT permission work order, and costs about five times more.
