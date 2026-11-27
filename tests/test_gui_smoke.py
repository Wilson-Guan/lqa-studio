# -*- coding: utf-8 -*-
"""界面构造冒烟测试：真的把 Studio 造出来，挡住「启动即崩」类问题。

起因：录音页与截图页误写 `fg=T.fg`（主题里只有 `text`），`Studio.__init__`
直接抛 AttributeError，程序根本起不来；而当时 pytest 全绿——因为没有任何
测试真的构造界面。这里补上：构造 → 逐页切换 → 重建界面，各跑一遍。
没有可用显示器（CI、无头机）时自动 skip。
"""
import os
import time
import tkinter as tk

import pytest

import utils

PAGES = ("shot", "audio", "screen", "text", "lang", "history", "settings", "about")


@pytest.fixture()
def studio_app(monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()

    import lqa_studio as L
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "save_settings", lambda s: None)
    # 不去抢真实全局热键、不联网查更新、不扫声卡与编码器
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    # 关于页的体检与依赖版本耗时，stub 掉以保持测试快且稳定
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: ["ffmpeg test", "numpy test"])

    studio = L.Studio(root)
    root.update()
    yield studio, root
    try:
        root.destroy()
    except tk.TclError:
        pass


def test_all_pages_built(studio_app):
    studio, _ = studio_app
    for key in PAGES:
        assert key in studio.pages, "页面缺失: %s" % key
    assert studio.nav, "导航未建立"


def test_switch_every_page(studio_app):
    studio, root = studio_app
    for key in PAGES:
        studio.select(key)
        root.update()
        assert studio.cur == key
        assert studio.lb_title.cget("text"), "%s 页标题为空" % key


def test_rebuild_ui_keeps_pages_and_position(studio_app):
    studio, root = studio_app
    studio.select("settings")
    studio._rebuild_ui()
    root.update()
    for key in PAGES:
        assert key in studio.pages, "重建后页面缺失: %s" % key
    assert studio.cur == "settings"


def test_theme_switch_applies_palette(studio_app):
    studio, root = studio_app
    import theme
    studio.select("settings")
    studio.cb_theme.set("light")
    studio.save_st()
    root.update()
    assert root.cget("bg").lower() == theme.LIGHT["bg"].lower()


def test_about_env_filled_in_background(studio_app):
    """关于页体检结果由后台线程回填，窗口先出来。"""
    studio, root = studio_app
    studio.select("about")
    deadline = time.time() + 5
    while time.time() < deadline and not getattr(studio, "_about_env", None):
        root.update()
        time.sleep(0.02)
    env = getattr(studio, "_about_env", None)
    assert env is not None, "后台体检没有回来"
    assert env["ok"] is True
    assert studio.lb_env.cget("text")
    assert len(studio.deps_box.winfo_children()) == 2


def test_unusable_out_root_falls_back(monkeypatch, tmp_path):
    """输出目录不可用（U 盘拔了 / 路径是文件）时回落到默认目录，不能起不来。"""
    import tkinter as tk
    import lqa_studio as L

    blocker = tmp_path / "not_a_dir.txt"
    blocker.write_text("x", encoding="utf-8")
    st = dict(utils.default_settings())
    st["out_root"] = str(blocker)
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "save_settings", lambda s: None)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    root.withdraw()
    app = L.Studio(root)
    root.update()
    assert app._out_root_error, "应记录输出目录错误"
    assert os.path.isdir(app.out_shot)
    assert "captures" in app.out_shot
    root.destroy()
