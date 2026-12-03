---
type: feedback
title: Another agent may be writing this workspace
description: Verified cause of work being swept into other commits, and the commit discipline that prevents it
updatedAt: "2026-11-22T00:00:00.000Z"
---
On 2026-11-21 three upgrades (multi-monitor capture region, clipboard retry, disk-space guard) ended up inside commits made by the other session working in this workspace. The earlier explanation — "the schedule started two instances" — was wrong.

**Why:** the upgrade schedule and the owner's chat session both open this one workspace, and their work windows overlap. Whoever runs `git add -A` / `git commit -a` first absorbs the other's uncommitted files, so commit attribution and topic boundaries break. Commit times (`git log --format='%ad'`) match both sessions' timestamps; there is no evidence of a duplicated schedule instance. With the schedule now firing every 10 minutes, overlap is the normal case, not an exception.

**How to apply:**
- Before editing, check `git status` and `git log -5`. Uncommitted files you did not write mean another run is mid-edit: leave them alone, do not stage them, do not revert them.
- Commit each topic immediately after verifying. Work left uncommitted will be swept into whatever commit happens next.
- `git add <exact files>` only, then `git show --stat HEAD` to confirm your lines landed.
- If your change already landed inside someone else's commit, verify the content and commit only what is still missing; do not rewrite or revert their commit.
- Before concluding "duplicate schedule", compare commit times with session start times.
- The aesthetics line works in its own worktree on `aesthetic/*` branches, so it does not contend for `main`; keep that separation rather than letting it commit here.
