# -*- coding: utf-8 -*-
"""LQA Studio 自绘控件：圆角按钮、导航、电平条、开关、细滚动条、进度条、卡片、轻提示。"""
import tkinter as tk

from theme import T
from utils import round_rect


def _blend(c1, c2, t):
    """两个 hex 颜色之间的线性插值。"""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return "#%02X%02X%02X" % (r, g, b)


class Button(tk.Canvas):
    """圆角按钮，canvas 自绘，支持 hover / press / disabled。"""

    def __init__(self, master, text="", kind="primary", command=None,
                 width=120, height=36, radius=9, icon=None, font_size=T.fs_label):
        S = T.scale
        self._S = S
        width, height = int(round(width * S)), int(round(height * S))
        radius = max(2, int(round(radius * S)))
        super().__init__(master, width=width, height=height, bg=T.surface,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text, self._kind, self._cmd = text, kind, command
        self.cw, self.ch, self.cr = width, height, radius
        self._icon, self._fs = icon, font_size
        self._base_fs = font_size      # 改文案时从原始字号重新算，不会越缩越小
        self._fit_text()
        self._state = "normal"
        self.chover = False
        self._hover_t = 0.0
        self._hover_job = None
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    def _fit_text(self):
        """按钮宽度是固定像素，英文/日文文案常比中文长：放不下就缩字号（最低 8）。

        此前英文界面里「Export match CSV」「Refresh Glossary」这类标签会被
        按钮边缘裁掉半个词，中文界面看不出来，只有切到 en 才暴露。
        """
        if not self._text:
            return
        avail = self.cw - (int(42 * self._S) if self._icon else int(10 * self._S))
        fs = getattr(self, "_base_fs", self._fs)
        try:
            while fs > 7:
                need = int(self.tk.call("font", "measure", (T.f_ui, fs), self._text))
                if need <= avail:
                    break
                fs -= 1
        except Exception:
            return
        self._fs = fs

    def set_text(self, text):
        """运行时换按钮文案（如「清理失效」→「清理这批」），并重新适配字号。"""
        self._text = str(text)
        self._fit_text()
        self._draw()

    def set_bg(self, color):
        self.configure(bg=color)
        self._draw()

    def _colors(self):
        # Resolve theme tokens at draw time so a live light/dark switch never
        # leaves these custom-painted controls in the palette from import time.
        base, fg = {
            "primary": (T.accent, "#F2F7FF"),
            "secondary": (T.surface2, T.text),
            "ghost": (T.surface, T.dim),
            "danger": (T.red, "#FFFFFF"),
            "success": (T.green, "#FFFFFF"),
        }[self._kind]
        hov = _blend(base, T.text, 0.08)
        press = _blend(base, T.text, 0.18)
        if self._state == "disabled":
            return T.surface2, T.surface2, T.surface2, T.dim2
        if self._state == "pressed":
            return press, press, press, fg
        return _blend(base, hov, self._hover_t), hov, press, fg

    def _draw(self):
        self.delete("all")
        bg = self._colors()[0]
        if self._kind == "secondary":
            outline = _blend(T.border, T.text, 0.12)
        elif self._kind == "ghost":
            outline = T.border
        else:
            outline = bg
        if self.chover and self._state == "normal" and self._kind != "primary":
            outline = T.accent
        lift = max(1, int(round(2 * self._S))) if (
            self._kind == "primary" and self._state == "normal") else 0
        if lift:
            round_rect(self, 1, 1 + lift, self.cw - 1, self.ch - 1,
                       self.cr, fill=T.shadow, outline=T.shadow)
        round_rect(self, 1, 1, self.cw - 1, self.ch - 1 - lift,
                   self.cr, fill=bg, outline=outline)
        if self._kind == "primary" and self._state != "disabled":
            self.create_line(int(7 * self._S), 1, self.cw - int(7 * self._S), 1,
                             fill=_blend(bg, T.text, 0.18), width=max(1, int(self._S)))
        fg = self._colors()[3]
        txt = self._text
        cy = (self.ch - lift) / 2
        if self._icon:
            self.create_text(int(16 * self._S), cy, text=self._icon, fill=fg, anchor="w",
                             font=(T.f_icon, self._fs + 1))
            self.create_text(int(38 * self._S), cy, text=txt, fill=fg, anchor="w",
                             font=(T.f_ui, self._fs))
        else:
            self.create_text(self.cw / 2, cy, text=txt, fill=fg,
                             font=(T.f_ui, self._fs))

    def _on_enter(self, _):
        if self._state == "normal":
            self.chover = True
            self._animate_hover(1.0)

    def _on_leave(self, _):
        self.chover = False
        self._animate_hover(0.0)

    def _animate_hover(self, target):
        if self._hover_job:
            self.after_cancel(self._hover_job)
            self._hover_job = None

        def tick():
            diff = target - self._hover_t
            if abs(diff) < 0.01:
                self._hover_t = target
                self._draw()
                self._hover_job = None
                return
            self._hover_t += diff * 0.35
            self._draw()
            self._hover_job = self.after(16, tick)

        tick()

    def _on_press(self, _):
        if self._state == "normal":
            self._state = "pressed"
            self._draw()

    def _on_release(self, _):
        if self._state == "pressed":
            self._state = "normal"
            self._draw()
            if self._cmd:
                self._cmd()

    def configure_state(self, state):
        self._state = state
        self.configure(cursor="hand2" if state == "normal" else "arrow")
        self._draw()


class NavItem(tk.Canvas):
    def __init__(self, master, icon, text, command, width=180, height=40):
        S = T.scale
        self._S = S
        width, height = int(round(width * S)), int(round(height * S))
        super().__init__(master, width=width, height=height, bg=T.surface,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._icon, self._text, self._cmd = icon, text, command
        self.cw, self.ch = width, height
        self._active = False
        self.chover = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._cmd())
        self._draw()

    def _set_hover(self, v):
        self.chover = v
        self._draw()

    def set_active(self, v):
        self._active = v
        self._draw()

    def _draw(self):
        self.delete("all")
        S = self._S
        r = max(2, int(round(9 * S)))
        if self._active:
            round_rect(self, 0, 0, self.cw, self.ch, r, fill=T.accent_soft, outline=T.accent_soft)
            round_rect(self, int(2 * S), int(10 * S), int(6 * S), self.ch - int(10 * S),
                       max(1, int(2 * S)), fill=T.accent, outline="")
            fg = T.text
        elif self.chover:
            round_rect(self, 0, 0, self.cw, self.ch, r, fill=T.surface2, outline=T.surface2)
            fg = T.text
        else:
            fg = T.dim
        ix = int(20 * S)
        icon_slot = int(18 * S)
        self.create_text(ix + icon_slot / 2, self.ch / 2, text=self._icon,
                         fill=T.accent if self._active else (T.text if self.chover else T.dim),
                         anchor="center", font=(T.f_icon, 13))
        # 固定图标槽位让各页图标和导航文案分别落在两条对齐线上。
        label_x = ix + icon_slot + int(10 * S)
        self.create_text(label_x, self.ch / 2, text=self._text, fill=fg,
                         anchor="w", font=(T.f_ui, T.fs_body))


class LevelMeter(tk.Canvas):
    def __init__(self, master, width=360, height=8, bg=T.surface):
        S = T.scale
        width, height = int(round(width * S)), max(2, int(round(height * S)))
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0)
        self.cw, self.ch = width, height
        self._v = 0.0
        self._peak = 0.0
        self.bind("<Configure>", self._on_resize)
        self._draw()

    def _on_resize(self, e):
        self.cw = e.width
        self._draw()

    def set(self, v):
        self._v = max(0.0, min(1.0, v * 3.2))     # 视觉放大，正常音量约 0.2-0.4
        self._peak = max(self._v, self._peak * 0.995)  # 峰值缓慢回落
        self._draw()

    def _draw(self):
        self.delete("all")
        round_rect(self, 0, 0, self.cw, self.ch, self.ch / 2, fill=T.surface3, outline="")
        if self._peak > 0.003:
            px = max(self.ch, self.cw * min(1.0, self._peak))
            self.create_line(px, 0, px, self.ch, fill=T.dim2, width=1)
        if self._v > 0.002:
            color = T.green if self._v < 0.72 else (T.amber if self._v < 0.9 else T.red)
            round_rect(self, 0, 0, max(self.ch, self.cw * self._v), self.ch, self.ch / 2,
                       fill=color, outline="")


