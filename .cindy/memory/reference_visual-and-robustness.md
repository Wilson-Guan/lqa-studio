---
type: reference
title: Visual and non-functional work in LQA Studio
description: How to check visual changes with real screenshots, and robustness fixes that must not regress
updatedAt: "2026-12-03T19:30:00.000Z"
---
**Visual checks need real screenshots.** On 2026-11-30 the model could not see images and "verified" Lite by code structure; after switching to a vision-capable model and running the app, eight real layout defects appeared: clipped switches on an over-wide row, an OCR toggle left in Lite, a ~1000 px judgment button row cut off, a 1000×680 window that squeezed the bottom bar, `--lite` permanently writing the mode to settings, system overlay/IME windows in the window dropdown, a "more" button squeezed into a vertical line, and a clipped "copy path" label.

How to check a visual change:
- Run the app, capture at the minimum window size (1000×700) and at the default (1180×820).
- Cover Pro and Lite, light and dark, and all four languages; look for clipped or overlapping controls, missing bottom bars, wrong gallery counts, stray system windows in dropdowns.
- A widget measured before layout returns width 1 — fall back to a sensible default instead of sizing from it.

**Robustness fixes that must not regress:**
- `--lite` affects only the current run; never persist the mode unless the user changes it in settings.
- Window enumeration filters overlays, tool windows, layered windows, IME windows and tiny windows.
- File writes are atomic (`.tmp` + `os.replace`); `error.log` rotates above 1 MB.
- History writes retry ~6 times over ~2.5 s; a short retry silently lost rows.
- Startup does not decode the screenshot gallery until the screenshot page is first opened.
- Export and diagnostics must strip every key in `SECRET_KEYS`; masking then re-importing overwrites the real secret.
