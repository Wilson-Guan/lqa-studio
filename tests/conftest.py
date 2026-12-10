# -*- coding: utf-8 -*-
r"""测试隔离：绝不让用例写进仓库里的真实状态文件。

起因：2026-11-28 这一轮跑测试时，`index.add()` / `add_judgments()` 直接写
仓库根目录的 `history.db`，一次完整跑下来往真实历史里塞了 236 条指向
`%TEMP%\pytest-of-…` 的条目和 11560 行判读台账（已备份后清理）。
术语缓存/本地术语同理。这里统一重定向到每个用例自己的临时目录。
"""
import importlib
import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest


def _have_tool(cmd):
    try:
        return subprocess.run([cmd, "--version"], capture_output=True,
                              timeout=10).returncode == 0
    except Exception:
        return False


@pytest.fixture
def make_tk_root():
    """Only skip when Tk reports an unavailable display, not a broken runtime."""
    import tkinter as tk

    def create():
        try:
            return tk.Tk()
        except tk.TclError as error:
            reason = str(error).casefold()
            if reason.startswith(("no display name", "couldn't connect to display")):
                pytest.skip(f"Tk display unavailable: {error}")
            can_retry = reason == 'invalid command name "tcl_findlibrary"'
            if reason.startswith(("can't find a usable init.tcl", "can't find a usable tk.tcl",
                                  'couldn\'t read file "')):
                names = re.findall(r'couldn\'t read file "([^"\r\n]+)":', str(error))
                resources = [Path(name) for name in names]
                can_retry = bool(resources) and all(
                    path.is_file() and (path.suffix.lower() == ".tcl" or
                                        (path.suffix.lower() == ".msg" and
                                         path.parent.name.lower() == "msgs"))
                    for path in resources)
            if not can_retry:
                raise
            warnings.warn(f"Tk initialization: {error}; retrying once", RuntimeWarning,
                          stacklevel=2)
        return tk.Tk()

    return create


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "needs_ffmpeg: 用例会真的调 ffmpeg；没装就跳过")
    config.addinivalue_line(
        "markers", "needs_tesseract: 用例会真的调 tesseract；没装就跳过")


def pytest_runtest_setup(item):
    """没装 ffmpeg 就跳过标了 needs_ffmpeg 的用例。

    以前每个用例自己写一遍 `shutil.which("ffmpeg")` 判断，漏过一次就红一次
    （v1.8.244 就红在忘了加）。改成标记，写用例时只需 `@pytest.mark.needs_ffmpeg`。
    """
    if "needs_ffmpeg" in item.keywords and not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg 未安装（CI test job 不一定装）")
    if "needs_tesseract" in item.keywords and not _have_tool("tesseract"):
        pytest.skip("tesseract 未安装（CI test job 不一定装）")


@pytest.fixture(autouse=True)
def no_external_windows(monkeypatch):
    """任何用例都不许真的弹出资源管理器 / Finder / 浏览器窗口。

    起因：2026-12-04 一次完整跑测后桌面留下 10 个指向 `%TEMP%\\pytest-of-…` 的窗口
    （pytest-739/748/753/754/755，每次两个 test_diagnostics_*_s0）。原因是
    `_export_diagnostics()` 打包完会 `reveal_in_folder()`，而这两个用例只 patch 了
    `open_path`。这里在 osutil 层统一叫停，不靠每个用例自己记得。
    """
    monkeypatch.setenv("LQA_STUDIO_NO_OPEN", "1")


@pytest.fixture(autouse=True)
def isolate_state_files(tmp_path, monkeypatch):
    """把 index / terminology 的落盘路径全部指到 tmp_path。"""
    # settings.json / secrets.json 也是真实状态：用例里 save_settings() 一写就会
    # 覆盖主人的主题、路径、语言包。曾经就有一次跑测后 langpack_db 被写成
    # %TEMP%\pytest-of-… 里的三行测试库，界面「语言包条目 3 条」。
    utils = importlib.import_module("utils")
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    monkeypatch.setattr(utils, "SECRETS_PATH", str(tmp_path / "secrets.json"))
    # 设置读取的全局状态：上一个用例的「文件读不出来」不能漏给下一个
    monkeypatch.setattr(utils, "LAST_LOAD_ERROR", "")
    monkeypatch.setattr(utils, "LAST_LOAD_RESTORED", "")
    monkeypatch.setattr(utils, "LAST_LOAD_KEPT", "")

    index = importlib.import_module("index")
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "history.db"))
    monkeypatch.setattr(index, "LAST_REPAIR", "")
    monkeypatch.setattr(index, "LAST_WRITE_ERROR", "")
    monkeypatch.setattr(index, "_READY_PATH", None)

    try:
        terminology = importlib.import_module("terminology")
    except ImportError:      # 某些用例环境可能没有这个模块
        terminology = None
    if terminology is not None:
        monkeypatch.setattr(terminology, "CACHE_PATH", str(tmp_path / "terms_cache.json"))
        monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(tmp_path / "local_terms.json"))
        monkeypatch.setattr(terminology, "LAST_LOAD_ERROR", "")
        monkeypatch.setattr(terminology, "LAST_FETCH_ERROR", "")

    # 命令行退出码也是全局状态：用例里模拟失败动作不能漏给下一个
    try:
        studio = importlib.import_module("lqa_studio")
        monkeypatch.setitem(studio.CLI_EXIT, "code", 0)
    except ImportError:
        pass
    # 日志目录同理：以前用例把「synthetic OCR failure」「tesseract 未找到」
    # 直接写进仓库 logs/failures.log，真实自检里会看到一堆假失败。
    try:
        studio = importlib.import_module("lqa_studio")
        # 放在 tmp_path 的兄弟目录：不少用例会断言 tmp_path 里「只有我自己生成的文件」
        logs = tmp_path.parent / (tmp_path.name + "-logs")
        logs.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(studio, "LOG_DIR", str(logs))
        monkeypatch.setattr(utils, "LOGS_DIR", str(logs), raising=False)
    except ImportError:
        pass

    # 界面缩放是全局状态（T.scale），一个用例改完不能漏给下一个
    try:
        theme = importlib.import_module("theme")
    except ImportError:
        theme = None
    if theme is not None:
        theme.T.set_scale(1.0)
    yield
    if theme is not None:
        theme.T.set_scale(1.0)