class Switch(tk.Canvas):
    def __init__(self, master, value=True, command=None, bg=T.surface, width=40, height=22):
        S = T.scale
        width, height = int(round(width * S)), int(round(height * S))
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._val, self._cmd, self.cw, self.ch = value, command, width, height
        self.bind("<Button-1>", self._toggle)
        self._draw()

    def _toggle(self, _=None):
        self._val = not self._val
        self._draw()
        if self._cmd:
            self._cmd(self._val)

    def get(self):
        return self._val

    def set(self, v):
        self._val = bool(v)
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.cw, self.ch
        track = T.accent if self._val else T.surface3
        round_rect(self, 0, 2, w, h - 2, (h - 4) / 2, fill=track, outline="")
        cx = w - h / 2 if self._val else h / 2
        self.create_oval(cx - (h - 6) / 2, 3, cx + (h - 6) / 2, h - 3, fill="#FFFFFF", outline="")


class ThinScroll(tk.Canvas):
    """8px 细滚动条，比 ttk 默认那条亮杠好看得多。"""

    def __init__(self, master, widget, width=8, bg=T.surface):
        width = max(4, int(round(width * T.scale)))
        # height=1：Canvas 默认要 7cm（约 265px）高，跟文字框并排时会把父容器
        # 的请求高度一起顶上去（语言包结果卡因此多出 160px 空白、整页顶出窗口）
        super().__init__(master, width=width, height=1, bg=bg,
                         highlightthickness=0, bd=0)
        self.cw, self.ch = width, 1
        self.first, self.last = 0.0, 1.0
        self._drag = False
        self.widget = widget
        widget.configure(yscrollcommand=self._on_scroll)
        self.bind("<Configure>", self._on_cfg)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag_to)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", False))

    def _on_cfg(self, e):
        self.ch = max(e.height, 1)
        self._draw()

    def _on_scroll(self, first, last):
        self.first, self.last = float(first), float(last)
        self._draw()

    def _draw(self):
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        y1 = self.first * self.ch
        y2 = self.last * self.ch
        r = (self.cw - 2) / 2
        round_rect(self, 1, max(1, y1), self.cw - 1, min(self.ch - 1, y2),
                   r, fill=T.surface3, outline="")

    def _press(self, e):
        self._drag = True
        self._jump(e.y)

    def _drag_to(self, e):
        if self._drag:
            self._jump(e.y)

    def _jump(self, y):
        span = self.last - self.first
        frac = max(0.0, min(1.0, y / max(self.ch, 1))) - span / 2
        self.widget.yview_moveto(max(0.0, min(1.0 - span, frac)))


