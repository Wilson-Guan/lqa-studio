---
type: feedback
title: Keep working without being prompted
description: The owner expects unattended progress; the cadence, the stopping problem, and hard limits
updatedAt: "2026-12-03T19:30:00.000Z"
---
The owner expects the upgrade to continue on its own and expects the buddy to set up the mechanism. Repeated asks: "怎么保证不停", "后面能不能自动推进，不停下来问我", "做完一轮就给自己挖掘新目标", "别停就行".

**The stopping problem (verified twice):** a schedule whose prompt said "推进到 <date>" did stop on that date, and a paused schedule stayed paused; the owner then asked "后来咋样，实际上断了是吗" and "后来停了吗？". So a promised end date reads as "it stopped". He keeps checking: "工作是不是断了？" (12-05), "二位在推进吗？" (12-07).

**How to apply:**
- Keep a rolling schedule with no end date while the owner says "don't stop". Current entry: `lqa-studio-upgrade` renamed "无限开发", `*/10 * * * *` Asia/Shanghai, silent when idle, commits and pushes each round.
- When resuming after a pause, check the schedule is enabled and has a next run, then say so with the next trigger time; do not just resume working and leave the timer dead. The repo copy `.cindy/automations/schedules.json` can lag the live scheduler (it still showed the 12-03 model on 12-09), so read the live schedule in Cindy before quoting cadence, model or next run.
- When the owner asks whether work is still moving, answer with the current version and commit, what is in flight, and the next trigger — not a general reassurance.
- Do not wait for the timer when the owner is present: "别等定时器" — work now, report after a few features.
- Do several small verified items per wake; commit each. Do not idle waiting for Mac results or owner answers.
- Owner's hard limits: no writes to the real Feishu table or shared language-pack DB without explicit approval (export CSV instead), no system-level package installs, no touching game packages, no payments, no deleting user files.
- Ask only for real forks: public/private release repo, creating or retiring a teammate, company API credentials, shared-DB write boundary.
