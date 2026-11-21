---
type: feedback
title: Keep working without being prompted
description: The owner expects unattended progress; how that is wired and what stays off-limits
updatedAt: "2026-11-22T00:00:00.000Z"
---
The owner expects the upgrade to continue on its own, and expects the buddy to set up the mechanism rather than wait to be told. Asked twice why work stopped after a summary ("怎么保证不停", "你自己没有能力开启这个定时吗").

**Why:** a chat reply ends the run; without a schedule nothing happens until the owner speaks again, which reads as "reported and stopped". The owner also wants initiative on infrastructure, not just code.

**How to apply:**
- Continuous progress needs a Cindy schedule, not a promise in text. The upgrade schedule `lqa-studio-upgrade` (`0 */2 * * *`, Asia/Shanghai, silent when idle) was created for this and runs only until 2026-11-23 morning; afterwards it stops unless renewed.
- Finish the topic, verify and commit before reporting; then one short report. Do not stop mid-topic to narrate.
- Owner's hard limits: do not write real Feishu sheets unless explicitly asked, do not install system-level packages, do not touch game packages, do not pay for anything, do not delete user files.
- Ask the owner only for real forks they must own: where releases live, public vs private, creating a teammate, anything outside those limits.
