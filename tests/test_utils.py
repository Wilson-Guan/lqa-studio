# -*- coding: utf-8 -*-
"""核心纯函数单元测试。"""
import numpy as np

import subprocess

import utils
from utils import (human_size, normalize_quotes, word_diff, score_quotes,
                   segment_quotes, check_placeholders, plan_windows, unique_path,
                   clean_path, disk_free, grade_translation)


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"


def test_normalize_quotes():
    assert normalize_quotes("Hello, World!") == "hello world"
    assert normalize_quotes("<b>Bold</b> text") == "bold text"
    assert normalize_quotes("  Mixed   CASE  ") == "mixed case"


def test_word_diff():
    assert word_diff("new moon strike", "new moon strikes") == "~[strike→strikes]"
    assert word_diff("the quick fox", "the quick brown fox") == "+[brown]"
    assert word_diff("hello world here", "hello world") == "-[here]"
    assert word_diff("hello world", "hello world") == ""


def test_score_quotes():
    assert score_quotes("magic tricks", "magic tricks") == 1.0
    assert score_quotes("magic tricks", "completely different") < 0.3
    assert score_quotes("", "anything") == 0.0


def test_segment_quotes():
    sr = 16000
    audio = np.zeros(sr * 4, dtype="float32")
    t = np.arange(sr * 4) / sr
    audio += 0.3 * np.sin(2 * np.pi * 440 * t) * ((t > 0.5) & (t < 1.0))
    audio += 0.3 * np.sin(2 * np.pi * 440 * t) * ((t > 2.0) & (t < 2.6))
    segs = segment_quotes(audio)
    assert len(segs) == 2
    # 全静音应切 0 段
    assert segment_quotes(np.zeros(sr * 2, dtype="float32")) == []


def test_check_placeholders():
    assert check_placeholders("你好%s", "Hello %s") == ([], [])
    assert check_placeholders("第{0}章", "Chapter {1}") == (['{0}'], ['{1}'])
    assert check_placeholders("<color=red>红", "Red") == (['<color=red>'], [])
    assert check_placeholders("欢迎", "Welcome @Player") == ([], ['@Player'])


def test_plan_windows():
    sr = 16000
    short = np.zeros(sr * 10, dtype="float32")
    assert plan_windows(short) == [(0, sr * 10)]
    long_ = np.zeros(sr * 60, dtype="float32")
    wins = plan_windows(long_)
    assert len(wins) >= 2
    assert wins[0][0] == 0
    assert wins[-1][1] == sr * 60
    for (a, b), (c, d) in zip(wins, wins[1:]):
        assert b == c  # 首尾相接，无缝隙


def test_unique_path(tmp_path):
    p = str(tmp_path / "a.png")
    open(p, "w").write("x")
    assert unique_path(p) == str(tmp_path / "a-1.png")
    assert unique_path(str(tmp_path / "not_exist.png")) == str(tmp_path / "not_exist.png")


def test_clean_path():
    assert clean_path('"C:\\foo\\bar.png"') == "C:\\foo\\bar.png"
    assert clean_path("") == ""


def test_disk_free():
    v = disk_free(".")
    assert v is None or v > 0


def test_grade_translation():
    assert grade_translation(1.0) == (100, "可入库")
    assert grade_translation(0.8) == (80, "可接受")
    assert grade_translation(0.5) == (50, "需修")
    assert grade_translation(0.1) == (10, "致命")
    assert grade_translation(None) == (0, "致命")
    # 术语可疑扣分：0.9 * 100 - 10 = 80
    assert grade_translation(0.9, ["a→b"]) == (80, "可接受")


def test_tool_version_cached(monkeypatch):
    """ffmpeg -version 本机要 3.5 秒，结果必须缓存，否则每次开关于页都卡。"""
    calls = {"n": 0}

    class R:
        stdout = "ffmpeg version 9.9-test"
        returncode = 0

    def fake_run(cmd, **kw):
        calls["n"] += 1
        return R()

    utils._TOOL_VER_CACHE.clear()
    monkeypatch.setattr(subprocess, "run", fake_run)
    a = utils.tool_version(["ffmpeg", "-version"])
    b = utils.tool_version(["ffmpeg", "-version"])
    assert a == b and "9.9-test" in a
    assert calls["n"] == 1, "重复起子进程了"
    utils._TOOL_VER_CACHE.clear()


def test_tool_version_missing_tool(monkeypatch):
    def boom(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    utils._TOOL_VER_CACHE.clear()
    monkeypatch.setattr(subprocess, "run", boom)
    assert utils.tool_version(["nope-not-here", "-version"]) == ""
    utils._TOOL_VER_CACHE.clear()


def test_module_present_checks_without_importing():
    assert utils.module_present("json") is True
    assert utils.module_present("definitely_not_a_module_xyz") is False


def test_sanitize_settings_fixes_garbage():
    """settings.json 被手工改坏时不该让程序起不来。"""
    bad = {"fps": "abc", "out_root": 42, "theme": "rainbow", "win_w": "wide",
           "keep_raw_video": "yes", "beam_size": "many", "ui_lang": "xx"}
    clean, fixed = utils.sanitize_settings(bad)
    assert clean["fps"] == utils.default_settings()["fps"]
    assert isinstance(clean["out_root"], str) and clean["out_root"]
    assert clean["theme"] in ("dark", "light")
    assert clean["keep_raw_video"] is True            # "yes" 视为开
    assert isinstance(clean["beam_size"], int)
    assert clean["ui_lang"] in ("zh", "en", "ja", "ko")
    for key in ("fps", "out_root", "theme", "keep_raw_video", "beam_size", "ui_lang"):
        assert key in fixed, key


def test_sanitize_settings_keeps_valid_values():
    """默认值与合法自定义值都不能被误判为「需要修正」。"""
    defaults = utils.default_settings()
    clean, fixed = utils.sanitize_settings(defaults)
    assert fixed == []
    custom = dict(defaults)
    custom.update(fps=60, win_w=1400, win_h=900, theme="light",
                  keep_raw_video=True, ui_scale="1.25", ui_lang="en")
    clean, fixed = utils.sanitize_settings(custom)
    assert fixed == []
    assert clean["fps"] == 60 and clean["win_h"] == 900 and clean["theme"] == "light"


def test_load_settings_self_heals_file(tmp_path, monkeypatch):
    import json
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    path.write_text(json.dumps({"fps": "abc", "theme": "neon"}), encoding="utf-8")
    st = utils.load_settings()
    assert st["fps"] == utils.default_settings()["fps"]
    assert st["theme"] in ("dark", "light")
    # 坏字段被改回合法值写回文件，下次启动不再修
    assert json.loads(path.read_text(encoding="utf-8"))["fps"] == st["fps"]
    assert "fps" in utils.LAST_REPAIRS
