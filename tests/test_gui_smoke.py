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
from unittest.mock import Mock

import pytest

import utils

PAGES = ("shot", "audio", "screen", "text", "lang", "history", "settings", "about")


@pytest.fixture()
def studio_root(monkeypatch, make_tk_root):
    root = make_tk_root()
    root.withdraw()

    import lqa_studio as L
    # 不去抢真实全局热键、不联网查更新、不扫声卡与编码器
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    # 关于页的体检与依赖版本耗时，stub 掉以保持测试快且稳定
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: ["ffmpeg test", "numpy test"])
    # 画廊缩略图每次重建要解码整张 2K 截图（实测 1.8s+），输出目录大小统计同理；
    # 只关心画廊本身的用例自己造 Studio，不受这里影响
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    monkeypatch.setattr(L.Studio, "_update_root_size", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)

    try:
        yield root
    finally:
        try:
            for job in root.tk.call("after", "info"):
                root.tk.call("after", "cancel", job)
        finally:
            try:
                exists = root.winfo_exists()
            except tk.TclError:
                exists = False
            if exists:
                root.destroy()


@pytest.fixture()
def studio_app(studio_root, monkeypatch):
    import lqa_studio

    monkeypatch.setattr(lqa_studio, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(lqa_studio, "save_settings", lambda settings: True)
    studio = lqa_studio.Studio(studio_root)
    studio_root.update()
    return studio, studio_root


@pytest.mark.parametrize("message,display_unavailable,attempts", [
    ("no display name and no $DISPLAY environment variable", True, 1),
    ("couldn't connect to display \":99\"", True, 1),
    ('invalid command name "tcl_findLibrary"', False, 2),
    ("Can't find a usable init.tcl", False, 1),
])
def test_studio_root_only_skips_unavailable_display(
        monkeypatch, request, message, display_unavailable, attempts):
    factory = Mock(side_effect=tk.TclError(message))
    monkeypatch.setattr(tk, "Tk", factory)

    with pytest.raises((tk.TclError, pytest.skip.Exception)) as failure:
        request.getfixturevalue("studio_root")

    expected = pytest.skip.Exception if display_unavailable else tk.TclError
    assert isinstance(failure.value, expected)
    assert message in str(failure.value)
    assert factory.call_count == attempts


@pytest.mark.parametrize("failure_kind", ["tcl-command", "init-script", "theme-script", "direct-script"])
def test_studio_root_retries_transient_tcl_initialization_once(
        monkeypatch, request, tmp_path, failure_kind):
    message = 'invalid command name "tcl_findLibrary"'
    if failure_kind == "direct-script":
        script = tmp_path / "auto.tcl"
        script.touch()
        message = f'couldn\'t read file "{script.as_posix()}": no such file or directory'
    elif failure_kind != "tcl-command":
        script_name = "init.tcl" if failure_kind == "init-script" else "tk.tcl"
        script = tmp_path / script_name
        script.touch()
        lines = [f"Can't find a usable {script_name} in the following directories:",
                 f'couldn\'t read file "{script.as_posix()}": No error']
        if failure_kind == "theme-script":
            theme = tmp_path / "clamTheme.tcl"
            theme.touch()
            lines.append(f'couldn\'t read file "{theme.as_posix()}": no such file or directory')
        message = "\n".join(lines)
    root = Mock()
    root.tk.call.return_value = ()
    factory = Mock(side_effect=[tk.TclError(message), root])
    monkeypatch.setattr(tk, "Tk", factory)

    with pytest.warns(RuntimeWarning, match="retrying once"):
        try:
            assert request.getfixturevalue("studio_root") is root
        except pytest.skip.Exception as error:
            pytest.fail(f"Transient initialization was incorrectly skipped: {error}")
    assert factory.call_count == 2


@pytest.mark.parametrize("wrapped", [False, True], ids=["direct", "wrapped"])
def test_studio_root_does_not_retry_missing_tk_script(monkeypatch, request, tmp_path, wrapped):
    missing = tmp_path / ("clamTheme.tcl" if wrapped else "auto.tcl")
    message = f'couldn\'t read file "{missing.as_posix()}": no such file or directory'
    if wrapped:
        launcher = tmp_path / "tk.tcl"
        launcher.touch()
        message = (f"Can't find a usable tk.tcl\n"
                   f'couldn\'t read file "{launcher.as_posix()}": No error\n'
                   + message)
    factory = Mock(side_effect=tk.TclError(message))
    monkeypatch.setattr(tk, "Tk", factory)

    with pytest.raises(tk.TclError, match=missing.stem):
        request.getfixturevalue("studio_root")
    assert factory.call_count == 1


def test_studio_root_reports_persistent_direct_script_error(monkeypatch, request, tmp_path):
    script = tmp_path / "auto.tcl"
    script.touch()
    message = f'couldn\'t read file "{script.as_posix()}": no such file or directory'
    first = tk.TclError(message)
    second = tk.TclError(message)
    factory = Mock(side_effect=[first, second])
    monkeypatch.setattr(tk, "Tk", factory)

    with pytest.warns(RuntimeWarning, match="retrying once"), pytest.raises(tk.TclError) as failure:
        request.getfixturevalue("studio_root")
    assert failure.value is second
    assert factory.call_count == 2


@pytest.mark.parametrize("destroy_early", [False, True], ids=["fixture-destroys", "already-destroyed"])
def test_studio_root_cancels_pending_timers_at_teardown(request, destroy_early):
    timers = []

    def check_teardown():
        for root, jobs in timers:
            assert not set(jobs).intersection(root.tk.call("after", "info"))
            try:
                assert not root.winfo_exists()
            except tk.TclError:
                pass
            assert tk._default_root is not root

    request.addfinalizer(check_teardown)
    root = request.getfixturevalue("studio_root")
    child = tk.Frame(root)
    jobs = (root.after(60_000, lambda: None), child.after(60_000, lambda: None))
    timers.append((root, jobs))
    assert set(jobs).issubset(root.tk.call("after", "info"))
    if destroy_early:
        root.destroy()


def test_gui_suites_use_the_shared_tk_startup_gate():
    import ast
    from pathlib import Path

    paths = ("test_gui_smoke.py", "test_widgets.py", "test_end_to_end.py", "test_ui_scale_matrix.py")
    direct_roots = []
    for filename in paths:
        path = Path(__file__).with_name(filename)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in {"tk", "tkinter"} and node.func.attr == "Tk"):
                direct_roots.append(f"{filename}:{node.lineno}")
    assert not direct_roots, "Use make_tk_root to start Tk: " + ", ".join(direct_roots)


def _open_settings(root, tmp_path, **settings):
    from lqa_studio import Studio

    assert utils.save_settings(dict(utils.default_settings(),
                                    out_root=str(tmp_path / "captures"), **settings))
    studio = Studio(root)
    studio.select("settings")
    root.update()
    return studio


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


def test_save_lite_ui_language(studio_root, tmp_path):
    pro_config = dict(auto_ocr=True, diarize=True, hf_token="test-hf-token",
                      llm_judge=True, llm_backend="openai", llm_model="test-model",
                      llm_endpoint="http://127.0.0.1:8888/v1", llm_api_key="test-llm-key",
                      langpack_db=str(tmp_path / "langpack.db"))
    studio = _open_settings(studio_root, tmp_path, mode="lite", ui_lang="zh", lang="zh",
                            **pro_config)
    old_page = studio.pages["settings"]
    assert studio.is_lite and not hasattr(studio, "sw_diarize")
    assert studio.lb_title.cget("text") == "设置"

    studio.cb_ui_lang.set("en")
    studio.save_st()
    studio_root.update()

    saved = utils.load_settings()
    assert saved["ui_lang"] == "en"
    assert saved["lang"] == "zh"
    assert saved["mode"] == "lite"
    assert {key: saved[key] for key in pro_config} == pro_config
    assert not old_page.winfo_exists()
    assert studio.cur == "settings"
    assert studio.lb_title.cget("text") == "Settings"


def test_save_settings_across_mode_switches(studio_root, tmp_path, monkeypatch):
    import i18n

    studio = _open_settings(studio_root, tmp_path, mode="pro")
    pro_config = dict(auto_ocr=True, diarize=True, hf_token="test-pro-hf",
                      llm_judge=True, llm_backend="openai", llm_model="test-pro-model",
                      llm_endpoint="http://127.0.0.1:9999/v1", llm_api_key="test-pro-key")
    old_ocr = studio.sw_ocr_after
    old_backend = studio.cb_llm_backend
    old_ocr.set(True)
    studio.sw_diarize.set(True)
    studio.var_hf_token.set(pro_config["hf_token"])
    studio.sw_llm.set(True)
    old_backend.set(pro_config["llm_backend"])
    studio.var_llm_model.set(pro_config["llm_model"])
    studio.var_llm_ep.set(pro_config["llm_endpoint"])
    studio.var_llm_key.set(pro_config["llm_api_key"])
    studio.cb_mode.set(i18n.t("mode_lite"))
    studio.save_st()
    studio_root.update()

    saved = utils.load_settings()
    assert studio.is_lite and saved["mode"] == "lite"
    assert not old_backend.winfo_exists() and not old_ocr.winfo_exists()
    assert {key: saved[key] for key in pro_config} == pro_config

    stale_ocr_get = Mock(return_value=False)
    monkeypatch.setattr(old_ocr, "get", stale_ocr_get)
    studio.cb_mode.set(i18n.t("mode_pro"))
    studio.save_st()
    studio_root.update()

    stale_ocr_get.assert_not_called()
    saved = utils.load_settings()
    assert not studio.is_lite and saved["mode"] == "pro"
    assert {key: saved[key] for key in pro_config} == pro_config
    assert studio.sw_ocr_after.get()
    assert studio.cb_llm_backend.get() == "openai"

    studio.var_llm_model.set("new-pro-model")
    studio.save_st()
    assert utils.load_settings()["llm_model"] == "new-pro-model"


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


def test_about_dependencies_fill_card_at_min_window(studio_app):
    """关于页的依赖格子：不被卡片裁掉、不切版本号、右边不白留一条。

    三个真问题（合入 About 页改版时量出来的）：
    1. 体检结果晚到，格子长高了但卡片还是旧高度——整块依赖被压成 1px；
    2. 三列在最小窗口只有 205px 一格，ffmpeg 长版本号被切掉半截；
    3. “环境就绪”小牌挂在 info 上 pack(side="right")，把下面所有行的宽度
       从 721px 砍到 633px，右边白出一大条。
    """
    studio, root = studio_app
    root.deiconify()
    root.geometry("1000x700")
    studio.select("about")
    deps = [
        "faster-whisper 1.2.1", "soundcard installed", "Pillow 12.0.0",
        "numpy 2.5.5", "ffmpeg 8.1.1-full_build-www.gyan.dev",
        "tesseract 5.4.0.20240606",
    ]
    studio._apply_about_env({"ok": True, "issues": [], "deps": deps})

    def settle(seconds=1.5):
        deadline = time.time() + seconds
        while time.time() < deadline:
            root.update_idletasks()
            root.update()
            time.sleep(0.02)

    # 等页面自己的体检先落地，再用这批依赖重填（否则会被 120ms 后的异步回填覆盖）
    settle(1.5)
    studio._apply_about_env({"ok": True, "issues": [], "deps": deps})
    settle(0.8)
    card = studio.sc_about.inner.winfo_children()[0]
    box = studio.deps_box
    cells = box.winfo_children()
    assert len(cells) == len(deps)
    assert int(card.cget("height")) >= (card.inner.winfo_reqheight()
                                        + 2 * card._pad - 1), \
        "依赖格子被卡片裁掉了（卡片 %s / 内容 %s）" % (
            card.cget("height"), card.inner.winfo_reqheight())
    assert box.winfo_height() > 40, "依赖格子只有 %dpx 高" % box.winfo_height()
    assert box.winfo_width() >= card.inner.winfo_width() - 2, \
        "依赖格子没撑满卡片（%d / %d）" % (box.winfo_width(), card.inner.winfo_width())
    cols = {c.grid_info()["column"] for c in cells}
    # 列数跟容器宽度绑定（≥760px 三列，否则两列）；不写死期望值，
    # 否则在小屏 CI（1024×768）上窗口被限宽时会假报错。
    assert cols == ({0, 1, 2} if box.winfo_width() >= 760 else {0, 1}), \
        "最小窗口列数不对：宽 %d、列 %r" % (box.winfo_width(), cols)
    assert len(cols) == 2, "最小窗口应该排两列，实际 %r" % (cols,)
    for cell in cells:
        pad = int(cell.cget("padx"))
        assert int(cell.cget("wraplength")) <= cell.winfo_width() - 2 * pad, \
            "换行宽度超过格子可用宽度，长版本号会被切：%r" % (cell.cget("text"),)

    # 窗口变宽要回到三列，否则右侧留出大片空白
    root.geometry("1220x780")
    settle(2.0)
    wide_box = box.winfo_width()
    cols_wide = {c.grid_info()["column"] for c in box.winfo_children()}
    assert cols_wide == ({0, 1, 2} if wide_box >= 760 else {0, 1}), \
        "窗口变宽后列数没跟上：宽 %d、列 %r" % (wide_box, cols_wide)


def test_tool_version_line_keeps_the_version(studio_app):
    """依赖清单里的工具版本：砍掉 Copyright 尾巴，不能只取前 50 字符。

    旧实现 [:50] 把 ffmpeg 那行截成
    “8.1.1-full_build-www.gyan.dev Copyright (c) 2000-2”（看着像版本号），
    tesseract 那行又会把名字重复写两遍。
    """
    import lqa_studio as L

    summary = L.Studio._tool_summary
    assert summary("ffmpeg", "ffmpeg version 8.1.1-full_build-www.gyan.dev "
                             "Copyright (c) 2000-2026 the FFmpeg developers") \
        == "ffmpeg 8.1.1-full_build-www.gyan.dev"
    assert summary("tesseract", "tesseract v5.4.0.20240606") == "tesseract 5.4.0.20240606"
    assert summary("ffmpeg", "ffmpeg version 6.0-static Copyright (c) 2000-2023") \
        == "ffmpeg 6.0-static"
    long_out = summary("ffmpeg", "ffmpeg version " + "9" * 90)
    assert long_out.endswith("…"), "超长版本号要打省略号，不能静默截断：%r" % long_out
    assert len(long_out) <= len("ffmpeg ") + 48


def test_unusable_out_root_falls_back(monkeypatch, tmp_path, make_tk_root):
    """输出目录不可用（U 盘拔了 / 路径是文件）时回落到默认目录，不能起不来。"""
    import lqa_studio as L

    blocker = tmp_path / "not_a_dir.txt"
    blocker.write_text("x", encoding="utf-8")
    st = dict(utils.default_settings())
    st["out_root"] = str(blocker)
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    assert app._out_root_error, "应记录输出目录错误"
    assert os.path.isdir(app.out_shot)
    assert "captures" in app.out_shot
    root.destroy()


def test_settings_roundtrip(monkeypatch, make_tk_root):
    """设置页存进去的值，重启后必须原样读回来（字段名写错会静默丢配置）。"""
    import lqa_studio as L

    saved = {}

    def fake_save(st):
        saved.clear()
        saved.update(st)

    def fake_load():
        base = dict(utils.default_settings())
        base.update(saved)
        return base

    monkeypatch.setattr(L, "save_settings", fake_save)
    monkeypatch.setattr(L, "load_settings", fake_load)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.select("settings")

    app.cb_model.set("small")
    app.cb_lang.set("zh")
    app.cb_beam.set("8")
    app.sw_vad.set(False)
    app.cb_fps.set("60")
    app.sw_keep_raw.set(True)
    app.sw_va_default.set(False)
    app.var_feishu_token.set("tok-123")
    app.var_feishu_sheet.set("sheet-9")
    app.var_feishu_col.set("j")
    app.cb_ui_lang.set("en")
    app.cb_theme.set("light")
    app.cb_scale.set("125%")
    app.sw_ocr_after.set(True)
    app.save_st()
    root.update()
    root.destroy()

    assert saved["model"] == "small"
    assert saved["lang"] == "zh"
    assert saved["beam_size"] == 8
    assert saved["vad_filter"] is False
    assert saved["fps"] == 60
    assert saved["keep_raw_video"] is True
    assert saved["video_audio"] is False
    assert saved["feishu_token"] == "tok-123"
    assert saved["feishu_sheet"] == "sheet-9"
    assert saved["feishu_col"] == "J"
    assert saved["ui_lang"] == "en"
    assert saved["theme"] == "light"
    assert saved["ui_scale"] == "1.25"
    assert saved["auto_ocr"] is True

    # 用保存下来的设置重启，控件应显示同样的值
    root2 = make_tk_root()
    root2.withdraw()
    app2 = L.Studio(root2)
    root2.update()
    assert app2.cb_model.get() == "small"
    assert app2.cb_lang.get() == "zh"
    assert app2.cb_beam.get() == "8"
    assert app2.sw_vad.get() is False
    assert app2.cb_fps.get() == "60"
    assert app2.var_feishu_col.get() == "J"
    assert app2.cb_theme.get() == "light"
    assert app2.sw_ocr_after.get() is True
    root2.destroy()


def test_reset_settings_resets_every_control(monkeypatch, make_tk_root):
    """「恢复默认」后界面必须真的回到默认值（旧实现只回填了少数几项）。"""
    import lqa_studio as L

    saved = {}
    monkeypatch.setattr(L, "save_settings", lambda st: saved.update(st))
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.select("settings")

    app.cb_theme.set("light")
    app.cb_ui_lang.set("en")
    app.cb_scale.set("150%")
    app.sw_ocr_after.set(True)
    app.var_feishu_token.set("tok")

    app.reset_settings()
    root.update()

    defaults = utils.default_settings()
    assert app.cb_theme.get() == defaults["theme"]
    assert app.cb_ui_lang.get() == defaults["ui_lang"]
    assert app.st["theme"] == defaults["theme"]
    assert app.st["ui_lang"] == defaults["ui_lang"]
    assert app.var_feishu_token.get() == defaults.get("feishu_token", "")
    assert app.sw_ocr_after.get() is bool(defaults.get("auto_ocr", False))
    assert saved["theme"] == defaults["theme"]
    root.destroy()


def test_reset_settings_keeps_running_configuration_if_save_fails(
        studio_root, monkeypatch, tmp_path):
    import json
    import threading
    from pathlib import Path

    from i18n import get_lang, set_lang

    import lqa_studio as studio_module

    defaults = dict(utils.default_settings(), out_root=str(tmp_path / "default-captures"))
    watched = tmp_path / "watched"
    watched.mkdir()
    saved_settings = dict(defaults, ui_lang="en", theme="light", model="small",
                          out_root=str(tmp_path / "current-captures"),
                          watch_enabled=True, watch_dir=str(watched))
    assert utils.save_settings(saved_settings)
    target = Path(utils.SETTINGS_PATH)
    previous = target.read_bytes()
    watcher = threading.Event()
    monkeypatch.setattr(studio_module, "load_settings", utils.load_settings)
    monkeypatch.setattr(studio_module, "save_settings", utils.save_settings)
    monkeypatch.setattr(studio_module, "SETTINGS_PATH", str(target))
    monkeypatch.setattr(studio_module, "default_settings", lambda: defaults.copy())
    monkeypatch.setattr(studio_module, "watch_directory", Mock(return_value=watcher))
    monkeypatch.setattr(studio_module.messagebox, "askyesno", Mock(return_value=True))
    stage = Mock()
    replace = studio_module.os.replace

    def reject_write(source, destination):
        if destination == str(target):
            stage(json.loads(Path(source).read_text(encoding="utf-8")))
            raise PermissionError("synthetic locked settings file")
        return replace(source, destination)

    previous_lang = get_lang()
    try:
        studio = studio_module.Studio(studio_root)
        studio.select("settings")
        studio_root.update()
        config, model_control, shown = studio.st, studio.cb_model, Mock()
        monkeypatch.setattr(studio.toast, "show", shown)
        expected = studio_module.t("msg_settings_save_fail") % studio_module.shorten(str(target), 40)
        assert get_lang() == "en" and studio._watch_stop is watcher

        with monkeypatch.context() as fault:
            fault.setattr(studio_module.os, "replace", reject_write)
            studio.reset_settings()

        # 恢复默认时保留凭证与位置类设置，其余回初始值
        expected_settings = dict(defaults)
        for key in studio_module.RESET_KEEPS:
            if saved_settings.get(key):
                expected_settings[key] = saved_settings[key]
        stage.assert_called_once_with(expected_settings)
        assert target.read_bytes() == previous
        assert studio.st is config and get_lang() == "en"
        assert studio.cb_model is model_control and model_control.get() == "small"
        assert studio.out_root == saved_settings["out_root"]
        assert not Path(defaults["out_root"]).exists()
        assert studio._watch_stop is watcher and not watcher.is_set()
        shown.assert_called_once_with(expected, "err")

        studio.reset_settings()
        assert json.loads(target.read_text(encoding="utf-8")) == expected_settings
        assert studio.st["model"] == studio.cb_model.get() == defaults["model"]
        assert get_lang() == defaults["ui_lang"]
        assert studio.out_root == saved_settings["out_root"], "输出目录保留"
        assert studio.st["watch_dir"] == str(watched), "监听目录保留"
        assert watcher.is_set() and studio._watch_stop is None, "监听开关回默认关闭"
    finally:
        set_lang(previous_lang)


def test_audio_flow_hint_when_no_frames(monkeypatch, make_tk_root):
    """录音 3 秒还没采到任何帧时要提醒（端点没出声时 WASAPI 会一直阻塞）。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    class Cap:
        capturing = True
        device_name = "fake"

        def __init__(self, frames):
            self.frames = frames

    app.cap = Cap(0)
    app.toast.hide()
    app._check_audio_flow()
    root.update()
    assert "还没采集到音频" in app.toast._label.cget("text")

    seen = app.toast._label.cget("text")     # hide() 只是隐藏，文字还留着
    app.cap = Cap(48000)
    app._check_audio_flow()
    root.update()
    assert app.toast._label.cget("text") == seen, "有数据时不该再弹提示"
    root.destroy()


def test_watch_serialises_transcription_and_toggles(monkeypatch, tmp_path, make_tk_root):
    """监听目录：多文件同时落地要串行转写（同一模型不能并发），开关即时生效。"""
    import threading
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    state = {"active": 0, "peak": 0, "done": []}
    lock = threading.Lock()

    def fake_transcribe(path, sink, **kw):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        time.sleep(0.2)
        with lock:
            state["active"] -= 1
            state["done"].append(path)
        return True

    app._transcribe = fake_transcribe
    for i in range(3):
        app._watch_transcribe(str(tmp_path / ("f%d.wav" % i)))
    deadline = time.time() + 5
    while time.time() < deadline and len(state["done"]) < 3:
        root.update()
        time.sleep(0.02)
    assert state["peak"] == 1, "并发度应为 1，实际 %d" % state["peak"]
    assert len(state["done"]) == 3

    app.st["watch_dir"] = str(tmp_path)
    app.st["watch_enabled"] = True
    app._apply_watch_setting()
    running = app._watch_stop
    assert running is not None and not running.is_set()
    app.st["watch_enabled"] = False
    app._apply_watch_setting()
    assert running.is_set(), "关掉开关应停止监听"
    root.destroy()


@pytest.mark.parametrize("cancel_when", ["before", "during"])
def test_watch_transcription_is_not_cancelled_by_manual_stop(
        studio_app, tmp_path, monkeypatch, cancel_when):
    import threading
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    first = tmp_path / "first.wav"
    second = tmp_path / "second.wav"
    manual = tmp_path / "manual.wav"
    entered = threading.Event()
    release = threading.Event()
    sample_count = studio_module.SR16

    def decode(path, cancel):
        if path == str(first):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("synthetic watcher did not resume")
        return bytes(sample_count)

    segment = SimpleNamespace(start=0.0, end=0.5, text="watched clip")
    model = Mock()
    model.transcribe.return_value = ([segment], None)
    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    assert studio._claim_transcribe()
    if cancel_when == "before":
        studio.stop_transcribe()

    studio._watch_transcribe(str(first))
    worker = studio._watch_worker
    try:
        assert entered.wait(10)
        studio._watch_transcribe(str(second))
        if cancel_when == "during":
            studio.stop_transcribe()
    finally:
        release.set()
        worker.join(10)

    assert not worker.is_alive()
    assert studio._trans_cancel.is_set()
    studio._transcribe_job(str(manual))
    assert not manual.with_suffix(".txt").exists()
    assert not studio._trans_busy
    for path in (first, second):
        assert path.with_suffix(".txt").read_text(encoding="utf-8") == (
            "[  0.00-  0.50] watched clip\n")
    assert model.transcribe.call_count == 2


@pytest.mark.parametrize("manual_state", ["editing", "running", "empty"])
def test_watch_result_does_not_replace_manual_transcript(
        studio_app, tmp_path, monkeypatch, manual_state):
    import threading
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    manual = tmp_path / "manual.wav"
    watched = tmp_path / "watched.wav"
    manual_txt = manual.with_suffix(".txt")
    watched_txt = watched.with_suffix(".txt")
    opened = Mock(return_value=True)
    monkeypatch.setattr(studio, "_open_any", opened)
    entered, release = threading.Event(), threading.Event()
    workers = []

    def decode(path, cancel):
        if path == str(watched):
            workers.append(threading.current_thread())
            entered.set()
            if not release.wait(10):
                raise TimeoutError("synthetic watcher did not resume")
        return (b"w" if path == str(watched) else b"m") * studio_module.SR16

    def recognize(chunk, **kwargs):
        text = "watched body" if chunk[0] == ord("w") else "manual body"
        return [SimpleNamespace(start=0, end=0.5, text=text)], None

    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio_module, "plan_windows",
                        lambda audio, **kwargs: [(0, len(audio))])
    monkeypatch.setattr(studio, "_get_model", lambda name: SimpleNamespace(transcribe=recognize))
    if manual_state != "empty":
        assert studio._claim_transcribe()
        assert studio._reset_transcript_output()
        studio._cur_media = str(manual)
        studio.var_path.set(str(manual))
        if manual_state == "editing":
            studio._transcribe_job(str(manual))
            studio._pump()
            studio.txt_t.insert("end", "editor correction")
            studio._on_txt_edited()

    text_before = studio.txt_t.get("1.0", "end-1c")
    hint_before = studio.lb_txt_saved.cget("text")
    progress_before = studio.lb_prog_t.cget("text")
    studio._on_watch_file(str(watched))
    try:
        assert entered.wait(10)
        studio._pump()
    finally:
        release.set()
        for worker in workers:
            worker.join(10)
    assert workers and not workers[0].is_alive()
    studio._pump()

    assert watched_txt.read_text(encoding="utf-8") == "[  0.00-  0.50] watched body\n"
    if manual_state == "empty":
        assert "watched body" in studio.txt_t.get("1.0", "end-1c")
        assert studio._last_txt == str(watched_txt)
        assert studio.txt_t.cget("state") == "normal"
        return

    assert studio.txt_t.get("1.0", "end-1c") == text_before
    assert studio.lb_prog_t.cget("text") == progress_before
    assert studio.lb_txt_saved.cget("text") == hint_before
    if manual_state == "editing":
        assert studio._txt_edit_target == str(manual_txt)
        assert studio._flush_txt_autosave() is True
        assert manual_txt.read_text(encoding="utf-8") == text_before.rstrip() + "\n"
    else:
        studio._transcribe_job(str(manual))
        studio._pump()
        assert "watched body" not in studio.txt_t.get("1.0", "end-1c")
        assert manual_txt.read_text(encoding="utf-8") == "[  0.00-  0.50] manual body\n"
    assert watched_txt.read_text(encoding="utf-8") == "[  0.00-  0.50] watched body\n"
    studio._open_last_txt(use_transcript_target=True)
    opened.assert_called_once_with(str(manual_txt))


def test_watch_transcribes_new_file_while_drained_thread_is_exiting(tmp_path):
    import queue
    import threading

    from lqa_studio import Studio

    app = Studio.__new__(Studio)
    app._watch_lock = threading.Lock()
    app._watch_q = queue.Queue()
    app._watch_worker = None
    paths = [str(tmp_path / name) for name in ("first.wav", "last.wav")]
    drained = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    results = []
    workers = []
    real_loop = app._watch_worker_loop

    def transcribe(path, sink, *, cancel):
        assert not cancel.is_set()
        workers.append(threading.current_thread())
        results.append((path, sink))
        if path == paths[-1]:
            completed.set()

    def pause_at_exit():
        real_loop()
        drained.set()
        release.wait()

    app._transcribe = transcribe
    app._watch_worker_loop = pause_at_exit
    try:
        app._watch_transcribe(paths[0])
        assert drained.wait(5)
        assert workers[0].is_alive()

        app._watch_worker_loop = real_loop
        app._watch_transcribe(paths[1])

        assert app._watch_worker is not workers[0], "新音频入队后仍指向已不再取件的线程"
        assert completed.wait(5), "没有下一次文件事件，新音频也必须被处理"
        assert results == [(path, "log_watch_t") for path in paths]
    finally:
        release.set()
        for worker in {app._watch_worker, *workers} - {None}:
            worker.join(5)


def test_watch_transcription_queue_survives_ui_rebuild(studio_app, monkeypatch, tmp_path):
    import threading

    import lqa_studio as L

    app, _root = studio_app
    paths = [str(tmp_path / name) for name in ("active.wav", "queued.wav")]
    entered = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    results = []
    workers = []
    stop_watch = threading.Event()
    start_watcher = Mock(return_value=stop_watch)
    monkeypatch.setattr(L, "watch_directory", start_watcher)
    app.st.update(watch_enabled=True, watch_dir=str(tmp_path))
    app._apply_watch_setting()

    def transcribe(path, sink, *, cancel):
        assert not cancel.is_set()
        workers.append(threading.current_thread())
        if path == paths[0]:
            entered.set()
            release.wait()
        results.append((path, sink))
        if path == paths[-1]:
            completed.set()

    monkeypatch.setattr(app, "_transcribe", transcribe)
    try:
        app._watch_transcribe(paths[0])
        assert entered.wait(5)
        app._watch_transcribe(paths[1])
        app.st["theme"] = "light"
        app._rebuild_ui()
        release.set()

        assert completed.wait(5), "重建界面丢掉了已入队但尚未开始的音频"
        assert results == [(path, "log_watch_t") for path in paths]
        assert len(workers) == 2 and workers[0] is workers[1]
        start_watcher.assert_called_once_with(str(tmp_path), app._on_watch_file)
        assert app._watch_stop is stop_watch and not stop_watch.is_set()
        app.st["watch_enabled"] = False
        app._apply_watch_setting()
        assert stop_watch.is_set()
    finally:
        release.set()
        for worker in {app._watch_worker, *workers} - {None}:
            worker.join(5)
        stop_watch.set()


def test_transcription_is_serialised(monkeypatch, tmp_path, make_tk_root):
    """所有转写共用同一个 WhisperModel，不许并发（转写页/批量/监听/录音流水线）。"""
    import threading
    import types
    import numpy as np
    import faster_whisper
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    state = {"active": 0, "peak": 0}
    lock = threading.Lock()

    class FakeModel:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, audio, **kw):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            time.sleep(0.15)
            with lock:
                state["active"] -= 1
            seg = types.SimpleNamespace(start=0.0, end=1.0, text="hello")
            return iter([seg]), types.SimpleNamespace(duration=1.0)

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    monkeypatch.setattr(L, "decode_16k", lambda path, cancel=None: np.zeros(16000, "float32"))

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    paths = []
    for i in range(2):
        f = tmp_path / ("clip%d.wav" % i)
        f.write_bytes(b"x")
        paths.append(str(f))
    threads = [threading.Thread(target=app._transcribe,
                                args=(p, "log_t"),
                                kwargs={"cancel": threading.Event()}) for p in paths]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert state["peak"] == 1, "转写并发度应为 1，实际 %d" % state["peak"]
    assert not app._trans_lock.locked(), "锁没释放"
    root.destroy()


def test_quotes_check_reuses_model_and_lock(monkeypatch, tmp_path, make_tk_root):
    """语录体检要和转写共用同一个模型（省内存），并且跑在转写锁里。"""
    import sqlite3
    import types
    import numpy as np
    import faster_whisper
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    db = tmp_path / "lp.db"
    con = sqlite3.connect(str(db))
    con.executescript("CREATE TABLE lp (idx TEXT, key TEXT, zh TEXT, en TEXT);")
    con.execute("INSERT INTO lp VALUES ('chap1_01', 'k', '你好', 'Hello world')")
    con.commit()
    con.close()

    built = {"n": 0}
    lock_seen = {"ok": False}
    app_ref = {}

    class FakeModel:
        def __init__(self, *a, **k):
            built["n"] += 1

        def transcribe(self, audio, **kw):
            lock_seen["ok"] = app_ref["app"]._trans_lock.locked()
            seg = types.SimpleNamespace(text="Hello world")
            return iter([seg]), types.SimpleNamespace(duration=1.0)

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    monkeypatch.setattr(L, "decode_16k", lambda path, cancel=None: np.zeros(16000 * 2, "float32"))
    monkeypatch.setattr(L, "segment_quotes", lambda audio, **k: [(0.0, 1.0)])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app_ref["app"] = app

    model = app._get_model()          # 先加载一次，模拟已经在用
    app._quotes_worker("dummy.wav", "chap1", str(db), "en")
    kinds = []
    while not app.q.empty():
        kinds.append(app.q.get_nowait()[0])
    assert "quotes_done" in kinds, kinds
    assert built["n"] == 1, "语录体检不应再新建模型（应复用缓存）"
    assert lock_seen["ok"], "语录体检应在转写锁内运行"
    assert app._get_model() is model
    assert not app._trans_lock.locked(), "体检结束要释放锁"
    root.destroy()


def test_bug_report_includes_window_title(monkeypatch, tmp_path, make_tk_root):
    """截图存盘记住前台窗口，复制报告时带上「窗口：…」（写 bug 单不用再回忆）。"""
    from PIL import Image
    import lqa_studio as L
    import i18n

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L, "foreground_window_title", lambda: "Silver City - Battle")
    monkeypatch.setattr(L, "copy_image", lambda img: True)
    monkeypatch.setattr(L, "copy_text", lambda s: True)

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.out_shot = str(tmp_path)

    app._save_shot(Image.new("RGB", (40, 30), (1, 2, 3)))

    app._gal_cur = str(next(tmp_path.glob("*.png")))
    app.txt_ocr.configure(state="normal")
    app.txt_ocr.delete("1.0", "end")
    app.txt_ocr.configure(state="disabled")
    app.txt_ocr._ph = True
    captured = {}
    monkeypatch.setattr(L, "copy_text", lambda text: captured.setdefault("t", text) is None)
    app._copy_shot_report()
    text = captured.get("t") or ""
    i18n.set_lang("zh")
    assert "窗口：Silver City - Battle" in text
    i18n.set_lang("zh")
    root.destroy()


def test_mux_skipped_when_no_audio(monkeypatch, tmp_path, make_tk_root):
    """录屏期间端点静音（0 帧）时不要硬合流，否则只会报「合流失败」。"""
    import wave
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    calls = []
    monkeypatch.setattr(L.subprocess, "run", lambda *a, **k: calls.append(a))

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    vid = tmp_path / "v.mp4"
    wav = tmp_path / "a.wav"
    vid.write_bytes(b"x" * 100)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)

    class Cap:
        frames = 0

        def stop(self):
            pass

    app.cap = Cap()
    app.cap_path = str(wav)
    app.video_path = str(vid)
    app._mux()
    root.update()
    assert not calls, "0 帧时不该调用 ffmpeg 合流"
    assert not wav.exists(), "空的 wav 应清掉"
    assert vid.exists(), "视频要留着"
    assert app.video_path == str(vid)
    root.destroy()


def test_audio_context_menu_items(monkeypatch, tmp_path, make_tk_root):
    """录音列表右键要和历史页一致：打开文件 / 打开所在目录 / 复制路径 / 重转 / 删除。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    items = app._audio_menu_items(str(wav))
    labels = [lb for lb, _ in items]
    assert labels[0] and labels[1] and labels[2]
    assert None in labels, "应有分隔线"

    opened, revealed, copied = [], [], []
    monkeypatch.setattr(L, "open_path", lambda p: opened.append(p))
    monkeypatch.setattr(L, "reveal_in_folder", lambda p: revealed.append(p))
    monkeypatch.setattr(L, "copy_text", lambda t: copied.append(t) or True)
    for label, cmd in items[:3]:      # 只看新增的三项，重转/删除不触发
        cmd()
    assert opened == [str(wav)]
    assert revealed == [str(wav)]
    assert copied == [str(wav)]
    root.destroy()


def test_open_txt_dir_actions(monkeypatch, tmp_path, make_tk_root):
    """转写结果：显示保存路径，并能定位到文件（文件没了就退回打开所在目录）。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.select("text")

    revealed, opened = [], []
    monkeypatch.setattr(L, "reveal_in_folder", lambda p: revealed.append(p))
    monkeypatch.setattr(L, "open_path", lambda p: opened.append(p))

    app._last_txt = None
    app.toast.hide()
    app._open_txt_dir()
    assert "还没有转写结果" in app.toast._label.cget("text")

    out = tmp_path / "clip.txt"
    out.write_text("hello", encoding="utf-8")
    app.q.put(("txt_path", str(out)))
    deadline = time.time() + 2
    while time.time() < deadline and not app.lb_txt_saved.cget("text"):
        root.update()          # 队列泵每 80ms 才跑一轮
        time.sleep(0.02)
    assert "结果保存在" in app.lb_txt_saved.cget("text")

    app._last_txt = str(out)
    app._open_txt_dir()
    assert revealed == [str(out)]

    out.unlink()
    app._open_txt_dir()
    assert opened == [str(tmp_path)], "文件没了应退回打开所在目录"
    root.destroy()


def test_gallery_thumbnails_are_cached(monkeypatch, tmp_path, make_tk_root):
    """画廊缩略图要缓存：每张 2K 截图解码约 0.13s，每次截图都重解会明显卡顿。"""
    from PIL import Image
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    for i in range(3):
        Image.new("RGB", (400, 300), (i * 40, 10, 10)).save(tmp_path / ("shot_%d.png" % i))

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.out_shot = str(tmp_path)
    app._thumb_cache = {}

    app._load_gallery()
    first = list(app._gal_thumbs)
    assert app._gal_tiles[app._gal_cur].itemcget("selected", "state") == "normal"
    app._show_gal(app._gal_paths[1])
    assert [path for path, tile in app._gal_tiles.items()
            if tile.itemcget("selected", "state") == "normal"] == [app._gal_paths[1]]
    app._load_gallery()
    second = list(app._gal_thumbs)
    assert len(first) == 3
    assert all(a is b for a, b in zip(first, second)), "应复用缓存里的 PhotoImage"

    # 新增一张后，缓存里多一条，旧对象仍然复用
    Image.new("RGB", (400, 300), (1, 2, 3)).save(tmp_path / "shot_new.png")
    app._load_gallery()
    third = list(app._gal_thumbs)
    assert len(third) == 4
    assert set(map(id, first)) <= set(map(id, third))
    root.destroy()


def test_centered_screenshot_annotation_keeps_image_coordinates(studio_app, monkeypatch):
    from types import SimpleNamespace

    studio, _ = studio_app
    studio._annotate_mode = True
    studio._gal_origin = (24, 16)
    studio._gal_scale = (0.5, 0.5)
    saved = []
    monkeypatch.setattr(studio, "_add_annot_box", lambda x, y: saved.append((x, y)))
    studio._annotate_press(SimpleNamespace(x=74, y=66))
    studio._annotate_release(SimpleNamespace(x=124, y=116))
    assert saved == [([100, 200], [100, 200])]


def test_save_shot_defers_gallery_but_points_at_new_shot(monkeypatch, tmp_path, make_tk_root):
    """截图动作不该等画廊重建；但 _gal_cur 必须立刻指向新图（自动 OCR 靠它）。"""
    from PIL import Image
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L, "copy_image", lambda img: True)
    monkeypatch.setattr(L, "copy_text", lambda t: True)

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.out_shot = str(tmp_path)

    calls = []
    monkeypatch.setattr(app, "_load_gallery", lambda: calls.append(1))

    app._save_shot(Image.new("RGB", (60, 40), (5, 5, 5)))
    saved = next(tmp_path.glob("*.png"))
    assert app._gal_cur == str(saved), "存完要立刻指向新截图"
    assert calls == [], "画廊刷新应推迟，不阻塞截图"

    deadline = time.time() + 2
    while time.time() < deadline and not calls:
        root.update()
        time.sleep(0.02)
    assert calls == [1]
    root.destroy()


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize(("fmt", "suffix", "image_format", "image_mode"), [
    ("png", ".png", "PNG", "RGBA"), ("jpg", ".jpg", "JPEG", "RGB"),
])
def test_save_shot_keeps_late_names(studio_root, monkeypatch, tmp_path, mode,
                                    fmt, suffix, image_format, image_mode):
    from pathlib import Path
    from PIL import Image

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"),
                    shot_watermark=False, shot_format=fmt)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    directory = Path(studio.out_shot)
    studio.sw_after.set(True)
    ocr_switch = getattr(studio, "sw_ocr_after", None)
    if ocr_switch is not None:
        ocr_switch.set(True)
    scheduled, history_add, recognize, toast = Mock(), Mock(), Mock(), Mock()
    copied = Mock(return_value=True)
    monkeypatch.setattr(studio_root, "after", scheduled)
    monkeypatch.setattr(studio, "_hist_add", history_add)
    monkeypatch.setattr(studio, "_do_ocr", recognize)
    monkeypatch.setattr(studio.toast, "show", toast)
    monkeypatch.setattr(studio_module, "copy_image", copied)

    choose = studio_module.unique_path
    publish = studio_module.publish_new_file
    occupied, stages = {}, []
    image = Image.new("RGBA", (17, 11), (10, 60, 150, 90))

    def claim_after_choice(preferred):
        target = Path(choose(preferred))
        if len(occupied) < 2:
            content = f"other capture {len(occupied)}".encode()
            with target.open("xb") as stream:
                stream.write(content)
            occupied[target] = content
        return str(target)

    def verify_stage(staged, target):
        path = Path(staged)
        assert path.parent == directory and path.suffix == ".tmp"
        with Image.open(path) as saved:
            saved.load()
            assert (saved.format, saved.mode, saved.size) == (image_format, image_mode, image.size)
        stages.append(path)
        return publish(staged, target)

    monkeypatch.setattr(studio_module, "unique_path", claim_after_choice)
    monkeypatch.setattr(studio_module, "publish_new_file", verify_stage)
    result = studio._save_shot(image, "_window", window_title="Synthetic Editor")

    assert all(path.read_bytes() == content for path, content in occupied.items())
    preferred = next(iter(occupied))
    expected = preferred.with_name(f"{preferred.stem}-2{suffix}")
    assert Path(result) == expected
    assert set(directory.iterdir()) == {expected, *occupied}
    assert len(stages) == 3 and len(set(stages)) == 1
    with Image.open(expected) as saved:
        saved.load()
        assert (saved.format, saved.mode, saved.size) == (image_format, image_mode, image.size)
        if fmt == "png":
            assert saved.tobytes() == image.tobytes()
    assert studio._gal_cur == result and studio._shot_window_titles == {result: "Synthetic Editor"}
    assert studio._shot_caption == (expected.name, image.size, False)
    history_add.assert_called_once_with("shot", result)
    toast.assert_called_once_with(studio_module.t("msg_saved") % expected.name, "ok")
    copied.assert_not_called()
    recognize.assert_not_called()

    callbacks = {call.args[0]: call.args[1] for call in scheduled.call_args_list}
    assert callbacks[150] == studio._load_gallery
    if ocr_switch is not None:
        callbacks[60]()
        recognize.assert_called_once_with(result)
    else:
        assert 60 not in callbacks
    callbacks[80]()
    assert copied.call_count == 1
    assert copied.call_args.args[0].tobytes() == image.convert(image_mode).tobytes()
    assert studio._shot_copied_path == result
    assert studio._shot_caption == (expected.name, image.size, True)


@pytest.mark.parametrize("failure", ["encode", "publish", "collision"])
def test_save_shot_failure_does_not_publish_or_select(studio_app, monkeypatch, tmp_path, failure):
    from pathlib import Path
    from PIL import Image

    import lqa_studio as studio_module

    studio, root = studio_app
    directory = tmp_path / "shots"
    directory.mkdir()
    previous = directory / "previous.png"
    previous.write_bytes(b"previous file")
    studio.out_shot = str(directory)
    studio.st.update(shot_watermark=False, shot_format="png")
    studio._set_current_shot(str(previous))
    studio._set_shot_caption(str(previous), (10, 8), copied=True)
    studio._shot_window_titles[str(previous)] = "Previous Editor"
    studio._shot_copied_path = str(previous)
    studio.sw_after.set(True)
    studio.sw_ocr_after.set(True)
    scheduled, history_add, toast = Mock(), Mock(), Mock()
    monkeypatch.setattr(root, "after", scheduled)
    monkeypatch.setattr(studio, "_hist_add", history_add)
    monkeypatch.setattr(studio.toast, "show", toast)

    publish = studio_module.publish_new_file
    competitors = []

    def write_partial(_image, target, *args, **kwargs):
        if hasattr(target, "write"):
            target.write(b"incomplete")
        else:
            Path(target).write_bytes(b"incomplete")
        raise OSError("synthetic encoder failure")

    def fail_publish(staged, target):
        if failure == "publish":
            raise PermissionError("synthetic publish failure")
        path = Path(target)
        with path.open("xb") as stream:
            stream.write(b"competing file")
        competitors.append(path)
        return publish(staged, target)

    if failure == "encode":
        monkeypatch.setattr(Image.Image, "save", write_partial)
    else:
        monkeypatch.setattr(studio_module, "publish_new_file", fail_publish)
    error_type = {"encode": OSError, "publish": PermissionError, "collision": FileExistsError}

    with pytest.raises(error_type[failure]):
        studio._save_shot(Image.new("RGB", (10, 8)), window_title="New Editor")

    assert set(directory.iterdir()) == {previous, *competitors}
    assert previous.read_bytes() == b"previous file"
    if failure == "collision":
        assert len(competitors) == 3
        assert all(path.read_bytes() == b"competing file" for path in competitors)
    assert studio._gal_cur == studio._shot_copied_path == str(previous)
    assert studio._shot_window_titles == {str(previous): "Previous Editor"}
    assert studio._shot_caption == (previous.name, (10, 8), True)
    scheduled.assert_not_called()
    history_add.assert_not_called()
    toast.assert_not_called()


def test_shot_copy_switch_is_respected(monkeypatch, tmp_path, make_tk_root):
    """「存完自动复制」原来是个死开关：关掉也照copy。现在必须真的生效且异步执行。"""
    from PIL import Image
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    copied = []
    monkeypatch.setattr(L, "copy_image", lambda img: (copied.append(1), True)[1])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.out_shot = str(tmp_path)
    img = Image.new("RGB", (60, 40), (7, 7, 7))

    app.sw_after.set(False)
    app._save_shot(img)
    for _ in range(15):
        root.update()
        time.sleep(0.02)
    assert copied == [], "开关关掉时不该写剪贴板"

    app.sw_after.set(True)
    app._save_shot(img)
    deadline = time.time() + 2
    while time.time() < deadline and not copied:
        root.update()
        time.sleep(0.02)
    assert copied == [1], "开关打开时应写一次剪贴板"
    root.destroy()


def test_gallery_orders_same_second_shots(monkeypatch, tmp_path, make_tk_root):
    """同一秒连拍（a.png 与 a-1.png）时最新那张要排第一。"""
    import os
    from PIL import Image
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    base = tmp_path / "shot_a.png"
    second = tmp_path / "shot_a-1.png"
    Image.new("RGB", (50, 40), (1, 1, 1)).save(base)
    Image.new("RGB", (50, 40), (2, 2, 2)).save(second)
    stamp = base.stat().st_mtime
    os.utime(second, (stamp, stamp))          # 同一秒，mtime 相同

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.out_shot = str(tmp_path)
    app._thumb_cache = {}
    app._load_gallery()
    names = [os.path.basename(p) for p in app._gal_all]
    assert names[0] == "shot_a-1.png", names
    root.destroy()


def test_save_st_persists_llm_settings(monkeypatch, make_tk_root):
    """LLM 判读的后端 / 端点 / API key 以前根本不写回设置，选了也没用。"""
    import lqa_studio as L

    saved = {}
    monkeypatch.setattr(L, "save_settings", lambda st: saved.update(st))
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.select("settings")

    app.cb_llm_backend.set("openai")
    app.var_llm_ep.set("http://gw.local:9000")
    app.var_llm_key.set("sk-test")
    app.save_st()

    assert saved["llm_backend"] == "openai"
    assert saved["llm_endpoint"] == "http://gw.local:9000"
    assert saved["llm_api_key"] == "sk-test"
    root.destroy()


def test_save_st_surfaces_write_failure(monkeypatch, make_tk_root):
    """设置写不进去时得当场提示，不能静默吞掉。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: False)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()
    app.select("settings")

    seen = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": seen.append((msg, kind)))
    app.save_st()
    assert seen, "保存失败时应当弹出提示"
    assert seen[-1][1] == "err"
    assert "设置" in seen[-1][0]
    root.destroy()


@pytest.mark.parametrize("mode", ["pro", "lite"])
def test_save_settings_preserves_running_state_until_written(studio_root, monkeypatch, tmp_path, mode):
    import json
    from pathlib import Path

    from i18n import get_lang, set_lang

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"))
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", utils.save_settings)
    target = Path(utils.SETTINGS_PATH)
    monkeypatch.setattr(studio_module, "SETTINGS_PATH", str(target))
    assert utils.save_settings(settings)
    original = target.read_bytes()
    previous_lang = get_lang()
    try:
        studio = studio_module.Studio(studio_root)
        assert studio.is_lite is (mode == "lite")
        studio.select("settings")
        studio_root.update()
        model_control = studio.cb_model
        model_control.set("small")
        studio.cb_ui_lang.set("en")
        studio.cb_theme.set("light")
        studio.sw_watch.set(True)
        previous = studio.st.copy()
        shown, rebuild, watch, dirs = Mock(), Mock(), Mock(), Mock()
        monkeypatch.setattr(studio.toast, "show", shown)
        monkeypatch.setattr(studio, "_rebuild_ui", rebuild)
        monkeypatch.setattr(studio, "_apply_watch_setting", watch)
        monkeypatch.setattr(studio, "_dirs", dirs)
        requested = dict(model="small", ui_lang="en", theme="light", watch_enabled=True)
        saved = []
        replace = studio_module.os.replace

        def reject_write(source, destination):
            if destination == str(target):
                saved.append(json.loads(Path(source).read_text(encoding="utf-8")))
                raise PermissionError("synthetic locked settings file")
            return replace(source, destination)

        expected = studio_module.t("msg_settings_save_fail") % studio_module.shorten(str(target), 40)
        with monkeypatch.context() as fault:
            fault.setattr(studio_module.os, "replace", reject_write)
            studio.save_st()
        attempted, = saved
        assert {key: attempted[key] for key in requested} == requested
        assert target.read_bytes() == original
        assert studio.st == previous and get_lang() == previous["ui_lang"]
        assert studio.cb_model is model_control and model_control.get() == "small"
        assert studio.cb_ui_lang.get() == "en" and studio.sw_watch.get()
        rebuild.assert_not_called()
        watch.assert_not_called()
        dirs.assert_not_called()
        shown.assert_called_once_with(expected, "err")

        shown.reset_mock()
        studio.save_st()
        persisted = json.loads(target.read_text(encoding="utf-8"))
        assert {key: persisted[key] for key in requested} == requested
        assert {key: studio.st[key] for key in requested} == requested
        assert get_lang() == "en"
        rebuild.assert_called_once_with()
        watch.assert_called_once_with()
        dirs.assert_called_once_with()
        shown.assert_called_once_with(studio_module.t("msg_visual_applied"), "ok")
    finally:
        set_lang(previous_lang)


def test_open_log_dir_reveals_error_log(monkeypatch, tmp_path, make_tk_root):
    """关于页要有「打开日志目录」，且优先定位到 error.log。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    calls = []
    monkeypatch.setattr(L, "reveal_in_folder", lambda path: calls.append(("reveal", path)))
    monkeypatch.setattr(L, "open_path", lambda path: calls.append(("open", path)))

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    # 没有日志时：建目录并打开它
    app._open_log_dir()
    assert calls[-1][0] == "open"
    assert os.path.isdir(os.path.join(str(tmp_path), "logs"))

    # 有日志时：直接在资源管理器里选中 error.log
    err = os.path.join(str(tmp_path), "logs", "error.log")
    open(err, "w", encoding="utf-8").write("boom")
    app._open_log_dir()
    assert calls[-1] == ("reveal", err)
    root.destroy()


def _batch_app(monkeypatch, make_tk_root):
    import lqa_studio as L
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    root = make_tk_root()
    root.withdraw()
    return L.Studio(root), root


def test_batch_transcribe_skips_bad_file_and_continues(monkeypatch, tmp_path, make_tk_root):
    """一个文件坏了不能把整批带走：后面的继续转，最后报成功/失败数。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    files = []
    for name in ("a.mp4", "bad.mp4", "c.mp4"):
        f = tmp_path / name
        f.write_bytes(b"x")
        files.append(str(f))

    calls = []

    def fake_transcribe(path, sink, **kw):
        calls.append(os.path.basename(path))
        return False if "bad" in path else os.path.splitext(path)[0] + ".txt"

    monkeypatch.setattr(app, "_transcribe", fake_transcribe)
    monkeypatch.setattr(app, "_batch_summary", lambda files, outputs, *a, **k: None)
    app._batch_transcribe_worker(files)

    assert calls == ["a.mp4", "bad.mp4", "c.mp4"], "坏文件后应继续，而不是中断"
    kinds = []
    while not app.q.empty():
        kind, val = app.q.get()
        kinds.append((kind, val))
    toasts = [v for k, v in kinds if k == "toast"]
    assert toasts, "应当有结束提示"
    msg, level = toasts[-1]
    assert level == "err"
    assert "1" in msg and "bad.mp4" in msg
    root.destroy()


def test_batch_transcribe_stops_only_when_cancelled(monkeypatch, tmp_path, make_tk_root):
    """取消（返回 None）才停；而且不冒充「失败」。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    files = []
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        f = tmp_path / name
        f.write_bytes(b"x")
        files.append(str(f))

    calls = []

    def fake_transcribe(path, sink, **kw):
        calls.append(os.path.basename(path))
        return None if "b.mp4" in path else os.path.splitext(path)[0] + ".txt"

    monkeypatch.setattr(app, "_transcribe", fake_transcribe)
    monkeypatch.setattr(app, "_batch_summary", lambda files, outputs, *a, **k: None)
    app._batch_transcribe_worker(files)

    assert calls == ["a.mp4", "b.mp4"], "取消后不应继续"
    toasts = []
    while not app.q.empty():
        kind, val = app.q.get()
        if kind == "toast":
            toasts.append(val)
    assert toasts[-1][1] == "warn", "取消应当报 warn，而不是 err"
    root.destroy()


def test_batch_push_guards_and_reports_failures(monkeypatch, tmp_path, make_tk_root):
    """连点会开两个线程写同一列（图片错位）；失败原因也不能被吞掉。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    L = __import__("lqa_studio")
    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(tmp_path / "logs"))
    app.st["feishu_token"] = "tok"
    app.st["feishu_sheet"] = "sheet"
    app.st["feishu_col"] = "I"

    shots = []
    for name in ("a.png", "b.png"):
        p = tmp_path / name
        p.write_bytes(b"x")
        shots.append(str(p))

    import json as _json

    class _R:
        def __init__(self, ok):
            self.stdout = _json.dumps({"ok": True}) if ok else '{"ok": false}'
            self.stderr = "" if ok else "invalid token"

    def fake_run(cmd, **kw):
        return _R("a.png" in cmd)

    monkeypatch.setattr(L, "run_hidden", fake_run)

    app._batch_worker(shots, 5)
    assert app._push_busy is False, "跑完必须解锁"

    msgs = []
    while not app.q.empty():
        kind, val = app.q.get()
        if kind == "toast":
            msgs.append(val[0])
    assert any("b.png" in m and "invalid token" in m for m in msgs), msgs
    assert "{" not in msgs[0], "别把 stdout 的 JSON 当原因贴给用户"
    assert msgs[-1].startswith("批量插图") and "失败" in msgs[-1]
    log = open(str(tmp_path / "logs" / "push.log"), encoding="utf-8").read()
    assert "I6 b.png -> invalid token" in log
    assert "a.png" not in log, "成功的不该进失败日志"

    # 已在跑时再点：不应开新线程
    app._push_busy = True
    seen = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": seen.append(msg))
    app.var_feishu_row.set("5")
    app._gal_paths = shots
    app._batch_push_feishu()
    assert seen and "还在" in seen[-1]
    app._push_busy = False
    root.destroy()


class _FakeProc:
    """假 ffmpeg 进程：stop_video 只需要 stdin/wait/kill/poll。"""

    def __init__(self):
        import io as _io
        self.stdin = _io.BytesIO()

    def wait(self, timeout=None):
        return 0

    def kill(self):
        return None

    def poll(self):
        return 0


@pytest.fixture
def recording_studio(studio_root, tmp_path, monkeypatch):
    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), out_root=str(tmp_path / "captures"),
                    onboarded=True, watch_enabled=False, video_audio=False,
                    video_copy_path=False, video_open_dir=False)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", lambda _settings: True)
    monkeypatch.setattr(studio_module, "enum_windows", lambda: [])
    monkeypatch.setattr(studio_module, "enum_monitors", lambda: [(0, 0, 2560, 1440)])
    monkeypatch.setattr(studio_module, "virtual_screen", lambda: (0, 0, 2560, 1440))
    monkeypatch.setattr(studio_module, "disk_free", lambda _path: None)
    monkeypatch.setattr(studio_module, "run_click_recorder", lambda *_args: None)
    monkeypatch.setattr(studio_module.Studio, "_pick_video_encoder", lambda _app: "libx264")

    def spawn(command, **_kwargs):
        path = tmp_path / os.path.relpath(command[-1], tmp_path)
        assert path.parent == tmp_path / "captures" / "videos"
        path.write_bytes(bytes(2048))
        process = _FakeProc()
        monkeypatch.setattr(process, "poll", lambda: None)
        return process

    monkeypatch.setattr(studio_module, "popen_hidden", spawn)
    app = studio_module.Studio(studio_root)
    monkeypatch.setattr(app.toast, "show", lambda *_args: None)
    try:
        yield app
    finally:
        for job in studio_root.tk.call("after", "info"):
            studio_root.after_cancel(job)


@pytest.mark.parametrize("next_duration", ["0", "30"])
def test_video_autostop_cannot_stop_the_next_recording(
        recording_studio, monkeypatch, next_duration):
    app = recording_studio
    studio_root = app.root
    monkeypatch.setattr(app, "_vtick", lambda *_args: None)
    timers = []
    original_after = studio_root.after

    def observe_after(delay, callback=None, *args):
        job = original_after(delay, callback, *args)
        if callback == app._auto_stop_timer:
            timers.append((delay, job, callback, args))
        return job

    def click_record():
        app.btn_vid._on_press(None)
        app.btn_vid._on_release(None)

    monkeypatch.setattr(studio_root, "after", observe_after)
    app.cb_autostop.set("10")
    click_record()
    first_process = app.video
    assert first_process is not None
    (first_delay, first_job, first_callback, first_args), = timers
    assert first_delay == 10_000
    assert first_job in studio_root.tk.call("after", "info")

    click_record()
    assert app.video is None and first_process.stdin.getvalue() == b"q"
    app.cb_autostop.set(next_duration)
    click_record()
    second_process = app.video
    assert second_process is not None and second_process is not first_process

    first_callback(*first_args)
    assert app.video is second_process, "A timer from the previous recording stopped the next one"
    assert second_process.stdin.getvalue() == b""
    assert first_job not in studio_root.tk.call("after", "info")
    if next_duration == "0":
        assert len(timers) == 1
        click_record()
    else:
        assert len(timers) == 2
        delay, job, callback, args = timers[-1]
        assert delay == 30_000 and job in studio_root.tk.call("after", "info")
        studio_root.after_cancel(job)
        original_after(0, callback, *args)
        studio_root.update()
    assert app.video is None and second_process.stdin.getvalue() == b"q"


def test_video_monitor_messages_belong_to_the_recording(recording_studio, monkeypatch):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    app = recording_studio
    workers = []
    real_thread = studio_module.threading.Thread

    def thread(*args, **kwargs):
        if kwargs.get("target") == app._vtick:
            worker = (kwargs["target"], kwargs.get("args", ()))
            return SimpleNamespace(start=lambda: workers.append(worker))
        return real_thread(*args, **kwargs)

    def low_disk_messages(worker):
        target, arguments = worker
        with monkeypatch.context() as mocks:
            mocks.setattr(studio_module, "disk_free", lambda _path: 1)
            mocks.setattr(studio_module.time, "sleep", lambda _duration: None)
            target(*arguments)
        messages = []
        while not app.q.empty():
            message = app.q.get_nowait()
            if message[0] in ("vtime", "vsize", "video_stop"):
                messages.append(message)
        return messages

    monkeypatch.setattr(studio_module.threading, "Thread", thread)
    app.cb_autostop.set("0")
    app.start_video()
    old_process = app.video
    assert old_process is not None and len(workers) == 1
    old_messages = low_disk_messages(workers[0])
    assert any(message[0] == "video_stop" for message in old_messages)

    app.stop_video()
    assert old_process.stdin.getvalue() == b"q"
    app.start_video()
    new_process = app.video
    assert new_process is not None and new_process is not old_process and len(workers) == 2
    app.lb_vtimer.configure(text="03:21")
    new_path = app.lb_vpath.cget("text")
    for message in old_messages + low_disk_messages(workers[0]):
        app._handle(message)

    assert app.video is new_process, "A disk warning from the previous recording stopped the next one"
    assert new_process.stdin.getvalue() == b""
    assert app.lb_vtimer.cget("text") == "03:21"
    assert app.lb_vpath.cget("text") == new_path

    new_messages = low_disk_messages(workers[1])
    assert any(message[0] == "video_stop" for message in new_messages)
    for message in new_messages:
        app._handle(message)
    assert app.video is None and new_process.stdin.getvalue() == b"q"
    assert app.lb_vtimer.cget("text") == "00:00"


def test_stop_video_is_idempotent(monkeypatch, tmp_path, make_tk_root):
    """双击停止会进来两次：不能重复提示、重复登记历史、重复起合流线程。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    added = []
    monkeypatch.setattr(L.history, "add",
                        lambda kind, path, text="": added.append((kind, path)))
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append((msg, kind)))
    monkeypatch.setattr(app.host, "winfo_width", lambda: 100)
    monkeypatch.setattr(app.host, "winfo_height", lambda: 100)

    vid = tmp_path / "screen.mp4"
    vid.write_bytes(b"x" * 4096)
    app.video = _FakeProc()
    app.video_path = str(vid)
    app.cap = None
    app._click_stop = None

    app.stop_video()
    app.stop_video()          # 第二次应当直接返回

    assert len(added) == 1, "历史只该登记一次"
    assert len(toasts) == 1 and toasts[0][1] == "ok"
    assert app.video is None
    root.destroy()


def test_stop_video_empty_file_is_not_reported_saved(monkeypatch, tmp_path, make_tk_root):
    """编码器没起来时文件是空的，不能谎报「已保存」并写进历史。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    added = []
    monkeypatch.setattr(L.history, "add",
                        lambda kind, path, text="": added.append((kind, path)))
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append((msg, kind)))

    vid = tmp_path / "empty.mp4"
    vid.write_bytes(b"")
    app.video = _FakeProc()
    app.video_path = str(vid)
    app.cap = None
    app._click_stop = None

    app.stop_video()
    assert added == [], "空录屏不该进历史"
    assert toasts and toasts[-1][1] == "warn", toasts
    root.destroy()


def test_video_highlight_uses_the_recording_directory(studio_app, tmp_path, monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    folder = tmp_path / "captures.mp4"
    folder.mkdir()
    video = folder / "screen.mp4"
    video.write_bytes(b"v" * 2048)
    studio.video, studio.video_path = _FakeProc(), str(video)
    studio.st["click_highlight"] = True
    studio._click_stop = Event()
    studio._clicks = [(0.1, 20, 30), (0.4, 600, 130)]
    studio._rec_box = (10, 20, 320, 180)
    jobs = []
    monkeypatch.setattr(studio_module.threading, "Thread",
                        lambda **options: SimpleNamespace(
                            start=lambda: jobs.append((options["target"], options["args"]))))
    studio.stop_video()

    assert jobs == [(studio._overlay_clicks_bg,
                     (str(video), [(0.1, 10, 10)], str(folder / "screen_hl.mp4")))]
    assert studio._click_stop.is_set() and video.read_bytes() == b"v" * 2048


@pytest.mark.parametrize("scenario", ["both", "highlight_failed", "mux_failed", "keep_raw"])
def test_video_mux_keeps_source_until_highlight_finishes(
        studio_app, tmp_path, monkeypatch, scenario):
    from pathlib import Path
    from subprocess import CompletedProcess
    from threading import Event

    import lqa_studio as studio_module

    studio, _root = studio_app
    video, audio = tmp_path / "screen.mp4", tmp_path / "loop.wav"
    video.write_bytes(b"v" * 2048)
    audio.write_bytes(b"a" * 256)
    studio.video, studio.video_path, studio.cap_path = _FakeProc(), str(video), str(audio)
    studio.cap = Mock(capturing=True, frames=16000)
    studio.st.update(click_highlight=True, keep_raw_video=scenario == "keep_raw")
    studio._click_stop = Event()
    studio._clicks = [(0.1, 45, 45)]
    readers, waits, workers = [], [], []

    class Worker:
        def __init__(self, *, target, args, daemon):
            assert daemon
            self.target, self.args = target, args
            self.finished = False

        def start(self):
            workers.append(self)

        def run(self):
            if not self.finished:
                self.target(*self.args)
                self.finished = True

        def join(self):
            assert self.target == studio._overlay_clicks_bg
            waits.append((video.is_file(), audio.is_file()))
            assert any(event[0] == "video_ready" and event[1][:2] == (str(video), str(final))
                       for event in studio.q.queue)
            self.run()

    def encode(command, **kwargs):
        assert video.read_bytes() == b"v" * 2048
        assert audio.read_bytes() == b"a" * 256
        Path(command[-1]).write_bytes(b"muxed")
        return CompletedProcess(command, int(scenario == "mux_failed"), stderr=b"encoder")

    def highlight(source, clicks, destination, **_style):
        source_path = Path(source)
        readers.append(source_path.is_file())
        if not readers[-1] or scenario == "highlight_failed":
            return source
        Path(destination).write_bytes(b"highlighted")
        return destination

    monkeypatch.setattr(studio_module.threading, "Thread", Worker)
    monkeypatch.setattr(studio_module, "run_hidden", encode)
    monkeypatch.setattr(studio_module, "overlay_clicks", highlight)
    final = tmp_path / "screen_av.mp4"
    studio.stop_video()
    assert {worker.target for worker in workers} == {studio._overlay_clicks_bg, studio._mux}
    assert not readers and video.is_file() and audio.is_file()

    highlighter, = (worker for worker in workers if worker.target == studio._overlay_clicks_bg)
    muxer, = (worker for worker in workers if worker.target == studio._mux)
    muxer.run()
    highlighter.run()

    assert readers == [True]
    raw_remains = scenario in ("keep_raw", "mux_failed")
    assert waits == ([] if raw_remains else [(True, True)])
    assert video.exists() == audio.exists() == raw_remains
    assert final.exists() == (scenario != "mux_failed")
    highlight_path = tmp_path / "screen_hl.mp4"
    assert highlight_path.exists() == (scenario != "highlight_failed")
    if highlight_path.exists():
        assert highlight_path.read_bytes() == b"highlighted"
    expected = video if scenario == "mux_failed" else final
    entry, = studio_module.history.search("", kind="video")
    assert entry[1] == studio.video_path == str(expected)


def test_stop_audio_does_not_block_ui_and_runs_once(monkeypatch, tmp_path, make_tk_root):
    """cap.stop() 会 join 录音线程（最长 15s），不能压在主线程；连点也只处理一次。"""
    import time as _time
    app, root = _batch_app(monkeypatch, make_tk_root)

    class FakeCap:
        def __init__(self):
            self.capturing = True
            self.stopped = 0

        def stop(self):
            _time.sleep(0.4)          # 模拟设备卡住
            self.capturing = False
            self.stopped += 1

    cap = FakeCap()
    app.cap = cap
    app.cap_path = str(tmp_path / "a.wav")
    (tmp_path / "a.wav").write_bytes(b"x" * 64)
    runs = []

    def fake_pipeline(path, *a, **k):
        runs.append(path)
        app._audio_stopping = False

    monkeypatch.setattr(app, "_audio_pipeline", fake_pipeline)

    t0 = _time.time()
    app.stop_audio()
    blocked = _time.time() - t0
    assert blocked < 0.15, "停止录音不能卡住界面（实测 %.2fs）" % blocked

    app.stop_audio()                  # 第二下应被挡住
    deadline = _time.time() + 3
    while app._audio_stopping and _time.time() < deadline:
        _time.sleep(0.02)
    assert len(runs) == 1, "只该处理一次，实际 %d 次" % len(runs)
    assert cap.stopped == 1
    root.destroy()


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize("next_capture", ["unlimited", "timed", "screen"])
def test_audio_autostop_cannot_stop_another_capture(
        studio_root, tmp_path, monkeypatch, mode, next_capture):
    from pathlib import Path
    from types import SimpleNamespace

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "out"),
                    onboarded=True)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings)
    monkeypatch.setattr(studio_module, "save_settings", Mock(return_value=True))
    monkeypatch.setattr(studio_module, "disk_free", lambda _path: None)

    class Capture:
        def __init__(self, *_callbacks):
            self.capturing = False
            self.frames = 16000
            self.stops = 0

        def start(self, path, speaker_name=None):
            Path(path).write_bytes(b"synthetic WAV")
            self.capturing = True
            return "synthetic endpoint"

        def stop(self):
            self.capturing = False
            self.stops += 1

    monkeypatch.setattr(studio_module, "AudioCapture", Capture)
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    monkeypatch.setattr(studio.toast, "show", Mock())
    monkeypatch.setattr(studio, "_load_audio_list", Mock())
    completed = []

    def process(path, *_args):
        completed.append(path)
        studio._audio_stopping = False

    monkeypatch.setattr(studio, "_audio_pipeline", process)
    thread = studio_module.threading.Thread

    def finish_now(*args, **kwargs):
        if kwargs.get("target") == studio._audio_finish:
            return SimpleNamespace(start=lambda: studio._audio_finish(*kwargs["args"]))
        return thread(*args, **kwargs)

    monkeypatch.setattr(studio_module.threading, "Thread", finish_now)
    timers = []
    after = studio_root.after

    def observe_after(delay, callback=None, *args):
        job = after(delay, callback, *args)
        if callback == studio._auto_stop_audio:
            timers.append((delay, job, callback, args))
        return job

    monkeypatch.setattr(studio_root, "after", observe_after)
    studio.cb_a_autostop.set("30")
    studio.start_audio()
    prior, prior_path = studio.cap, studio.cap_path
    (delay, prior_job, callback, args), = timers
    assert delay == 30_000 and prior_job in studio_root.tk.call("after", "info")
    studio.stop_audio()
    assert prior.stops == 1 and completed == [prior_path]

    if next_capture == "screen":
        studio.video = _FakeProc()
        studio.cap, studio.cap_path = Capture(), str(tmp_path / "screen-loop.wav")
        studio.cap.start(studio.cap_path)
    else:
        studio.cb_a_autostop.set("60" if next_capture == "timed" else "0")
        studio.start_audio()
    current, current_path = studio.cap, studio.cap_path
    assert current is not prior and current_path != prior_path
    callback(*args)

    assert current.capturing and current.stops == 0 and completed == [prior_path]
    assert prior_job not in studio_root.tk.call("after", "info")
    if next_capture == "timed":
        delay, job, callback, args = timers[1]
        assert delay == 60_000 and job in studio_root.tk.call("after", "info")
        studio_root.after_cancel(job)
        after(0, callback, *args)
        studio_root.update()
        assert current.stops == 1 and completed == [prior_path, current_path]
    else:
        assert len(timers) == 1
        if next_capture == "screen":
            assert studio.video is not None


@pytest.mark.parametrize(("mode", "scenario"), [
    ("pro", "new_audio"), ("lite", "screen"), ("pro", "manual_stop"),
    ("lite", "device"), ("pro", "disk"), ("lite", "too_short"),
])
def test_audio_error_only_finishes_its_own_recording(
        studio_root, tmp_path, monkeypatch, mode, scenario):
    import wave
    from pathlib import Path
    from types import SimpleNamespace

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "out"),
                    onboarded=True)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings)
    monkeypatch.setattr(studio_module, "save_settings", Mock(return_value=True))
    monkeypatch.setattr(studio_module, "disk_free", lambda _path: None)

    class Capture:
        def __init__(self, _level, _tick, on_error=None):
            self.on_error = on_error
            self.capturing = False
            self.frames = 0

        def start(self, path, speaker_name=None):
            self.frames = 8 if scenario == "too_short" else 1024
            with wave.open(path, "wb") as stream:
                stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                stream.writeframes(b"\x00\x20" * self.frames)
            self.capturing = True
            return "synthetic endpoint"

        def stop(self):
            self.capturing = False

        def fail(self, reason):
            self.capturing = False
            self.on_error(reason)

    monkeypatch.setattr(studio_module, "AudioCapture", Capture)
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    monkeypatch.setattr(studio.toast, "show", Mock())
    monkeypatch.setattr(studio, "_draw_rec_button", Mock())
    monkeypatch.setattr(studio, "_audio_pipeline", Mock())
    thread = studio_module.threading.Thread
    workers = []

    def schedule(*args, **kwargs):
        target = kwargs.get("target")
        if target in (studio._audio_finish, studio._audio_pipeline):
            return SimpleNamespace(start=lambda: workers.append((target, kwargs["args"])))
        return thread(*args, **kwargs)

    monkeypatch.setattr(studio_module.threading, "Thread", schedule)
    studio.cb_a_autostop.set("30")
    studio.start_audio()
    first, path = studio.cap, studio.cap_path
    original = Path(path).read_bytes()
    message = studio_module.DISK_FULL if scenario == "disk" else "test device disconnected"
    if scenario == "manual_stop":
        studio.stop_audio()
        first.fail(message)
    else:
        first.fail(message)
        if scenario == "new_audio":
            studio.start_audio()
        elif scenario == "screen":
            studio.video = _FakeProc()
            studio.cap_path = str(tmp_path / "screen-loop.wav")
            studio.cap = Capture(None, None)
            studio.cap.start(studio.cap_path)
    active = studio.cap
    expected_untouched = scenario in {"new_audio", "screen", "manual_stop"}
    current_label = studio.lb_adev.cget("text")
    studio._draw_rec_button.reset_mock()
    studio.toast.show.reset_mock()
    studio._pump()

    for target, arguments in workers:
        target(*arguments)
    first.fail(message)
    studio._pump()

    expected = [] if scenario in {"new_audio", "screen", "too_short"} else [path]
    assert [call.args[0] for call in studio._audio_pipeline.call_args_list] == expected
    assert len(workers) == len(expected)
    assert Path(path).read_bytes() == original and studio.cap is active
    if expected_untouched:
        studio._draw_rec_button.assert_not_called()
        studio.toast.show.assert_not_called()
        assert studio.lb_adev.cget("text") == current_label
        if scenario != "manual_stop":
            assert active.capturing and active is not first
    else:
        assert studio._audio_stop_job is None
        studio._draw_rec_button.assert_called_once_with(False)
        shown = studio_module.t("msg_audio_disk_stop") if scenario == "disk" else message
        studio.toast.show.assert_called_once_with(studio_module.t("msg_audio_interrupted") % shown,
                                                   "err")


def test_ocr_runs_serially(monkeypatch, tmp_path, make_tk_root):
    """连拍/监听会同时触发多次 OCR：不能真的并发起多个 tesseract。"""
    import threading as _th
    import time as _time
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    peak = {"now": 0, "max": 0}
    lock = _th.Lock()

    class _R:
        returncode = 0
        stdout = "hello"
        stderr = ""

    def fake_run(cmd, **kw):
        with lock:
            peak["now"] += 1
            peak["max"] = max(peak["max"], peak["now"])
        _time.sleep(0.25)
        with lock:
            peak["now"] -= 1
        return _R()

    monkeypatch.setattr(L, "run_hidden", fake_run)
    monkeypatch.setattr(L.history, "update_text", lambda *a, **k: None)

    imgs = []
    for i in range(3):
        p = tmp_path / ("s%d.png" % i)
        p.write_bytes(b"x")
        imgs.append(str(p))

    threads = [_th.Thread(target=app._ocr_worker, args=(p, "eng")) for p in imgs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert peak["max"] == 1, "tesseract 必须排队跑，实测并发 %d" % peak["max"]

    # 同一张图重复请求：第二次直接跳过，不再起进程
    app._do_ocr = app._do_ocr  # 保持原方法
    app._gal_cur = imgs[0]
    assert app._ocr_claim(imgs[0]) is True
    assert app._ocr_claim(imgs[0]) is False, "同一张图不该重复识别"
    app._ocr_release(imgs[0])
    assert app._ocr_claim(imgs[0]) is True
    app._ocr_release(imgs[0])
    root.destroy()


@pytest.mark.parametrize("scenario", ["queued-other", "failed-check", "duplicate-check"])
def test_full_check_matches_only_its_accepted_ocr_request(studio_app, tmp_path, monkeypatch, scenario):
    from pathlib import Path
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    other = tmp_path / "other.png"
    selected = tmp_path / "selected.png"
    library = tmp_path / "synthetic.db"
    for source in (other, selected, library):
        source.touch()
    studio.st["langpack_db"] = str(library)
    studio._gal_cur = str(selected)
    real_thread = studio_module.threading.Thread
    pending = []
    fail_check = scenario == "failed-check"

    def thread_factory(*args, **kwargs):
        if kwargs.get("target") == studio._ocr_worker:
            task_args = kwargs.get("args", ())
            task_kwargs = kwargs.get("kwargs", {})
            return SimpleNamespace(start=lambda: pending.append((task_args, task_kwargs)))
        return real_thread(*args, **kwargs)

    def recognize(command, **kwargs):
        image = Path(command[1])
        if fail_check and image == selected:
            return SimpleNamespace(returncode=1, stdout="", stderr="synthetic OCR failure")
        return SimpleNamespace(returncode=0, stdout=image.stem + " OCR", stderr="")

    def run_next():
        task_args, task_kwargs = pending.pop(0)
        studio._ocr_worker(*task_args, **task_kwargs)

    match = Mock()
    monkeypatch.setattr(studio_module.threading, "Thread", thread_factory)
    monkeypatch.setattr(studio_module, "run_hidden", recognize)
    monkeypatch.setattr(studio, "_ocr_match_worker", match)

    if scenario != "failed-check":
        studio._do_ocr(str(other))
    if scenario == "duplicate-check":
        studio._do_ocr(str(selected))
    studio._do_full_check()
    if scenario == "failed-check":
        studio._do_ocr(str(other))
    assert len(pending) == 2

    run_next()
    match.assert_not_called()
    run_next()
    assert not pending
    if scenario != "queued-other":
        match.assert_not_called()
        fail_check = False
        studio._do_full_check()
        run_next()

    match.assert_called_once_with("selected OCR", str(library), shot_path=str(selected))
    assert selected.with_suffix(".txt").read_text(encoding="utf-8").strip() == "selected OCR"
    assert other.with_suffix(".txt").read_text(encoding="utf-8").strip() == "other OCR"


def test_pump_survives_bad_message_and_logs_it(monkeypatch, tmp_path, make_tk_root):
    """单条消息处理失败不能弄死队列泵，也不能一声不响丢掉。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(tmp_path / "logs"))
    real = app._handle

    def boom(item):
        if item and item[0] == "boom":
            raise ValueError("handler broke")
        return real(item)

    monkeypatch.setattr(app, "_handle", boom)
    app.q.put(("boom", None))
    app.q.put(("status", "still alive"))
    app._pump()

    log = open(str(tmp_path / "logs" / "error.log"), encoding="utf-8").read()
    assert "ui:boom" in log and "handler broke" in log
    # 泵没死：后面的消息照常处理（状态栏已被 "still alive" 覆盖）

    # 同一类错误只提示一次
    before = log.count("ui:boom")
    app.q.put(("boom", None))
    app._pump()
    log2 = open(str(tmp_path / "logs" / "error.log"), encoding="utf-8").read()
    assert log2.count("ui:boom") == before + 1
    root.destroy()


def test_annotate_worker_hands_work_to_main_thread(monkeypatch, tmp_path, make_tk_root):
    """圈注线程不许直接刷新画廊/切图（会抛 main thread is not in main loop）。"""
    from PIL import Image
    import annotate
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    shot = tmp_path / "shot_1.png"
    Image.new("RGB", (80, 60), (20, 20, 24)).save(shot)
    out = tmp_path / "shot_1_annotated.png"

    monkeypatch.setattr(annotate, "annotate_suspicious",
                        lambda img, path, terms: (img, 1, [("Play", [("Start", "开始")])]))
    monkeypatch.setattr(L, "sibling_with_suffix", lambda p, suf: str(out))
    import terminology as term_mod
    # 非空术语表：空表时判读圈注会先拒绝（「没有可疑术语」是假结论）
    monkeypatch.setattr(term_mod, "load_terms", lambda: {"开始": "Start"})

    direct = []
    monkeypatch.setattr(app, "_load_gallery", lambda: direct.append("gallery"))
    monkeypatch.setattr(app, "_show_gal", lambda p: direct.append("show"))

    app._annotate_worker(str(shot))

    kinds = []
    while not app.q.empty():
        kind, val = app.q.get()
        kinds.append((kind, val))
    names = [k for k, _ in kinds]
    assert "gallery_reload" in names and "show_gal" in names, names
    assert direct == [], "线程里直接调用了会碰控件的方法：%r" % direct
    assert out.exists(), "结果图应已落盘"
    root.destroy()


def test_gallery_scan_does_not_stat_each_file(monkeypatch, tmp_path, make_tk_root):
    """画廊扫描改用 scandir：不该再对每个文件调 os.path.getmtime（1500 张要 0.19s）。"""
    from PIL import Image
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    d = tmp_path / "screenshots"
    d.mkdir()
    for i in range(3):
        Image.new("RGB", (40, 24), (30, 30, 34)).save(d / ("shot_%d.png" % i))
    monkeypatch.setattr(app, "out_shot", str(d))

    def boom(path):
        raise AssertionError("不该再逐个 stat：%s" % path)

    monkeypatch.setattr(L.os.path, "getmtime", boom)
    app._load_gallery()
    assert len(app._gal_paths) == 3
    root.destroy()


def test_shot_once_quits_after_saving(monkeypatch, make_tk_root):
    """--shot-once 存完必须退出：原来窗口 withdraw 了、进程一直挂着占单实例锁。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L
    from PIL import Image

    saved = []
    monkeypatch.setattr(app, "_save_shot", lambda img, tag="": saved.append(tag) or "/tmp/x.png")
    monkeypatch.setattr(L, "grab_all", lambda: Image.new("RGB", (40, 30)))
    shown = []
    monkeypatch.setattr(root, "deiconify", lambda: shown.append("deiconify"))

    app._shot_once = True
    app._do_full()
    kinds = []
    while not app.q.empty():
        kinds.append(app.q.get()[0])
    assert saved == [""] and "quit_app" in kinds, kinds
    assert shown == [], "单次退出模式不该再把窗口 show 回来"

    app._shot_once = False
    app._do_full()
    kinds = []
    while not app.q.empty():
        kinds.append(app.q.get()[0])
    assert "quit_app" not in kinds
    assert shown == ["deiconify"]
    root.destroy()


@pytest.mark.parametrize("mode", ["pro", "lite"])
def test_delayed_shot_restarts_the_pending_countdown(studio_root, monkeypatch, mode):
    import lqa_studio as studio_module

    root = studio_root
    monkeypatch.setattr(studio_module, "load_settings",
                        lambda: dict(utils.default_settings(), mode=mode))
    monkeypatch.setattr(studio_module, "save_settings", lambda settings: True)
    studio = studio_module.Studio(root)
    root.update()
    assert studio.is_lite == (mode == "lite")
    button = next(child for child in studio.cb_delay.master.winfo_children()
                  if getattr(child, "_text", None) == studio_module.t("btn_shot_delay"))
    clock_ms = 0
    next_id = 0
    pending = {}
    notices = []
    captures = []

    def after(delay_ms, callback, *args):
        nonlocal next_id
        next_id += 1
        pending[next_id] = (clock_ms + delay_ms, callback, args)
        return next_id

    def advance(target_ms):
        nonlocal clock_ms
        while pending:
            job = min(pending, key=lambda token: pending[token][0])
            scheduled, callback, args = pending[job]
            if scheduled > target_ms:
                break
            del pending[job]
            clock_ms = max(clock_ms, scheduled)
            callback(*args)
        clock_ms = target_ms

    with monkeypatch.context() as fake:
        fake.setattr(root, "after", after)
        fake.setattr(root, "after_cancel", pending.pop)
        fake.setattr(studio_module.time, "monotonic", lambda: clock_ms / 1000)
        fake.setattr(studio, "status", lambda message: notices.append((clock_ms, message)))
        fake.setattr(studio, "shot_full", lambda: captures.append(clock_ms))

        studio.cb_delay.set("1")
        button._cmd()
        advance(500)
        studio.cb_delay.set("3")
        studio._on_hotkey(3)
        advance(3499)
        before_deadline = captures.copy()
        advance(3500)

        assert (before_deadline, captures) == ([], [3500])
        status = studio_module.tr("%d 秒后截图…")
        assert notices == [(0, status % 1), (500, status % 3),
                           (1500, status % 2), (2500, status % 1)]
        assert not pending

        studio.cb_delay.set("1")
        button._cmd()
        clock_ms = 4700
        advance(clock_ms)
        assert captures == [3500, 4700]
        assert not pending


def test_burst_reports_failed_shots(monkeypatch, make_tk_root):
    """连拍里某几张存失败不能照样报「完成 N 张」。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L
    from PIL import Image

    monkeypatch.setattr(L, "grab_all", lambda: Image.new("RGB", (40, 30)))
    calls = {"n": 0}

    def save(img, tag=""):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("磁盘空间不足")
        return "/tmp/x.png"

    monkeypatch.setattr(app, "_save_shot", save)
    # 让 after 立刻执行，好同步跑完整个连拍
    monkeypatch.setattr(root, "after", lambda ms, fn=None: fn() if fn else None)
    monkeypatch.setattr(root, "deiconify", lambda: None)

    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda text, kind="ok": toasts.append((text, kind)))
    app._burst_n = 3
    app._burst_i = 0
    app._burst_fail = []
    app._burst_interval = 0
    app._burst_running = True
    app._burst_next()

    assert toasts, "应当有结束提示"
    msg, level = toasts[-1]
    assert level == "err", (msg, level)
    assert "2" in msg and "1" in msg and "磁盘空间不足" in msg, msg
    root.destroy()


def test_mux_uses_captured_paths_not_live_ones(monkeypatch, tmp_path, make_tk_root):
    """合流跑在后台：用户立刻开录下一段时，不能把新录的声音合进上一段视频。"""
    import subprocess as _sp
    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    old_vid = tmp_path / "screen_a.mp4"
    old_wav = tmp_path / "audio_a.wav"
    old_vid.write_bytes(b"v" * 2048)
    old_wav.write_bytes(b"a" * 2048)
    new_vid = tmp_path / "screen_b.mp4"
    new_wav = tmp_path / "audio_b.wav"
    new_vid.write_bytes(b"v2" * 2048)
    new_wav.write_bytes(b"a2" * 2048)

    class Cap:
        frames = 16000
        name = "audio_a.wav"

        def __init__(self, path):
            self.path = path

        def stop(self):
            # 模拟「合流还没开始，用户已经点了下一段录制」
            app.video_path = str(new_vid)
            app.cap_path = str(new_wav)

    calls = []

    class R:
        returncode = 0
        stdout = b""
        stderr = b""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        # 合流命令形如 [... -y, -i, vid, -i, wav, ..., out]，输出是最后一个参数
        out = cmd[-1]
        assert out.endswith(".mp4"), cmd
        open(out, "wb").write(b"muxed")
        return R()

    monkeypatch.setattr(L, "run_hidden", fake_run)
    monkeypatch.setattr(L.os.path, "exists", lambda p: True)
    monkeypatch.setattr(L.os.path, "getsize", lambda p: 4096)

    app._mux(Cap(str(old_wav)), str(old_vid), str(old_wav))

    assert calls, "应当调用一次合流"
    cmd = calls[0]
    assert str(old_vid) in cmd and str(old_wav) in cmd
    assert str(new_wav) not in cmd and str(new_vid) not in cmd
    # 收尾不能把新录制的路径改掉
    assert app.video_path == str(new_vid)
    assert app.cap_path == str(new_wav)
    root.destroy()


def test_delayed_callbacks_use_their_own_targets(monkeypatch, tmp_path, make_tk_root):
    """after() 里不能读「现在是什么」：60ms/3s 内用户可能已经换了图或换了录音。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    from PIL import Image

    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    Image.new("RGB", (20, 20)).save(a)
    Image.new("RGB", (20, 20)).save(b)

    seen = []
    monkeypatch.setattr(app, "_ocr_worker", lambda path, langs, *, match_after: seen.append(path))
    monkeypatch.setattr(app, "_ocr_claim", lambda path: True)
    monkeypatch.setattr(app, "_ocr_release", lambda path: None)
    app._gal_cur = str(b)
    app._do_ocr(str(a))              # 模拟「存完 A 后 60ms 才轮到」
    assert seen == [str(a)], "自动 OCR 应当认准存下来那张，而不是当前选中的"

    # 录音：旧的那次检查不能对着新录音发警告
    class Cap:
        def __init__(self, capturing=True, frames=0):
            self.capturing = capturing
            self.frames = frames

    old_cap = Cap(capturing=False, frames=0)
    app.cap = Cap(capturing=True, frames=16000)
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append(msg))
    app._check_audio_flow(old_cap)
    assert toasts == [], "换了录音之后，上一次的延时检查应当直接作废"

    # 同一次录音仍然会提醒
    same = Cap(capturing=True, frames=0)
    app.cap = same
    app._check_audio_flow(same)
    assert toasts and "还没采集到音频" in toasts[-1]
    root.destroy()


def test_mux_test_does_not_write_into_repo(monkeypatch, tmp_path, make_tk_root):
    """守住上一条测试的坑：桩里把「-y 的下一个参数」当输出，会写出名为 -i 的文件。"""
    from pathlib import Path

    app, root = _batch_app(monkeypatch, make_tk_root)
    import lqa_studio as L

    vid = tmp_path / "v.mp4"
    wav = tmp_path / "a.wav"
    vid.write_bytes(b"v" * 2048)
    wav.write_bytes(b"a" * 2048)
    seen = []

    class Cap:
        frames = 16000

        def stop(self):
            pass

    class R:
        returncode = 0
        stdout = b""
        stderr = b""

    def fake_run(cmd, **kw):
        seen.append(cmd[-1])
        open(cmd[-1], "wb").write(b"x")
        return R()

    monkeypatch.setattr(L, "run_hidden", fake_run)
    app._mux(Cap(), str(vid), str(wav))
    assert seen and Path(seen[0]).parent == tmp_path and not Path(seen[0]).exists(), seen
    assert (tmp_path / "v_av.mp4").read_bytes() == b"x"
    assert not Path("-i").exists(), "别在仓库根目录写出名叫 -i 的临时文件"
    root.destroy()


@pytest.mark.parametrize(("mode", "scenario"), [
    ("pro", "existing"), ("lite", "late"), ("pro", "parent_suffix"),
])
def test_mux_keeps_occupied_output(studio_root, monkeypatch, tmp_path, mode, scenario):
    from pathlib import Path
    from subprocess import CompletedProcess

    import lqa_studio as studio_module

    monkeypatch.setattr(studio_module, "load_settings",
                        lambda: dict(utils.default_settings(), mode=mode, keep_raw_video=True))
    monkeypatch.setattr(studio_module, "save_settings", lambda settings: True)
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    directory = tmp_path / "output.mp4" if scenario == "parent_suffix" else tmp_path
    directory.mkdir(exist_ok=True)
    video, audio = directory / "screen.mp4", directory / "loop.wav"
    video.write_bytes(b"synthetic video")
    audio.write_bytes(b"synthetic audio")
    occupied = directory / "screen_av.mp4"
    before, merged = b"existing recording", b"merged recording"
    if scenario != "late":
        occupied.write_bytes(before)
    studio.video_path, studio.cap_path = str(video), str(audio)
    outputs = []
    publish = studio_module.publish_new_file

    def encode(command, **kwargs):
        destination = Path(command[-1])
        outputs.append(destination)
        if destination.parent != directory:
            return CompletedProcess(command, 1, stderr=b"incorrect output directory")
        if scenario == "late" and destination == occupied:
            occupied.write_bytes(before)
        destination.write_bytes(merged)
        return CompletedProcess(command, 0, stderr=b"")

    def publish_with_race(staged, target):
        if scenario == "late" and Path(target) == occupied:
            assert not occupied.exists()
            occupied.write_bytes(before)
        return publish(staged, target)

    monkeypatch.setattr(studio_module, "run_hidden", encode)
    monkeypatch.setattr(studio_module, "publish_new_file", publish_with_race)
    studio._mux(Mock(frames=16000), str(video), str(audio))

    assert occupied.read_bytes() == before
    renamed = directory / "screen_av-1.mp4"
    assert renamed.read_bytes() == merged
    assert studio.video_path == str(renamed)
    assert len(outputs) == 1 and outputs[0].parent == directory and not outputs[0].exists()
    assert video.read_bytes() == b"synthetic video" and audio.read_bytes() == b"synthetic audio"


@pytest.mark.parametrize("failure", ["encoder", "timeout", "publish", "empty"])
def test_mux_failure_preserves_sources_and_does_not_publish(
        studio_app, monkeypatch, tmp_path, failure):
    from pathlib import Path
    from subprocess import CompletedProcess, TimeoutExpired

    import lqa_studio as studio_module

    studio, _root = studio_app
    video, audio = tmp_path / "screen.mp4", tmp_path / "loop.wav"
    video.write_bytes(b"synthetic video")
    audio.write_bytes(b"synthetic audio")
    studio.video_path, studio.cap_path = str(video), str(audio)
    studio.st["keep_raw_video"] = False

    def encode(command, **kwargs):
        Path(command[-1]).write_bytes(b"" if failure == "empty" else b"encoder output")
        if failure == "timeout":
            raise TimeoutExpired(command, kwargs["timeout"])
        return CompletedProcess(command, int(failure == "encoder"), stderr=b"test stderr")

    def refuse(staged, target):
        raise PermissionError("simulated publish failure")

    monkeypatch.setattr(studio_module, "run_hidden", encode)
    if failure == "publish":
        monkeypatch.setattr(studio_module, "publish_new_file", refuse)
    studio._mux(Mock(frames=16000), str(video), str(audio))

    assert {path.name for path in tmp_path.iterdir() if path.suffix in (".mp4", ".wav")} == {
        video.name, audio.name}
    assert video.read_bytes() == b"synthetic video" and audio.read_bytes() == b"synthetic audio"
    assert studio.video_path == str(video) and studio.cap_path == str(audio)
    assert any(event[0] == "toast" and event[1][1] == "err" for event in studio.q.queue)


@pytest.mark.parametrize(("outcome", "keep_raw"), [
    ("merged", False), ("merged", True), ("encoder_error", False), ("silent", False),
    ("missing_audio", False), ("cannot_index", False), ("history_cleared", False),
])
def test_recording_history_tracks_saved_video(
        studio_app, monkeypatch, tmp_path, outcome, keep_raw):
    from pathlib import Path
    from subprocess import CompletedProcess
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    video = tmp_path / "video.mp4"
    video.write_bytes(b"v" * 2048)
    audio = tmp_path / "audio.wav"
    if outcome != "missing_audio":
        audio.write_bytes(b"a" * 256)
    occupied, merged = tmp_path / "video_av.mp4", tmp_path / "video_av-1.mp4"
    occupied.write_bytes(b"existing")
    studio.st.update(keep_raw_video=keep_raw, video_copy_path=True)
    studio.video = _FakeProc()
    studio.video_path, studio.cap_path = str(video), str(audio)
    studio.cap = Mock(capturing=True, frames=0 if outcome == "silent" else 16000)
    copied, opened, workers = [], [], []
    monkeypatch.setattr(studio_module, "copy_text", lambda path: copied.append(path) or True)
    monkeypatch.setattr(studio, "_open_any", opened.append)
    monkeypatch.setattr(studio.toast, "show", Mock())
    thread = studio_module.threading.Thread

    def capture_worker(*args, **kwargs):
        if kwargs.get("target") == studio._mux:
            return SimpleNamespace(start=lambda: workers.append(kwargs["args"]))
        return thread(*args, **kwargs)

    def encode(command, **kwargs):
        Path(command[-1]).write_bytes(b"m" * 4096)
        return CompletedProcess(command, int(outcome == "encoder_error"), stderr=b"error")

    monkeypatch.setattr(studio_module.threading, "Thread", capture_worker)
    monkeypatch.setattr(studio_module, "run_hidden", encode)
    studio.stop_video()
    (arguments,) = workers
    prior, = studio_module.history.search("", kind="video")
    assert prior[1:4] == (str(video), video.name, 2048)
    studio.select("history")
    studio._do_history_search()
    studio.lb_hist.selection_set(0)
    if keep_raw:
        studio.select("screen")

    if outcome == "cannot_index":
        previous_writer = studio_module.history._write_with_retry

        def refuse_write(*_args, **_kwargs):
            studio_module.history.LAST_WRITE_ERROR = "simulated history write failure"
            return False

        monkeypatch.setattr(studio_module.history, "_write_with_retry", refuse_write)
    elif outcome == "history_cleared":
        assert studio_module.history.delete_by_path(str(video)) == 1

    current = None
    if outcome == "merged" and keep_raw:
        current = tmp_path / "next.mp4"
        current.write_bytes(b"n" * 2048)
        studio.video_path = str(current)
    studio._mux(*arguments)
    if outcome == "cannot_index":
        monkeypatch.setattr(studio_module.history, "_write_with_retry", previous_writer)
    studio._pump()
    if keep_raw:
        studio.select("history")

    assert occupied.read_bytes() == b"existing"
    complete = outcome in {"merged", "cannot_index", "history_cleared"}
    assert merged.exists() == complete
    if outcome == "history_cleared":
        assert studio_module.history.search("", kind="video") == []
        assert studio._hist_paths == []
    else:
        expected = merged if outcome == "merged" else video
        row, = studio_module.history.search("", kind="video")
        assert row[1:4] == (str(expected), expected.name, 4096 if expected == merged else 2048)
        assert row[4:] == prior[4:]
        assert studio._hist_paths == [str(expected)]
        if not keep_raw:
            assert studio._hist_selected_path(quiet=True) == str(expected)
        studio.lb_hist.selection_set(0)
        studio._open_hist_selected()
        assert opened == [str(expected)]

    assert copied == [str(merged if complete else video)]
    if current is not None:
        assert studio.video_path == str(current) and current.read_bytes() == b"n" * 2048
    else:
        assert studio.video_path == str(merged if complete else video)
    assert video.exists() == (not complete or keep_raw or outcome == "cannot_index")
    assert audio.exists() == (
        outcome in {"cannot_index", "encoder_error"} or keep_raw)
    if outcome == "cannot_index":
        assert any(call.args[1] == "err" for call in studio.toast.show.call_args_list)


def test_recording_history_late_mux_does_not_replace_newer_copied_path(
        studio_app, monkeypatch, tmp_path):
    from pathlib import Path
    from subprocess import CompletedProcess
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    studio.st["video_copy_path"] = True
    older, newer = tmp_path / "older.mp4", tmp_path / "newer.mp4"
    for video in (older, newer):
        video.write_bytes(b"v" * 2048)
    audio = tmp_path / "older.wav"
    audio.write_bytes(b"a" * 256)
    copied, workers = [], []
    monkeypatch.setattr(studio_module, "copy_text", lambda path: copied.append(path) or True)
    monkeypatch.setattr(studio.toast, "show", Mock())
    monkeypatch.setattr(studio_module.threading, "Thread",
                        lambda **options: SimpleNamespace(
                            start=lambda: workers.append(options["args"])))

    def encode(command, **kwargs):
        Path(command[-1]).write_bytes(b"m" * 4096)
        return CompletedProcess(command, 0, stderr=b"")

    monkeypatch.setattr(studio_module, "run_hidden", encode)
    studio.video, studio.video_path, studio.cap_path = _FakeProc(), str(older), str(audio)
    studio.cap = Mock(capturing=True, frames=16000)
    studio.stop_video()
    studio.video, studio.video_path, studio.cap = _FakeProc(), str(newer), None
    studio.stop_video()
    studio._pump()
    assert copied == [str(newer)]

    (arguments,) = workers
    studio._mux(*arguments)
    studio._pump()
    assert copied == [str(newer)] and studio.video_path == str(newer)
    final = tmp_path / "older_av.mp4"
    assert {row[1] for row in studio_module.history.search("", kind="video")} == {
        str(newer), str(final)}


def test_update_flow_is_not_reentrant(monkeypatch, make_tk_root):
    """连点「检查更新」不能开两个下载线程/两个 update.bat。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    started = []
    monkeypatch.setattr(app, "_update_worker",
                        lambda: started.append("worker"))
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append((msg, kind)))

    import threading as _th
    spawned = []
    real_thread = _th.Thread

    class Rec(_th.Thread):
        def __init__(self, *a, **k):
            spawned.append(k.get("target"))
            super().__init__(*a, **k)

    monkeypatch.setattr(_th, "Thread", Rec)

    app._do_update()
    app._do_update()          # 第二次应被挡下
    assert len(spawned) == 1, spawned
    assert toasts and toasts[-1][1] == "warn" and "更新" in toasts[-1][0]

    # 流程结束后应当能再次检查
    app._update_busy = False
    app._do_update()
    assert len(spawned) == 2
    root.destroy()


def test_long_jobs_are_not_reentrant(monkeypatch, make_tk_root):
    """自检/全量扫描/格式检查都是几十秒的任务，连点不能再跑一遍。"""
    import threading as _th
    app, root = _batch_app(monkeypatch, make_tk_root)
    # 让 worker 不自动 finish：finish 时机由测试用 _finish_job 手动控制，
    # 否则 CI 无 langpack_db 时 _scan_worker 秒退触发 finally _finish_job，产生竞态
    import types
    monkeypatch.setattr(app, "_self_check_worker", types.MethodType(lambda self: None, app))
    monkeypatch.setattr(app, "_scan_worker", types.MethodType(lambda self: None, app))
    monkeypatch.setattr(app, "_ph_worker", types.MethodType(lambda self, db: None, app))

    spawned = []
    real_thread = _th.Thread

    class Rec(_th.Thread):
        def __init__(self, *a, **k):
            # 只记 Studio 自己的线程：lark-cli/ffmpeg 的 Popen 也会开线程
            if getattr(k.get("target"), "__self__", None) is app:
                spawned.append(k.get("target"))
            super().__init__(*a, **k)

    monkeypatch.setattr(_th, "Thread", Rec)
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append((msg, kind)))

    # 自检：第一次起线程，第二次被挡
    app._run_self_check()
    app._run_self_check()
    assert len(spawned) == 1, spawned
    assert toasts and toasts[-1][1] == "warn"
    app._finish_job("selfcheck")
    app._run_self_check()
    assert len(spawned) == 2

    # 全量扫描同理
    app._do_scan_all()
    app._do_scan_all()
    assert len(spawned) == 3, spawned
    app._finish_job("scan")

    # 格式检查：需要语言包库，用临时库
    import sqlite3
    import tempfile
    tmp_dir = tempfile.mkdtemp()
    tmp_db = os.path.join(tmp_dir, "lp.db")
    con = sqlite3.connect(tmp_db)
    con.executescript("CREATE TABLE lp (idx TEXT, zh TEXT, en TEXT);")
    con.commit()
    con.close()
    app.st["langpack_db"] = tmp_db
    app._do_ph_check()
    app._do_ph_check()
    assert len(spawned) == 4, spawned
    app._finish_job("ph")

    # 刷新术语表（网络）与判读圈注（tesseract 排队）同样只认一次。
    # 必须把 load_terms 打桩：否则每次跑测试都会真的去拉一遍飞书术语表
    import terminology as _term
    monkeypatch.setattr(_term, "load_terms", lambda force_refresh=False: {"测试": "test"})
    app._jobs_running.add("terms")          # 手动占位：桩太快，等不到它变忙
    before = len(spawned)
    app._refresh_terms()
    assert len(spawned) == before, "任务在跑时不该再起线程"
    app._finish_job("terms")
    app._refresh_terms()                    # 释放后可以正常再起
    assert len(spawned) == before + 1
    app._finish_job("terms")

    from PIL import Image
    shot = os.path.join(str(tmp_dir), "s.png")
    Image.new("RGB", (30, 20)).save(shot)
    app._gal_cur = shot
    app._do_annotate()
    app._do_annotate()
    assert len(spawned) == before + 2, spawned
    app._finish_job("annotate")
    root.destroy()


def test_import_settings_validates_and_applies(monkeypatch, tmp_path, make_tk_root):
    """导入别人的 settings.json：坏值要回落默认，主题/语言要当场生效。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    import json

    cfg = tmp_path / "s.json"
    cfg.write_text(json.dumps({
        "theme": "light", "ui_lang": "en", "ui_scale": "2.0",
        "video_quality": "ultra",          # 非法值
        "beam_size": "abc",                # 类型不对
    }), encoding="utf-8")

    monkeypatch.setattr(app.__class__.__module__ and __import__("lqa_studio").filedialog,
                        "askopenfilename", lambda **kw: str(cfg))
    rebuilt = []
    monkeypatch.setattr(app, "_rebuild_ui", lambda: rebuilt.append("ui"))
    monkeypatch.setattr(app, "_task_busy", lambda: False)
    toasts = []
    monkeypatch.setattr(app.toast, "show", lambda msg, kind="info": toasts.append((msg, kind)))

    app.import_settings()
    assert app.st["theme"] == "light" and app.st["ui_lang"] == "en"
    assert app.st["video_quality"] == "medium", "非法枚举应回落默认"
    assert rebuilt == ["ui"], "换了主题/语言要立刻重建界面"
    assert toasts and toasts[-1][1] == "ok"
    # 导入的语言是英文，提示也是英文
    assert ("无效值" in toasts[-1][0]) or ("invalid values" in toasts[-1][0]), toasts[-1][0]
    root.destroy()


def test_import_settings_does_not_apply_until_saved(studio_app, tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from i18n import get_lang, set_lang
    import lqa_studio as studio_module

    studio, _root = studio_app
    source = tmp_path / "incoming.json"
    output = tmp_path / "imported-output"
    watch_dir = tmp_path / "watched"
    watch_dir.mkdir()
    incoming = dict(theme="light", ui_lang="en", ui_scale="1.25",
                    out_root=str(output), watch_enabled=True, watch_dir=str(watch_dir))
    source.write_text(json.dumps(incoming), encoding="utf-8")
    before = studio.st
    old_output = studio.out_root
    target = Path(utils.SETTINGS_PATH)
    assert utils.save_settings(before)
    original = target.read_bytes()
    monkeypatch.setattr(studio_module, "SETTINGS_PATH", str(target))
    monkeypatch.setattr(studio_module, "save_settings", utils.save_settings)
    monkeypatch.setattr(studio_module.filedialog, "askopenfilename", Mock(return_value=str(source)))
    rebuilt, watch, shown = Mock(), Mock(), Mock()
    monkeypatch.setattr(studio, "_rebuild_ui", rebuilt)
    monkeypatch.setattr(studio, "_task_busy", Mock(return_value=False))
    monkeypatch.setattr(studio, "_apply_watch_setting", watch)
    monkeypatch.setattr(studio.toast, "show", shown)
    original_lang = get_lang()
    replace = studio_module.os.replace

    def reject_write(staged, destination):
        if destination == str(target):
            assert json.loads(Path(staged).read_text(encoding="utf-8"))["ui_lang"] == "en"
            raise PermissionError("synthetic locked settings file")
        return replace(staged, destination)

    try:
        message = studio_module.t("msg_settings_save_fail") % studio_module.shorten(str(target), 40)
        with monkeypatch.context() as fault:
            fault.setattr(studio_module.os, "replace", reject_write)
            studio.import_settings()
        assert target.read_bytes() == original
        assert studio.st is before and get_lang() == original_lang
        assert studio.out_root == old_output and not output.exists()
        watch.assert_not_called()
        rebuilt.assert_not_called()
        shown.assert_called_once_with(message, "err")

        shown.reset_mock()
        studio.import_settings()
        persisted = json.loads(target.read_text(encoding="utf-8"))
        for key, value in incoming.items():
            assert studio.st[key] == persisted[key] == value
        assert get_lang() == "en" and studio.out_root == str(output)
        assert all((output / name).is_dir() for name in ("screenshots", "audio", "videos"))
        watch.assert_called_once_with()
        rebuilt.assert_called_once_with()
        shown.assert_called_once_with(studio_module.t("msg_cfg_imported"), "ok")
    finally:
        set_lang(original_lang)


def test_transcribe_window_setting_is_used(studio_app, monkeypatch, tmp_path):
    """「分块秒数」要真的传给 plan_windows：块越小，停止响应越快。"""
    import lqa_studio as L

    app, _root = studio_app
    app.st["trans_window"] = 6
    seen = {}

    def fake_plan(audio, **kw):
        seen.update(kw)
        return [(0, len(audio))]

    monkeypatch.setattr(L, "plan_windows", fake_plan)
    monkeypatch.setattr(L, "decode_16k", lambda path, cancel=None: __import__("numpy").zeros(16000 * 10, "float32"))
    from types import SimpleNamespace

    monkeypatch.setattr(app, "_get_model", lambda model=None: type("M", (), {
        "transcribe": staticmethod(lambda chunk, **kw: (
            [SimpleNamespace(start=0.0, end=0.5, text="hello")], None))})())
    monkeypatch.setattr(L.history, "update_text", lambda *a, **k: None)

    media = tmp_path / "synthetic.wav"
    assert app._transcribe(str(media), "log_t") == str(media.with_suffix(".txt"))
    assert seen.get("target") == 6.0
    assert seen.get("min_len") == 3.0 and seen.get("max_len") == 12.0
    assert media.with_suffix(".txt").is_file()


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize("segment_count", [0, 1])
def test_transcribe_cancelled_as_final_window_finishes(
        studio_root, tmp_path, monkeypatch, mode, segment_count):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, ui_lang="en")
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    studio = studio_module.Studio(studio_root)
    media = tmp_path / "source.wav"
    previous = media.with_suffix(".txt")
    previous.write_bytes(b"previous transcript\n")
    history_update = Mock()
    monkeypatch.setattr(studio, "_hist_update_text", history_update)
    length = studio_module.SR16
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(length))
    monkeypatch.setattr(studio_module, "plan_windows", lambda audio, **kwargs: [(0, length)])

    def segments():
        if segment_count:
            yield SimpleNamespace(start=0.0, end=0.5, text="final window")
        studio.stop_transcribe()

    model = Mock()
    model.transcribe.side_effect = lambda chunk, **kwargs: (segments(), None)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    assert studio.is_lite == (mode == "lite")
    assert studio._claim_transcribe()

    studio._transcribe_job(str(media))

    model.transcribe.assert_called_once()
    assert not studio._trans_busy
    assert studio._trans_cancel.is_set()
    assert list(tmp_path.glob("source*.txt")) == [previous]
    assert previous.read_bytes() == b"previous transcript\n"
    history_update.assert_not_called()
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    assert ("log_t", studio_module.t("msg_cancel_partial") % segment_count) in messages
    assert [message for message in messages if message[0] == "progress"][-1] == (
        "progress", "log_t", 0)
    assert not any(message[0] in {"txt_path", "edit_t"} for message in messages)


def _mode_app(monkeypatch, mode, make_tk_root):
    """按指定模式建 Studio：Lite 必须没有判读相关控件，Pro 必须有。"""
    import lqa_studio as L
    st = dict(utils.default_settings())
    st["mode"] = mode
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    root = make_tk_root()
    root.withdraw()
    return L.Studio(root), root


def test_lite_mode_has_no_judgment_surfaces(monkeypatch, make_tk_root):
    """Lite 是「四件套」：不能出现语言包页、OCR/标注/术语/LLM 等判读控件。"""
    app, root = _mode_app(monkeypatch, "lite", make_tk_root)
    try:
        assert app.is_lite is True
        assert "lang" not in app.nav and "lang" not in app.pages
        for attr in ("txt_ocr", "cb_ocr_lang", "btn_ann_mode", "sw_llm",
                     "sw_diarize", "lb_langdb", "sw_ocr_after"):
            assert not hasattr(app, attr), "Lite 不应有 %s" % attr
        # 核心四件套仍在
        for key in ("shot", "audio", "screen", "text", "history"):
            assert key in app.pages, "Lite 缺页面 %s" % key
    finally:
        root.destroy()


def test_pro_mode_has_judgment_surfaces(monkeypatch, make_tk_root):
    """Pro 必须保留判读能力，别被 Lite 化的改动误伤。"""
    app, root = _mode_app(monkeypatch, "pro", make_tk_root)
    try:
        assert app.is_lite is False
        assert "lang" in app.nav and "lang" in app.pages
        for attr in ("txt_ocr", "cb_ocr_lang", "btn_ann_mode", "sw_llm",
                     "sw_diarize", "sw_ocr_after"):
            assert hasattr(app, attr), "Pro 缺 %s" % attr
    finally:
        root.destroy()


def test_lite_self_check_skips_judgment_rows(monkeypatch):
    """Lite 自检不该出现语言包库 / 语言包条目 / LLM 判读，避免误导。"""
    import utils as U
    st = U.default_settings()
    st["mode"] = "lite"
    rep = U.self_check_report(st)
    joined = "\n".join(rep)
    assert "语言包库" not in joined
    assert "语言包条目" not in joined
    assert "LLM 判读" not in joined
    st["mode"] = "pro"
    pro = "\n".join(U.self_check_report(st))
    assert "LLM 判读" in pro, "Pro 自检应保留 LLM 检查"


def test_batch_resume_list_tracks_unfinished(monkeypatch, tmp_path, make_tk_root):
    """批量转写取消/失败后，未完成清单要留着，供「续跑」使用。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    try:
        files = []
        for name in ("ok.wav", "bad.wav"):
            f = tmp_path / name
            f.write_bytes(b"x")
            files.append(str(f))
            # ok.wav 已经有 txt（跳过），bad.wav 没有
            if name == "ok.wav":
                (tmp_path / "ok.txt").write_text("done", encoding="utf-8")

        monkeypatch.setattr(app, "_transcribe", lambda p, s, **k: False)  # 全部失败
        monkeypatch.setattr(app, "_batch_summary", lambda files, outputs, *a, **k: None)
        app._batch_transcribe_worker(files)

        pending = getattr(app, "_batch_pending", None)
        assert pending is not None, "应记录未完成清单"
        assert all(not os.path.exists(os.path.splitext(f)[0] + ".txt") for f in pending)
    finally:
        root.destroy()


@pytest.mark.parametrize("has_missing", (False, True))
def test_resume_batch_without_pending_is_safe(monkeypatch, tmp_path, has_missing, make_tk_root):
    """没有待续跑时点「续跑」不能开线程、不能崩。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    try:
        app._batch_pending = [str(tmp_path / "missing.wav")] if has_missing else []
        app._handle(("batch_pending", len(app._batch_pending)))
        spawned = []
        import threading as _th
        real = _th.Thread

        class Rec(_th.Thread):
            def __init__(self, *a, **k):
                spawned.append(k.get("target"))
                super().__init__(*a, **k)

        monkeypatch.setattr(_th, "Thread", Rec)
        app._resume_batch()
        assert spawned == [], "没有待续跑不该起线程"
        assert app._batch_pending == []
        assert app.btn_resume._state == "disabled"
    finally:
        root.destroy()


@pytest.fixture()
def batch_resume_studio(studio_app):
    studio, root = studio_app
    saved_scaling = root.tk.call("tk", "scaling")
    try:
        yield studio
    finally:
        for timer in root.tk.splitlist(root.tk.call("after", "info")):
            root.tk.call("after", "cancel", timer)
        root.tk.call("tk", "scaling", saved_scaling)


@pytest.mark.parametrize("edition", ("pro", "lite"))
def test_batch_resume_button_survives_rebuild(batch_resume_studio, tmp_path, monkeypatch, edition):
    import lqa_studio as app

    studio = batch_resume_studio
    completed = tmp_path / "complete.wav"
    retry = tmp_path / "retry.wav"
    for media in (completed, retry):
        media.write_bytes(b"synthetic audio")
    calls = []

    def transcribe(path, _sink, *, quiet):
        assert quiet
        calls.append(path)
        if path == str(retry) and calls.count(path) == 1:
            return False
        output = (tmp_path / os.path.basename(path)).with_suffix(".txt")
        output.write_text("transcribed", encoding="utf-8")
        return str(output)

    def deliver_resume_events():
        while not studio.q.empty():
            item = studio.q.get_nowait()
            if item[0] == "batch_pending":
                studio._handle(item)

    monkeypatch.setattr(studio, "_transcribe", transcribe)
    monkeypatch.setattr(studio, "_batch_summary", lambda files, outputs, *a, **k: None)
    studio.select("text")
    assert studio.btn_resume._state == "disabled"
    studio._batch_transcribe_worker([str(completed), str(retry)])
    deliver_resume_events()
    assert studio._batch_pending == [str(retry)]
    assert studio.btn_resume._state == "normal"

    studio.st["mode"] = edition
    studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    assert studio.btn_resume._state == "normal"

    with monkeypatch.context() as thread_patch:
        thread_patch.setattr(app.threading, "Thread", lambda target, args, daemon:
                             Mock(start=lambda: target(*args)))
        studio.btn_resume._on_press(None)
        studio.btn_resume._on_release(None)
    deliver_resume_events()
    assert calls == [str(completed), str(retry), str(retry)]
    assert not studio._batch_pending
    assert studio.btn_resume._state == "disabled"


@pytest.mark.parametrize("entry", ["paste", "picker"])
@pytest.mark.parametrize("busy", [False, True])
def test_single_transcribe_claims_before_changing_current_result(
        studio_app, tmp_path, monkeypatch, entry, busy):
    import lqa_studio as studio_module

    studio, _root = studio_app
    current = tmp_path / "current.wav"
    requested = tmp_path / "requested.wav"
    requested.write_bytes(b"synthetic media")
    studio._cur_media = str(current)
    studio.var_path.set(str(requested if entry == "paste" else current))
    entry_text = studio.var_path.get()
    current_result = current.with_suffix(".txt")
    current_result.write_text("current result\n", encoding="utf-8")
    current_txt = str(current_result)
    studio._handle(("edit_t", current_txt))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "current result")
    studio.lb_file.configure(text="current file")
    studio._trans_busy = busy
    studio._trans_cancel.set()
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    monkeypatch.setattr(studio_module.filedialog, "askopenfilename", lambda **kwargs: str(requested))
    worker = Mock()
    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", worker)
        if entry == "paste":
            studio.run_pasted()
        else:
            studio.pick_file()

    assert studio._trans_busy is True
    if busy:
        worker.assert_not_called()
        shown.assert_called_once_with(studio_module.t("msg_transcribe_busy"), "warn")
        assert studio._cur_media == str(current)
        assert studio.var_path.get() == entry_text
        assert studio._txt_edit_target == current_txt
        assert studio.txt_t.get("1.0", "end-1c") == "current result"
        assert studio.lb_file.cget("text") == "current file"
        assert studio._trans_cancel.is_set()
    else:
        worker.assert_called_once_with(
            target=studio._transcribe_job, args=(str(requested), studio.cb_tlang.get()), daemon=True)
        worker.return_value.start.assert_called_once_with()
        shown.assert_not_called()
        assert studio._cur_media == studio.var_path.get() == str(requested)
        assert studio._txt_edit_target is None
        assert studio.txt_t.get("1.0", "end-1c") == ""
        assert requested.name in studio.lb_file.cget("text")
        assert not studio._trans_cancel.is_set()


@pytest.mark.parametrize("edition", ["pro", "lite"])
@pytest.mark.parametrize("outcome", ["cancel", "dialog-error"])
def test_batch_picker_can_retry_after_aborted_selection(
        batch_resume_studio, tmp_path, monkeypatch, edition, outcome):
    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    media = tmp_path / "chosen.wav"
    media.write_bytes(b"synthetic media")
    current_result = tmp_path / "saved.txt"
    current_result.write_text("current transcript\n", encoding="utf-8")
    current = str(current_result)
    pending = [str(tmp_path / "pending.wav")]
    studio._batch_pending = pending
    studio._sync_batch_resume_button()
    studio._handle(("edit_t", current))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "current transcript")
    studio.lb_file.configure(text="current media")

    first = tk.TclError("dialog unavailable") if outcome == "dialog-error" else ()
    picker = Mock(side_effect=[first, (str(media),)])
    shown = Mock()
    worker = Mock()
    monkeypatch.setattr(studio_module.filedialog, "askopenfilenames", picker)
    monkeypatch.setattr(studio.toast, "show", shown)
    studio._cur_media = str(media)

    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", worker)
        studio._batch_transcribe()
        assert not studio._trans_busy
        assert studio._cur_media == str(media)
        assert studio._batch_pending is pending and studio.btn_resume._state == "normal"
        assert studio._txt_edit_target == current
        assert studio.txt_t.get("1.0", "end-1c") == "current transcript"
        assert studio.lb_file.cget("text") == "current media"
        worker.assert_not_called()
        if outcome == "dialog-error":
            shown.assert_called_once_with(
                studio_module.t("msg_batch_picker_fail") % "dialog unavailable", "err")
        else:
            shown.assert_not_called()

        studio._batch_transcribe()
        assert studio._trans_busy
        worker.assert_called_once_with(
            target=studio._batch_transcribe_worker, args=([str(media)], True), daemon=True)
        worker.return_value.start.assert_called_once_with()
        assert studio.txt_t.get("1.0", "end-1c") == "" and studio._txt_edit_target is None
        studio._batch_transcribe()
        assert picker.call_count == 2
        assert shown.call_args.args == (studio_module.t("msg_transcribe_busy"), "warn")


def test_batch_resume_keeps_pending_when_thread_cannot_start(batch_resume_studio, tmp_path, monkeypatch):
    import lqa_studio as app

    studio = batch_resume_studio
    media = tmp_path / "retry.wav"
    media.write_bytes(b"synthetic audio")
    studio._batch_pending = [str(media)]
    studio._handle(("batch_pending", 1))
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    with monkeypatch.context() as thread_patch:
        thread_patch.setattr(app.threading, "Thread", Mock(return_value=Mock(
            start=Mock(side_effect=RuntimeError("thread unavailable")))))
        studio._resume_batch()
    assert studio._batch_pending == [str(media)]
    assert not studio._trans_busy
    assert studio.btn_resume._state == "normal"
    shown.assert_called_once_with(app.t("msg_transcribe_fail") % "thread unavailable", "err")


@pytest.mark.parametrize("edition", ("pro", "lite"))
@pytest.mark.parametrize("stop_when", ("before-first", "between-files"))
def test_batch_stop_does_not_start_next_item(
        batch_resume_studio, tmp_path, monkeypatch, edition, stop_when):
    from pathlib import Path

    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    first, ready, last = (tmp_path / name for name in ("first.wav", "ready.wav", "last.wav"))
    files = [str(media) for media in (first, ready, last)]
    for media in (first, ready, last):
        media.write_bytes(b"synthetic media")
    existing_text = ready.with_suffix(".txt")
    existing_text.write_bytes(b"existing result")
    calls = []

    def transcribe(path, _sink, *, quiet):
        assert quiet
        calls.append(path)
        if studio._trans_cancel.is_set():
            return None
        output = Path(path).with_suffix(".txt")
        output.write_text("synthetic transcript", encoding="utf-8")
        if path == str(first) and stop_when == "between-files":
            studio.stop_transcribe()
        return str(output)

    def drain_events():
        events = []
        while not studio.q.empty():
            event = studio.q.get_nowait()
            events.append(event)
            if event[0] == "batch_pending":
                studio._handle(event)
        return events

    monkeypatch.setattr(studio, "_transcribe", transcribe)
    monkeypatch.setattr(studio, "_open_any", Mock())
    monkeypatch.setattr(studio.toast, "show", Mock())
    assert studio._claim_transcribe()
    if stop_when == "before-first":
        studio.stop_transcribe()
    studio._batch_transcribe_worker(files)
    events = drain_events()
    finished = [str(first)] if stop_when == "between-files" else []
    pending = [str(last)] if finished else [str(first), str(last)]
    assert calls == finished
    assert [message for key, message in events if key == "toast"] == [
        (studio_module.t("msg_batch_cancelled") % (len(finished), len(files)), "warn")]
    assert not any(ready.name in str(event) for event in events if event[0] == "log_t")
    assert studio._batch_pending == pending and studio.btn_resume._state == "normal"
    assert not studio._trans_busy and studio._trans_cancel.is_set()

    calls.clear()
    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", lambda target, args, daemon:
                        Mock(start=lambda: target(*args)))
        studio._resume_batch()
    drain_events()
    assert calls == pending
    assert not studio._trans_busy and not studio._trans_cancel.is_set()
    assert studio._batch_pending == [] and studio.btn_resume._state == "disabled"
    assert existing_text.read_bytes() == b"existing result"


@pytest.mark.parametrize("edition", ("pro", "lite"))
@pytest.mark.parametrize("entry", ("select", "resume"))
def test_batch_transcript_playback_cannot_use_previous_single_file(
        batch_resume_studio, tmp_path, monkeypatch, edition, entry):
    from pathlib import Path
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    studio.select("text")
    root = studio.root
    root.deiconify()
    root.update()
    previous, batch, following = (tmp_path / name for name in ("previous.wav", "batch.wav", "following.wav"))
    for media in (previous, batch, following):
        media.write_bytes(b"synthetic media")

    def transcribe(path, sink, **_kwargs):
        media = Path(path)
        body = f"[120.00-125.00] {media.stem}"
        output = media.with_suffix(".txt")
        output.write_text(body, encoding="utf-8")
        studio.q.put((sink, body))
        studio.q.put(("edit_t", None))
        return str(output)

    def check_playback(path, stem):
        while not studio.q.empty():
            studio._handle(studio.q.get_nowait())
        text = studio.txt_t
        assert text.get("1.0", "end-1c").endswith(f"[120.00-125.00] {stem}\n")
        start, _end = text.tag_ranges("ts")
        text.see(start)
        root.update()
        left, top, width, height = text.bbox(start)
        started.reset_mock()
        shown.reset_mock()
        studio._play_media()
        studio._jump_ts(SimpleNamespace(x=left + width // 2, y=top + height // 2))
        if path is None:
            started.assert_not_called()
            assert [call.args for call in shown.call_args_list] == [
                (studio_module.t("msg_no_media"), "warn")] * 2
        else:
            assert [call.args[0] for call in started.call_args_list] == [
                ["ffplay", "-nodisp", "-autoexit", str(path)],
                ["ffplay", "-nodisp", "-autoexit", "-ss", "120.00", str(path)],
            ]
            shown.assert_not_called()

    started, shown = Mock(), Mock()
    monkeypatch.setattr(studio_module, "popen_hidden", started)
    monkeypatch.setattr(studio.toast, "show", shown)
    monkeypatch.setattr(studio, "_transcribe", transcribe)
    monkeypatch.setattr(studio_module.filedialog, "askopenfilename",
                        Mock(side_effect=[str(previous), str(following)]))
    monkeypatch.setattr(studio_module.filedialog, "askopenfilenames", lambda **_kwargs: (str(batch),))
    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", lambda target, args, daemon:
                        Mock(start=lambda: target(*args)))
        studio.pick_file()
        check_playback(previous, "previous")
        if entry == "select":
            studio._batch_transcribe()
        else:
            studio._batch_pending = [str(batch)]
            studio._resume_batch()
        assert studio.var_path.get() == str(previous)
        check_playback(None, "batch")
        studio.pick_file()
        check_playback(following, "following")


def test_history_filter_rejects_bad_dates_and_export_follows_filter(studio_app, monkeypatch, tmp_path):
    """历史页筛选要可信：坏日期不能静默忽略，导出要跟随当前筛选。"""
    import csv
    from i18n import t
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))

    # 0) 默认无筛选时不能显示「已筛选」（行解包变量会覆盖筛选的 kind）
    studio.var_hist.set("")
    studio.var_hist_from.set("")
    studio.var_hist_to.set("")
    studio._do_history_search()
    assert t("hist_filtered") not in studio.lb_hist_info.cget("text")

    # 1) 非法日期：提示而且要保住原列表（以前被静默忽略，看起来像没筛）
    before = studio.lb_hist.size()
    studio.var_hist_from.set("2026-13-45")
    studio._do_history_search()
    assert shown and "2026-13-45" in shown[-1][0] and shown[-1][1] == "warn"
    assert studio.lb_hist.size() == before

    # 2) 区间反了也要拦
    studio.var_hist_from.set("2026-12-05")
    studio.var_hist_to.set("2026-12-03")
    studio._do_history_search()
    assert shown[-1][1] == "warn" and "晚于" in shown[-1][0]

    # 3) 正常筛选 + 导出跟随筛选
    studio.var_hist_from.set("")
    studio.var_hist_to.set("")
    shot = tmp_path / "one.png"
    shot.write_bytes(b"png")
    wav = tmp_path / "two.wav"
    wav.write_bytes(b"wav")
    L.history.add("shot", str(shot), "从截图来的文本")
    L.history.add("audio", str(wav), "从录音来的文本")

    studio.cb_hist_kind.set(t("nav_audio"))
    studio._do_history_search()
    assert studio.lb_hist.size() == 1
    assert "two.wav" in studio.lb_hist.get(0)
    assert t("hist_filtered") in studio.lb_hist_info.cget("text")

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # 导出落输出目录（安装到 Program Files 时安装目录不可写）
    studio.out_root = str(out_dir)
    studio._export_hist_csv()
    files = list(out_dir.glob("history_*.csv"))
    assert len(files) == 1
    with open(files[0], encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 2, "只应导出被筛选的 1 条"
    assert rows[1][2] == "two.wav"

    # 4) 清除筛选后恢复全量，且不再标「已筛选」
    studio._clear_hist_filters()
    assert studio.lb_hist.size() == 2
    assert studio.var_hist_from.get() == ""
    assert t("hist_filtered") not in studio.lb_hist_info.cget("text")
    root.update()


def test_history_page_fits_min_window(monkeypatch, make_tk_root):
    """最小窗口（1000x700）下历史页不能把列表压成一条缝、把按钮挤出卡片。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    app = L.Studio(root)
    root.geometry("1000x700")
    app.select("history")
    root.update()
    for _ in range(20):
        root.update()
        root.after(15)

    inner = app.lb_hist.master
    card_bottom = inner.winfo_rooty() + inner.winfo_height()
    assert app.lb_hist.winfo_width() > 600, "列表被压窄了：%d" % app.lb_hist.winfo_width()
    for child in inner.winfo_children():
        bottom = child.winfo_rooty() + child.winfo_height()
        assert bottom <= card_bottom + 2, (
            "%s 超出卡片 %d px" % (child.winfo_class(), bottom - card_bottom))
    root.destroy()


def _descendants(w):
    for c in w.winfo_children():
        yield c
        for d in _descendants(c):
            yield d


def test_lang_page_controls_stay_inside_min_window(monkeypatch, make_tk_root):
    """最小窗口里语言包页的按钮/输入框不能伸出窗口（曾被裁成半个按钮）。"""
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.geometry("1000x700")
    app.select("lang")
    root.update()
    for _ in range(20):
        root.update()
        root.after(15)

    rx, ry = root.winfo_rootx(), root.winfo_rooty()
    rw, rh = root.winfo_width(), root.winfo_height()
    bad = []
    for w in _descendants(app.pages["lang"]):
        if not w.winfo_ismapped() or w.winfo_width() <= 1:
            continue
        right = w.winfo_rootx() + w.winfo_width()
        bottom = w.winfo_rooty() + w.winfo_height()
        if right > rx + rw + 1 or bottom > ry + rh + 1:
            bad.append((w.winfo_class(), right - (rx + rw), bottom - (ry + rh)))
    assert not bad, "这些控件伸出了窗口：%r" % bad[:5]
    root.destroy()


def test_history_load_more_pages_through_all_matches(studio_app, monkeypatch, tmp_path):
    """匹配超过 200 条时「加载更多」要能翻到底，且不重复、不丢行。"""
    import lqa_studio as L

    studio, root = studio_app
    failed = []
    for i in range(250):
        p = tmp_path / ("many_%03d.png" % i)
        p.write_bytes(b"x")
        if not L.history.add("shot", str(p)):
            failed.append((i, L.history.take_write_error()))

    assert not failed, "登记失败的条目：%r" % failed[:3]
    assert L.history.count() == 250, (
        "250 条都应写进索引，实际 %d（失败 %d 条）" % (L.history.count(), len(failed)))
    studio._clear_hist_filters()
    assert studio.lb_hist.size() == 200, "首屏应只加载一页"
    assert studio.btn_hist_more.winfo_manager() == "pack", "还有下一页时要露出「加载更多」"
    text = studio.lb_hist_info.cget("text")
    assert "250" in text and "200" in text

    studio._load_more_hist()
    assert studio.lb_hist.size() == 250
    assert len(set(studio._hist_paths)) == 250, "翻页不能出现重复条目"
    assert studio.btn_hist_more.winfo_manager() == "", "翻到底后按钮应收起"
    root.update()


@pytest.mark.parametrize("order", ["created", "size"])
@pytest.mark.parametrize("change", ["insert", "delete-boundary"])
def test_history_paging_survives_background_mutation(studio_app, monkeypatch, tmp_path, order, change):
    from contextlib import closing
    import sqlite3

    import lqa_studio as studio_module

    studio, _root = studio_app
    history = studio_module.history
    monkeypatch.setattr(studio_module, "HIST_PAGE", 2)
    originals = []
    for position in range(5):
        source = tmp_path / f"match_{position}.png"
        source.write_bytes(b"old")
        assert history.add("shot", str(source))
        originals.append(str(source))
    with closing(sqlite3.connect(history.DB_PATH)) as connection, connection:
        connection.execute("UPDATE items SET created=1000")
    expected = originals[::-1]
    studio.var_hist.set("match_")
    if order == "size":
        studio.cb_hist_order.set(studio_module.t("label_sort_size"))
    studio._do_history_search()
    assert studio._hist_paths == expected[:2]
    assert studio.btn_hist_more.winfo_manager() == "pack"
    studio.lb_hist.selection_set(0)

    if change == "insert":
        for name, contents in (("large", b"longer"), ("small", b"x")):
            source = tmp_path / f"match_{name}.png"
            source.write_bytes(contents)
            assert history.add("shot", str(source))
    else:
        assert history.delete_by_path(expected[1], strict=True)
        for path in expected[3:]:
            assert history.delete_by_path(path, strict=True)
        expected = expected[:3]

    studio._load_more_hist()
    if change == "insert":
        assert studio._hist_paths == expected[:4]
        assert studio.btn_hist_more.winfo_manager() == "pack"
        studio._load_more_hist()
    assert studio._hist_paths == expected
    assert studio.lb_hist.curselection() == (0,)
    assert studio.btn_hist_more.winfo_manager() == ""
    assert studio.lb_hist_info.cget("text").startswith(
        studio_module.t("hist_match_count") % len(expected))

    studio._do_history_search()
    actual = history.search("match_", limit=10, order=order)
    assert studio._hist_paths == [row[1] for row in actual[:2]]


def test_history_can_retry_a_page_read_failure(studio_app, monkeypatch, tmp_path):
    import lqa_studio as studio_module

    studio, _root = studio_app
    history = studio_module.history
    monkeypatch.setattr(studio_module, "HIST_PAGE", 1)
    for name in ("older", "newer"):
        assert history.add("shot", str(tmp_path / f"{name}.png"))
    expected = [row[1] for row in history.search("")]
    studio._do_history_search()
    search_page = history.search_page
    fail_once = Mock(side_effect=[None, search_page("", 1, cursor=studio._hist_cursor)])
    monkeypatch.setattr(history, "search_page", fail_once)

    studio._load_more_hist()
    assert studio._hist_paths == expected[:1]
    assert studio.btn_hist_more.winfo_manager() == "pack"
    studio._load_more_hist()
    assert studio._hist_paths == expected
    assert studio.btn_hist_more.winfo_manager() == ""
    first, second = fail_once.call_args_list
    assert first == second


def test_judgment_ledger_export_and_no_clobber(studio_app, monkeypatch, tmp_path):
    """统计台账不该覆盖刚搜出来的译文；台账要能导出 CSV。"""
    import csv
    import lqa_studio as L
    from i18n import t

    studio, root = studio_app
    for i in range(3):
        L.history.add_judgment("idx_%d" % i, "占位符", "{0} 不一致")

    # 结果框里放一段「搜索结果」，点统计台账后不能被顶掉
    studio.txt_lang.configure(state="normal")
    studio.txt_lang.delete("1.0", "end")
    studio.txt_lang.insert("1.0", "SEARCH_RESULT_KEEP")
    studio.txt_lang.configure(state="disabled")

    studio._show_judgment_stats()
    root.update()
    assert "SEARCH_RESULT_KEEP" in studio.txt_lang.get("1.0", "end")

    out = tmp_path / "judgments.csv"
    n = studio._judgment_csv(str(out))
    assert n == 3
    with open(out, encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "idx"
    assert len(rows) == 4, "表头 + 3 行明细"
    root.update()


def test_audio_page_switches_and_history_combo_visible(monkeypatch, make_tk_root):
    """录音页的「自动复制/自动打开」开关与历史结果下拉必须真的能看到。

    它们原来和五个按钮挤在同一行（请求 954px，卡片只有 344–524px），被挤成
    1px：界面上没有、功能等于不存在。
    """
    import lqa_studio as L

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.geometry("1000x700")
    app.select("audio")
    root.update()
    for _ in range(20):
        root.update()
        root.after(15)

    rx, ry = root.winfo_rootx(), root.winfo_rooty()
    rw, rh = root.winfo_width(), root.winfo_height()
    checks = (("自动复制开关", app.sw_auto_copy, 20),
              ("自动打开开关", app.sw_auto_open, 20),
              ("历史结果下拉", app.cb_hist_txt, 60),
              ("最近录音列表", app.audio_list, 100))
    for name, w, min_w in checks:
        assert w.winfo_width() >= min_w, "%s 被挤成 %dpx" % (name, w.winfo_width())
        assert w.winfo_rootx() + w.winfo_width() <= rx + rw + 1, "%s 伸出窗口右侧" % name
        assert w.winfo_rooty() + w.winfo_height() <= ry + rh + 1, "%s 伸出窗口底部" % name
    root.destroy()


def test_ui_scale_capped_to_screen(monkeypatch, make_tk_root):
    """缩放档位大于桌面容量时按上限生效，并记下来给界面提示。"""
    import lqa_studio as L
    from theme import T

    monkeypatch.setattr(L, "virtual_screen", lambda: (0, 0, 1920, 1080))
    root = make_tk_root()
    root.withdraw()
    try:
        L.apply_ui_scale(root, "2.5")
        assert T.scale < 2.5, "1080p 放不下 250%%（需要 2950x2050），必须压下来"
        assert root._ui_scale_capped, "压过之后要记下来，启动时提示用户"
        assert abs(T.scale - 1.24) < 0.03, T.scale
    finally:
        T.set_scale(1.0)
        root.destroy()


def test_gal_page_size_accounts_for_ui_scale():
    """画廊每页张数要按缩放算，否则行尾「更多」被挤出卡片。"""
    import lqa_studio as L

    # 100%：1200px 能放 (1200-46)//78 = 14 张
    assert L.gal_page_size(1200, 1.0) == 14
    # 168%：缩略图 121px、按钮 77px，只能放 (1200-77)//127 = 8 张
    assert L.gal_page_size(1200, 1.68) == 8
    # 太小/未知宽度时给默认值，不要算出 0 张
    assert L.gal_page_size(100, 2.0) == 12
    assert L.gal_page_size(0, 1.0) == 12
    # 上限 24
    assert L.gal_page_size(100000, 1.0) == 24


def test_history_remove_entry_keeps_file(studio_app, monkeypatch, tmp_path):
    """历史页单条移除：只删索引，不删文件；菜单项按类型给出。"""
    import lqa_studio as L
    from i18n import t

    studio, root = studio_app
    p1 = tmp_path / "keep_a.png"
    p1.write_bytes(b"png")
    p2 = tmp_path / "keep_b.wav"
    p2.write_bytes(b"wav")
    L.history.add("shot", str(p1), "ocr text")
    L.history.add("audio", str(p2), "voice text")
    studio._do_history_search()
    assert studio.lb_hist.size() == 2

    # 菜单项：图片有「预览」+「复制内容」，音频没有预览
    shot_labels = [x[0] for x in studio._hist_menu_items(str(p1), True)]
    audio_labels = [x[0] for x in studio._hist_menu_items(str(p2), False)]
    assert t("btn_preview") in shot_labels
    assert t("btn_preview") not in audio_labels
    assert t("btn_copy_content") in shot_labels
    assert t("btn_remove_from_hist") in shot_labels

    # 选中并移除第一条
    studio.lb_hist.selection_set(0)
    removed = studio._hist_paths[0]
    studio._remove_hist_selected()
    assert studio.lb_hist.size() == 1
    assert removed not in [r[1] for r in L.history.search("")]
    assert os.path.exists(removed), "只删索引，文件必须还在"
    root.update()


@pytest.mark.parametrize("outcome", ["rejected", "already-removed", "missing-db"])
def test_history_remove_entry_reports_actual_result(
        studio_app, tmp_path, monkeypatch, outcome):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, root = studio_app
    source = tmp_path / "keep.png"
    source.write_bytes(b"synthetic screenshot")
    path = str(source)
    assert studio_module.history.add("shot", path)
    studio._do_history_search()
    studio.lb_hist.selection_set(0)
    missing_db = tmp_path / "not-present.db"
    if outcome == "missing-db":
        monkeypatch.setattr(studio_module.history, "DB_PATH", str(missing_db))
    else:
        with closing(sqlite3.connect(studio_module.history.DB_PATH)) as connection, connection:
            if outcome == "already-removed":
                connection.execute("DELETE FROM items WHERE path=?", (path,))
            else:
                connection.execute("""
                    CREATE TRIGGER reject_removal BEFORE DELETE ON items
                    BEGIN SELECT RAISE(ABORT, 'synthetic remove rejected'); END
                """)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._remove_hist_selected()

    assert source.read_bytes() == b"synthetic screenshot"
    assert not missing_db.exists()
    if outcome == "already-removed":
        assert studio._hist_paths == []
        assert shown == [(studio_module.t("msg_hist_entry_gone"), "warn")]
    else:
        assert studio._hist_paths == [path]
        assert len(shown) == 1 and shown[0][1] == "err"
        if outcome == "rejected":
            assert studio_module.history.count() == 1
            assert shown[0][0] == studio_module.t("msg_clean_failed") % "synthetic remove rejected"
        else:
            assert shown[0][0].startswith(studio_module.t("msg_clean_failed").split("%s")[0])
    root.update()


@pytest.mark.parametrize("has_readable", [True, False], ids=["partial", "none"])
def test_batch_summary_keeps_readable_transcripts(studio_app, tmp_path, monkeypatch, has_readable):
    import lqa_studio as studio_module

    studio, _root = studio_app
    media = {name: str(tmp_path / (name + ".wav"))
             for name in ("first", "locked", "missing", "blank", "last", "no-output")}
    locked = tmp_path / "locked.txt"
    locked.write_bytes(b"unavailable")
    blank = tmp_path / "blank.txt"
    blank.write_bytes(b"  \r\n")
    outputs = {media["locked"]: str(locked), media["blank"]: str(blank),
               media["missing"]: str(tmp_path / "missing.txt")}
    if has_readable:
        for name, body in (("first", "第一段"), ("last", "最後の行")):
            transcript = tmp_path / (name + ".txt")
            transcript.write_text(body, encoding="utf-8")
            outputs[media[name]] = str(transcript)

    read_text = studio_module.read_text

    def read(path):
        if path == str(locked):
            raise PermissionError("synthetic sharing violation")
        return read_text(path)

    opened = Mock()
    monkeypatch.setattr(studio_module, "read_text", read)
    monkeypatch.setattr(studio, "_open_any", opened)

    studio._batch_summary(list(media.values()), outputs)

    summaries = list(tmp_path.glob("batch_summary_*.txt"))
    messages = list(studio.q.queue)
    if has_readable:
        assert len(summaries) == 1
        summary, = summaries
        assert summary.read_text(encoding="utf-8") == (
            "==== first.wav ====\n第一段\n\n==== last.wav ====\n最後の行\n")
        assert ("txt_path", str(summary)) in messages
        opened.assert_called_once_with(str(summary))
    else:
        assert not summaries
        assert not any(kind == "txt_path" for kind, *_ in messages)
        opened.assert_not_called()
    logs = [entry[1] for entry in messages if entry[0] == "log_t"]
    assert len(logs) == (4 if has_readable else 3)
    assert logs[:3] == [studio_module.t("msg_batch_summary_skipped") % (name + ".wav")
                        for name in ("locked", "missing", "blank")]
    assert locked.read_bytes() == b"unavailable"
    assert blank.read_bytes() == b"  \r\n"


def test_batch_summary_reads_gbk_transcript(studio_app, tmp_path):
    """批量汇总要能读记事本存成 GBK 的转写 txt（以前会 UnicodeDecodeError）。"""
    studio, root = studio_app
    media = tmp_path / "clip_a.wav"
    media.write_bytes(b"wav")
    transcript = media.with_suffix(".txt")
    transcript.write_bytes("中文逐句\r\n第二行".encode("gbk"))
    studio._batch_summary([str(media)], {str(media): str(transcript)})
    summaries = list(tmp_path.glob("batch_summary_*.txt"))
    assert summaries, "应当生成汇总文件"
    body = summaries[0].read_text(encoding="utf-8")
    assert "中文逐句" in body and "第二行" in body
    root.update()


@pytest.mark.parametrize("scenario", ["write", "publish", "collision", "success"])
def test_batch_summary_publishes_only_complete_new_reports(
        studio_app, tmp_path, monkeypatch, scenario):
    from pathlib import Path
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    output = tmp_path / "media"
    output.mkdir()
    media = output / "clip.wav"
    transcript = tmp_path / "saved.txt"
    transcript.write_text("合成转写\n", encoding="utf-8")
    stamp = "20261207_120300"
    monkeypatch.setattr(studio_module, "time", SimpleNamespace(strftime=lambda _: stamp))
    existing = output / ("batch_summary_%s.txt" % stamp)
    existing.write_bytes(b"earlier batch summary")
    target = output / ("batch_summary_%s-1.txt" % stamp)
    expected = "==== clip.wav ====\n合成转写\n"
    opened = Mock()
    monkeypatch.setattr(studio, "_open_any", opened)
    publish_new = studio_module.publish_new_file
    published = []

    def publish(source, destination):
        staged = Path(source)
        assert staged.parent == output and Path(destination) == target
        assert staged.read_text(encoding="utf-8") == expected
        published.append(destination)
        if scenario == "publish":
            raise PermissionError("injected summary publish failure")
        if scenario == "collision":
            target.write_bytes(b"concurrently created summary")
        return publish_new(source, destination)

    monkeypatch.setattr(studio_module, "publish_new_file", publish)
    if scenario == "write":
        make_temp = studio_module.tempfile.NamedTemporaryFile

        def fail_after_partial_write(stream):
            write = stream.write

            def interrupted(data):
                write(data[:4])
                raise OSError("injected summary write failure")

            monkeypatch.setattr(stream, "write", interrupted)
            return stream

        def open_direct(path, mode, **kwargs):
            stream = open(path, mode, **kwargs)
            return fail_after_partial_write(stream) if path == str(target) and mode == "w" else stream

        def open_staged(**kwargs):
            stream = make_temp(**kwargs)
            return fail_after_partial_write(stream) if Path(stream.name).parent == output else stream

        monkeypatch.setattr(studio_module, "open", open_direct, raising=False)
        monkeypatch.setattr(studio_module.tempfile, "NamedTemporaryFile", open_staged)

    studio._batch_summary([str(media)], {str(media): str(transcript)})

    assert existing.read_bytes() == b"earlier batch summary"
    assert published == ([] if scenario == "write" else [str(target)])
    if scenario == "success":
        opened.assert_called_once_with(str(target))
        assert target.read_bytes() == expected.replace("\n", os.linesep).encode("utf-8")
    else:
        opened.assert_not_called()
        if scenario == "collision":
            assert target.read_bytes() == b"concurrently created summary"
        else:
            assert not target.exists()
    assert set(output.iterdir()) == ({existing, target} if scenario in ("collision", "success")
                                      else {existing})
    messages = list(studio.q.queue)
    if scenario == "success":
        assert ("txt_path", str(target)) in messages
    else:
        assert ("txt_path", str(target)) not in messages
        failure = studio_module.tr("汇总失败：%s").split("%s")[0]
        assert any(item[0] == "log_t" and item[1].startswith(failure) for item in messages)


@pytest.mark.parametrize("save_failure", [False, True])
def test_batch_summary_and_resume_use_actual_output_paths(
        studio_app, tmp_path, monkeypatch, save_failure):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    first = tmp_path / "first" / "clip.wav"
    second = tmp_path / "second" / "clip.wav"
    retry = tmp_path / "retry.wav"
    existing = tmp_path / "existing.wav"
    for media in (first, second, retry, existing):
        media.parent.mkdir(exist_ok=True)
        media.write_bytes(b"synthetic media")
    existing.with_suffix(".txt").write_text("already transcribed", encoding="utf-8")
    output = tmp_path / "results"
    output.mkdir()
    studio.st["txt_out_dir"] = str(output)
    calls = []
    samples = {str(first): 1, str(second): 2, str(retry): 3}
    transcripts = {1: "first transcript", 2: "second transcript", 3: "retry transcript"}

    def decode(path, cancel):
        calls.append(path)
        return bytes(samples[path] * studio_module.SR16)

    def recognize(chunk, **kwargs):
        duration = len(chunk) // studio_module.SR16
        return [SimpleNamespace(start=0.0, end=1.0, text=transcripts[duration])], None

    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio, "_get_model", lambda _: SimpleNamespace(transcribe=recognize))
    publish_original = studio_module.publish_new_file
    retry_output = output / "retry.txt"

    def publish(source, target):
        if save_failure and target == str(retry_output):
            raise PermissionError("injected transcript publish failure")
        return publish_original(source, target)

    files = [str(media) for media in (first, existing, second, retry)]
    with monkeypatch.context() as fault:
        fault.setattr(studio_module, "publish_new_file", publish)
        studio._batch_transcribe_worker(files)

    assert calls == [str(first), str(second), str(retry)]
    assert "first transcript" in (output / "clip.txt").read_text(encoding="utf-8")
    assert "second transcript" in (output / "clip-1.txt").read_text(encoding="utf-8")
    summary, = first.parent.glob("batch_summary_*.txt")
    body = summary.read_text(encoding="utf-8")
    assert "already transcribed" in body
    if save_failure:
        assert studio._batch_pending == [str(retry)]
        assert not retry_output.exists()
        assert "retry transcript" not in body
    else:
        assert studio._batch_pending == []
        assert "retry transcript" in body
    assert body.index("first transcript") < body.index("already transcribed")
    assert body.index("already transcribed") < body.index("second transcript")

    if save_failure:
        calls.clear()
        studio._batch_transcribe_worker(studio._batch_pending)
        assert calls == [str(retry)]
        assert studio._batch_pending == []
        assert retry_output.is_file()


@pytest.mark.parametrize(("scenario", "edition"), [
    ("same-stem", "pro"),
    ("existing-ambiguous", "lite"),
    ("shared-output", "pro"),
])
def test_batch_does_not_reuse_unattributed_sidecar(
        batch_resume_studio, tmp_path, monkeypatch, scenario, edition):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")

    first = tmp_path / "clip.wav"
    second = tmp_path / "clip.mp3"
    if scenario == "shared-output":
        output = tmp_path / "shared"
        output.mkdir()
        second = output / second.name
        studio.st["txt_out_dir"] = str(output)
    ready = tmp_path / "ready.wav"
    for media in (first, second, ready):
        media.write_bytes(b"synthetic media")
    ready.with_suffix(".txt").write_text("existing unambiguous result", encoding="utf-8")
    sidecar = second.with_suffix(".txt")
    if scenario == "existing-ambiguous":
        sidecar.write_text("existing ambiguous result", encoding="utf-8")

    calls = []
    durations = {str(first): 1, str(second): 2}
    bodies = {1: "first media only", 2: "second media only"}

    def decode(path, cancel):
        calls.append(path)
        return bytes(durations[path] * studio_module.SR16)

    def recognize(chunk, **kwargs):
        body = bodies[len(chunk) // studio_module.SR16]
        return [SimpleNamespace(start=0.0, end=1.0, text=body)], None

    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio, "_get_model", lambda _: SimpleNamespace(transcribe=recognize))
    monkeypatch.setattr(studio, "_open_any", Mock())
    studio._batch_transcribe_worker([str(first), str(ready), str(second)])

    assert calls == [str(first), str(second)]
    assert studio._batch_pending == []
    summary, = tmp_path.glob("batch_summary_*.txt")
    report = summary.read_text(encoding="utf-8")
    assert report.index(bodies[1]) < report.index("existing unambiguous result") < report.index(bodies[2])
    assert report.count(bodies[1]) == report.count(bodies[2]) == 1
    if scenario == "existing-ambiguous":
        assert sidecar.read_text(encoding="utf-8") == "existing ambiguous result"
        assert "existing ambiguous result" not in report
        assert bodies[1] in sidecar.with_name("clip-1.txt").read_text(encoding="utf-8")
        assert bodies[2] in sidecar.with_name("clip-2.txt").read_text(encoding="utf-8")
    else:
        assert bodies[1] in sidecar.read_text(encoding="utf-8")
        assert bodies[2] in sidecar.with_name("clip-1.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(("old_bytes", "unreadable"), [
    pytest.param(b"", False, id="empty"),
    pytest.param(" \t\r\n\u3000".encode("utf-16"), False, id="blank-utf16"),
    pytest.param(b"previous transcript", True, id="unreadable"),
])
@pytest.mark.parametrize("edition", ("pro", "lite"))
def test_batch_transcribes_unusable_sidecar_without_overwriting_it(
        batch_resume_studio, tmp_path, monkeypatch, edition, old_bytes, unreadable):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    ready = tmp_path / "ready.wav"
    retry = tmp_path / "retry.wav"
    for media in (ready, retry):
        media.write_bytes(b"synthetic media")
    ready_text = "已有转写"
    ready.with_suffix(".txt").write_bytes(ready_text.encode("gbk"))
    sidecar = retry.with_suffix(".txt")
    sidecar.write_bytes(old_bytes)
    decodes = []

    def decode(path, cancel):
        decodes.append(path)
        return bytes(studio_module.SR16)

    model = SimpleNamespace(transcribe=lambda *_args, **kwargs: (
        [SimpleNamespace(start=0.0, end=1.0, text="fresh transcription")], None))
    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio, "_get_model", lambda _name: model)
    monkeypatch.setattr(studio, "_open_any", Mock())

    def open_output(path, mode="r", *args, **kwargs):
        if path == str(sidecar) and mode.startswith("r"):
            raise PermissionError(13, "injected sidecar read failure", path)
        return open(path, mode, *args, **kwargs)

    with monkeypatch.context() as fault:
        if unreadable:
            fault.setattr(utils, "open", open_output, raising=False)
            fault.setattr(utils.io, "open", open_output)
        studio._batch_transcribe_worker([str(ready), str(retry)])

    assert decodes == [str(retry)]
    assert sidecar.read_bytes() == old_bytes
    assert ready.with_suffix(".txt").read_bytes() == ready_text.encode("gbk")
    assert "fresh transcription" in (tmp_path / "retry-1.txt").read_text(encoding="utf-8")
    summary, = tmp_path.glob("batch_summary_*.txt")
    report = summary.read_text(encoding="utf-8")
    assert report.index(ready_text) < report.index("fresh transcription")
    assert studio._batch_pending == []


@pytest.mark.parametrize("unusable", [b"", b" \t\r\n"], ids=["empty", "blank"])
@pytest.mark.parametrize("emptied_during_batch", (False, True))
def test_batch_keeps_unusable_sidecar_pending_after_stop(
        batch_resume_studio, tmp_path, monkeypatch, emptied_during_batch, unusable):
    studio = batch_resume_studio
    interrupted, empty, ready = (tmp_path / name for name in ("first.wav", "empty.wav", "ready.wav"))
    for media in (interrupted, empty, ready):
        media.write_bytes(b"synthetic media")
    sidecar = empty.with_suffix(".txt")
    sidecar.write_bytes(b"initial result" if emptied_during_batch else unusable)
    ready.with_suffix(".txt").write_text("ready result", encoding="utf-8")

    def stop(path, _sink, *, quiet):
        assert quiet and path == str(interrupted)
        if emptied_during_batch:
            sidecar.write_bytes(unusable)
        return None

    monkeypatch.setattr(studio, "_transcribe", stop)
    studio._batch_transcribe_worker([str(interrupted), str(empty), str(ready)])

    assert studio._batch_pending == [str(interrupted), str(empty)]
    assert sidecar.read_bytes() == unusable


@pytest.mark.parametrize("interrupted", [False, None], ids=["failed", "cancelled"])
def test_batch_resume_does_not_accept_completed_siblings_sidecar(
        batch_resume_studio, tmp_path, monkeypatch, interrupted):
    import lqa_studio as studio_module

    studio = batch_resume_studio
    first = tmp_path / "clip.wav"
    second = tmp_path / "clip.mp3"
    for media in (first, second):
        media.write_bytes(b"synthetic media")
    first_result = first.with_suffix(".txt")
    second_result = tmp_path / "clip-1.txt"
    calls = []

    def transcribe(path, _sink, *, quiet):
        assert quiet
        calls.append(path)
        if path == str(first):
            first_result.write_text("first result", encoding="utf-8")
            return str(first_result)
        if calls.count(path) == 1:
            return interrupted
        second_result.write_text("second result", encoding="utf-8")
        return str(second_result)

    monkeypatch.setattr(studio, "_transcribe", transcribe)
    monkeypatch.setattr(studio, "_open_any", Mock())
    studio._batch_transcribe_worker([str(first), str(second)])
    assert calls == [str(first), str(second)]
    assert studio._batch_pending == [str(second)]
    studio._handle(("batch_pending", 1))
    with monkeypatch.context() as thread_patch:
        thread_patch.setattr(studio_module.threading, "Thread", lambda target, args, daemon:
                             Mock(start=lambda: target(*args)))
        studio.btn_resume._on_press(None)
        studio.btn_resume._on_release(None)

    assert calls == [str(first), str(second), str(second)]
    assert studio._batch_pending == []
    assert first_result.read_text(encoding="utf-8") == "first result"
    assert second_result.read_text(encoding="utf-8") == "second result"


def test_lang_result_double_click_opens_big_window(studio_app, monkeypatch):
    """语言包结果框双击要大窗可读（最小窗口里只有 4 行）。"""
    import tkinter as tk
    import lqa_studio as L

    studio, root = studio_app
    # 没有结果时双击什么也不做
    studio.txt_lang.configure(state="normal")
    studio.txt_lang.delete("1.0", "end")
    studio._placeholder(studio.txt_lang, "PH")
    before = len([w for w in root.winfo_children() if w.winfo_class() == "Toplevel"])
    studio._enlarge_lang()
    after = len([w for w in root.winfo_children() if w.winfo_class() == "Toplevel"])
    assert after == before, "占位符状态不该开窗"

    # 有结果时开窗并带上全文
    body = "1234567 | key_a | 中文甲 | English A"
    studio.txt_lang.configure(state="normal")
    studio.txt_lang.delete("1.0", "end")
    studio.txt_lang.insert("1.0", body)
    studio.txt_lang._ph = False
    studio._enlarge_lang()
    root.update()
    tops = [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
    assert len(tops) == before + 1
    texts = [w for w in tops[-1].winfo_children()[0].winfo_children()
             if w.winfo_class() == "Text"]
    assert texts and body in texts[0].get("1.0", "end")
    assert texts[0].cget("wrap") == "word"
    tops[-1].destroy()
    root.update()


def test_ocr_result_double_click_opens_big_window(studio_app):
    """OCR 结果框只有 3 行，双击要大窗可读。"""
    import lqa_studio as L

    studio, root = studio_app
    if studio.is_lite:
        pytest.skip("Lite 没有判读面")
    studio.txt_ocr.configure(state="normal")
    studio.txt_ocr.delete("1.0", "end")
    studio.txt_ocr.insert("1.0", "OCR_LINE_1" + chr(10) + "OCR_LINE_2")
    studio.txt_ocr._ph = False
    before = len([w for w in root.winfo_children() if w.winfo_class() == "Toplevel"])
    studio._enlarge_ocr()
    root.update()
    tops = [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
    assert len(tops) == before + 1
    texts = [w for w in tops[-1].winfo_children()[0].winfo_children()
             if w.winfo_class() == "Text"]
    assert texts and "OCR_LINE_2" in texts[0].get("1.0", "end")
    tops[-1].destroy()
    root.update()


def test_manage_local_terms_deletes_single(studio_app, tmp_path, monkeypatch):
    """点击计数标签打开管理窗，可逐条删除本地术语（不只整表清空）。"""
    import importlib
    import lqa_studio as L

    studio, root = studio_app
    term = importlib.import_module("terminology")
    monkeypatch.setattr(term, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))
    term.add_local_term("魔法", "magic")
    term.add_local_term("城堡", "castle")
    studio._refresh_local_terms()
    assert "2" in studio.lb_local_terms.cget("text")

    studio._manage_local_terms()
    root.update()
    tops = [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
    assert tops, "应当弹出管理窗"
    lists = [w for w in tops[-1].winfo_children()[0].winfo_children()
             if w.winfo_class() == "Listbox"]
    assert lists and lists[0].size() == 2

    # 逐条删除
    n = studio._remove_local_term("魔法")
    assert n == 1
    assert term.load_local_terms() == {"城堡": "castle"}
    assert "1" in studio.lb_local_terms.cget("text")
    tops[-1].destroy()
    root.update()


def _all_desc(w):
    for c in w.winfo_children():
        yield c
        for d in _all_desc(c):
            yield d


def test_text_page_result_actions_visible_at_min_window(monkeypatch, make_tk_root):
    """转写页结果卡的操作按钮不能掉到卡片外。

    原来 9 个按钮挤一行（请求 972px > 卡片 734px），且 Text 先 pack 抢光高度，
    1000x700 下整行「复制全文 / 导出 CSV / 播放」都不可见。
    """
    import lqa_studio as L
    from widgets import Button

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.geometry("1000x700")
    app.select("text")
    root.update()
    assert app.entry_path.master.master is not app.btn_resume.master.master
    assert app.cb_tlang.master.master is app.btn_resume.master.master
    assert app._ph_path == L.t("ph_media_path")
    assert app.lb_hint.cget("text") == L.t("hint_media_path")
    for _ in range(20):
        root.update()
        root.after(15)

    c2 = app.txt_t.master
    bottom = c2.winfo_rooty() + c2.winfo_height()
    for ch in c2.winfo_children():
        assert ch.winfo_rooty() + ch.winfo_height() <= bottom + 2, \
            "%s 掉出结果卡" % ch.winfo_class()
    assert app.txt_t.winfo_height() > 120, "结果框被压得太小"

    labels = [b._text for b in _all_desc(c2) if isinstance(b, Button)]
    for key in ("btn_copy_all", "btn_export_csv", "btn_save_as", "btn_play"):
        assert L.t(key) in labels, "%s 不在结果卡里" % key
    root.destroy()


def test_hist_write_failure_reaches_ui(studio_app, monkeypatch, tmp_path):
    """历史写库失败时，界面要收到一条明确的提示。"""
    import lqa_studio as L

    studio, root = studio_app
    msgs = []
    monkeypatch.setattr(studio.q, "put", lambda item: msgs.append(item))
    monkeypatch.setattr(L.history, "add", lambda *a, **k: False)
    monkeypatch.setattr(L.history, "take_write_error", lambda: "database is locked")
    studio._hist_add("shot", str(tmp_path / "x.png"))
    assert msgs and msgs[-1][0] == "toast"
    assert "database is locked" in msgs[-1][1][0]
    root.update()


def test_ledger_window_has_clear_and_clears(studio_app, monkeypatch):
    """判读台账窗口带「清空台账」，确认后清空统计且不动历史。"""
    import lqa_studio as L
    from widgets import Button
    from tkinter import messagebox

    studio, root = studio_app
    L.history.add("shot", str(studio.out_shot) + "/keep_me.png", "x")
    for i in range(3):
        L.history.add_judgment("idx_%d" % i, "占位符", "x")
    studio._show_judgment_stats()
    root.update()
    # 按标题找台账窗口：首次引导等别的 Toplevel 可能同时存在（CI 上偶发）
    tops = [w for w in root.winfo_children()
            if w.winfo_class() == "Toplevel" and w.title() == L.t("btn_stats")]
    assert tops, [w.title() for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
    labels = [b._text for b in _all_desc(tops[-1]) if isinstance(b, Button)]
    assert L.t("btn_clear_ledger") in labels

    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    assert studio._clear_ledger(tops[-1]) == 3
    assert L.history.judgment_stats()[1] == 0
    assert L.history.count() >= 1, "历史条目不能被动"
    root.update()


def test_recorder_params_localized_and_fit(monkeypatch, make_tk_root):
    """录屏参数栏：质量/高亮颜色要跟界面语言，且第二行不能把开关挤出卡片。"""
    import lqa_studio as L
    from i18n import set_lang

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    set_lang("en")
    app._rebuild_ui()
    root.geometry("1000x700")
    app.select("screen")
    root.update()
    for _ in range(20):
        root.update()
        root.after(15)

    assert list(app.cb_quality["values"]) == ["High", "Medium", "Low"]
    assert app.cb_quality.get() == "Medium"
    assert app.cb_hl_color.get() == "Red"
    app.cb_quality.set("High")
    app.cb_hl_color.set("Green")
    assert L.quality_value(app.cb_quality.get()) == "high"
    assert L.color_value(app.cb_hl_color.get()) == "green"

    c1 = app.pages["screen"].winfo_children()[0]
    for row in c1.inner.winfo_children():
        if row.winfo_class() != "Frame":
            continue
        kids = [k for k in row.winfo_children() if k.winfo_ismapped()]
        if not kids:
            continue
        right = max(k.winfo_rootx() + k.winfo_width() for k in kids)
        assert right <= row.winfo_rootx() + row.winfo_width() + 2, \
            "参数行有控件被挤出卡片（多了 %d px）" % (right - (row.winfo_rootx() + row.winfo_width()))
    root.destroy()


def test_settings_scale_values_follow_language(studio_app):
    """设置页「界面缩放」的 auto 档位要跟着界面语言（曾写死中文）。"""
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    set_lang("en")
    studio._rebuild_ui()
    studio.select("settings")
    root.update()
    assert studio.cb_scale.get() == "Auto (follow system)", studio.cb_scale.get()
    assert "Auto (follow system)" in list(studio.cb_scale["values"])
    studio.cb_scale.set("150%")
    assert L.scale_value(studio.cb_scale.get()) == "1.5"
    assert L.scale_value("Auto (follow system)") == "auto"
    set_lang("zh")
    studio._rebuild_ui()
    assert L.scale_value(L.scale_label("auto")) == "auto"
    root.update()


def test_no_untranslated_chinese_in_english_ui(studio_app):
    """英文界面里不许再出现中文界面文案。

    第 20 轮的审计脚本是靠手工跑的（当时抓到「自动（跟随系统）」和录屏
    质量/颜色下拉），把它固化成用例：遍历八个页面的自绘按钮文案与 Label，
    只允许「语言选择」那一行保留各语言母语写法。
    """
    import re
    from i18n import set_lang
    from widgets import Button

    studio, root = studio_app
    set_lang("en")
    studio._rebuild_ui()
    root.update()

    cjk = re.compile(r"[\u4e00-\u9fff]")
    offenders = []
    for page in PAGES:
        studio.select(page)
        root.update()
        for w in _all_desc(studio.pages[page]):
            try:
                if isinstance(w, Button):
                    if cjk.search(w._text):
                        offenders.append((page, "Button", w._text))
                elif w.winfo_class() in ("Label", "TLabel"):
                    text = str(w.cget("text"))
                    if not cjk.search(text):
                        continue
                    # 语言下拉的提示按惯例用各语言母语写法：中文 / English / 日本語 / 한국어
                    if "English / 日本語" in text:
                        continue
                    offenders.append((page, "Label", text))
            except Exception:
                continue

    # 固定选项下拉（窗口列表、文件名、搜索历史等属于数据，不在此列）：
    # 第 19 轮的「高/中/低」「red/yellow/green」就是漏在这里的
    gui_combos = ("cb_quality", "cb_hl_color", "cb_hl_dur", "cb_scale", "cb_theme",
                  "cb_ui_lang", "cb_mode", "cb_model", "cb_seg", "cb_fps", "cb_res")
    for attr in gui_combos:
        cb = getattr(studio, attr, None)
        if cb is None:
            continue
        try:
            for v in (cb.cget("values") or []):
                if cjk.search(str(v)):
                    offenders.append((attr, "Combo", str(v)))
        except Exception:
            continue
    assert not offenders, "英文界面残留中文：%r" % offenders[:5]
    set_lang("zh")
    root.update()


def test_ctrl_enter_opens_big_text_windows(studio_app):
    """Ctrl+Enter 与双击等效：结果框都能打开大窗（键盘用户没有鼠标）。"""
    import lqa_studio as L

    studio, root = studio_app
    if not studio.is_lite:
        assert studio.txt_ocr.bind("<Control-Return>"), "OCR 结果框应有 Ctrl+Enter"
    assert studio.txt_lang.bind("<Control-Return>"), "语言包结果框应有 Ctrl+Enter"
    root.update()


def _layout_offenders(page_frame, page):
    """收集「子控件超出父 Frame」与「被压成 1px」的控件。"""
    bad = []
    for parent in [page_frame] + list(_all_desc(page_frame)):
        if parent.winfo_class() != "Frame" or not parent.winfo_ismapped():
            continue
        kids = [k for k in parent.winfo_children()
                if k.winfo_manager() in ("pack", "grid", "place")]
        if not kids:
            continue
        px, pw = parent.winfo_rootx(), parent.winfo_width()
        py, ph = parent.winfo_rooty(), parent.winfo_height()
        for k in kids:
            if not k.winfo_ismapped():
                # 页面刚重建/还没 raise 时会有一瞬间未布局，跳过
                continue
            # 被挤成一条缝的控件（历史/录音/转写页都出过）：宽 1px 但还有高度
            if k.winfo_width() <= 1 and k.winfo_height() > 8:
                bad.append((page, "squeezed", k.winfo_class(), 0))
                continue
            if k.winfo_width() <= 1:
                continue
            left = px - k.winfo_rootx()
            right = (k.winfo_rootx() + k.winfo_width()) - (px + pw)
            bottom = (k.winfo_rooty() + k.winfo_height()) - (py + ph)
            if left > 2 or right > 2 or bottom > 2:
                bad.append((page, k.winfo_class(), left, right, bottom))
    return bad


def test_no_control_escapes_its_container(monkeypatch, make_tk_root):
    """八个页面 × 中英文 × 最小窗口：不许有控件被挤出所在行/卡片。

    这类问题已经出现过四次（历史页按钮掉出卡片、录音页开关被挤成 1px、
    转写页整行操作按钮不可见、录屏页颜色下拉被推出），每次都是靠手工
    截图发现。这里把检查固化下来。
    """
    import lqa_studio as L
    from i18n import set_lang

    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    # 画廊缩略图要解码真图（每次重建约 1.8s），布局检查不需要它
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.geometry("1000x700")

    offenders = []
    try:
        for lang in ("zh", "en"):
            set_lang(lang)
            app._rebuild_ui()
            root.geometry("1000x700")
            for page in PAGES:
                app.select(page)
                # 布局在 update() 里同步完成；这里只需让 Tk 把 geometry 算完，
                # 不用每个页面都等上百毫秒（之前这条用例占全量 8%）
                root.update_idletasks()
                root.update()
                offenders.extend(_layout_offenders(app.pages[page], "%s/%s" % (lang, page)))
    finally:
        set_lang("zh")
    assert not offenders, "有控件被挤出容器：%r" % offenders[:6]
    root.destroy()


def test_layout_checker_detects_overflow(make_tk_root):
    """证明上面的布局检查器真的能看到溢出（避免它永远「通过」）。"""
    import tkinter as tk

    root = make_tk_root()
    root.geometry("200x100+50+50")
    frame = tk.Frame(root, width=100, height=40, bg="#000000")
    frame.pack_propagate(False)
    frame.pack()
    # place 不会裁剪：放在 150px 处、宽 60px 的子控件一定会伸出 100px 的父容器
    child = tk.Frame(frame, width=60, height=20, bg="#111111")
    child.place(x=150, y=0, width=60, height=20)
    root.update()
    bad = _layout_offenders(frame, "probe")
    assert bad, "检查器没发现溢出"
    root.destroy()


def test_selfcheck_output_scrolls_and_enlarges(studio_app):
    """自检输出可能二十几行：要有滚动条，双击/Ctrl+Enter 能看全。"""
    import lqa_studio as L

    studio, root = studio_app
    assert studio.txt_check.cget("yscrollcommand"), "自检框应有滚动条"
    assert studio.txt_check.bind("<Control-Return>"), "自检框应支持 Ctrl+Enter 放大"

    studio.txt_check.configure(state="normal")
    studio.txt_check.delete("1.0", "end")
    studio.txt_check.insert("1.0", "CHECK_LINE_A" + chr(10) + "CHECK_LINE_B")
    studio.txt_check._ph = False
    studio.txt_check.configure(state="disabled")
    before = len([w for w in root.winfo_children() if w.winfo_class() == "Toplevel"])
    studio._enlarge_check()
    root.update()
    tops = [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]
    assert len(tops) == before + 1
    texts = [w for w in tops[-1].winfo_children()[0].winfo_children()
             if w.winfo_class() == "Text"]
    assert texts and "CHECK_LINE_B" in texts[0].get("1.0", "end")
    tops[-1].destroy()
    root.update()


def test_judgment_output_is_localized(studio_app, tmp_path, monkeypatch):
    """判读结果行（分数档位/术语/备选）要跟界面语言，不只中文。

    utils.grade_translation() 保持返回中文档位（纯函数、单测断言它），界面用
    grade_label() 翻成当前语言。
    """
    import importlib
    import sqlite3
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    term = importlib.import_module("terminology")
    monkeypatch.setattr(term, "load_terms", lambda *a, **k: {})
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("1001", "k1", "魔法", "magic trick"),
                     ("1002", "k2", "魔法攻击", "magic strike")])
    con.commit()
    con.close()

    def run_once():
        got = []
        monkeypatch.setattr(studio.q, "put", lambda item: got.append(item))
        studio._ocr_match_worker("magic trick", db)
        return got

    set_lang("en")
    got = run_once()
    body = "\n".join(payload[1] for kind, payload in got if kind == "ocr")
    assert "pts" in body and "分" not in body, body
    assert any(g in body for g in ("Fatal", "Must fix", "Acceptable", "Shippable")), body

    set_lang("zh")
    got = run_once()
    body_zh = "\n".join(payload[1] for kind, payload in got if kind == "ocr")
    assert "分·" in body_zh, body_zh
    set_lang("zh")
    root.update()


def test_runtime_text_output_localized(studio_app, monkeypatch, tmp_path):
    """术语比对与格式校验写到日志框的内容要跟界面语言。"""
    import importlib
    import re
    import sqlite3
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    term = importlib.import_module("terminology")
    cjk = re.compile(r"[\u4e00-\u9fff]")

    def run(worker):
        widget = studio.txt_lang
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.configure(state="disabled")
        messages = []
        with monkeypatch.context() as queued:
            queued.setattr(studio.q, "put", messages.append)
            worker()
        for item in messages:
            studio._handle(item)
        return widget.get("1.0", "end-1c")

    monkeypatch.setattr(term, "load_terms", lambda *a, **k: {"魔法": "magic"})
    # 标准中文术语属于数据，会原样显示；这里留空，只验证界面文案
    monkeypatch.setattr(term, "check_terms",
                        lambda line, terms: [("magic", "可疑", ""),
                                             ("castle", "一致", "")])

    def compare_terms():
        token = studio._term_request = object()
        return run(lambda: studio._term_worker("magic castle", token))

    set_lang("en")
    body = compare_terms()
    assert "Suspect" in body and "Match" in body, body
    assert not cjk.search(body), body

    # 格式校验：占位符/换行/首尾空格/长度比四种问题
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "你好%s", "Hello"),                    # 占位符
        ("2", "k2", "两行\n文本", "one line"),             # 换行
        ("3", "k3", " 前后空格 ", "no padding"),           # 首尾空格
        ("4", "k4", "短", "a very very long english"),     # 长度比
    ])
    con.commit()
    con.close()
    body2 = run(lambda: studio._ph_worker(db))
    assert not cjk.search(body2), body2
    assert "missing" in body2 and "newlines" in body2 and "padding" in body2, body2

    set_lang("zh")
    body_zh = compare_terms()
    assert cjk.search(body_zh), "中文界面应显示中文状态"
    set_lang("zh")
    root.update()


@pytest.fixture()
def pending_term_checks(studio_app, tmp_path, monkeypatch):
    from types import SimpleNamespace

    import lqa_studio as studio_module
    import terminology

    studio, _root = studio_app
    exports = tmp_path / "term-exports"
    studio.out_root = str(exports)
    pending = {}
    failing = set()
    # 非空术语表：空表时术语比对会先拒绝（不再给出「(无匹配)」这种假结论）
    monkeypatch.setattr(terminology, "load_terms", lambda: {"测试": "Test"})

    def check(text, _terms):
        if text in failing:
            raise OSError(f"cannot compare {text}")
        return [(text, "一致", "")]

    def defer(*, target, args, daemon):
        return SimpleNamespace(start=lambda: pending.update({args[0]: (target, args)}))

    def start(text):
        studio.txt_term.replace("1.0", "end", text)
        with monkeypatch.context() as threads:
            threads.setattr(studio_module, "threading", SimpleNamespace(Thread=defer))
            studio._do_term_check()

    def finish(text):
        target, args = pending.pop(text)
        messages = []
        with monkeypatch.context() as queued:
            queued.setattr(studio.q, "put", messages.append)
            target(*args)
        for message in messages:
            studio._handle(message)

    monkeypatch.setattr(terminology, "check_terms", check)
    return studio, exports, start, finish, failing


@pytest.mark.parametrize("earlier_first", [True, False])
@pytest.mark.parametrize("earlier_fails", [True, False])
def test_term_comparison_discards_superseded_completion(pending_term_checks, earlier_first,
                                                       earlier_fails):
    import csv

    import lqa_studio as studio_module

    studio, exports, start, finish, failing = pending_term_checks
    older, newer = "Old glossary input", "New glossary input"
    if earlier_fails:
        failing.add(older)
    start(older)
    start(newer)
    if not earlier_first:
        finish(newer)
    status_before = studio.lb_lang_info.cget("text")
    log_before = studio.txt_lang.get("1.0", "end-1c")
    rows_before = getattr(studio, "_term_results", None)
    finish(older)

    assert studio.lb_lang_info.cget("text") == status_before
    assert studio.txt_lang.get("1.0", "end-1c") == log_before
    assert getattr(studio, "_term_results", None) == rows_before
    if earlier_first:
        assert status_before == studio_module.t("msg_term_loading")
        studio._export_term_csv()
        assert not list(exports.glob("*.csv"))
        finish(newer)
    assert studio.lb_lang_info.cget("text") == studio_module.t("msg_ready")
    assert newer in studio.txt_lang.get("1.0", "end-1c")
    assert studio._term_results == [(newer, "一致", newer, "")]
    studio._export_term_csv()
    path, = exports.glob("*.csv")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream))[1:] == [[newer, "一致", newer, ""]]


def test_term_comparison_failure_cannot_export_previous_rows(pending_term_checks, monkeypatch):
    import lqa_studio as studio_module

    studio, exports, start, finish, failing = pending_term_checks
    start("Successful glossary input")
    finish("Successful glossary input")
    assert studio._term_results
    failing.add("Broken glossary input")
    start("Broken glossary input")
    toast = Mock()
    monkeypatch.setattr(studio.toast, "show", toast)
    studio._export_term_csv()
    assert not list(exports.glob("*.csv"))
    finish("Broken glossary input")
    studio._export_term_csv()
    assert not list(exports.glob("*.csv"))
    assert not studio._term_results and toast.call_count == 2
    assert studio.lb_lang_info.cget("text") == studio_module.t("msg_ready")
    assert "cannot compare Broken glossary input" in studio.txt_lang.get("1.0", "end-1c")


def test_format_check_records_repeated_placeholders(studio_app, tmp_path):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, _root = studio_app
    studio.select("lang")
    database = tmp_path / "langpack.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("610001", "repeat-printf", "数据 %s 和 %s", "Data %s"),
            ("610002", "repeat-brace", "{0}、{0}、{1}", "{0}, {1}, {1}"),
            ("610003", "reorder-brace", "{0}、{0}、{1}", "{1}, {0}, {0}"),
        ])
    contents = database.read_bytes()

    studio._ph_worker(str(database))
    while not studio.q.empty():
        studio._handle(studio.q.get_nowait())

    report = studio.txt_lang.get("1.0", "end-1c")
    assert "610001 |" in report and "610002 |" in report and "610003 |" not in report
    assert [(idx, detail) for idx, issue, detail, _created in studio_module.history.judgment_rows()
            if issue == "占位符"] == [
        ("610002", "zh缺:{1} en缺:{0}"),
        ("610001", "zh缺: en缺:%s"),
    ]
    assert database.read_bytes() == contents


def test_format_check_distinguishes_literal_percent_from_placeholder(studio_app, tmp_path):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, _root = studio_app
    database = tmp_path / "langpack.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("610011", "missing-printf", "Name %s", "Name %%s"),
            ("610012", "literal-printf", "Show %%s", "Show s"),
            ("610013", "keep-printf", "Total %%%02d", "Total %02d"),
        ])
    contents = database.read_bytes()

    studio._ph_worker(str(database))
    while not studio.q.empty():
        studio._handle(studio.q.get_nowait())

    report = studio.txt_lang.get("1.0", "end-1c")
    assert "610011 |" in report and "610012 |" not in report and "610013 |" not in report
    assert [(idx, issue, detail) for idx, issue, detail, _created
            in studio_module.history.judgment_rows()] == [("610011", "占位符", "zh缺: en缺:%s")]
    assert database.read_bytes() == contents


def test_gallery_arrow_keys_step_images(studio_app, monkeypatch):
    """截图页 ←/→ 切换画廊图片；在输入框里或别的页面不抢键。"""
    studio, root = studio_app
    paths = ["a.png", "b.png", "c.png"]
    studio._gal_paths = paths
    studio._gal_cur = "b.png"
    shown = []

    def fake_show(p):
        shown.append(p)
        studio._gal_cur = p

    monkeypatch.setattr(studio, "_show_gal", fake_show)

    studio.select("shot")
    root.update()
    assert root.bind("<Right>"), "←/→ 应绑定在根窗口上"
    assert studio._gal_key(1) == "break"
    assert shown == ["c.png"], shown
    assert studio._gal_key(1) == "break"
    assert shown == ["c.png"], "已经在最后一张不应越界"
    studio._gal_key(-1)
    assert shown[-1] == "b.png"

    # 其他页面不响应
    studio.select("history")
    root.update()
    assert studio._gal_key(-1) is None
    studio.select("shot")
    root.update()


def test_pick_langdb_saves_and_updates_both_labels(studio_app, monkeypatch, tmp_path):
    """选中语言包库要立刻落盘，并同时刷新设置页与语言包页两处路径。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "langpack.db"
    con = sqlite3.connect(str(db))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.execute("insert into lp values ('a1', 'k', '中', 'Hello')")
    con.commit()
    con.close()          # 现在选库会当场验一次，空文件会被拒
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)))
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(db))

    studio.pick_langdb()
    assert studio.st["langpack_db"] == str(db)
    assert saved and saved[-1]["langpack_db"] == str(db), "选中后必须写盘，否则重启丢失"
    assert "langpack.db" in studio.lb_langdb.cget("text")
    if hasattr(studio, "lb_langdb_lang"):
        assert "langpack.db" in studio.lb_langdb_lang.cget("text")
    root.update()


@pytest.mark.parametrize("transition", ["lang", "settings", "rebuild"])
def test_lang_search_does_not_export_invisible_results(
        studio_app, monkeypatch, tmp_path, transition):
    import csv
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, root = studio_app
    old_db = tmp_path / "previous.db"
    new_db = tmp_path / "replacement.db"
    old_ids = [str(idx) for idx in range(610001, 610206)]
    new_ids = ["710001"]
    for database, ids in ((old_db, old_ids), (new_db, new_ids)):
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("create table lp (idx text, key text, zh text, en text)")
            connection.executemany("insert into lp values (?,?,?,?)",
                                   [(idx, f"key{idx}", "测试", f"Needle {idx}") for idx in ids])

    copy = Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copy)
    studio.st["langpack_db"] = str(old_db)
    studio.select("lang")
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    assert studio.btn_lang_more.winfo_manager() == "pack"
    studio._copy_lang_idx()
    copy.assert_called_once_with(",".join(old_ids[:200]))
    copy.reset_mock()

    if transition == "rebuild":
        studio._rebuild_ui()
        expected_ids = old_ids
    else:
        studio.select(transition)
        label = studio.lb_langdb_lang if transition == "lang" else studio.lb_langdb
        pick = next(button._cmd for button in label.master.winfo_children()
                    if getattr(button, "_cmd", None) == studio.pick_langdb)
        for choice in ("", old_db.as_posix(), str(new_db)):
            monkeypatch.setattr(studio_module.filedialog, "askopenfilename",
                                lambda selected=choice, **kwargs: selected)
            pick()
            if choice != str(new_db):
                assert studio.btn_lang_more.winfo_manager() == "pack"
                assert [row[0] for row in studio._lang_rows] == old_ids[:200]
        assert studio.st["langpack_db"] == str(new_db)
        assert studio.var_lang.get() == "Needle"
        expected_ids = new_ids
    studio.select("lang")
    root.update()

    studio.out_root = str(tmp_path)
    studio._export_lang_csv()
    assert not list(tmp_path.glob("lang_search_*.csv")), "导出了不属于当前结果的旧查询"
    assert studio.btn_lang_more.winfo_manager() == ""
    assert studio.btn_lang_read._state == "disabled"
    studio.btn_lang_more._cmd()
    studio._copy_lang_idx()
    copy.assert_not_called()
    assert studio.txt_lang._ph
    assert not studio.txt_lang.tag_ranges("lang_idx")

    studio.var_lang.set("Needle")
    studio._do_lang_search()
    studio._copy_lang_idx()
    copy.assert_called_once_with(",".join(expected_ids[:200]))
    studio._export_lang_csv()
    exported, = tmp_path.glob("lang_search_*.csv")
    with exported.open(encoding="utf-8-sig", newline="") as handle:
        assert [row["idx"] for row in csv.DictReader(handle)] == expected_ids


def test_save_st_maps_localized_labels_back(studio_app, monkeypatch):
    """保存设置时，本地化下拉标签要换回存储值（high/green/1.5）。

    这几处 2026-12-03 才从写死中文/英文改成按语言显示，映射写错的话
    设置会存成「高」「Red」这种值，重启后质量/颜色/缩放全部回默认。
    """
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    set_lang("en")
    studio._rebuild_ui()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)))

    studio.cb_quality.set("High")
    studio.cb_hl_color.set("Green")
    studio.cb_scale.set("150%")
    studio.save_st()
    assert studio.st["video_quality"] == "high", studio.st["video_quality"]
    assert studio.st["click_hl_color"] == "green", studio.st["click_hl_color"]
    assert studio.st["ui_scale"] == "1.5", studio.st["ui_scale"]
    assert saved, "save_st 应当写盘"
    assert saved[-1]["video_quality"] == "high"
    set_lang("zh")
    root.update()


def test_lang_search_load_more_pages(studio_app, tmp_path, monkeypatch):
    """下一页从新行开始，且「复制 idx」不遗漏分页处的编号。"""
    import sqlite3
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    expected_ids = [str(idx) for idx in range(610001, 610206)]
    con.executemany("insert into lp values (?,?,?,?)",
                    [(idx, f"k{idx}", f"中文{idx}", f"magic item {idx}.") for idx in expected_ids])
    con.commit()
    con.close()

    monkeypatch.setattr(L, "save_settings", lambda s: True)
    copy = Mock(return_value=True)
    monkeypatch.setattr(L, "copy_text", copy)
    studio.st["langpack_db"] = str(db)
    studio.var_lang.set("magic")
    studio._do_lang_search()
    root.update()

    assert len(studio._lang_rows) == 200
    assert studio.btn_lang_more.winfo_manager() == "pack", "还有下一页要露出「加载更多」"
    text = studio.txt_lang.get("1.0", "end-1c")
    assert text.count("】 item") == 200, "首屏应是 200 行"
    assert [line.split(" | ", 1)[0] for line in text.splitlines()] == expected_ids[:200]
    studio._copy_lang_idx()
    copy.assert_called_once_with(",".join(expected_ids[:200]))
    copy.reset_mock()

    studio.btn_lang_more._cmd()
    root.update()
    assert [row[0] for row in studio._lang_rows] == expected_ids
    text = studio.txt_lang.get("1.0", "end-1c")
    assert text.count("】 item") == 205
    assert studio.btn_lang_more.winfo_manager() == "", "到底后按钮应收起"
    studio._copy_lang_idx()
    assert copy.call_count == 1
    visible_ids = [line.split(" | ", 1)[0] for line in text.splitlines()]
    copied_ids = copy.call_args.args[0].split(",")
    assert (len(visible_ids), len(copied_ids)) == (205, 205)
    assert visible_ids == copied_ids == expected_ids


def test_lang_copy_idx_ignores_numbers_in_search_body(studio_app, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, _root = studio_app
    db = tmp_path / "pack.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("610001", "key-one", "原文\n888888 是正文", "Needle\n999999 | looks | like a row"),
            ("610001", "key-duplicate", "原文", "Needle duplicate"),
            ("610002", "key-two", "原文", "Needle two"),
        ])

    copy = Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copy)
    studio._copy_lang_idx()
    copy.assert_not_called()
    studio.st["langpack_db"] = str(db)
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    body = studio.txt_lang.get("1.0", "end-1c")
    assert "\n888888 是正文" in body and "\n999999 | looks | like a row" in body
    studio._copy_lang_idx()
    copy.assert_called_once_with("610001,610002")

    copy.reset_mock()
    studio._rebuild_ui()
    studio._handle(("log_lang", "777777 | OCR 正文"))
    studio._copy_lang_idx()
    copy.assert_not_called()

    studio.var_lang.set("Needle")
    studio._do_lang_search()
    studio.var_lang.set("Absent")
    studio._do_lang_search()
    studio._copy_lang_idx()
    copy.assert_not_called()


def test_lang_copy_idx_keeps_ids_from_checks_not_log_text(studio_app, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module
    import terminology

    studio, _root = studio_app
    db = tmp_path / "pack.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("610001", "key-one", "查找结果", "Needle"),
            ("620002", "key-two", "原文", "Line\n777777 body"),
        ])
    scan_ids = [str(number) for number in range(630001, 630300)]
    scan_rows = [("610001", "Line\n888888 | body", [("Term", "术语")])]
    scan_rows.extend((idx, "Line", [("Term", "术语")]) for idx in [*scan_ids, "630300"])
    monkeypatch.setattr(terminology, "load_terms", lambda: {})
    monkeypatch.setattr(terminology, "scan_all_terms", lambda *args, **kwargs: scan_rows)
    copy = Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copy)

    studio.st["langpack_db"] = str(db)
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    studio._ph_worker(str(db))
    studio._scan_worker()
    while not studio.q.empty():
        studio._handle(studio.q.get_nowait())
    body = studio.txt_lang.get("1.0", "end-1c")
    assert "620002 |" in body and "630299 |" in body and "630300 |" not in body
    assert "\n777777 body" in body and "\n888888 | body" in body
    studio._handle(("log_lang", "999999 | OCR 正文"))
    studio._copy_lang_idx()
    assert copy.call_count == 1
    copied_ids = copy.call_args.args[0].split(",")
    expected_ids = ["610001", "620002", *scan_ids]
    assert not set(copied_ids) - set(expected_ids)
    assert copied_ids == expected_ids


def test_video_audio_switch_synced_and_saved(studio_app, monkeypatch):
    """录屏页「同时抓声音」与设置页同名开关是同一项设置：同步 + 即时保存。"""
    import lqa_studio as L

    studio, root = studio_app
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)))

    studio.sw_va.set(False)
    studio._set_video_audio(False)
    assert studio.st["video_audio"] is False
    assert studio.sw_va_default.get() is False
    assert saved and saved[-1]["video_audio"] is False

    studio.sw_va_default.set(True)
    studio._set_video_audio(True)
    assert studio.st["video_audio"] is True
    assert studio.sw_va.get() is True
    assert saved[-1]["video_audio"] is True
    root.update()


def test_lang_search_can_filter_hit_column(studio_app, tmp_path, monkeypatch):
    """语言包搜索可按命中的列过滤：查术语时通常只关心英文列。"""
    import sqlite3
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "魔法技巧", "magic trick"),     # 中英都命中
        ("2", "k2", "魔法城堡", "castle"),          # 只有中文命中
        ("3", "k3", "普通物品", "magic wand"),      # 只有英文命中
    ])
    con.commit()
    con.close()

    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)

    studio.var_lang.set("魔法")
    studio.cb_lang_col.set(L.t("label_hit_en"))
    studio._do_lang_search()
    assert [r[0] for r in studio._lang_rows] == [], "英文列没有「魔法」"

    studio.var_lang.set("magic")
    studio.cb_lang_col.set(L.t("label_hit_en"))
    studio._do_lang_search()
    assert sorted(r[0] for r in studio._lang_rows) == ["1", "3"]

    studio.cb_lang_col.set(L.t("label_hit_zh"))
    studio._do_lang_search()
    assert [r[0] for r in studio._lang_rows] == [], "中文列没有 magic（魔法≠magic）"

    studio.var_lang.set("魔法")
    studio._do_lang_search()
    assert sorted(r[0] for r in studio._lang_rows) == ["1", "2"]

    studio.cb_lang_col.set(L.t("label_all"))
    studio._do_lang_search()
    assert sorted(r[0] for r in studio._lang_rows) == ["1", "2"]
    root.update()


def test_lang_col_filter_survives_ui_language_switch(studio_app, tmp_path, monkeypatch):
    """切界面语言后「命中列」必须保留，不能悄悄退回全列。

    2026-12-08 语言包巡检报的 P1：转写途中把界面从简中切成英文，之前选的
    「中文命中」是简中下的文案，切语言后对不上 `t("label_hit_zh")`，
    `lang_col_value` 返回 None，搜索静默按全列跑——于是「只看中文列」的结果里
    混进只在英文列命中的条目。
    """
    import sqlite3
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "魔法技巧", "magic trick"),
        ("2", "k2", "魔法城堡", "castle"),
        ("3", "k3", "普通物品", "magic wand"),
    ])
    con.commit()
    con.close()
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)
    studio.select("lang")
    root.update()

    studio.var_lang.set("magic")
    studio.cb_lang_col.set(L.t("label_hit_zh"))
    studio._do_lang_search()
    assert studio._lang_rows == [], "中文列里没有 magic"
    assert studio._lang_col_sel == "zh"

    try:
        set_lang("en")
        studio.st["ui_lang"] = "en"
        studio._rebuild_ui()
        studio.select("lang")
        root.update()
        assert L.lang_col_value(studio.cb_lang_col.get()) == "zh", \
            "切到英文后列选择丢了：%r" % (studio.cb_lang_col.get(),)

        studio.var_lang.set("magic")
        studio._do_lang_search()
        assert studio._lang_rows == [], \
            "切语言后筛选退回全列，把英文列命中混进来了：%r" % (
                [r[0] for r in studio._lang_rows],)
    finally:
        set_lang("zh")
        studio.st["ui_lang"] = "zh"


def test_term_refresh_without_token_speaks_ui_language(studio_app, monkeypatch):
    """没配飞书 token 时刷新术语表，英/日/韩界面不能弹简中原文。

    巡检报的第 1 条：术语层把中文原因原样交给界面，于是英文界面弹
    「未配置飞书表格 token…」。现在术语层给错误码，界面按 code 翻。
    """
    import lqa_studio as L
    from i18n import set_lang
    import terminology

    studio, root = studio_app

    def no_token(force_refresh=False):
        # 术语层真实行为：不抛，只把原因和错误码记在模块上，返回空表
        terminology.LAST_FETCH_ERROR = (
            "拉取术语表失败：未配置飞书表格 token（设置页填写，或设置环境变量 LQA_TERMS_TOKEN）")
        terminology.LAST_FETCH_ERROR_CODE = "need_token"
        return {}

    monkeypatch.setattr(terminology, "load_terms", no_token)

    def drain():
        msgs = []
        while not studio.q.empty():
            item = studio.q.get()
            if isinstance(item, tuple) and item[0] == "toast":
                msgs.append(item[1])
        return msgs

    try:
        for lang, expect in (("en", "Feishu sheet token"), ("ja", "Feishu"), ("ko", "Feishu")):
            set_lang(lang)
            studio.st["ui_lang"] = lang
            drain()
            studio._term_refresh_worker()
            msgs = drain()
            assert msgs, lang
            text, kind = msgs[-1]
            assert expect in text, (lang, text)
            assert "未配置" not in text, (lang, text)
            assert kind == "err"
    finally:
        set_lang("zh")
        studio.st["ui_lang"] = "zh"


def test_lang_export_buttons_are_distinct_and_fit_korean(studio_app):
    """三个导出按钮不能都叫「导出 CSV」，韩文长标签也不能被缩成 8px 字。

    巡检第 3 条：术语扫描结果、全量扫描结果共用同一个「导出 CSV」，
    「导出本地术语」还错叫「导出更新建议」；韩文标签放进 96px 的按钮会被缩字。
    """
    from i18n import set_lang, t
    from widgets import Button

    studio, root = studio_app
    keys = ("btn_export_term_check", "btn_export_scan_csv",
            "btn_export_local", "btn_export_result")
    try:
        set_lang("ko")
        studio.st["ui_lang"] = "ko"
        studio._rebuild_ui()
        studio.select("lang")
        root.update()
        labels = [t(k) for k in keys]
        assert len(set(labels)) == len(labels), labels

        seen = {}

        def walk(w):
            for child in w.winfo_children():
                if isinstance(child, Button):
                    seen[child._text] = child
                walk(child)

        walk(studio.pages["lang"])
        for label in labels:
            assert label in seen, (label, sorted(seen)[:8])
            button = seen[label]
            assert button._fs == button._base_fs, (label, button._fs, button._base_fs)
    finally:
        set_lang("zh")
        studio.st["ui_lang"] = "zh"


def test_lite_mode_hint_mentions_transcription():
    """巡检第 5 条：英文/日文/韩文的 Lite 说明漏了「转写」这项核心能力。"""
    from i18n import STRINGS
    for lang, word in (("en", "transcription"), ("ja", "文字起こし"), ("ko", "전사")):
        text = STRINGS[lang]["hint_mode"]
        assert word in text, (lang, text)


def test_lang_col_pick_without_search_survives_language_switch(studio_app, tmp_path, monkeypatch):
    """只选了「中文命中」还没搜索，切界面语言重建后这次选择也不能丢。

    巡检复验：先搜过再切语言能保住筛选；只选不搜（真实路径：转写途中切语言并保存）
    就丢了，切回后搜英文词会返回只在英文列命中的条目。
    """
    import sqlite3
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "魔法技巧", "silver sword"),
        ("2", "k2", "银色钥匙", "silent key"),
    ])
    con.commit()
    con.close()
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)
    studio.select("lang")
    root.update()

    studio.var_lang.set("")                     # 还没搜索
    studio.cb_lang_col.set(L.t("label_hit_zh"))
    studio._on_lang_col_pick()
    assert studio._lang_col_sel == "zh"

    try:
        set_lang("en")
        studio.st["ui_lang"] = "en"
        studio._rebuild_ui()
        studio.select("lang")
        root.update()
        studio.var_lang.set("silver")
        studio._do_lang_search()
        assert studio._lang_rows == [], \
            "只选不搜后切语言，筛选仍丢失：%r" % ([r[0] for r in studio._lang_rows],)
    finally:
        set_lang("zh")
        studio.st["ui_lang"] = "zh"


def test_language_change_while_busy_keeps_one_language(studio_app, monkeypatch):
    """转写中切界面语言并保存：不能出现「英文标题 + 中文按钮」。

    有任务在跑时不会重建界面，旧实现却已经把运行语言切过去了，页头按新语言画、
    页面内容还是旧语言。现在忙时保持旧语言，设置照常保存，下次启动生效。
    """
    import lqa_studio as L
    from i18n import get_lang

    studio, root = studio_app
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    title_before = studio.lb_title.cget("text")
    studio._trans_busy = True
    try:
        studio.cb_ui_lang.set("en")
        studio.save_st()
        assert get_lang() == "zh", "忙时不该切运行语言"
        assert studio.lb_title.cget("text") == title_before
        assert studio.st["ui_lang"] == "en", "用户的选择仍要保存"
    finally:
        studio._trans_busy = False
        studio.st["ui_lang"] = "zh"
        root.update()


@pytest.mark.parametrize(("language", "short_eta", "long_eta"), [
    ("zh", "剩约 18s", "剩约 160:25"),
    ("en", "ETA 18s", "ETA 160:25"),
    ("ja", "残り約 18s", "残り約 160:25"),
    ("ko", "18s 남음", "160:25 남음"),
])
@pytest.mark.parametrize(("sink", "widget_suffix"), [
    ("log_t", "t"), ("log_watch_t", "t"), ("log_a", "a"),
])
def test_progress_eta_uses_current_language(
        monkeypatch, language, short_eta, long_eta, sink, widget_suffix):
    from types import SimpleNamespace

    import i18n
    import lqa_studio as studio_module

    now = 20_000
    monkeypatch.setattr(studio_module, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(i18n, "_LANG", language)
    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio._preserve_manual_transcript = lambda: False
    bar, label = Mock(), Mock()
    setattr(studio, "prog_" + widget_suffix, bar)
    setattr(studio, "lb_prog_" + widget_suffix, label)
    clock = "_watch_trans_t0" if sink == "log_watch_t" else "_trans_t0"
    for elapsed, percent, readout in [
        (2, 50, "50%"),
        (18, 50, "50% · " + short_eta),
        (160 * 60 + 25, 50, "50% · " + long_eta),
        (18, 0, "0%"),
        (18, 99, "99%"),
        (18, 100, "100%"),
    ]:
        setattr(studio, clock, now - elapsed)
        studio._set_progress(sink, percent)
        bar.set.assert_called_with(percent)
        label.configure.assert_called_with(text=readout)


def test_term_refresh_clears_loading_line(studio_app, monkeypatch):
    """刷新术语表结束后，状态行不能一直挂着「加载术语表中…」。"""
    import lqa_studio as L
    import terminology

    studio, root = studio_app

    def no_token(*a, **k):
        raise terminology.TermsError("need_token", "未配置飞书表格 token")

    monkeypatch.setattr(terminology, "fetch_terms", no_token)

    def drain():
        while not studio.q.empty():
            studio._handle(studio.q.get())

    studio.lb_lang_info.configure(text=L.t("msg_term_loading"))
    studio._term_refresh_worker()
    drain()
    assert studio.lb_lang_info.cget("text") != L.t("msg_term_loading")


def test_lang_search_clears_results_when_db_file_is_not_a_langpack(studio_app, tmp_path, monkeypatch):
    """库文件存在但不是有效语言包库时，也要清掉旧命中与旧提示。"""
    import sqlite3
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.execute("insert into lp values ('1','k1','魔法技巧','magic trick')")
    con.commit()
    con.close()
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)
    studio.select("lang")
    root.update()
    studio.var_lang.set("魔法")
    studio._do_lang_search()
    assert studio._lang_rows

    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not a database")
    studio.st["langpack_db"] = str(junk)
    studio._do_lang_search()
    assert studio._lang_rows == [], "旧命中必须清掉"
    assert studio.txt_lang.get("1.0", "end").strip() == ""
    assert "命中" not in studio.lb_lang_info.cget("text")


def test_lang_search_clears_results_when_db_missing(studio_app, tmp_path, monkeypatch):
    """换到无效语言包库后，结果区不能留着上一次的「数据库不存在」或旧命中。

    巡检报的第 2 条：弹窗说库不存在，结果栏还是上一轮的文字，两个状态互相矛盾。
    """
    import sqlite3
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.execute("insert into lp values ('1','k1','魔法技巧','magic trick')")
    con.commit()
    con.close()
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)
    studio.select("lang")
    root.update()
    studio.var_lang.set("魔法")
    studio._do_lang_search()
    assert studio._lang_rows, "先有一次真实结果"

    studio.st["langpack_db"] = str(tmp_path / "gone.db")
    studio._do_lang_search()
    assert studio._lang_rows == []
    assert studio.txt_lang.get("1.0", "end").strip() == "", "旧结果必须清掉"
    root.update()


def test_lang_search_treats_wildcards_as_literal(studio_app, tmp_path, monkeypatch):
    """语言包搜索同样按字面匹配 % 和 _。

    术语表里「100%」「player_name」这种串很多；把 % / _ 当通配符时
    搜「100%」会把所有含 100 的都列出来，看起来像「精确匹配坏了」。
    """
    import sqlite3
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "命中 100%", "100% off"),
        ("2", "k2", "100 items", "100 things"),
        ("3", "k3", "player_name", "player_name"),
        ("4", "k4", "playerXname", "playerXname"),
    ])
    con.commit()
    con.close()

    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.st["langpack_db"] = str(db)
    studio.cb_lang_col.set(L.t("label_all"))

    studio.var_lang.set("100%")
    studio._do_lang_search()
    assert [r[0] for r in studio._lang_rows] == ["1"], "100% 只该命中带百分号那条"

    studio.var_lang.set("100")
    studio._do_lang_search()
    assert sorted(r[0] for r in studio._lang_rows) == ["1", "2"]

    studio.var_lang.set("player_name")
    studio._do_lang_search()
    assert [r[0] for r in studio._lang_rows] == ["3"]
    root.update()


def test_crash_log_rotates_when_large(tmp_path):
    """崩溃日志超过 1MB 要轮转，不能无限增长。"""
    import lqa_studio as L

    log = tmp_path / "error.log"
    log.write_text("x" * (L.CRASH_LOG_MAX + 100), encoding="utf-8")
    path = L._crash_log_write(str(tmp_path), ValueError, ValueError("boom"), None)
    assert path
    assert (tmp_path / "error.log.1").exists(), "旧日志应轮转为 .1"
    body = (tmp_path / "error.log").read_text(encoding="utf-8")
    assert "ValueError" in body and "boom" in body
    assert len(body) < L.CRASH_LOG_MAX


def test_env_not_ready_toast_once(studio_app, monkeypatch):
    """缺依赖时启动后提示一次（新机器上没人会主动翻关于页）。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))
    env = {"ok": False, "issues": ["ffmpeg"], "deps": []}
    studio._apply_about_env(env)
    assert shown and shown[-1][1] == "warn" and "ffmpeg" in shown[-1][0]
    studio._apply_about_env(env)          # 再次计算结果不应重复弹
    assert len(shown) == 1

    studio._apply_about_env({"ok": True, "issues": [], "deps": []})
    assert len(shown) == 1, "环境就绪时不该再提示"
    root.update()


def test_pick_root_applies_dirs_immediately(studio_app, monkeypatch, tmp_path):
    """「更改目录」要真的把截图/录音/录屏目录切过去并保存（以前只改标签）。"""
    import os
    import lqa_studio as L

    studio, root = studio_app
    new_root = tmp_path / "new_caps"
    new_root.mkdir()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)))
    monkeypatch.setattr(L.filedialog, "askdirectory", lambda **k: str(new_root))
    monkeypatch.setattr(studio, "_update_root_size", lambda: None)

    studio.pick_root()
    assert os.path.normpath(studio.out_shot) == os.path.normpath(str(new_root / "screenshots"))
    assert os.path.normpath(studio.out_audio) == os.path.normpath(str(new_root / "audio"))
    assert os.path.normpath(studio.out_screen) == os.path.normpath(str(new_root / "videos"))
    assert saved and os.path.normpath(saved[-1]["out_root"]) == os.path.normpath(str(new_root))
    assert os.path.isdir(str(new_root / "screenshots")), "新目录结构应已建好"
    root.update()


def test_watch_enabled_without_dir_warns(studio_app, monkeypatch, tmp_path):
    """监听开关开着但目录没选/已不存在时，要提示而不是静默不监听。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))
    monkeypatch.setattr(studio, "watch_directory", lambda d, cb: None, raising=False)

    studio.st["watch_enabled"] = True
    studio.st["watch_dir"] = ""
    studio._apply_watch_setting()
    assert shown and shown[-1][1] == "warn" and "监听" in shown[-1][0]

    studio.st["watch_dir"] = str(tmp_path / "gone")
    studio._watch_warned = False
    studio._apply_watch_setting()
    assert len(shown) == 2 and "gone" in shown[-1][0]
    root.update()


def test_watch_started_offline_recovers_without_replaying_old_files(
        studio_app, monkeypatch, tmp_path):
    import queue
    import threading
    from pathlib import Path

    import lqa_studio as studio_module

    studio, _root = studio_app
    directory = tmp_path / "watched"
    parked = tmp_path / "parked"
    parked.mkdir()
    (parked / "old.wav").write_bytes(b"already present")
    listed = threading.Event()
    arrivals = queue.Queue()
    listdir = os.listdir
    watch_directory = studio_module.watch_directory

    def observe(path):
        names = listdir(path)
        if path == str(directory):
            listed.set()
        return names

    def fast_watch(path, handler):
        return watch_directory(path, handler, interval=0.03, settle=0)

    warning = Mock()
    monkeypatch.setattr(os, "listdir", observe)
    monkeypatch.setattr(studio_module, "watch_directory", fast_watch)
    monkeypatch.setattr(studio, "_on_watch_file", lambda path: arrivals.put(Path(path).name))
    monkeypatch.setattr(studio.toast, "show", warning)
    studio.st.update(watch_enabled=True, watch_dir=str(directory))
    studio._apply_watch_setting()
    watcher = studio._watch_stop
    try:
        warning.assert_called_once_with(
            studio_module.t("msg_watch_dir_missing") % studio_module.shorten(str(directory), 40),
            "warn")
        assert watcher is not None and not watcher.is_set()
        studio._apply_watch_setting()
        assert studio._watch_stop is watcher
        assert warning.call_count == 1

        parked.rename(directory)
        assert listed.wait(5), "watching did not resume when the directory returned"
        (directory / "new.wav").write_bytes(b"new clip")
        assert arrivals.get(timeout=5) == "new.wav"
        with pytest.raises(queue.Empty):
            arrivals.get(timeout=0.15)
    finally:
        studio.st["watch_enabled"] = False
        studio._apply_watch_setting()
    assert watcher.is_set()


def test_watch_ocr_uses_language_changed_while_running(studio_app, monkeypatch, tmp_path):
    import queue
    from types import SimpleNamespace

    from PIL import Image

    import lqa_studio as studio_module

    studio, root = studio_app
    folder = tmp_path / "watched"
    folder.mkdir()
    calls = queue.Queue()
    reports = queue.Queue()
    watch_directory = studio_module.watch_directory
    monkeypatch.setattr(studio_module, "watch_directory", lambda path, handler: watch_directory(
        path, handler, interval=0.03, settle=0))

    def run(command, **kwargs):
        calls.put(command)
        return SimpleNamespace(returncode=0, stdout="synthetic OCR")

    monkeypatch.setattr(studio_module, "run_hidden", run)
    monkeypatch.setattr(studio, "_hist_add", lambda *args: reports.put(args))
    root.deiconify()
    studio.select("shot")
    root.update()
    studio.st.update(watch_enabled=True, watch_dir=str(folder))
    studio._apply_watch_setting()
    watcher = studio._watch_stop
    try:
        for language in ("jpn", "eng"):
            studio.cb_ocr_lang.set(language)
            studio.cb_ocr_lang.event_generate("<<ComboboxSelected>>")
            assert studio.st["ocr_lang"] == language
            path = folder / f"{language}.png"
            Image.new("RGB", (24, 16), "white").save(path)
            assert calls.get(timeout=5) == ["tesseract", str(path), "stdout", "-l", language]
            assert reports.get(timeout=5) == ("shot", str(path), "synthetic OCR")
            assert studio._watch_stop is watcher and not watcher.is_set()
    finally:
        studio.st["watch_enabled"] = False
        studio._apply_watch_setting()


def test_custom_resolution_validated(studio_app, monkeypatch):
    """自定义分辨率：奇数取偶、超范围/乱写给提示并回退原设置。"""
    import tkinter.simpledialog as sd
    import lqa_studio as L

    studio, root = studio_app
    studio.select("screen")
    root.update()
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))

    def pick(text):
        monkeypatch.setattr(sd, "askstring", lambda *a, **k: text)
        studio.cb_res.set(L.t("label_custom"))
        studio._pick_custom_res()

    pick("1281x721")
    assert studio.cb_res.get() == "1280x720", studio.cb_res.get()

    # 分辨率下拉的候选来自本机屏幕（CI 只有 1024x768），先注入一项让回退目标
    # 在任何机器上都存在，否则断言会依赖屏幕大小
    studio._res_opts.append(("1920x1080", (1920, 1080, 0, 0)))
    studio.st["video_w"], studio.st["video_h"] = 1920, 1080
    pick("99999x99999")
    assert shown and shown[-1][1] == "warn"
    assert studio.cb_res.get() == "1920x1080", "超范围应回退到已保存分辨率"
    assert "99999x99999" not in [lb for lb, _ in studio._res_opts],         "非法值不能进候选列表"

    pick("hello")
    assert shown[-1][1] == "warn" and "1280x720" in shown[-1][0]
    root.update()


def test_history_missing_only_filter(studio_app, tmp_path, monkeypatch):
    """历史页勾「只看失效」后只列文件已不存在的条目（清理前对照用）。"""
    import os
    import lqa_studio as L

    studio, root = studio_app
    p1 = tmp_path / "alive.png"
    p1.write_bytes(b"x")
    p2 = tmp_path / "gone.png"
    p2.write_bytes(b"y")
    L.history.add("shot", str(p1))
    L.history.add("shot", str(p2))
    os.remove(str(p2))
    denied = str(tmp_path / "denied.png")
    assert L.history.add("shot", denied)
    stat = os.stat

    def stat_with_denied_path(path, *args, **kwargs):
        if path == denied:
            raise PermissionError("synthetic access denied")
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat_with_denied_path)

    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    assert studio.lb_hist.size() == 3
    denied_row = next(label for label in studio.lb_hist.get(0, "end") if "denied.png" in label)
    assert L.t("hist_missing") not in denied_row

    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    assert studio.lb_hist.size() == 1
    assert "gone.png" in studio.lb_hist.get(0)
    assert studio.btn_hist_more.winfo_manager() == ""

    studio._clear_hist_filters()
    assert studio.lb_hist.size() == 3
    assert studio.sw_hist_missing.get() is False
    root.update()


def test_exports_land_in_output_root(studio_app, tmp_path, monkeypatch):
    """导出文件落用户选的输出目录，不在（可能不可写的）安装目录。"""
    import lqa_studio as L

    studio, root = studio_app
    out = tmp_path / "out"
    out.mkdir()
    studio.out_root = str(out)
    p = tmp_path / "x.png"
    p.write_bytes(b"x")
    L.history.add("shot", str(p))
    studio._export_hist_csv()
    files = list(out.glob("history_*.csv"))
    assert files, "导出应落在 out_root"
    rows = [("1", "k", "中", "en")]
    studio._lang_rows = rows
    monkeypatch.setattr(studio, "_lang_all_rows", lambda cap: rows)
    studio._export_lang_csv()
    assert list(out.glob("lang_search_*.csv"))
    root.update()


def test_clean_missing_respects_missing_filter(studio_app, tmp_path, monkeypatch):
    """「只看失效」时清理只删当前列出的，不越界删别的失效条目。"""
    import os
    import lqa_studio as L

    studio, root = studio_app
    p1 = tmp_path / "m1.png"
    p2 = tmp_path / "m2.png"
    for p in (p1, p2):
        p.write_bytes(b"x")
        L.history.add("shot", str(p))
        os.remove(str(p))
    studio.sw_hist_missing.set(True)
    studio.var_hist.set("m1")          # 只看 m1 这一条失效
    studio._do_history_search()
    assert studio.lb_hist.size() == 1

    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    studio._clean_missing()
    left = [r[1] for r in L.history.search("")]
    assert str(p1) not in left
    assert str(p2) in left, "筛选外的失效条目不该被删"
    studio.var_hist.set("")
    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    root.update()


@pytest.mark.parametrize("state", ["edited", "pending", "mode-error"])
def test_clean_missing_requires_confirmed_current_scope(
        studio_app, tmp_path, monkeypatch, state):
    from itertools import chain, repeat
    from queue import Queue

    import lqa_studio as studio_module

    studio, root = studio_app
    paths = {str(tmp_path / name) for name in ("take-one.png", "take-two.png", "outside.png")}
    for path in paths:
        studio_module.history.add("shot", path)

    pending = Queue()
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1 if state == "pending" else 10)
    monkeypatch.setattr(studio, "_hist_missing_worker",
                        lambda rows, seq: pending.put((rows, seq)))
    studio.sw_hist_missing.set(True)
    studio.var_hist.set("take-")
    studio._do_history_search()
    if state == "pending":
        rows, _seq = pending.get(timeout=5)
        assert len(rows) == 2
    elif state == "edited":
        studio.var_hist.set("outside")
    else:
        monkeypatch.setattr(studio.sw_hist_missing, "get",
                            Mock(side_effect=chain(
                                [RuntimeError("synthetic unreadable scope")], repeat(True))))

    ask = Mock(return_value=True)
    monkeypatch.setattr(studio_module.messagebox, "askyesno", ask)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._clean_missing()

    assert {row[1] for row in studio_module.history.search("")} == paths
    ask.assert_not_called()
    expected = {
        "edited": (studio_module.t("msg_hist_search_before_clean"), "warn"),
        "pending": (studio_module.t("msg_hist_checking") % 2, "warn"),
        "mode-error": (studio_module.t("msg_query_fail") % "synthetic unreadable scope", "err"),
    }
    assert shown == [expected[state]]
    root.update()


@pytest.mark.parametrize(("second_stamp", "expected_name"), [
    ("20261207_083736", "history_20261207_083736-1.csv"),
    ("20261207_083737", "history_20261207_083737.csv"),
], ids=["same-second", "next-second"])
def test_export_paths_do_not_overwrite(
        studio_app, tmp_path, monkeypatch, second_stamp, expected_name):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    studio.out_root = str(tmp_path)
    timestamps = iter(["20261207_083736", second_stamp])
    existing = tmp_path / "history_20261207_083736.csv"
    with monkeypatch.context() as clock:
        clock.setattr(studio_module, "time", SimpleNamespace(strftime=lambda _format: next(timestamps)))
        assert studio._export_path("history") == str(existing)
        existing.write_text("previous report", encoding="utf-8")
        assert studio._export_path("history") == str(tmp_path / expected_name)
    assert existing.read_text(encoding="utf-8") == "previous report"
    assert not (tmp_path / expected_name).exists()


def test_instant_save_failure_is_visible(studio_app, monkeypatch):
    """即时保存失败（磁盘满/文件被占）要提示，不能假装存上了。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))
    monkeypatch.setattr(L, "save_settings", lambda s: False)

    assert studio._save_now() is False
    assert shown and shown[-1][1] == "err" and "settings.json" in shown[-1][0]

    studio._set_video_audio(False)
    assert studio.st["video_audio"] is False, "保存失败也要先应用当前选择"
    assert len(shown) == 2 and shown[-1][1] == "err"
    root.update()


@pytest.mark.parametrize("mode", ["pro", "lite"])
def test_shot_report_only_uses_its_own_window_title(studio_root, monkeypatch, tmp_path, mode):
    from PIL import Image

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"),
                    ui_lang="en", shot_watermark=False, auto_ocr=False)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    studio.sw_after.set(False)
    titles = Mock(side_effect=["Synthetic Editor A", "Synthetic Editor B", OSError("unavailable")])
    monkeypatch.setattr(studio_module, "foreground_window_title", titles)
    copy_report = Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copy_report)
    image = Image.new("RGB", (32, 18), "white")
    earlier = studio._save_shot(image, "_a")
    later = studio._save_shot(image, "_b")
    unknown = tmp_path / "imported.png"
    image.save(unknown)

    for path, expected in ((later, "Synthetic Editor B"), (earlier, "Synthetic Editor A"),
                           (str(unknown), None)):
        studio._show_gal(path)
        studio._copy_shot_report()
        report = copy_report.call_args.args[0]
        assert studio_module.t("rep_shot") % path in report
        for title in ("Synthetic Editor A", "Synthetic Editor B"):
            assert ((studio_module.t("rep_window") % title) in report) == (title == expected)

    failed = studio._save_shot(image, "_unavailable")
    studio._copy_shot_report()
    report = copy_report.call_args.args[0]
    assert studio_module.t("rep_shot") % failed in report
    assert (studio_module.t("rep_window") % "").rstrip() not in report
    studio._show_gal(later)
    studio._copy_shot_report()
    assert studio_module.t("rep_window") % "Synthetic Editor B" in copy_report.call_args.args[0]
    assert titles.call_count == 3


def test_window_capture_report_uses_window_selected_before_delay(
        studio_app, tmp_path, monkeypatch):
    from PIL import Image, ImageGrab

    import lqa_studio as studio_module

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    studio.st["shot_watermark"] = False
    studio.sw_after.set(False)
    studio.sw_ocr_after.set(False)
    windows = [("Selected document", (10, 20, 32, 18)),
               ("Different document", (60, 80, 40, 24))]
    monkeypatch.setattr(studio_module, "enum_windows", lambda: windows)
    grab = Mock(return_value=Image.new("RGB", (32, 18), "white"))
    monkeypatch.setattr(ImageGrab, "grab", grab)
    foreground = Mock(return_value="Unrelated foreground")
    monkeypatch.setattr(studio_module, "foreground_window_title", foreground)
    copied = Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copied)
    pending = []
    real_after = root.after

    def queue_capture(delay, callback, *args):
        if delay == 200:
            pending.append((callback, args))
        else:
            return real_after(delay, callback, *args)

    monkeypatch.setattr(root, "after", queue_capture)
    studio._refresh_windows()
    studio.shot_window()
    studio.cb_win.current(1)
    (capture, arguments), = pending
    capture(*arguments)

    grab.assert_called_once_with(bbox=(10, 20, 42, 38), all_screens=True)
    saved, = tmp_path.glob("*_win.png")
    with Image.open(saved) as captured:
        assert captured.size == (32, 18)
    studio._copy_shot_report()
    report = copied.call_args.args[0]
    assert studio_module.t("rep_shot") % str(saved) in report
    assert studio_module.t("rep_window") % windows[0][0] in report
    assert windows[1][0] not in report and "Unrelated foreground" not in report
    foreground.assert_not_called()


def test_shot_report_labels_judgment_not_ocr(studio_app, monkeypatch, tmp_path):
    """结果框里是判读行时，复制报告的标题应写「判读结果」而不是「OCR 文本」。"""
    import lqa_studio as L
    from PIL import Image

    studio, root = studio_app
    p = tmp_path / "shot.png"
    Image.new("RGB", (40, 30), (1, 2, 3)).save(p)
    studio._gal_cur = str(p)
    got = []
    monkeypatch.setattr(studio, "_copy_or_show", lambda text, label: got.append(text))

    studio.txt_ocr.configure(state="normal")
    studio.txt_ocr.delete("1.0", "end")
    studio.txt_ocr.insert("1.0", "magic trick  =>  [95分·可入库] 1234 | 魔法技巧")
    studio.txt_ocr._ph = False
    studio.txt_ocr.configure(state="disabled")
    studio._copy_shot_report()
    assert L.t("rep_match") in got[-1] and L.t("rep_ocr") not in got[-1]

    studio.txt_ocr.configure(state="normal")
    studio.txt_ocr.delete("1.0", "end")
    studio.txt_ocr.insert("1.0", "just plain ocr text")
    studio.txt_ocr.configure(state="disabled")
    studio._copy_shot_report()
    assert L.t("rep_ocr") in got[-1] and L.t("rep_match") not in got[-1]
    root.update()


@pytest.mark.parametrize("timing", ["shown", "queued-ocr", "queued-match"])
def test_shot_review_never_copies_another_images_result(
        studio_app, monkeypatch, tmp_path, timing):
    import sqlite3
    from types import SimpleNamespace

    from PIL import Image

    import lqa_studio as studio_module
    import terminology

    studio, _root = studio_app
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    first_text = "previous alpha phrase"
    second_text = "current beta phrase"
    Image.new("RGB", (40, 30), "red").save(first)
    Image.new("RGB", (40, 30), "blue").save(second)
    for image in (first, second):
        studio_module.history.add("shot", str(image))
    library = tmp_path / "synthetic.db"
    with sqlite3.connect(library) as connection:
        connection.execute("CREATE TABLE lp (idx TEXT, en TEXT)")
        connection.execute("INSERT INTO lp VALUES (?, ?)", ("old_quote", first_text))
    studio.st.update(langpack_db=str(library), llm_judge=False)
    monkeypatch.setattr(terminology, "load_terms", lambda: {})
    copied = Mock(return_value=True)
    read = Mock()
    monkeypatch.setattr(studio_module, "copy_text", copied)
    monkeypatch.setattr(studio, "_text_window", read)

    def recognize(command, **kwargs):
        text = first_text if command[1] == str(first) else second_text
        return SimpleNamespace(returncode=0, stdout=text, stderr="")

    monkeypatch.setattr(studio_module, "run_hidden", recognize)
    studio._show_gal(str(first))
    studio._ocr_worker(str(first), match_after=timing == "queued-match")
    if timing == "shown":
        studio._pump()
        assert first_text in studio.txt_ocr.get("1.0", "end")

    studio._show_gal(str(second))
    studio._pump()
    studio._copy_shot_report()
    report = copied.call_args.args[0]
    assert str(second) in report and first_text not in report and "old_quote" not in report
    assert studio_module.t("rep_no_ocr") in report
    assert studio.txt_ocr._ph is True
    copied.reset_mock()
    studio._copy_ocr_text()
    studio._enlarge_ocr()
    copied.assert_not_called()
    read.assert_not_called()
    assert first.with_suffix(".txt").read_text(encoding="utf-8") == first_text + "\n"
    assert studio_module.history.search(first_text, kind="shot")[0][1] == str(first)

    studio._ocr_worker(str(second))
    studio._pump()
    studio._show_gal(str(second))
    studio._copy_ocr_text()
    copied.assert_called_once_with(second_text)
    studio._copy_shot_report()
    assert second_text in copied.call_args.args[0]


@pytest.mark.parametrize("initial_mode", ["lite", "pro"])
def test_shot_report_button_copies_basic_info_in_lite(studio_root, monkeypatch, tmp_path, initial_mode):
    from PIL import Image

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=initial_mode, ui_scale="1.0",
                    out_root=str(tmp_path / "captures"), onboarded=True, watch_enabled=False)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", lambda _settings: True)
    monkeypatch.setattr(studio_module, "enum_windows", lambda: [])
    monkeypatch.setattr(studio_module.Toast, "show", lambda *_args, **_kwargs: None)
    copied = []
    monkeypatch.setattr(studio_module, "copy_text", lambda text: copied.append(text) or True)

    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (initial_mode == "lite")
    source = tmp_path / "sample.png"
    Image.new("RGB", (40, 30)).save(source)
    studio._shot_window_titles[str(source)] = "Synthetic window"
    translate = studio_module.t
    basic_report = [
        translate("rep_shot") % str(source),
        translate("rep_time") % time.strftime("%Y-%m-%d %H:%M:%S",
                                             time.localtime(source.stat().st_mtime)),
        translate("rep_size") % "40x30",
        translate("rep_window") % "Synthetic window",
    ]

    def copy_report():
        studio._show_gal(str(source))
        widgets = [studio.pages["shot"]]
        for widget in widgets:
            widgets.extend(widget.winfo_children())
        button, = [widget for widget in widgets if isinstance(widget, studio_module.Button)
                   and widget._text == translate("btn_copy_report")]
        button._on_press(None)
        button._on_release(None)
        assert len(copied) == 1
        return copied.pop()

    def switch_to(mode):
        studio.cb_mode.set(translate("mode_" + mode))
        studio.save_st()
        studio_root.update()
        assert studio.is_lite == (mode == "lite") and studio.st["mode"] == mode

    def pro_report(text):
        return "\n".join(basic_report + [translate("rep_ocr"), "```", text, "```"])

    if initial_mode == "pro":
        old_result = studio.txt_ocr
        studio._show_gal(str(source))
        studio._handle(("ocr", (str(source), "OCR from the previous Pro view")))
        assert copy_report() == pro_report("OCR from the previous Pro view")
        switch_to("lite")
        assert not old_result.winfo_exists()
    else:
        assert not hasattr(studio, "txt_ocr")

    assert copy_report() == "\n".join(basic_report)

    switch_to("pro")
    assert studio.txt_ocr.winfo_exists()
    assert copy_report() == pro_report(translate("rep_no_ocr"))
    for empty_result in ("", " \n\t "):
        studio._handle(("ocr", (str(source), empty_result)))
        assert copy_report() == pro_report(translate("rep_no_ocr"))
    studio._handle(("ocr", (str(source), "Current Pro OCR")))
    assert copy_report() == pro_report("Current Pro OCR")


def test_hist_missing_filter_shows_missing_count(studio_app, tmp_path):
    """「只看失效」时信息行要写「N 条失效」，而不是「N 条匹配」。"""
    import os
    import lqa_studio as L

    studio, root = studio_app
    p = tmp_path / "gone2.png"
    p.write_bytes(b"x")
    L.history.add("shot", str(p))
    os.remove(str(p))
    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    text = studio.lb_hist_info.cget("text")
    assert L.t("hist_missing_count") % 1 in text, text
    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    assert L.t("hist_match_count") % 1 in studio.lb_hist_info.cget("text")
    root.update()


def test_export_settings_strips_all_secrets(studio_app, tmp_path, monkeypatch):
    """导出设置必须剔除全部密钥（以前只剔飞书 token，LLM/HF key 会明文带走）。"""
    import json
    import lqa_studio as L

    studio, root = studio_app
    studio.st.update({"feishu_token": "Tsecret123", "llm_api_key": "sk-secret-123",
                      "hf_token": "hf_abcdefgh"})
    path = tmp_path / "cfg.json"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(path))
    studio.export_settings()
    data = json.loads(path.read_text(encoding="utf-8"))
    for k in ("feishu_token", "llm_api_key", "hf_token"):
        assert k not in data, "导出文件里不能出现 %s" % k
    assert data["model"] == studio.st["model"], "普通设置仍应导出"
    root.update()


@pytest.mark.parametrize("scenario", ["new-write", "replace-write", "replace-publish", "replace-ok"])
def test_export_settings_only_publishes_complete_backup(studio_app, monkeypatch, tmp_path, scenario):
    import json
    from pathlib import Path

    import lqa_studio as studio_module

    studio, _root = studio_app
    target = tmp_path / "settings-backup.json"
    previous = b'{ "lang": "en" }\r\n'
    if scenario != "new-write":
        target.write_bytes(previous)
    studio.st.update(feishu_token="synthetic-token", feishu_sheet="synthetic-sheet",
                     llm_api_key="synthetic-api-key", hf_token="synthetic-hf-key",
                     shot_module="测试 · 확인")
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", Mock(return_value=str(target)))
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    replace = studio_module.os.replace
    published = []
    keys_to_remove = ("feishu_token", "feishu_sheet", "llm_api_key", "hf_token")

    def write_partial(settings, stream, **kwargs):
        stream.write('{"shot_module":')
        raise OSError("synthetic write interruption")

    def publish(source, destination):
        if destination == str(target):
            staged = Path(source)
            assert staged.parent == target.parent and staged != target
            data = json.loads(staged.read_text(encoding="utf-8"))
            assert data["shot_module"] == "测试 · 확인"
            assert all(key not in data for key in keys_to_remove)
            assert target.read_bytes() == previous
            published.append(destination)
            if scenario == "replace-publish":
                raise PermissionError("synthetic locked destination")
        return replace(source, destination)

    with monkeypatch.context() as injection:
        if scenario.endswith("-write"):
            injection.setattr(studio_module.json, "dump", write_partial)
        else:
            injection.setattr(studio_module.os, "replace", publish)
        studio.export_settings()

    if scenario == "replace-ok":
        assert published == [str(target)]
        data = json.loads(target.read_text(encoding="utf-8"))
        assert data["shot_module"] == "测试 · 확인"
        assert all(key not in data for key in keys_to_remove)
        # 回执会说明剔掉了几个密钥项
        message, kind = shown.call_args.args
        assert kind == "ok"
        assert message == studio_module.t("msg_cfg_exported_secrets") % len(keys_to_remove), message
    else:
        message, kind = shown.call_args.args
        assert shown.call_count == 1 and kind == "err"
        assert "synthetic" in message
        if scenario == "new-write":
            assert not target.exists()
        else:
            assert target.read_bytes() == previous
    assert not list(tmp_path.glob(".lqa-settings-*"))


def test_gallery_loads_only_when_shot_page_shown(monkeypatch, make_tk_root):
    """启动落在录音页时不解码画廊缩略图；切到截图页才加载（启动更快）。"""
    import lqa_studio as L
    import utils

    calls = []
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    st = dict(utils.default_settings())
    st["last_page"] = "audio"
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L.Studio, "_update_root_size", lambda self: None)

    def fake_gallery(studio):
        # 与真实实现一致：扫完记下目录版本，切页时的「目录变了吗」才有得比
        calls.append(1)
        studio._gal_dir_stamp = studio._dir_stamp(studio.out_shot)

    monkeypatch.setattr(L.Studio, "_load_gallery", fake_gallery)

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    for _ in range(30):
        root.update()
        time.sleep(0.02)
    assert not calls, "开在录音页不应解码画廊"

    app.select("shot")
    deadline = time.time() + 2
    while time.time() < deadline and not calls:
        root.update()
        time.sleep(0.02)
    assert calls == [1], calls
    # 再切回来不重复解码
    app.select("audio")
    app.select("shot")
    for _ in range(20):
        root.update()
        time.sleep(0.02)
    assert calls == [1], calls
    root.destroy()


def test_diagnostics_zip_redacts_secrets_in_logs(studio_app, tmp_path, monkeypatch):
    """诊断包里的日志尾部若碰巧带着 token，也要被打码。"""
    import zipfile
    import lqa_studio as L

    studio, root = studio_app
    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "push.log").write_text(
        "I7 图.png -> failed: token FAKEsheetToken0001 rejected", encoding="utf-8")
    (logs / "error.log").write_text("boom sk-secret-12345678", encoding="utf-8")
    studio.st["feishu_token"] = "FAKEsheetToken0001"
    studio.st["llm_api_key"] = "sk-secret-12345678"

    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(tmp_path / "logs"))
    out = tmp_path / "diag.zip"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(out))
    monkeypatch.setattr(L, "self_check_items", lambda st: [])
    monkeypatch.setattr(studio, "_deps", lambda: [])
    studio._export_diagnostics()
    assert out.exists()
    with zipfile.ZipFile(str(out)) as z:
        push = z.read("logs/push.log").decode("utf-8")
        err = z.read("logs/error.log").decode("utf-8")
    assert "FAKEsheetToken0001" not in push
    assert "FAKE***" in push
    assert "sk-secret-12345678" not in err
    root.update()


def test_open_txt_prefers_current_media(studio_app, tmp_path, monkeypatch):
    """换文件后点「打开 txt」应打开当前媒体同名 txt，而不是上一个结果。"""
    import lqa_studio as L

    studio, root = studio_app
    media = tmp_path / "clip_b.wav"
    media.write_bytes(b"wav")
    sibling = tmp_path / "clip_b.txt"
    sibling.write_text("current transcript", encoding="utf-8")
    old_txt = tmp_path / "clip_a.txt"
    old_txt.write_text("old transcript", encoding="utf-8")

    studio._cur_media = str(media)
    studio._last_txt = str(old_txt)
    opened = []
    monkeypatch.setattr(L, "open_path", lambda p: opened.append(p))
    studio._open_last_txt()
    assert opened == [str(sibling)], opened

    # 没有同名 txt 时回落到上一次结果
    os.remove(str(sibling))
    opened.clear()
    studio._open_last_txt()
    assert opened == [str(old_txt)], opened
    root.update()


@pytest.mark.parametrize("mode", ("pro", "lite"))
def test_transcript_open_actions_use_actual_saved_file(studio_root, tmp_path, monkeypatch, mode):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    output = tmp_path / "output"
    output.mkdir()
    media = tmp_path / "clip.wav"
    media.write_bytes(b"synthetic media")
    sidecar = media.with_suffix(".txt")
    sidecar.write_text("old sidecar", encoding="utf-8")
    existing = output / sidecar.name
    existing.write_text("other result", encoding="utf-8")
    settings = dict(utils.default_settings(), mode=mode, txt_out_dir=str(output))
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", lambda settings: True)
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite is (mode == "lite")
    studio.select("text")
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0, end=1, text="Current transcript.")], None)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    opened, shown = Mock(return_value=True), Mock()
    monkeypatch.setattr(studio, "_open_any", opened)
    monkeypatch.setattr(studio.toast, "show", shown)
    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", lambda target, args, daemon:
                        Mock(start=lambda: target(*args)))
        studio._start_single_transcribe(str(media))
    while not studio.q.empty():
        studio._handle(studio.q.get_nowait())

    controls = {}
    widgets = [studio.pages["text"]]
    while widgets:
        widget = widgets.pop()
        if isinstance(widget, studio_module.Button):
            controls[widget._text] = widget
        widgets.extend(widget.winfo_children())

    def click_button(button):
        button._on_press(None)
        button._on_release(None)

    def click(key):
        label = studio_module.t(key)
        if key == "btn_save_as":
            click_button(controls[label])
            return
        more = controls[studio_module.t("btn_more") + " ▾"]
        posted = []
        with monkeypatch.context() as patch:
            patch.setattr(tk.Menu, "tk_popup", lambda menu, *_: posted.append(menu))
            click_button(more)
        menu, = posted
        assert menu.master is more
        index, = [i for i in range(menu.index("end") + 1)
                  if menu.type(i) == "command" and menu.entrycget(i, "label") == label]
        menu.invoke(index)

    def check_links(target):
        opened.reset_mock()
        click("btn_open_txt")
        opened.assert_called_once_with(str(target))
        opened.reset_mock()
        click("btn_open_txt_dir")
        opened.assert_called_once_with(str(target), reveal=True)

    actual = output / "clip-1.txt"
    assert actual.read_text(encoding="utf-8") == "[  0.00-  1.00] Current transcript.\n"
    check_links(actual)
    review = tmp_path / "review"
    review.mkdir()
    saved = review / "edited.txt"
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **kwargs: str(saved))
    click("btn_save_as")
    assert "Current transcript." in saved.read_text(encoding="utf-8")
    check_links(saved)

    saved.rename(review / "moved.txt")
    opened.reset_mock()
    shown.reset_mock()
    click("btn_open_txt")
    opened.assert_not_called()
    shown.assert_called_once_with(studio_module.tr("还没有转写结果 txt"), "warn")
    click("btn_open_txt_dir")
    opened.assert_called_once_with(str(review))
    assert sidecar.read_text(encoding="utf-8") == "old sidecar"
    assert existing.read_text(encoding="utf-8") == "other result"


def test_history_preview_highlights_search_term(studio_app, tmp_path):
    """搜索时选中条目，预览里要把命中词标出来（【命中】）。"""
    import lqa_studio as L

    studio, root = studio_app
    p = tmp_path / "clip_x.wav"
    p.write_bytes(b"x")
    L.history.add("audio", str(p), "magic trick here")
    studio.var_hist.set("magic")
    studio._do_history_search()
    assert studio.lb_hist.size() == 1
    studio.lb_hist.selection_set(0)
    studio._hist_sel_changed()
    text = studio.lb_hist_sel.cget("text")
    assert "【magic】" in text, text
    studio.var_hist.set("")
    studio._do_history_search()
    root.update()


def test_card_in_scroll_area_keeps_full_height(studio_app):
    """滚动区里的卡片要按内容长高，不能锁在首帧那个矮高度。

    起因：`Card` 用「内容比可用高度大就是被 pack 压着」来判断要不要按内容定高，
    而滚动区里高度本来就不受限。首帧到手的高度被记成可用高度后，卡片从此锁死，
    内层行被压扁——设置页「话者分离 / LLM 判读」两行的开关就这样叠在一起。
    """
    from widgets import ScrollArea, Card

    studio, root = studio_app
    host = tk.Frame(root, width=520, height=200)
    host.pack_propagate(False)
    host.pack()
    sc = ScrollArea(host)
    sc.pack(fill="both", expand=True)

    card = Card(sc.inner)
    card.pack(fill="x")
    rows = []
    for _ in range(14):
        row = tk.Frame(card.inner, bg=utils.T.bg if hasattr(utils, "T") else None)
        row.pack(fill="x", pady=3)
        tk.Label(row, text="x" * 20).pack(side="left")
        rows.append(row)
    for _ in range(20):
        root.update_idletasks()
        root.update()

    need = card.inner.winfo_reqheight()
    assert card.inner.winfo_height() >= need, (card.inner.winfo_height(), need)
    assert card.winfo_height() >= need + 2 * card._pad
    # 相邻两行不能叠在一起
    tops = [(r.winfo_rooty(), r.winfo_height()) for r in rows]
    for (y1, h1), (y2, _) in zip(tops, tops[1:]):
        assert y2 >= y1 + h1, (tops,)
    host.destroy()


def test_clean_missing_asks_and_can_cancel(studio_app, tmp_path, monkeypatch):
    """清理失效前先确认并给条数；点取消则什么都不删。"""
    import os
    import lqa_studio as L
    from tkinter import messagebox

    studio, root = studio_app
    p = tmp_path / "gone3.png"
    p.write_bytes(b"x")
    L.history.add("shot", str(p))
    os.remove(str(p))
    studio.sw_hist_missing.set(False)
    studio._do_history_search()

    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda title, msg, **k: asked.append(msg) or False)
    studio._clean_missing()
    assert asked and "1" in asked[0]
    assert L.history.count() == 1, "取消时不能删"

    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    studio._clean_missing()
    assert L.history.count() == 0
    root.update()


@pytest.mark.parametrize("missing_only", [False, True], ids=["all-missing", "current-batch"])
def test_clean_missing_rolls_back_and_reports_write_failure(
        studio_app, tmp_path, monkeypatch, missing_only):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, root = studio_app
    paths = {str(tmp_path / name) for name in ("first.png", "second.png")}
    for path in paths:
        assert studio_module.history.add("shot", path)
    with closing(sqlite3.connect(studio_module.history.DB_PATH)) as connection, connection:
        connection.execute("""
            CREATE TRIGGER reject_second_removal BEFORE DELETE ON items
            WHEN (SELECT COUNT(*) FROM items) = 1
            BEGIN SELECT RAISE(ABORT, 'synthetic delete rejected'); END
        """)
    studio.sw_hist_missing.set(missing_only)
    studio._do_history_search()
    assert set(studio._hist_paths) == paths
    ask = Mock(return_value=True)
    monkeypatch.setattr(studio_module.messagebox, "askyesno", ask)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._clean_missing()

    ask.assert_called_once()
    assert {row[1] for row in studio_module.history.search("")} == paths
    assert len(shown) == 1 and shown[0][1] == "err"
    assert shown == [(studio_module.t("msg_clean_failed") % "synthetic delete rejected", "err")]
    root.update()


@pytest.mark.parametrize("missing_only", [False, True], ids=["all-missing", "current-batch"])
def test_clean_missing_only_removes_records_in_confirmation(
        studio_app, tmp_path, monkeypatch, missing_only):
    import lqa_studio as studio_module

    studio, root = studio_app
    confirmed = tmp_path / "confirmed.png"
    reindexed = tmp_path / "reindexed.png"
    available = tmp_path / "available.png"
    added = tmp_path / "added.png"
    available.write_bytes(b"synthetic screenshot")
    for path in (confirmed, reindexed, available):
        assert studio_module.history.add("shot", str(path))
    studio.sw_hist_missing.set(missing_only)
    studio._do_history_search()

    def confirm(_title, _message):
        available.unlink()
        assert studio_module.history.add("shot", str(reindexed), "new record")
        assert studio_module.history.add("shot", str(added))
        return True

    ask = Mock(side_effect=confirm)
    monkeypatch.setattr(studio_module.messagebox, "askyesno", ask)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._clean_missing()

    remaining = {row[1]: row[4] for row in studio_module.history.search("")}
    assert remaining == {str(reindexed): "new record", str(available): "", str(added): ""}
    confirm_key = "msg_clean_confirm_filtered" if missing_only else "msg_clean_confirm"
    done_key = "msg_clean_done_filtered" if missing_only else "msg_clean_done"
    ask.assert_called_once_with(studio_module.APP_NAME, studio_module.t(confirm_key) % 2)
    assert shown == [(studio_module.t(done_key) % 1, "ok")]
    root.update()


def test_clean_missing_reports_when_file_restored_during_confirmation(
        studio_app, tmp_path, monkeypatch):
    import lqa_studio as studio_module

    studio, root = studio_app
    restored = tmp_path / "restored.png"
    assert studio_module.history.add("shot", str(restored))

    def confirm(_title, _message):
        restored.write_bytes(b"synthetic screenshot")
        return True

    shown = []
    monkeypatch.setattr(studio_module.messagebox, "askyesno", confirm)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._clean_missing()

    assert studio_module.history.count() == 1
    assert shown == [(studio_module.t("msg_clean_none"), "warn")]
    root.update()


def test_clean_missing_none_toasts_without_asking(studio_app, monkeypatch):
    """没有失效条目时不弹确认框，只提示一句。"""
    import lqa_studio as L
    from tkinter import messagebox

    studio, root = studio_app
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked.append(1) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda msg, kind="info": shown.append((msg, kind)))
    studio._clean_missing()
    assert not asked
    assert shown and shown[-1][1] == "warn" and "没有失效" in shown[-1][0]
    root.update()


@pytest.mark.parametrize("outcome", ["rejected", "cleared", "empty"])
def test_clear_all_history_reports_transaction_outcome(
        studio_app, tmp_path, monkeypatch, outcome):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, root = studio_app
    sources = {tmp_path / name for name in ("one.png", "two.png")}
    if outcome != "empty":
        for source in sources:
            source.write_bytes(b"synthetic screenshot")
            assert studio_module.history.add("shot", str(source))
    studio_module.history.add_judgment("synthetic", "format", "example")
    if outcome == "rejected":
        with closing(sqlite3.connect(studio_module.history.DB_PATH)) as connection, connection:
            connection.execute("""
                CREATE TRIGGER reject_second_clear BEFORE DELETE ON items
                WHEN (SELECT COUNT(*) FROM items) = 1
                BEGIN SELECT RAISE(ABORT, 'synthetic clear rejected'); END
            """)
    compact = Mock(return_value=False)
    monkeypatch.setattr(studio_module.history, "vacuum", compact)
    ask = Mock(return_value=True)
    monkeypatch.setattr(studio_module.messagebox, "askyesno", ask)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._clear_all_hist()

    ask.assert_called_once_with(studio_module.APP_NAME, studio_module.t("msg_clear_all_confirm"))
    assert studio_module.history.count() == (2 if outcome == "rejected" else 0)
    assert studio_module.history.judgment_stats()[1] == 1
    if outcome != "empty":
        assert all(source.read_bytes() == b"synthetic screenshot" for source in sources)
    assert compact.call_count == (1 if outcome == "cleared" else 0)
    expected = {
        "rejected": "err",
        "cleared": "ok",
        "empty": "warn",
    }
    assert [kind for _, kind in shown] == [expected[outcome]]
    if outcome == "rejected":
        assert shown[0][0] == studio_module.t("msg_clean_failed") % "synthetic clear rejected"
    elif outcome == "cleared":
        assert "失效" not in shown[0][0]
        assert shown[0][0] == studio_module.t("msg_clear_all_done") % 2
    else:
        assert shown[0][0] == studio_module.tr("没有历史记录")
    root.update()


def _label_text_fits(lb, tol=1):
    """标签文字是否装得下：按实际字体量文字像素，和控件宽度比。"""
    import tkinter.font as tkfont
    try:
        text = lb.cget("text")
        f = tkfont.Font(font=lb.cget("font"))
    except Exception:
        return True
    if not text:
        return True
    return f.measure(text) <= lb.winfo_width() + tol


def test_settings_labels_fit_all_languages(studio_app):
    """设置页左侧标签列在四种语言下都不能被裁。

    曾经写死 `width=8`：英文「Seg sensitivity」在 10pt 下被裁成「Seg sensiti」，
    而 GUI 冒烟测试看不出来——固定宽度的 Label 请求宽度永远等于设定值，
    `req > actual` 这类检查永远是绿的。这里改用字体实测文字像素。
    """
    import i18n

    studio, root = studio_app
    # 固定到最小窗口尺寸再量：withdraw 状态下所有控件都只有几十像素宽，
    # 量出来的「装不下」全是假阳性
    root.deiconify()
    root.geometry("1000x700")
    root.update_idletasks()
    root.update()
    bad = []
    for lang in ("zh", "en", "ja", "ko"):
        i18n.set_lang(lang)
        studio.st["ui_lang"] = lang
        studio._rebuild_ui()
        studio.select("settings")
        for _ in range(6):
            root.update_idletasks()
            root.update()
        self_lbs = []

        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, tk.Label):
                    self_lbs.append(c)
                walk(c)

        walk(studio.pages["settings"])
        for lb in self_lbs:
            if lb.winfo_ismapped() and not _label_text_fits(lb):
                bad.append((lang, lb.cget("text")[:30], lb.winfo_width()))
    i18n.set_lang("zh")
    assert not bad, bad[:6]
    root.update()


def test_diagnostics_meta_has_support_facts(studio_app, tmp_path, monkeypatch):
    """诊断包 meta 要带上更新源与关键配置状态，省得来回问。"""
    import zipfile
    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    db.write_bytes(b"")
    out = tmp_path / "caps"
    out.mkdir()
    studio.st["langpack_db"] = str(db)
    studio.st["out_root"] = str(out)
    studio.st["watch_enabled"] = False

    monkeypatch.setattr(L, "HERE", str(tmp_path))
    zip_path = tmp_path / "d.zip"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(zip_path))
    monkeypatch.setattr(L, "self_check_items", lambda st: [])
    monkeypatch.setattr(studio, "_deps", lambda: [])
    studio._export_diagnostics()
    with zipfile.ZipFile(str(zip_path)) as z:
        meta = z.read("meta.txt").decode("utf-8")
    assert "repo=" in meta and "lqa-studio" in meta
    assert "langpack=yes" in meta
    assert "out_root=ok" in meta
    assert "watch=off" in meta
    assert "db=wal/" in meta, meta
    root.update()


def test_clean_button_label_follows_missing_filter(studio_app, tmp_path):
    """「只看失效」时清理按钮改叫「清理这批」，关掉恢复「清理失效」。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("history")
    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    assert studio.btn_hist_clean._text == L.t("btn_clean_missing_filtered")
    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    assert studio.btn_hist_clean._text == L.t("btn_clean_missing")
    root.update()
def test_shot_empty_state_centred_and_follows_resize(studio_app):
    """空预览的图标/标题/提示要跟着画布居中，窗口变大变小都居中。

    它们是 Canvas 图元，不是 pack 控件：没有 Configure 重排就会永远停在
    (0,0) 左上角——正是这轮要修的那个观感问题。
    """
    studio, root = studio_app
    root.deiconify()
    root.geometry("1000x700")
    root.update_idletasks()
    root.update()
    studio.select("shot")
    for _ in range(6):
        root.update_idletasks()
        root.update()

    cv = studio.shot_prev
    assert cv.find_withtag("shot_empty"), "空状态图元没画出来"
    cx = cv.winfo_width() / 2.0
    tx, _ = cv.coords(studio._shot_empty_title)
    assert abs(tx - cx) <= 3, (tx, cx)

    root.geometry("1220x780")
    for _ in range(6):
        root.update_idletasks()
        root.update()
    cx2 = cv.winfo_width() / 2.0
    tx2, _ = cv.coords(studio._shot_empty_title)
    assert abs(tx2 - cx2) <= 3, (tx2, cx2)
    assert abs(tx2 - cx) > 1, "窗口变宽了，标题却没跟着移动"

    # 换上一张图时清空画布，重排回调不能报错（图元已经没了）
    cv.delete("all")
    root.geometry("1010x700")
    for _ in range(4):
        root.update_idletasks()
        root.update()


def test_lang_page_fits_min_window_without_squeeze(studio_app):
    """语言包页在 1000×700 下不能把控件压扁、也不该一进页面就出现滚动条。

    起因：四张卡加起来比内容区高 190px，最后一张卡与底部按钮被裁到窗口外；
    而真正的元凶是细滚动条 Canvas 默认请求 265px 高，把结果卡顶胖了 160px。
    """
    studio, root = studio_app
    root.deiconify()
    root.geometry("1000x700")
    root.update_idletasks()
    root.update()
    studio.select("lang")
    for _ in range(12):
        root.update_idletasks()
        root.update()

    squashed = []

    def walk(w):
        for c in w.winfo_children():
            if c.winfo_ismapped() and c.winfo_height() > 1:
                if (isinstance(c, (tk.Label, tk.Button, tk.Entry, tk.Text))
                        and c.winfo_reqheight() > c.winfo_height() + 2):
                    squashed.append((c.winfo_class(), c.winfo_reqheight(), c.winfo_height()))
            walk(c)

    walk(studio.pages["lang"])
    assert not squashed, squashed[:5]
    sc = studio.sc_lang
    assert not sc.scrollable(), (
        "语言包页在最小窗口就出现滚动条：内容 %.0f > 视口 %.0f" % (
            sc.inner.winfo_reqheight(), sc.canvas.winfo_height()))


def _write_test_wav(path, segments, rate=48000):
    """按 [(秒数, 幅度)] 拼一段双声道 wav（幅度 0 = 静音）。"""
    import wave as _wave
    import numpy as _np

    blocks = []
    for secs, amp in segments:
        n = int(secs * rate)
        if amp:
            t = _np.arange(n) / float(rate)
            mono = (amp * _np.sin(2 * _np.pi * 440 * t) * 32767).astype("<i2")
        else:
            mono = _np.zeros(n, "<i2")
        blocks.append(_np.repeat(mono, 2).reshape(-1, 2))
    data = _np.concatenate(blocks) if blocks else _np.zeros((0, 2), "<i2")
    with _wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return str(path)


def test_audio_pipeline_reads_long_recording_in_blocks(studio_app, tmp_path, monkeypatch):
    """长录音按秒读、切段结果正确：2 小时录音整段读进内存要 1.3GB。"""
    import wave as wave_mod
    import lqa_studio as L

    studio, root = studio_app
    path = _write_test_wav(tmp_path / "long.wav",
                           [(2, 0.0), (3, 0.3), (2, 0.0)])

    calls = []
    monkeypatch.setattr(studio, "_transcribe",
                        lambda p, box, **k: calls.append(p))
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)

    real_open = wave_mod.open
    reads = []

    class _Tracked:
        def __init__(self, w):
            self._w = w

        def __enter__(self):
            self._w.__enter__()
            return self

        def __exit__(self, *exc):
            return self._w.__exit__(*exc)

        def __getattr__(self, name):
            return getattr(self._w, name)

        def readframes(self, n):
            reads.append(n)
            return self._w.readframes(n)

    monkeypatch.setattr(wave_mod, "open", lambda *a, **k: _Tracked(real_open(*a, **k)))
    studio._audio_pipeline(path)

    cut = str(path).replace(".wav", "_seg.wav")
    assert calls == [cut], "应该用切出来的片段转写：%r" % (calls,)
    with wave_mod.open(cut) as w:
        assert w.getnchannels() == 1, "切段产物是单声道"
        secs = w.getnframes() / float(w.getframerate())
    assert 4.5 <= secs <= 6.0, "切段区间不对：%.2fs" % secs
    assert reads and max(reads) <= 48000, "读盘要按秒分块，不能整段读：%r" % (max(reads),)


@pytest.mark.parametrize("case", ["existing", "late", "directory", "uppercase"])
def test_audio_segment_publishes_without_touching_original_or_existing_files(
        studio_app, tmp_path, monkeypatch, case):
    import wave
    from pathlib import Path

    import lqa_studio as studio_module

    studio, _root = studio_app
    directory = tmp_path / ("captures.wav" if case == "directory" else "recordings")
    directory.mkdir()
    source = directory / ("record.WAV" if case == "uppercase" else "record.wav")
    _write_test_wav(source, [(2, 0.0), (3, 0.3), (2, 0.0)], rate=16000)
    original = source.read_bytes()
    preferred = directory / ("record_seg" + source.suffix)
    collision = case in {"existing", "late"}
    target = directory / ("record_seg-1" + source.suffix) if collision else preferred
    if case == "existing":
        preferred.write_bytes(b"prior segment")
    transcribe = Mock()
    monkeypatch.setattr(studio, "_transcribe", transcribe)
    real_publish = studio_module.publish_new_file
    published = []

    def observe_publish(staged, destination):
        temporary = Path(staged)
        assert temporary.parent == directory and temporary.suffix != ".wav"
        with wave.open(str(temporary), "rb") as stream:
            assert (stream.getnchannels(), stream.getframerate(), stream.getnframes()) == (
                1, 16000, 80000)
        if case == "late" and Path(destination) == preferred:
            assert not preferred.exists()
            preferred.write_bytes(b"prior segment")
        real_publish(staged, destination)
        published.append(Path(destination))

    monkeypatch.setattr(studio_module, "publish_new_file", observe_publish)
    studio._audio_pipeline(str(source))

    assert source.read_bytes() == original
    if collision:
        assert preferred.read_bytes() == b"prior segment"
    assert transcribe.call_count == 1
    assert transcribe.call_args.args == (str(target), "log_a")
    assert published == [target]
    expected = {source.name, preferred.name, target.name}
    assert {item.name for item in directory.iterdir()} == expected
    with wave.open(str(target), "rb") as stream:
        assert (stream.getnchannels(), stream.getsampwidth(), stream.getframerate(),
                stream.getnframes()) == (1, 2, 16000, 80000)
        assert stream.readframes(64) == bytes(128)
        stream.setpos(16000)
        block = stream.readframes(64)
        assert max(int.from_bytes(block[offset:offset + 2], "little", signed=True)
                   for offset in range(0, len(block), 2)) > 5000
    entry, = studio_module.history.search("", kind="audio")
    assert entry[1] == str(source)


@pytest.mark.parametrize("failure", ["write", "publish"])
def test_audio_segment_failure_transcribes_original_without_a_partial_file(
        studio_app, tmp_path, monkeypatch, failure):
    import wave

    import lqa_studio as studio_module

    studio, _root = studio_app
    source = tmp_path / "record.wav"
    _write_test_wav(source, [(2, 0.0), (3, 0.3), (2, 0.0)], rate=16000)
    original = source.read_bytes()
    occupied = tmp_path / "record_seg.wav"
    occupied.write_bytes(b"prior segment")
    transcribe = Mock()
    monkeypatch.setattr(studio, "_transcribe", transcribe)
    writes = []

    def refuse_publish(staged, destination):
        assert os.path.isfile(staged)
        assert os.path.basename(destination) == "record_seg-1.wav"
        raise PermissionError("simulated publish failure")

    ordinary_write = wave.Wave_write.writeframes

    def write_then_fail(stream, frames):
        writes.append(len(frames))
        if len(writes) > 1:
            raise OSError("simulated partial write")
        ordinary_write(stream, frames)

    if failure == "write":
        monkeypatch.setattr(wave.Wave_write, "writeframes", write_then_fail)
    else:
        monkeypatch.setattr(studio_module, "publish_new_file", refuse_publish)
    studio._audio_pipeline(str(source))

    assert source.read_bytes() == original and occupied.read_bytes() == b"prior segment"
    assert {item.name for item in tmp_path.iterdir() if item.suffix in (".wav", ".tmp")} == {
        source.name, occupied.name}
    assert transcribe.call_count == 1 and transcribe.call_args.args == (str(source), "log_a")
    assert any(message[0] == "log_a" and
               message[1].startswith(studio_module.t("msg_audio_cut_fallback").split("%s")[0])
               for message in studio.q.queue)


def test_audio_pipeline_reports_full_silence(studio_app, tmp_path, monkeypatch):
    """全程静音就别送去转写：白跑一遍模型还多一条空历史。"""
    import lqa_studio as L

    studio, root = studio_app
    path = _write_test_wav(tmp_path / "silent.wav", [(3, 0.0)])
    calls = []
    monkeypatch.setattr(studio, "_transcribe", lambda p, box, **k: calls.append(p))
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: calls.append("hist"))
    studio._audio_pipeline(path)
    assert not calls, "全程静音不该转写、也不该登记历史"
    logs = []
    while not studio.q.empty():
        item = studio.q.get_nowait()
        if item[0] == "log_a":
            logs.append(item[1])
    assert any(line == L.t("msg_silent_kept") % os.path.basename(path) for line in logs), logs


@pytest.mark.parametrize(("mode", "outcome"), [
    ("pro", "saved"), ("lite", "reused"), ("pro", "decode_failed"),
    ("lite", "save_failed"), ("pro", "cancelled"), ("lite", "unreadable"),
])
def test_audio_delivery_uses_only_this_recordings_saved_transcript(
        studio_root, monkeypatch, tmp_path, mode, outcome):
    from pathlib import Path
    from types import SimpleNamespace

    import numpy as np

    import lqa_studio as studio_module

    output = tmp_path / "out"
    output.mkdir()
    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"),
                    txt_out_dir=str(output), onboarded=True)
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings)
    monkeypatch.setattr(studio_module, "save_settings", Mock(return_value=True))
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite == (mode == "lite")
    source = output / "record.wav"
    original = _write_test_wav(source, [(1, 0.3)], rate=16000)
    visible_sidecar = output / "other.txt"
    visible_sidecar.write_text("other job result\n", encoding="utf-8")
    studio._cur_media = str(visible_sidecar.with_suffix(".mp4"))
    studio._last_txt = str(visible_sidecar)
    studio._append(studio.txt_a, "earlier recording log")
    spoken = "这次录音 · 今回の録音 · 이번 녹음"
    body = "[  0.00-  0.70] " + spoken
    occupied = output / "record.txt"
    old_body = body + "\n" if outcome == "reused" else "existing result\n"
    occupied.write_text(old_body, encoding="utf-8")
    studio._audio_txt_path = str(occupied)
    saved = occupied if outcome == "reused" else output / "record-1.txt"
    copied, opened = Mock(return_value=True), Mock(return_value=True)
    monkeypatch.setattr(studio_module, "copy_text", copied)
    monkeypatch.setattr(studio, "_open_any", opened)
    monkeypatch.setattr(studio.toast, "show", Mock())
    segment = SimpleNamespace(start=0.0, end=0.7, text=spoken)
    fake_model = Mock()
    fake_model.transcribe.return_value = ([segment], None)
    monkeypatch.setattr(studio, "_get_model", lambda _name: fake_model)

    def decode(path, cancel):
        assert path == original
        if outcome == "cancelled":
            cancel.set()
        length = 0 if outcome == "decode_failed" else 16000
        return np.zeros(length, dtype=np.float32)

    monkeypatch.setattr(studio_module, "decode_16k", decode)
    if outcome == "save_failed":
        refuse = Mock(side_effect=PermissionError("simulated save failure"))
        monkeypatch.setattr(studio_module, "publish_new_file", refuse)
    if outcome == "unreadable":
        real_read = studio_module.read_text

        def refuse_copy_read(path):
            if Path(path) == saved:
                raise PermissionError("simulated read failure")
            return real_read(path)

        monkeypatch.setattr(studio_module, "read_text", refuse_copy_read)

    studio._audio_pipeline(original, auto_copy=True, auto_open=True)
    studio._pump()

    assert visible_sidecar.read_text(encoding="utf-8") == "other job result\n"
    assert occupied.read_text(encoding="utf-8") == old_body
    entry, = studio_module.history.search("", kind="audio")
    assert entry[1] == original
    assert not list(output.glob(".lqa-text-*.tmp"))
    if outcome in {"saved", "reused", "unreadable"}:
        assert entry[4] == body
        assert saved.read_text(encoding="utf-8") == body + "\n"
        opened.assert_called_once_with(str(saved))
        if outcome == "unreadable":
            copied.assert_not_called()
            assert "simulated read failure" in studio.txt_a.get("1.0", "end")
        else:
            copied.assert_called_once_with(body)
    else:
        assert entry[4] == ""
        assert not saved.exists()
        opened.assert_not_called()
        copied.assert_not_called()
        if outcome == "save_failed":
            assert refuse.call_count == 1
            assert refuse.call_args.args[1] == str(saved)

    opened.reset_mock()
    _click_audio_open_txt(studio, studio_module)
    if outcome in {"saved", "reused", "unreadable"}:
        opened.assert_called_once_with(str(saved))
    else:
        opened.assert_not_called()


def _click_audio_open_txt(studio, studio_module):
    candidates = [studio.pages["audio"]]
    while candidates:
        widget = candidates.pop()
        if isinstance(widget, studio_module.Button) and widget._text == studio_module.t("btn_open_txt"):
            widget._on_press(None)
            widget._on_release(None)
            return
        candidates.extend(widget.winfo_children())
    pytest.fail("No Open TXT button on the audio page")


@pytest.mark.parametrize("mode", ["pro", "lite"])
def test_audio_open_txt_follows_the_displayed_audio_result(studio_root, tmp_path, monkeypatch, mode):
    from pathlib import Path

    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"))
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", Mock(return_value=True))
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite is (mode == "lite")
    studio.select("audio")
    studio_root.update()
    opened, shown = Mock(return_value=True), Mock()
    monkeypatch.setattr(studio, "_open_any", opened)
    monkeypatch.setattr(studio.toast, "show", shown)
    unrelated = tmp_path / "manual.txt"
    unrelated.write_text("Manual transcription", encoding="utf-8")
    studio._cur_media = str(unrelated.with_suffix(".mp4"))
    studio._handle(("txt_path", str(unrelated)))

    _click_audio_open_txt(studio, studio_module)
    opened.assert_not_called()
    shown.assert_called_once_with(studio_module.tr("还没有转写结果 txt"), "warn")

    audio_result = Path(studio.out_audio) / "history.txt"
    body = "录音正文\n録音内容"
    audio_result.write_text(body, encoding="utf-8")
    studio._load_hist_txt_list()
    studio_root.deiconify()
    studio_root.update()
    studio.cb_hist_txt.current(0)
    studio.cb_hist_txt.event_generate("<<ComboboxSelected>>")
    assert studio.txt_a.get("1.0", "end-1c") == body
    assert studio._last_txt == str(unrelated)
    _click_audio_open_txt(studio, studio_module)
    opened.assert_called_once_with(str(audio_result))

    new_path = tmp_path / "review.txt"
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", Mock(return_value=str(new_path)))
    studio._save_as(studio.txt_a)
    assert new_path.read_text(encoding="utf-8") == body + "\n"
    assert studio._last_txt == str(unrelated)
    studio._handle(("txt_path", str(unrelated)))
    opened.reset_mock()
    _click_audio_open_txt(studio, studio_module)
    opened.assert_called_once_with(str(new_path))

    new_path.rename(tmp_path / "moved-review.txt")
    opened.reset_mock()
    _click_audio_open_txt(studio, studio_module)
    opened.assert_not_called()
    assert unrelated.read_text(encoding="utf-8") == "Manual transcription"
    assert audio_result.read_text(encoding="utf-8") == body


@pytest.mark.parametrize("trimmed", [False, True])
def test_audio_history_search_uses_the_saved_text_on_the_original_recording(
        studio_app, tmp_path, monkeypatch, trimmed):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    source = tmp_path / "record.wav"
    clips = [(2, 0.0), (3, 0.3), (2, 0.0)] if trimmed else [(1, 0.3)]
    _write_test_wav(source, clips, rate=16000)
    decoded = source.with_stem("record_seg") if trimmed else source
    phrase = "孤立条目 · searchable speech"
    body = "[  0.00-  0.50] " + phrase

    def decode(path, cancel):
        assert path == str(decoded)
        assert os.path.isfile(path)
        return bytes(studio_module.SR16)

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0, end=0.5, text=phrase)], None)
    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)

    studio._audio_pipeline(str(source))

    assert decoded.with_suffix(".txt").read_text(encoding="utf-8") == body + "\n"
    rows = studio_module.history.search("", kind="audio")
    assert len(rows) == 1 and rows[0][1] == str(source)
    assert studio_module.history.search(phrase, kind="audio") == rows
    assert rows[0][4] == body


def test_start_audio_refuses_when_disk_is_nearly_full(studio_app, monkeypatch):
    """磁盘放不下就别开始录：录到一半写满，1 小时的会也回不来。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show",
                        lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L, "disk_free", lambda p: 120 * 1024 * 1024)
    studio.cap = None
    studio.start_audio()
    root.update()
    assert studio.cap is None, "磁盘不够时不该开始录音"
    assert shown and shown[-1][1] == "err", shown

    # 余量偏低但够录：只提示，不拦
    shown.clear()
    monkeypatch.setattr(L, "disk_free", lambda p: 1024 * 1024 * 1024)
    started = []
    monkeypatch.setattr(L, "AudioCapture",
                        lambda *a, **k: started.append(1) or _NoCap())
    studio.start_audio()
    root.update()
    assert started, "余量偏低时应该允许录音"
    assert any(kind == "warn" for _text, kind in shown), shown


class _NoCap:
    """只用于确认走到「开始采集」这一步的假采集器。"""
    capturing = False
    error = ""

    def start(self, path, speaker_name=None):
        return ""

    def stop(self, timeout=0):
        return None


@pytest.mark.parametrize("mode", ["pro", "lite"])
def test_export_srt_writes_subtitle_file(studio_root, tmp_path, monkeypatch, mode):
    """保留识别和手动校正的时间轴；只有备注时不生成空字幕。"""
    from types import SimpleNamespace

    import lqa_studio as L

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings(), mode=mode))
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    studio = L.Studio(studio_root)
    assert studio.is_lite is (mode == "lite")
    shown = []
    monkeypatch.setattr(studio.toast, "show",
                        lambda text, kind="ok": shown.append((text, kind)))
    out = tmp_path / "out.srt"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(out))
    monkeypatch.setattr(L, "decode_16k", lambda path, cancel: bytes(4 * L.SR16))
    model = Mock()
    model.transcribe.return_value = ([
        SimpleNamespace(start=1.0, end=2.5, text="hello"),
        SimpleNamespace(start=3.0, end=4.0, text="第二句"),
    ], None)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)

    media = tmp_path / "synthetic.wav"
    assert studio._transcribe(str(media), "log_t") == str(media.with_suffix(".txt"))
    studio._pump()
    assert "[  1.00-  2.50] hello" in studio.txt_t.get("1.0", "end")
    studio.txt_t.configure(state="normal")
    studio.txt_t.insert("end-1c", "\n[00:01:02,500 – 00:01:03,750] 手动校时")
    studio._export_srt()
    assert shown[-1] == (L.t("msg_exported") % 3, "ok"), shown
    assert out.read_text(encoding="utf-8") == (
        "1\n00:00:01,000 --> 00:00:02,500\nhello\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n第二句\n\n"
        "3\n00:01:02,500 --> 00:01:03,750\n手动校时\n"
    )

    # 只有普通文本（没有时间轴）：不写空文件，给一句人话
    shown.clear()
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "手打的备注")
    studio.txt_t.configure(state="disabled")
    out2 = tmp_path / "should_not_exist.srt"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(out2))
    studio._export_srt()
    assert not out2.exists()
    assert shown and shown[-1][1] == "warn", shown
    studio_root.update()


@pytest.mark.parametrize("has_previous", [False, True])
def test_transcribe_write_failure_preserves_previous_result(
        studio_app, tmp_path, monkeypatch, has_previous):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, root = studio_app
    media = tmp_path / "synthetic.wav"
    output = tmp_path / "transcripts"
    output.mkdir()
    studio.st["txt_out_dir"] = str(output)
    target = output / "synthetic.txt"
    previous = b"previous transcript\n"
    attempted = output / "synthetic-1.txt" if has_previous else target
    if has_previous:
        target.write_bytes(previous)
    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="synthetic")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda _: model)
    save_history = Mock()
    monkeypatch.setattr(studio, "_hist_update_text", save_history)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    make_temp = studio_module.tempfile.NamedTemporaryFile

    def fail_write(stream):
        write = stream.write

        def interrupted(text):
            write(text[:3])
            raise OSError("injected transcript write failure")

        monkeypatch.setattr(stream, "write", interrupted)
        return stream

    def open_direct(path, mode, **kwargs):
        stream = open(path, mode, **kwargs)
        return fail_write(stream) if path == str(attempted) and mode == "w" else stream

    def open_staged(**kwargs):
        stream = make_temp(**kwargs)
        return fail_write(stream) if kwargs.get("dir") == str(output) else stream

    monkeypatch.setattr(studio_module, "open", open_direct, raising=False)
    monkeypatch.setattr(studio_module.tempfile, "NamedTemporaryFile", open_staged)

    saved = studio._transcribe(str(media), "log_t")
    studio._pump()

    if has_previous:
        assert target.read_bytes() == previous
    assert list(output.iterdir()) == ([target] if has_previous else [])
    assert saved is False
    save_history.assert_not_called()
    assert not getattr(studio, "_last_txt", None)
    assert "[  0.00-  1.00] synthetic" in studio.txt_t.get("1.0", "end")
    assert studio.txt_t.cget("state") == "normal"
    assert len(shown) == 1 and shown[0][1] == "err", shown
    assert attempted.name in shown[0][0]
    root.update()


@pytest.mark.parametrize(("prior_text", "expected_name"), [
    pytest.param(None, "sample.txt", id="new"),
    pytest.param("[  0.00-  1.00] sample\n\n", "sample.txt", id="same-text"),
    pytest.param("unrelated transcript\n", "sample-1.txt", id="collision"),
])
def test_transcribe_reports_actual_rename_in_shared_output(
        studio_app, tmp_path, monkeypatch, prior_text, expected_name):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _ = studio_app
    media = tmp_path / "sample.wav"
    output = tmp_path / "transcripts"
    output.mkdir()
    studio.st["txt_out_dir"] = str(output)
    default_target = output / "sample.txt"
    if prior_text is not None:
        default_target.write_bytes(prior_text.encode("utf-8"))

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="sample")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    monkeypatch.setattr(studio, "_hist_update_text", Mock())
    monkeypatch.setattr(studio.toast, "show", Mock())

    saved = studio._transcribe(str(media), "log_t", bind_edit_target=True)
    studio._pump()

    expected = output / expected_name
    log = studio.txt_t.get("1.0", "end")
    collision_notice = studio_module.tr("同名结果已存在，另存为 %s") % expected_name
    assert (collision_notice in log) == (expected != default_target)
    assert (studio_module.t("msg_saved_txt") % expected_name) in log
    assert saved == studio._txt_edit_target == str(expected)
    assert expected.read_text(encoding="utf-8").strip() == "[  0.00-  1.00] sample"
    if prior_text is not None:
        assert default_target.read_bytes() == prior_text.encode("utf-8")


@pytest.mark.parametrize(("previous", "late_names", "expected_name"), [
    pytest.param(None, ("take.txt",), "take-1.txt", id="base-name"),
    pytest.param(b"previous transcript\n", ("take-1.txt",), "take-2.txt", id="numbered-name"),
    pytest.param(None, ("take.txt", "take-1.txt", "take-2.txt"), None, id="retry-limit"),
])
def test_transcribe_does_not_replace_a_late_output(
        studio_app, tmp_path, monkeypatch, previous, late_names, expected_name):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _ = studio_app
    media = tmp_path / "take.wav"
    target = media.with_suffix(".txt")
    if previous is not None:
        target.write_bytes(previous)

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="new text")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    update_history = Mock()
    monkeypatch.setattr(studio, "_hist_update_text", update_history)
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    make_temp = studio_module.tempfile.NamedTemporaryFile
    late_paths = iter(tmp_path / name for name in late_names)
    incoming = {}

    def occupy_after_selection(**kwargs):
        stream = make_temp(**kwargs)
        if kwargs.get("prefix") == ".lqa-text-":
            late_path = next(late_paths, None)
            if late_path is not None:
                content = ("written by another task: " + late_path.name).encode("utf-8")
                with late_path.open("xb") as other_output:
                    other_output.write(content)
                incoming[late_path] = content
        return stream

    with monkeypatch.context() as fault:
        fault.setattr(studio_module.tempfile, "NamedTemporaryFile", occupy_after_selection)
        saved = studio._transcribe(str(media), "log_t", bind_edit_target=True)
    studio._pump()

    assert all(late_path.read_bytes() == content for late_path, content in incoming.items())
    assert {late_path.name for late_path in incoming} == set(late_names)
    if previous is not None:
        assert target.read_bytes() == previous
    assert not list(tmp_path.glob(".lqa-text-*"))
    if expected_name is None:
        assert saved is False
        assert studio._txt_edit_target is None
        assert {path.name for path in tmp_path.glob("*.txt")} == set(late_names)
        update_history.assert_not_called()
        assert shown.call_args.args[1] == "err"
    else:
        expected = tmp_path / expected_name
        assert saved == studio._last_txt == studio._txt_edit_target == str(expected)
        assert expected.read_text(encoding="utf-8") == "[  0.00-  1.00] new text\n"
        update_history.assert_called_once()


@pytest.mark.parametrize("shared_output", [False, True])
def test_transcribe_preserves_unreadable_same_name_txt(
        studio_app, tmp_path, monkeypatch, shared_output):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _ = studio_app
    media = tmp_path / "synthetic.wav"
    output = tmp_path / "transcripts" if shared_output else tmp_path
    output.mkdir(exist_ok=True)
    studio.st["txt_out_dir"] = str(output) if shared_output else ""
    existing = output / "synthetic.txt"
    previous = "旧转写\n".encode("utf-8")
    existing.write_bytes(previous)
    occupied = output / "synthetic-1.txt"
    occupied.write_bytes(b"another transcript\n")
    expected = output / "synthetic-2.txt"

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="new transcript")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    monkeypatch.setattr(studio, "_hist_update_text", Mock())
    monkeypatch.setattr(studio.toast, "show", Mock())
    denied = []
    open_file = utils.io.open

    def deny_existing_read(path, mode="r", *args, **kwargs):
        if path == str(existing) and mode == "r":
            denied.append(path)
            raise PermissionError(13, "injected transcript read failure", path)
        return open_file(path, mode, *args, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(utils.io, "open", deny_existing_read)
        saved = studio._transcribe(str(media), "log_t", bind_edit_target=True)
    studio._pump()

    assert denied == [str(existing)]
    assert existing.read_bytes() == previous
    assert occupied.read_bytes() == b"another transcript\n"
    assert saved == studio._last_txt == studio._txt_edit_target == str(expected)
    assert expected.read_text(encoding="utf-8") == "[  0.00-  1.00] new transcript\n"


def test_batch_transcribe_retries_after_publish_failure(studio_app, tmp_path, monkeypatch):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, root = studio_app
    retry_media, good_media = tmp_path / "retry.wav", tmp_path / "good.wav"
    retry_output = retry_media.with_suffix(".txt")
    good_output = good_media.with_suffix(".txt")
    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="synthetic")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda _: model)
    monkeypatch.setattr(studio, "_batch_summary", lambda files, outputs, *a, **k: None)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    publish = studio_module.publish_new_file

    def blocked(source, destination):
        if destination == str(retry_output):
            raise PermissionError(13, "injected transcript publish failure", source, None, destination)
        return publish(source, destination)

    with monkeypatch.context() as fault:
        fault.setattr(studio_module, "publish_new_file", blocked)
        studio._batch_transcribe_worker([str(retry_media), str(good_media)])
        studio._pump()

    assert not retry_output.exists()
    assert studio._batch_pending == [str(retry_media)]
    assert good_output.read_text(encoding="utf-8") == "[  0.00-  1.00] synthetic\n"
    assert shown == [
        (studio_module.t("msg_batch_partial") % (1, 1, retry_media.name), "err"),
        (studio_module.t("msg_batch_pending") % 1, "warn"),
    ]
    assert not list(tmp_path.glob(".lqa-text-*"))

    studio._batch_transcribe_worker(studio._batch_pending)
    studio._pump()
    assert studio._batch_pending == []
    assert retry_output.read_bytes() == good_output.read_bytes()
    assert shown[-1] == (studio_module.t("msg_batch_trans_done") % 1, "ok")
    root.update()


def test_jump_timestamp_reports_playback_failure(studio_app, tmp_path, monkeypatch):
    """点时间戳播放失败要说一句，不能静默 pass（没装 ffplay 时看起来像按钮坏了）。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show",
                        lambda text, kind="ok": shown.append((text, kind)))

    # 没有当前媒体：提示，而不是什么都不做
    studio._cur_media = None
    assert studio._play_from("3.0") is False
    assert shown and shown[-1][1] == "warn", shown

    # 有媒体但 ffplay 起不来：给出错误原因
    media = tmp_path / "a.wav"
    media.write_bytes(b"x")
    studio._cur_media = str(media)
    shown.clear()

    def boom(cmd):
        raise FileNotFoundError("ffplay not found")

    monkeypatch.setattr(L, "popen_hidden", boom)
    assert studio._play_from("3.0") is False
    assert shown and shown[-1][1] == "err" and "ffplay" in shown[-1][0], shown

    # 正常情况：带 -ss 起播
    calls = []
    monkeypatch.setattr(L, "popen_hidden", lambda cmd: calls.append(cmd))
    assert studio._play_from("3.5") is True
    assert calls and calls[-1][calls[-1].index("-ss") + 1] == "3.5", calls

    # 点时间戳走同一个入口
    shown.clear()
    monkeypatch.setattr(L, "popen_hidden", boom)
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "[3.00-5.00] hello")
    studio.txt_t.configure(state="disabled")
    root.update()
    import types
    studio._jump_ts(types.SimpleNamespace(x=8, y=8))
    assert shown and shown[-1][1] == "err", shown


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize("timecode,seek", [
    ("  [ 120.00 - 125.00 ]", "120.00"),
    ("  [00:00:03,250 - 00:00:04,125]", "3.25"),
    ("\t[01:02.50–01:03.25]", "62.5"),
], ids=["decimal-seconds", "comma-clock", "minute-clock"])
def test_transcript_seek_uses_displayed_timecode(studio_root, tmp_path, monkeypatch, mode, timecode, seek):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio = _open_settings(studio_root, tmp_path, mode=mode)
    assert studio.is_lite == (mode == "lite")
    studio.select("text")
    studio_root.deiconify()
    media = tmp_path / "synthetic.wav"
    media.write_bytes(b"synthetic media")
    studio._cur_media = str(media)
    started = Mock()
    monkeypatch.setattr(studio_module, "popen_hidden", started)
    text = studio.txt_t
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", f"前一行的备注 😀\n{timecode} 校对后的台词\n")
    studio._tag_timestamps()

    ranges = text.tag_ranges("ts")
    assert len(ranges) == 2
    marker_start, marker_end = ranges
    assert text.get(marker_start, marker_end) == timecode.lstrip()
    assert text.tag_bind("ts", "<Button-1>", None)
    text.see(marker_start)
    studio_root.update()
    left, top, width, height = text.bbox(marker_start)
    studio._jump_ts(SimpleNamespace(x=left + width // 2, y=top + height // 2))
    started.assert_called_once_with(["ffplay", "-nodisp", "-autoexit", "-ss", seek, str(media)])


def test_transcript_seek_does_not_tag_notes_or_invalid_timecodes(studio_app):
    studio, _root = studio_app
    text = studio.txt_t
    text.configure(state="normal")
    text.delete("1.0", "end")
    text.insert("1.0", "备注内的 [1.00-2.00] 不是跳转入口\n[00::03-00:00:04] 无效时码\n")
    studio._tag_timestamps()
    assert not text.tag_ranges("ts")


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize("autosave", [True, False], ids=["autosave", "manual-save"])
def test_transcript_edit_refreshes_seek_links(studio_root, tmp_path, monkeypatch, mode, autosave):
    studio = _open_settings(studio_root, tmp_path, mode=mode, autosave_transcript=autosave)
    assert studio.is_lite == (mode == "lite")
    studio.select("text")
    studio._handle(("edit_t", None))
    text = studio.txt_t
    text.delete("1.0", "end")
    text.insert("1.0", "[2.00-4.00] original transcript\n")
    studio._tag_timestamps()
    binding = text.tag_bind("ts", "<Button-1>", None)
    assert binding and len(text.tag_ranges("ts")) == 2

    refresh = Mock(wraps=studio._tag_timestamps)
    monkeypatch.setattr(studio, "_tag_timestamps", refresh)
    marker = "[00:01:02,500 - 00:01:04,125]"
    updated = f"{marker} 校对台词\n"
    for draft in ("[3.00-4.00] first correction\n", updated):
        text.delete("1.0", "end")
        text.insert("1.0", draft)
        studio._on_txt_edited()
    assert bool(getattr(studio, "_txt_autosave_job", None)) == autosave
    assert not text.tag_ranges("ts")

    deadline = time.monotonic() + 2.5
    while not refresh.called and time.monotonic() < deadline:
        studio_root.update()
        time.sleep(0.01)
    refresh.assert_called_once_with()
    start, end = text.tag_ranges("ts")
    assert text.get(start, end) == marker
    assert text.tag_bind("ts", "<Button-1>", None) == binding
    assert text.get("1.0", "end-1c") == updated
    assert text.edit_modified()


def test_list_empty_states_have_hierarchy_and_fit_short_results(studio_app):
    """历史与语言包空状态有主次层级，矮结果区优先保留完整标题。"""
    import i18n
    from theme import T

    studio, root = studio_app
    root.deiconify()
    root.geometry("1000x700")
    for _ in range(6):
        root.update_idletasks()
        root.update()

    # 只改当前列表视图状态，不触碰历史数据库。
    studio.lb_hist.delete(0, "end")
    studio._hist_flt = ("", None, None, None, "created")
    studio.sw_hist_missing.set(False)
    studio._update_hist_empty_state()
    root.update()
    assert studio.lb_hist_empty.cget("text") == i18n.t("empty_hist_title")
    assert studio.lb_hist_empty_hint.cget("text") == i18n.t("empty_hist_hint")
    assert "bold" in str(studio.lb_hist_empty.cget("font"))

    studio._hist_flt = ("missing-name", None, None, None, "created")
    studio._update_hist_empty_state()
    assert studio.lb_hist_empty.cget("text") == i18n.t("empty_hist_filtered_title")
    assert studio.lb_hist_empty_hint.cget("text") == i18n.t("empty_hist_filtered_hint")

    studio.select("lang")
    for _ in range(6):
        root.update_idletasks()
        root.update()
    host = studio.lang_result_host
    assert studio.lb_lang_empty.cget("text") == i18n.t("empty_lang_title")
    if host.winfo_height() < int(90 * T.scale):
        assert not studio.lb_lang_empty_hint.winfo_manager()
    else:
        assert studio.lb_lang_empty_hint.winfo_manager()
    assert studio.lb_lang_empty.winfo_height() >= studio.lb_lang_empty.winfo_reqheight() - 2

    no_hit = i18n.t("msg_lang_no_hit") % "sword"
    studio._set_lang_empty_state(no_hit, i18n.t("empty_lang_nohit_hint"))
    root.update_idletasks()
    assert studio.lb_lang_empty.cget("text") == no_hit
    assert studio.lb_lang_empty_hint.cget("text") == i18n.t("empty_lang_nohit_hint")


def test_build_diagnostics_is_usable_without_a_window(tmp_path, monkeypatch):
    """诊断包逻辑要能脱离界面调用（--diag 就靠它）：内容完整、密钥打码。"""
    import json as _json
    import zipfile
    import lqa_studio as L
    import utils as U

    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "error.log").write_text("boom sk-secret-12345678\n", encoding="utf-8")
    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(logs))
    monkeypatch.setattr(L, "self_check_items", lambda st: [])

    st = dict(U.default_settings())
    st["feishu_token"] = "FAKEsheetToken0001"
    st["llm_api_key"] = "sk-secret-12345678"
    out = tmp_path / "diag.zip"
    assert L.build_diagnostics(st, str(out), lite=True) == str(out)

    with zipfile.ZipFile(str(out)) as z:
        names = set(z.namelist())
        settings = z.read("settings.json").decode("utf-8")
        meta = z.read("meta.txt").decode("utf-8")
        err = z.read("logs/error.log").decode("utf-8")
    assert {"selfcheck.txt", "settings.json", "meta.txt"} <= names
    assert "FAKEsheetToken0001" not in settings, "密钥不能进诊断包"
    assert "sk-secret-12345678" not in settings
    data = _json.loads(settings)
    assert data["feishu_token"].endswith("***")
    assert "mode=lite" in meta
    assert ("v%s" % L.APP_VER) in meta
    assert "sk-secret-12345678" not in err, "日志里的密钥要打码"


@pytest.mark.parametrize("mode", ("pro", "lite"))
def test_generated_padded_timestamps_seek_in_current_media(studio_root, tmp_path, monkeypatch, mode):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    monkeypatch.setattr(studio_module, "load_settings", lambda: dict(utils.default_settings(), mode=mode))
    monkeypatch.setattr(studio_module, "save_settings", lambda settings: True)
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite is (mode == "lite")
    studio.select("text")
    studio_root.deiconify()
    studio_root.update()
    media = tmp_path / "speech.wav"
    media.write_bytes(b"synthetic media")
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(4 * studio_module.SR16))
    model = Mock()
    model.transcribe.return_value = ([
        SimpleNamespace(start=0.25, end=1.5, text="First line."),
        SimpleNamespace(start=2, end=3.75, text="第二句。"),
    ], None)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    play = Mock()
    monkeypatch.setattr(studio_module, "popen_hidden", play)
    with monkeypatch.context() as threads:
        threads.setattr(studio_module.threading, "Thread", lambda target, args, daemon:
                        Mock(start=lambda: target(*args)))
        studio._start_single_transcribe(str(media))
    while not studio.q.empty():
        studio._handle(studio.q.get_nowait())

    text = studio.txt_t
    expected = ("[  0.25-  1.50]", "[  2.00-  3.75]")
    body = text.get("1.0", "end-1c")
    assert all(stamp in body for stamp in expected)
    assert media.with_suffix(".txt").read_text(encoding="utf-8") == (
        "[  0.25-  1.50] First line.\n[  2.00-  3.75] 第二句。\n")
    marks = text.tag_ranges("ts")
    assert [text.get(first, last) for first, last in zip(marks[::2], marks[1::2])] == list(expected)
    for index, seconds in zip(marks[::2], ("0.25", "2.00")):
        text.see(index)
        studio_root.update()
        left, top, width, height = text.bbox(index)
        position = {"x": left + width // 2, "y": top + height // 2}
        for event in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
            text.event_generate(event, **position)
        studio_root.update()
        play.assert_called_once_with(["ffplay", "-nodisp", "-autoexit", "-ss", seconds, str(media)])
        play.reset_mock()


def test_transcript_timestamp_style_keeps_the_original_text_and_click(studio_app):
    import lqa_studio as L

    studio, _ = studio_app
    sample = ("[0.00-4.80] Check the beacon.\n[4.80-9.10] 检查信标。\n"
              "[  9.10-\n 10.20] Not a timestamp.")
    studio._handle(("log_t", sample))
    studio._handle(("edit_t", None))

    text = studio.txt_t
    assert text.get("1.0", "end-1c") == sample + "\n"
    tagged = text.tag_ranges("ts")
    assert [text.get(tagged[i], tagged[i + 1]) for i in range(0, len(tagged), 2)] == [
        "[0.00-4.80]", "[4.80-9.10]",
    ]
    start, end = text.tag_ranges("cjk_wrap")
    assert text.get(start, end) == sample.splitlines()[1]
    assert text.tag_cget("ts", "foreground") == L.T.dim2
    assert text.tk.call(text._w, "tag", "bind", "ts", "<Button-1>")


def test_about_feature_rows_share_one_description_column(studio_app):
    """功能清单的说明要从同一列开始：按行内名字自然宽度排会参差不齐。

    日文模块名长短差很多（「文字起こし」vs「スクリーンショット」），原来
    每行说明都跟在自己名字后面，换行后的第二行看着像掉回了左边。
    """
    from i18n import set_lang

    studio, root = studio_app
    root.deiconify()
    try:
        for lang in ("ja", "zh"):
            set_lang(lang)
            studio.st["ui_lang"] = lang
            studio._rebuild_ui()
            studio.select("about")
            root.geometry("1000x700")
            for _ in range(8):
                root.update_idletasks()
                root.update()
            import lqa_studio as L
            from widgets import Card

            card = None
            for w in _all_desc(studio.sc_about.inner):
                if not isinstance(w, Card):
                    continue
                if any(isinstance(c, tk.Label) and c.cget("text") == L.t("card_features")
                       for c in _all_desc(w.inner)):
                    card = w
                    break
            assert card is not None, "%s 找不到功能卡片" % lang
            descs = []
            for w in _all_desc(card.inner):
                if w.winfo_class() != "Label" or not w.winfo_ismapped():
                    continue
                try:
                    wl = int(w.cget("wraplength") or 0)
                except Exception:
                    continue
                if wl > 0 and w.winfo_width() > 300 and len(str(w.cget("text"))) > 12:
                    descs.append(w)
            assert len(descs) >= 5, (lang, len(descs))
            xs = {w.winfo_rootx() for w in descs}
            assert max(xs) - min(xs) <= 2, (
                "%s 功能说明没有对齐成一列：%r" % (lang, sorted(xs)))
            for w in descs:
                assert int(w.cget("wraplength")) <= w.winfo_width() + 1, (
                    "%s 换行宽度超过控件宽度：%r" % (lang, w.cget("text")))
    finally:
        set_lang("zh")


def test_transcript_edits_autosave_back_to_the_same_txt(studio_app, tmp_path, monkeypatch):
    """改完转写结果要写回原 txt：纠完专名忘了点「另存为」，文件里还是旧内容。"""
    studio, root = studio_app
    media = tmp_path / "a.wav"
    media.write_bytes(b"x")
    txt = tmp_path / "a.txt"
    txt.write_text("old line\n", encoding="utf-8")
    studio._cur_media = str(media)
    studio._last_txt = str(txt)

    studio._handle(("edit_t", str(txt)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t._ph = False
    studio.txt_t.insert("1.0", "new line 1\nnew line 2")
    studio.txt_t.configure(state="disabled")

    assert studio._flush_txt_autosave() is True
    assert txt.read_text(encoding="utf-8") == "new line 1\nnew line 2\n"
    assert studio.lb_txt_saved.cget("text"), "写回后要显示保存位置"

    # 内容没变就不重复写盘（也不该报成功）
    assert studio._flush_txt_autosave() is False
    # 关掉开关就不写
    studio.st["autosave_transcript"] = False
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "yet another")
    studio.txt_t.configure(state="disabled")
    assert studio._flush_txt_autosave() is False
    assert txt.read_text(encoding="utf-8") == "new line 1\nnew line 2\n"
    studio.st["autosave_transcript"] = True

    # 正在转写时别抢着写
    studio._trans_busy = True
    assert studio._flush_txt_autosave() is False
    studio._trans_busy = False

    # 编辑事件要接到自动保存上，设置页开关能落到 st
    assert studio.txt_t.bind("<KeyRelease>"), "编辑框没绑自动保存"
    studio._set_autosave_txt(False)
    assert studio.st["autosave_transcript"] is False
    studio._set_autosave_txt(True)
    assert studio.st["autosave_transcript"] is True
    root.update()


@pytest.mark.parametrize("edition,scenario", [
    ("pro", "pending"),
    ("lite", "manual"),
    ("pro", "unsaved"),
    ("lite", "readonly"),
])
def test_settings_rebuild_preserves_transcript(studio_root, tmp_path, monkeypatch,
                                               edition, scenario):
    from i18n import t

    studio = _open_settings(studio_root, tmp_path, mode=edition, theme="dark", ui_lang="zh",
                            autosave_transcript=scenario != "manual")
    studio.select("text")
    original = "[  1.25-  3.75] 原来的转写"
    output = tmp_path / "已保存.txt"
    target = str(output) if scenario in ("pending", "manual") else None
    studio._handle(("log_t", original))
    if target:
        output.write_text(original + "\n", encoding="utf-8")
        studio._handle(("txt_path", target))
    if scenario != "readonly":
        studio._handle(("edit_t", target))
        studio.txt_t.insert("end", "校正后的内容\n")
        if scenario == "pending":
            studio._on_txt_edited()

    old_widget = studio.txt_t
    body = old_widget.get("1.0", "end-1c")
    state = old_widget.cget("state")
    modified = old_widget.edit_modified()
    old_job = getattr(studio, "_txt_autosave_job", None)
    old_timing_job = getattr(studio, "_txt_timing_job", None)
    studio.select("settings")
    studio.cb_theme.set("light")
    studio.cb_ui_lang.set("en")
    studio.save_st()
    studio.select("text")

    assert not old_widget.winfo_exists()
    assert studio.txt_t.get("1.0", "end-1c") == body
    assert not studio.txt_t._ph
    assert studio.txt_t.cget("state") == state
    assert studio.txt_t.edit_modified() == modified
    assert studio._txt_edit_target == target
    if state == "normal":
        stamp = studio.txt_t.tag_nextrange("ts", "1.0")
        assert stamp and studio.txt_t.get(*stamp) == "[  1.25-  3.75]"
        assert studio.txt_t.tag_bind("ts", "<Button-1>", None)
    if target:
        opened = []
        monkeypatch.setattr(studio, "_open_any", opened.append)
        studio._open_last_txt(use_transcript_target=True)
        assert opened == [target]
        assert studio.lb_txt_saved.cget("text") == t("msg_saved_at") % utils.shorten(target, 70)
        assert output.read_text(encoding="utf-8") == original + "\n"
    if scenario == "pending":
        active_jobs = studio_root.tk.call("after", "info")
        assert old_job and old_job not in active_jobs
        assert old_timing_job and old_timing_job not in active_jobs
        new_job = studio._txt_autosave_job
        assert new_job in active_jobs
        assert studio._flush_txt_autosave()
        assert new_job not in studio_root.tk.call("after", "info")
        assert output.read_text(encoding="utf-8") == body
    else:
        assert not getattr(studio, "_txt_autosave_job", None)
        assert not studio._flush_txt_autosave()
        if target:
            assert output.read_text(encoding="utf-8") == original + "\n"
        else:
            assert not output.exists()


@pytest.mark.parametrize("edition,entry,outcome", [
    ("pro", "single", "saved"),
    ("lite", "batch", "saved"),
    ("lite", "resume", "saved"),
    ("lite", "single", "locked"),
    ("pro", "batch", "locked"),
    ("pro", "resume", "missing"),
    ("pro", "single", "disabled"),
    ("lite", "batch", "unchanged"),
    ("pro", "batch", "cancelled"),
])
def test_transcript_start_preserves_pending_edits(
        batch_resume_studio, tmp_path, monkeypatch, edition, entry, outcome):
    import lqa_studio as studio_module

    studio = batch_resume_studio
    if edition == "lite":
        studio.st["mode"] = edition
        studio._rebuild_ui()
    assert studio.is_lite == (edition == "lite")
    studio.st["autosave_transcript"] = outcome != "disabled"
    studio.select("text")
    previous_media = tmp_path / "original.wav"
    next_media = tmp_path / "next.wav"
    for media in (previous_media, next_media):
        media.write_bytes(b"synthetic media")
    result = previous_media.with_suffix(".txt")
    previous_text = "checked transcript\n" if outcome == "unchanged" else "old transcript\n"
    if outcome != "missing":
        result.write_text(previous_text, encoding="utf-8")
    studio._cur_media = str(previous_media)
    studio.lb_file.configure(text=previous_media.name)
    studio._handle(("edit_t", str(result)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "checked transcript")
    studio._on_txt_edited()
    assert bool(getattr(studio, "_txt_autosave_job", None)) == (outcome != "disabled")
    assert studio.txt_t.edit_modified()
    if result.exists():
        assert result.read_text(encoding="utf-8") == previous_text

    def find_button(parent, label):
        for child in parent.winfo_children():
            if isinstance(child, studio_module.Button) and child._text == label:
                return child
            nested = find_button(child, label)
            if nested is not None:
                return nested
        return None

    if entry == "single":
        studio.var_path.set(str(next_media))
        button = find_button(studio.pages["text"], studio_module.t("btn_transcribe"))
    elif entry == "batch":
        selection = () if outcome == "cancelled" else (str(next_media),)
        monkeypatch.setattr(studio_module.filedialog, "askopenfilenames", lambda **_: selection)
        button = find_button(studio.pages["text"], studio_module.t("btn_batch_transcribe"))
    else:
        studio._batch_pending = [str(next_media)]
        studio._sync_batch_resume_button()
        button = studio.btn_resume

    launches, writes = [], []
    toast = Mock()
    monkeypatch.setattr(studio.toast, "show", toast)
    replace = studio_module.os.replace
    error = PermissionError("injected write failure")

    def write(source, destination):
        if destination == str(result):
            writes.append(destination)
            if outcome == "locked":
                raise error
        return replace(source, destination)

    def worker(target, args, daemon):
        def start():
            saved = result.read_text(encoding="utf-8") if result.exists() else None
            launches.append((target.__name__, saved))
        return Mock(start=start)

    with monkeypatch.context() as effects:
        effects.setattr(studio_module.os, "replace", write)
        effects.setattr(studio_module.threading, "Thread", worker)
        button._on_press(None)
        button._on_release(None)

    if outcome in ("locked", "missing", "cancelled"):
        assert launches == [] and not studio._trans_busy
        assert studio._cur_media == str(previous_media)
        assert studio.lb_file.cget("text") == previous_media.name
        assert studio._txt_edit_target == str(result)
        assert studio.txt_t.get("1.0", "end-1c") == "checked transcript"
        assert studio.txt_t.edit_modified()
        if outcome == "missing":
            assert not result.exists()
        else:
            assert result.read_text(encoding="utf-8") == previous_text
        if outcome == "cancelled":
            toast.assert_not_called()
        else:
            message, kind = toast.call_args.args
            assert kind == "err"
            detail = str(error) if outcome == "locked" else result.name
            assert detail in message
    else:
        worker_name = "_transcribe_job" if entry == "single" else "_batch_transcribe_worker"
        expected_text = previous_text if outcome == "disabled" else "checked transcript\n"
        assert launches == [(worker_name, expected_text)]
        assert studio._txt_edit_target is None
        assert not studio.txt_t.get("1.0", "end-1c")
        assert not getattr(studio, "_txt_autosave_job", None)
        assert writes == ([str(result)] if outcome == "saved" else [])
        toast.assert_not_called()


@pytest.mark.parametrize("edition", ["pro", "lite"])
@pytest.mark.parametrize("external_edit", [False, True], ids=["autosave", "conflict"])
def test_self_update_saves_pending_transcript_before_launch(
        studio_root, tmp_path, monkeypatch, edition, external_edit):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace

    import i18n
    import lqa_studio as studio_module

    studio = _open_settings(studio_root, tmp_path, mode=edition, ui_lang="en")
    studio.select("text")
    target = tmp_path / "original.txt"
    saved_copy = tmp_path / "copy.txt"
    external = b"external revision\r\n"
    draft = "edited during download"
    target.write_bytes(b"original transcript\r\n")
    studio._handle(("edit_t", str(target)))

    downloading, downloaded = Event(), Event()

    def download(*_args, **_kwargs):
        downloading.set()
        assert downloaded.wait(10)
        return True, str(tmp_path / "_update.zip")

    launched_with = []

    def launch(_command):
        saved = saved_copy if external_edit else target
        launched_with.append(saved.read_text(encoding="utf-8") if saved.exists() else None)

    helper = Mock(side_effect=launch)
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "check_update",
                        lambda *_: {"ok": True, "newer": True, "latest": "v9.9.9"})
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "download_release", download)
    monkeypatch.setattr(studio_module, "apply_update", lambda *_, **__: (True, str(tmp_path / "helper")))
    monkeypatch.setattr(studio_module, "subprocess", SimpleNamespace(Popen=helper))

    with ThreadPoolExecutor(max_workers=1) as workers:
        studio._update_busy = True
        attempt = workers.submit(studio._update_worker)
        try:
            assert downloading.wait(10)
            studio.txt_t.delete("1.0", "end")
            studio.txt_t.insert("1.0", draft)
            if external_edit:
                target.write_bytes(external)
        finally:
            downloaded.set()
        attempt.result(timeout=10)
        helper.assert_not_called()
        assert studio._update_busy
        studio._do_update()
        shown.assert_called_once_with(i18n.t("msg_update_busy"), "warn")
        studio._pump()

        if external_edit:
            helper.assert_not_called()
            assert studio_root.winfo_exists() and not studio._update_busy
            assert studio.lb_status.cget("text") == i18n.t("msg_ready")
            shown.assert_called_with(i18n.t("msg_txt_autosave_conflict"), "warn")
            assert target.read_bytes() == external
            assert studio.txt_t.get("1.0", "end-1c") == draft and studio.txt_t.edit_modified()
            monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **_: str(saved_copy))
            studio._save_as(studio.txt_t)
            assert not studio.txt_t.edit_modified()

            studio._update_busy = True
            workers.submit(studio._update_worker).result(timeout=10)
            studio._pump()
            assert target.read_bytes() == external

    helper.assert_called_once()
    assert launched_with == [draft + "\n"]
    with pytest.raises(tk.TclError):
        studio_root.winfo_exists()


@pytest.mark.parametrize("edition,language,moment", [
    ("pro", "zh", "before-save"),
    ("lite", "en", "before-rebuild"),
    ("pro", "ja", "while-staging"),
    ("lite", "ko", "removed-while-staging"),
])
def test_transcript_autosave_preserves_external_edits(
        studio_root, tmp_path, monkeypatch, edition, language, moment):
    import i18n
    import lqa_studio as studio_module

    studio = _open_settings(studio_root, tmp_path, mode=edition, ui_lang=language)
    studio.select("text")
    target = tmp_path / "transcript.txt"
    original = b"original line\r\n"
    external = b"external line\r\n"
    draft = "corrected in Studio"
    target.write_bytes(original)
    initial = target.stat()
    studio._handle(("log_t", "original line"))
    studio._handle(("edit_t", str(target)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", draft)

    if moment in ("before-save", "before-rebuild"):
        target.write_bytes(external)
        os.utime(target, ns=(initial.st_atime_ns, initial.st_mtime_ns))
    if moment == "before-rebuild":
        studio._on_txt_edited()
        studio._rebuild_ui()

    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    named_temporary_file = studio_module.tempfile.NamedTemporaryFile

    def stage_with_external_change(**kwargs):
        if moment == "removed-while-staging":
            target.unlink()
        else:
            target.write_bytes(external)
        return named_temporary_file(**kwargs)

    with monkeypatch.context() as staging:
        if moment in ("while-staging", "removed-while-staging"):
            staging.setattr(studio_module.tempfile, "NamedTemporaryFile", stage_with_external_change)
        assert not studio._flush_txt_autosave()

    removed = moment == "removed-while-staging"
    if removed:
        assert not target.exists()
    else:
        assert target.read_bytes() == external
    shown.assert_called_once_with(i18n.STRINGS[language]["msg_txt_autosave_conflict"], "warn")
    assert studio.txt_t.get("1.0", "end-1c") == draft and studio.txt_t.edit_modified()
    assert not studio._reset_transcript_output()
    assert studio.txt_t.get("1.0", "end-1c") == draft and studio.txt_t.edit_modified()
    assert not list(tmp_path.glob(".lqa-text-*.tmp"))

    copy = tmp_path / "separate.txt"
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **_: str(copy))
    studio._save_as(studio.txt_t)
    assert copy.read_text(encoding="utf-8") == draft + "\n"
    assert not studio.txt_t.edit_modified()
    for extra in (" first", " second"):
        studio.txt_t.insert("end-1c", extra)
        assert studio._flush_txt_autosave()
    assert copy.read_text(encoding="utf-8") == draft + " first second\n"
    if removed:
        assert not target.exists()
    else:
        assert target.read_bytes() == external


def test_transcript_autosave_keeps_window_open_on_conflict(studio_app, tmp_path, monkeypatch):
    import sys

    import lqa_studio as studio_module

    studio, root = studio_app
    target = tmp_path / "transcript.txt"
    copy = tmp_path / "copy.txt"
    external = b"external revision\r\n"
    target.write_bytes(b"original\r\n")
    studio._handle(("edit_t", str(target)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "draft in the editor")
    target.write_bytes(external)
    shown = Mock()
    closed = Mock()
    saved_settings = Mock(return_value=True)
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py"])
    monkeypatch.setattr(studio_module.tk, "Tk", lambda: root)
    monkeypatch.setattr(studio_module, "Studio", lambda _root, **kwargs: studio)
    monkeypatch.setattr(studio_module, "claim_single_instance", lambda _name: True)
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(studio_module, "_install_crash_log", lambda _root: None)
    monkeypatch.setattr(studio_module, "save_settings", saved_settings)
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **_: str(copy))
    monkeypatch.setattr(studio.toast, "show", shown)

    def run_close_sequence():
        close_command = root.protocol("WM_DELETE_WINDOW")
        with monkeypatch.context() as closing:
            closing.setattr(root, "destroy", closed)
            root.tk.call(close_command)
            closed.assert_not_called()
            saved_settings.assert_not_called()
            shown.assert_called_once_with(studio_module.t("msg_txt_autosave_conflict"), "warn")
            assert target.read_bytes() == external
            assert studio.txt_t.edit_modified()

            studio._save_as(studio.txt_t)
            root.tk.call(close_command)
            closed.assert_called_once_with()
            saved_settings.assert_called_once()
        assert target.read_bytes() == external
        assert copy.read_text(encoding="utf-8") == "draft in the editor\n"

    monkeypatch.setattr(root, "mainloop", run_close_sequence)
    studio_module.main()


def test_transcript_autosave_accepts_edits_already_on_disk(studio_app, tmp_path, monkeypatch):
    studio, _root = studio_app
    target = tmp_path / "transcript.txt"
    target.write_bytes(b"original\r\n")
    studio._handle(("edit_t", str(target)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "synced")
    target.write_bytes(b"synced\n")
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)

    assert not studio._flush_txt_autosave()
    assert not studio.txt_t.edit_modified()
    assert target.read_bytes() == b"synced\n"
    shown.assert_not_called()
    studio.txt_t.insert("end-1c", " next")
    assert studio._flush_txt_autosave()
    assert target.read_text(encoding="utf-8") == "synced next\n"


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
def test_transcript_autosave_can_retry_after_failed_replace(
        studio_app, tmp_path, monkeypatch, language):
    import i18n
    import lqa_studio as studio_module

    studio, _root = studio_app
    monkeypatch.setattr(i18n, "_LANG", language)
    output = tmp_path / "transcripts"
    output.mkdir()
    target = output / "original.txt"
    neighbor = output / "original.txt.tmp"
    previous = b"previous transcript\r\n"
    target.write_bytes(previous)
    neighbor.write_bytes(b"unrelated file")
    studio._last_txt = str(target)
    studio._handle(("edit_t", str(target)))
    studio.txt_t.delete("1.0", "end")
    studio.txt_t._ph = False
    studio.txt_t.insert("1.0", "edited transcript")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    replace = studio_module.os.replace
    error = PermissionError("injected transcript replace failure")

    def blocked(source, destination):
        if destination == str(target):
            raise error
        return replace(source, destination)

    with monkeypatch.context() as fault:
        fault.setattr(studio_module.os, "replace", blocked)
        assert studio._flush_txt_autosave() is False

    assert shown == [(i18n.STRINGS[language]["msg_txt_autosave_fail"] % error, "err")]
    assert target.read_bytes() == previous
    assert neighbor.read_bytes() == b"unrelated file"
    assert set(output.iterdir()) == {target, neighbor}
    assert studio.txt_t.get("1.0", "end-1c") == "edited transcript"

    assert studio._flush_txt_autosave() is True
    assert target.read_text(encoding="utf-8") == "edited transcript\n"
    assert neighbor.read_bytes() == b"unrelated file"
    assert set(output.iterdir()) == {target, neighbor}


def test_transcript_autosave_never_creates_a_file(studio_app, tmp_path):
    """没有来源文件时不凭空新建 txt：粘贴的临时文本不该落地成文件。"""
    studio, _ = studio_app
    studio._cur_media = None
    studio._last_txt = None
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t._ph = False
    studio.txt_t.insert("1.0", "pasted text")
    studio.txt_t.configure(state="disabled")
    before = sorted(p.name for p in tmp_path.iterdir())
    assert studio._flush_txt_autosave() is False
    assert sorted(p.name for p in tmp_path.iterdir()) == before


@pytest.mark.parametrize("scenario", ["saved-elsewhere", "failed-with-sibling", "failed-without-sibling"])
def test_transcript_autosave_uses_only_the_result_file(studio_app, tmp_path, monkeypatch, scenario):
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, _root = studio_app
    media = tmp_path / "new.wav"
    sibling = media.with_suffix(".txt")
    previous = tmp_path / "previous.txt"
    previous.write_text("previous transcript", encoding="utf-8")
    if scenario != "failed-without-sibling":
        sibling.write_text("existing transcript next to input", encoding="utf-8")
    output = tmp_path / "results"
    output.mkdir()
    published = output / "new.txt"
    studio.st["txt_out_dir"] = str(output)
    studio._cur_media = str(media)
    studio._last_txt = str(previous)

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(start=0.0, end=1.0, text="synthetic")], None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda path, cancel: bytes(studio_module.SR16))
    monkeypatch.setattr(studio, "_get_model", lambda _: model)
    publish_original = studio_module.publish_new_file
    succeeded = scenario == "saved-elsewhere"

    def publish(source, destination):
        if destination == str(published) and not succeeded:
            raise PermissionError("injected transcript publish failure")
        return publish_original(source, destination)

    monkeypatch.setattr(studio_module, "publish_new_file", publish)
    studio._transcribe_job(str(media))
    studio._pump()
    assert studio.txt_t.cget("state") == "normal"
    assert "[  0.00-  1.00] synthetic" in studio.txt_t.get("1.0", "end")
    assert studio._flush_txt_autosave() is False
    if succeeded:
        assert published.read_text(encoding="utf-8") == "[  0.00-  1.00] synthetic\n"
        studio._handle(("txt_path", str(previous)))

    studio.txt_t.insert("end", "corrected text")
    assert studio._flush_txt_autosave() is succeeded
    if succeeded:
        assert published.read_text(encoding="utf-8").endswith("corrected text\n")
    else:
        assert not list(output.iterdir())
    assert previous.read_text(encoding="utf-8") == "previous transcript"
    if scenario != "failed-without-sibling":
        assert sibling.read_text(encoding="utf-8") == "existing transcript next to input"
    else:
        assert not sibling.exists()

    recovered = output / "saved-by-user.txt"
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **kwargs: str(recovered))
    studio._save_as(studio.txt_t)
    assert recovered.read_text(encoding="utf-8").endswith("corrected text\n")
    assert studio._flush_txt_autosave() is False
    studio.txt_t.insert("end", "\nmanual edit after saving")
    assert studio._flush_txt_autosave() is True
    content = recovered.read_bytes()
    assert content.endswith(("manual edit after saving" + os.linesep).encode("utf-8"))

    studio._handle(("log_t", "another result's log"))
    studio._handle(("edit_t", None))
    studio.txt_t.insert("end", "mixed results are not bound to a source")
    assert studio._flush_txt_autosave() is False
    assert recovered.read_bytes() == content


def test_lite_pages_fit_min_window(monkeypatch, make_tk_root):
    """Lite 版在 1000×700 下也不能有控件被挤出卡片。

    Lite 少了一整页和一批判读控件，行内按钮数量与 Pro 不同，最容易出现
    「少了个控件反而把剩下的挤出去」这类只有 Lite 才有的问题。
    """
    import lqa_studio as L
    from i18n import set_lang
    from tkinter import ttk

    st = dict(utils.default_settings())
    st["mode"] = "lite"
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    monkeypatch.setattr(L.Studio, "_update_root_size", lambda self: None)

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.geometry("1000x700")
    assert app.is_lite

    offenders = []
    squashed = []
    # 报出是哪一页/哪种语言，否则看日志只知道控件名；屏高用来判断「窗口是被屏幕夹矮的」
    client_h = {"h": 0, "where": "?", "screen": root.winfo_screenheight()}

    def walk(w):
        for child in w.winfo_children():
            if not child.winfo_ismapped():
                continue
            # Text 本来就靠 fill 伸缩（请求 1 行、实际吃掉剩余高度），不算压扁；
            # ttk 控件（Combobox 等）自己管内部布局，差两三像素不是被裁
            # 判「明显被裁」而不是差几像素：小屏/不同 DPI 下整页矮十几像素，
            # 长提示被修掉两三个像素属正常降级；丢了四分之一以上才是真问题
            # （录音页那次就是 269→185，被压掉 31%）。
            squashable = (tk.Label, tk.Button, tk.Entry)
            if (isinstance(child, squashable)
                    and not isinstance(child, ttk.Widget)
                    and child.winfo_height() > 1
                    and child.winfo_height() < child.winfo_reqheight() * 0.75):
                # 带上实际/请求高度：只报控件名的话，看日志的人不知道「压掉 3px」还是「压掉一半」
                squashed.append((client_h["where"], child.winfo_class(),
                                 str(child.cget("text"))[:20]
                                 if child.winfo_class() == "Label" else "",
                                 child.winfo_height(), child.winfo_reqheight()))
            walk(child)

    try:
        for lang in ("zh", "ja"):
            set_lang(lang)
            app.st["ui_lang"] = lang
            app._rebuild_ui()
            # 1000×700 是设计最小窗口；1000×560 代表 768 高笔记本被任务栏吃掉后
            # 再压一档的情形（录屏页曾经在这里把「窗口」那行压到 10px）。
            for height in (700, 560):
                root.geometry("1000x%d" % height)
                for page in ("shot", "audio", "screen", "text", "history",
                             "settings", "about"):
                    app.select(page)
                    root.update_idletasks()
                    root.update()
                    client_h["h"] = max(client_h["h"], root.winfo_height())
                    client_h["where"] = "%s/%s@%d" % (lang, page, height)
                    offenders.extend(_layout_offenders(
                        app.pages[page], "%s/%s@%d" % (lang, page, height)))
                    walk(app.pages[page])
    finally:
        set_lang("zh")
        root.destroy()
    assert not offenders, "Lite 版有控件被挤出容器：%r" % offenders[:6]
    # 短屏曾经整页压扁（「窗口」标签 10px），后来靠把页面放进滚动区解决；
    # 现在两个高度都必须零压扁——不再按屏幕大小跳过，回归要能在这里红。
    if squashed:
        print("[lite-fit] 屏幕 %dpx、实际窗口 %dpx" % (client_h["screen"], client_h["h"]))
    assert not squashed, "Lite 版有控件被压扁（实际/请求高度）：%r" % squashed[:6]


def test_screen_page_scrolls_instead_of_squashing_labels(monkeypatch, make_tk_root):
    """录屏页在短屏上不能把「窗口」那一行压扁，而应该改为滚动。

    2026-12-04 的缺陷：768 高的机器（任务栏吃掉后窗口约 700，CI 的 1024×768 更低）
    上六行参数卡 + 录制卡 + 日志卡比内容区高，pack 往里挤，「窗口」标签被压到 10px
    （请求 22px），旁边那句「选窗口则优先录窗口…」也只剩半高。
    做法是整页放进 ScrollArea：装不下就滚动，装得下时日志卡照旧吃掉剩余高度。
    """
    import lqa_studio as L

    st = dict(utils.default_settings())
    st["mode"] = "lite"
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    monkeypatch.setattr(L, "load_settings", lambda: dict(st))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_onboarding", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    monkeypatch.setattr(L.Studio, "_update_root_size", lambda self: None)

    root = make_tk_root()
    root.geometry("1000x700+50+50")
    L.apply_ttk_style(root)
    app = L.Studio(root)
    root.update()
    app.select("screen")
    root.minsize(1, 1)            # 允许压到 768 屏被任务栏吃掉后的实际高度

    def _squashed():
        bad = []

        def walk(w):
            for ch in w.winfo_children():
                if isinstance(ch, (tk.Label, tk.Button)) and ch.winfo_ismapped():
                    if ch.winfo_height() + 1 < ch.winfo_reqheight():
                        bad.append((str(ch.cget("text"))[:20],
                                    ch.winfo_height(), ch.winfo_reqheight()))
                walk(ch)

        walk(app.pages["screen"])
        return bad

    try:
        root.geometry("1000x560")
        for _ in range(4):
            root.update()
        assert not _squashed(), "短屏上控件被压扁：%r" % _squashed()[:6]
        # 真正要守的是「不压扁」：内容高过视口时靠滚动解决。字体度量随机器而变
        # （CI 没有雅黑，同样的窗口里内容可能正好装得下），所以这里不强制必须有滚动条。
        assert app.sc_screen.scrollable() or not _squashed(), "装不下时应当改为滚动"

        root.geometry("1000x700")
        for _ in range(4):
            root.update()
        assert not _squashed(), "700 高时也不该压扁：%r" % _squashed()[:6]
        assert app.txt_v.winfo_height() > 80, app.txt_v.winfo_height()
    finally:
        root.destroy()


def test_audio_page_keeps_meter_and_state_at_min_window(studio_app):
    """录音页在 1000×700 下不能把电平条/波形/状态行挤掉。

    列表固定 7 行、又先按 bottom 占位时，录音区只拿到 185px（要 269px）：
    电平条、电平百分比、波形和「点击圆钮开始」提示都被压掉/切一半。
    """
    import lqa_studio as L

    studio, root = studio_app
    root.deiconify()
    studio.select("audio")
    root.geometry("1000x700")
    for _ in range(24):
        root.update_idletasks()
        root.update()
        time.sleep(0.02)

    assert studio.meter.winfo_ismapped(), "电平条被挤没了"
    assert studio.meter.winfo_height() >= 6, studio.meter.winfo_height()
    assert studio.lb_level.winfo_ismapped(), "电平百分比被挤没了"
    assert studio.lb_adev.winfo_ismapped()
    assert studio.lb_adev.winfo_height() + 2 >= studio.lb_adev.winfo_reqheight(), (
        "设备状态行被压扁：%d < %d" % (
            studio.lb_adev.winfo_height(), studio.lb_adev.winfo_reqheight()))
    hint = None
    for w in _all_desc(studio.pages["audio"]):
        if isinstance(w, tk.Label) and w.cget("text") == L.t("label_click_record"):
            hint = w
    assert hint is not None
    assert hint.winfo_height() + 2 >= hint.winfo_reqheight(), (
        "「点击圆钮开始 / 停止」被压扁：%d < %d" % (
            hint.winfo_height(), hint.winfo_reqheight()))
    rows = int(studio.audio_list.cget("height"))
    assert rows >= 2, "最近录音至少要留 2 行"
    # 声明的行数要和实际高度对得上：固定 7 行时列表被压到 47px，
    # 显示成两行半还带半截行——行数要跟着可用高度走
    per_row = studio.audio_list.winfo_reqheight() / float(max(rows, 1))
    assert studio.audio_list.winfo_height() + 8 >= rows * per_row, (
        "列表高度与声明的行数不符：h=%d rows=%d per_row=%.1f" % (
            studio.audio_list.winfo_height(), rows, per_row))

    # 窗口放开后列表回到 7 行
    root.geometry("1220x900")
    for _ in range(10):
        root.update_idletasks()
        root.update()
    assert int(studio.audio_list.cget("height")) == 7, studio.audio_list.cget("height")


def test_history_missing_scan_runs_in_background_when_large(studio_app, tmp_path, monkeypatch):
    """条目多时失效扫描要挪到后台：算完从队列回来，旧请求的结果直接丢掉。"""
    import os
    import time

    import lqa_studio as L

    studio, root = studio_app
    p1 = tmp_path / "alive.png"
    p1.write_bytes(b"x")
    p2 = tmp_path / "gone.png"
    p2.write_bytes(b"y")
    L.history.add("shot", str(p1))
    L.history.add("shot", str(p2))
    os.remove(str(p2))

    # 阈值压到 1，逼它走后台上报
    monkeypatch.setattr(L, "HIST_MISSING_SYNC", 1)
    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    # 还没算完：列表是空的，但已经告诉用户在检查
    assert studio.lb_hist.size() == 0
    assert "正在检查" in studio.lb_hist_info.cget("text")

    deadline = time.time() + 10
    while time.time() < deadline and studio.lb_hist.size() == 0:
        try:
            item = studio.q.get_nowait()
        except Exception:
            item = None
        if item:
            studio._handle(item)
        root.update()
        time.sleep(0.02)

    assert studio.lb_hist.size() == 1
    assert "gone.png" in studio.lb_hist.get(0)

    # 旧请求的结果不能覆盖新筛选：seq 对不上就丢掉
    studio._apply_hist_missing(getattr(studio, "_hist_missing_seq", 0) - 1, [])
    assert studio.lb_hist.size() == 1
    root.update()


@pytest.mark.parametrize("missing_only", [False, True], ids=["normal", "missing"])
def test_history_search_only_queries_active_mode(studio_app, tmp_path, monkeypatch, missing_only):
    import lqa_studio as studio_module

    studio, root = studio_app
    available = tmp_path / "synthetic-available.png"
    absent = tmp_path / "synthetic-absent.png"
    available.write_bytes(b"x")
    for path in (available, absent):
        studio_module.history.add("shot", str(path))

    search = Mock(wraps=studio_module.history.search)
    search_page = Mock(wraps=studio_module.history.search_page)
    monkeypatch.setattr(studio_module.history, "search", search)
    monkeypatch.setattr(studio_module.history, "search_page", search_page)
    studio.var_hist.set("synthetic")
    studio.sw_hist_missing.set(missing_only)
    studio._do_history_search()

    assert set(studio._hist_paths) == (
        {str(absent)} if missing_only else {str(available), str(absent)}
    )
    assert studio._hist_total == (1 if missing_only else 2)
    if missing_only:
        search.assert_called_once()
        assert search.call_args.args[:2] == ("synthetic", studio_module.HIST_MISSING_SCAN + 1)
        search_page.assert_not_called()
    else:
        search.assert_not_called()
        search_page.assert_called_once()
        assert search_page.call_args.args[:2] == ("synthetic", studio_module.HIST_PAGE)
    root.update()


@pytest.mark.parametrize("match_count", [2, 3], ids=["exact-cap", "over-cap"])
@pytest.mark.parametrize("background", [False, True], ids=["sync", "background"])
def test_history_missing_scan_reports_only_a_partial_scan_when_capped(
        studio_app, tmp_path, monkeypatch, match_count, background):
    from queue import Queue

    import lqa_studio as studio_module

    studio, root = studio_app
    paths = [str(tmp_path / f"candidate-{number}.png") for number in range(match_count)]
    for path in paths:
        assert studio_module.history.add("shot", path)
    cap = 2
    monkeypatch.setattr(studio_module, "HIST_MISSING_SCAN", cap)
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1 if background else cap)
    original_probe = studio_module.is_path_confirmed_missing
    probes = Mock(wraps=original_probe)
    monkeypatch.setattr(studio_module, "is_path_confirmed_missing", probes)
    studio.q = Queue()
    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    if background:
        deadline = time.monotonic() + 5
        while True:
            message = studio.q.get(timeout=max(deadline - time.monotonic(), 0))
            if message[0] == "hist_missing_rows":
                studio._handle(message)
                break

    assert studio._hist_paths == paths[-cap:][::-1]
    assert [call.args[0] for call in probes.call_args_list] == studio._hist_paths
    status = studio.lb_hist_info.cget("text")
    standard = studio_module.t("hist_missing_count") % cap
    assert status.startswith(standard)
    if match_count > cap:
        assert status != standard
        assert studio_module.t("hist_missing_scan_capped") % cap in status
    else:
        assert status == standard
    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    assert studio.lb_hist_info.cget("text") == studio_module.t("hist_match_count") % match_count
    root.update()


def test_history_obsolete_scan_stops_probing_after_new_search(
        studio_app, tmp_path, monkeypatch):
    from threading import Event, get_ident

    import lqa_studio as studio_module

    studio, root = studio_app
    old_paths = [str(tmp_path / f"old-{index}.png") for index in range(4)]
    fresh = str(tmp_path / "fresh.png")
    for path in [*old_paths, fresh]:
        studio_module.history.add("shot", path)
    main_thread = get_ident()
    started, resume, finished = Event(), Event(), Event()
    probed = []
    published = []
    original_worker = studio._hist_missing_worker
    original_put = studio.q.put

    def probe(path):
        if get_ident() != main_thread:
            probed.append(path)
            started.set()
            resume.wait(10)
        return True

    def run_scan(rows, sequence):
        try:
            original_worker(rows, sequence)
        finally:
            finished.set()

    def record_message(message):
        if message[0] == "hist_missing_rows":
            published.append(message)
        original_put(message)

    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1)
    monkeypatch.setattr(studio_module, "is_path_confirmed_missing", probe)
    monkeypatch.setattr(studio, "_hist_missing_worker", run_scan)
    monkeypatch.setattr(studio.q, "put", record_message)
    studio.sw_hist_missing.set(True)
    studio.var_hist.set("old-")
    studio._do_history_search()
    try:
        assert started.wait(5)
        studio.sw_hist_missing.set(False)
        studio.var_hist.set("fresh")
        studio._do_history_search()
    finally:
        resume.set()
        finished.wait(5)

    assert finished.is_set()
    assert studio._hist_paths == [fresh]
    assert len(probed) == 1 and probed[0] in old_paths
    assert not published
    root.update()


@pytest.mark.parametrize("scan_finished", [False, True], ids=["pending", "finished"])
def test_history_missing_scan_does_not_run_normal_pagination(
        studio_app, tmp_path, monkeypatch, scan_finished):
    from queue import Queue

    import lqa_studio as studio_module

    studio, root = studio_app
    alive = tmp_path / "available.png"
    gone = tmp_path / "deleted.png"
    alive.write_bytes(b"x")
    for path in (gone, alive):
        studio_module.history.add("shot", str(path))
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1)
    monkeypatch.setattr(studio_module, "HIST_PAGE", 1)
    pending = Queue()
    monkeypatch.setattr(studio, "_hist_missing_worker",
                        lambda rows, seq: pending.put((rows, seq)))

    studio.sw_hist_missing.set(True)
    studio._do_history_search()
    rows, seq = pending.get(timeout=5)
    expected = []
    if scan_finished:
        studio._handle(("hist_missing_rows", (seq, [row for row in rows if row[1] == str(gone)])))
        expected = [str(gone)]
    assert studio._hist_paths == expected
    assert not studio.btn_hist_more.winfo_manager()
    studio._load_more_hist()
    assert studio._hist_paths == expected

    studio.sw_hist_missing.set(False)
    studio._do_history_search()
    assert studio.btn_hist_more.winfo_manager()
    assert len(studio._hist_paths) == 1
    studio._load_more_hist()
    assert set(studio._hist_paths) == {str(alive), str(gone)}
    root.update()


@pytest.mark.parametrize("mode", ["normal", "sync-missing", "background-missing"])
def test_history_missing_results_are_not_probed_again_on_render(
        studio_app, tmp_path, monkeypatch, mode):
    from collections import defaultdict
    from queue import Queue
    from threading import get_ident

    import lqa_studio as studio_module

    studio, root = studio_app
    alive = str(tmp_path / "alive.png")
    gone = str(tmp_path / "gone.png")
    for path in (alive, gone):
        studio_module.history.add("shot", path)

    probes = defaultdict(list)
    main_thread = get_ident()

    def probe(path):
        probes[path].append(get_ident())
        return path == gone

    background = mode == "background-missing"
    missing_only = mode != "normal"
    monkeypatch.setattr(studio_module, "is_path_confirmed_missing", probe)
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1 if background else 2)
    studio.q = Queue()
    studio.sw_hist_missing.set(missing_only)
    studio._do_history_search()
    if background:
        deadline = time.monotonic() + 5
        while True:
            item = studio.q.get(timeout=max(deadline - time.monotonic(), 0))
            if item[0] == "hist_missing_rows":
                studio._handle(item)
                break

    assert set(studio._hist_paths) == ({gone} if missing_only else {alive, gone})
    assert studio_module.t("hist_missing") in studio.lb_hist.get(studio._hist_paths.index(gone))
    assert set(probes) == {alive, gone}
    for threads in probes.values():
        assert len(threads) == 1
        assert (threads[0] != main_thread) == background
    root.update()


@pytest.mark.parametrize("missing_only", [False, True], ids=["normal", "small-missing"])
def test_history_new_search_invalidates_pending_missing_scan(
        studio_app, tmp_path, monkeypatch, missing_only):
    from queue import Queue

    import lqa_studio as studio_module

    studio, root = studio_app
    alive = tmp_path / "first-alive.png"
    gone = tmp_path / "first-gone.png"
    later = tmp_path / "later-gone.png"
    alive.write_bytes(b"x")
    for path in (alive, gone, later):
        studio_module.history.add("shot", str(path))
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1)
    pending = Queue()
    monkeypatch.setattr(studio, "_hist_missing_worker",
                        lambda rows, seq: pending.put((rows, seq)))

    studio.sw_hist_missing.set(True)
    studio.var_hist.set("first")
    studio._do_history_search()
    rows, seq = pending.get(timeout=5)
    assert {row[1] for row in rows} == {str(alive), str(gone)}

    studio.sw_hist_missing.set(missing_only)
    studio.var_hist.set("later" if missing_only else "alive")
    studio._do_history_search()
    expected = [str(later if missing_only else alive)]
    assert studio._hist_paths == expected

    studio._handle(("hist_missing_rows", (seq, [row for row in rows if row[1] == str(gone)])))
    assert studio._hist_paths == expected
    root.update()


def test_ocr_without_tesseract_names_the_missing_tool(studio_app, monkeypatch, tmp_path):
    """缺 tesseract 时不能只说「[WinError 2] 找不到指定的文件」，要点名缺什么。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    path = str(tmp_path / "shot.png")
    Image.new("RGB", (8, 8), (0, 0, 0)).save(path)

    def boom(*a, **kw):
        raise FileNotFoundError(2, "系统找不到指定的文件。")

    monkeypatch.setattr(L, "run_hidden", boom)
    studio._ocr_worker(path)

    msgs = []
    while not studio.q.empty():
        msgs.append(studio.q.get())
    text = " ".join(str(m) for m in msgs)
    assert "tesseract" in text and "[WinError 2]" not in text


@pytest.mark.parametrize("failure", ["exit", "no-stderr", "empty", "missing", "timeout"])
def test_ocr_failure_does_not_become_recognized_text(studio_app, monkeypatch, tmp_path, failure):
    from subprocess import TimeoutExpired
    from types import SimpleNamespace

    from PIL import Image

    import lqa_studio as studio_module

    studio, _root = studio_app
    photo = tmp_path / "synthetic.png"
    Image.new("RGB", (32, 18), "white").save(photo)
    database = tmp_path / "synthetic.db"
    database.touch()
    studio.st["langpack_db"] = str(database)
    studio._show_gal(str(photo))
    studio_module.history.add("shot", str(photo))

    failure_detail = {
        "exit": (SimpleNamespace(returncode=1, stdout="partial output", stderr="synthetic error"),
                 "synthetic error"),
        "no-stderr": (SimpleNamespace(returncode=2, stdout="", stderr=""), "tesseract (2)"),
        "empty": (SimpleNamespace(returncode=0, stdout=" \n\t", stderr="generic warning"), ""),
        "missing": (FileNotFoundError("synthetic missing tool"), ""),
        "timeout": (TimeoutExpired("tesseract", 180), "timed out"),
    }
    result, detail = failure_detail[failure]
    recognize = Mock(side_effect=result) if isinstance(result, Exception) else Mock(return_value=result)
    monkeypatch.setattr(studio_module, "run_hidden", recognize)
    monkeypatch.setattr(studio_module, "append_failure_log", Mock())
    shown, copied, opened, matched = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    monkeypatch.setattr(studio, "_copy_or_show", copied)
    monkeypatch.setattr(studio, "_text_window", opened)
    monkeypatch.setattr(studio, "_ocr_match_worker", matched)

    path = str(photo)
    assert studio._ocr_claim(path)
    studio._ocr_worker(path, match_after=True)
    studio._pump()
    translate = studio_module.t
    status = studio.lb_status.cget("text")
    toast = shown.call_args.args if shown.called else None
    studio._copy_ocr_text()
    copied_text = copied.call_args.args[0] if copied.called else None
    studio._enlarge_ocr()
    studio._copy_shot_report()
    report = copied.call_args.args[0]
    start_matching = Mock()
    with monkeypatch.context() as scoped:
        scoped.setattr(studio_module.threading, "Thread", start_matching)
        studio._match_ocr_to_lang()
    match_text = start_matching.call_args.kwargs["args"][0] if start_matching.called else None
    assert (copied_text, match_text, opened.called, translate("rep_no_ocr") in report) == (
        None, None, False, True)
    assert studio.txt_ocr._ph
    assert studio.btn_ocr_read._state == "disabled"
    assert status and status != translate("msg_ocr_done")
    assert toast == (status, "warn" if failure == "empty" else "err")
    if failure == "empty":
        assert status == translate("msg_ocr_empty")
    elif failure == "missing":
        assert status == translate("msg_ocr_no_tool")
    else:
        assert detail in status
    matched.assert_not_called()
    row, = studio_module.history.search("", kind="shot")
    assert not row[4]
    assert not photo.with_suffix(".txt").exists()

    assert studio._ocr_claim(path)
    text = translate("msg_ocr_fail") % "合成造句 · 合成認識 · 합성 인식"
    recognize.side_effect = None
    recognize.return_value = SimpleNamespace(returncode=0, stdout=text + "\n", stderr="")
    studio._ocr_worker(path, match_after=True)
    studio._pump()
    studio._copy_ocr_text()
    assert copied.call_args.args[0] == text
    assert studio.btn_ocr_read._state == "normal"
    assert photo.with_suffix(".txt").read_text(encoding="utf-8") == text + "\n"
    matched.assert_called_once_with(text, str(database), shot_path=path)


@pytest.mark.parametrize("same_photo", [True, False])
def test_ocr_failure_cannot_overwrite_a_valid_result(studio_app, monkeypatch, tmp_path, same_photo):
    from PIL import Image

    import lqa_studio as studio_module

    studio, _root = studio_app
    photo = tmp_path / "selected.png"
    Image.new("RGB", (32, 18), "white").save(photo)
    selected = str(photo)
    failed = selected if same_photo else str(tmp_path / "other.png")
    studio._show_gal(selected)
    studio._handle(("ocr", (selected, "valid result")))
    note = Mock()
    monkeypatch.setattr(studio.toast, "show", note)
    monkeypatch.setattr(studio_module, "run_hidden", Mock(side_effect=OSError("synthetic OCR error")))
    monkeypatch.setattr(studio_module, "append_failure_log", Mock())

    studio._ocr_worker(failed)
    studio._pump()

    assert studio.txt_ocr.get("1.0", "end-1c") == "valid result"
    if same_photo:
        note.assert_called_once_with(studio_module.t("msg_ocr_fail") % "synthetic OCR error", "err")
    else:
        note.assert_not_called()
        assert studio.lb_status.cget("text") == studio_module.t("msg_ocr_done")


@pytest.mark.parametrize("scenario", ["new", "existing", "same", "late", "write", "publish"])
def test_ocr_text_preserves_existing_files_and_reports_the_actual_result(
        studio_app, monkeypatch, tmp_path, scenario):
    from pathlib import Path
    from types import SimpleNamespace

    from PIL import Image

    import lqa_studio as studio_module

    studio, _root = studio_app
    photo = tmp_path / "synthetic.png"
    Image.new("RGB", (32, 18), "white").save(photo)
    photo_bytes = photo.read_bytes()
    preferred = photo.with_suffix(".txt")
    numbered = tmp_path / "synthetic-1.txt"
    text = "合成識別 · 합성 OCR"
    old_bytes = b"an existing hand-edited result\r\n"
    if scenario == "same":
        old_bytes = (text + "\r\n\r\n").encode("utf-8")
    if scenario in {"existing", "same"}:
        preferred.write_bytes(old_bytes)

    recognize = Mock(return_value=SimpleNamespace(returncode=0, stdout=text + "\n", stderr=""))
    monkeypatch.setattr(studio_module, "run_hidden", recognize)
    shown = Mock()
    monkeypatch.setattr(studio.toast, "show", shown)
    studio_module.history.add("shot", str(photo))

    make_temp = studio_module.tempfile.NamedTemporaryFile
    publish = studio_module.publish_new_file

    def interrupted(stream):
        write = stream.write

        def write_part(value):
            write(value[:4])
            raise OSError("synthetic text write interruption")

        monkeypatch.setattr(stream, "write", write_part)
        return stream

    def open_direct(path, mode="r", **kwargs):
        if path == str(preferred) and mode == "w":
            if scenario == "late":
                preferred.write_bytes(old_bytes)
            elif scenario == "publish":
                raise PermissionError("synthetic permission failure")
            elif scenario == "write":
                return interrupted(open(path, mode, **kwargs))
        return open(path, mode, **kwargs)

    def open_staged(**kwargs):
        stream = make_temp(**kwargs)
        return interrupted(stream) if scenario == "write" else stream

    def publish_staged(staged, destination):
        if scenario == "publish":
            raise PermissionError("synthetic permission failure")
        if scenario == "late" and Path(destination) == preferred:
            with preferred.open("xb") as foreign:
                foreign.write(old_bytes)
        publish(staged, destination)

    monkeypatch.setattr(studio_module, "open", open_direct, raising=False)
    monkeypatch.setattr(studio_module.tempfile, "NamedTemporaryFile", open_staged)
    monkeypatch.setattr(studio_module, "publish_new_file", publish_staged)

    studio._show_gal(str(photo))
    studio._ocr_worker(str(photo))
    studio._pump()

    recognize.assert_called_once()
    assert photo.read_bytes() == photo_bytes
    assert studio.txt_ocr.get("1.0", "end-1c") == text
    row, = studio_module.history.search(text, kind="shot")
    assert row[1] == str(photo) and row[4] == text
    assert not list(tmp_path.glob(".lqa-*.tmp"))
    assert not getattr(studio, "_last_txt", None)
    if scenario in {"existing", "same", "late"}:
        assert preferred.read_bytes() == old_bytes
    if scenario in {"write", "publish"}:
        assert not list(tmp_path.glob("*.txt"))
        assert shown.call_count == 1
        notice, kind = shown.call_args.args
        assert preferred.name in notice and kind == "err"
    else:
        saved = numbered if scenario in {"existing", "late"} else preferred
        assert saved.read_text(encoding="utf-8").strip() == text
        shown.assert_not_called()


@pytest.mark.parametrize("has_transcript", [False, True], ids=["empty", "batch-summary"])
@pytest.mark.parametrize("still_selected", [True, False], ids=["active-shot", "background-shot"])
def test_screenshot_ocr_save_does_not_change_transcript_links(
        studio_app, tmp_path, monkeypatch, has_transcript, still_selected):
    from types import SimpleNamespace

    from PIL import Image

    import lqa_studio as studio_module

    studio, _root = studio_app
    studio.var_path.set("")
    transcript = tmp_path / "batch.txt"
    if has_transcript:
        transcript.write_text("Synthetic batch transcript\n", encoding="utf-8")
        studio._handle(("txt_path", str(transcript)))
    saved_label = studio.lb_txt_saved.cget("text")
    photo = tmp_path / "synthetic.png"
    selected = photo if still_selected else tmp_path / "another.png"
    for path in {photo, selected}:
        Image.new("RGB", (32, 18), "white").save(path)
    studio._show_gal(str(selected))
    original = photo.read_bytes()
    body = "合成 OCR · 合成識別"
    engine = Mock(return_value=SimpleNamespace(returncode=0, stdout=body + "\n"))
    opened, shown = Mock(return_value=True), Mock()
    monkeypatch.setattr(studio_module, "run_hidden", engine)
    monkeypatch.setattr(studio, "_open_any", opened)
    monkeypatch.setattr(studio.toast, "show", shown)
    studio_module.history.add("shot", str(photo))

    studio._ocr_worker(str(photo))
    studio._pump()
    assert photo.with_suffix(".txt").read_text(encoding="utf-8") == body + "\n"
    assert photo.read_bytes() == original
    row, = studio_module.history.search(body, kind="shot")
    assert row[1] == str(photo) and row[4] == body

    studio._open_last_txt(use_transcript_target=True)
    studio._open_txt_dir()
    if has_transcript:
        assert [call.args for call in opened.call_args_list] == [(str(transcript),)] * 2
        assert [call.kwargs for call in opened.call_args_list] == [{}, {"reveal": True}]
        shown.assert_not_called()
    else:
        opened.assert_not_called()
        assert [call.args for call in shown.call_args_list] == [
            (studio_module.tr("还没有转写结果 txt"), "warn")] * 2
    assert studio.lb_txt_saved.cget("text") == saved_label


@pytest.mark.parametrize("problem", ["write", "publish", "collision"])
@pytest.mark.parametrize("scope", [
    "history", "language", "term-compare", "term-scan", "ledger", "quotes", "local-terms",
])
def test_csv_export_does_not_leave_partial_csv_or_overwrite(
        studio_app, tmp_path, monkeypatch, problem, scope):
    import csv
    import sqlite3
    from contextlib import closing
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, root = studio_app
    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    destination = output / f"{scope}_test.csv"
    previous = b"previous export"
    monkeypatch.setattr(studio, "_export_path", lambda _prefix: str(destination))
    if scope == "history":
        for name in ("first.png", "second.png"):
            assert studio_module.history.add("shot", str(tmp_path / name), "synthetic text")
        export = studio._export_hist_csv
    elif scope == "language":
        database = tmp_path / "langpack.sqlite"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("create table lp (idx text, key text, zh text, en text)")
            connection.executemany("insert into lp values (?,?,?,?)",
                                   [("1", "first", "一", "Needle"),
                                    ("2", "second", "二", "Needle")])
        studio.st["langpack_db"] = str(database)
        studio.var_lang.set("Needle")
        studio._do_lang_search()
        assert len(studio._lang_rows) == 2
        export = studio._export_lang_csv
    elif scope == "term-compare":
        studio._term_results = [
            ("first text", "missing", "first term", "一"),
            ("second text", "ambiguous", "second term", "二"),
        ]
        export = studio._export_term_csv
    elif scope == "term-scan":
        studio._scan_results = [("1", "synthetic text", [("first term", "一"), ("second term", "二")])]
        export = studio._export_scan_csv
    elif scope == "ledger":
        assert studio_module.history.add_judgments([
            ("1", "format", "synthetic issue"),
            ("2", "terms", "synthetic issue"),
        ]) == 2
        export = studio._export_judgment_csv
    elif scope == "quotes":
        studio._quote_results = [
            (0.0, 1.25, "一致", 0.95, "qa_001", "First synthetic result"),
            (2.0, 3.25, "不同", 0.65, "qa_002", "Second synthetic result"),
        ]
        export = studio._export_quotes_csv
    else:
        import terminology

        monkeypatch.setattr(terminology, "load_local_terms", lambda: {"一": "first", "二": "second"})
        export = studio._export_local_terms

    if problem == "write":
        original_writer = csv.writer

        def writer(*args, **kwargs):
            handle = original_writer(*args, **kwargs)
            lines = []

            def write_row(row):
                if len(lines) == 2:
                    raise OSError("synthetic CSV write failure")
                lines.append(row)
                return handle.writerow(row)

            return SimpleNamespace(writerow=write_row)

        monkeypatch.setattr(csv, "writer", writer)
    elif problem == "publish":
        def refuse_publish(source, target):
            from pathlib import Path

            staged = Path(source)
            assert staged.parent == output and Path(target) == destination
            with staged.open(encoding="utf-8-sig", newline="") as handle:
                assert len(list(csv.DictReader(handle))) == 2
            assert not destination.exists()
            raise PermissionError("synthetic publish failure")

        monkeypatch.setattr(studio_module, "publish_new_file", refuse_publish)
    else:
        destination.write_bytes(previous)

    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    export()

    assert len(shown) == 1 and shown[0][1] == "err"
    if problem == "collision":
        assert destination.read_bytes() == previous
        assert list(output.iterdir()) == [destination]
    else:
        assert not list(output.iterdir())
    root.update()


def test_local_terms_csv_exports_original_columns_and_skips_empty(
        studio_app, tmp_path, monkeypatch):
    import csv

    import lqa_studio as studio_module
    import terminology

    studio, root = studio_app
    studio.out_root = str(tmp_path)
    shown = []
    terms = {}
    monkeypatch.setattr(terminology, "load_local_terms", lambda: terms)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._export_local_terms()
    assert shown == [(studio_module.tr("没有本地术语"), "warn")]
    assert not list(tmp_path.glob("local_terms_*.csv"))

    terms.update({"一": "first, synthetic", "二": "second"})
    studio._export_local_terms()
    exported, = tmp_path.glob("local_terms_*.csv")
    with exported.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream)) == [["中文", "English"], ["一", "first, synthetic"], ["二", "second"]]
    assert shown[-1] == (studio_module.t("msg_exported_n_path") % (2, str(exported)), "ok")
    assert not list(tmp_path.glob(".lqa-csv-*"))
    root.update()


def test_judgment_export_does_not_create_header_only_csv(studio_app, tmp_path, monkeypatch):
    import lqa_studio as studio_module

    studio, root = studio_app
    studio.out_root = str(tmp_path)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._export_judgment_csv()

    assert not list(tmp_path.glob("judgments_*.csv"))
    assert shown == [(studio_module.tr("还没有判读记录，先跑一次校验/扫描"), "warn")]
    root.update()


@pytest.mark.parametrize("mode", ["pro", "lite"])
@pytest.mark.parametrize("page", ["text", "audio"])
def test_transcript_csv_keeps_manual_timestamps(studio_root, tmp_path, monkeypatch, mode, page):
    import csv
    import lqa_studio as studio_module

    studio = _open_settings(studio_root, tmp_path, mode=mode)
    assert studio.is_lite == (mode == "lite")
    studio.select(page)
    widget = studio.txt_t if page == "text" else studio.txt_a
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", "[0.12575-2.00] original, line\n"
                  "translator note\n"
                  "  [00:00:03,250 - 00:00:04,125] 校正台词\n"
                  "[01:02.50–01:03.25] minute range\n"
                  "[00::01-3.0] invalid timestamp\n"
                  "[65.00-65.00]\n")
    target = tmp_path / "transcript.csv"
    show = Mock()
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **options: str(target))
    monkeypatch.setattr(studio.toast, "show", show)

    if page == "text":
        studio._export_csv()
    else:
        studio._export_csv_from(widget)

    with target.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream)) == [
            ["start", "end", "text"],
            ["0.12575", "2.0", "original, line"],
            ["3.25", "4.125", "校正台词"],
            ["62.5", "63.25", "minute range"],
            ["65.0", "65.0", ""],
        ]
    show.assert_called_once_with(studio_module.t("msg_exported") % 4, "ok")


@pytest.mark.parametrize("scope", ["match", "update", "transcribe", "audio"])
@pytest.mark.parametrize("scenario", ["new-write", "replace-write", "replace-publish", "replace-success"])
def test_save_as_csv_preserves_existing_report_until_publish(
        studio_app, tmp_path, monkeypatch, scope, scenario):
    import csv
    import lqa_studio as studio_module

    studio, root = studio_app
    if scope in ("transcribe", "audio"):
        transcript = studio.txt_t if scope == "transcribe" else studio.txt_a
        transcript.configure(state="normal")
        transcript.delete("1.0", "end")
        transcript.insert("1.0", "[  0.25-  2.50] demo, first\nplain text\n[  2.50-  4.00] 第二句\n")
        export = studio._export_csv if scope == "transcribe" else lambda: studio._export_csv_from(transcript)
    else:
        studio._match_results = [
            ("合成结果", "synthetic-1", "First English", 95.25, ["synthetic term"]),
            ("second input", "synthetic-2", "Second English", 91.0, []),
        ]
        export = studio._export_match_csv if scope == "match" else studio._export_lang_update_csv
    target = tmp_path / "chosen.csv"
    previous = b"previous valid report\r\n"
    if scenario != "new-write":
        target.write_bytes(previous)
    shown = []
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **kwargs: str(target))
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    if scenario.endswith("-write"):
        original_writer = csv.writer

        class FailingWriter:
            def __init__(self, stream):
                self.writer = original_writer(stream)
                self.written = 0

            def writerow(self, row):
                if self.written == 2:
                    raise OSError("injected CSV write failure")
                self.written += 1
                self.writer.writerow(row)

            def writerows(self, rows):
                for row in rows:
                    self.writerow(row)

        monkeypatch.setattr(csv, "writer", FailingWriter)
    elif scenario == "replace-publish":
        original_replace = studio_module.os.replace

        def blocked_replace(source, destination):
            if studio_module.os.fspath(destination) == str(target):
                raise PermissionError("injected CSV publish failure")
            return original_replace(source, destination)

        monkeypatch.setattr(studio_module.os, "replace", blocked_replace)

    export()

    if scenario == "replace-success":
        assert shown[-1][1] == "ok"
        assert target.read_bytes().startswith(b"\xef\xbb\xbf")
        with target.open(encoding="utf-8-sig", newline="") as stream:
            header, first, second = list(csv.reader(stream))
        if scope == "match":
            assert header == ["OCR文本", "idx", "en", "得分", "术语可疑"]
            assert first == ["合成结果", "synthetic-1", "First English", "95.25", "synthetic term"]
            assert second == ["second input", "synthetic-2", "Second English", "91.00", ""]
        elif scope == "update":
            assert header == ["idx", "语言包 en", "OCR/转写建议", "差异"]
            assert first[:3] == ["synthetic-1", "First English", "合成结果"]
            assert second[:3] == ["synthetic-2", "Second English", "second input"]
        else:
            assert header == ["start", "end", "text"]
            assert first == ["0.25", "2.5", "demo, first"]
            assert second == ["2.5", "4.0", "第二句"]
    else:
        assert shown[-1][1] == "err"
        if scenario == "new-write":
            assert not target.exists()
        else:
            assert target.read_bytes() == previous
    assert not list(tmp_path.glob(".lqa-csv-*"))
    root.update()


@pytest.mark.parametrize("scope", ["transcribe-txt", "audio-txt", "srt"])
@pytest.mark.parametrize("scenario", ["new-write", "replace-write", "replace-publish", "replace-success"])
def test_save_as_text_publishes_only_complete_output(studio_app, tmp_path, monkeypatch, scope, scenario):
    from pathlib import Path

    import lqa_studio as studio_module

    studio, root = studio_app
    transcript = studio.txt_a if scope == "audio-txt" else studio.txt_t
    transcript.configure(state="normal")
    transcript.delete("1.0", "end")
    transcript._ph = False
    text = "[  1.00-  2.50] 合成转写"
    transcript.insert("1.0", text)
    output = tmp_path / "exports"
    output.mkdir()
    target = output / ("chosen.srt" if scope == "srt" else "chosen.txt")
    expected = ("1\n00:00:01,000 --> 00:00:02,500\n合成转写\n"
                if scope == "srt" else text + "\n")
    previous = b"previous valid export\r\n"
    if scenario != "new-write":
        target.write_bytes(previous)
    previous_txt = str(tmp_path / "source.txt")
    studio._last_txt = previous_txt
    previous_audio_txt = str(tmp_path / "audio-source.txt")
    studio._audio_txt_path = previous_audio_txt
    shown = []
    monkeypatch.setattr(studio_module.filedialog, "asksaveasfilename", lambda **kwargs: str(target))
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    if scenario.endswith("-write"):
        named_temp = studio_module.tempfile.NamedTemporaryFile

        def fail_after_partial_write(stream):
            write = stream.write

            def interrupted(text):
                write(text[:3])
                raise OSError("injected text write failure")

            monkeypatch.setattr(stream, "write", interrupted)
            return stream

        def open_for_export(path, mode, **kwargs):
            stream = open(path, mode, **kwargs)
            return fail_after_partial_write(stream) if path == str(target) and mode == "w" else stream

        def stage_for_export(**kwargs):
            stream = named_temp(**kwargs)
            return fail_after_partial_write(stream) if Path(stream.name).parent == output else stream

        monkeypatch.setattr(studio_module, "open", open_for_export, raising=False)
        monkeypatch.setattr(studio_module.tempfile, "NamedTemporaryFile", stage_for_export)
    else:
        replace = studio_module.os.replace
        attempted = []

        def publish(source, destination):
            if destination == str(target):
                staged = Path(source)
                assert staged.parent == output
                assert staged.read_text(encoding="utf-8") == expected
                assert target.read_bytes() == previous
                attempted.append(destination)
                if scenario == "replace-publish":
                    raise PermissionError(13, "injected text publish failure", source, None, destination)
            return replace(source, destination)

        monkeypatch.setattr(studio_module.os, "replace", publish)

    if scope == "srt":
        studio._export_srt()
    else:
        studio._save_as(transcript)

    if not scenario.endswith("-write"):
        assert attempted == [str(target)]
    if scenario == "replace-success":
        assert shown[-1][1] == "ok", shown
        assert target.read_bytes() == expected.replace("\n", os.linesep).encode("utf-8")
        assert studio._last_txt == (str(target) if scope == "transcribe-txt" else previous_txt)
        assert studio._audio_txt_path == (str(target) if scope == "audio-txt" else previous_audio_txt)
    else:
        assert shown[-1][1] == "err", shown
        if scope == "srt" and scenario == "replace-publish":
            assert shown[-1][0] == studio_module.t("msg_export_locked") % target.name
        assert studio._last_txt == previous_txt
        assert studio._audio_txt_path == previous_audio_txt
        if scenario == "new-write":
            assert not target.exists()
        else:
            assert target.read_bytes() == previous
    expected_paths = [] if scenario == "new-write" else [target]
    assert list(output.iterdir()) == expected_paths
    root.update()


def test_hist_export_reports_true_text_length(studio_app, tmp_path):
    """导出正文只给前 200 字，但「文本长度」列必须是真实长度。"""
    import csv

    import lqa_studio as L

    studio, root = studio_app
    out = tmp_path / "out"
    out.mkdir()
    studio.out_root = str(out)
    p = tmp_path / "long.png"
    p.write_bytes(b"x")
    L.history.add("shot", str(p), text="字" * 500)
    studio._export_hist_csv()

    files = list(out.glob("history_*.csv"))
    assert files
    with open(files[0], encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    row = [r for r in rows if r["名称"] == "long.png"][0]
    assert row["文本长度"] == "500", "要给出真实长度"
    # 表头就写清「前 200 字」，拿到表的人不用猜正文为什么比 文本长度 短
    assert len(row["文本（前 200 字）"]) == 200, row.keys()
    root.update()


def test_export_error_explains_locked_file(studio_app):
    """导出失败时，「文件被占用」要单独说清楚，而不是笼统的「导出失败」。"""
    studio, root = studio_app

    locked = PermissionError(13, "Permission denied", "D:/out/history_20261205.csv")
    msg = studio._export_err(locked)
    assert "history_20261205.csv" in msg
    assert "Excel" in msg or "占用" in msg

    other = OSError("磁盘满了")
    msg2 = studio._export_err(other)
    assert "磁盘满了" in msg2
    assert "Excel" not in msg2
    root.update()


def test_open_any_warns_when_file_is_gone(studio_app, monkeypatch, tmp_path):
    """文件被移走后点「打开」不能一声不响：要提示「不在了」。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show",
                        lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L, "open_path", lambda p: False)
    monkeypatch.setattr(L, "reveal_in_folder", lambda p: False)

    missing = str(tmp_path / "gone.png")
    assert studio._open_any(missing) is False
    assert shown and shown[-1][1] == "err"
    assert "不在了" in shown[-1][0] and "gone.png" in shown[-1][0]

    # 存在但打不开（例如没有关联程序）：换成另一句，不误导成「文件没了」
    existing = tmp_path / "here.txt"
    existing.write_text("x", encoding="utf-8")
    studio._open_any(str(existing))
    assert "不在了" not in shown[-1][0]
    root.update()


def test_open_any_stays_quiet_on_success(studio_app, monkeypatch):
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show",
                        lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L, "open_path", lambda p: True)
    assert studio._open_any("C:/whatever") is True
    assert shown == []
    root.update()


def test_lang_export_covers_all_matches_not_just_first_page(studio_app, tmp_path):
    """语言包导出要给这次搜索的全部命中，而不是只导已加载的第一页 200 条。"""
    import csv
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("k%03d" % i, "key%d" % i, "中文%d" % i, "Needle %d" % i)
                     for i in range(260)])
    con.commit()
    con.close()

    studio.st["langpack_db"] = db
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    assert len(studio._lang_rows) == 200, "首屏只加载一页"

    out = tmp_path / "out"
    out.mkdir()
    studio.out_root = str(out)
    studio._export_lang_csv()

    files = list(out.glob("lang_search_*.csv"))
    assert files
    with open(files[0], encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 260, "导出要覆盖全部命中（%d）" % len(rows)
    root.update()


@pytest.mark.parametrize("match_count", [9, 10, 11])
def test_lang_export_cap_matches_rows_written(studio_app, tmp_path, monkeypatch, match_count):
    """只有实际少导了匹配项才提示截断；刚好到上限不算。"""
    import csv
    import sqlite3

    import lqa_studio as studio_module

    studio, root = studio_app
    cap = 10
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("k%03d" % index, "key", "中", "Needle %d" % index)
                     for index in range(match_count)])
    con.execute("insert into lp values (?,?,?,?)", ("k000-other", "key", "中", "Other"))
    con.commit()
    con.close()

    studio.st["langpack_db"] = db
    studio.var_lang.set("Needle")
    studio._do_lang_search()

    monkeypatch.setattr(studio_module, "LANG_EXPORT_CAP", cap)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    out = tmp_path / "out"
    out.mkdir()
    studio.out_root = str(out)
    studio._export_lang_csv()

    path, = out.glob("lang_search_*.csv")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        written = [row["idx"] for row in csv.DictReader(handle)]
    assert written == ["k%03d" % index for index in range(min(match_count, cap))]
    if match_count > cap:
        assert shown == [(studio_module.t("msg_export_truncated") % cap, "warn")]
    else:
        assert shown == [(studio_module.t("msg_exported_rows") % (min(match_count, cap), str(path)),
                          "ok")]
    root.update()


def test_lang_export_does_not_mix_pages_from_different_snapshots(
        studio_app, tmp_path, monkeypatch):
    import csv
    import sqlite3
    from contextlib import closing

    studio, root = studio_app
    db = tmp_path / "lp.db"
    ids = [f"k{index:04d}" for index in range(1205)]
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)",
                               ((idx, "key", "中", "Needle") for idx in ids))
    studio.st["langpack_db"] = str(db)
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    assert len(studio._lang_rows) == 200
    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    original_page = studio._lang_page

    def page_during_update(offset, limit):
        rows = original_page(offset, limit)
        if offset == 0:
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("insert into lp values (?,?,?,?)",
                                   ("a-new-first", "key", "中", "Needle"))
        return rows

    monkeypatch.setattr(studio, "_lang_page", page_during_update)
    studio._export_lang_csv()
    path, = output.glob("lang_search_*.csv")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert [row["idx"] for row in csv.DictReader(handle)] == ids
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("select count(*) from lp").fetchone()[0] == len(ids) + 1
    root.update()


@pytest.mark.parametrize("failure_at", ["open", "fetch"])
def test_lang_export_does_not_write_partial_results_on_query_failure(
        studio_app, tmp_path, monkeypatch, failure_at):
    import csv
    import sqlite3
    from types import SimpleNamespace

    import lqa_studio as studio_module

    studio, root = studio_app
    match_count = 1205
    db = tmp_path / "lp.db"
    with sqlite3.connect(db) as connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)",
                               ((f"k{index:04d}", "key", "中", f"Needle {index}")
                                for index in range(match_count)))
    connection.close()

    studio.st["langpack_db"] = str(db)
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    assert len(studio._lang_rows) == 200

    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    open_db = studio_module.open_langpack_readonly
    problem = "language database temporarily unavailable"
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda message, kind: shown.append((message, kind)))

    def interrupted_query(db_path):
        if failure_at == "open":
            raise sqlite3.OperationalError(problem)
        connection = open_db(db_path)

        def execute(*args):
            cursor = connection.execute(*args)

            def fetch_all():
                assert len(cursor.fetchmany(1000)) == 1000
                raise sqlite3.OperationalError(problem)

            return SimpleNamespace(fetchall=fetch_all)

        return SimpleNamespace(execute=execute, close=connection.close)

    with monkeypatch.context() as faults:
        faults.setattr(studio_module, "open_langpack_readonly", interrupted_query)
        studio._export_lang_csv()
        assert not list(output.glob("lang_search_*.csv"))
        assert shown == [(studio_module.t("msg_query_fail") % problem, "err")]

    studio._export_lang_csv()
    path, = output.glob("lang_search_*.csv")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert sum(1 for _row in csv.DictReader(handle)) == match_count
    assert shown[-1] == (studio_module.t("msg_exported_rows") % (match_count, str(path)), "ok")

    monkeypatch.setattr(studio, "_lang_page", lambda offset, limit: [])
    studio._export_lang_csv()
    assert list(output.glob("lang_search_*.csv")) == [path]
    assert shown[-1] == (studio_module.t("msg_lang_no_hit") % "Needle", "warn")
    root.update()


def test_lang_search_failure_keeps_results_only_for_the_same_query(studio_app, tmp_path, monkeypatch):
    """同一个库同一查询重试失败保旧结果；换库后失败必须清掉。

    旧用例要求「任何失败都保留上一次命中」，但巡检指出：换成无效库再搜，
    屏幕上是上一个库的结果、导出也指向它，用户会以为那是新库的命中。
    现在按「失败的是不是同一库同一查询」区分。
    """
    import csv
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio_module

    studio, root = studio_app
    good_db = tmp_path / "working.db"
    expected_ids = ["k%03d" % i for i in range(205)]
    with closing(sqlite3.connect(good_db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)",
                               ((idx, "key", "中", "Needle %s" % idx) for idx in expected_ids))
    broken_db = tmp_path / "missing-table.db"
    broken_db.touch()

    studio.st["langpack_db"] = str(good_db)
    studio.var_lang.set("Needle")
    studio._do_lang_search()
    assert [entry[0] for entry in studio._lang_rows] == expected_ids[:200]

    studio._load_more_lang()
    assert [entry[0] for entry in studio._lang_rows] == expected_ids
    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    studio._export_lang_csv()
    exported, = output.glob("lang_search_*.csv")
    with exported.open(encoding="utf-8-sig", newline="") as handle:
        assert [row["idx"] for row in csv.DictReader(handle)] == expected_ids

    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda message, kind: shown.append((message, kind)))

    def boom(*a, **k):
        raise RuntimeError("disk hiccup")

    real_page = studio_module.langpack_page
    monkeypatch.setattr(studio_module, "langpack_page", boom)
    studio._do_lang_search()
    assert shown and shown[-1][1] == "err"
    assert [entry[0] for entry in studio._lang_rows] == expected_ids, "同一查询重试失败要保留结果"

    # 换到无效库再搜：旧命中必须清掉，不能把上一个库的结果当成新库的。
    # 只还原这一个桩：monkeypatch.undo() 会把设置/历史隔离一起撤掉，会写真实 settings.json。
    monkeypatch.setattr(studio_module, "langpack_page", real_page)
    studio.st["langpack_db"] = str(broken_db)
    studio.var_lang.set("Other")
    studio._do_lang_search()
    assert studio._lang_rows == [], "换库失败后旧命中必须清掉"
    assert studio.txt_lang.get("1.0", "end").strip() == ""
    assert shown[-1][1] == "err"


@pytest.mark.parametrize("failure_stage", ["prepare", "publish"])
def test_quotes_export_reports_locked_path_and_retries(
        studio_app, tmp_path, monkeypatch, failure_stage):
    import csv
    import errno

    import lqa_studio as studio_module

    studio, root = studio_app
    destination = tmp_path / "report.csv"
    studio._quote_results = [(0.0, 1.25, "一致", 0.95, "qa_001", "Synthetic result")]
    monkeypatch.setattr(studio, "_export_path", lambda _prefix: str(destination))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda message, kind: shown.append((message, kind)))

    def denied(*_args, **_kwargs):
        raise PermissionError(errno.EACCES, "access denied", str(destination))

    def publish_denied(staged, target):
        raise PermissionError(errno.EACCES, "access denied", staged, None, target)

    with monkeypatch.context() as faults:
        if failure_stage == "prepare":
            faults.setattr(studio, "_export_path", denied)
        else:
            faults.setattr(studio_module, "publish_new_file", publish_denied)
        studio._export_quotes_csv()
    assert not destination.exists()
    assert shown == [(studio_module.t("msg_export_locked") % destination.name, "err")]

    studio._export_quotes_csv()
    with destination.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows == [
        ["开始", "结束", "判定", "得分", "idx", "转写文本"],
        ["0.00", "1.25", "一致", "0.95", "qa_001", "Synthetic result"],
    ]
    assert shown[-1] == (studio_module.t("msg_exported_n_path") % (1, str(destination)), "ok")
    root.update()


@pytest.mark.parametrize("when", ["running", "decode", "no-match", "recognition", "queued"])
def test_quotes_export_uses_only_the_current_completed_check(
        studio_app, tmp_path, monkeypatch, when):
    import csv
    from types import SimpleNamespace

    import numpy as np

    import lqa_studio as studio_module

    studio, _root = studio_app
    library = tmp_path / "synthetic.db"
    media = tmp_path / "sample.wav"
    library.touch()
    media.touch()
    studio.st["langpack_db"] = str(library)
    studio.var_qpath.set(str(media))
    studio.var_qprefix.set("previous")
    monkeypatch.setattr(studio, "_save_now", lambda: None)
    thread_type = studio_module.threading.Thread
    pending = []

    def thread_factory(*args, **kwargs):
        if kwargs.get("target") == studio._quotes_worker:
            return SimpleNamespace(start=lambda: pending.append(kwargs["args"]))
        return thread_type(*args, **kwargs)

    problem = None
    phrase = "previous phrase"

    def decode(path):
        assert path == str(media)
        return np.ones(0 if problem == "decode" else 16000, dtype="float32")

    def quotes(path, prefix):
        assert path == str(library)
        return [] if problem == "no-match" else [(prefix + "_01", "合成", phrase)]

    def recognize(clip, **kwargs):
        if problem == "recognition":
            raise RuntimeError("synthetic recognition failure")
        return [SimpleNamespace(text=phrase)], None

    monkeypatch.setattr(studio_module.threading, "Thread", thread_factory)
    monkeypatch.setattr(studio_module, "decode_16k", decode)
    monkeypatch.setattr(studio_module, "segment_quotes", lambda audio: [(0.0, 1.0)])
    monkeypatch.setattr(studio_module, "load_langpack_quotes", quotes)
    monkeypatch.setattr(studio, "_get_model", lambda: SimpleNamespace(transcribe=recognize))

    older = tmp_path / "previous.csv"
    current = tmp_path / "current.csv"
    export_path = Mock(return_value=str(older))
    monkeypatch.setattr(studio, "_export_path", export_path)
    studio._do_quotes_check()
    studio._quotes_worker(*pending.pop())
    studio._pump()
    studio._export_quotes_csv()
    older_bytes = older.read_bytes()

    problem = when
    phrase = "current phrase"
    studio.var_qprefix.set("current")
    export_path.return_value = str(current)
    export_path.reset_mock()
    studio._do_quotes_check()
    failed = when in {"decode", "no-match", "recognition"}
    if when != "running":
        studio._quotes_worker(*pending.pop())
        if failed:
            studio._pump()
    studio._export_quotes_csv()
    assert not current.exists()
    export_path.assert_not_called()

    if when == "queued":
        studio._do_quotes_check()
        assert not pending
    if failed:
        problem = None
        studio._do_quotes_check()
    if pending:
        studio._quotes_worker(*pending.pop())
    studio._pump()
    studio._export_quotes_csv()
    with current.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream))[1:] == [
            ["0.00", "1.00", "一致", "1.00", "current_01", "current phrase"],
        ]
    assert older.read_bytes() == older_bytes


@pytest.mark.parametrize("match_count", [1, 2, 3])
def test_hist_export_truncation_uses_results_snapshot(studio_app, tmp_path, monkeypatch, match_count):
    import csv

    import lqa_studio as studio_module

    studio, root = studio_app
    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    cap = 2
    names = [f"shot-{number}.png" for number in range(match_count)]
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"x")
        studio_module.history.add("shot", str(path))
    late = tmp_path / "late.png"
    late.write_bytes(b"x")
    query = studio_module.history.search

    def search_then_add(*args, **kwargs):
        rows = query(*args, **kwargs)
        studio_module.history.add("shot", str(late))
        return rows

    monkeypatch.setattr(studio_module.history, "search", search_then_add)
    monkeypatch.setattr(studio_module, "HIST_EXPORT_CAP", cap)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._export_hist_csv()

    path, = output.glob("history_*.csv")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert [row["名称"] for row in csv.DictReader(handle)] == names[-cap:][::-1]
    assert studio_module.history.count() == match_count + 1
    if match_count > cap:
        assert shown == [(studio_module.t("msg_export_truncated") % cap, "warn")]
    else:
        assert shown == [(studio_module.t("msg_hist_exported") %
                          (match_count, str(path)), "ok")]
    root.update()


@pytest.mark.parametrize("state", ["missing", "corrupt"])
def test_hist_export_never_creates_or_recovers_database(
        studio_app, tmp_path, monkeypatch, state):
    import lqa_studio as studio_module

    studio, root = studio_app
    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    database = tmp_path / "export-history.db"
    original = b"synthetic corrupt history" if state == "corrupt" else None
    if original is not None:
        database.write_bytes(original)
    monkeypatch.setattr(studio_module.history, "DB_PATH", str(database))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._export_hist_csv()

    assert (database.read_bytes() if database.exists() else None) == original
    assert not list(tmp_path.glob("export-history.db.bad-*"))
    assert not list(output.glob("history_*.csv"))
    assert len(shown) == 1
    if state == "missing":
        assert shown[0] == (studio_module.tr("没有历史记录"), "warn")
    else:
        assert shown[0][1] == "err"
        assert shown[0][0].startswith(studio_module.t("msg_query_fail").split("%s")[0])
    root.update()


@pytest.mark.parametrize("state", ["sync", "scanned", "pending", "edited", "empty"])
def test_hist_export_keeps_missing_view_scope(studio_app, tmp_path, monkeypatch, state):
    import csv
    from queue import Queue

    import lqa_studio as studio_module

    studio, root = studio_app
    present = tmp_path / "take-available.png"
    absent = tmp_path / "take-missing.png"
    outside = tmp_path / "outside-missing.png"
    present.write_bytes(b"x")
    for path in (present, absent, outside):
        studio_module.history.add("shot", str(path))

    background = state in ("scanned", "pending")
    pending = Queue()
    monkeypatch.setattr(studio_module, "HIST_MISSING_SYNC", 1 if background else 10)
    monkeypatch.setattr(studio, "_hist_missing_worker",
                        lambda rows, seq: pending.put((rows, seq)))
    studio.sw_hist_missing.set(True)
    studio.var_hist.set("available" if state == "empty" else "take-")
    studio._do_history_search()
    if background:
        rows, seq = pending.get(timeout=5)
        if state == "scanned":
            studio._handle(("hist_missing_rows", (
                seq, [row for row in rows if row[1] == str(absent)])))
    if state == "edited":
        studio.var_hist.set("outside")

    output = tmp_path / "out"
    output.mkdir()
    studio.out_root = str(output)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    search = Mock(wraps=studio_module.history.search)
    monkeypatch.setattr(studio_module.history, "search", search)
    studio._export_hist_csv()

    if state in ("sync", "scanned"):
        path, = output.glob("history_*.csv")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            assert [row["路径"] for row in csv.DictReader(handle)] == [str(absent)]
        assert shown == [(studio_module.t("msg_hist_exported") % (1, str(path)), "ok")]
    else:
        assert not list(output.iterdir())
        expected = {
            "pending": studio_module.t("msg_hist_checking") % 2,
            "edited": studio_module.t("msg_hist_search_before_export"),
            "empty": studio_module.tr("没有历史记录"),
        }
        assert shown == [(expected[state], "warn")]
    search.assert_not_called()
    root.update()


@pytest.mark.parametrize(("mode", "page", "content_widget", "action"), [
    ("pro", "text", "txt_t", "btn_copy_all"),
    ("lite", "text", "txt_t", "btn_copy_all"),
    ("pro", "audio", "txt_a", "btn_copy_all"),
    ("lite", "audio", "txt_a", "btn_copy_all"),
    ("pro", "lang", "txt_lang", "btn_copy_result"),
    ("pro", "about", "txt_check", "btn_copy_report"),
    ("lite", "about", "txt_check", "btn_copy_report"),
])
def test_result_copy_skips_placeholder_and_reports_outcome(
        studio_root, monkeypatch, tmp_path, mode, page, content_widget, action):
    import lqa_studio as studio_module

    settings = dict(utils.default_settings(), mode=mode, out_root=str(tmp_path / "captures"))
    monkeypatch.setattr(studio_module, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(studio_module, "save_settings", Mock(return_value=True))
    studio = studio_module.Studio(studio_root)
    assert studio.is_lite is (mode == "lite")
    studio.select(page)
    studio_root.update()
    widget = getattr(studio, content_widget)
    assert widget._ph and widget.get("1.0", "end-1c").strip()
    copy = Mock(side_effect=[False, True])
    show = Mock()
    monkeypatch.setattr(studio_module, "copy_text", copy)
    monkeypatch.setattr(studio.toast, "show", show)
    widgets = [studio.pages[page]]
    buttons = []
    while widgets:
        child = widgets.pop()
        if isinstance(child, studio_module.Button) and child._text == studio_module.t(action):
            buttons.append(child)
        widgets.extend(child.winfo_children())
    button, = buttons

    def click():
        button._on_press(None)
        button._on_release(None)

    click()
    copy.assert_not_called()
    show.assert_called_once_with(studio_module.tr("没有可复制的内容"), "warn")

    body = "首行 · English\n次行 · 한국어"
    studio._append(widget, body)
    show.reset_mock()
    click()
    click()
    assert [attempt.args for attempt in copy.call_args_list] == [(body,), (body,)]
    assert [receipt.args for receipt in show.call_args_list] == [
        (studio_module.t("msg_copy_failed"), "err"),
        (studio_module.t("msg_copied") % len(body), "ok")]


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
@pytest.mark.parametrize("action", ["btn_copy_path", "btn_copy_content"])
def test_history_copy_reports_failure_then_success(studio_app, monkeypatch, tmp_path, language, action):
    from i18n import get_lang, set_lang, t, tr

    import lqa_studio as studio_module

    studio, _root = studio_app
    source = tmp_path / "合成录音.wav"
    source.write_bytes(b"synthetic recording")
    path = str(source)
    body = "OCR 正文\n転写 결과"
    assert studio_module.history.add("audio", path, body)
    studio.select("history")
    studio._do_history_search()
    assert studio._hist_paths == [path]
    studio.lb_hist.selection_set(0)

    copy = Mock(side_effect=[False, True])
    show = Mock()
    monkeypatch.setattr(studio_module, "copy_text", copy)
    monkeypatch.setattr(studio.toast, "show", show)
    previous = get_lang()
    try:
        set_lang(language)
        menu = dict(studio._hist_menu_items(path, has_text=True))
        run_copy = menu[t(action)]
        expected = path if action == "btn_copy_path" else body
        success = t("msg_path_copied") if action == "btn_copy_path" else tr("已复制内容")

        run_copy()
        run_copy()

        assert [attempt.args for attempt in copy.call_args_list] == [(expected,), (expected,)]
        assert [receipt.args for receipt in show.call_args_list] == [
            (t("msg_copy_failed"), "err"), (success, "ok")]
    finally:
        set_lang(previous)


def test_hist_menu_can_copy_file_name(studio_app, monkeypatch, tmp_path):
    """右键菜单要有「复制文件名」：报 bug 时常常只要名字，不用整条路径。"""
    import lqa_studio as L

    studio, root = studio_app
    copied = []
    monkeypatch.setattr(L, "copy_text", lambda s: (copied.append(s) or True))
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    path = str(tmp_path / "shot_20261205.png")
    labels = [item[0] for item in studio._hist_menu_items(path)]
    assert "复制文件名" in labels or "Copy name" in labels

    studio._copy_hist_name(path)
    assert copied and copied[-1] == "shot_20261205.png"
    root.update()


def test_cli_actions_set_failure_exit_code(studio_app, monkeypatch, capsys):
    """--shot-once 失败要以非零退出：脚本不能把「没拍到」当成功。"""
    import lqa_studio as L

    from PIL import Image

    studio, root = studio_app
    L.CLI_EXIT["code"] = 0
    monkeypatch.setattr(studio, "_shot_once", True)
    # 截屏本身要桩掉：隔离桌面（隐藏 desktop）上真抓屏会先失败，
    # 于是走的是「抓屏失败」而不是这条用例要验的「保存失败」路径，
    # 全量测试在隔离桌面上就永远红一次，等于这项门禁没人看。
    monkeypatch.setattr(L, "grab_all", lambda: Image.new("RGB", (40, 30)))
    monkeypatch.setattr(studio, "_save_shot", lambda *a, **k: (_ for _ in ()).throw(OSError("屏幕锁了")))
    monkeypatch.setattr(studio.toast, "show", lambda *a, **k: None)

    studio._do_full()
    out = capsys.readouterr().out
    assert "SHOT_FAIL" in out and "屏幕锁了" in out
    assert L.CLI_EXIT["code"] == 1, "失败必须记下非零退出码"
    root.update()


def test_cli_say_keeps_worst_code_and_prints(monkeypatch, capsys):
    import lqa_studio as L

    L.CLI_EXIT["code"] = 0
    L._cli_say("ok-line")
    assert L.CLI_EXIT["code"] == 0
    L._cli_say("bad-line", 1)
    L._cli_say("worse-line", 2)
    L._cli_say("still-bad", 1)
    assert L.CLI_EXIT["code"] == 2, "取最严重的那个"
    out = capsys.readouterr().out
    assert "ok-line" in out and "worse-line" in out
    L.CLI_EXIT["code"] = 0


def test_audio_error_text_covers_disk_and_size(studio_app):
    """录音中途停下：磁盘满、WAV 上限各有各的说法，别把内部标记摆给用户。"""
    from audio import DISK_FULL, SIZE_FULL

    studio, root = studio_app
    disk = studio._audio_error_text(DISK_FULL)
    size = studio._audio_error_text(SIZE_FULL)
    assert disk and size and disk != size
    assert "disk_full" not in disk and "size_full" not in size
    assert "4GB" in size or "4 GB" in size
    assert studio._audio_error_text("device gone") == "device gone"
    root.update()


def test_reset_settings_keeps_tokens_and_locations(studio_app, monkeypatch, tmp_path):
    """「恢复默认设置」不能把凭证和用户选定的位置一起抹掉。"""
    import lqa_studio as L
    import utils as U

    studio, root = studio_app
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    written = []
    monkeypatch.setattr(L, "save_settings", lambda st: (written.append(dict(st)), True)[1])
    out = str(tmp_path / "out")
    studio.out_root = out
    studio.st["out_root"] = out
    studio.st["feishu_token"] = "FAKEtoken0001"
    studio.st["llm_api_key"] = "sk-fake-123456"
    studio.st["langpack_db"] = "D:/lp/langpack.db"
    studio.st["theme"] = "light"
    studio.st["ui_lang"] = "en"
    root.update()

    studio.reset_settings()

    assert studio.st["theme"] == U.default_settings()["theme"], "外观该回默认"
    assert studio.st["ui_lang"] == U.default_settings()["ui_lang"], "界面语言该回默认"
    assert studio.st["feishu_token"] == "FAKEtoken0001", "token 不能被清掉"
    assert studio.st["llm_api_key"] == "sk-fake-123456"
    assert studio.st["out_root"] == out, "输出目录该保留"
    assert studio.st["langpack_db"] == "D:/lp/langpack.db", "语言包路径该保留"

    assert written, "恢复默认要写回设置"
    assert written[-1]["feishu_token"] == "FAKEtoken0001"
    assert written[-1]["theme"] == U.default_settings()["theme"]
    root.update()


def test_pick_langdb_validates_before_saving(studio_app, monkeypatch, tmp_path):
    """选语言包时当场验一次：选错库不写进设置，选对就报条目数。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    studio.st["langpack_db"] = "D:/old/good.db"

    good = tmp_path / "lp.db"
    con = sqlite3.connect(str(good))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("a1", "k", "中", "Hello"), ("a2", "k", "中", "Bye")])
    con.commit()
    con.close()

    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(good))
    studio.pick_langdb()
    assert studio.st["langpack_db"] == str(good), "选对了要写进设置"
    assert shown and shown[-1][1] == "ok" and "2" in shown[-1][0]

    bad = tmp_path / "notes.db"
    bad.write_text("not a database at all", encoding="utf-8")
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(bad))
    studio.pick_langdb()
    assert studio.st["langpack_db"] == str(good), "选错了不能把原来的库换掉"
    assert shown[-1][1] == "err" and "lp" in shown[-1][0]
    root.update()


def test_corrupt_settings_file_is_reported_and_preserved(studio_root, monkeypatch, tmp_path):
    """设置文件坏了：界面要说清楚，原文件要留，关窗存设置不能把唯一的线索抹掉。"""
    import lqa_studio as L

    path = tmp_path / "settings.json"
    original = b'{"theme": "light", "out_root": "D:/keep-me", '
    path.write_bytes(original)
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    monkeypatch.setattr(L, "SETTINGS_PATH", str(path))

    # 启动提示是 after(500ms) 排的：这里先拦住定时器，免得提示在用例断言前就弹掉，
    # 结果取决于 Studio 初始化花了多久
    pending = []
    monkeypatch.setattr(studio_root, "after", lambda ms, fn=None, *a: pending.append(fn))
    app = L.Studio(studio_root)
    studio_root.update()
    assert app._settings_unreadable and app._settings_load_error, \
        "读到坏设置却没记下原因，用户会以为一切正常"

    shown = []
    monkeypatch.setattr(app.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    app._warn_unreadable_settings()
    assert shown and shown[-1][1] == "err"
    assert "settings.json.bad-" in shown[-1][0], shown[-1][0]
    assert app.lb_status.cget("text") == L.t("msg_settings_defaults")

    kept = [p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bad-")]
    assert len(kept) == 1 and kept[0].read_bytes() == original

    # 用户随后改设置/关窗：settings.json 会被正常内容覆盖，但原文件必须还在
    app.save_st()
    assert path.read_bytes() != original
    assert kept[0].read_bytes() == original, "坏文件内容被写没了，等于彻底无迹可寻"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-")] == [], \
        "坏文件不该被当成可恢复的「好副本」"
    studio_root.update()


def test_manual_annotation_accumulates_into_one_file_and_undoes(studio_app, monkeypatch, tmp_path):
    """连续画框只该多出一份标注图；撤销要把上一个框真的去掉。

    以前每画一个框都从「已经标注过的当前图」再派生一次：
    x_annotated.png → x_annotated_annotated.png 一路涨，画廊里全是半成品，
    画错一个还只能重截。
    """
    from types import SimpleNamespace
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    studio._thumb_cache = {}
    shot = tmp_path / "shot.png"
    Image.new("RGB", (400, 300), (30, 30, 30)).save(shot)
    studio._gal_cur = str(shot)
    studio._gal_scale = (1, 1)
    studio._gal_origin = (0, 0)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._annotate_mode = False
    studio._toggle_annotate_mode()
    assert studio._annotate_mode is True
    for x0, y0 in ((20, 20), (200, 150)):
        studio._annotate_press(SimpleNamespace(x=x0, y=y0))
        studio._annotate_release(SimpleNamespace(x=x0 + 100, y=y0 + 60))

    red = (235, 72, 72)

    def red_rows(path):
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            return sum(1 for y in range(h)
                       if any(im.getpixel((x, y)) == red for x in range(w)))

    pngs = sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".png")
    assert pngs == ["shot.png", "shot_annotated.png"], pngs
    annotated = str(tmp_path / "shot_annotated.png")
    two_boxes = red_rows(annotated)
    assert two_boxes > 0 and "2" in shown[-1][0], shown[-1]
    assert studio.btn_ann_undo._state == "normal", "有框可撤时按钮该能点"

    studio._annotate_undo()
    assert red_rows(annotated) < two_boxes, "撤销后上一个框还在"
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".png") == pngs

    studio._annotate_undo()                       # 撤掉最后一个：回到原图
    assert studio._gal_cur == str(shot)
    # 本次会话自己写出的半成品要一起删掉，画廊里不留「只剩一个框」的图
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".png") == ["shot.png"]
    studio._annotate_undo()                       # 没框可撤：只提示，不报错
    assert shown[-1][1] == "warn"

    # 已经在标注图上继续画（比如第二天又开一次）：撤到底也不能删这份图
    with Image.open(shot) as im:
        im.convert("RGB").save(tmp_path / "shot_annotated.png")
    studio._toggle_annotate_mode()                # 退出
    studio._gal_cur = str(tmp_path / "shot_annotated.png")
    studio._toggle_annotate_mode()                # 重新进入，源 = 标注图
    studio._annotate_press(SimpleNamespace(x=10, y=10))
    studio._annotate_release(SimpleNamespace(x=80, y=50))
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("shot_annotated_annotated")] == []
    studio._annotate_undo()
    assert (tmp_path / "shot_annotated.png").exists(), "不是本次写的标注图不能删"
    assert studio._gal_cur == str(tmp_path / "shot_annotated.png")
    root.update()


def test_suspect_pass_does_not_overwrite_manual_annotation(monkeypatch, tmp_path, make_tk_root):
    """「判读圈注」与「手动画框」各写各的文件：谁后跑都不许改对方那张图。

    两者以前都写 x_annotated.png：手动画好框再点一次圈注，手工框被机器结果
    整张覆盖（反之亦然），界面上却只看到「圈注完成」。
    """
    from PIL import Image, ImageDraw
    from types import SimpleNamespace

    import annotate
    import lqa_studio as L
    import terminology as term_mod

    app, root = _batch_app(monkeypatch, make_tk_root)
    app.out_shot = str(tmp_path)
    app._thumb_cache = {}
    shot = tmp_path / "shot.png"
    Image.new("RGB", (400, 300), (30, 30, 30)).save(shot)

    # 1) 手动画一个框
    app._gal_cur = str(shot)
    app._gal_scale = (1, 1)
    app._gal_origin = (0, 0)
    app._annotate_mode = False
    app._toggle_annotate_mode()
    app._annotate_press(SimpleNamespace(x=20, y=20))
    app._annotate_release(SimpleNamespace(x=120, y=80))
    manual = tmp_path / "shot_annotated.png"
    assert manual.exists()
    before = manual.read_bytes()

    # 2) 再跑判读圈注（OCR/术语 stub 掉）
    def fake_suspect(img, path, terms):
        out = img.convert("RGB").copy()
        ImageDraw.Draw(out).rectangle([260, 200, 320, 224], outline=(0, 200, 255), width=3)
        return out, 1, [("Play", [("Start", "开始")])]

    monkeypatch.setattr(annotate, "annotate_suspicious", fake_suspect)
    monkeypatch.setattr(term_mod, "load_terms", lambda: {"开始": "Start"})
    monkeypatch.setattr(app, "_load_gallery", lambda: None)
    monkeypatch.setattr(app, "_show_gal", lambda p: None)
    app._annotate_worker(str(shot))

    assert manual.read_bytes() == before, "手工画的框被圈注覆盖了"
    suspect = tmp_path / "shot_suspect.png"
    assert suspect.exists(), sorted(p.name for p in tmp_path.iterdir())

    # 3) 在圈注图上再圈一次：就改这一份，不再派生 _suspect_suspect
    app._annotate_worker(str(suspect))
    pngs = sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".png")
    assert pngs == ["shot.png", "shot_annotated.png", "shot_suspect.png"], pngs
    root.update()


def test_annotate_mode_requires_a_shot(monkeypatch, tmp_path, make_tk_root):
    """没有图时进标注模式只会给个十字光标、拖半天没反应——直接说清楚。"""
    app, root = _batch_app(monkeypatch, make_tk_root)
    app._gal_cur = ""
    shown = []
    monkeypatch.setattr(app.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    app._toggle_annotate_mode()

    assert app._annotate_mode is False
    assert shown and shown[-1][1] == "warn"
    root.update()


def _backup_files(tmp_path, *names):
    import json as _json
    for name, payload in names:
        (tmp_path / name).write_text(_json.dumps(payload), encoding="utf-8")


def test_backup_row_shows_count_and_restores_newest_usable(studio_app, monkeypatch, tmp_path):
    """设置页要看得见备份，并且能从最近一份「能读」的备份回退。"""
    import json

    import lqa_studio as L

    studio, root = studio_app
    _backup_files(tmp_path,
                  ("settings.json.bak-20260101_010101", {"fps": 25, "trans_window": 10}),
                  ("settings.json.bak-20260202_020202", {"fps": 60, "trans_window": 32}))
    # 最新那份是坏的：恢复时应该跳过它，不能拿一份读不出来的文件当依据
    (tmp_path / "settings.json.bak-20260303_030303").write_text("{broken", encoding="utf-8")

    studio._refresh_backup_row()
    assert "3" in studio.lb_backup.cget("text")
    assert studio.btn_restore_backup._state == "normal"

    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(L, "save_settings", utils.save_settings)   # 落盘也要真写，验文件
    shown = []
    # 恢复会重建界面（toast 对象也是新的）：补到类上才能收到重建后的提示
    monkeypatch.setattr(type(studio.toast), "show",
                        lambda self, text, kind="ok": shown.append((text, kind)))

    studio.restore_settings_backup()

    assert studio.st["fps"] == 60 and studio.st["trans_window"] == 32
    on_disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert on_disk["fps"] == 60, "恢复后要落盘，不能只改内存"
    assert shown and shown[-1][1] == "ok"
    root.update()


def test_backup_restore_without_backups_says_so(studio_app, monkeypatch, tmp_path):
    import lqa_studio as L

    studio, root = studio_app
    studio._refresh_backup_row()
    assert studio.btn_restore_backup._state == "disabled"
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    called = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: called.append("asked") or True)

    studio.restore_settings_backup()

    assert called == [], "没有备份时不该弹确认框"
    assert shown and shown[-1][1] == "warn"
    root.update()


def test_backup_restore_rejects_and_sanitizes_bad_values(studio_app, monkeypatch, tmp_path):
    """备份里手改坏的字段不能原样写进设置（和导入配置同一套校验）。"""
    import lqa_studio as L

    studio, root = studio_app
    _backup_files(tmp_path, ("settings.json.bak-20260101_010101",
                             {"fps": "abc", "theme": "neon", "trans_window": 32}))
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    shown = []
    # 恢复会重建界面（toast 对象也是新的）：补到类上才能收到重建后的提示
    monkeypatch.setattr(type(studio.toast), "show",
                        lambda self, text, kind="ok": shown.append((text, kind)))

    studio.restore_settings_backup()

    assert studio.st["fps"] == utils.default_settings()["fps"]
    assert studio.st["theme"] in ("dark", "light")
    assert studio.st["trans_window"] == 32
    assert shown and "2" in shown[-1][0], shown[-1]   # 「2 项无效值已回落默认」
    root.update()


def test_backup_row_fits_with_long_text_in_every_language(studio_app, tmp_path):
    """备份信息最长时（有备份 + 有坏文件）四语都不许把恢复按钮挤出卡片。"""
    from i18n import set_lang

    studio, root = studio_app
    root.geometry("1000x700")
    _backup_files(tmp_path,
                  ("settings.json.bak-20260101_010101", {"fps": 25}),
                  ("settings.json.bak-20260202_020202", {"fps": 60}),
                  ("settings.json.bak-20260303_030303", {"fps": 30}))
    (tmp_path / "settings.json.bad-20260404_040404").write_text("{broken", encoding="utf-8")
    try:
        for lang in ("zh", "en", "ja", "ko"):
            set_lang(lang)
            studio._rebuild_ui()
            root.geometry("1000x700")
            studio.select("settings")
            root.update_idletasks()
            root.update()
            studio._refresh_backup_row()
            root.update()
            assert "3" in studio.lb_backup.cget("text"), studio.lb_backup.cget("text")
            assert studio.lb_backup_broken.winfo_manager() == "pack"
            bad = _layout_offenders(studio.pages["settings"], lang)
            assert not bad, "%s 下备份行被挤出容器：%r" % (lang, bad[:4])
    finally:
        set_lang("zh")
    root.update()


def test_diff_output_follows_extension_not_string_replace(studio_app, monkeypatch, tmp_path):
    """差异图的落点按扩展名派生：目录名里带 .png、或截图没有扩展名，都不能把路径弄坏。

    以前是 `path.replace(os.path.splitext(path)[1], "_diff.png")`：
    目录叫 `v1.png` 时连目录一起换掉（写进不存在的路径），没有扩展名时
    `replace("")` 会在每个字符之间塞后缀——两种都只报一句「对比失败」。
    """
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    monkeypatch.setattr(L.Studio, "_show_gal", lambda self, path: None)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    sub = tmp_path / "v1.png"
    sub.mkdir()
    current = sub / "a.png"
    Image.new("RGB", (120, 90), (10, 10, 10)).save(current)
    other = tmp_path / "other.png"
    Image.new("RGB", (120, 90), (200, 40, 40)).save(other)
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(other))

    studio._gal_cur = str(current)
    studio._do_diff()
    made = sorted(p.name for p in sub.iterdir())
    assert made == ["a.png", "a_diff.png"], made
    assert shown[-1][1] == "ok", shown[-1]

    bare = tmp_path / "shot"
    Image.new("RGB", (120, 90), (10, 10, 10)).save(bare, format="PNG")
    studio._gal_cur = str(bare)
    studio._do_diff()
    assert (tmp_path / "shot_diff.png").exists()
    assert not [p.name for p in tmp_path.iterdir() if "_diff.png" in p.name and p.name != "shot_diff.png"]
    root.update()


def test_diff_refuses_same_image(studio_app, monkeypatch, tmp_path):
    """拿同一张图跟自己比只会得到一张全黑图：直接说清楚，别生成文件。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    shot = tmp_path / "shot.png"
    Image.new("RGB", (60, 40), (5, 5, 5)).save(shot)
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(shot))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._gal_cur = str(shot)
    studio._do_diff()

    assert shown and shown[-1][1] == "warn", shown
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".png") == ["shot.png"]
    root.update()


def test_diff_button_label_matches_what_it_does():
    """它比的是两张截图，标签不能再写「与语言包比对」。"""
    import i18n

    for lang in ("zh", "en", "ja", "ko"):
        label = i18n.STRINGS[lang]["btn_diff"]
        assert "语言包" not in label and "lang pack" not in label.lower(), (lang, label)
    assert "差异" in i18n.STRINGS["zh"]["btn_diff"]


def test_file_picker_titles_follow_ui_language(studio_app, monkeypatch):
    """英文界面里点「选择音频」不该弹出中文标题的窗口。"""
    import lqa_studio as L
    from i18n import set_lang

    studio, root = studio_app
    seen = []

    def fake_open(**kwargs):
        seen.append(kwargs)
        return ""

    monkeypatch.setattr(L.filedialog, "askopenfilename", fake_open)
    monkeypatch.setattr(L.filedialog, "askopenfilenames", lambda **k: (seen.append(k) or ()))
    try:
        set_lang("en")
        studio.pick_file()
        studio._batch_transcribe()
        assert seen, "没有真的打开文件选择窗口"
        assert seen[0]["title"] == "Pick an audio or video file", seen[0]
        assert seen[1]["title"] == "Pick several audio or video files", seen[1]
        assert any(label == "Media files" for label, _pat in seen[0]["filetypes"]), seen[0]
        assert any(label == "All files" for label, _pat in seen[0]["filetypes"]), seen[0]
        assert studio._trans_busy is False, "取消选择后不该一直卡在忙碌状态"

        set_lang("ja")
        studio.pick_file()
        assert seen[-1]["title"] == "音声・動画を選択", seen[-1]
    finally:
        set_lang("zh")
    root.update()


def test_logs_never_touch_the_repo_log_dir(studio_app, monkeypatch, tmp_path):
    """用例写的日志只许落在临时目录：真实 logs/ 里曾混进一堆「synthetic OCR failure」。"""
    import lqa_studio as L
    import utils as U

    studio, root = studio_app
    repo_logs = os.path.abspath(os.path.join(U.HERE, "logs"))
    target = os.path.abspath(L.log_dir())
    assert target != repo_logs, "日志目录还指着仓库 logs/"
    assert not target.startswith(repo_logs + os.sep), target

    U.append_failure_log(L.log_dir(), "ocr", "synthetic OCR failure")
    with open(os.path.join(target, "failures.log"), encoding="utf-8") as fh:
        assert "synthetic OCR failure" in fh.read()

    before = 0
    real = os.path.join(repo_logs, "failures.log")
    if os.path.exists(real):
        before = len(open(real, encoding="utf-8", errors="replace").readlines())
    U.append_failure_log(L.log_dir(), "ocr", "synthetic OCR failure 2")
    after = before
    if os.path.exists(real):
        after = len(open(real, encoding="utf-8", errors="replace").readlines())
    assert after == before, "失败记录又写进仓库 logs/ 了"
    root.update()


def test_hist_restore_button_uses_latest_backup(studio_app, monkeypatch, tmp_path):
    """「恢复上次清理」要真的拿最近一份历史库备份换回来，并刷新搜索与统计。"""
    import lqa_studio as L

    studio, root = studio_app
    backup = tmp_path / "history.db.bak-20260101_010101"
    backup.write_bytes(b"x")
    monkeypatch.setattr(L.history, "last_backup", lambda: (str(backup), 1.0))
    studio._sync_hist_restore()
    assert studio.btn_hist_restore._state == "normal"

    calls = []

    def fake_restore(path=None):
        calls.append(path)
        return 5, path, 2

    monkeypatch.setattr(L.history, "restore_backup", fake_restore)
    monkeypatch.setattr(studio, "_refresh_hist_stats", lambda: calls.append("stats"))
    monkeypatch.setattr(studio, "_do_history_search", lambda: calls.append("search"))
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._restore_history()

    assert calls[0] == str(backup), calls
    assert "stats" in calls and "search" in calls, calls
    assert shown and shown[-1][1] == "ok", shown[-1]
    assert "5" in shown[-1][0] and "2" in shown[-1][0], shown[-1]
    root.update()


def test_hist_restore_without_backup_warns(studio_app, monkeypatch):
    import lqa_studio as L

    studio, root = studio_app
    monkeypatch.setattr(L.history, "last_backup", lambda: ("", 0.0))
    studio._sync_hist_restore()
    assert studio.btn_hist_restore._state == "disabled"
    asked = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: asked.append(a) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._restore_history()

    assert asked == [], "没有备份时不该弹确认框"
    assert shown and shown[-1][1] == "warn"
    root.update()


def test_hist_restore_failure_is_reported(studio_app, monkeypatch, tmp_path):
    import lqa_studio as L

    studio, root = studio_app
    backup = tmp_path / "history.db.bak-20260101_010101"
    backup.write_bytes(b"x")
    monkeypatch.setattr(L.history, "last_backup", lambda: (str(backup), 1.0))

    def boom(path=None):
        raise L.history.RestoreError("disk on fire")

    monkeypatch.setattr(L.history, "restore_backup", boom)
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._restore_history()

    assert shown and shown[-1][1] == "err" and "disk on fire" in shown[-1][0], shown
    root.update()


def _age_index_rows(tmp_path, rows):
    import sqlite3
    import time

    import index

    index.init()
    for name, days, kind in rows:
        path = tmp_path / name
        path.write_bytes(b"x")
        index.add(kind, str(path))
        if days:
            con = sqlite3.connect(index.DB_PATH)
            con.execute("UPDATE items SET created=? WHERE path=?",
                        (time.time() - days * 86400, str(path)))
            con.commit()
            con.close()


def test_prune_old_history_preview_and_apply(studio_app, monkeypatch, tmp_path):
    """命令行一直有 --prune-history，界面现在也能按天数清理，且清理后可撤销。"""
    import index

    studio, root = studio_app
    _age_index_rows(tmp_path, [("keep_new.png", 0, "shot"),
                               ("gone_old.png", 90, "shot"),
                               ("gone_audio.wav", 90, "audio")])
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    assert studio._prune_preview(30, None) == 2
    assert studio._prune_preview(30, "audio") == 1
    assert studio._prune_preview(365, None) == 0

    assert studio._prune_apply(30, "audio") == 1
    assert index.count() == 2
    assert studio.btn_hist_restore._state == "normal", "清理之后应该能撤销"

    assert studio._prune_apply(30, None) == 1
    assert index.count() == 1
    root.update()


def test_prune_old_history_dialog_smoke(studio_app):
    import tkinter as tk

    import lqa_studio as L

    studio, root = studio_app
    top = studio._prune_old_history()
    root.update()
    try:
        assert isinstance(top, tk.Toplevel)
        assert top.title() == L.t("dlg_prune_title")
        buttons = [w for w in _all_desc(top) if isinstance(w, L.Button)]
        assert len(buttons) >= 3, "对话框缺按钮"
        labels = " ".join(w._text for w in buttons)
        assert L.t("btn_prune_now") in labels and L.t("btn_close") in labels, labels
    finally:
        top.destroy()
    root.update()


def test_prune_old_history_rejects_bad_days(studio_app, monkeypatch):
    """天数填 0/空/字母都不能当成「清理全部」。"""
    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    for bad in ("0", "", "  ", "abc", "-5"):
        assert studio._prune_days(bad) is None, bad
    assert studio._prune_days("7") == 7
    assert studio._prune_days(" 30 ") == 30
    assert shown and all(kind == "warn" for _text, kind in shown), shown
    root.update()


def test_clear_all_history_becomes_undoable(studio_app, monkeypatch, tmp_path):
    """「清空全部」之后「恢复上次清理」要立刻变可点，并能把记录找回来。"""
    import index
    import lqa_studio as L

    studio, root = studio_app
    _age_index_rows(tmp_path, [("one.png", 0, "shot"), ("two.wav", 3, "audio")])
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._sync_hist_restore()
    assert studio.btn_hist_restore._state == "disabled"

    studio._clear_all_hist()
    root.update()

    assert index.count() == 0, "清空没生效"
    assert shown and shown[-1][1] == "ok", shown
    assert studio.btn_hist_restore._state == "normal", "清空后应该能撤销"

    restored, used, before = index.restore_backup()
    assert (restored, before) == (2, 0), (restored, before)
    assert index.count() == 2
    root.update()


def test_clear_all_history_reports_backup_failure(studio_app, monkeypatch, tmp_path):
    """备份失败时清空要中止并提示，不能把记录抹掉还没得撤。"""
    import index
    import lqa_studio as L

    studio, root = studio_app
    _age_index_rows(tmp_path, [("keep.png", 0, "shot")])
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(index, "_snapshot_before_prune",
                        lambda: (_ for _ in ()).throw(OSError("disk full")))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._clear_all_hist()
    root.update()

    assert index.count() == 1, "备份失败还清了库"
    assert shown and shown[-1][1] == "err", shown


def test_prune_old_ignores_missing_only_switch(studio_app, monkeypatch, tmp_path):
    """按天数清理只数过期记录：历史页开着「只看失效」也不该顺手清掉今天的失效记录。"""
    import os

    import index

    studio, root = studio_app
    _age_index_rows(tmp_path, [("fresh_missing.png", 0, "shot"),
                               ("old_present.png", 90, "shot")])
    os.remove(tmp_path / "fresh_missing.png")
    studio.sw_hist_missing.set(True)

    assert studio._prune_preview(30, None) == 1, "失效记录被算进「按天数清理」了"
    assert studio._prune_apply(30, None) == 1
    assert index.count() == 1
    assert index.count_missing() == 1, "失效记录该留给「清理失效」"
    root.update()


def test_record_window_list_keeps_region_mode_reachable(studio_app, monkeypatch):
    """刷新窗口列表后默认仍是「按上方区域」：不然录屏就只剩窗口模式，回不去了。"""
    import lqa_studio as L

    studio, root = studio_app
    monkeypatch.setattr(L, "enum_windows",
                        lambda: [("Game Window", (10, 20, 300, 200)),
                                 ("Chat Window", (40, 50, 100, 80))])

    studio._refresh_win_vid()
    root.update()

    values = list(studio.cb_win_vid["values"])
    assert values[0] == L.t("win_region"), values
    assert values[1:] == ["Game Window", "Chat Window"], values
    assert studio.cb_win_vid.current() == 0
    assert studio._selected_window_title() is None, "默认不该当成窗口模式"

    studio.cb_win_vid.current(1)
    assert studio._selected_window_title() == "Game Window"
    studio.cb_win_vid.current(2)
    assert studio._selected_window_title() == "Chat Window"
    root.update()


def test_window_shot_uses_live_rect(studio_app, monkeypatch):
    """按窗口截图要按标题实时取位置：刷新完再挪窗口，不能还照旧坐标截。"""
    import lqa_studio as L

    studio, root = studio_app
    studio._windows = [("Game Window", (10, 20, 300, 200))]
    studio.cb_win["values"] = ["Game Window"]
    studio.cb_win.current(0)
    monkeypatch.setattr(L, "enum_windows",
                        lambda: [("Game Window", (400, 300, 500, 260))])
    captured = []
    monkeypatch.setattr(studio, "_do_window_shot",
                        lambda x, y, w, h, title: captured.append((x, y, w, h, title)))
    monkeypatch.setattr(studio.root, "after", lambda _ms, fn, *a: fn(*a))
    monkeypatch.setattr(studio.root, "withdraw", lambda: None)

    studio.shot_window()

    assert captured == [(400, 300, 500, 260, "Game Window")], captured
    root.update()


def test_window_shot_refuses_when_window_is_gone(studio_app, monkeypatch):
    """窗口关了/改名了：宁可提示重选，也别截一块别的东西。"""
    import lqa_studio as L

    studio, root = studio_app
    studio._windows = [("Gone Window", (10, 20, 300, 200))]
    studio.cb_win["values"] = ["Gone Window"]
    studio.cb_win.current(0)
    monkeypatch.setattr(L, "enum_windows", lambda: [("Other Window", (0, 0, 10, 10))])
    captured = []
    monkeypatch.setattr(studio, "_do_window_shot", lambda *a: captured.append(a))
    refreshed = []
    monkeypatch.setattr(studio, "_refresh_windows", lambda: refreshed.append(1))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.shot_window()

    assert captured == [], "窗口没了还去截了"
    assert refreshed == [1], "该顺手刷新窗口列表"
    assert shown and shown[-1][1] == "warn", shown
    root.update()


def test_window_shot_falls_back_when_enumeration_fails(studio_app, monkeypatch):
    """枚举失败（不是窗口没了）时退回刷新时的位置，不能因此拍不了。"""
    import lqa_studio as L

    studio, root = studio_app
    studio._windows = [("Game Window", (10, 20, 300, 200))]
    studio.cb_win["values"] = ["Game Window"]
    studio.cb_win.current(0)
    monkeypatch.setattr(L, "enum_windows",
                        lambda: (_ for _ in ()).throw(OSError("enum blew up")))
    captured = []
    monkeypatch.setattr(studio, "_do_window_shot",
                        lambda x, y, w, h, title: captured.append((x, y, w, h, title)))
    monkeypatch.setattr(studio.root, "after", lambda _ms, fn, *a: fn(*a))
    monkeypatch.setattr(studio.root, "withdraw", lambda: None)

    studio.shot_window()

    assert captured == [(10, 20, 300, 200, "Game Window")], captured
    root.update()


def test_switching_back_to_a_shot_shows_its_saved_ocr(studio_app, monkeypatch, tmp_path):
    """切回已经 OCR 过的截图，结果框要把以前的文本读回来，而不是显示占位符。"""
    from PIL import Image

    import index

    studio, root = studio_app
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    Image.new("RGB", (40, 30), (1, 2, 3)).save(first)
    Image.new("RGB", (40, 30), (4, 5, 6)).save(second)
    (tmp_path / "first.txt").write_text("Play  \nStart", encoding="utf-8")

    studio._show_gal(str(first))
    root.update()
    assert studio.txt_ocr._ph is False
    assert "Start" in studio.txt_ocr.get("1.0", "end")

    studio._show_gal(str(second))
    root.update()
    assert studio.txt_ocr._ph is True, "没有 OCR 的图还是占位符"

    studio._show_gal(str(first))
    root.update()
    assert studio.txt_ocr._ph is False, "切回来该显示以前的结果"
    assert "Start" in studio.txt_ocr.get("1.0", "end")
    assert studio.btn_ocr_read._state == "normal"
    root.update()


def test_shot_ocr_falls_back_to_history_text(studio_app, monkeypatch, tmp_path):
    """没有同名 txt 时用索引里存的 OCR 文本（比如 txt 被挪走了）。"""
    from PIL import Image

    import index

    studio, root = studio_app
    shot = tmp_path / "indexed.png"
    Image.new("RGB", (40, 30), (9, 9, 9)).save(shot)
    index.init()
    index.add("shot", str(shot), "indexed OCR body")
    monkeypatch.setattr(studio, "_saved_ocr_text", studio._saved_ocr_text)

    studio._show_gal(str(shot))
    root.update()
    assert studio.txt_ocr._ph is False
    assert "indexed OCR body" in studio.txt_ocr.get("1.0", "end")
    root.update()


def test_shot_ocr_placeholder_when_nothing_saved(studio_app, tmp_path):
    from PIL import Image

    studio, root = studio_app
    shot = tmp_path / "plain.png"
    Image.new("RGB", (40, 30), (7, 7, 7)).save(shot)

    studio._show_gal(str(shot))
    root.update()
    assert studio.txt_ocr._ph is True
    assert studio.btn_ocr_read._state == "disabled"
    root.update()


def _burst_app(studio_app, monkeypatch, counts, interval=1):
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    answers = list(counts)
    asked = []
    import tkinter.simpledialog as sd

    def ask(title, prompt, **kw):
        asked.append((title, prompt))
        return answers.pop(0) if answers else None

    monkeypatch.setattr(sd, "askinteger", ask)
    shots = []
    monkeypatch.setattr(L, "grab_all", lambda: Image.new("RGB", (30, 20)))
    monkeypatch.setattr(studio, "_save_shot", lambda img, tag="": shots.append(tag))
    hidden = []
    monkeypatch.setattr(studio.root, "withdraw", lambda: hidden.append("hide"))
    monkeypatch.setattr(studio.root, "deiconify", lambda: hidden.append("show"))
    monkeypatch.setattr(studio.root, "update_idletasks", lambda: None)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    return studio, root, shots, hidden, shown, asked


def test_burst_runs_then_restores_button(studio_app, monkeypatch):
    """连拍：窗口只在抓图那一刻隐藏，结束后按钮文案恢复、报「完成 N 张」。"""
    import lqa_studio as L

    studio, root, shots, hidden, shown, _asked = _burst_app(studio_app, monkeypatch, [2, 1])

    studio._do_burst()
    assert studio._burst_running is True
    assert studio.btn_burst._text == L.t("btn_burst_stop")
    assert shots == ["_burst"], shots
    assert hidden[:2] == ["hide", "show"], hidden

    job = studio._burst_job
    if job is not None:
        root.after_cancel(job)
    studio._burst_next()

    assert shots == ["_burst", "_burst"], shots
    assert studio._burst_running is True, "第 2 张拍完还没到下结论的时候"
    studio._burst_next()          # 拍满 N 张：这一跳收尾

    assert studio._burst_running is False
    assert studio.btn_burst._text == L.t("btn_burst")
    assert shown and shown[-1] == (L.t("msg_burst_done") % 2, "ok"), shown
    root.update()


def test_burst_can_be_stopped(studio_app, monkeypatch):
    """中途能停：以前窗口藏起来、跑完全程才回来。"""
    import lqa_studio as L

    studio, root, shots, _hidden, shown, _asked = _burst_app(studio_app, monkeypatch, [5, 60])

    studio._do_burst()
    job = studio._burst_job
    assert job is not None
    studio._stop_burst()
    root.update()

    assert studio._burst_running is False
    assert studio._burst_job is None
    assert len(shots) == 1, "停止后不该继续拍"
    assert shown and shown[-1][1] == "warn" and "1" in shown[-1][0], shown[-1]
    assert studio.btn_burst._text == L.t("btn_burst")


def test_burst_prompts_follow_ui_language(studio_app, monkeypatch):
    """连拍的弹框以前写死中文，英文界面也弹「拍几张？」。"""
    from i18n import set_lang

    studio, root, _shots, _hidden, _shown, asked = _burst_app(studio_app, monkeypatch, [None])
    try:
        set_lang("en")
        studio._do_burst()
        assert asked, "没有弹过对话框"
        title, prompt = asked[0]
        assert title == "Burst capture", title
        assert "How many" in prompt, prompt
    finally:
        set_lang("zh")
    assert getattr(studio, "_burst_running", False) is False, "取消对话框不该开始连拍"
    root.update()


def _delay_app(studio_app, monkeypatch, secs="5"):
    import lqa_studio as L

    studio, root = studio_app
    studio.cb_delay.set(secs)
    jobs = {}
    cancelled = []

    def fake_after(ms, fn=None, *args):
        jobs["last"] = (ms, fn, args)
        return "after#1"

    def fake_cancel(job):
        cancelled.append(job)
        jobs["cancel"] = job

    monkeypatch.setattr(studio.root, "after", fake_after)
    monkeypatch.setattr(studio.root, "after_cancel", fake_cancel)
    shots = []
    monkeypatch.setattr(studio, "shot_full", lambda: shots.append(1))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    return studio, root, jobs, cancelled, shots, shown


def test_delay_shot_can_be_cancelled_by_clicking_again(studio_app, monkeypatch):
    """延时截图倒计时里再点一次就是取消（以前只会重新开始，点错了没法撤）。"""
    import lqa_studio as L

    studio, root, jobs, cancelled, shots, shown = _delay_app(studio_app, monkeypatch)

    studio.shot_delay()
    assert studio._delay_running is True
    assert studio.btn_shot_delay._text == L.t("btn_delay_cancel")
    assert jobs["last"][0] <= 1000, jobs["last"]

    studio.shot_delay()          # 再点一次
    assert studio._delay_running is False
    assert studio._shot_delay_job is None
    assert cancelled, "没有撤掉排着的倒计时"
    assert shots == [], "取消后不该再截图"
    assert shown and shown[-1] == (L.t("msg_delay_cancelled"), "warn"), shown
    assert studio.btn_shot_delay._text == L.t("btn_shot_delay")
    root.update()


def test_delay_shot_fires_when_countdown_ends(studio_app, monkeypatch):
    studio, root, _jobs, _cancelled, shots, _shown = _delay_app(studio_app, monkeypatch, secs="1")

    studio.shot_delay()
    assert studio._delay_running is True
    studio._shot_delay_tick(time.monotonic() - 0.01)   # 时间到

    assert shots == [1], shots
    assert studio._delay_running is False
    assert studio.btn_shot_delay._text == studio_module_text("btn_shot_delay")
    root.update()


def studio_module_text(key):
    import lqa_studio as L

    return L.t(key)


def test_about_page_keeps_update_state_visible(studio_app):
    """「发现新版本」原来只有一条会消失的 toast；关于页那行标签建了却从没填过。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("about")
    root.update()
    assert studio.lb_update.cget("text") == ""

    studio._show_update("v9.9.9", "")
    root.update()
    assert "v9.9.9" in studio.lb_update.cget("text")
    assert studio.lb_update.cget("fg") == L.T.amber

    # 重建界面（切语言/主题）之后仍然看得见
    studio._rebuild_ui()
    studio.select("about")
    root.update()
    assert "v9.9.9" in studio.lb_update.cget("text")
    root.update()


def test_about_page_shows_up_to_date_and_failure(studio_app, monkeypatch):
    import lqa_studio as L

    studio, root = studio_app
    studio.select("about")
    root.update()

    studio._set_update_state(L.t("msg_update_checked_at") % (L.APP_VER, "12:00"), "ok")
    root.update()
    assert L.APP_VER in studio.lb_update.cget("text")
    assert studio.lb_update.cget("fg") == L.T.green

    studio._handle(("update_state", ("检查更新失败", "err")))
    root.update()
    assert studio.lb_update.cget("text") == "检查更新失败"
    assert studio.lb_update.cget("fg") == L.T.red
    root.update()


SILENT_ALLOWED = {
    # 这些在「没有可操作对象」时本来就该是禁用/不可达的，不属于「点了没反应」
    "stop_audio", "stop_video", "enlarge_ocr", "enlarge_lang",
}


def test_empty_state_actions_all_say_something(studio_app, monkeypatch):
    """空状态下点每个动作，都得有 toast / 状态栏 / 弹框 / 写日志中的至少一种反应。

    这条盯的是「点了没反应」：用户分不清是程序卡住还是自己点错了。
    新增动作时要顺手加进这张表——真是禁用态的，写进 SILENT_ALLOWED 并说明原因。
    """
    import lqa_studio as L

    studio, root = studio_app
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: "")
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: "")
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: False)
    monkeypatch.setattr(L.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(L.messagebox, "showerror", lambda *a, **k: None)

    actions = {
        "copy_report": studio._copy_shot_report,
        "ocr": studio._do_ocr,
        "full_check": studio._do_full_check,
        "match_lang": studio._match_ocr_to_lang,
        "copy_ocr": studio._copy_ocr_text,
        "annotate": studio._do_annotate,
        "export_match": studio._export_match_csv,
        "export_lang_update": studio._export_lang_update_csv,
        "diff": studio._do_diff,
        "preview_hist": studio._preview_hist,
        "open_hist": studio._open_hist_selected,
        "open_hist_dir": studio._open_hist_dir,
        "copy_hist_path": studio._copy_hist_path,
        "copy_hist_text": studio._copy_hist_text,
        "export_hist_csv": studio._export_hist_csv,
        "push_feishu": studio._push_to_feishu,
        "batch_push": studio._batch_push_feishu,
        "clean_missing": studio._clean_missing,
        "restore_history": studio._restore_history,
        # 禁用态/无对象时本来就不该有动作
        "stop_audio": studio.stop_audio,
        "stop_video": studio.stop_video,
        "enlarge_ocr": studio._enlarge_ocr,
        "enlarge_lang": studio._enlarge_lang,
    }
    silent = []
    for name, action in actions.items():
        events = []

        def note(kind):
            return lambda *a, **k: events.append(kind)

        monkeypatch.setattr(studio.toast, "show", note("toast"))
        monkeypatch.setattr(studio, "status", note("status"))
        monkeypatch.setattr(studio, "_append", note("append"))
        while not studio.q.empty():
            studio.q.get()
        try:
            action()
            root.update()
        except TypeError:
            action(None)
            root.update()
        if not studio.q.empty():
            events.append("queue")
            while not studio.q.empty():
                studio.q.get()
        if not events and name not in SILENT_ALLOWED:
            silent.append(name)
    assert not silent, "这些动作在空状态下点了没反应：%r" % silent
    root.update()


def _no_speech_app(studio_app, monkeypatch, tmp_path):
    import numpy as np

    import lqa_studio as L

    app, root = studio_app
    monkeypatch.setattr(L, "decode_16k",
                        lambda path, cancel=None: np.zeros(16000 * 3, "float32"))
    fake = type("M", (), {"transcribe": staticmethod(lambda chunk, **kw: ([], None))})()
    monkeypatch.setattr(app, "_get_model", lambda name=None: fake)
    monkeypatch.setattr(L.history, "update_text", lambda *a, **k: None)
    media = tmp_path / "silent.wav"
    media.write_bytes(b"RIFF")
    shown = []
    monkeypatch.setattr(app.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    return app, root, media, shown


def test_transcribe_without_speech_writes_no_sidecar(studio_app, monkeypatch, tmp_path):
    """没识别出语音就不写 txt：写一份「(没识别出语音)」会让批量转写永远跳过他。"""
    import lqa_studio as L

    app, root, media, shown = _no_speech_app(studio_app, monkeypatch, tmp_path)

    result = app._transcribe(str(media), "log_t")

    messages = []
    while not app.q.empty():
        messages.append(app.q.get())
    assert result == L.TRANSCRIBE_NO_SPEECH, [m for m in messages if m[0] in ("log_t", "toast")][-3:]
    assert not media.with_suffix(".txt").exists(), "空结果不该落成 txt"
    toasts = [item[1] for item in messages if item[0] == "toast"]
    assert toasts and toasts[-1][1] == "warn", toasts
    assert toasts[-1][0] == L.t("(没识别出语音)"), toasts[-1]
    root.update()


def test_batch_counts_no_speech_separately_and_keeps_it_pending(
        studio_app, monkeypatch, tmp_path):
    """批量里「没识别出语音」单独报，并留在待办里（修好音频能续跑）。"""
    import numpy as np

    import lqa_studio as L

    app, root = studio_app
    good = tmp_path / "good.wav"
    silent = tmp_path / "silent.wav"
    good.write_bytes(b"RIFF")
    silent.write_bytes(b"RIFF")
    calls = []

    def fake_transcribe(path, sink, **kw):
        calls.append(path)
        if path.endswith("silent.wav"):
            return L.TRANSCRIBE_NO_SPEECH
        return str(tmp_path / "good.txt")

    monkeypatch.setattr(app, "_transcribe", fake_transcribe)
    monkeypatch.setattr(app, "_reset_transcript_output", lambda: True)
    monkeypatch.setattr(app, "_batch_summary", lambda *a, **k: None)
    app._trans_busy = True

    app._batch_transcribe_worker([str(good), str(silent)])

    toasts = []
    while not app.q.empty():
        item = app.q.get()
        if item[0] == "toast":
            toasts.append(item[1])
    assert toasts and toasts[-1][1] == "warn", toasts
    assert L.t("msg_batch_no_speech") % (1, 1) == toasts[-1][0], toasts[-1]
    assert [p for p in app._batch_pending] == [str(silent)], app._batch_pending
    root.update()


def test_watch_ocr_also_saves_the_text_file(studio_app, monkeypatch, tmp_path):
    """监听目录自动 OCR 要和手动 OCR 产出一样：落一份同名 txt。"""
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "watched.png"
    shot.write_bytes(b"png")
    monkeypatch.setattr(L, "run_hidden",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout="Play\nStart",
                                                        stderr=""))
    added = []
    monkeypatch.setattr(studio, "_hist_add", lambda kind, path, text="": added.append(
        (kind, path, text)))
    logs = []
    monkeypatch.setattr(studio.q, "put", lambda item: logs.append(item))

    studio._watch_ocr(str(shot))

    assert added and added[-1][2] == "Play\nStart"
    assert shot.with_suffix(".txt").read_text(encoding="utf-8").strip() == "Play\nStart"
    assert any("OCR 结果已存" in str(item) for item in logs), logs
    root.update()


def test_watch_ocr_failure_writes_no_text_file(studio_app, monkeypatch, tmp_path):
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "bad.png"
    shot.write_bytes(b"png")
    monkeypatch.setattr(L, "run_hidden",
                        lambda *a, **k: SimpleNamespace(returncode=1, stdout="",
                                                        stderr="boom"))
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)
    monkeypatch.setattr(L, "append_failure_log", lambda *a, **k: None)
    logs = []
    monkeypatch.setattr(studio.q, "put", lambda item: logs.append(item))

    studio._watch_ocr(str(shot))

    assert not shot.with_suffix(".txt").exists()
    assert any("OCR 失败" in str(item) for item in logs), logs
    root.update()


def test_push_single_shot_surfaces_reason_and_checks_column(studio_app, monkeypatch, tmp_path):
    """单张插图：列写错先拦；lark-cli 失败的原因要进 toast，而不是只写状态栏。"""
    import json as _json
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "a.png"
    shot.write_bytes(b"x")
    studio._gal_cur = str(shot)
    studio.st["feishu_token"] = "tok"
    studio.st["feishu_sheet"] = "sheet"
    studio.var_feishu_row.set("7")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    calls = []
    monkeypatch.setattr(L, "run_hidden", lambda cmd, **kw: (calls.append(cmd) or
                                                            SimpleNamespace(
                                                                stdout='{"ok": false}',
                                                                stderr="invalid token")))

    studio.st["feishu_col"] = "I; rm -rf"
    studio._push_to_feishu()
    assert calls == [], "列不合法时不该真去调 lark-cli"
    assert shown and shown[-1][1] == "err", shown
    assert shown[-1][0] == L.t("msg_bad_column") % "I; RM -RF", shown[-1]

    studio.st["feishu_col"] = "I"
    studio._push_to_feishu()
    assert calls, "合法列应该真的去插图"
    assert shown[-1][1] == "err" and "invalid token" in shown[-1][0], shown[-1]
    root.update()


def test_batch_summary_lists_failed_and_no_speech(studio_app, tmp_path, monkeypatch):
    """汇总文件里要写清这一批谁失败了、谁没识别出语音（toast 会消失，文件不会）。"""
    import lqa_studio as L

    studio, root = studio_app
    good = tmp_path / "good.wav"
    good.write_bytes(b"x")
    (tmp_path / "good.txt").write_text("第一段", encoding="utf-8")
    opened = Mock()
    monkeypatch.setattr(studio, "_open_any", opened)

    studio._batch_summary([str(good)], {str(good): str(tmp_path / "good.txt")},
                          ["bad.wav"], ["quiet.wav"])

    summaries = list(tmp_path.glob("batch_summary_*.txt"))
    assert len(summaries) == 1, summaries
    body = summaries[0].read_text(encoding="utf-8")
    assert L.t("msg_summary_counts") % (1, 1, 1) in body, body
    assert "bad.wav" in body and "quiet.wav" in body
    assert "第一段" in body
    opened.assert_called_once_with(str(summaries[0]))
    root.update()


def test_batch_summary_written_even_when_all_failed(studio_app, tmp_path, monkeypatch):
    """全军覆没也要留一份汇总，写清失败名单（以前什么都没有）。"""
    import lqa_studio as L

    studio, root = studio_app
    media = tmp_path / "a.wav"
    media.write_bytes(b"x")
    monkeypatch.setattr(studio, "_open_any", Mock())

    studio._batch_summary([str(media)], {}, ["a.wav"], [])

    summaries = list(tmp_path.glob("batch_summary_*.txt"))
    assert len(summaries) == 1, summaries
    body = summaries[0].read_text(encoding="utf-8")
    assert L.t("msg_summary_counts") % (0, 1, 0) in body, body
    assert "a.wav" in body
    root.update()


def test_quote_verdict_label_follows_ui_language():
    """语录体检日志里的四档判定以前写死中文；数据（CSV/结果）仍存中文不动。"""
    import lqa_studio as L
    from i18n import set_lang

    original = L.get_lang() if hasattr(L, "get_lang") else None
    try:
        set_lang("en")
        assert L.quote_verdict_label("一致") == "match"
        assert L.quote_verdict_label("无匹配") == "no match"
        set_lang("ja")
        assert L.quote_verdict_label("存疑") == "疑わしい"
        set_lang("zh")
        assert L.quote_verdict_label("部分") == "部分"
        # 未知值按「存疑」显示，不能露出空串
        assert L.quote_verdict_label("???") in ("存疑", "doubtful")
    finally:
        set_lang("zh")


def test_scan_and_annotate_reports_use_ui_language(studio_app, monkeypatch, tmp_path):
    """扫描/圈注报告里的「可疑」以前是写死中文，英文界面下也露中文。"""
    from types import SimpleNamespace

    import annotate
    import lqa_studio as L
    import terminology as term_mod
    from i18n import set_lang
    from PIL import Image

    studio, root = studio_app
    shot = tmp_path / "scan.png"
    Image.new("RGB", (40, 30), (5, 5, 5)).save(shot)
    monkeypatch.setattr(annotate, "annotate_suspicious",
                        lambda img, path, terms: (img, 1, [("Play", [("Start", "开始")])]))
    monkeypatch.setattr(term_mod, "load_terms", lambda: {"开始": "Start"})
    monkeypatch.setattr(studio, "_load_gallery", lambda: None)
    monkeypatch.setattr(studio, "_show_gal", lambda p: None)
    try:
        set_lang("en")
        studio._annotate_worker(str(shot))
        lines = []
        while not studio.q.empty():
            item = studio.q.get()
            if item[0] == "ocr":
                # ocr 载荷是 (图路径, 正文)：只取正文，别把路径也拼进断言文本
                lines.append(item[1][1] if isinstance(item[1], tuple) else item[1])
        body = "\n".join(lines)
        assert "Suspect" in body, body
        assert "可疑" not in body, body
    finally:
        set_lang("zh")
    root.update()


def test_rebuild_keeps_current_screenshot_and_history_filters(studio_app, monkeypatch, tmp_path):
    """换主题/语言只是换外观：正在看的那张截图、历史页筛了什么都要留着。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    studio._thumb_cache = {}
    for name, shade in (("newest.png", 10), ("older.png", 30), ("middle.png", 20)):
        Image.new("RGB", (40, 30), (shade, shade, shade)).save(tmp_path / name)
        import os
        os.utime(tmp_path / name, (1_700_000_000 + shade, 1_700_000_000 + shade))
    studio._load_gallery()
    older = str(tmp_path / "older.png")
    studio._show_gal(older)
    assert studio._gal_cur == older

    studio.select("history")
    studio.var_hist.set("damage")
    studio.var_hist_from.set("2026-12-01")
    studio.cb_hist_kind.set(L.t("nav_audio"))
    searches = []
    monkeypatch.setattr(studio, "_do_history_search", lambda: searches.append(
        (studio.var_hist.get(), studio.cb_hist_kind.get())))

    studio.select("shot")
    studio._rebuild_ui()
    studio.select("shot")
    studio._schedule_gallery()      # 懒加载：重建后由它载入画廊并选回原来那张
    root.update()

    assert studio._gal_cur == older, "重建后选中的截图被换掉了"
    studio.select("history")
    root.update()
    assert studio.var_hist.get() == "damage"
    assert studio.var_hist_from.get() == "2026-12-01"
    assert studio.cb_hist_kind.get() == L.t("nav_audio")
    assert searches, "恢复筛选后应该重跑一次历史检索"
    root.update()


def test_quick_controls_persist_without_closing_the_app(studio_app, monkeypatch):
    """截图格式/OCR 语言/高亮时长这些「改一下就希望留着」的控件要自己落盘。

    以前只写进内存、关窗才落盘：被任务管理器关掉或崩一次就都回去了。
    """
    import lqa_studio as L

    studio, root = studio_app
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda st: saved.append(dict(st)) or True)
    monkeypatch.setattr(studio.root, "after", lambda ms, fn=None, *a: ("job", fn))
    monkeypatch.setattr(studio.root, "after_cancel", lambda job: None)

    studio.cb_shot_fmt.set("JPG")
    studio.cb_shot_fmt.event_generate("<<ComboboxSelected>>")
    studio.cb_ocr_lang.set("jpn")
    studio.cb_ocr_lang.event_generate("<<ComboboxSelected>>")
    studio.sw_hl._toggle()             # 真点一下：命令回调才会跑
    root.update()

    assert studio.st["shot_format"] == "jpg"
    assert studio.st["ocr_lang"] == "jpn"
    assert studio.st["click_highlight"] is True
    assert studio._save_soon_job is not None, "改动应该排队等一次合并保存"

    studio._flush_save_soon()          # 400ms 后真正落盘
    assert saved, "没有真的写设置文件"
    assert saved[-1]["shot_format"] == "jpg"
    assert saved[-1]["ocr_lang"] == "jpn"
    assert saved[-1]["click_highlight"] is True
    assert studio._save_soon_job is None
    root.update()


def test_langdb_label_warns_about_a_toy_library(studio_app, monkeypatch, tmp_path):
    """语言包指向几行的小库/临时目录时，路径那一行要直接说清「可能选错了」。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    tiny = tmp_path / "lp.db"
    con = sqlite3.connect(str(tiny))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [("1", "k", "中", "Museum")] * 3)
    con.commit()
    con.close()
    monkeypatch.setattr(L.utils_mod.tempfile, "gettempdir", lambda: str(tmp_path))
    studio.st["langpack_db"] = str(tiny)

    studio._refresh_langdb_labels()
    root.update()
    text = studio.lb_langdb.cget("text")
    assert "lp.db" in text and L.t("msg_langdb_temp") in text, text
    assert studio.lb_langdb.cget("fg") == L.T.amber

    # 正常大库：只写条数，不报怨
    big = tmp_path / "lp_big.db"
    con = sqlite3.connect(str(big))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("i%d" % i, "k", "中", "en") for i in range(200)])
    con.commit()
    con.close()
    studio.st["langpack_db"] = str(big)
    monkeypatch.setattr(L.utils_mod.tempfile, "gettempdir", lambda: str(tmp_path / "none"))
    studio._refresh_langdb_labels()
    root.update()
    assert L.t("msg_langdb_rows") % 200 in studio.lb_langdb.cget("text")
    assert studio.lb_langdb.cget("fg") == L.T.text
    root.update()


def test_startup_warns_once_when_langpack_looks_wrong(studio_app, monkeypatch, tmp_path):
    """启动就体检语言包：临时目录/几行的库直接提示，别等用户「搜不到台词」。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    tiny = tmp_path / "lp.db"
    con = sqlite3.connect(str(tiny))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [("1", "k", "中", "Museum")] * 3)
    con.commit()
    con.close()
    monkeypatch.setattr(L.utils_mod.tempfile, "gettempdir", lambda: str(tmp_path))
    studio.st["langpack_db"] = str(tiny)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    statuses = []
    monkeypatch.setattr(studio, "status", lambda text: statuses.append(text))

    studio._warn_langpack_health()

    assert shown and shown[-1][1] == "warn", shown
    assert L.t("msg_langdb_temp") in shown[-1][0], shown[-1]
    assert statuses and statuses[-1] == shown[-1][0]

    # 健康的库不该打扰
    shown.clear()
    big = tmp_path / "lp_big.db"
    con = sqlite3.connect(str(big))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("i%d" % i, "k", "中", "en") for i in range(200)])
    con.commit()
    con.close()
    studio.st["langpack_db"] = str(big)
    monkeypatch.setattr(L.utils_mod.tempfile, "gettempdir", lambda: str(tmp_path / "none"))
    studio._warn_langpack_health()
    assert shown == [], shown
    root.update()


def test_switching_output_folder_reloads_gallery_and_says_where_old_files_are(
        studio_app, monkeypatch, tmp_path):
    """换输出目录后，画廊要按新目录重载、旧选中被清掉；提示里说清旧文件还在原处。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    old_root = tmp_path / "old_root"
    new_root = tmp_path / "new_root"
    (old_root / "screenshots").mkdir(parents=True)
    Image.new("RGB", (30, 20), (10, 10, 10)).save(old_root / "screenshots" / "old.png")
    studio.st["out_root"] = str(old_root)
    studio._dirs()
    studio._gal_cur = str(old_root / "screenshots" / "old.png")
    loads = []
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: loads.append(self.out_shot))
    monkeypatch.setattr(L.filedialog, "askdirectory", lambda **k: str(new_root))
    monkeypatch.setattr(studio, "_update_root_size", lambda: None)
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.select("shot")
    studio.pick_root()
    root.update()

    assert studio.out_shot == str(new_root / "screenshots")
    assert loads == [str(new_root / "screenshots")], loads
    assert studio._gal_cur is None, "旧目录的选中项该清掉"
    assert shown and shown[-1][1] == "ok"
    assert L.t("msg_out_dir_old") % utils.shorten(str(old_root), 40) in shown[-1][0], shown[-1]
    root.update()



def test_format_check_failure_is_announced(studio_app, monkeypatch, tmp_path):
    """格式检查失败也要弹提示：以前只写进日志框，用户以为「跑了但什么都没发现」。"""
    import lqa_studio as L

    studio, root = studio_app
    studio._items = []
    monkeypatch.setattr(studio.q, "put", lambda item: studio._items.append(item))

    studio._ph_worker(str(tmp_path / "missing_langpack.db"))

    toasts = [item[1] for item in studio._items if item[0] == "toast"]
    assert toasts and toasts[-1][1] == "err", studio._items[:4]
    assert L.t("msg_ph_fail").split("%")[0] in toasts[-1][0]
    root.update()


def test_shot_report_includes_module_name(studio_app, monkeypatch, tmp_path):
    """报告里带上模块名：bug 单的「模块」一栏直接抄，不用再回去看图。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "shot.png"
    Image.new("RGB", (30, 20), (1, 1, 1)).save(shot)
    studio._gal_cur = str(shot)
    studio.st["shot_module"] = "界面对话框"
    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: (copied.append(text) or True))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._copy_shot_report()

    assert copied, "没有复制内容"
    body = copied[-1]
    assert L.t("rep_module") % "界面对话框" in body, body
    assert body.index(L.t("rep_module") % "界面对话框") < body.index(L.t("rep_ocr")), \
        "模块名该在 OCR 段落之前"

    # 没填模块就不多一行空标签
    copied.clear()
    studio.st["shot_module"] = ""
    studio._copy_shot_report()
    assert L.t("rep_module").split("%")[0] not in copied[-1], copied[-1]
    root.update()


def test_history_quick_date_presets(studio_app, monkeypatch):
    """「今天 / 昨天 / 近 7 天」快捷日期：选完把两个日期框填好并重跑检索。"""
    from datetime import date, timedelta

    import lqa_studio as L

    studio, root = studio_app
    searches = []
    monkeypatch.setattr(studio, "_do_history_search", lambda: searches.append(1))

    today = date.today()
    studio.cb_hist_quick.set(L.t("hist_quick_today"))
    studio._on_hist_quick()
    assert studio.var_hist_from.get() == today.strftime("%Y-%m-%d")
    assert studio.var_hist_to.get() == today.strftime("%Y-%m-%d")
    assert studio.cb_hist_quick.current() == 0, "选完该回到「快捷日期」"
    assert len(searches) == 1

    studio.cb_hist_quick.set(L.t("hist_quick_yesterday"))
    studio._on_hist_quick()
    yesterday = (today - timedelta(days=1)).strftime("%Y-%m-%d")
    assert studio.var_hist_from.get() == yesterday == studio.var_hist_to.get()

    studio.cb_hist_quick.set(L.t("hist_quick_week"))
    studio._on_hist_quick()
    assert studio.var_hist_from.get() == (today - timedelta(days=6)).strftime("%Y-%m-%d")
    assert studio.var_hist_to.get() == today.strftime("%Y-%m-%d")
    assert len(searches) == 3

    # 只选「快捷日期」本身不动筛选
    studio.cb_hist_quick.current(0)
    studio._on_hist_quick()
    assert len(searches) == 3
    root.update()


def test_hist_quick_range_helper():
    from datetime import date

    import lqa_studio as L

    d = date(2026, 12, 10)
    assert L.Studio._hist_quick_range(L.t("hist_quick_today"), d) == (d, d)
    assert L.Studio._hist_quick_range(L.t("hist_quick_yesterday"), d) == \
        (date(2026, 12, 9), date(2026, 12, 9))
    assert L.Studio._hist_quick_range(L.t("hist_quick_week"), d) == \
        (date(2026, 12, 4), d)
    assert L.Studio._hist_quick_range("bogus", d) is None


def test_custom_txt_dir_is_used_for_marker_open_and_history(studio_app, monkeypatch, tmp_path):
    """设了「转写输出目录」后：已转写标记、打开 txt、历史转写下拉都要认那个目录。"""
    import wave

    import lqa_studio as L

    studio, root = studio_app
    media_dir = tmp_path / "audio"
    txt_dir = tmp_path / "txt_out"
    media_dir.mkdir()
    txt_dir.mkdir()
    wav = media_dir / "line_a.wav"
    with wave.open(str(wav), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(48000)
        fh.writeframes(b"\x00\x00" * 480)
    (txt_dir / "line_a.txt").write_text("第一句", encoding="utf-8")
    studio.out_audio = str(media_dir)
    studio.st["txt_out_dir"] = str(txt_dir)
    monkeypatch.setattr(studio.var_audio_q, "get", lambda: "")

    studio._load_audio_list()
    labels = [studio.audio_list.get(i) for i in range(studio.audio_list.size())]
    assert labels and "✓已转写" in labels[0], labels

    studio._load_hist_txt_list()
    assert studio._hist_txt_paths == [str(txt_dir / "line_a.txt")], studio._hist_txt_paths

    studio._cur_media = str(wav)
    studio._txt_edit_target = None
    studio._last_txt = None
    studio.var_path.set(str(wav))
    assert studio._current_txt() == str(txt_dir / "line_a.txt")
    root.update()


def test_push_single_shot_advances_row_after_success(studio_app, monkeypatch, tmp_path):
    """插好一张就把行号 +1：填 buglist 时一行一行往下填，不用每次手改。"""
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "a.png"
    shot.write_bytes(b"x")
    studio._gal_cur = str(shot)
    studio.st["feishu_token"] = "tok"
    studio.st["feishu_sheet"] = "sheet"
    studio.st["feishu_col"] = "I"
    studio.var_feishu_row.set("7")
    monkeypatch.setattr(L, "run_hidden",
                        lambda cmd, **kw: SimpleNamespace(stdout='{"ok": true}', stderr=""))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._push_to_feishu()

    assert studio.var_feishu_row.get() == "8", studio.var_feishu_row.get()
    assert shown and shown[-1][1] == "ok"

    # 失败时不改行号：否则用户会以为那张已经插进去了
    monkeypatch.setattr(L, "run_hidden",
                        lambda cmd, **kw: SimpleNamespace(stdout='{"ok": false}',
                                                          stderr="invalid token"))
    studio._push_to_feishu()
    assert studio.var_feishu_row.get() == "8"
    assert shown[-1][1] == "err"
    root.update()


def test_annotation_session_follows_the_selected_shot(studio_app, monkeypatch, tmp_path):
    """标注模式下换一张图再画框：框要落在新图上，不能画到上一张。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.out_shot = str(tmp_path)
    studio._thumb_cache = {}
    first = tmp_path / "shot_a.png"
    second = tmp_path / "shot_b.png"
    Image.new("RGB", (200, 150), (10, 10, 10)).save(first)
    Image.new("RGB", (200, 150), (20, 20, 20)).save(second)
    studio._gal_cur = str(first)
    studio._gal_scale = (1, 1)
    studio._gal_origin = (0, 0)
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    studio._annotate_mode = False
    studio._toggle_annotate_mode()
    studio._add_annot_box([10, 60], [10, 50])
    a_out = tmp_path / "shot_a_annotated.png"
    assert a_out.exists()
    red = (235, 72, 72)

    def rows(path):
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            return sum(1 for y in range(h) if any(im.getpixel((x, y)) == red for x in range(w)))

    a_rows = rows(a_out)

    studio._show_gal(str(second))
    root.update()
    studio._add_annot_box([20, 90], [20, 80])
    root.update()

    b_out = tmp_path / "shot_b_annotated.png"
    assert b_out.exists(), "换到 B 之后画的框没落到 B 上"
    assert studio._gal_cur == str(b_out)
    assert a_out.exists(), "A 的标注图不该被删"
    assert rows(a_out) == a_rows, "A 的图被后画的框改动了"
    assert rows(b_out) > 0, "B 上的框没画出来"
    root.update()


def test_batch_skip_honours_custom_txt_dir(studio_app, monkeypatch, tmp_path):
    """设了「转写输出目录」后，批量转写要按那个目录判断「已转写过」。"""
    import lqa_studio as L

    studio, root = studio_app
    media_dir = tmp_path / "audio"
    txt_dir = tmp_path / "txt_out"
    media_dir.mkdir()
    txt_dir.mkdir()
    clip = media_dir / "line_a.wav"
    clip.write_bytes(b"RIFF")
    (txt_dir / "line_a.txt").write_text("[  0.00-  1.00] hello", encoding="utf-8")
    studio.st["txt_out_dir"] = str(txt_dir)
    ran = []
    monkeypatch.setattr(studio, "_transcribe", lambda path, sink, **kw: ran.append(path))
    monkeypatch.setattr(studio, "_reset_transcript_output", lambda: True)
    monkeypatch.setattr(studio, "_batch_summary", lambda *a, **k: None)
    studio._trans_busy = True

    studio._batch_transcribe_worker([str(clip)])

    assert ran == [], "已经有转写稿的文件不该重跑"
    logs = []
    while not studio.q.empty():
        item = studio.q.get()
        if item[0] == "log_t":
            logs.append(item[1])
    assert any("跳过" in line for line in logs), logs
    root.update()


def test_deleting_a_recording_also_removes_custom_txt(studio_app, monkeypatch, tmp_path):
    """删录音时，「转写输出目录」里的同稿也要一起删（默认布局是这样，换目录后不该变）。"""
    import index
    import lqa_studio as L

    studio, root = studio_app
    media_dir = tmp_path / "audio"
    txt_dir = tmp_path / "txt_out"
    media_dir.mkdir()
    txt_dir.mkdir()
    wav = media_dir / "line_a.wav"
    wav.write_bytes(b"RIFF")
    txt = txt_dir / "line_a.txt"
    txt.write_text("[  0.00-  1.00] hello", encoding="utf-8")
    studio.out_audio = str(media_dir)
    studio.st["txt_out_dir"] = str(txt_dir)
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    deleted_index = []
    monkeypatch.setattr(index, "delete_by_path", lambda p, **k: deleted_index.append(p))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._del_audio(str(wav))

    assert not wav.exists()
    assert not txt.exists(), "自定义目录里的转写稿没被删"
    assert any(str(txt) == p for p in deleted_index), deleted_index
    assert shown and shown[-1][1] == "ok"
    root.update()


def test_watch_folder_accepts_videos(studio_app, monkeypatch, tmp_path):
    """监听目录丢进 mp4 也要自动转写：转写链路本来就是 ffmpeg 解码。"""
    import lqa_studio as L

    studio, root = studio_app
    started = []
    monkeypatch.setattr(studio, "_watch_transcribe", lambda path: started.append(("audio", path)))
    monkeypatch.setattr(studio, "_watch_ocr", lambda path: started.append(("ocr", path)))
    monkeypatch.setattr(studio.q, "put", lambda item: None)

    studio._on_watch_file(str(tmp_path / "clip.mp4"))
    studio._on_watch_file(str(tmp_path / "clip.MOV"))
    studio._on_watch_file(str(tmp_path / "line.wav"))
    studio._on_watch_file(str(tmp_path / "shot.png"))
    studio._on_watch_file(str(tmp_path / "notes.txt"))

    kinds = [kind for kind, _ in started]
    assert kinds == ["audio", "audio", "audio", "ocr"], kinds
    assert not any(path.endswith("notes.txt") for _kind, path in started)
    root.update()


def test_shot_save_recreates_a_deleted_output_folder(studio_app, monkeypatch, tmp_path):
    """运行中把输出目录删掉：下一次截图应该把目录建回来，而不是一直报错。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    shots = tmp_path / "captures" / "screenshots"
    shots.mkdir(parents=True)
    studio.out_shot = str(shots)
    monkeypatch.setattr(L, "foreground_window_title", lambda: "")
    monkeypatch.setattr(studio, "_installed", None, raising=False)

    shots.rmdir()
    assert not shots.exists()
    path = studio._save_shot(Image.new("RGB", (20, 10), (5, 5, 5)))

    assert path and shots.is_dir() and os.path.exists(path), path
    root.update()


def test_ensure_out_folder_reports_unusable_folder(studio_app, monkeypatch, tmp_path):
    import lqa_studio as L

    studio, root = studio_app
    blocker = tmp_path / "not_a_dir.txt"
    blocker.write_text("x", encoding="utf-8")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    assert studio._ensure_out_folder(str(blocker)) is False
    assert shown and shown[-1][1] == "err"
    assert str(blocker)[:10] in shown[-1][0] or "not_a_dir" in shown[-1][0]
    root.update()


def _busy_audio(studio, wav, tmp_path):
    """把「这段正在录」的状态摆好：cap.capturing=True 且 cap_path 指向该文件。"""
    from types import SimpleNamespace

    studio.cap = SimpleNamespace(capturing=True)
    studio.cap_path = str(wav)
    studio._audio_paths = [str(wav)]
    studio.audio_list = SimpleNamespace(
        curselection=lambda: (0,),
        delete=lambda *a: None, insert=lambda *a: None, size=lambda: 1, get=lambda i: "")


def test_retranscribe_refuses_the_clip_being_recorded(studio_app, monkeypatch, tmp_path):
    """正在录的那段不能转写：WAV 头还在追写，转写只会读到半截。"""
    import lqa_studio as L

    studio, root = studio_app
    wav = tmp_path / "recording.wav"
    wav.write_bytes(b"RIFF")
    _busy_audio(studio, wav, tmp_path)
    started = []
    monkeypatch.setattr(studio, "_transcribe", lambda *a, **k: started.append(a))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._retranscribe_selected()

    assert started == [], "还在录的段不该被转写"
    assert shown and shown[-1] == (L.t("msg_audio_recording_busy"), "warn")
    root.update()


def test_delete_refuses_the_clip_being_recorded(studio_app, monkeypatch, tmp_path):
    """正在录的那段不能删：文件还被采集线程占着，删只会报系统错误。"""
    import lqa_studio as L

    studio, root = studio_app
    wav = tmp_path / "recording.wav"
    wav.write_bytes(b"RIFF")
    _busy_audio(studio, wav, tmp_path)
    removed = []
    monkeypatch.setattr(L.os, "remove", lambda path: removed.append(path))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._del_audio(str(wav))

    assert removed == [] and wav.exists()
    assert shown and shown[-1] == (L.t("msg_audio_recording_busy"), "warn")
    root.update()


def test_deleting_a_screenshot_asks_first_and_removes_derived(studio_app, monkeypatch, tmp_path):
    """右键「删除文件」要确认（不可恢复），并把 OCR 文本/标注图等同名产物一起删。"""
    import index
    import lqa_studio as L
    from PIL import Image

    studio, root = studio_app
    shot = tmp_path / "shot.png"
    Image.new("RGB", (30, 20), (3, 3, 3)).save(shot)
    (tmp_path / "shot.txt").write_text("ocr", encoding="utf-8")
    Image.new("RGB", (30, 20), (9, 9, 9)).save(tmp_path / "shot_annotated.png")
    others = [tmp_path / "keep.png"]
    Image.new("RGB", (30, 20), (7, 7, 7)).save(others[0])
    studio.out_shot = str(tmp_path)
    studio._thumb_cache = {}
    monkeypatch.setattr(L.Studio, "_load_gallery", lambda self: None)
    asked = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    deleted_index = []
    monkeypatch.setattr(index, "delete_by_path", lambda p, **k: deleted_index.append(p))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._del_gal(str(shot))
    assert asked, "删除截图前应该先确认"
    assert shot.exists() and (tmp_path / "shot.txt").exists(), "取消时不该删任何文件"

    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    studio._del_gal(str(shot))

    assert not shot.exists() and not (tmp_path / "shot.txt").exists()
    assert not (tmp_path / "shot_annotated.png").exists()
    assert others[0].exists(), "别的截图不能受牵连"
    assert str(shot) in deleted_index and str(tmp_path / "shot.txt") in deleted_index
    assert shown and shown[-1][1] == "ok" and "3" in shown[-1][0], shown[-1]
    root.update()


def test_clearing_local_terms_asks_first(studio_app, monkeypatch):
    """清空本地术语是不可恢复的：先确认并说清只动本地覆盖。"""
    import lqa_studio as L
    import terminology

    studio, root = studio_app
    monkeypatch.setattr(terminology, "load_local_terms", lambda: {"开始": "Start", "结束": "End"})
    cleared = []
    monkeypatch.setattr(terminology, "clear_local_terms", lambda: cleared.append(1) or True)
    asked = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._clear_local_terms()
    assert asked and asked[-1][1] == L.t("msg_clear_local_terms") % 2, asked
    assert cleared == [], "取消时不该清空"

    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(studio, "_refresh_local_terms", lambda: None)
    studio._clear_local_terms()
    assert cleared == [1]
    assert shown and shown[-1][1] == "ok"

    # 本来就没有本地术语：只提示，不弹确认
    monkeypatch.setattr(terminology, "load_local_terms", lambda: {})
    asked.clear()
    studio._clear_local_terms()
    assert asked == [] and shown[-1][1] == "warn"
    root.update()


def test_lang_total_shows_only_for_the_current_query(studio_app, monkeypatch):
    """语言包命中总数在后台数：结果晚到时，只有「当前这次查询」的总数能写进状态行。"""
    import lqa_studio as L

    studio, root = studio_app
    db = "C:/fake/lp.db"
    key = (db, ("damage",), "all", False)
    studio._lang_ok_key = key
    studio._lang_rows = [("k1", "v1")] * 200

    studio._apply_lang_total(key, 24600)
    assert studio.lb_lang_info.cget("text") == L.t("msg_lang_total") % (24600, 200)

    # 连点搜索：旧查询的总数晚到，不能改写当前状态行
    before = studio.lb_lang_info.cget("text")
    studio._apply_lang_total((db, ("heal",), "all", False), 7)
    assert studio.lb_lang_info.cget("text") == before

    # 后台线程把总数塞进队列
    monkeypatch.setattr(L, "langpack_count", lambda d, w, c, only_empty=False: 24600)
    import queue as _q
    studio.q = _q.Queue()
    studio._start_lang_total(key)
    kind, payload = studio.q.get(timeout=5)
    assert kind == "lang_total" and payload == (key, 24600)
    root.update()


def test_lang_total_survives_load_more_and_new_search(studio_app, monkeypatch):
    """总数报出来以后，「加载更多」不能把它退回成「N 条匹配」；换查询要清掉旧总数。"""
    import lqa_studio as L

    studio, root = studio_app
    db = "C:/fake/lp.db"
    key = (db, ("damage",), "all", False)
    studio._lang_ok_key = key
    studio._lang_rows = [("k", "v")] * 200
    studio._lang_info()
    assert "已加载" in studio.lb_lang_info.cget("text") or "loaded" in studio.lb_lang_info.cget("text")
    assert L.t("msg_lang_total") not in studio.lb_lang_info.cget("text")

    studio._apply_lang_total(key, 24600)
    assert studio.lb_lang_info.cget("text") == L.t("msg_lang_total") % (24600, 200)

    # 加载更多（200 → 400 行）：总数还在
    studio._lang_rows = [("k", "v")] * 400
    studio._lang_info()
    assert studio.lb_lang_info.cget("text") == L.t("msg_lang_total") % (24600, 400)

    # 结果区归零（换库/查询失败）：旧总数不能留
    studio._lang_reset_results("x")
    assert getattr(studio, "_lang_total", None) is None

    # 换查询后先报「加载了多少」，不会被上一次的总数污染
    studio._lang_rows = [("k", "v")] * 3
    studio._lang_info()
    assert "24600" not in studio.lb_lang_info.cget("text")
    root.update()


def test_lang_only_missing_filter(studio_app, tmp_path):
    """「只看缺译」只留 en 为空的条目（含只有空格的），开关一变就重搜。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("k1", "K1", "受损 1", "Damaged 1"),
        ("k2", "K2", "受损 2", ""),
        ("k3", "K3", "受损 3", "   "),
        ("k4", "K4", "受损 4", "Other"),
    ])
    con.commit()
    con.close()

    assert [r[0] for r in L.langpack_page(db, ["受损"], "zh")] == ["k1", "k2", "k3", "k4"]
    missing = L.langpack_page(db, ["受损"], "zh", only_empty=True)
    assert [r[0] for r in missing] == ["k2", "k3"]
    assert L.langpack_count(db, ["受损"], "zh", only_empty=True) == 2

    studio.st["langpack_db"] = db
    studio.var_lang.set("受损")
    studio.sw_lang_empty.set(True)
    studio._do_lang_search()
    assert [r[0] for r in studio._lang_rows] == ["k2", "k3"]
    assert studio._lang_only is True
    assert studio._lang_ok_key == (db, ("受损",), "all", True)   # 列没选就查全列

    studio.sw_lang_empty.set(False)
    studio._on_lang_empty_toggle(False)          # 关掉即重搜
    assert [r[0] for r in studio._lang_rows] == ["k1", "k2", "k3", "k4"]
    assert studio._lang_only is False
    root.update()


def test_lang_export_filename_shows_keyword_and_missing_filter(
        studio_app, tmp_path, monkeypatch):
    """导出文件名要能区分「查的哪个词」「是不是只看缺译」，否则同目录两份分不清。"""
    import sqlite3

    studio, root = studio_app
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("k1", "K1", "受损 1", "Damaged 1"),
        ("k2", "K2", "受损 2", ""),
    ])
    con.commit()
    con.close()

    studio.st["langpack_db"] = db
    studio.out_root = str(tmp_path)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    studio.var_lang.set("受损")
    studio._do_lang_search()
    studio._export_lang_csv()
    full, = tmp_path.glob("lang_search_*.csv")
    assert "受损" in full.name and "missing" not in full.name, full.name

    studio.sw_lang_empty.set(True)
    studio._on_lang_empty_toggle(True)
    studio._export_lang_csv()
    names = sorted(p.name for p in tmp_path.glob("lang_search_*.csv"))
    assert len(names) == 2, names
    missing = [n for n in names if n.endswith(".csv") and "missing" in n]
    assert missing and "受损" in missing[0], names
    root.update()


def test_gui_ignores_but_reports_unknown_startup_flags():
    """开界面这条路遇到不认识的开关要报出来（拼错的 --lang-seach 不能静默进界面）。"""
    import lqa_studio as L

    assert L.gui_unknown_flags(["lqa_studio.py"]) == []
    assert L.gui_unknown_flags(["lqa_studio.py", "--lite", "--shot-once"]) == []
    assert L.gui_unknown_flags(["lqa_studio.py", "--smoke-video"]) == []
    assert L.gui_unknown_flags(["lqa_studio.py", "--lang-seach", "受损"]) == ["--lang-seach"]
    # 只抓开关形式；裸词（比如误带上的文件名）不算参数错误
    assert L.gui_unknown_flags(["lqa_studio.py", "notes.txt"]) == []


def test_watch_ocr_reports_result_as_toast(studio_app, monkeypatch):
    """监听目录处理完一张图，要在任何页面都能看到结果（不只写进日志框）。"""
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.q = __import__("queue").Queue()
    monkeypatch.setattr(studio, "_ocr_claim", lambda path: True)
    monkeypatch.setattr(studio, "_ocr_release", lambda path: None)
    monkeypatch.setattr(studio, "_ocr_guard", lambda: __import__("contextlib").nullcontext())
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)
    monkeypatch.setattr(L, "run_hidden",
                        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="受损\n背包\n", stderr=""))

    studio._watch_ocr("C:/shots/bag.png")
    messages = []
    while not studio.q.empty():
        kind, payload = studio.q.get_nowait()
        if kind == "toast":
            messages.append(payload)
    assert (L.t("msg_watch_ocr_done") % ("bag.png", 4), "ok") in messages, messages

    monkeypatch.setattr(L, "run_hidden",
                        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="  \n", stderr=""))
    studio._watch_ocr("C:/shots/empty.png")
    messages = []
    while not studio.q.empty():
        kind, payload = studio.q.get_nowait()
        if kind == "toast":
            messages.append(payload)
    assert (L.t("msg_watch_ocr_empty") % "empty.png", "warn") in messages, messages
    root.update()


def test_watch_transcribe_reports_result_as_toast(studio_app, monkeypatch):
    import queue as _q

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio._watch_q = _q.Queue()
    studio._watch_lock = __import__("threading").Lock()
    studio._watch_worker = None
    studio._watch_q.put("C:/audio/a.wav")
    studio._watch_q.put("C:/audio/b.wav")
    results = iter(["C:/audio/a.txt", False])
    monkeypatch.setattr(studio, "_transcribe", lambda *a, **k: next(results))

    studio._watch_worker_loop()
    messages = []
    while not studio.q.empty():
        kind, payload = studio.q.get_nowait()
        if kind == "toast":
            messages.append(payload)
    assert (L.t("msg_watch_trans_done") % "a.wav", "ok") in messages, messages
    assert (L.t("msg_watch_trans_fail") % ("b.wav", ""), "err") in messages, messages
    root.update()


def test_annotate_mask_fills_box_in_saved_image(studio_app, tmp_path, monkeypatch):
    """遮挡模式拖出的框要整块涂黑（发出去时客户名/ID 不能露出来），画框仍是红框。"""
    import annotate
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    studio.is_lite = False
    src = tmp_path / "shot.png"
    Image.new("RGB", (120, 80), "white").save(src)

    studio._gal_cur = str(src)
    studio._annotate_mode = True
    studio._ann_src = str(src)
    studio._ann_boxes = []
    studio._ann_out = ""
    studio._ann_created = False
    monkeypatch.setattr(studio, "_load_gallery", lambda: None)
    monkeypatch.setattr(studio, "_show_gal", lambda path: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    # 画框模式：描红框，中间不填
    studio._ann_mask_mode = False
    studio._add_annot_box((10, 40), (10, 30))      # (x0,x1) / (y0,y1)，原图坐标
    assert studio._ann_boxes[-1][4] == "box"

    # 遮挡模式：整块涂黑
    studio._toggle_ann_mask()
    assert studio._ann_mask_mode is True
    studio._add_annot_box((60, 110), (40, 70))
    assert studio._ann_boxes[-1][4] == "mask"

    out = Image.open(studio._ann_out).convert("RGB")
    assert out.getpixel((85, 55)) == (14, 14, 16), "遮挡区域没有涂黑"
    assert out.getpixel((20, 20)) != (235, 72, 72), "框内不该被填满"
    assert any(out.getpixel((x, 10)) == (235, 72, 72) for x in range(10, 41)), "画框的红线不见了"
    root.update()


def test_annotate_mask_requires_annotate_mode(studio_app, monkeypatch):
    import lqa_studio as L

    studio, root = studio_app
    studio._annotate_mode = False
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._toggle_ann_mask()
    assert studio._ann_mask_mode is False
    assert shown == [(L.t("msg_annotate_first"), "warn")]
    root.update()


def test_annotate_detail_lines_reach_the_ocr_box(studio_app, tmp_path, monkeypatch):
    """判读圈注跑完要把明细行写进结果框：以前队列塞的是裸字符串，界面侧拆包直接崩。"""
    import types

    from PIL import Image

    import lqa_studio as L
    import terminology

    studio, root = studio_app
    studio.is_lite = False
    studio.q = __import__("queue").Queue()
    src = tmp_path / "shot.png"
    Image.new("RGB", (60, 40), "white").save(src)
    studio._gal_cur = str(src)

    monkeypatch.setattr(terminology, "load_terms", lambda: {"damage": "受损"})
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)
    monkeypatch.setattr(studio, "_load_gallery", lambda: None)
    monkeypatch.setattr(studio, "_show_gal", lambda path: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)
    monkeypatch.setattr(studio, "_finish_job", lambda key: None)
    import annotate
    details = [("Line %02d" % i, [("damage", "受损")]) for i in range(23)]
    monkeypatch.setattr(annotate, "annotate_suspicious",
                        lambda img, path, terms: (img.convert("RGB"), 23, details))

    studio._annotate_worker(str(src))
    payloads = []
    while not studio.q.empty():
        kind, val = studio.q.get_nowait()
        payloads.append(kind)
        if kind == "ocr":
            assert isinstance(val, tuple) and len(val) == 2, "ocr 队列必须是 (路径, 正文)：%r" % (val,)
            out_path, text = val
    assert "ocr" in payloads, payloads
    assert out_path.endswith("_suspect.png") and "damage→受损" in text
    # 明细只列前 20 条：末尾要写清还有几条
    assert text.count("Line ") == 20, text.count("Line ")
    assert L.t("msg_annotate_more") % 3 in text, text

    # 界面侧拿到这对方能正常显示（之前在这里 ValueError）
    studio._gal_cur = out_path
    studio._handle(("ocr", (out_path, text)))
    assert "damage→受损" in studio.txt_ocr.get("1.0", "end")
    root.update()


def test_diff_with_previous_shot_skips_derived_files(studio_app, tmp_path, monkeypatch):
    """「和上一张对比」：拿画廊里更早的最近一张，跳过标注图/圈注图/差异图。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    newer = tmp_path / "shot_3.png"
    older = tmp_path / "shot_2.png"
    derived = tmp_path / "shot_2_annotated.png"
    oldest = tmp_path / "shot_1.png"
    for path, colour in ((newer, "white"), (older, "gray"), (derived, "black"),
                         (oldest, "red")):
        Image.new("RGB", (40, 30), colour).save(path)

    studio._gal_cur = str(newer)
    # 画廊按新到旧；标注图排在中间，不能被当成「上一张」
    studio._gal_all = [str(newer), str(derived), str(older), str(oldest)]
    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)
    monkeypatch.setattr(studio, "_load_gallery", lambda: None)
    # 真实的 _show_gal 会把当前图切成新生成的那张；这里照样同步，才能验到切换
    monkeypatch.setattr(studio, "_show_gal",
                        lambda path: setattr(studio, "_gal_cur", path))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    assert studio._previous_gallery_shot(str(newer)) == str(older)
    assert studio._previous_gallery_shot(str(oldest)) is None

    studio._diff_previous_shot()
    diff = tmp_path / "shot_3_diff.png"
    assert diff.exists(), "差异图没有生成"
    assert studio._gal_cur == str(diff)

    # 最早那张没有可比的：只提示，不生成文件
    studio._gal_cur = str(oldest)
    before = set(tmp_path.iterdir())
    studio._diff_previous_shot()
    assert shown[-1] == (L.t("msg_diff_no_prev"), "warn")
    assert set(tmp_path.iterdir()) == before
    root.update()


def test_diff_transcript_shows_word_diff_against_file(studio_app, tmp_path, monkeypatch):
    """转写页「与另一份文本对比」：给复测用，词级标出哪句改了。"""
    import lqa_studio as L

    studio, root = studio_app
    other = tmp_path / "before.txt"
    other.write_text("Start the game.\nThe door opens.\n", encoding="utf-8")
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", "Start the game.\nThe door closes.\n")
    studio.txt_t._ph = False

    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(other))
    windows = []
    monkeypatch.setattr(studio, "_text_window",
                        lambda title, body, **k: windows.append((title, body)))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._diff_transcript()
    title, body = windows[-1]
    assert title == L.t("diff_text_title")
    assert "~[opens→closes]" in body, body        # 真实改动只有这一处，别被大小写噪声淹掉
    assert str(other) in body

    # 内容一致（只差引号）时不弹窗，只提示
    other.write_text("Start the game.\nThe door “closes”.\n", encoding="utf-8")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0", 'Start the game.\nThe door "closes".\n')
    windows.clear()
    studio._diff_transcript()
    assert windows == []
    assert shown[-1] == (L.t("msg_text_diff_same"), "ok")

    # 没有转写文本时只提示
    studio.txt_t.delete("1.0", "end")
    shown.clear()
    studio._diff_transcript()
    assert shown == [(L.t("msg_need_text"), "warn")]
    root.update()


def test_shot_derived_files_cover_stacked_suffixes(studio_app, tmp_path, monkeypatch):
    """派生物后缀会叠加：在标注图上再跑判读圈注会出 `x_annotated_suspect.png`，删图时要一起清掉。"""
    import lqa_studio as L

    studio, root = studio_app
    for name in ("shot.png", "shot.txt", "shot_annotated.png", "shot_suspect.png",
                 "shot_annotated_suspect.png", "shot_diff.png",
                 "shot_annotated_extra.png", "shot_2.png", "shot_2.txt"):
        (tmp_path / name).write_bytes(b"x")

    got = sorted(os.path.basename(p) for p in studio._shot_derived(str(tmp_path / "shot.png")))
    assert got == ["shot.txt", "shot_annotated.png", "shot_annotated_suspect.png",
                   "shot_diff.png", "shot_suspect.png"], got
    # 别的截图与其 OCR 文本不受牵连
    assert "shot_2.png" not in got and "shot_2.txt" not in got

    deleted = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(L.history, "delete_by_path", lambda path: deleted.append(path))
    monkeypatch.setattr(studio, "_load_gallery", lambda: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)
    studio._shot_window_titles = {}

    studio._del_gal(str(tmp_path / "shot.png"))
    # history.db 是本用例的索引库（conftest 指向 tmp_path），不是截图派生物
    left = sorted(p.name for p in tmp_path.iterdir() if p.name != "history.db")
    assert left == ["shot_2.png", "shot_2.txt", "shot_annotated_extra.png"], left
    assert len(deleted) == 6
    root.update()


def test_history_delete_file_removes_sidecars_by_kind(studio_app, tmp_path, monkeypatch):
    """历史页「删除文件」：按类型清掉派生物（截图/录音/录屏各一套），先确认再删。"""
    import lqa_studio as L

    studio, root = studio_app
    shots = tmp_path / "out"
    shots.mkdir()
    txts = tmp_path / "txt"
    txts.mkdir()
    studio.st["txt_out_dir"] = str(txts)

    for name in ("s.png", "s_annotated.png", "s_suspect.png", "s_diff.png"):
        (shots / name).write_bytes(b"x")
    (txts / "s.txt").write_text("ocr", encoding="utf-8")
    for name in ("a.wav", "a_seg.wav"):
        (shots / name).write_bytes(b"x")
    (txts / "a.txt").write_text("transcript", encoding="utf-8")
    for name in ("v.mp4", "v_hl.mp4", "v_av.mp4"):
        (shots / name).write_bytes(b"x")
    (txts / "v.txt").write_text("video transcript", encoding="utf-8")

    assert sorted(os.path.basename(p) for p in studio._hist_derived_files(str(shots / "a.wav"))) == [
        "a.txt", "a_seg.wav"]
    assert sorted(os.path.basename(p) for p in studio._hist_derived_files(str(shots / "v.mp4"))) == [
        "v.txt", "v_av.mp4", "v_hl.mp4"]
    assert sorted(os.path.basename(p) for p in studio._hist_derived_files(str(shots / "s.png"))) == [
        "s.txt", "s_annotated.png", "s_diff.png", "s_suspect.png"]

    monkeypatch.setattr(L.history, "delete_by_path", lambda path: True)
    monkeypatch.setattr(studio, "_do_history_search", lambda: None)
    monkeypatch.setattr(studio, "_refresh_hist_stats", lambda: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)
    studio._shot_window_titles = {}

    def pick(path):
        studio.lb_hist.delete(0, "end")
        studio.lb_hist.insert("end", os.path.basename(path))
        studio._hist_paths = [path]
        studio.lb_hist.selection_clear(0, "end")
        studio.lb_hist.selection_set(0)

    asked = []
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: asked.append(a[1]) or False)
    pick(str(shots / "a.wav"))
    studio._delete_hist_file()
    assert asked and (shots / "a.wav").exists(), "取消时不该删任何文件"

    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    studio._delete_hist_file()
    assert not (shots / "a.wav").exists() and not (shots / "a_seg.wav").exists()
    assert not (txts / "a.txt").exists()
    assert (shots / "v.mp4").exists(), "别的录像不该被牵连"

    pick(str(shots / "v.mp4"))
    studio._delete_hist_file()
    assert sorted(p.name for p in shots.iterdir()) == ["s.png", "s_annotated.png", "s_diff.png", "s_suspect.png"]
    root.update()


def test_recent_video_menu_opens_and_deletes(studio_app, tmp_path, monkeypatch):
    """录屏页「最近录像」：打开/打开目录/删除，都能用在最新那一段上。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.out_screen = str(tmp_path)
    newest = tmp_path / "take2.mp4"
    older = tmp_path / "take1.mp4"
    newest.write_bytes(b"x")
    older.write_bytes(b"x")
    (tmp_path / "take2_hl.mp4").write_bytes(b"x")
    os.utime(str(older), (1, 1))
    os.utime(str(newest), (2, 2))

    assert studio._latest_recording() == str(newest), "应按修改时间取最新的一段，并跳过 _hl 派生物"

    opened, deleted = [], []
    monkeypatch.setattr(studio, "_open_any", lambda path: opened.append(path))
    monkeypatch.setattr(studio, "_delete_media_files",
                        lambda path, on_done=None: deleted.append(path) or 0)
    items = {}

    class FakeMenu:
        def __init__(self, *a, **k):
            self.labels = []

        def add_command(self, label=None, command=None, state=None):
            self.labels.append(label)
            items[label] = command

        def add_separator(self):
            pass

        def tk_popup(self, *a, **k):
            pass

        def grab_release(self):
            pass

    monkeypatch.setattr(L.tk, "Menu", FakeMenu)
    studio._recent_video_menu()
    assert any("take2.mp4" in label for label in items), items.keys()

    open_cmd = next(cmd for label, cmd in items.items() if "take2.mp4" in label)
    open_cmd()
    assert opened == [str(newest)]
    items[L.t("btn_open_dir")]()
    assert opened[-1] == str(tmp_path)
    items[L.t("btn_delete_file")]()
    assert deleted == [str(newest)]

    # 没有录像时菜单只给一条不可点的提示，不报错
    monkeypatch.setattr(studio, "_latest_recording", lambda: "")
    items.clear()
    studio._recent_video_menu()
    assert list(items) == [L.t("msg_no_recording")]
    root.update()


def test_audio_delete_uses_shared_sidecar_flow(studio_app, tmp_path, monkeypatch):
    """录音删除走统一实现：确认一次、连同自定义目录里的 txt 与切段一起删。"""
    import lqa_studio as L

    studio, root = studio_app
    shots = tmp_path / "out"
    txts = tmp_path / "txt"
    shots.mkdir()
    txts.mkdir()
    studio.st["txt_out_dir"] = str(txts)
    audio = shots / "take.wav"
    audio.write_bytes(b"x")
    (shots / "take_seg.wav").write_bytes(b"x")
    (txts / "take.txt").write_text("hello", encoding="utf-8")
    (shots / "other.wav").write_bytes(b"x")

    monkeypatch.setattr(studio, "_recording_in_progress", lambda path: False)
    monkeypatch.setattr(L.history, "delete_by_path", lambda path: True)
    monkeypatch.setattr(studio, "_load_audio_list", lambda: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)
    asked = []
    monkeypatch.setattr(L.messagebox, "askyesno",
                        lambda *a, **k: asked.append(a[1]) or True)

    studio._del_audio(str(audio))
    assert asked and "2" in asked[-1], asked       # 两个同名派生物写进确认文案
    assert not audio.exists() and not (shots / "take_seg.wav").exists()
    assert not (txts / "take.txt").exists()
    assert (shots / "other.wav").exists()

    # 正在录的那一段不接受删除
    monkeypatch.setattr(studio, "_recording_in_progress", lambda path: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._del_audio(str(shots / "other.wav"))
    assert shown == [(L.t("msg_audio_recording_busy"), "warn")]
    assert (shots / "other.wav").exists()
    root.update()


def test_copy_shot_image_puts_current_shot_on_clipboard(studio_app, tmp_path, monkeypatch):
    """画廊里翻回之前那张图，也要能一键把图片本身复制走（以前只能重新截图或开文件）。"""
    from PIL import Image

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "old.png"
    Image.new("RGB", (32, 20), "white").save(shot)
    studio._gal_cur = str(shot)
    copied = []
    monkeypatch.setattr(L, "copy_image", lambda img: copied.append(img.size) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._copy_shot_image()
    assert copied == [(32, 20)]
    assert studio._shot_copied_path == str(shot)
    assert shown[-1] == (L.t("msg_copy_image_done") % (32, 20), "ok")

    # 剪贴板被占用：说清楚是剪贴板的问题，不是文件读不了
    monkeypatch.setattr(L, "copy_image", lambda img: False)
    studio._copy_shot_image()
    assert shown[-1] == (L.t("msg_copy_image_fail") % L.t("msg_clipboard_busy"), "err")

    # 没选图时只提示
    studio._gal_cur = ""
    studio._copy_shot_image()
    assert shown[-1] == (L.t("msg_pick_shot"), "warn")
    root.update()


def test_copy_plain_transcript_strips_timecodes(studio_app, monkeypatch):
    """复制（不带时间轴）：只去掉行首 `[起-止]`，手写备注保留。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.txt_t.configure(state="normal")
    studio.txt_t.delete("1.0", "end")
    studio.txt_t.insert("1.0",
                        "[ 0.00- 1.50] Start the game.\n"
                        "[ 1.50- 2.20] 这里是他说话\n"
                        "（备注：背景音太吵）\n")
    studio.txt_t._ph = False

    got = []
    monkeypatch.setattr(L, "copy_text", lambda text: got.append(text) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._copy_plain_transcript()
    body = got[-1]
    assert "Start the game." in body and "这里是他说话" in body
    assert "[ 0.00" not in body and "1.50" not in body
    assert "（备注：背景音太吵）" in body, "没有时间轴的行要原样留下"
    assert shown[-1] == (L.t("msg_copied_plain") % len(body), "ok")

    studio.txt_t.delete("1.0", "end")
    studio._copy_plain_transcript()
    assert shown[-1] == (L.t("msg_need_text"), "warn")
    root.update()


def test_lang_result_row_menu_copies_line_and_idx(studio_app, tmp_path, monkeypatch):
    """结果区右键：复制这一行 / 这一行的 idx；点到表头行不给复制项。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("19551501", "Key_A", "背包已满", "Bag is full"),
        ("19551502", "Key_B", "受损", "Damage"),
    ])
    con.commit()
    con.close()
    studio.st["langpack_db"] = db
    studio.var_lang.set("Key_")
    studio._do_lang_search()
    root.update()

    line = studio._lang_line_at(2, 0)
    assert line.startswith("19551501 | "), line
    assert studio._lang_line_at(2, 5000) == "" or True     # 空行/越界不崩

    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._copy_row_text(line, "row")
    assert copied[-1] == line.replace("【", "").replace("】", "")
    assert "【" not in copied[-1], "高亮标记【】不该跟着复制"
    assert shown[-1][1] == "ok"
    assert shown[-1][0].startswith(L.t("msg_copied_row"))

    studio._copy_row_text("19551501", "idx")
    assert copied[-1] == "19551501"
    assert shown[-1][0].startswith(L.t("msg_copied_row_idx"))
    root.update()


def test_history_row_copy_includes_kind_time_and_size(studio_app, monkeypatch):
    """历史页右键「复制这一行」：把「类型 · 时间 · 大小 · 文件名」一起复制走。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.lb_hist.delete(0, "end")
    studio.lb_hist.insert("end", "  截图  ·   12-11 09:12   ·   1.2 MB   ·   shot_01.png")
    studio.lb_hist.selection_clear(0, "end")
    studio.lb_hist.selection_set(0)

    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    labels = [label for label, _ in studio._hist_menu_items("C:/shots/shot_01.png")]
    assert L.t("btn_copy_row") in labels

    studio._copy_hist_row()
    assert copied[-1] == "截图 · 12-11 09:12 · 1.2 MB · shot_01.png", copied[-1]
    assert shown[-1][0].startswith(L.t("msg_copied_row"))

    # 没有选中行：只提示
    studio.lb_hist.selection_clear(0, "end")
    studio._copy_hist_row()
    assert shown[-1] == (L.t("msg_pick_row"), "warn")
    root.update()


def test_transcribe_resets_status_after_stop_and_finish(studio_app, monkeypatch):
    """「停止」把状态行改成「正在停止…」后，转写线程结束必须归位，不能一直停在那句上。"""
    import queue as _q

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio._trans_busy = True
    studio._trans_cancel.clear()
    studio.stop_transcribe()
    assert studio.lb_status.cget("text") == L.t("status_stopping")

    monkeypatch.setattr(studio, "_transcribe", lambda *a, **k: None)
    studio._transcribe_job("C:/audio/a.wav", "en")
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    assert ("status", L.t("msg_ready")) in messages, messages
    assert studio._trans_busy is False

    # 录音列表的「重新转写」也一样：跑完把「重新转写中…」换掉
    studio.q = _q.Queue()
    studio._retranscribe_job("C:/audio/a.wav")
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    assert ("status", L.t("msg_ready")) in messages, messages
    root.update()


def test_audio_pipeline_resets_device_label_and_status(studio_app, tmp_path, monkeypatch):
    """录音收尾后设备行不能停在「处理中…」，状态行也不能停在「已停止」。"""
    import queue as _q
    import wave

    import numpy as np

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio._adev_idle = "扬声器 (Realtek)"
    studio.lb_adev.configure(text=L.tr("处理中…"))
    studio.status(L.tr("已停止"))

    # 造一段全静音的 wav：走「几乎全程静音」的提前返回分支
    path = tmp_path / "silent.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000)

    monkeypatch.setattr(studio, "_hist_add", lambda *a, **k: None)
    studio._audio_pipeline(str(path))
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    kinds = [kind for kind, _val in messages]
    assert "adev_idle" in kinds, messages
    assert ("status", L.t("msg_ready")) in messages, messages

    for item in messages:
        studio._handle(item)
    assert studio.lb_adev.cget("text") == "扬声器 (Realtek)"
    assert studio.lb_status.cget("text") == L.t("msg_ready")
    assert studio._audio_stopping is False
    root.update()


def test_video_mux_resets_status_line(studio_app, monkeypatch):
    """录屏合流（成功/失败）之后状态行要回到就绪，不能停在「已停止」。"""
    import queue as _q

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio.st["keep_raw_video"] = True

    def drain():
        out = []
        while not studio.q.empty():
            out.append(studio.q.get_nowait())
        return out

    # 合流成功
    monkeypatch.setattr(studio, "_mux_recording",
                        lambda cap, vid, wav: ("C:/out/final.mp4", True))
    studio._mux(cap=None, vid="C:/out/take.mp4", wav="C:/out/take.wav")
    messages = drain()
    assert ("status", L.t("msg_ready")) in messages, messages
    assert any(kind == "video_ready" for kind, _ in messages), messages

    # 合流失败（返回 None）
    monkeypatch.setattr(studio, "_mux_recording", lambda cap, vid, wav: None)
    studio._mux(cap=None, vid="C:/out/take.mp4", wav="C:/out/take.wav")
    messages = drain()
    assert messages[-1] == ("status", L.t("msg_ready")), messages
    root.update()


def test_feishu_push_failure_shows_actionable_hint(studio_app, tmp_path, monkeypatch):
    """插图失败时先给「该改什么」，再说原文；认不出原因就只给原文。"""
    import types

    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"x")
    studio._gal_cur = str(shot)
    studio.var_feishu_row.set("12")
    studio.st["feishu_token"] = "tok"
    studio.st["feishu_sheet"] = "sht"
    studio.st["feishu_col"] = "I"
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    monkeypatch.setattr(L, "run_hidden", lambda *a, **k: types.SimpleNamespace(
        returncode=1, stderr='{"code":99991663,"msg":"invalid access token"}', stdout=""))
    studio._push_to_feishu()
    text, kind = shown[-1]
    assert kind == "err"
    assert L.t("msg_push_hint_auth") in text, text
    assert "99991663" in text, "原文也要留着备查"
    assert studio.var_feishu_row.get() == "12", "失败时不能推进行号"

    shown.clear()
    monkeypatch.setattr(L, "run_hidden", lambda *a, **k: types.SimpleNamespace(
        returncode=1, stderr="weird engine output", stdout=""))
    studio._push_to_feishu()
    text, _kind = shown[-1]
    assert text.startswith(L.t("msg_push_failed")), text
    assert "weird engine output" in text
    root.update()


def test_batch_push_failure_carries_hint(studio_app, tmp_path, monkeypatch):
    """批量插图失败：单条提示与整批总结都要带上「该改什么」。"""
    import queue as _q
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio.st["feishu_token"] = "tok"
    studio.st["feishu_sheet"] = "sht"
    studio.st["feishu_col"] = "I"
    studio._push_busy = True
    logged = []
    monkeypatch.setattr(studio, "_push_log", lambda line: logged.append(line))
    monkeypatch.setattr(L, "run_hidden", lambda *a, **k: types.SimpleNamespace(
        returncode=1, stderr='{"code":99991663,"msg":"invalid access token"}', stdout=""))

    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    for p in (a, b):
        p.write_bytes(b"x")
    studio._batch_worker([str(a), str(b)], 5)

    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    toasts = [val for kind, val in messages if kind == "toast"]
    assert len(toasts) == 3, toasts              # 两条单条失败 + 一条总结
    assert all(L.t("msg_push_hint_auth") in text for text, _ in toasts), toasts
    assert any(line.startswith("I5 a.png -> ") and L.t("msg_push_hint_auth") in line
               for line in logged), logged
    assert studio._push_busy is False
    root.update()


def test_langdb_message_says_which_path_is_gone(studio_app, tmp_path, monkeypatch):
    """语言包库用不了时要分清「没设置」和「路径失效」，后者把路径说出来。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.st["langpack_db"] = ""
    assert studio._langdb_problem_message() == L.t("msg_no_langdb")

    gone = str(tmp_path / "lp_gone.db")
    studio.st["langpack_db"] = gone
    message = studio._langdb_problem_message()
    assert message == L.t("msg_langdb_gone") % L.shorten(gone, 60)
    assert "lp_gone.db" in message

    # 搜索入口用的是同一句话
    studio.var_lang.set("damage")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._do_lang_search()
    assert shown[-1] == (message, "err")
    root.update()


def test_missing_langdb_says_gone_in_page_and_startup_warning(
        studio_app, tmp_path, monkeypatch):
    """库文件不在时，设置页标签与启动警告都该说「不见了」，不是「读不出来」。"""
    import lqa_studio as L
    import utils

    studio, root = studio_app
    gone = str(tmp_path / "gone.db")
    studio.st["langpack_db"] = gone

    studio._refresh_langdb_labels()
    text = studio.lb_langdb_lang.cget("text")
    assert L.t("msg_langdb_gone_short") in text, text
    assert L.t("msg_langdb_unreadable") not in text, text

    health = utils.langpack_summary(gone)
    assert studio._langpack_health_reason(health) == L.t("msg_langdb_gone_short")

    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._warn_langpack_health()
    assert shown and L.t("msg_langdb_gone_short") in shown[-1][0], shown
    root.update()


def test_transcribe_warns_when_output_dir_is_gone(studio_app, tmp_path, monkeypatch):
    """自定义转写目录被删/换盘时要说清楚「这次存到媒体同目录」，不能静默改位置。"""
    import queue as _q

    import numpy as np

    import lqa_studio as L
    import utils

    studio, root = studio_app
    studio.q = _q.Queue()
    studio.st["txt_out_dir"] = str(tmp_path / "gone_dir")
    media = tmp_path / "take.wav"
    media.write_bytes(b"RIFF" + b"\0" * 64)

    monkeypatch.setattr(L, "decode_16k", lambda path, cancel: np.zeros(16000, dtype="float32"))

    class Seg:
        start, end, text = 0.0, 1.0, "Hello."

    class Model:
        def transcribe(self, chunk, **kw):
            return [Seg()], {}

    studio._get_model = lambda model: Model()
    studio._hist_update_text = lambda *a, **k: None
    studio._preserve_manual_transcript = lambda: False
    studio._trans_lock = __import__("threading").Lock()

    saved = tmp_path / "take.txt"
    real_target = utils.text_out_target

    def fake_target(media_path, out_dir, text=""):
        # 目录不存在 → 和真实实现一样回退到媒体同目录
        assert not studio.st["txt_out_dir"] or not __import__("os").path.isdir(studio.st["txt_out_dir"])
        return real_target(media_path, "", text)

    monkeypatch.setattr(L, "text_out_target", fake_target)

    studio._transcribe(str(media), "log_t", quiet=False)
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    # 队列里既有两元的 (kind, 值)，也有三元 (kind, sink/子项, 值)：拆包前先看长度
    flat = []
    for item in messages:
        if item[0] == "log_t" and len(item) == 2:
            flat.append(item[1])
        elif item[0] == "toast":
            flat.append(item[1][0] if isinstance(item[1], tuple) else item[1])
    expected = L.t("msg_txt_dir_gone") % L.shorten(str(tmp_path / "gone_dir"), 50)
    assert any(expected in text for text in flat), flat
    assert any(item[0] == "toast" and isinstance(item[1], tuple) and item[1][1] == "warn"
               for item in messages), messages
    assert saved.exists(), "回退保存的文件应该落在媒体同目录"
    root.update()



def test_gallery_warns_once_when_output_folder_is_gone(studio_app, tmp_path, monkeypatch):
    """截图目录被删/换盘时画廊空着要说明原因；同状态不重复刷，目录回来后能再报。"""
    import lqa_studio as L

    studio, root = studio_app
    gone = str(tmp_path / "deleted_shots")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._out_dir_gone_warned = False

    studio._warn_out_dir_gone(gone, "shot")
    assert shown == [(L.t("msg_out_dir_gone_shot") % L.shorten(gone, 60), "warn")], shown
    assert studio.lb_status.cget("text") == shown[-1][0]

    studio._warn_out_dir_gone(gone, "shot")   # 同一状态：不重复提示
    assert len(shown) == 1, shown

    # 另一个目录（录音）各自提醒一次，不因为截图那条已报过就被吞掉
    other = str(tmp_path / "deleted_audio")
    studio._warn_out_dir_gone(other, "audio")
    assert shown[-1] == (L.t("msg_out_dir_gone_audio") % L.shorten(other, 60), "warn"), shown

    tmp_path.joinpath("deleted_shots").mkdir()
    studio._warn_out_dir_gone(gone, "shot")
    assert shown[-1][0] != L.t("msg_out_dir_gone_shot") % L.shorten(gone, 60)
    assert len(shown) == 2
    root.update()


def test_reset_settings_says_which_paths_were_kept(studio_app, monkeypatch):
    """恢复默认会保留输出/语言包/监听/转写目录：提示里要把留了哪几项说出来。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.st["out_root"] = str(root.tk.call("pwd") or ".")
    studio.st["langpack_db"] = "C:/lp.db"
    studio.st["watch_dir"] = "C:/watch"
    studio.st["txt_out_dir"] = "C:/txt"
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(studio, "_dirs", lambda: None)
    monkeypatch.setattr(studio, "_rebuild_ui", lambda: None)
    monkeypatch.setattr(L, "set_lang", lambda code: None)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.reset_settings()
    text, kind = shown[-1]
    assert kind == "ok"
    for key in ("msg_reset_keep_paths", "label_langpack", "label_watch", "label_txt_out"):
        assert L.t(key) in text, (key, text)
    assert L.t("msg_reset_done_kept") % (4, "、".join(
        [L.t("msg_reset_keep_paths"), L.t("label_langpack"),
         L.t("label_watch"), L.t("label_txt_out")])) == text

    # 没设过这些路径时退回普通提示
    studio.st = {}
    shown.clear()
    studio.reset_settings()
    assert shown[-1] == (L.t("msg_reset_done"), "ok")
    root.update()


def test_import_settings_keeps_local_feishu_and_says_so(studio_app, tmp_path, monkeypatch):
    """导入别人的配置：本机飞书 token/表格会保留，提示里要说一句。"""
    import json as _json

    import lqa_studio as L

    studio, root = studio_app
    studio.st["feishu_token"] = "tok-local"
    studio.st["feishu_sheet"] = "sht-local"
    src = tmp_path / "others.json"
    src.write_text(_json.dumps({"shot_module": "别人的模块"}), encoding="utf-8")
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(src))
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    monkeypatch.setattr(studio, "_dirs", lambda: None)
    monkeypatch.setattr(studio, "_apply_watch_setting", lambda: None)
    monkeypatch.setattr(studio, "_refresh_backup_row", lambda: None)
    shown = []
    # 导入后会重建界面（toast 对象也是新的）：补到类上才能收到重建后的提示
    monkeypatch.setattr(type(studio.toast), "show",
                        lambda self, text, kind="ok": shown.append((text, kind)))

    studio.import_settings()
    text, kind = shown[-1]
    assert kind == "ok"
    assert text.startswith(L.t("msg_cfg_imported")), text
    assert L.t("msg_cfg_kept_local") % 2 in text, text
    assert studio.st["feishu_token"] == "tok-local"
    assert studio.st["feishu_sheet"] == "sht-local"

    # 文件里自带飞书配置时不追加那句
    src.write_text(_json.dumps({"feishu_token": "tok-file", "feishu_sheet": "sht-file"}),
                   encoding="utf-8")
    shown.clear()
    studio.import_settings()
    assert L.t("msg_cfg_kept_local") % 2 not in shown[-1][0]
    assert studio.st["feishu_token"] == "tok-file"
    root.update()


def test_missing_dependency_shows_install_hint(studio_app):
    """关于页依赖行：缺了要写「缺失」，并给出装它的命令（认不出的包不硬编）。"""
    import lqa_studio as L

    studio, root = studio_app
    assert studio._dep_line("numpy", "2.1.0") == "numpy 2.1.0"
    line = studio._dep_line("faster-whisper", None)
    assert L.t("dep_missing") in line
    assert "pip install faster-whisper" in line
    assert "winget install Gyan.FFmpeg" in studio._dep_line("ffmpeg", None)
    # 认不出的包只写缺失，不瞎给命令
    assert studio._dep_line("weird-lib", None) == "weird-lib " + L.t("dep_missing")
    root.update()


def test_entering_history_refreshes_after_new_and_deleted_rows(studio_app, tmp_path, monkeypatch):
    """进历史页要对一次数据库：刚截的图要出现，刚删的条目要消失（以前只在视频合流后刷新）。"""
    import index
    import lqa_studio as L

    studio, root = studio_app
    out = tmp_path / "shots"
    out.mkdir()
    first = out / "s1.png"
    second = out / "s2.png"
    for path in (first, second):
        path.write_bytes(b"x")
        index.add("shot", str(path))

    studio.select("history")
    root.update()
    assert studio.lb_hist.size() == 2, studio.lb_hist.size()
    assert L.t("msg_hist_stats").split("%")[0] in studio.lb_hist_stats.cget("text")

    # 在截图页删掉一张，再回历史页：列表与统计都要跟着变
    studio.select("shot")
    root.update()
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    studio._gal_cur = str(first)
    studio._del_gal(str(first))
    root.update()
    studio.select("history")
    root.update()
    assert studio.lb_hist.size() == 1, studio.lb_hist.size()
    assert str(second) in studio._hist_paths and str(first) not in studio._hist_paths
    root.update()


def test_audio_list_says_it_shows_only_the_latest_20(studio_app, tmp_path):
    """录音列表只显示最近 20 条：要写清「共 N 条」，否则录多了会以为旧的丢了。"""
    import os

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    for i in range(25):
        path = tmp_path / ("take_%02d.wav" % i)
        path.write_bytes(b"RIFF" + b"\0" * 64)
        os.utime(str(path), (1000 + i, 1000 + i))

    studio._load_audio_list()
    assert studio.audio_list.size() == 20
    assert studio.lb_audio_hint.cget("text") == (
        L.t("msg_audio_recent_only") % (20, 25) + " · " + L.t("msg_audio_more") % 5)

    # 点计数行：再放 20 条（这里是剩下的 5 条），提示转为「共 N 条」
    studio._audio_show_more()
    assert studio.audio_list.size() == 25
    assert studio.lb_audio_hint.cget("text") == "", "全部显示后不该再留一行提示"
    studio._audio_limit = 20

    studio.var_audio_q.set("take_1")
    # take_10 … take_19 共 10 个（take_1x 之外没有 take_1）
    assert studio.lb_audio_hint.cget("text") == L.t("msg_audio_filtered") % (10, 25)

    studio.var_audio_q.set("no-such-file")
    assert studio.lb_audio_hint.cget("text") == L.t("msg_audio_filtered") % (0, 25)

    # 一条都没有时不留一行空话
    studio.out_audio = str(tmp_path / "empty")
    (tmp_path / "empty").mkdir()
    studio.var_audio_q.set("")
    studio._load_audio_list()
    assert studio.lb_audio_hint.cget("text") == ""
    root.update()


def test_hist_txt_dropdown_says_it_lists_only_15(studio_app, tmp_path):
    """录音页的历史稿下拉只列最近 15 份：多了要写明总数。"""
    import os

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    for i in range(20):
        path = tmp_path / ("take_%02d.txt" % i)
        path.write_text("body %d" % i, encoding="utf-8")
        os.utime(str(path), (1000 + i, 1000 + i))

    studio._load_hist_txt_list()
    assert len(studio.cb_hist_txt["values"]) == 15
    assert studio.lb_hist_txt_count.cget("text") == L.t("msg_hist_txt_limited") % (15, 20)
    # 默认选最新一份
    assert studio.cb_hist_txt.get() == "take_19.txt"

    # 不超过 15 份时不留那行字（只造了 20 份，删掉后 5 份）
    for i in range(19, 14, -1):
        (tmp_path / ("take_%02d.txt" % i)).unlink()
    studio._load_hist_txt_list()
    assert studio.lb_hist_txt_count.cget("text") == ""
    root.update()


def test_open_audio_txt_follows_the_selected_recording(studio_app, tmp_path, monkeypatch):
    """「打开 txt」要跟着列表里选中的那条录音，不能还打开上一条的稿子。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    names = ["take_a", "take_b"]
    for name in names:
        (tmp_path / (name + ".wav")).write_bytes(b"RIFF" + b"\0" * 64)
        (tmp_path / (name + ".txt")).write_text(name, encoding="utf-8")

    studio.audio_list.delete(0, "end")
    studio._audio_paths = [str(tmp_path / (n + ".wav")) for n in names]
    for name in names:
        studio.audio_list.insert("end", name)

    opened = []
    monkeypatch.setattr(studio, "_open_any", lambda path, **k: opened.append(path) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    # 上次转写落在 A；现在选中 B：应打开 B 的稿子
    studio._audio_txt_path = str(tmp_path / "take_a.txt")
    studio.audio_list.selection_clear(0, "end")
    studio.audio_list.selection_set(1)
    studio._open_audio_txt()
    assert opened[-1] == str(tmp_path / "take_b.txt"), opened

    # 选中的录音还没转写：只提示这条没有，不打开别人的稿子
    (tmp_path / "take_b.txt").unlink()
    opened.clear()
    studio._open_audio_txt()
    assert opened == []
    assert shown[-1] == (L.t("msg_audio_txt_missing") % "take_b.wav", "warn"), shown

    # 没有选中行时退回「上次结果」
    studio.audio_list.selection_clear(0, "end")
    studio._open_audio_txt()
    assert opened == [str(tmp_path / "take_a.txt")]
    root.update()


def test_audio_right_click_targets_the_row_under_the_pointer(studio_app, monkeypatch):
    """右键第 3 行时，菜单里的删除/重转必须针对第 3 行，而不是还选着的第 1 行。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    paths = ["C:/rec/a.wav", "C:/rec/b.wav", "C:/rec/c.wav"]
    studio._audio_paths = list(paths)
    studio.audio_list.delete(0, "end")
    for name in ("a", "b", "c"):
        studio.audio_list.insert("end", name)
    studio.audio_list.selection_clear(0, "end")
    studio.audio_list.selection_set(0)          # 还选着第一条

    monkeypatch.setattr(studio.audio_list, "nearest", lambda y: 2)
    targets = []
    monkeypatch.setattr(studio, "_del_audio", lambda path: targets.append(path))
    monkeypatch.setattr(studio, "_retranscribe_selected",
                        lambda: targets.append(studio._audio_paths[
                            studio.audio_list.curselection()[0]]))
    items = {}

    class FakeMenu:
        def __init__(self, *a, **k):
            pass

        def add_command(self, label=None, command=None):
            items[label] = command

        def add_separator(self):
            pass

        def tk_popup(self, *a, **k):
            pass

        def grab_release(self):
            pass

    monkeypatch.setattr(L.tk, "Menu", FakeMenu)
    studio._audio_menu(type("E", (), {"y": 40, "x_root": 0, "y_root": 0})())

    assert studio.audio_list.curselection()[0] == 2
    items[L.t("btn_del_file")]()
    items[L.t("btn_retranscribe")]()
    assert targets == [paths[2], paths[2]], targets
    root.update()


def test_lang_export_toast_reports_row_count(studio_app, tmp_path, monkeypatch):
    """语言包导出回执要带条数：只说路径看不出导了多少条。"""
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("k1", "K1", "受损 1", "Damaged 1"),
        ("k2", "K2", "受损 2", ""),
    ])
    con.commit()
    con.close()
    studio.st["langpack_db"] = db
    studio.out_root = str(tmp_path)
    studio.var_lang.set("受损")
    studio._do_lang_search()
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._export_lang_csv()

    path, = tmp_path.glob("lang_search_*.csv")
    assert shown[-1] == (L.t("msg_exported_rows") % (2, str(path)), "ok"), shown
    root.update()


def test_term_and_scan_exports_report_row_counts(studio_app, tmp_path, monkeypatch):
    """术语比对 / 全量扫描导出也要说清写了多少行。"""
    import csv

    import lqa_studio as L

    studio, root = studio_app
    studio.out_root = str(tmp_path)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._term_results = [("src1", "可疑", "damage", "受损"),
                            ("src2", "一致", "bag", "背包")]
    studio._export_term_csv()
    path, = tmp_path.glob("term_check_*.csv")
    assert shown[-1] == (L.t("msg_exported_n_path") % (2, str(path)), "ok")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert len(list(csv.reader(handle))) == 3      # 表头 + 2 行

    # 扫描按「可疑词」展开：两条结果里各有 2 个可疑词 → 写 4 行
    studio._scan_results = [
        ("idx1", "Damage the door", [("damage", "受损"), ("door", "门")]),
        ("idx2", "Open the bag", [("bag", "背包"), ("open", "打开")]),
    ]
    studio._export_scan_csv()
    path, = tmp_path.glob("term_scan_*.csv")
    assert shown[-1] == (L.t("msg_exported_n_path") % (4, str(path)), "ok")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        assert len(list(csv.reader(handle))) == 5
    root.update()


def test_audio_auto_copy_switches_are_persisted(studio_app, monkeypatch):
    """录音页「自动复制/自动打开」要和截图页一样落盘，不能重启就回到关。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    saved = []
    monkeypatch.setattr(studio, "_save_soon", lambda: saved.append(1))

    assert studio.sw_auto_copy.get() is False          # 默认关，行为不变
    studio.sw_auto_copy.set(True)
    studio.sw_auto_copy._cmd(True)
    assert studio.st["audio_copy_after"] is True and saved, studio.st.get("audio_copy_after")

    studio.sw_auto_open.set(True)
    studio.sw_auto_open._cmd(True)
    assert studio.st["audio_open_after"] is True

    # 重建界面后开关回到已保存的值
    studio._rebuild_ui()
    root.update()
    assert studio.sw_auto_copy.get() is True
    assert studio.sw_auto_open.get() is True
    root.update()


def test_burst_dialogs_remember_last_values(studio_app, monkeypatch):
    """连拍的数量/间隔要记住上次填的：同一组参数往往连着用。"""
    import sys
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.st.pop("burst_count", None)
    studio.st.pop("burst_interval", None)
    asked = []

    def fake_askinteger(title, prompt, **kwargs):
        asked.append(kwargs.get("initialvalue"))
        return 8 if len(asked) == 1 else 3

    fake = types.SimpleNamespace(askinteger=fake_askinteger)
    monkeypatch.setitem(sys.modules, "tkinter.simpledialog", fake)
    monkeypatch.setattr("tkinter.simpledialog", fake, raising=False)
    monkeypatch.setattr(studio, "_burst_next", lambda: None)
    monkeypatch.setattr(studio, "_save_soon", lambda: None)

    studio._do_burst()
    assert asked[:2] == [5, 2], asked           # 第一次用默认
    assert studio.st["burst_count"] == 8 and studio.st["burst_interval"] == 3

    # 第二次：对话框默认值就是上次填的
    studio._burst_running = False
    asked.clear()
    studio._do_burst()
    assert asked[:2] == [8, 3], asked
    root.update()


def test_autostop_choices_are_remembered(studio_app, monkeypatch):
    """录音/录屏的「定时停止」要记住上次选的值；非法值退回「不限」。"""
    import lqa_studio as L

    studio, root = studio_app
    saved = []
    monkeypatch.setattr(studio, "_save_soon", lambda: saved.append(1))

    assert studio._autostop_value("audio_autostop", ["0", "30"]) == "0"
    studio.st["audio_autostop"] = "60"
    assert studio._autostop_value("audio_autostop", ["0", "30", "60"]) == "60"
    studio.st["audio_autostop"] = "999"
    assert studio._autostop_value("audio_autostop", ["0", "30", "60"]) == "0"

    # 录音页选 60 → 写入设置；重建界面后仍然显示 60
    studio.select("audio")
    root.update()
    studio.cb_a_autostop.set("60")
    studio.cb_a_autostop.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["audio_autostop"] == "60" and saved, studio.st.get("audio_autostop")
    studio._rebuild_ui()
    root.update()
    assert studio.cb_a_autostop.get() == "60"
    root.update()


def test_open_out_dir_recreates_missing_folder(studio_app, tmp_path, monkeypatch):
    """「打开目录」在目录被删/换盘时应先重建，而不是只弹一句「路径不存在」。"""
    import lqa_studio as L

    studio, root = studio_app
    gone = tmp_path / "deleted_shots"
    opened = []
    monkeypatch.setattr(studio, "_open_any", lambda path, **k: opened.append(path) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    assert studio._open_out_dir(str(gone)) is True
    assert gone.is_dir(), "目录应被重建"
    assert opened == [str(gone)]
    assert shown[-1] == (L.t("msg_out_dir_recreated") % L.shorten(str(gone), 48), "ok")

    # 目录已存在：直接打开，不再提示「已重建」
    opened.clear()
    studio._open_out_dir(str(gone))
    assert opened == [str(gone)] and len(shown) == 1
    root.update()


def test_level_meter_resets_on_stop_and_start(studio_app):
    """停录/开录时电平和波形要清零：否则表上留着上一段的读数，看着像还在监听。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio._wave = [0.4] * 105
    studio.meter.set(0.5)
    studio.lb_level.configure(text="42%")

    studio._reset_level_meter()
    assert studio._wave == [0.0] * 105
    assert studio.lb_level.cget("text") == "0%"
    assert studio.meter._v == 0.0
    root.update()


def test_video_died_is_reported_and_finalised(studio_app, monkeypatch):
    """编码器自己退出时要说一声并走正常收尾，不能界面还写着「录屏中」。"""
    import queue as _q
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    process = types.SimpleNamespace(poll=lambda: 1)
    studio.video = process
    stopped = []
    monkeypatch.setattr(studio, "stop_video", lambda: stopped.append(1))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._handle(("video_died", process))
    assert shown[-1] == (L.t("msg_video_died"), "err"), shown
    assert stopped == [1]
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait()[:1] + ())
    assert ("log_v",) in messages, messages

    # 已经换了别的录制：旧进程的消息不能误伤新的一段
    stopped.clear()
    shown.clear()
    studio._handle(("video_died", types.SimpleNamespace(poll=lambda: 1)))
    assert stopped == [] and shown == []
    root.update()


def test_audio_finish_reports_endpoint_timeout(studio_app, monkeypatch):
    """采集超时收尾要在界面上说一句，不能悄悄少一段。"""
    import queue as _q
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    cap = types.SimpleNamespace(stop=lambda: False)
    piped = []
    monkeypatch.setattr(studio, "_audio_pipeline", lambda path, *a: piped.append(path))
    studio._audio_finish(cap, "C:/rec/a.wav")

    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    assert ("log_a", L.t("msg_audio_stop_timeout")) in messages, messages
    assert any(kind == "toast" and val[0] == L.t("msg_audio_stop_timeout") and val[1] == "warn"
               for kind, val in messages), messages
    assert piped == ["C:/rec/a.wav"], "收尾流水线照常要跑"
    root.update()


def test_lite_select_missing_page_warns_instead_of_crashing(studio_app, monkeypatch):
    """Lite 版没有语言包页，但 F10 仍绑着 select("lang")：按下去要提示，不能抛 KeyError。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.is_lite = True
    studio.pages.pop("lang", None)
    studio.cur = "shot"
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.select("lang")            # 以前这里 KeyError，被 tkinter 吞掉、界面毫无反应
    assert shown == [(L.t("msg_lite_no_page"), "warn")], shown
    assert studio.cur == "shot", "不该假装切到不存在的页面"
    root.update()


def test_lite_every_page_and_save_smoke(studio_root, monkeypatch, tmp_path):
    """Lite 全页 smoke：8 个页面逐个切、保存设置、刷新列表都不能抛异常。

    这条是从一次临时排查里固化下来的：Lite 不建语言包页，但 F10 仍绑着它，
    只有真按下去才炸（KeyError 被 tkinter 吞掉，界面上毫无反应）。
    """
    import lqa_studio as L
    import utils

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings(), mode="lite"))
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    # 万一有残存的错误弹窗/提示，别在无人值守的用例里弹出来
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: False)
    toasts = []
    studio = L.Studio(studio_root)
    studio.toast.show = lambda text, kind="ok": toasts.append((text[:30], kind))
    studio_root.update()

    assert studio.is_lite is True
    assert "lang" not in studio.pages, "Lite 不该建语言包页"

    for page in tuple(studio.pages):
        studio.select(page)
        studio_root.update()
    assert studio.cur in studio.pages

    # 这些入口在 Lite 下都点得动（不该抛 AttributeError/KeyError）
    studio.save_st()
    studio._load_audio_list()
    studio._refresh_hist_stats()
    studio._hist_menu_items("C:/shots/x.png")
    studio._audio_menu_items("C:/rec/x.wav")
    studio._copy_shot_report()          # 没图 → 只提示
    studio.select("about")
    studio_root.update()


def test_pro_every_page_and_save_smoke(studio_root, monkeypatch):
    """Pro 全页 smoke：页面切换 + 保存设置 + 各页的空状态入口都不能抛异常。

    Lite 那条只覆盖 Lite 会建的东西；Pro 多出语言包页、判读面板等，同样需要一条
    「所有入口点一遍」的兜底——回调异常会被 tkinter 吞掉，界面上只会「点了没反应」。
    """
    import lqa_studio as L
    import utils

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings(), mode="pro"))
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: False)
    studio = L.Studio(studio_root)
    shown = []
    studio.toast.show = lambda text, kind="ok": shown.append((text, kind))
    studio_root.update()

    assert studio.is_lite is False
    assert "lang" in studio.pages

    for page in tuple(studio.pages):
        studio.select(page)
        studio_root.update()

    studio.save_st()
    studio._show_shot_ocr("合成结果")
    studio._show_shot_ocr(None)                 # 没有存过的图 → 占位
    studio._refresh_langdb_labels()
    studio._lang_reset_results("空")
    studio._lang_info()
    studio._sync_ann_undo()
    studio._copy_lang_idx()                     # 没有结果 → 只提示
    studio._enlarge_lang()                      # 没有结果 → 什么都不做
    studio._export_lang_csv()                   # 没有结果 → 只提示
    studio._copy_plain_transcript()             # 没有转写 → 只提示
    # 「什么都没选」时点各页的动作：都要给一句提示（点了没反应最让人困惑），且不能抛异常
    studio._gal_cur = ""
    studio._audio_paths = []
    cases = (("_copy_shot_image", L.t("msg_pick_shot")),
             ("_diff_previous_shot", L.t("msg_pick_shot")),
             ("_toggle_annotate_mode", L.t("msg_pick_shot")),
             ("_match_transcript_to_lang", L.tr("先转写或粘贴文本")),
             ("_match_ocr_to_lang", L.t("msg_need_ocr")),
             ("_copy_lang_idx", L.tr("先搜索")),
             ("_open_last_txt", L.tr("还没有转写结果 txt")),
             ("_copy_plain_transcript", L.t("msg_need_text")))
    for action, expected in cases:
        shown.clear()
        getattr(studio, action)()
        assert shown and shown[-1][0] == expected, (action, shown)
    studio._toggle_ann_mask()                   # 不在标注模式 → 只提示
    studio._annotate_undo()                     # 不在标注模式 → 静默返回
    studio._export_lang_update_csv()
    studio._export_match_csv()
    studio._open_txt_dir()
    studio._open_audio_txt()
    studio._do_term_check()                     # 没输入 → 只提示
    # 批量/清理类入口（都不该在没有数据时抛异常）
    studio._resume_batch()
    studio._clear_hist_filters()
    studio._load_more_hist()
    studio.select("lang")
    studio_root.update()


def test_gallery_more_button_really_loads_more(studio_app, tmp_path, monkeypatch):
    """画廊「更多」要真的多放一页：以前它加了个没人用的 _gal_limit，点了跟没点一样。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("shot")
    root.update()
    studio.out_shot = str(tmp_path)
    for i in range(5):
        (tmp_path / ("shot_%02d.png" % i)).write_bytes(b"x")
    # 缩略图解码在用例里没意义：只数 tile 个数
    monkeypatch.setattr(studio, "_gal_page_size", lambda: 2)

    # 一页 2 张：默认只放一页；点「更多」每次加一页
    assert studio._gallery_limit() == 2
    studio._more_gallery()
    assert studio._gallery_limit() == 4
    studio._more_gallery()
    assert studio._gallery_limit() == 6, "累计值继续增长"
    # 数量少于累计值时按实际张数截断（_load_gallery 里 files[:limit] 就是这个语义）
    assert min(studio._gallery_limit(), 5) == 5
    root.update()


def test_audio_transcript_menu_copies_without_timecodes(studio_app, monkeypatch):
    """录音页稿件右键：能给「不带时间轴」的一档，也能全选。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a.insert("1.0", "[ 0.00- 1.50] Start the game.\n[ 1.50- 2.20] 开门\n")
    studio.txt_a._ph = False

    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    items = {}

    class FakeMenu:
        def __init__(self, *a, **k):
            pass

        def add_command(self, label=None, command=None):
            items[label] = command

        def add_separator(self):
            pass

        def tk_popup(self, *a, **k):
            pass

        def grab_release(self):
            pass

    monkeypatch.setattr(L.tk, "Menu", FakeMenu)
    studio._audio_txt_menu(type("E", (), {"x_root": 0, "y_root": 0})())

    assert L.t("btn_copy_plain") in items and L.t("btn_select_all") in items
    items[L.t("btn_copy_plain")]()
    assert copied[-1] == "Start the game.\n开门", copied[-1]
    assert "[ 0.00" not in copied[-1]

    items[L.t("btn_select_all")]()
    assert studio.txt_a.tag_ranges("sel"), "全选应选中内容"
    root.update()


def test_ocr_box_right_click_copies_and_selects(studio_app, monkeypatch):
    """OCR 结果框右键：复制全文 / 全选（和录音、转写页一致）。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("shot")
    root.update()
    studio._show_shot_ocr("Damage deal  |  可疑: damage→受损")
    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    items = {}

    class FakeMenu:
        def __init__(self, *a, **k):
            pass

        def add_command(self, label=None, command=None):
            items[label] = command

        def add_separator(self):
            pass

        def tk_popup(self, *a, **k):
            pass

        def grab_release(self):
            pass

    monkeypatch.setattr(L.tk, "Menu", FakeMenu)
    studio._ocr_txt_menu(type("E", (), {"x_root": 0, "y_root": 0})())

    assert L.t("btn_copy_ocr") in items and L.t("btn_select_all") in items
    items[L.t("btn_copy_ocr")]()
    assert "damage→受损" in copied[-1]
    items[L.t("btn_select_all")]()
    assert studio.txt_ocr.tag_ranges("sel")
    root.update()


def test_ctrl_a_selects_all_in_text_widgets(studio_app, monkeypatch):
    """Ctrl+A 要在文本框里全选（Tk 默认不认这个快捷键），非文本控件原样放行。"""
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a.insert("1.0", "[ 0.00- 1.50] Start the game.\n")
    studio.txt_a._ph = False

    event = types.SimpleNamespace(widget=studio.txt_a)
    assert studio._select_all_focused(event) == "break"
    assert studio.txt_a.tag_ranges("sel"), "正文该被全选"

    # 另一个文本框（语言包结果区）同样生效
    kind = types.SimpleNamespace(widget=studio.txt_lang)
    studio._select_all_focused(kind)
    root.update()

    # 非文本控件：不拦，交给 Tk 默认处理
    canvas = types.SimpleNamespace(widget=studio.shot_prev)
    assert studio._select_all_focused(canvas) is None
    root.update()


def test_importing_config_refreshes_langdb_labels(studio_app, tmp_path, monkeypatch):
    """导入配置换了语言包库：设置页那行路径/体检要立刻跟着变，旧库的搜索结果要清掉。"""
    import json as _json
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    old_db = str(tmp_path / "old.db")
    new_db = str(tmp_path / "new.db")
    for path, rows in ((old_db, 3), (new_db, 150)):
        con = sqlite3.connect(path)
        con.execute("create table lp (idx text, key text, zh text, en text)")
        con.executemany("insert into lp values (?,?,?,?)",
                        [("k%d" % i, "k", "中", "en") for i in range(rows)])
        con.commit()
        con.close()
    studio.st["langpack_db"] = old_db
    studio._refresh_langdb_labels()
    assert "old.db" in studio.lb_langdb_lang.cget("text")

    # 假装界面上还挂着旧库的搜索结果
    studio._lang_rows = [("k0", "Key", "中", "en")]
    studio.txt_lang.configure(state="normal")
    studio.txt_lang.insert("1.0", "k0 | Key | 中 | en")
    studio.txt_lang.configure(state="disabled")

    src = tmp_path / "others.json"
    src.write_text(_json.dumps({"langpack_db": new_db}), encoding="utf-8")
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(src))
    monkeypatch.setattr(L, "save_settings", lambda settings: True)
    monkeypatch.setattr(studio, "_dirs", lambda: None)
    monkeypatch.setattr(studio, "_apply_watch_setting", lambda: None)
    monkeypatch.setattr(studio, "_refresh_backup_row", lambda: None)
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": None)

    studio.import_settings()
    text = studio.lb_langdb_lang.cget("text")
    assert "new.db" in text and "old.db" not in text, text
    assert studio._lang_rows == [], "旧库的结果要清掉"
    root.update()


def test_restore_backup_receipt_names_the_snapshot(studio_app, tmp_path, monkeypatch):
    """恢复备份后要说清「用的是哪一份」：备份是按时间自动挑最新的。"""
    import lqa_studio as L
    import utils

    studio, root = studio_app
    backup = str(tmp_path / "settings.json.bak-20261212_120000")
    stamp = 1765000000.0
    monkeypatch.setattr(utils, "settings_backups", lambda: [(backup, stamp)])
    monkeypatch.setattr(utils, "read_settings_copy", lambda path: {"theme": "light"})
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    applied = []
    monkeypatch.setattr(studio, "_apply_settings_dict",
                        lambda data, key: applied.append(key) or L.t(key))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.restore_settings_backup()
    assert applied == ["msg_backup_restored"]
    when = __import__("time").strftime("%Y-%m-%d %H:%M", __import__("time").localtime(stamp))
    assert shown[-1] == ("%s · %s（%s）" % (L.t("msg_backup_restored"), when,
                                           "settings.json.bak-20261212_120000"), "ok"), shown
    root.update()


def test_history_menu_copies_all_listed_paths(studio_app, monkeypatch):
    """历史页右键「复制全部路径（N 条）」：把当前列表里的路径一次复制走。"""
    import lqa_studio as L

    studio, root = studio_app
    studio._hist_paths = ["C:/shots/a.png", "C:/rec/b.wav", "C:/vid/c.mp4"]
    labels = [label for label, _ in studio._hist_menu_items("C:/shots/a.png")]
    assert L.t("btn_copy_all_paths") % 3 in labels, labels

    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio._copy_hist_all_paths()
    assert copied[-1] == "C:/shots/a.png\nC:/rec/b.wav\nC:/vid/c.mp4"
    assert shown[-1] == (L.t("msg_copied_paths") % 3, "ok")

    # 列表空时只提示，不复制空内容
    studio._hist_paths = []
    copied.clear()
    studio._copy_hist_all_paths()
    assert copied == [] and shown[-1] == (L.t("msg_no_history_rows"), "warn")
    root.update()


def test_judgment_stats_says_when_list_is_truncated(studio_app, monkeypatch):
    """台账窗口只列 20 类时要注明：否则用户以为台账里就这么多问题。"""
    import lqa_studio as L
    import index as history

    studio, root = studio_app
    windows = []
    monkeypatch.setattr(studio, "_text_window",
                        lambda title, body, export=None, extra=None, **k: windows.append(body))

    many = [("term", "detail-%02d" % i, 3) for i in range(21)]
    monkeypatch.setattr(history, "judgment_stats", lambda limit=20: (many[:limit], 63))
    studio._show_judgment_stats()
    body = windows[-1]
    assert body.count("detail-") == 20, "只列前 20 类"
    assert L.t("msg_judgments_top_n") % 20 in body, body

    few = many[:5]
    monkeypatch.setattr(history, "judgment_stats", lambda limit=20: (few[:limit], 15))
    studio._show_judgment_stats()
    assert L.t("msg_judgments_top_n") % 20 not in windows[-1]
    root.update()


def test_batch_summary_says_how_many_names_are_hidden(studio_app, tmp_path, monkeypatch):
    """汇总文件里失败名单超过 20 个时，要写清「等 N 个」，不能只列 20 个。"""
    import queue as _q

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    monkeypatch.setattr(studio, "_open_any", lambda path, **k: True)
    media = tmp_path / "ok.wav"
    media.write_bytes(b"RIFF" + b"\0" * 64)
    out = tmp_path / "ok.txt"
    out.write_text("hello", encoding="utf-8")

    failed = ["bad_%02d.wav" % i for i in range(25)]
    studio._batch_summary([str(media)], {str(media): str(out)}, failed=failed)
    summary = sorted(tmp_path.glob("batch_summary_*.txt"))[-1]
    body = summary.read_text(encoding="utf-8")
    assert "bad_00.wav" in body and "bad_19.wav" in body
    assert "bad_20.wav" not in body, "只列前 20 个"
    assert L.t("msg_summary_more") % 5 in body, body
    root.update()


def test_force_lite_does_not_leak_into_settings(studio_root, monkeypatch, tmp_path):
    """`--lite` 只影响本次运行：不能把 mode=lite 写进设置，重建界面也要保持 Lite。"""
    import lqa_studio as L
    import utils

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings(), mode="pro"))
    saved = {}
    monkeypatch.setattr(L, "save_settings", lambda settings: saved.update(settings) or True)
    monkeypatch.setattr(L, "messagebox", lambda *a, **k: "ok")

    studio = L.Studio(studio_root, force_lite=True)
    studio_root.update()
    assert studio.is_lite is True
    assert studio.st.get("mode") == "pro", "设置里的模式不能被改掉"

    studio._rebuild_ui()
    studio_root.update()
    assert studio.is_lite is True, "重建界面后仍是本次运行的 Lite"

    studio.save_st()
    assert saved.get("mode") == "pro", saved.get("mode")


def test_force_lite_session_can_deliberately_save_lite(studio_root, monkeypatch):
    """在 --lite 会话里主动把设置页选成 Lite：这次保存要真的写进去，并成为本次运行的模式。"""
    import lqa_studio as L
    import utils

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings(), mode="pro"))
    saved = {}
    monkeypatch.setattr(L, "save_settings", lambda settings: saved.update(settings) or True)
    studio = L.Studio(studio_root, force_lite=True)
    studio_root.update()
    assert studio.cb_mode.get() == L.t("mode_pro"), "这一栏显示设置里的模式"

    studio.cb_mode.set(L.t("mode_lite"))
    monkeypatch.setattr(studio, "_rebuild_ui", lambda: None)
    studio.save_st()
    assert saved.get("mode") == "lite", "这次是用户主动选的，要真的写进设置"
    assert studio.st.get("mode") == "lite"
    assert studio.is_lite is True
    studio_root.update()


def test_selecting_a_recording_loads_its_transcript(studio_app, tmp_path, monkeypatch):
    """列表里点一条录音：它的稿子要出现在正文里（以前正文不跟选中项）。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    for name, body in (("take_a", "稿件 A"), ("take_b", "稿件 B")):
        (tmp_path / (name + ".wav")).write_bytes(b"RIFF" + b"\0" * 64)
        (tmp_path / (name + ".txt")).write_text(body, encoding="utf-8")

    studio._audio_paths = [str(tmp_path / "take_a.wav"), str(tmp_path / "take_b.wav")]
    studio.audio_list.delete(0, "end")
    for name in ("take_a", "take_b"):
        studio.audio_list.insert("end", name)
    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a.configure(state="disabled")
    studio.txt_a._ph = True

    studio.audio_list.selection_clear(0, "end")
    studio.audio_list.selection_set(1)
    studio.audio_list.event_generate("<<ListboxSelect>>")
    root.update()
    assert "稿件 B" in studio.txt_a.get("1.0", "end")
    assert studio._audio_txt_path == str(tmp_path / "take_b.txt")
    root.update()


def test_lang_match_results_belong_to_their_shot(studio_app, monkeypatch):
    """匹配结果只属于产生它的那张截图：切图后不能再被导出成新图的结论。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("shot")
    root.update()
    rows = [("Damage", "19551501", "Damage", 0.9, [])]

    # 回来时还在同一张图：收下
    studio._gal_cur = "C:/shots/a.png"
    studio._handle(("match_done", ("C:/shots/a.png", rows)))
    assert studio._match_results == rows and studio._match_shot == "C:/shots/a.png"

    # 回来时已经切到别的图：丢弃
    studio._handle(("match_done", ("C:/shots/zzz.png", rows)))
    assert studio._match_results == rows, "不该被另一张图的结果覆盖"

    # 换图本身也要把旧图的结论清掉
    studio._set_current_shot("C:/shots/b.png")
    assert studio._match_results is None, "换图后旧结果要清掉"
    root.update()


def test_quotes_export_warns_when_input_changed(studio_app, tmp_path, monkeypatch):
    """体检完又改了音频路径：导出照做，但要提醒这份结果来自旧文件。"""
    import csv

    import lqa_studio as L

    studio, root = studio_app
    studio.select("lang")
    root.update()
    studio.out_root = str(tmp_path)
    rows = [(0.0, 1.25, "一致", 0.95, "qa_001", "Synthetic result")]
    studio._handle(("quotes_done", ("C:/rec/old.wav", "1955", rows)))
    assert studio._quote_source == ("C:/rec/old.wav", "1955")

    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._export_quotes_csv()
    path, = tmp_path.glob("quotes_*.csv")
    assert shown[-1] == (L.t("msg_exported_n_path") % (1, str(path)), "ok")

    studio.var_qpath.set("C:/rec/new.wav")
    shown.clear()
    studio._export_quotes_csv()
    text, kind = shown[-1]
    assert kind == "warn"
    assert L.t("msg_quotes_stale") % ("old.wav", "new.wav") in text, text
    root.update()


def test_term_and_scan_exports_note_stale_source(studio_app, tmp_path, monkeypatch):
    """术语比对/全量扫描导出：输入或语言包库改过之后要说明结果来自旧状态。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("lang")
    root.update()
    studio.out_root = str(tmp_path)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    # 术语比对：比对时文本是 A，之后改成 B
    studio.txt_term.configure(state="normal")
    studio.txt_term.delete("1.0", "end")
    studio.txt_term.insert("1.0", "Damage the door")
    studio._term_source = "Damage the door"
    studio._term_results = [("src", "可疑", "damage", "受损")]
    studio.txt_term.delete("1.0", "end")
    studio.txt_term.insert("1.0", "Open the bag")
    studio._export_term_csv()
    text, kind = shown[-1]
    assert kind == "warn" and L.t("msg_term_stale") in text, shown

    # 文本没改：回到 ok
    studio._term_source = "Open the bag"
    shown.clear()
    studio._export_term_csv()
    assert shown[-1][1] == "ok"

    # 全量扫描：扫的是 old.db，当前是 new.db
    studio._scan_results = [("idx1", "Damage", [("damage", "受损")])]
    studio._scan_db = "C:/lp/old.db"
    studio.st["langpack_db"] = "C:/lp/new.db"
    shown.clear()
    studio._export_scan_csv()
    text, kind = shown[-1]
    assert kind == "warn" and L.t("msg_scan_stale") % ("old.db", "new.db") in text, shown
    root.update()


def test_refreshing_windows_keeps_the_picked_window(studio_app, monkeypatch):
    """刷新窗口列表要保住已选窗口；它消失了才回到「按上方区域」。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("screen")
    root.update()
    windows = [("Game.exe — 1280×720", (0, 0, 1280, 720)), ("Other", (0, 0, 100, 100))]
    monkeypatch.setattr(L, "enum_windows", lambda: list(windows))
    studio._refresh_win_vid()
    assert studio._selected_window_title() is None, "默认是按区域"
    studio.cb_win_vid.current(1)
    assert studio._selected_window_title() == windows[0][0]

    # 刷新（游戏重启，窗口还在列表里）：选择保留
    studio._refresh_win_vid()
    assert studio._selected_window_title() == windows[0][0]

    # 窗口真的没了：回到「按上方区域」，不是随手指第一个
    monkeypatch.setattr(L, "enum_windows", lambda: [("Other", (0, 0, 100, 100))])
    studio._refresh_win_vid()
    assert studio._selected_window_title() is None
    assert studio.cb_win_vid.current() == 0
    root.update()


def test_nvenc_fallback_updates_encoder_label(studio_app):
    """NVENC 起不来退回软编时，界面上的「编码器」状态要跟着改，不能还写着 NVENC。"""
    import queue as _q

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio._video_enc = "h264_nvenc"
    studio._fallback_encoder()

    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    assert studio._video_enc == "libx264"
    assert ("enc_status", "libx264") in messages, messages
    assert any(kind == "log_v" for kind, _ in messages), messages

    # 状态行/标签按新编码器渲染
    studio._handle(("enc_status", "libx264"))
    assert studio.lb_enc.cget("text").startswith("libx264")
    root.update()


def test_stop_audio_says_when_nothing_is_recording(studio_app, monkeypatch):
    """没在录音时点「停止」要提示一句：以前静默返回，像按钮坏了。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.cap = None
    studio._audio_stopping = False
    studio.stop_audio()
    assert shown == [(L.t("msg_no_audio_recording"), "warn")], shown

    # 收尾进行中（连点第二次停止）不重复提示
    shown.clear()
    studio._audio_stopping = True
    studio.stop_audio()
    assert shown == []
    root.update()


def test_status_labels_follow_ui_language(studio_app, monkeypatch, tmp_path):
    """编码器标签、区域名、批量进度、失败名单和录音列表徽标不再拼死中文。

    这几处以前把中文直接拼在字符串里：英文界面里编码器一列写着
    「NVENC（硬件加速）」、批量转写状态行写着「已完成 3 · 失败 1」、
    失败名单写成「a.mp4、b.mp4等」、录音列表带着「✓已转写」。
    """
    import re
    import wave

    import lqa_studio as L
    from i18n import get_lang, set_lang

    cjk = re.compile(r"[\u4e00-\u9fff]")
    studio, root = studio_app

    media_dir = tmp_path / "audio"
    media_dir.mkdir()
    wav = media_dir / "line_a.wav"
    with wave.open(str(wav), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(48000)
        fh.writeframes(b"\x00\x00" * 480)
    (media_dir / "line_a.txt").write_text("hi", encoding="utf-8")
    studio.out_audio = str(media_dir)
    studio.st["txt_out_dir"] = ""
    monkeypatch.setattr(studio.var_audio_q, "get", lambda: "")

    def snapshot():
        studio._load_audio_list()
        return ([studio._enc_label(x) for x in
                 ("h264_nvenc", "h264_videotoolbox", "libx264", "weird")],
                [L.t("label_primary_screen"), studio._batch_counts(3, 1),
                 studio._batch_counts(3, 1, "msg_batch_ok_sofar"),
                 studio._names_brief(["a.mp4", "b.mp4", "c.mp4"])],
                [studio.audio_list.get(i) for i in range(studio.audio_list.size())])

    previous = get_lang()
    try:
        # 中文照旧：徽标与旧文案一字不差，老用户的截图对照不会变
        set_lang("zh")
        zh_enc, zh_texts, zh_labels = snapshot()
        assert zh_labels and "✓已转写" in zh_labels[0], zh_labels
        assert zh_enc[-1] == "未知", zh_enc

        # 英文界面：五处都不能再冒中文
        set_lang("en")
        enc, texts, labels = snapshot()
        assert all(enc), enc
        assert not any(cjk.search(s) for s in enc), enc
        assert not any(cjk.search(s) for s in texts), texts
        assert labels, labels
        assert not any(cjk.search(s) for s in labels), labels
        assert L.t("msg_audio_transcribed_badge") in labels[0], labels
        assert "%.1f" in L.t("msg_audio_list_len")
        # 「等」只在名单超过两个时出现
        assert studio._names_brief(["a.mp4", "b.mp4"]) == \
            L.t("msg_name_sep").join(["a.mp4", "b.mp4"])

        # 日/韩不能直接拄中文（日文里的汉字词不算）
        for lang in ("ja", "ko"):
            set_lang(lang)
            enc, texts, labels = snapshot()
            assert enc != zh_enc, (lang, enc)
            assert texts != zh_texts, (lang, texts)
            assert labels != zh_labels, (lang, labels)
    finally:
        set_lang(previous)
    root.update()


def test_onboarding_skip_button_is_honest(monkeypatch, make_tk_root):
    """「跳过」就是永久不再弹（关于页可重看）：以前写「以后再说」，点了却再也不出现。"""
    import lqa_studio as L
    from i18n import get_lang, set_lang

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda st: saved.append(dict(st)))
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L.Studio, "_update_root_size", lambda self: None)

    previous = get_lang()
    root = make_tk_root()
    root.withdraw()
    try:
        set_lang("zh")
        assert L.t("onboard_later") == "跳过"
        app = L.Studio(root)
        root.update()
        app._show_onboarding()
        root.update()

        tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert tops, "引导弹窗没有出现"
        top = tops[-1]
        buttons = []

        def walk(widget):
            for child in widget.winfo_children():
                if hasattr(child, "_text") and hasattr(child, "_cmd"):
                    buttons.append(child)
                walk(child)

        walk(top)
        texts = [b._text for b in buttons]
        assert L.t("onboard_start") in texts, texts
        skip = [b for b in buttons if b._text == L.t("onboard_later")]
        assert skip, texts
        skip[0]._cmd()
        root.update()
        assert app.st.get("onboarded") is True
        assert saved, "跳过要落盘，否则下次启动又弹"
        try:
            alive = bool(top.winfo_exists())
        except tk.TclError:
            alive = False
        assert not alive, "点跳过要关掉窗口"
    finally:
        set_lang(previous)
        root.destroy()


def test_capture_options_panel_compacts_and_aligns(studio_app):
    """抓取设置浮层：格式下拉与模块输入左缘对齐，四语都不裁字、不把浮层撑高。

    2026-12-13 合入美学分线时手工量过（Pro 289→265 px、Lite 262→241 px）；
    这条把「不回到旧版」钉住，避免后面调整间距时又把浮层撑回两行空隙一档。
    """
    import tkinter.font as tkfont

    import lqa_studio as L
    from i18n import get_lang, set_lang
    from theme import T

    studio, root = studio_app
    # 夹具默认把窗口 withdraw 掉：控件几何会停在 1px，量不了宽度
    root.deiconify()
    root.geometry("1000x700")

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            for sub in walk(child):
                yield sub

    def offset_in(widget, panel):
        x = 0
        node = widget
        while node is not panel:
            x += node.winfo_x()
            node = node.master
        return x

    def pump():
        for _ in range(3):
            root.update_idletasks()
            root.update()

    previous = get_lang()
    limit = round(275 * T.scale)
    try:
        for lang in ("zh", "en", "ja", "ko"):
            set_lang(lang)
            studio._rebuild_ui()
            if studio.cur != "shot":
                studio.select("shot")
            studio.pages["shot"].pack(fill="both", expand=True)
            pump()
            page = studio.pages["shot"]
            trigger = next(w for w in walk(page)
                           if getattr(w, "_text", "").startswith(L.t("shot_capture_options"))
                           and getattr(w, "_text", "").endswith("\u25be"))
            trigger._cmd()
            pump()
            panel = next(c for c in page.winfo_children()
                         if c.winfo_class() == "Frame"
                         and c.winfo_name() == "shot_capture_options")

            assert panel.winfo_height() <= limit, (lang, panel.winfo_height())
            assert panel.winfo_x() + panel.winfo_width() <= page.winfo_width() + 1, (lang, "x")
            assert panel.winfo_y() + panel.winfo_height() <= page.winfo_height() + 1, (
                lang, panel.winfo_y(), panel.winfo_height(), page.winfo_height())

            for w in walk(panel):
                if w.winfo_class() == "Label" and w.cget("text"):
                    font = tkfont.Font(font=w.cget("font"))
                    need = font.measure(w.cget("text")) + 2 * int(w.cget("padx") or 0)
                    assert need <= w.winfo_width() + 1, (
                        lang, w.cget("text"), need, w.winfo_width())

            fmt_x = offset_in(studio.cb_shot_fmt, panel)
            mod_x = offset_in(studio.en_module, panel)
            assert abs(fmt_x - mod_x) <= 1, (lang, fmt_x, mod_x)

            trigger._cmd()
            pump()
    finally:
        set_lang(previous)
        root.withdraw()


def test_delete_key_removes_selected_history_and_audio(studio_app, monkeypatch):
    """列表里按 Delete 删选中项：以前只能右键，整理一批产物要来回点菜单。

    删除本身仍走原来的确认弹窗与派生物清单（这里只验证按键真的接上了），
    而且只在焦点落在列表上时生效——搜索框里的 Delete 还得是删字符。
    """
    studio, root = studio_app
    root.deiconify()
    calls = []
    monkeypatch.setattr(studio, "_delete_hist_file", lambda: calls.append("hist"))
    monkeypatch.setattr(studio, "_del_audio", lambda path: calls.append(("audio", path)))

    studio.select("history")
    root.update()
    studio.lb_hist.focus_force()
    root.update()
    studio.lb_hist.event_generate("<Delete>")
    root.update()
    assert calls == ["hist"], calls

    studio.select("audio")
    root.update()
    studio._audio_paths = ["C:/tmp/line_a.wav"]
    studio.audio_list.delete(0, "end")
    studio.audio_list.insert("end", "line_a.wav")
    studio.audio_list.selection_set(0)
    studio.audio_list.focus_force()
    root.update()
    studio.audio_list.event_generate("<Delete>")
    root.update()
    assert ("audio", "C:/tmp/line_a.wav") in calls, calls

    # 没选中时给提示，不静默
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio.audio_list.selection_clear(0, "end")
    studio.audio_list.focus_force()
    root.update()
    studio.audio_list.event_generate("<Delete>")
    root.update()
    assert shown and shown[-1][1] == "warn", shown
    root.withdraw()


def test_audio_page_exports_srt_from_its_transcript(studio_app, tmp_path, monkeypatch):
    """录音页也能把转写稿导出 SRT：转写页一直有，录音页以前只有 CSV。

    两边稿子是同一套 `[起-止] 正文` 格式，所以共用 `_export_srt_from()`；
    这里顺带确认按钮真的挂在录音页上，而不是只有函数。
    """
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()

    def texts(widget):
        out = []
        for child in widget.winfo_children():
            out.append(getattr(child, "_text", ""))
            out.extend(texts(child))
        return out

    assert L.t("btn_export_srt") in texts(studio.pages["audio"]), "录音页没有导出 SRT 的入口"

    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a._ph = False
    studio.txt_a.insert("1.0", "[  1.00-  2.50] hello\n[  3.00-  4.00] 第二句\n")
    studio.txt_a.configure(state="disabled")
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    out = tmp_path / "audio.srt"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(out))
    studio._export_srt_from(studio.txt_a)
    assert out.read_text(encoding="utf-8") == (
        "1\n00:00:01,000 --> 00:00:02,500\nhello\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n第二句\n"
    )
    assert shown[-1] == (L.t("msg_exported") % 2, "ok"), shown

    # 没有时间轴（手打备注）时给提示，不写空文件
    shown.clear()
    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a.insert("1.0", "手打的备注")
    studio.txt_a.configure(state="disabled")
    empty = tmp_path / "empty.srt"
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **k: str(empty))
    studio._export_srt_from(studio.txt_a)
    assert not empty.exists()
    assert shown and shown[-1][1] == "warn", shown
    root.update()


def test_batch_transcribe_asks_before_reusing_old_transcripts(studio_app, tmp_path, monkeypatch):
    """批量转写遇到旧稿要先问一句：以前写死跳过，换了更大的模型重跑也一个不跑。

    界面却报「完成 N 个」，用户以为换了模型结果就变准了。
    """
    import lqa_studio as L

    studio, root = studio_app
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    first = media_dir / "a.wav"
    second = media_dir / "b.wav"
    for path in (first, second):
        path.write_bytes(b"RIFF")
    (media_dir / "a.txt").write_text("[ 0.00- 1.00] old\n", encoding="utf-8")
    studio.st["txt_out_dir"] = ""
    monkeypatch.setattr(L.filedialog, "askopenfilenames",
                        lambda **k: (str(first), str(second)))

    asked = []
    started = []
    monkeypatch.setattr(studio, "_start_batch",
                        lambda files, reuse_sidecars=True: started.append(
                            (list(files), reuse_sidecars)))

    def run(answer):
        asked.clear()
        started.clear()
        monkeypatch.setattr(L.messagebox, "askyesnocancel",
                            lambda title, text: asked.append(text) or answer)
        studio._trans_busy = False
        studio._batch_transcribe()
        return asked, started

    asked, started = run(False)          # 「否」= 全部重跑
    assert asked, "有旧稿却没问"
    assert started and started[-1][1] is False, started

    asked, started = run(None)           # 「取消」= 不启动
    assert asked and not started, started
    assert studio._trans_busy is False

    (media_dir / "a.txt").unlink()       # 没有旧稿：不问，按跳过策略直接跑
    asked, started = run(True)
    assert not asked, "没有旧稿时不该多点一下"
    assert started and started[-1][1] is True, started
    root.update()


def test_delete_on_unplugged_drive_keeps_history_row(studio_app, monkeypatch, tmp_path):
    """盘不在时点删除：保留索引并说清楚，不提示「文件已不存在」。

    和「清理失效」同一类问题：Q: 整块不在时文件很可能还在盘上；以前直接删
    索引，那条记录就再也找不回来了（文件接回来也不会重新出现）。
    """
    import os

    import index as history
    import lqa_studio as L

    if os.name != "nt":
        pytest.skip("盘符语义只在 Windows 上成立")
    drive = next((letter + ":" for letter in "QRSTUVWXYZ"
                  if not os.path.exists(letter + ":\\")), "")
    if not drive:
        pytest.skip("本机没有空着的盘符")

    studio, root = studio_app
    path = drive + "/captures/shot_1.png"
    history.add("shot", path)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)

    assert studio._delete_media_files(path) == 0
    assert shown and shown[-1] == (L.t("msg_file_volume_gone") % L.shorten(path, 60), "warn"), shown
    assert [row[1] for row in history.search("")] == [path], "盘不在时不能删记录"

    # 本机真删掉的文件：照旧只清索引，并说「文件已不存在」
    local = tmp_path / "gone.png"
    local.write_bytes(b"x")
    history.add("shot", str(local))
    local.unlink()
    shown.clear()
    assert studio._delete_media_files(str(local)) == 0
    assert shown and shown[-1][1] == "warn", shown
    assert shown[-1][0].startswith(L.t("msg_file_missing_short")), shown
    assert [row[1] for row in history.search("")] == [path]


def test_term_scan_failure_message_follows_ui_language(studio_app, monkeypatch, tmp_path):
    """全量扫描拉不到术语表时，提示跟当前语言，原始错误只进 failures.log。

    以前这里直接把 `LAST_FETCH_ERROR`（简中 + 原始异常）塞进日志框和 toast：
    英文/日文/韩文界面一跑全量扫描就弹一整句中文。
    """
    import os
    import re
    import sqlite3
    from contextlib import closing

    import lqa_studio as L
    import terminology
    from i18n import get_lang, set_lang

    studio, root = studio_app
    db = tmp_path / "pack.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
    studio.st["langpack_db"] = str(db)

    def fake_load(*args, **kwargs):
        terminology.LAST_FETCH_ERROR = "拉取术语表失败：Expecting value: line 1 column 1"
        terminology.LAST_FETCH_ERROR_CODE = "fetch_failed"
        return {}

    monkeypatch.setattr(terminology, "load_terms", fake_load)
    previous = get_lang()
    try:
        set_lang("en")
        studio._scan_worker()
        messages = []
        while not studio.q.empty():
            messages.append(studio.q.get_nowait())
        toasts = [item[1][0] for item in messages if item[0] == "toast"]
        log_lines = [item[1] for item in messages if item[0] == "log_lang"]
        expected = L.t("msg_term_fetch_failed")
        assert expected in toasts, toasts
        assert expected in log_lines, log_lines
        assert not any(re.search(r"[\u4e00-\u9fff]", text)
                       for text in toasts + log_lines), toasts + log_lines

        with open(os.path.join(L.LOG_DIR, "failures.log"), encoding="utf-8") as fh:
            assert "Expecting value" in fh.read(), "原始错误要留在 failures.log"
    finally:
        set_lang(previous)
        root.update()


def test_push_failures_explain_non_json_output(studio_app, tmp_path, monkeypatch):
    """lark-cli 没按约定回话时：原因取 stderr / 退出码，不再只剩 JSONDecodeError。

    以前 stdout 不是 JSON 就把 `Expecting value: line 1 column 1 (char 0)`
    当成失败原因，真正有用的 stderr（token 过期、命令不存在）反而看不到。
    """
    import queue as _q
    import types

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    studio.st["feishu_token"] = "tok"
    studio.st["feishu_sheet"] = "sht"
    studio.st["feishu_col"] = "I"
    studio._push_busy = True
    logged = []
    monkeypatch.setattr(studio, "_push_log", lambda line: logged.append(line))
    monkeypatch.setattr(L, "run_hidden", lambda *a, **k: types.SimpleNamespace(
        returncode=1, stdout="console banner, not json",
        stderr='{"code":99991663,"msg":"invalid access token"}'))
    shot = tmp_path / "a.png"
    shot.write_bytes(b"x")
    studio._batch_worker([str(shot)], 5)

    lines = []
    while not studio.q.empty():
        lines.append(studio.q.get_nowait())
    toasts = [val for kind, val in lines if kind == "toast"]
    assert toasts and all(L.t("msg_push_hint_auth") in text for text, _ in toasts), toasts
    assert logged and "invalid access token" in logged[0], logged
    assert not any("Expecting value" in text for text in logged), logged

    # 一点输出都没有：至少报退出码，别只剩一个「?」
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._gal_cur = str(shot)
    studio.var_feishu_row.set("5")
    monkeypatch.setattr(L, "run_hidden", lambda *a, **k: types.SimpleNamespace(
        returncode=127, stdout="", stderr=""))
    studio._push_to_feishu()
    text, kind = shown[-1]
    assert kind == "err"
    assert (L.t("msg_push_exit_code") % 127) in text, text
    root.update()


def test_audio_page_refresh_keeps_selection_and_transcript_choice(studio_app, tmp_path):
    """搜索框每敲一个字都会重载录音列表：选中行和「历史稿」下拉都不能自己跳走。

    以前重载后强制选第 0 条、下拉强制回到最新那份：右边正文还是 A，
    高亮行与下拉却已经指向 B，看起来像「打开错了文件」。
    """
    import os

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    for name, stamp in (("take_a", 1000), ("take_b", 2000)):
        wav = tmp_path / (name + ".wav")
        wav.write_bytes(b"RIFF" + b"\0" * 64)
        os.utime(str(wav), (stamp, stamp))
        txt = tmp_path / (name + ".txt")
        txt.write_text("稿件 " + name, encoding="utf-8")
        os.utime(str(txt), (stamp, stamp))

    studio._load_audio_list()
    assert studio.cb_hist_txt.get() == "take_b.txt", "默认仍是最近一份"
    paths = list(studio._audio_paths)
    assert paths[0].endswith("take_b.wav")
    studio.audio_list.selection_clear(0, "end")
    studio.audio_list.selection_set(1)               # 选中较早的 take_a
    studio.cb_hist_txt.set("take_a.txt")             # 下拉也挑 A

    studio._load_audio_list()                        # 相当于搜索框敲了一下
    sel = studio.audio_list.curselection()
    assert sel and studio._audio_paths[sel[0]].endswith("take_a.wav"), sel
    assert studio.cb_hist_txt.get() == "take_a.txt", "下拉不该跳回最新一份"
    root.update()


def test_term_check_and_annotate_refuse_with_empty_glossary(studio_app, monkeypatch, tmp_path):
    """术语表为空时，「术语比对」和「判读圈注」不能报「没问题」。

    空表下 `check_terms()` 一条都不会命中，界面会显示「(无匹配)」/「没有可疑术语」，
    看起来像译文和截图都干净；实际什么都没查。
    """
    import re

    import lqa_studio as L
    import terminology
    from i18n import get_lang, set_lang

    studio, root = studio_app

    def empty_terms(*args, **kwargs):
        terminology.LAST_FETCH_ERROR = "拉取术语表失败：未配置飞书表格 token"
        terminology.LAST_FETCH_ERROR_CODE = "need_token"
        return {}

    monkeypatch.setattr(terminology, "load_terms", empty_terms)
    previous = get_lang()
    try:
        set_lang("en")
        token = studio._term_request = object()
        studio._term_worker("Gold Coin", token)
        while not studio.q.empty():
            studio._handle(studio.q.get_nowait())
        report = studio.txt_lang.get("1.0", "end-1c")
        expected = L.t("msg_term_need_token")
        assert expected in report, report
        assert not re.search(r"[\u4e00-\u9fff]", report), report
        assert studio._term_results == [], "空表结果不能当成可用结论"
        assert studio.lb_lang_info.cget("text") == L.t("msg_ready")

        shot = tmp_path / "shot.png"
        shot.write_bytes(b"not really an image")
        studio._annotate_worker(str(shot))
        messages = []
        while not studio.q.empty():
            messages.append(studio.q.get_nowait())
        toasts = [val for kind, val in messages if kind == "toast"]
        assert toasts and toasts[-1] == (expected, "err"), toasts
        assert not list(tmp_path.glob("*_suspect*")), "空表时不该生成圈注图"
    finally:
        set_lang(previous)
        root.update()


def test_annotate_and_scan_failures_name_the_real_step(studio_app, monkeypatch, tmp_path):
    """圈注/扫描失败时提示要说对是哪一步：以前借的是「更新失败」，还不上报 tesseract 缺失。"""
    import os
    import sqlite3
    from contextlib import closing

    import annotate
    import lqa_studio as L
    import terminology

    from PIL import Image

    studio, root = studio_app
    monkeypatch.setattr(terminology, "load_terms", lambda: {"开始": "Start"})
    shot = tmp_path / "shot.png"
    Image.new("RGB", (20, 20), (18, 18, 20)).save(shot)

    def drain():
        messages = []
        while not studio.q.empty():
            messages.append(studio.q.get_nowait())
        return messages

    # tesseract 不在：给 OCR 页同一句「装好并加入 PATH」的提示，并记进失败日志
    def no_tool(*args, **kwargs):
        raise FileNotFoundError("tesseract")

    monkeypatch.setattr(annotate, "annotate_suspicious", no_tool)
    studio._annotate_worker(str(shot))
    messages = drain()
    toasts = [val for kind, val in messages if kind == "toast"]
    assert toasts and toasts[-1] == (L.t("msg_ocr_no_tool"), "err"), toasts
    with open(os.path.join(L.LOG_DIR, "failures.log"), encoding="utf-8") as fh:
        assert "tesseract 未找到" in fh.read()

    # 其它异常：说「标注失败」并带上细节，不是「更新失败」
    def broken(*args, **kwargs):
        raise ValueError("image is broken")

    monkeypatch.setattr(annotate, "annotate_suspicious", broken)
    studio._annotate_worker(str(shot))
    toasts = [val for kind, val in drain() if kind == "toast"]
    assert toasts and toasts[-1][0].startswith(L.t("msg_annotate_fail") % "image is broken"), toasts
    assert L.t("msg_apply_fail") % "" not in toasts[-1][0]

    # 全量扫描失败：日志与 toast 都用「全量扫描失败」，不再弹「更新失败」
    db = tmp_path / "pack.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
    studio.st["langpack_db"] = str(db)

    def scan_boom(*args, **kwargs):
        raise OSError("database is locked")

    monkeypatch.setattr(terminology, "scan_all_terms", scan_boom)
    studio._scan_worker()
    messages = drain()
    toasts = [val for kind, val in messages if kind == "toast"]
    logs = [val for kind, val in messages if kind == "log_lang"]
    expected = L.tr("全量扫描失败：%s") % "database is locked"
    texts = [text for text, _kind in toasts]
    assert expected in texts, toasts
    assert expected in logs, logs
    assert not any((L.t("msg_apply_fail") % "") in text for text in texts), toasts
    root.update()


def test_gallery_rescans_when_shot_folder_changes(studio_app, monkeypatch, tmp_path):
    """切回截图页时，目录变了才重扫画廊：外部拷进来的图能看到，删掉的也不留残影。"""
    import os
    import time

    import lqa_studio as L

    studio, root = studio_app
    shots = tmp_path / "shots"
    shots.mkdir()
    studio.out_shot = str(shots)
    studio._gal_loaded = True

    loads = []

    def fake_load():
        loads.append(True)
        studio._gal_dir_stamp = studio._dir_stamp(studio.out_shot)

    monkeypatch.setattr(studio, "_load_gallery", fake_load)
    studio._gal_dir_stamp = studio._dir_stamp(str(shots))

    studio._refresh_gallery_if_changed()
    assert loads == [], "目录没变不该重扫"

    (shots / "dropped.png").write_bytes(b"x")
    future = time.time() + 5          # 目录 mtime 有秒级粒度，测试里显式推晚
    os.utime(str(shots), (future, future))
    studio._refresh_gallery_if_changed()
    assert loads == [True], "目录变了要重扫"

    studio._refresh_gallery_if_changed()
    assert loads == [True], "扫过一次后不应再重复"

    # 切页的动作真的会调用它（之前只有首次进入才加载）
    calls = []
    monkeypatch.setattr(studio, "_refresh_gallery_if_changed", lambda: calls.append(True))
    studio.select("history")
    root.update()
    studio.select("shot")
    root.update()
    assert calls, "切回截图页没触发目录检查"


def test_audio_transcription_refreshes_list_and_dropdown(studio_app, tmp_path, monkeypatch):
    """录音转写完：列表的时长/「✓已转写」要立刻出现，「历史稿」下拉指向新稿。

    以前收尾里不重载列表：刚录的一段在列表上一直没有已转写标记，下拉也还停在上一条，
    正文却已经换成新稿子——三个地方各说各话。
    """
    import wave

    import numpy as np

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""

    wav = tmp_path / "take.wav"
    rate = 8000
    with wave.open(str(wav), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        tone = (0.5 * np.sin(2 * np.pi * 440 * np.arange(rate) / rate) * 32767).astype("<i2")
        fh.writeframes(tone.tobytes())
    txt = tmp_path / "take.txt"
    txt.write_text("[ 0.00- 1.00] hello", encoding="utf-8")

    def fake_transcribe(*args, **kwargs):
        # 真实实现转写完会推一条 audio_txt_path；替身也要发，界面才对得上
        studio.q.put(("audio_txt_path", str(txt)))
        return str(txt)

    monkeypatch.setattr(studio, "_transcribe", fake_transcribe)

    studio._audio_pipeline(str(wav))
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    kinds = [kind for kind, _val in messages]
    assert "audio_txt_path" in kinds and "audio_reload" in kinds, kinds

    loads = []
    monkeypatch.setattr(studio, "_load_audio_list", lambda: loads.append(True))
    for kind, val in messages:
        if kind in ("audio_txt_path", "audio_reload"):
            studio._handle((kind, val))
    assert loads, "转写收尾后没有重载列表"
    assert studio.cb_hist_txt.get() == "take.txt", studio.cb_hist_txt.get()
    root.update()


def test_audio_list_rescans_when_recording_folder_changes(studio_app, monkeypatch, tmp_path):
    """切回录音页时，录音目录变了才重扫：外部拷进来的录音能直接看到。"""
    import os
    import time

    studio, root = studio_app
    folder = tmp_path / "audio"
    folder.mkdir()
    studio.out_audio = str(folder)
    studio.st["txt_out_dir"] = ""
    studio._load_audio_list()
    assert studio._audio_dir_stamp == studio._dir_stamp(str(folder))

    calls = []
    real = studio._load_audio_list
    monkeypatch.setattr(studio, "_load_audio_list", lambda: (calls.append(1), real()))
    studio._refresh_audio_if_changed()
    assert calls == [], "目录没变不该重扫"

    (folder / "dropped.wav").write_bytes(b"RIFF" + b"\0" * 64)
    future = time.time() + 5          # 目录 mtime 有秒级粒度，测试里显式推晚
    os.utime(str(folder), (future, future))
    studio._refresh_audio_if_changed()
    assert calls == [1], "目录变了要重扫"
    assert any(path.endswith("dropped.wav") for path in studio._audio_paths)

    calls.clear()
    studio._refresh_audio_if_changed()
    assert calls == [], "扫过一次后不应再重复"

    checks = []
    monkeypatch.setattr(studio, "_refresh_audio_if_changed", lambda: checks.append(1))
    studio.select("history")
    root.update()
    studio.select("audio")
    root.update()
    assert checks, "切回录音页没触发目录检查"


def test_gallery_rescan_keeps_the_current_shot(studio_app, monkeypatch, tmp_path):
    """目录变化触发的重扫：还在目录里就继续展示当前那张，别跳到最新一张。"""
    studio, root = studio_app
    older = tmp_path / "older.png"
    newer = tmp_path / "newer.png"
    for path in (older, newer):
        path.write_bytes(b"x")
    studio._gal_loaded = True
    studio._gal_cur = str(older)
    studio._gal_all = [str(newer), str(older)]

    seen = []
    monkeypatch.setattr(studio, "_load_gallery", lambda: seen.append(studio._gal_prefer))
    studio._gal_dir_stamp = 0            # 与真实目录不同 → 触发重扫
    studio._refresh_gallery_if_changed()
    assert seen == [str(older)], seen

    # 当前这张已被删掉：没有可保留的，退回默认（最新一张）
    studio._gal_all = [str(newer)]
    studio._gal_dir_stamp = 0
    studio._refresh_gallery_if_changed()
    assert seen[-1] is None, seen

    # 目录没变：不重扫，也不动优先项
    studio._gal_dir_stamp = studio._dir_stamp(studio.out_shot)
    before = len(seen)
    studio._refresh_gallery_if_changed()
    assert len(seen) == before
    root.update()


def test_jpg_screenshots_keep_small_text_sharp(studio_app, tmp_path):
    """JPG 截图按 quality=92 + 4:4:4 保存：默认 75 + 色度抽样会把小字糊出彩色边缘。"""
    import io as _io

    from PIL import Image, ImageDraw

    studio, root = studio_app
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    studio.out_shot = str(shot_dir)
    studio.st["shot_format"] = "jpg"
    studio.st["shot_watermark"] = False
    studio.sw_after.set(False)          # 不写剪贴板
    studio.sw_ocr_after.set(False) if hasattr(studio, "sw_ocr_after") else None

    img = Image.new("RGB", (240, 90), (250, 250, 250))
    draw = ImageDraw.Draw(img)
    for i in range(6):
        draw.text((6, 6 + i * 13), "Damage 123% status: knocked back", fill=(20, 20, 20))
    path = studio._save_shot(img, "_jpgtest")
    assert path.endswith(".jpg"), path
    with open(path, "rb") as fh:
        saved = fh.read()

    reference = _io.BytesIO()
    img.save(reference, format="JPEG", quality=92, subsampling=0)
    assert saved == reference.getvalue(), "JPG 截图应按 quality=92 / subsampling=0 保存"

    loose = _io.BytesIO()
    img.save(loose, format="JPEG", quality=75)
    assert len(saved) > len(loose.getvalue()), (len(saved), len(loose.getvalue()))
    root.update()


def test_screen_recording_writes_fragmented_mp4(recording_studio, monkeypatch, tmp_path):
    """录屏写分片 MP4：普通 mp4 收尾才写索引，进程被杀后文件打不开。

    分片（frag_keyframe + empty_moov）让已录部分随时可播，断电/崩溃不至于整段作废。
    """
    import io
    import os
    from types import SimpleNamespace

    import lqa_studio as studio_module

    app = recording_studio
    commands = []

    class _Proc:
        stdin = io.BytesIO()

        def poll(self):
            return None

    def spawn(command, **kwargs):
        commands.append(list(command))
        with open(command[-1], "wb") as fh:
            fh.write(b"\0" * 2048)
        return _Proc()

    monkeypatch.setattr(studio_module, "popen_hidden", spawn)
    monkeypatch.setattr(studio_module.time, "sleep", lambda _seconds: None)
    app.cb_autostop.set("0")
    app.start_video()
    try:
        assert commands, "没有起 ffmpeg"
        cmd = commands[-1]
        assert "-movflags" in cmd, cmd
        assert "+frag_keyframe+empty_moov" in cmd, cmd
        assert cmd[cmd.index("-flush_packets") + 1] == "1", cmd
    finally:
        # 让监视线程自己退出（它只在 self.video 还是这一段时才继续）
        app.video = None
        if app._video_stop_job is not None:
            try:
                app.root.after_cancel(app._video_stop_job)
            except Exception:
                pass
            app._video_stop_job = None


def test_latest_recording_finds_the_muxed_deliverable(studio_app, tmp_path):
    """录屏页「最近录像」要认合流后的 `_av.mp4`：默认设置下原文件会被清掉。

    以前 `_hl`/`_av` 一起跳过：有声录像收尾后目录里只剩 `_av.mp4`，
    菜单却显示「还没有录像」，打开/删除都没有入口。
    """
    import os

    studio, root = studio_app
    folder = tmp_path / "videos"
    folder.mkdir()
    studio.out_screen = str(folder)

    def make(name, mtime):
        path = folder / name
        path.write_bytes(b"x")
        os.utime(str(path), (mtime, mtime))
        return str(path)

    muxed = make("screen_2560x1440_20261214_070000_av.mp4", 3000)
    make("screen_2560x1440_20261214_070000_hl.mp4", 4000)      # 高亮副本不该被当成成片
    assert studio._latest_recording() == muxed

    # 原文件还在时（保留原始文件）：选较新的那份（合流版比原文件新）
    raw = make("screen_2560x1440_20261214_080000.mp4", 5000)
    newer_av = make("screen_2560x1440_20261214_080000_av.mp4", 6000)
    assert studio._latest_recording() == newer_av

    # 只有高亮副本：不冒充成片
    os.remove(muxed)
    os.remove(raw)
    os.remove(newer_av)
    assert studio._latest_recording() == ""
    root.update()


def test_file_dialogs_start_in_the_last_used_folder(studio_app, monkeypatch, tmp_path):
    """转写选文件从上次用过的目录开始；选完把新目录记进设置。

    证据文件常集中在同一个共享目录里，每次从系统默认目录翻起很费事。
    """
    import os

    import lqa_studio as L

    studio, root = studio_app
    media = tmp_path / "media"
    media.mkdir()
    clip = media / "a.wav"
    clip.write_bytes(b"RIFF")
    studio.st["last_media_dir"] = str(media)

    seen = []

    def open_one(**kwargs):
        seen.append(kwargs)
        return str(clip)

    monkeypatch.setattr(L.filedialog, "askopenfilename", open_one)
    monkeypatch.setattr(studio, "_start_single_transcribe", lambda path: None)
    studio.pick_file()
    assert os.path.normcase(seen[-1]["initialdir"]) == os.path.normcase(str(media))

    other = tmp_path / "other"
    other.mkdir()
    clip2 = other / "b.mp4"
    clip2.write_bytes(b"x")
    monkeypatch.setattr(L.filedialog, "askopenfilenames", lambda **k: (str(clip2),))
    monkeypatch.setattr(studio, "_batch_reuse_choice", lambda files: None)   # 用户随后取消
    studio._trans_busy = False
    studio._batch_transcribe()
    assert studio.st.get("last_media_dir") == str(other), studio.st.get("last_media_dir")
    assert studio._trans_busy is False

    pack_dir = tmp_path / "pack"
    pack_dir.mkdir()
    studio.st["langpack_db"] = str(pack_dir / "lp.db")
    lang_seen = []
    monkeypatch.setattr(L.filedialog, "askopenfilename",
                        lambda **k: lang_seen.append(k) or "")
    studio.pick_langdb()
    assert os.path.normcase(lang_seen[-1]["initialdir"]) == os.path.normcase(str(pack_dir))
    root.update()


def test_history_sort_menu_offers_name_order(studio_app):
    """历史页排序多了「按名称」：时间/大小/名称三档各自映射到查询参数。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("history")
    root.update()
    values = list(studio.cb_hist_order.cget("values"))
    assert L.t("label_sort_name") in values, values
    for label, expected in ((L.t("label_sort_name"), "name"),
                            (L.t("label_sort_size"), "size"),
                            (L.t("label_sort_time"), "created")):
        studio.cb_hist_order.set(label)
        assert studio._hist_filters()[4] == expected, (label, studio._hist_filters())
    root.update()


def test_video_stop_toast_waits_for_the_mux(studio_app, monkeypatch, tmp_path):
    """有声录屏：停止时只说「正在合成」，别报那个随后会被清掉的 raw 文件名。"""
    import io
    import queue as _q
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    raw = tmp_path / "screen_raw.mp4"
    raw.write_bytes(b"x" * 4096)
    wav = tmp_path / "take.wav"
    wav.write_bytes(b"RIFF")
    studio.video_path = str(raw)
    studio.cap_path = str(wav)
    studio.cap = SimpleNamespace(capturing=True, frames=100, stop=lambda: True)
    studio.video = SimpleNamespace(stdin=io.BytesIO(), wait=lambda timeout=15: 0)
    studio._video_stop_job = None
    studio._click_stop = None
    mux_calls = []
    monkeypatch.setattr(studio, "_mux", lambda *a, **k: mux_calls.append(a))

    studio.stop_video()
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    toasts = [val for kind, val in messages if kind == "toast"]
    assert (L.t("msg_video_stopping"), "ok") in toasts, toasts
    assert not any("screen_raw" in text for text, _kind in toasts), toasts
    assert mux_calls, "有声录屏停止后应进入合流"
    root.update()


def test_mux_success_toast_names_the_final_file(studio_app, monkeypatch, tmp_path):
    """合成成功时 toast 报成片名与大小：用户照着这个名字去文件夹找。"""
    import os
    import queue as _q
    from types import SimpleNamespace

    import lqa_studio as L

    studio, root = studio_app
    studio.q = _q.Queue()
    vid = tmp_path / "take.mp4"
    vid.write_bytes(b"x" * 10)
    wav = tmp_path / "take.wav"
    wav.write_bytes(b"RIFF")
    studio.video_path = str(vid)
    cap = SimpleNamespace(frames=100, stop=lambda: True)

    def fake_run(cmd, **kwargs):
        with open(cmd[-1], "wb") as fh:
            fh.write(b"y" * 2048)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(L, "run_hidden", fake_run)
    monkeypatch.setattr(L.history, "relocate_video", lambda *a: True)
    monkeypatch.setattr(studio, "_hist_check_write", lambda: None)

    out, indexed = studio._mux_recording(cap, str(vid), str(wav))
    assert indexed is True, out
    assert out.endswith("_av.mp4"), out
    messages = []
    while not studio.q.empty():
        messages.append(studio.q.get_nowait())
    toasts = [val for kind, val in messages if kind == "toast"]
    expected = L.t("msg_video_saved") % (os.path.basename(out),
                                        "（%s）" % L.human_size(2048))
    assert (expected, "ok") in toasts, toasts
    root.update()


def test_pasted_folder_or_non_media_gets_a_clear_message(studio_app, tmp_path, monkeypatch):
    """粘贴的是文件夹或图片：先说清不能转写，别让它走到「解码失败或无音轨」。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("text")
    root.update()
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    started = []
    monkeypatch.setattr(studio, "_start_single_transcribe", lambda path: started.append(path))

    folder = tmp_path / "evidence"
    folder.mkdir()
    studio.var_path.set(str(folder))
    studio.run_pasted()
    assert shown and shown[-1] == (L.t("msg_path_is_dir") % L.shorten(str(folder), 42), "warn"), shown

    png = tmp_path / "shot.png"
    png.write_bytes(b"x")
    shown.clear()
    studio.var_path.set(str(png))
    studio.run_pasted()
    expected = L.t("msg_path_not_media") % (L.shorten("shot.png", 30), ".png")
    assert shown and shown[-1] == (expected, "warn"), shown

    wav = tmp_path / "ok.wav"
    wav.write_bytes(b"RIFF")
    shown.clear()
    started.clear()
    studio.var_path.set(str(wav))
    studio.run_pasted()
    assert started == [str(wav)], started
    assert not shown, shown
    root.update()


def test_audio_page_open_dir_recreates_missing_folder(studio_app, tmp_path, monkeypatch):
    """录音页「打开目录」与截图页一致：目录被删了先建回来，而不是报「路径不存在」。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()

    def walk(widget):
        for child in widget.winfo_children():
            yield child
            for sub in walk(child):
                yield sub

    folder = tmp_path / "audio_out"
    studio.out_audio = str(folder)
    assert not folder.exists()
    opened = []
    monkeypatch.setattr(studio, "_open_any",
                        lambda path, reveal=False: opened.append(str(path)) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    button = next(w for w in walk(studio.pages["audio"])
                  if getattr(w, "_text", "") == L.t("btn_open_dir") and hasattr(w, "_cmd"))
    button._cmd()
    assert folder.is_dir(), "目录应被重建"
    assert opened and opened[-1] == str(folder), opened
    assert any(kind == "ok" for _text, kind in shown), shown
    root.update()


def test_clear_ledger_failure_says_what_happened(studio_app, monkeypatch):
    """清空判读台账失败说「清台账失败」：以前借的是「导出失败：clear judgments failed」。"""
    import lqa_studio as L

    studio, root = studio_app
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    monkeypatch.setattr(L.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(L.history, "clear_judgments", lambda: -1)

    assert studio._clear_ledger() == -1
    assert shown and shown[-1] == (L.t("msg_ledger_clear_fail"), "err"), shown
    root.update()


def test_area_shot_uses_the_window_captured_before_the_overlay(studio_app, monkeypatch):
    """区域截图报告里的「窗口」要是覆盖层出现前的前台窗口，不能变成 LQA Studio。"""
    from PIL import Image

    studio, root = studio_app
    captured = []
    monkeypatch.setattr(studio, "_save_shot",
                        lambda img, tag="", **kw: captured.append((img.size, tag, kw)) or "x")

    studio._save_area_shot(Image.new("RGB", (100, 100)), (10, 10, 40, 30), "Game.exe")
    assert captured and captured[-1][1] == "_area", captured
    assert captured[-1][0] == (30, 20), captured
    assert captured[-1][2] == {"window_title": "Game.exe"}, captured
    root.update()


def test_transcript_dropdown_scans_with_scandir(studio_app, tmp_path, monkeypatch):
    """「历史稿」下拉按 scandir 扫目录：不该再对每个 txt 单开一次 getmtime。

    2000 份转写稿实测 105ms → 8ms；这个列表在搜索框每敲一个字时都会重扫。
    """
    import os

    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    for i, name in enumerate(("a", "b", "c")):
        path = tmp_path / (name + ".txt")
        path.write_text("稿件 " + name, encoding="utf-8")
        os.utime(str(path), (1000 + i, 1000 + i))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("不该再逐文件调 os.path.getmtime")

    monkeypatch.setattr(L.os.path, "getmtime", forbidden)
    studio._load_hist_txt_list()
    assert list(studio.cb_hist_txt["values"]) == ["c.txt", "b.txt", "a.txt"], \
        studio.cb_hist_txt["values"]
    assert studio._hist_txt_paths[0].endswith("c.txt")
    root.update()


def test_video_ready_points_the_file_label_at_the_final_name(studio_app, tmp_path):
    """合成完成：录屏页「文件」行改写成成片名与大小，不再写着被清掉的 raw。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("screen")
    root.update()
    final = tmp_path / "screen_x_av.mp4"
    final.write_bytes(b"x" * 2048)
    studio.video_path = str(final)
    studio._handle(("video_ready", (str(tmp_path / "screen_x.mp4"), str(final), None)))
    label = studio.lb_vpath.cget("text")
    assert label.startswith("screen_x_av.mp4"), label
    assert L.human_size(2048) in label, label

    # 已经开始录下一段：旧那段的 video_ready 不能改新一段的文件行
    studio.video_path = str(tmp_path / "next.mp4")
    studio.lb_vpath.configure(text="next.mp4 · 1.0 KB")
    studio._handle(("video_ready", (str(tmp_path / "screen_x.mp4"), str(final), None)))
    assert studio.lb_vpath.cget("text") == "next.mp4 · 1.0 KB"
    root.update()


def test_transcribe_page_language_choice_is_remembered(studio_app, monkeypatch):
    """在转写页改了语种：写回设置、设置页同一项跟着变，并落盘（以前重建就丢）。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("text")
    root.update()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio.cb_tlang.set("zh")
    studio.cb_tlang.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["lang"] == "zh", studio.st["lang"]
    assert studio.cb_lang.get() == "zh"
    studio._flush_save_soon()
    assert saved and saved[-1]["lang"] == "zh", saved
    root.update()


def test_screen_page_fps_and_quality_persist_immediately(studio_app, monkeypatch):
    """录屏页的帧率与质量改完就落盘：以前只在「设置→保存设置」时才写回。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("screen")
    root.update()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio.cb_fps.set("60")
    studio.cb_fps.event_generate("<<ComboboxSelected>>")
    studio.cb_quality.set(L.quality_label("high"))
    studio.cb_quality.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["fps"] == 60, studio.st["fps"]
    assert studio.st["video_quality"] == "high", studio.st["video_quality"]
    studio._flush_save_soon()
    assert saved and saved[-1]["fps"] == 60, saved
    assert saved[-1]["video_quality"] == "high", saved
    root.update()


def test_shot_delay_choice_is_remembered(studio_app, monkeypatch):
    """延时截图秒数选过要记住：以前每次重建界面/重启都回到 3 秒。"""
    import lqa_studio as L

    studio, root = studio_app
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio.cb_delay.set("10")
    studio.cb_delay.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["shot_delay"] == "10", studio.st["shot_delay"]
    studio._flush_save_soon()
    assert saved and saved[-1]["shot_delay"] == "10", saved

    studio._rebuild_ui()
    root.update()
    assert studio.cb_delay.get() == "10", studio.cb_delay.get()
    root.update()


def test_audio_device_choice_is_remembered(studio_app, monkeypatch):
    """选过的录音端点要记住；设备不在了回到自动，选回自动就清空记忆。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio.st["audio_device"] = "Headphones"
    studio._set_endpoints([(0, "Speakers"), (1, "Headphones")])
    assert studio.cb_adev.get() == "Headphones", studio.cb_adev.get()

    studio.cb_adev.set("Speakers")
    studio.cb_adev.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["audio_device"] == "Speakers"
    studio._flush_save_soon()
    assert saved and saved[-1]["audio_device"] == "Speakers", saved

    studio.cb_adev.set(L.t("label_endpoint_auto"))
    studio.cb_adev.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio.st["audio_device"] == ""

    studio.st["audio_device"] = "GoneDevice"
    studio._set_endpoints([(0, "Speakers")])
    assert studio.cb_adev.get() == L.t("label_endpoint_auto")
    root.update()


def test_history_stats_merge_legacy_screen_into_video(studio_app, tmp_path):
    """统计行里老库 kind='screen' 与新库 'video' 都算录屏，别出现两段「录屏」。"""
    import index as history
    import lqa_studio as L

    studio, root = studio_app
    studio.select("history")
    root.update()
    for name, kind in (("old.mp4", "screen"), ("new.mp4", "video")):
        path = tmp_path / name
        path.write_bytes(b"x")
        history.add(kind, str(path))
    studio._refresh_hist_stats()
    text = studio.lb_hist_stats.cget("text")
    label = L.t("nav_screen")
    assert text.count(label) == 1, text
    assert ("%s 2" % label) in text, text
    root.update()


def test_retranscribe_respects_busy_and_the_stop_button(studio_app, monkeypatch, tmp_path):
    """录音页「重新转写」：忙时拒绝连点/并发，且转写页的「停止」能停掉它。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio._audio_paths = [str(tmp_path / "a.wav")]
    studio.audio_list.delete(0, "end")
    studio.audio_list.insert("end", "a.wav")
    studio.audio_list.selection_set(0)

    started = []

    class _FakeThread:
        def __init__(self, target=None, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            started.append((self.target, self.args))

    monkeypatch.setattr(L.threading, "Thread", _FakeThread)
    studio._trans_busy = False
    studio._retranscribe_selected()
    assert studio._trans_busy is True and len(started) == 1

    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio._retranscribe_selected()
    assert len(started) == 1, "忙时不该再起一条转写线程"
    assert shown and shown[-1] == (L.t("msg_transcribe_busy"), "warn"), shown

    # 「停止」设的是同一份取消事件，转写收尾会把忙标记清掉
    studio.stop_transcribe()
    assert studio._trans_cancel.is_set()
    seen = {}
    monkeypatch.setattr(studio, "_transcribe",
                        lambda path, sink, **kw: seen.update(path=path, sink=sink, kw=kw))
    target, args = started[0]
    target(*args)
    assert seen == {"path": str(tmp_path / "a.wav"), "sink": "log_a",
                    "kw": {}}, seen
    assert studio._trans_busy is False
    root.update()


def test_theme_rebuild_keeps_the_audio_transcript(studio_app, tmp_path):
    """换主题/语言重建界面：录音页右边正在看的稿子要放回去，不回到占位符。"""
    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    (tmp_path / "take_a.wav").write_bytes(b"RIFF" + b"\0" * 32)
    txt = tmp_path / "take_a.txt"
    txt.write_text("稿件 A", encoding="utf-8")
    studio._load_audio_list()
    studio._show_audio_txt(str(txt))
    studio._audio_txt_path = str(txt)

    studio._rebuild_ui()
    root.update()
    root.update()
    assert "稿件 A" in studio.txt_a.get("1.0", "end"), studio.txt_a.get("1.0", "end")
    assert studio.cb_hist_txt.get() == "take_a.txt", studio.cb_hist_txt.get()
    sel = studio.audio_list.curselection()
    assert sel and studio._audio_paths[sel[0]].endswith("take_a.wav"), sel
    root.update()


def test_settings_save_and_import_sync_controls_on_other_pages(studio_app, monkeypatch):
    """设置页保存/导入配置后，转写页语种、延时秒数、录屏帧率/质量等控件要同步。"""
    import lqa_studio as L

    studio, root = studio_app
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    studio.select("text")
    root.update()

    studio.cb_lang.set("zh")
    studio.save_st()
    root.update()
    assert studio.st["lang"] == "zh"
    assert studio.cb_tlang.get() == "zh", studio.cb_tlang.get()

    msg = studio._apply_settings_dict(
        {"lang": "auto", "shot_delay": "10", "fps": 60, "video_quality": "high"},
        "msg_cfg_imported")
    assert msg is not None
    assert studio.cb_tlang.get() == "auto", studio.cb_tlang.get()
    assert studio.cb_delay.get() == "10", studio.cb_delay.get()
    assert studio.cb_fps.get() == "60", studio.cb_fps.get()
    assert studio.cb_quality.get() == L.quality_label("high"), studio.cb_quality.get()
    root.update()


def test_double_click_audio_transcript_opens_full_text_window(studio_app, monkeypatch):
    """录音稿只有右栏那么宽：双击或右键「全文」放到全文窗口里读。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    assert studio.txt_a.bind("<Double-Button-1>"), "没有绑定双击放大"
    labels = [label for label, _cmd in studio._audio_txt_menu_items()]
    assert L.t("btn_lang_read") in labels, labels

    calls = []
    monkeypatch.setattr(studio, "_text_window", lambda *a, **k: calls.append((a, k)))
    studio._enlarge_audio_txt()
    assert calls == [], "占位符时不该开窗口"

    studio.txt_a.configure(state="normal")
    studio.txt_a.delete("1.0", "end")
    studio.txt_a._ph = False
    studio.txt_a.insert("1.0", "[ 0.00- 1.00] 稿件 A\n第二句")
    studio.txt_a.configure(state="disabled")
    studio._enlarge_audio_txt()
    assert calls and "稿件 A" in calls[-1][0][1], calls
    assert calls[-1][1].get("reading") is True
    root.update()


def test_diarization_writes_speaker_labels_into_the_transcript(studio_app, tmp_path, monkeypatch):
    """开了说话人分离：说话人编号要写进 txt 正文，不只是日志里一行。"""
    from types import SimpleNamespace
    from unittest.mock import Mock

    import lqa_studio as L

    studio, root = studio_app
    studio.st["diarize"] = True
    studio.st["hf_token"] = "hf_test"
    studio.st["txt_out_dir"] = ""
    media = tmp_path / "syn.wav"
    monkeypatch.setattr(L, "decode_16k", lambda path, cancel: bytes(4 * L.SR16))
    model = Mock()
    model.transcribe.return_value = ([
        SimpleNamespace(start=1.0, end=2.5, text="hello"),
        SimpleNamespace(start=3.0, end=4.0, text="second line"),
    ], None)
    monkeypatch.setattr(studio, "_get_model", lambda name: model)
    monkeypatch.setattr(L, "plan_windows", lambda audio, **k: [(0, len(audio))])
    monkeypatch.setattr(L, "diarize_audio",
                        lambda path, token: [("SPEAKER_00", 0.0, 2.7), ("SPEAKER_01", 2.7, 5.0)])

    out = studio._transcribe(str(media), "log_t", quiet=True)
    assert out == str(media.with_suffix(".txt"))
    with open(out, encoding="utf-8") as fh:
        body = fh.read()
    assert "] 说话人 1: hello" in body, body
    assert "] 说话人 2: second line" in body, body
    root.update()


def test_lang_only_empty_switch_is_remembered(studio_app, monkeypatch):
    """「只看缺译」是最常用的一档筛选：拨过要写进设置，重建/重启后还在。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("lang")
    root.update()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio._on_lang_empty_toggle(True)
    root.update()
    assert studio.st["lang_only_empty"] is True
    studio._flush_save_soon()
    assert saved and saved[-1]["lang_only_empty"] is True, saved

    studio._rebuild_ui()
    root.update()
    assert studio.sw_lang_empty.get() is True, "重建界面后「只看缺译」应保持打开"
    studio._on_lang_empty_toggle(False)
    assert studio.st["lang_only_empty"] is False
    root.update()


def test_import_non_visual_settings_refreshes_the_settings_page(studio_app, tmp_path, monkeypatch):
    """导入只改非外观项（模型/帧率等）：设置页控件也要刷新，否则再点保存会盖回旧值。"""
    import json

    import lqa_studio as L

    studio, root = studio_app
    studio.select("settings")
    root.update()
    src = tmp_path / "cfg.json"
    src.write_text(json.dumps({"model": "small", "fps": 45, "shot_module": "M"}),
                   encoding="utf-8")
    monkeypatch.setattr(L.filedialog, "askopenfilename", lambda **k: str(src))
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)

    studio.import_settings()
    root.update()
    assert studio.st["model"] == "small"
    assert studio.cb_model.get() == "small", studio.cb_model.get()
    assert studio.cb_fps.get() == "45", studio.cb_fps.get()

    studio.save_st()
    root.update()
    assert saved and saved[-1]["model"] == "small", saved[-1].get("model")
    assert saved[-1]["fps"] == 45, saved[-1].get("fps")


def test_lang_column_filter_is_remembered(studio_app, monkeypatch):
    """「命中列」筛选写进设置：重启后保留；没输入关键词时选列不该弹提示。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("lang")
    root.update()
    saved = []
    monkeypatch.setattr(L, "save_settings", lambda s: saved.append(dict(s)) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    studio.var_lang.set("")
    studio.cb_lang_col.set(L.lang_col_label("en"))
    studio.cb_lang_col.event_generate("<<ComboboxSelected>>")
    root.update()
    assert studio._lang_col_sel == "en"
    assert studio.st["lang_col"] == "en"
    assert not shown, shown
    studio._flush_save_soon()
    assert saved and saved[-1]["lang_col"] == "en", saved

    studio._rebuild_ui()
    root.update()
    assert studio._lang_col_sel == "en"
    assert studio.cb_lang_col.get() == L.lang_col_label("en")
    root.update()


def test_enter_on_audio_list_opens_the_selected_recording(studio_app, tmp_path, monkeypatch):
    """录音列表按 Enter 打开选中那条（与历史列表一致，不必只能双击）。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    studio._audio_paths = [str(wav)]
    studio.audio_list.delete(0, "end")
    studio.audio_list.insert("end", "a.wav")
    studio.audio_list.selection_set(0)
    assert studio.audio_list.bind("<Return>"), "没有绑定 Enter"

    opened = []
    monkeypatch.setattr(studio, "_open_any",
                        lambda path, reveal=False: opened.append(str(path)) or True)
    assert studio._audio_open_key() == "break"
    assert opened == [str(wav)], opened

    # 没选中时按 Enter 不炸也不打开
    opened.clear()
    studio.audio_list.selection_clear(0, "end")
    assert studio._audio_open_key() == "break"
    assert opened == []
    root.update()


def test_audio_list_does_not_mark_empty_transcripts_as_transcribed(studio_app, tmp_path, monkeypatch):
    """0 字节的 txt 不算「✓已转写」：否则点开是空的，批量转写却又会重跑它。"""
    import lqa_studio as L

    studio, root = studio_app
    studio.select("audio")
    root.update()
    studio.out_audio = str(tmp_path)
    studio.st["txt_out_dir"] = ""
    wav = tmp_path / "take_a.wav"
    wav.write_bytes(b"RIFF" + b"\0" * 32)
    txt = tmp_path / "take_a.txt"
    txt.write_text("", encoding="utf-8")
    monkeypatch.setattr(studio.var_audio_q, "get", lambda: "")

    studio._load_audio_list()
    labels = [studio.audio_list.get(i) for i in range(studio.audio_list.size())]
    assert labels and L.t("msg_audio_transcribed_badge") not in labels[0], labels

    txt.write_text("[ 0.00- 1.00] hello", encoding="utf-8")
    studio._load_audio_list()
    labels = [studio.audio_list.get(i) for i in range(studio.audio_list.size())]
    assert L.t("msg_audio_transcribed_badge") in labels[0], labels
    root.update()


def test_recent_video_menu_copies_the_path(studio_app, monkeypatch, tmp_path):
    """「最近录像」菜单里可以直接复制成片路径（原来只有打开/打开目录/删除）。"""
    import lqa_studio as L

    studio, root = studio_app
    folder = tmp_path / "videos"
    folder.mkdir()
    studio.out_screen = str(folder)
    rec = folder / "screen_1_av.mp4"
    rec.write_bytes(b"x")

    items = studio._recent_video_menu_items(str(rec))
    labels = [label for label, _ in items]
    assert L.t("btn_copy_path") in labels, labels
    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    command = next(cmd for label, cmd in items if label == L.t("btn_copy_path"))
    command()
    assert copied == [str(rec)], copied
    assert shown and shown[-1] == (L.t("msg_path_copied"), "ok"), shown

    empty = studio._recent_video_menu_items("")
    assert len(empty) == 1 and empty[0][1] is None, empty
    root.update()


def test_lang_only_empty_lists_all_untranslated_without_keyword(studio_app, monkeypatch, tmp_path):
    """「只看缺译」打开后，不输关键词也应能列出库里全部缺译条目。

    以前空关键词一律弹「先输入关键词」，想清点整库还有多少没翻只能先随便搜个词。
    """
    import sqlite3

    import lqa_studio as L

    studio, root = studio_app
    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("1", "k1", "魔法技巧", "magic trick"),
        ("2", "k2", "城堡", ""),
        ("3", "k3", "普通物品", "   "),
    ])
    con.commit()
    con.close()
    monkeypatch.setattr(L, "save_settings", lambda s: True)
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))
    studio.st["langpack_db"] = str(db)
    studio.select("lang")
    root.update()

    studio.var_lang.set("")
    studio._do_lang_search()
    assert shown and shown[-1] == (L.tr("先输入关键词"), "warn"), shown
    assert studio._lang_rows == []

    studio._on_lang_empty_toggle(True)
    root.update()
    assert [r[1] for r in studio._lang_rows] == ["k2", "k3"], studio._lang_rows
    assert studio._lang_only is True
    assert L.t("msg_lang_no_empty") not in studio.txt_lang.get("1.0", "end")

    studio._on_lang_empty_toggle(False)
    root.update()
    assert studio._lang_rows == [], "关掉「只看缺译」且没有关键词时，旧的全部缺译列表应清掉"

    # 整库都翻完了：空关键词 + 只看缺译 → 明确说没有缺译条目，而不是「与「」匹配」
    done_db = tmp_path / "lp_done.db"
    con = sqlite3.connect(done_db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.execute("insert into lp values (?,?,?,?)", ("1", "k1", "魔法技巧", "magic trick"))
    con.commit()
    con.close()
    studio.st["langpack_db"] = str(done_db)
    studio._on_lang_empty_toggle(True)
    root.update()
    assert studio._lang_rows == []
    assert studio.txt_lang.get("1.0", "end").strip() == L.t("msg_lang_no_empty"), \
        studio.txt_lang.get("1.0", "end")


def test_gallery_copy_path_gives_feedback(studio_app, monkeypatch, tmp_path):
    """画廊右键「复制路径」以前静默复制：看不出成没成，剪贴板被占用也不提示。"""
    import lqa_studio as L

    studio, root = studio_app
    shot = tmp_path / "shot_1.png"
    shot.write_bytes(b"x")
    items = studio._gal_menu_items(str(shot))
    command = next(cmd for label, cmd in items if label == L.t("btn_copy_path"))
    shown = []
    monkeypatch.setattr(studio.toast, "show", lambda text, kind="ok": shown.append((text, kind)))

    copied = []
    monkeypatch.setattr(L, "copy_text", lambda text: copied.append(text) or True)
    command()
    assert copied == [str(shot)], copied
    assert shown and shown[-1] == (L.t("msg_path_copied"), "ok"), shown

    # 剪贴板被占用（copy_text 返回 False）：要报失败，不能假装成功
    monkeypatch.setattr(L, "copy_text", lambda text: False)
    command()
    assert shown[-1] == (L.t("msg_copy_failed"), "err"), shown
    root.update()
