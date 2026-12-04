---
type: reference
title: The aesthetics line
description: Who owns visual work, the boundaries it runs under, and how its branches reach main
updatedAt: "2026-12-04T12:30:00.000Z"
---
On 2026-12-03 the owner created a separate teammate, `LQA Studio 美学专家`, and delegated all visual design to it: make the product beautiful and premium, keep going without asking, and **do not prescribe the design** — its taste is the authority.

The product engineer (this project) set these boundaries and keeps them:
- Visual layer only: palette, type, spacing, radius, hierarchy, motion, icons, whitespace. No business logic, no new features.
- Both editions must look right (Pro and Lite); four languages without truncation; no clipped control at the 1000×700 minimum window; `pytest` green before reporting.
- Commit only on `aesthetic/<topic>` branches in an isolated worktree; never push `main`, never tag or release. Report the branch, what changed, key before/after differences, and test results.
- This project reviews and merges those branches into `main` (example merge: `f3120ee`, card/button hierarchy). Resolve conflicts by asking the line to rebase, not by editing its branch.

Operational facts: its schedule is `*/20 * * * *`, silent when idle, running `openai/gpt-6-luna` through the `xd` provider — vision-capable and cheap enough (~¥0.02–0.10 per round). `GPT-6.2 Sol` stays unusable until the owner files the company GPT permission work order, and costs about five times more.

## 2026-12-04：主人亲自接管，分线主导

主人对十轮「像素级微调」不满意，决定**亲自带着美学专家定方向**，在此期间由它主导视觉。因此：

- 美学专家的**定时任务已暂停**（`a7294a2f-…`）。它现在由主人在对话里直接驱动，避免「定时轮 + 直聊」两个写手同时改同一个副本。恢复它之前先确认主人已经收工。
- 它现在跑 `byok-openai-codex/gpt-6.2-sol`（GPT 权限已开通）。若将来重开定时任务，模型用 `byok-openai-codex/gpt-6.2-sol`，别再退回 Luna。
- 产品工程师这边：**不再替它设计、不再挑视觉方向**；只做正确性门禁（裁字、压扁、i18n 缺键、测试红、业务逻辑被改）。
- **美学分支合入不再递增 `APP_VER`**：版本号只由功能线递增。之前连续四轮撞车都出在这一行。
- 功能线的 prompt 已改成「只做工程，不碰视觉层」，减少与分线抢同一批文件。
