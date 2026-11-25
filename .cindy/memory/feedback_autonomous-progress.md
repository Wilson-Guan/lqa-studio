---
type: feedback
title: Keep working without being prompted
description: The owner expects unattended progress; the schedule cadence, morning report and hard limits
updatedAt: "2026-11-25T19:30:00.000Z"
---
The owner expects the upgrade to continue on its own and expects the buddy to set up the mechanism rather than wait to be told ("怎么保证不停", "你自己没有能力开启这个定时吗", "做完之后，自动开启新的自主开发计划和任务，循环往复，不用停。明早向我汇报进展"). On 2026-11-25 he asked for a timer that finds several feature or polish points per wake "一直干到早上八点", then said the interval was too long ("间隙过久").

**Why:** a chat reply ends the run; without a schedule nothing happens until the owner speaks again, which reads as "reported and stopped". He also wants initiative on infrastructure, not only code, and wants to read a result in the morning instead of babysitting.

**How to apply:**
- Keep a Cindy schedule for this work, not a promise in text. Current one: `lqa-studio-upgrade`, `*/10 * * * *` Asia/Shanghai, silent when idle. Its prompt tells it to stop after 2026-11-26 08:00, so renew or disable the entry after that instead of leaving a dead timer. Short intervals matter to the owner: 2h was replaced by 30 min, then 10 min.
- Do several small feature/polish points per wake when they verify cleanly, and commit each one; do not idle waiting for external results (Mac tests, owner answers).
- Finish, verify and commit before reporting; then one short block. Leave a morning summary when the owner says he is going to sleep.
- Owner's hard limits: do not write real Feishu tables or the shared language-pack DB without explicit approval (export CSV instead), do not install system-level packages, do not touch game packages, do not pay for anything, do not delete user files.
- Ask the owner only for real forks he must own: releases being public vs private, creating or retiring a teammate, company API credentials, the shared-DB write boundary.