class Progress(tk.Canvas):
    def __init__(self, master, width=240, height=6, bg=T.surface):
        S = T.scale
        width, height = int(round(width * S)), max(2, int(round(height * S)))
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0)
        self.cw, self.ch = width, height
        self._v = 0
        self._draw()

    def set(self, v):
        self._v = max(0, min(100, int(v)))
        self._draw()

    def _draw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.cw, self.ch, fill=T.surface2, outline="")
        w = int(self.cw * self._v / 100)
        if w > 0:
            self.create_rectangle(0, 0, w, self.ch, fill=T.accent, outline="")


class Card(tk.Canvas):
    """圆角卡片：Canvas 自绘圆角背景，内容 Frame 叠在上面。"""

    def __init__(self, master, title=None, hint=None, padding=16, radius=12,
                 header_gap=12):
        S = T.scale
        padding = int(round(padding * S))
        radius = max(2, int(round(radius * S)))
        super().__init__(master, bg=T.bg, highlightthickness=0, bd=0)
        self._S = S
        self._pad = padding
        self._r = radius
        self.inner = tk.Frame(self, bg=T.surface)
        self._win = self.create_window(padding, padding, anchor="nw", window=self.inner)
        self._avail_h = None      # 上一次 pack 实际给的高度
        self._in_sync = False     # 防 Configure 互相触发成死循环
        self.inner.bind("<Configure>", self._sync_inner)
        self.bind("<Configure>", self._sync_outer)
        if title:
            head = tk.Frame(self.inner, bg=T.surface)
            head.pack(fill="x", pady=(0, int(round(header_gap * S))))
            bar = tk.Canvas(head, width=4, height=16, bg=T.surface, highlightthickness=0)
            bar.pack(side="left", padx=(0, 8))
            bar.create_rectangle(0, 2, 3, 14, fill=T.accent, outline="")
            tk.Label(head, text=title, bg=T.surface, fg=T.text,
                     font=(T.f_ui, T.fs_heading, "bold")).pack(side="left")
            if hint:
                tk.Label(head, text=hint, bg=T.surface, fg=T.dim2,
                         font=(T.f_ui, T.fs_label)).pack(side="right")

    def _sync_inner(self, e=None):
        # 跟着内容定高：Canvas 默认尺寸是 7cm（约 265px），不跟着收起会让每张卡
        # 都白撑一块空白，设置页因此白胖一倍。
        #
        # 但被 pack 压矮时不能再按内容定高：那会和 _sync_outer 把内层改矮形成
        # 「改高 → 被压矮 → 内层变矮 → 再改高」的 Configure 死循环（macOS 上
        # 表现为界面卡死）。判断依据：内容比当前可用高度还大，就是被压着，让 pack 赢。
        if self._in_sync:
            return
        req = self.inner.winfo_reqheight() + 2 * self._pad
        # 滚动区里高度不受限，永远按内容长；否则首帧拿到的矮高度会被记成
        # 「可用高度」，卡片从此锁死在矮尺寸，内层行被压出重叠（设置页
        # 「话者分离 / LLM 判读」两行就是这样叠在一起的）。
        in_scroll = bool(getattr(self.master, "_scroll_host", False))
        squeezed = (not in_scroll and self._avail_h is not None
                    and req > self._avail_h + 1)
        if not squeezed and int(self.cget("height")) != req:
            self._in_sync = True
            try:
                self.configure(height=req)
            finally:
                self._in_sync = False
        self._redraw()

    def _sync_outer(self, e=None):
        w = self.winfo_width()
        h = self.winfo_height()
        self._avail_h = h if h > 1 else self._avail_h
        if self._in_sync:
            return
        if w > 1:
            self.itemconfigure(self._win, width=max(w - 2 * self._pad, 0))
            ih = max(h - 2 * self._pad, 1)
            # 内层高度始终跟随卡片。以前只在「卡片比内容高」时才拉高，
            # 卡片被 pack 压矮（历史页在最小窗口里）时内层仍保持上一次的
            # 高度，底部按钮就掉到卡片外，被窗口裁掉——列表倒是拿走了
            # 全部高度。跟随之后，pack 先钉住底部的按钮行，可伸缩的列表
            # 自动让出空间。
            self._in_sync = True
            try:
                self.itemconfigure(self._win, height=ih)
            finally:
                self._in_sync = False
        self._redraw()

    def _redraw(self):
        self.delete("cardbg")
        w = self.winfo_width()
        h = self.winfo_height()
        if w > 2 and h > 2:
            lift = max(1, int(round(2 * self._S)))
            round_rect(self, 1, 1 + lift, w - 1, h - 1,
                       self._r, fill=T.shadow, outline=T.shadow, tags="cardbg")
            round_rect(self, 1, 1, w - 2, h - 1 - lift, self._r,
                       fill=T.surface, outline=_blend(T.border, T.text, 0.14), tags="cardbg")
            self.create_line(self._r, 1, w - self._r, 1,
                             fill=_blend(T.surface, T.text, 0.08), tags="cardbg")
            self.tag_lower("cardbg")


