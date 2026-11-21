---
type: reference
title: Release channel, GitHub auth and the Mac verifier
description: Where releases live, which identity can push, and how Mac-side checks are run
updatedAt: "2026-11-22T00:00:00.000Z"
---
Verified 2026-11-21 while wiring auto-update and the Mac platform layer.

**Release channel:** GitHub releases on the private repo `xindong/lqa-studio`. `utils.check_update()` reads the latest release; the release asset is the packaged `dist/LQA Studio/` zip.

**Auth:**
- The private repo's release API needs a token, so the app calls `gh auth token`. On a machine that never ran `gh auth login` the check silently returns nothing. Whether that is acceptable for internal testers is still an open question for the owner; the fallback is "open the release page for manual download".
- The local SSH key authenticates as `Wilson-Guan` (inactive account, cannot see org private repos). Push with the gh HTTPS credential for `guanwei-xd` instead.

**Mac:**
- System-audio capture (loopback) is not natively possible; it needs the free BlackHole virtual device. Without it, only the microphone can be recorded.
- First screen capture triggers the macOS Screen Recording permission prompt; the user has to allow it once.
- An SSH session cannot reach WindowServer, so GUI checks must run inside a Mac desktop session.
- Screenshot chain is implemented for Mac (`screencapture` in `grab_all`, `osascript` in `copy_image`); clipboard uses `pbcopy`/`pbpaste`. Window enumeration returns empty, global hotkeys return 0, and screen recording is still Windows-only (`gdigrab`).
- A Mac verifier teammate exists: `LQA Studio Mac 验收员` (`bot_1795270970048_uqbehu`), home moved to the owner's MacBook Pro. Send it work with `send_to_session` using its *current* session id — moving the home changes the session id.
