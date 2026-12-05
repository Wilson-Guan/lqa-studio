# -*- coding: utf-8 -*-
"""轻提示（Toast）的行为：宽度受限、停留时间随长度增长。"""
import widgets


def test_toast_stays_readable_but_not_full_width():
    """带路径的报错原来能撑到 965px 宽，把整条界面顶满。"""
    msg = ("结果没能写入 audio_20261128_004155.txt：[WinError 112] 磁盘空间不足，"
           "请清理 C:/Users/XINDONG/AppData/Roaming/Cindy/captures/audio 后重试")
    assert widgets.toast_ms(msg) > 2800, "长消息要留更久才读得完"
    assert widgets.toast_ms(msg) <= 8000, "也不能一直挂着"


def test_toast_duration_short_and_capped():
    assert widgets.toast_ms("已保存") == 2600
    assert widgets.toast_ms("x" * 10000) == 8000


def test_toast_wraps_long_text():
    import os
    import sys
    import tkinter as tk

    import pytest

    from theme import T
    T.apply("dark")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.geometry("1000x680")
    root.withdraw()
    toast = widgets.Toast(root)
    msg = ("结果没能写入 audio_20261128_004155.txt：[WinError 112] 磁盘空间不足，"
           "请清理 C:/Users/XINDONG/AppData/Roaming/Cindy/captures/audio 后重试")
    toast.show(msg, "err")
    root.update()
    assert toast.winfo_reqwidth() <= widgets.TOAST_WRAP + 40, (
        "长消息应当折行，实测宽 %d" % toast.winfo_reqwidth())
    # 行高按平台字体算：Windows 单行 ≈50，macOS 略低，用「高于单行」的宽松下限
    line_h = max(20, int(toast.winfo_reqheight() * 0.6))
    assert toast.winfo_reqheight() > line_h, "折行后应该变高"
    assert toast.winfo_reqheight() <= 400, "折行后也不该无限高"

    toast.hide()
    assert toast._job is None, "隐藏后不该还留着定时器"
    root.destroy()


def test_card_inner_follows_when_squeezed():
    """卡片被 pack 压矮时，内层也要跟着变矮。

    历史页在最小窗口里就是这种情形：内层保持上一次的高度，列表拿走上一次
    的全部高度，底部按钮行掉到卡片外被裁掉。内层跟随卡片后，pack 先钉住
    底部的行，可伸缩的列表自己让出空间。
    """
    import os
    import sys
    import tkinter as tk

    import pytest

    from theme import T
    T.apply("dark")
    if sys.platform == "darwin" and os.environ.get("SSH_CONNECTION"):
        pytest.skip("macOS over SSH: mapping a window blocks in update()")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.geometry("400x200+50+50")
    padding = 16
    card = widgets.Card(root, "t", padding=padding)
    card.pack(fill="both", expand=True)
    card.inner.pack_propagate(True)
    tk.Frame(card.inner, height=600).pack(fill="both", expand=True)
    root.update()
    for _ in range(10):
        root.update()
        root.after(15)

    assert card.winfo_height() <= 210
    pad = 2 * round(padding * T.scale)
    assert abs(card.inner.winfo_height() - (card.winfo_height() - pad)) <= 2, (
        "内层高度应跟随卡片，实测 %d / 卡片 %d" % (card.inner.winfo_height(), card.winfo_height()))
    root.destroy()


def test_button_shrinks_long_labels_instead_of_clipping():
    """英文/日文文案更长：固定宽度按钮放不下时缩字号，而不是把词裁掉。"""
    import tkinter as tk

    import pytest

    from theme import T
    T.apply("dark")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()

    # 不假设具体字体的宽度：先量 10pt 是否放得下，再验证实际字号是
    # 「能放下的最大字号」或已经缩到 7pt 下限
    b = widgets.Button(root, "Export match CSV", width=106)
    avail = b.cw - 10
    at10 = int(root.tk.call("font", "measure", (T.f_ui, 10), b._text))
    need = int(root.tk.call("font", "measure", (T.f_ui, b._fs), b._text))
    assert b._fs >= 7
    if at10 > avail:
        assert b._fs < 10, "10pt 放不下就应该缩字号"
    assert need <= avail or b._fs == 7, "缩到能放下，或已到 7pt 下限"

    short = widgets.Button(root, "OK", width=106)
    assert short._fs == 10, "短标签不需要缩"
    root.destroy()


def test_widgets_scale_with_ui_factor():
    """界面缩放时控件尺寸跟着放大：字大了、按钮不变大，文字就会顶出背景。"""
    import tkinter as tk

    import pytest

    from theme import T
    T.apply("dark")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()
    try:
        T.set_scale(1.5)
        b = widgets.Button(root, "OK", width=100, height=36)
        assert (b.cw, b.ch) == (150, 54), (b.cw, b.ch)
        nav = widgets.NavItem(root, "x", "y", lambda: None)
        assert (nav.cw, nav.ch) == (270, 60)
        sw = widgets.Switch(root)
        assert (sw.cw, sw.ch) == (60, 33)
    finally:
        T.set_scale(1.0)
        root.destroy()


def test_button_set_text_refits_from_base_size():
    """运行时换按钮文案要重新适配字号（且不会被越缩越小）。"""
    import tkinter as tk

    import pytest

    from theme import T
    T.apply("dark")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()
    long_label = "Export the whole match table as CSV"
    b = widgets.Button(root, long_label, width=110)
    shrunk = b._fs
    assert shrunk < 10, "长文案应缩字号"
    b.set_text("OK")
    assert b._text == "OK"
    assert b._fs == 10, "换短文案要回到原始字号"
    b.set_text(long_label)
    assert b._fs == shrunk, "再换回长文案，字号应与初次一致"
    root.destroy()


def test_thin_scroll_does_not_request_tall_height():
    """细滚动条不能请求 265px 高。

    Canvas 默认要 7cm（约 265px）。它跟文本框并排放进一个 Frame 时，
    父容器的请求高度被一起顶上去：语言包结果卡凭空多出 160px 空白，
    整页顶出 1000×700 的窗口，底部按钮被裁。滚动条自己只该占一条边。
    """
    import tkinter as tk
    import pytest

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()
    txt = tk.Text(root, height=1)
    bar = widgets.ThinScroll(root, txt)
    assert bar.winfo_reqheight() <= 8, bar.winfo_reqheight()
    root.destroy()

def test_thin_scroll_thumb_stays_visible_with_many_rows():
    """内容再长也能辨认滑块；一屏能放下时不画轨道。"""
    from types import SimpleNamespace

    import pytest
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()
    try:
        bar = widgets.ThinScroll(root, tk.Text(root, height=1))
        bar._on_cfg(SimpleNamespace(width=12, height=120))
        bar._on_scroll(0.0, 0.01)
        thumb, = bar.find_withtag("thumb")
        ys = bar.coords(thumb)[1::2]
        assert min(ys) >= 1 and max(ys) - min(ys) >= 18
        idle = bar.itemcget(thumb, "fill")
        bar._set_hover(True)
        hover, = bar.find_withtag("thumb")
        assert bar.itemcget(hover, "fill") != idle
        bar._on_scroll(0.99, 1.0)
        y_bottom = bar.coords(bar.find_withtag("thumb")[0])[1::2]
        assert max(y_bottom) <= 119 and max(y_bottom) - min(y_bottom) >= 18
        bar._on_scroll(0.0, 1.0)
        assert not bar.find_all()
    finally:
        root.destroy()