class ScrollArea(tk.Frame):
    """可滚动区域：内容放进 `.inner`。

    Card 之类的自绘控件在 pack 空间不够时会被压扁（设置页的「保存」按钮
    就这样被挤没了），所以内容比窗口高的页面必须放进这里。
    """

    def __init__(self, master, bg=None, fill_viewport=False):
        bg = bg or T.bg
        self._fill_viewport = fill_viewport
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.bar = ThinScroll(self, self.canvas, bg=bg)
        self.bar.pack(side="right", fill="y", padx=(4, 0))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        # 滚动区里的内容不受高度约束：标记出来让 Card 别按「被 pack 压矮」处理
        self.inner._scroll_host = True
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._sync_region)
        self.canvas.bind("<Configure>", self._sync_width)
        self.bind_all("<MouseWheel>", self._wheel, add="+")
        self.bind("<Destroy>", self._on_destroy)

    def _sync_region(self, _=None):
        try:
            box = self.canvas.bbox("all")
            if box:
                self.canvas.configure(scrollregion=box)
        except Exception:
            pass

    def _sync_width(self, e):
        try:
            self.canvas.itemconfigure(self._win, width=max(1, e.width))
        except Exception:
            pass
        if self._fill_viewport:
            # 视口比内容高时把内容拉到视口高度：里面 fill="both"/expand 的卡片
            # 才能吃掉多余空间；内容更高时保持自然高度，改成滚动而不是裁掉。
            try:
                want = max(self.inner.winfo_reqheight(), e.height)
                if abs(int(self.inner.winfo_height()) - want) > 1:
                    self.canvas.itemconfigure(self._win, height=want)
            except Exception:
                pass
        self._sync_region()

    def scrollable(self):
        try:
            box = self.canvas.bbox("all")
            return bool(box and box[3] - box[1] > self.canvas.winfo_height() + 1)
        except Exception:
            return False

    def _wheel(self, e):
        if not self.scrollable():
            return None
        try:
            x, y = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
            w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        except Exception:
            return None
        if not (x <= e.x_root <= x + w and y <= e.y_root <= y + h):
            return None
        self.canvas.yview_scroll(-2 if e.delta > 0 else 2, "units")
        return "break"

    def _on_destroy(self, _=None):
        try:
            self.unbind_all("<MouseWheel>")
        except Exception:
            pass


