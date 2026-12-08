---
type: reference
title: Release pipeline, GitHub auth and the Mac verifier
description: How a version ships to the public repo, which identity can act, and how Mac checks are run
updatedAt: "2026-12-03T19:30:00.000Z"
---
Verified through 2026-12-09.

**Repo:** `Wilson-Guan/lqa-studio`, public, `main`. The old `xindong/lqa-studio` was archived and then deleted by the owner on 2026-12-03; the history was rewritten during the move, so every old SHA is gone. Never tag or link the old repo.

**Release pipeline:** push a `v*` tag. `.github/workflows/build.yml` runs `pytest tests/ -q` on windows-latest, builds Pro and Lite with PyInstaller, compiles both installers with Inno Setup, and publishes **four assets** (a gate fails the release if any is missing): `LQA-Studio-Setup.exe`, `LQA-Studio.zip`, `LQA-Studio-Lite-Setup.exe`, `LQA-Studio-Lite.zip`. Do not hand-build and hand-upload. Because the repo is public, `check_update()` works anonymously against the GitHub API; `DEFAULT_UPDATE_REPO` in `utils.py` points at the new repo. Tags are cut per shipped version, so releases are frequent.

**Install smoke:** `.github/workflows/install-smoke.yml` runs daily at 03:23 Beijing, silently installs both editions from the latest release, runs `--version`, uninstalls, and checks that install dirs, Start-menu groups and uninstall registry entries leave nothing behind.

**Git identity and gh:** the repo uses `Guan Wei <thegr8wilson@gmail.com>` (local `user.name`/`user.email`; global email is the same). The machine's active gh account is `guanwei-xd`, which cannot see `Wilson-Guan/lqa-studio` through the API (404) although SSH push works. For release or Actions queries either switch gh to the `Wilson-Guan` account, add `guanwei-xd` as a collaborator, or use the public API anonymously.

**CI gotchas:** the test job needs the full `requirements.txt` (some tests import faster-whisper); Pro and Lite builds must delete only their own `dist` subfolder, not the whole tree; a Chinese `print()` crashes on the runner's cp1252 output encoding, so non-ASCII output must degrade with `errors="replace"` or be ASCII; tests must stub tokens because CI has no `secrets.json`.

**Secrets:** `secrets.json` (gitignored) holds the Feishu token/sheet and langpack path; `SECRET_KEYS` drives export removal and diagnostics log redaction (`redact_secrets`). Never mask-and-reimport a secret; remove it.

**Mac:** a read-only verification copy at `~/lqa-studio` — not a git clone, no credentials, synced by `sync_to_mac.sh` (every module; partial `scp` caused `ImportError` twice). PC is the single write point.
- The non-GUI test subset passes on Mac; GUI-over-SSH is unreliable and `screencapture` needs the desktop-session Screen Recording grant, so use the desktop verifier for screenshots.
- Headless modes `--smoke-shot`, `--smoke-win-shot`, `--smoke-video` print `SMOKE_*_OK`/`FAIL` and exit, working around the ~15 s GUI timeout.
- System audio needs BlackHole; first run needs Screen Recording, Microphone and Accessibility permissions.
- Working verifier: `LQA Studio Mac 验收员` (`bot_1795270970048_uqbehu`) on the owner's MacBook Pro. A duplicate `LQA Studio Mac 验收助手` (`bot_1795271697067_xj4i9o`) still awaits the owner's cleanup; do not create another.
