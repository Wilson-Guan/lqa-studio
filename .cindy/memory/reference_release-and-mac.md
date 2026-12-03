---
type: reference
title: Release pipeline, GitHub auth and the Mac verifier
description: How a version ships, which identity can push, and how Mac-side checks are run
updatedAt: "2026-11-25T19:30:00.000Z"
---
Verified through 2026-11-25.

**Release pipeline:** push a `v*` tag to the private repo `Wilson-Guan/lqa-studio` (the old `xindong/lqa-studio` is legacy: do not tag it). `.github/workflows/build.yml` then runs `pytest tests/ -q` on windows-latest, builds with PyInstaller, compiles `installer.iss` with Inno Setup, and publishes `LQA-Studio-Setup.exe` plus `LQA-Studio.zip` to a new release. Do not hand-build and hand-upload for a release; `build.py` / `build_mac.py` are for local smoke only. First verified end to end on tag `v1.8.22`.

**Auth:**
- Pushing workflow files needs the `workflow` scope; `guanwei-xd` on this machine got it on 2026-11-24. If a workflow push is rejected, refresh with `gh auth refresh -h github.com -s workflow` on this machine (Mac authorization does not help).
- The local SSH key authenticates as `Wilson-Guan` (inactive, cannot see org private repos). Use the gh HTTPS credential for `guanwei-xd`.
- Private-repo release checks need a token: the app calls `gh auth token`; without `gh auth login` the update check silently returns nothing. Accepted for internal testers; the fallback is opening the release page.
- Auto-update downloads the release zip and writes `update.bat` (Windows) or `update.sh` (Mac) to replace and restart. Windows replacement was tested in an isolated directory, not against a running install.

**Secrets:** Feishu token, Buglist sheet and langpack path live in gitignored `secrets.json`; `utils.default_settings()` holds only placeholders, and settings export redacts the token.

**Mac:**
- Platform work is implemented: Quartz window enumeration and Retina scaling, `screencapture` + `osascript` screenshot chain, `avfoundation` capture with `h264_videotoolbox`, `pynput` global hotkeys, `pbcopy`/`pbpaste`, and `build_mac.py` for a `.app`.
- System audio needs the free BlackHole device (macOS has no native loopback); it is recorded as a normal input device. First run needs Screen Recording, Microphone and Accessibility permissions approved once.
- Sync with `sync_to_mac.sh`, which copies every module. Partial `scp` twice produced `ImportError` on Mac (`SR16`, then `download_release`) — never sync a subset.
- GUI tests time out after ~15 s on the verifier, so use the headless modes `--smoke-shot`, `--smoke-win-shot`, `--smoke-video`; each prints `SMOKE_*_OK`/`FAIL` and exits. `--smoke-shot` passed on Mac (1.47 MB PNG). Button-level tests still need a desktop session.
- The working verifier is `LQA Studio Mac 验收员` (`bot_1795270970048_uqbehu`) on the owner's MacBook Pro; send work with `send_to_session` using its current session id (moving its home changes the id). A duplicate `LQA Studio Mac 验收助手` (`bot_1795271697067_xj4i9o`) was created 12 minutes later and never used; the owner still has to decide its cleanup, so do not create another Mac verifier.
