---
type: reference
title: Visual and non-functional work in LQA Studio
description: How to check visual changes with real screenshots, and robustness fixes that must not regress
updatedAt: "2026-12-13T04:25:00.000Z"
---
**Visual checks need real screenshots.** On 2026-11-30 the model could not see images and "verified" Lite by code structure; after switching to a vision-capable model and running the app, eight real layout defects appeared: clipped switches on an over-wide row, an OCR toggle left in Lite, a ~1000 px judgment button row cut off, a 1000×680 window that squeezed the bottom bar, `--lite` permanently writing the mode to settings, system overlay/IME windows in the window dropdown, a "more" button squeezed into a vertical line, and a clipped "copy path" label.

How to check a visual change:
- Run the app, capture at the minimum window size (1000×700) and at the default (1180×820).
- Cover Pro and Lite, light and dark, and all four languages; look for clipped or overlapping controls, missing bottom bars, wrong gallery counts, stray system windows in dropdowns.
- A widget measured before layout returns width 1 — fall back to a sensible default instead of sizing from it.

**Full pytest runtime (owner's Windows box, 2026-12-13):** `python -m pytest tests/ -q` is 24-26 minutes and grows with each cycle (1,304 tests at ~25:50; the GUI smoke file is the bulk). Start it in the background with a log and poll instead of running it in one foreground call, and budget the wait into the cycle.

**Robustness fixes that must not regress:**
- `--lite` affects only the current run; never persist the mode unless the user changes it in settings.
- Window enumeration filters overlays, tool windows, layered windows, IME windows and tiny windows.
- File writes are atomic (`.tmp` + `os.replace`); `error.log` rotates above 1 MB.
- History writes retry ~6 times over ~2.5 s; a short retry silently lost rows.
- Startup does not decode the screenshot gallery until the screenshot page is first opened.
- Export and diagnostics must strip every key in `SECRET_KEYS`; masking then re-importing overwrites the real secret.


## 最小窗口门禁：必须在构造之后再设尺寸

`Studio._build()` 里会自己 `root.geometry("1180x820")`（Pro）／`"1000x700"`（Lite）。在构造**之前**调 `root.geometry("1000x700")` 会被它覆盖——2026-12-05 实测：请求 1000×700，Pro 实际开在 **1000×820**，Lite 在 1000×680。

所以「1000×700 不裁控件」这条门禁必须这样量：

```python
root = tk.Tk(); app = L.Studio(root)
for _ in range(6): root.update_idletasks(); root.update()
root.geometry("1000x700")          # 构造之后再压
for _ in range(10): root.update_idletasks(); root.update()
assert (root.winfo_width(), root.winfo_height()) == (1000, 700)
```

判定两项：Label/Button 的文字像素宽（`tkfont.measure`）≤ 控件宽 + 3；控件实际高不低于请求高的 75%。四语 × Pro/Lite 都要跑。

**1000×700 不是足够的证据。** 2026-12-05 起还要按真实短屏造窗口：1024×768 与 1024×728（扣掉任务栏），并扫 700/660/620/580/560/500 六档高度。实测这页在 728 高不出现滚动条，滚动要到约 600px 以下才触发；只看 1000×700 会漏掉短屏压扁。

## Canvas 容器会撑高父级（2026-12-04 定位）

`ThinScroll` 是 Canvas，默认请求高 7cm ≈ 265px。它和文本框并排放在同一 Frame 里时，把父容器的请求高度一起顶高——语言包结果卡凭空胖了约 160px，底部 190px 被裁到窗口外。修法是 `ThinScroll(height=1)`，滚动条只占一条边；页面改用 `ScrollArea(fill_viewport=True)` 承载，装不下就滚而不是裁。

**截图会骗人**：被裁到窗口外的控件根本不会渲染，截图上看起来都“在”。判断是否被裁要量请求高度与可用高度，不能只看图。

## 界面状态存值，不存译文

语言包页的列筛选曾把「中文命中」这条当前语言的文案存进状态；切到英文后文案对不上 key，筛选静默退回全列，于是「只看中文列」里出现只在英文列命中的条目（2026-12-08，v1.8.373）。控件状态存稳定的值/键，显示时再用 `t()` 还原文案。