TOAST_WRAP = 420          # 长消息折行宽度：带路径的报错原来能撑到 965px 宽


def toast_ms(text, base=2600, per_char=45, cap=8000):
    """提示停留时长：消息越长留越久（读得完为准），上限 8 秒。"""
    extra = max(0, len(text or "") - 40) * per_char
    return int(min(cap, base + extra))


class Toast(tk.Frame):
    """右下角轻提示，默认 2.6 秒自动消失（长消息更久）。"""

    def __init__(self, master):
        super().__init__(master, bg=T.bg, highlightthickness=0, bd=0)
        self._canvas = tk.Canvas(self, bg=T.bg, width=1, height=1,
                                 highlightthickness=0, bd=0)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.bind("<Configure>", self._redraw, add="+")
        self._rail = tk.Frame(self, bg=T.accent, width=3)
        self._rail.pack(side="left", fill="y", pady=5)
        self._content = tk.Frame(self, bg=T.surface2)
        self._content.pack(side="left", fill="both", expand=True,
                           padx=(12, 14), pady=9)
        self._mark = tk.Canvas(self._content, width=12, height=12, bg=T.surface2,
                               highlightthickness=0, bd=0)
        self._mark_shape = self._mark.create_oval(2, 2, 10, 10, fill=T.accent, outline="")
        self._mark.pack(side="left", padx=(0, 8))
        self._label = tk.Label(self._content, text="", bg=T.surface2, fg=T.text,
                               font=(T.f_ui, T.fs_label), padx=0, pady=0,
                               wraplength=TOAST_WRAP, justify="left", anchor="w")
        self._label.pack(side="left", fill="both", expand=True)
        self._job = None

    def _redraw(self, _event=None):
        self._canvas.delete("toast-bg")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return
        lift = max(1, int(round(2 * T.scale)))
        radius = max(4, int(round(10 * T.scale)))
        round_rect(self._canvas, 1, 1 + lift, w - 1, h - 1, radius,
                   fill=T.shadow, outline=T.shadow, tags="toast-bg")
        round_rect(self._canvas, 1, 1, w - 2, h - 1 - lift, radius,
                   fill=T.surface2, outline=T.border, tags="toast-bg")
        self._canvas.tag_lower("toast-bg")

    def show(self, text, kind="ok"):
        color = {"ok": T.green, "warn": T.amber, "err": T.red}.get(kind, T.text)
        # 窄窗口下别让提示顶满整条：折行宽度取窗口宽度减两侧留白
        wrap = TOAST_WRAP
        try:
            w = self.master.winfo_width()
            if w and w > 200:
                wrap = min(TOAST_WRAP, w - 100)
        except Exception:
            pass
        self.configure(bg=T.bg)
        self._canvas.configure(bg=T.bg)
        self._rail.configure(bg=color)
        self._content.configure(bg=T.surface2)
        self._mark.configure(bg=T.surface2)
        self._mark.itemconfigure(self._mark_shape, fill=color)
        self._label.configure(text=text, bg=T.surface2, fg=T.text,
                              wraplength=max(240, wrap))
        self._redraw()
        self.place(relx=1.0, rely=1.0, x=-20, y=-20, anchor="se")
        self.lift()
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(toast_ms(text), self.hide)

    def hide(self):
        self._job = None      # 定时器已经走完，别留着让人以为还在排队
        self.place_forget()
