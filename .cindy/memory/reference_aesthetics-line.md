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

## 2026-12-04 起：主人亲自定方向

主人对十轮「像素级微调」不满意，决定亲自带美学专家定方向；同时要求「质不是量，单套皮肤好看比十个丑皮肤强」，先做好默认主题，不再加皮肤凑数。因此产品工程师这边：**不替它设计、不挑视觉方向**，只做正确性门禁（裁字、压扁、i18n 缺键、测试红、业务逻辑被改）。

排程状态随时间变过，别照搬旧结论：12-04 曾短暂停掉，12-05 主人又要求恢复为**每小时检查一次、不按钟交稿、一次一个主题**，跑 `byok-openai-codex/gpt-6.2-sol`（GPT 权限已开通），使用该连接最高推理与速度档。它在主人不在时也继续，别自行改它的排程或模型；需要变动以主人当前指令为准。

**合入协议（与 `UPGRADE_PLAN.md` 的协作排程一致）：**
- 只在 `aesthetic/*` 分支、隔离 worktree 里改；不合 `main`、不打 tag、不发 release、**不动 `APP_VER`**（版本号只由功能线递增）。
- 交付要带同窗口同条件的前后图、四语 × 深浅 × Pro/Lite 矩阵、最小窗口与短屏证据、全量 `pytest` 结果。
- 工程线合入前查四项：四语不裁字、1000×700 不压扁、i18n 不缺键、业务逻辑没改；有冲突让它 rebase，不直接改它的分支。
- 量测归工程线、像素归美学线：量测发现的问题写进队列交给美学线，别顺手改像素。
