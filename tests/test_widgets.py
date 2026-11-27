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
    assert toast.winfo_reqheight() > 50, "折行后应该变高"

    toast.hide()
    assert toast._job is None, "隐藏后不该还留着定时器"
    root.destroy()
