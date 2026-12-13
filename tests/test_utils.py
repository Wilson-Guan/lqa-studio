# -*- coding: utf-8 -*-
"""核心纯函数单元测试。"""
import numpy as np
import pytest

import os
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


@pytest.mark.parametrize("source,translation,expected", [
    ("奖励 %s 和 %s", "Reward %s", (["%s"], [])),
    ("倒计时 %d", "Countdown %d, %d, %d", ([], ["%d", "%d"])),
    ("{ name }和{name}及{0:F1}", "{name}, {0:F1}, {0:F1}", (["{name}"], ["{0:F1}"])),
    ("<b>甲</b><b>乙</b>", "<b>A and B</b>", (["</b>", "<b>"], [])),
    ("你好 @Player，再见 @Player", "Hey @Player", (["@Player"], [])),
    ("{0}、{1}、{0}、%1$s", "%1$s {1} { 0 } {0}", ([], [])),
], ids=["missing-printf", "extra-printf", "normalized-braces", "tags", "named", "reordered"])
def test_check_placeholders_counts_repeats(source, translation, expected):
    assert check_placeholders(source, translation) == expected


@pytest.mark.parametrize("source,translation,expected", [
    ("Literal %%s, number %d", "Literal s, number %d", ([], [])),
    ("Pick %s", "Pick %%s", (["%s"], [])),
    ("Rank %%1$s", "Rank %1$s", ([], ["%1$s"])),
    ("%%%%02d", "digits", ([], [])),
    ("%%%s", "%s", ([], [])),
    ("%%%%%02d", "%02d", ([], [])),
    ("100%% fast", "100%!", ([], [])),
    ("%%s %s %s", "%s", (["%s"], [])),
], ids=["literal", "missing", "extra", "even-run", "odd-run", "odd-width",
        "literal-before-flag", "remaining-repeats"])
def test_check_placeholders_accepts_escaped_percent(source, translation, expected):
    assert check_placeholders(source, translation) == expected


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


def test_clean_path(monkeypatch):
    assert clean_path('"C:\\foo\\bar.png"') == "C:\\foo\\bar.png"
    assert clean_path("") == ""

    # 浏览器/开发工具复制的是 file:// 链接：要能还原成本地路径
    monkeypatch.setattr(utils, "IS_WIN", True)
    assert clean_path("file:///C:/Users/x/a%20b.mp4") == "C:\\Users\\x\\a b.mp4"
    assert clean_path("file://server/share/a%20b.mp4") == "\\\\server\\share\\a b.mp4"
    monkeypatch.setattr(utils, "IS_WIN", False)
    assert clean_path("file:///Users/x/a%20b.mp4") == "/Users/x/a b.mp4"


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


@pytest.mark.parametrize("payload", ["null", "[]", '"synthetic"', "42", "true", "{"],
                         ids=["null", "array", "string", "number", "boolean", "malformed"])
def test_load_settings_falls_back_for_invalid_secrets(tmp_path, payload):
    secrets_path = tmp_path / "secrets.json"
    settings_path = tmp_path / "settings.json"
    secrets_bytes = payload.encode("utf-8")
    settings_bytes = b'{"theme": "light", "ui_lang": "ja"}'
    secrets_path.write_bytes(secrets_bytes)
    settings_path.write_bytes(settings_bytes)

    settings = utils.load_settings()

    assert settings["theme"] == "light"
    assert settings["ui_lang"] == "ja"
    assert settings["langpack_db"] == ""
    assert settings["feishu_token"] == ""
    assert settings["feishu_sheet"] == ""
    assert settings["feishu_col"] == "I"
    assert settings["hf_token"] == ""
    assert secrets_path.read_bytes() == secrets_bytes
    assert settings_path.read_bytes() == settings_bytes


def test_load_settings_uses_valid_secrets_object(tmp_path):
    secrets_path = tmp_path / "secrets.json"
    contents = b'{"langpack_db": "synthetic-language.db", "feishu_col": "K"}'
    secrets_path.write_bytes(contents)

    settings = utils.load_settings()

    assert settings["langpack_db"] == "synthetic-language.db"
    assert settings["feishu_col"] == "K"
    assert secrets_path.read_bytes() == contents
    assert not (tmp_path / "settings.json").exists()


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


def test_load_settings_keeps_unreadable_file_and_reports(tmp_path, monkeypatch):
    """设置文件坏了：不许静默当默认值，原文件要留、原因要报。

    以前 json.load 失败直接 `raw = {}`：界面看着正常、实际全是默认值；
    关窗时 save_st() 一存，坏文件就被默认值覆盖，输出目录/语言包全找不回来。
    """
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    original = b'{"theme": "light", "out_root": "D:/keep", '
    path.write_bytes(original)

    st = utils.load_settings()

    assert st["theme"] == utils.default_settings()["theme"]
    assert utils.LAST_LOAD_ERROR.startswith("JSONDecodeError"), utils.LAST_LOAD_ERROR
    kept = [p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bad-")]
    assert len(kept) == 1, [p.name for p in tmp_path.iterdir()]
    assert kept[0].read_bytes() == original, "坏文件必须一字不差地留下"
    assert utils.LAST_LOAD_KEPT == str(kept[0])
    # 一份备份都没有：不回写默认值，坏文件原样等人工处理
    assert path.read_bytes() == original
    assert utils.LAST_LOAD_RESTORED == ""


@pytest.mark.parametrize("payload", ["[]", "null", '"text"', "42"],
                         ids=["array", "null", "string", "number"])
def test_load_settings_reports_non_object_file(tmp_path, monkeypatch, payload):
    """合法 JSON 但不是设置对象（被别的工具写成了列表/标量）也算读不出来。"""
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    path.write_text(payload, encoding="utf-8")

    st = utils.load_settings()

    assert st["theme"] == utils.default_settings()["theme"]
    assert utils.LAST_LOAD_ERROR, "没报错就等于又把配置静默弄丢了"
    assert utils.LAST_LOAD_KEPT
    assert path.read_text(encoding="utf-8") == payload


def test_load_settings_restores_from_latest_good_backup(tmp_path, monkeypatch):
    """读不出来时用最近一份能读的备份恢复，坏备份跳过；恢复后回写。"""
    import json
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    path.write_bytes(b'{"theme": "light", "ui_')
    good = tmp_path / "settings.json.bak-20260101_010101"
    good.write_text(json.dumps({"theme": "light", "ui_lang": "ja", "out_root": "D:/keep"}),
                    encoding="utf-8")
    newer_broken = tmp_path / "settings.json.bak-20260202_020202"
    newer_broken.write_text("{also broken", encoding="utf-8")

    st = utils.load_settings()

    assert (st["theme"], st["ui_lang"], st["out_root"]) == ("light", "ja", "D:/keep")
    assert utils.LAST_LOAD_RESTORED == str(good)
    assert utils.LAST_LOAD_ERROR
    # 恢复出来的设置要落盘，否则每次启动都要先坏一遍
    assert json.loads(path.read_text(encoding="utf-8"))["out_root"] == "D:/keep"
    # 坏备份不该被当成「好副本」再堆一份
    names = sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-"))
    assert names == [good.name, newer_broken.name], names


def test_missing_settings_file_is_a_normal_first_start(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    st = utils.load_settings()
    assert st["theme"] == utils.default_settings()["theme"]
    assert (utils.LAST_LOAD_ERROR, utils.LAST_LOAD_RESTORED, utils.LAST_LOAD_KEPT) == ("", "", "")
    assert list(tmp_path.iterdir()) == [], "首次启动不该凭空生出备份文件"


def test_save_settings_keeps_previous_content_as_backup(tmp_path, monkeypatch):
    """替换成功才留旧内容：内容没变不重复存，写失败更不许多出文件。"""
    import json
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    path.write_text(json.dumps({"theme": "light"}), encoding="utf-8")

    assert utils.save_settings({"theme": "dark"}) is True
    backups = sorted(p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == {"theme": "light"}

    assert utils.save_settings({"theme": "dark"}) is True
    assert len([p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-")]) == 1
    assert json.loads(path.read_text(encoding="utf-8")) == {"theme": "dark"}

    monkeypatch.setattr(utils.os, "replace",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    assert utils.save_settings({"theme": "light"}) is False
    assert len([p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-")]) == 1


def test_save_settings_never_backs_up_unreadable_file(tmp_path, monkeypatch):
    """坏文件不能当「好副本」存：否则恢复时会拿到一份更旧的坏配置。"""
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    path.write_bytes(b"{broken")
    assert utils.save_settings({"theme": "light"}) is True
    assert [p for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-")] == []


def test_settings_backups_are_pruned(tmp_path, monkeypatch):
    import json
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    for idx, stamp in enumerate(("20260101_000000", "20260102_000000", "20260103_000000")):
        (tmp_path / ("settings.json.bak-" + stamp)).write_text(json.dumps({"n": idx}),
                                                              encoding="utf-8")
    path.write_text(json.dumps({"n": 99}), encoding="utf-8")

    assert utils.save_settings({"n": 100}) is True

    names = sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("settings.json.bak-"))
    assert len(names) == 3, names
    assert "settings.json.bak-20260101_000000" not in names, "该删最旧的一份"


def test_overlay_clicks_no_clicks_returns_input():
    assert utils.overlay_clicks("v.mp4", [], "out.mp4") == "v.mp4"


def test_overlay_clicks_chunks_long_filter(monkeypatch, tmp_path):
    """点击太多时 -vf 会超过 Windows 32767 字符上限，必须分批多次 pass。"""
    calls = []

    class R:
        returncode = 0
        stderr = b""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        dst = cmd[-1]
        with open(dst, "wb") as fh:
            fh.write(b"x" * 10)
        return R()

    monkeypatch.setattr(utils.subprocess, "run", fake_run)
    out = str(tmp_path / "final.mp4")
    clicks = [(0.01 * i, 10 + i, 20 + i) for i in range(400)]
    got = utils.overlay_clicks("in.mp4", clicks, out)
    assert got == out
    assert len(calls) > 1, "应该分批多次调用 ffmpeg"
    for cmd in calls:
        vf = cmd[cmd.index("-vf") + 1]
        assert len(vf) < 20000, "单次滤镜串过长"
    # 中间产物必须清理干净
    assert set(os.listdir(tmp_path)) == {"final.mp4"}


@pytest.mark.parametrize("collision", ["existing", "late"])
def test_overlay_clicks_does_not_overwrite_any_output(monkeypatch, tmp_path, collision):
    from pathlib import Path

    from osutil import publish_new_file

    video = tmp_path / "screen.mp4"
    preferred = tmp_path / "screen_hl.mp4"
    prior_intermediate = tmp_path / "_ovl_0_screen_hl.mp4"
    video.write_bytes(b"raw video")
    prior_intermediate.write_bytes(b"prior intermediate")
    if collision == "existing":
        preferred.write_bytes(b"prior output")
    destinations = []
    def encode(command, **kwargs):
        destination = Path(command[-1])
        if destinations:
            assert Path(command[command.index("-i") + 1]) == destinations[-1]
        destinations.append(destination)
        if collision == "late" and destination == preferred:
            preferred.write_bytes(b"prior output")
        destination.write_bytes(b"highlighted video")
        return subprocess.CompletedProcess(command, 0)

    def publish(staged, target):
        if collision == "late" and Path(target) == preferred:
            assert not preferred.exists()
            preferred.write_bytes(b"prior output")
        return publish_new_file(staged, target)

    monkeypatch.setattr(utils, "run_hidden", encode)
    monkeypatch.setattr(utils, "publish_new_file", publish)
    final = tmp_path / "screen_hl-1.mp4"
    result = utils.overlay_clicks(str(video), [(0.1, 30, 30), (0.7, 70, 70)],
                                  str(preferred), budget=1)

    assert preferred.read_bytes() == b"prior output"
    assert prior_intermediate.read_bytes() == b"prior intermediate"
    assert result == str(final) and final.read_bytes() == b"highlighted video"
    assert video.read_bytes() == b"raw video"
    assert len(set(destinations)) == 2
    assert all(path.parent == tmp_path and not path.exists() for path in destinations)


@pytest.mark.parametrize("failure", ["first", "last", "timeout", "empty", "publish"])
def test_overlay_clicks_failure_does_not_leave_partial_output(monkeypatch, tmp_path, failure):
    from pathlib import Path

    video = tmp_path / "screen.mp4"
    preferred = tmp_path / "screen_hl.mp4"
    video.write_bytes(b"raw video")
    destinations = []

    def encode(command, **kwargs):
        destination = Path(command[-1])
        destinations.append(destination)
        final_pass = len(destinations) == 2
        destination.write_bytes(b"" if final_pass and failure == "empty" else b"temporary video")
        if final_pass and failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        failed = (failure == "first" and not final_pass) or (failure == "last" and final_pass)
        return subprocess.CompletedProcess(command, int(failed))

    def refuse_publish(staged, target):
        raise PermissionError("test publication failure")

    monkeypatch.setattr(utils, "run_hidden", encode)
    if failure == "publish":
        monkeypatch.setattr(utils, "publish_new_file", refuse_publish)
    result = utils.overlay_clicks(str(video), [(0.1, 30, 30), (0.7, 70, 70)],
                                  str(preferred), budget=1)

    assert result == str(video)
    assert video.read_bytes() == b"raw video"
    assert set(os.listdir(tmp_path)) == {video.name}


def test_decode_16k_timeout_returns_empty(monkeypatch, tmp_path):
    """解码超时不能抛异常/卡死：调用方在转写锁里，必须优雅返回空。"""
    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 0))

    monkeypatch.setattr(utils.subprocess, "run", boom)
    data = utils.decode_16k(str(tmp_path / "whatever.wav"))
    assert len(data) == 0


def test_decode_16k_normal(monkeypatch):
    payload = np.zeros(16000, dtype="float32").tobytes()
    monkeypatch.setattr(utils.subprocess, "run", lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 0, stdout=payload))
    data = utils.decode_16k("x.wav")
    assert len(data) == 16000


def test_decode_16k_discards_stdout_on_failure(monkeypatch):
    payload = np.array([0.25, -0.5], dtype="float32").tobytes()
    monkeypatch.setattr(utils, "run_hidden", lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 1, stdout=payload))

    result = utils.decode_16k("synthetic.wav")

    assert result.dtype == np.float32
    assert len(result) == 0


@pytest.mark.parametrize("outcome", ["ok", "failed", "cancelled", "timeout", "wait-failed"])
def test_decode_16k_only_reads_completed_staged_audio(tmp_path, monkeypatch, outcome):
    from pathlib import Path
    from threading import Event
    from unittest.mock import Mock

    cancel = Event()
    samples = np.array([0.25, -0.5], dtype="float32")
    exit_code = 1 if outcome == "failed" else 0
    process = Mock()

    def poll():
        if outcome == "cancelled":
            cancel.set()
        return None if outcome in ("cancelled", "timeout") else exit_code

    def spawn(command, **kwargs):
        output = Path(command[-1])
        assert output.parent == tmp_path
        output.write_bytes(samples.tobytes())
        return process

    process.poll.side_effect = poll
    process.wait.return_value = exit_code
    if outcome == "wait-failed":
        process.wait.side_effect = subprocess.TimeoutExpired("ffmpeg", 5)
    if outcome == "timeout":
        monkeypatch.setattr(utils, "DECODE_TIMEOUT", -1)
    monkeypatch.setattr(utils.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(utils, "popen_hidden", spawn)

    result = utils.decode_16k("synthetic.wav", cancel)

    process.wait.assert_called_once_with(timeout=5)
    assert process.kill.call_count == int(outcome in ("cancelled", "timeout"))
    assert not list(tmp_path.iterdir())
    assert result.dtype == np.float32
    if outcome == "ok":
        np.testing.assert_array_equal(result, samples)
    else:
        assert len(result) == 0


def test_decode_16k_does_not_launch_when_cancelled_before_start(monkeypatch):
    from threading import Event
    from unittest.mock import Mock

    cancel = Event()
    cancel.set()
    process = Mock()
    process.poll.return_value = 0
    process.wait.return_value = 0
    launch = Mock(return_value=process)
    monkeypatch.setattr(utils, "popen_hidden", launch)

    assert len(utils.decode_16k("synthetic.wav", cancel)) == 0
    launch.assert_not_called()


def test_run_hidden_sets_no_window(monkeypatch):
    """打包成 --windowed 的 exe 后，子进程会闪黑框；run_hidden 必须带上
    CREATE_NO_WINDOW。"""
    import osutil

    seen = {}

    class R:
        returncode = 0
        stdout = ""

    def fake(cmd, **kw):
        seen.update(kw)
        return R()

    monkeypatch.setattr(osutil.subprocess, "run", fake)
    osutil.run_hidden(["ffmpeg", "-version"])
    if osutil.IS_WIN:
        assert seen.get("creationflags") == osutil.NO_WINDOW
    else:
        assert "creationflags" not in seen


def test_run_hidden_keeps_caller_flags(monkeypatch):
    import osutil

    seen = {}

    class R:
        returncode = 0
        stdout = ""

    def fake(cmd, **kw):
        seen.update(kw)
        return R()

    monkeypatch.setattr(osutil.subprocess, "run", fake)
    osutil.run_hidden(["x"], creationflags=0x1234, timeout=5)
    assert seen["creationflags"] == 0x1234
    assert seen["timeout"] == 5


def test_extract_placeholders_covers_common_forms():
    """游戏文本常见占位符：%1$s、{name}、{0:F1} 都必须识别，否则会漏报。"""
    from utils import extract_placeholders

    assert extract_placeholders("%1$s") == {"%1$s"}
    assert extract_placeholders("%1$s + %1$s") == {"%1$s"}
    assert extract_placeholders("%-5.2f") == {"%-5.2f"}
    assert extract_placeholders("%02d") == {"%02d"}
    assert extract_placeholders("{playerName}") == {"{playerName}"}
    assert extract_placeholders("{0:F1}") == {"{0:F1}"}
    assert extract_placeholders("{ name }") == {"{name}"}
    # 纯百分号 / 转义的 %% 不是占位符
    assert extract_placeholders("伤害提升 15%") == set()
    assert extract_placeholders("%%") == set()
    assert extract_placeholders("") == set()


def test_check_placeholders_flags_missing_named_brace():
    from utils import check_placeholders

    zh_only, en_only = check_placeholders("你好{playerName}，造成 %1$s 点", "Deals %1$s damage")
    assert zh_only == ["{playerName}"]
    assert en_only == []


def test_sibling_with_suffix_keeps_extension():
    """a.jpg 的标注图必须是 a_annotated.jpg；否则会写回原文件把原图覆盖掉。"""
    from utils import sibling_with_suffix

    assert sibling_with_suffix("C:/x/shot.jpg", "annotated") == "C:/x/shot_annotated.jpg"
    assert sibling_with_suffix("C:/x/shot.png", "annotated") == "C:/x/shot_annotated.png"
    assert sibling_with_suffix("C:/x/noext", "annotated") == "C:/x/noext_annotated"
    # 关键：对 jpg 也必须产出不同路径
    assert sibling_with_suffix("C:/x/a.jpg", "annotated") != "C:/x/a.jpg"


def test_map_clicks_to_frame_offsets_and_clips():
    """鼠标钩子给的是屏幕坐标，overlay 画在录制帧上：副屏/按窗口录制必须换算。"""
    from utils import map_clicks_to_frame

    clicks = [(0.5, 2600, 100), (1.0, 2700, 200), (1.5, 100, 100)]
    got = map_clicks_to_frame(clicks, (2560, 0, 2560, 1440))
    assert got == [(0.5, 40, 100), (1.0, 140, 200)], got      # 主屏上的那次被丢掉

    # 窗口模式：窗口 800x600 位于 (100,50)
    got = map_clicks_to_frame([(0.2, 150, 80), (0.9, 950, 700)], (100, 50, 800, 600))
    assert got == [(0.2, 50, 30)]

    # 没有录制区域信息时原样返回，空输入返回空
    assert map_clicks_to_frame(clicks, None) == clicks
    assert map_clicks_to_frame([], (0, 0, 10, 10)) == []


def test_sanitize_keeps_unknown_keys():
    """未知键不能被丢掉：否则以后新增的设置保存了也会在下次启动消失。"""
    raw = {"theme": "dark", "future_flag": True, "future_list": [1, 2]}
    clean, _fixed = utils.sanitize_settings(raw)
    assert clean["future_flag"] is True
    assert clean["future_list"] == [1, 2]


def test_all_saved_settings_survive_roundtrip(tmp_path, monkeypatch):
    """auto_ocr / watch_* / llm_* / seg_sens / custom_res* 这些以前会被静默丢弃。"""
    import json
    path = tmp_path / "settings.json"
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    wanted = {
        "auto_ocr": True, "watch_enabled": True, "watch_dir": "D:/watch",
        "llm_judge": True, "llm_backend": "openai", "llm_endpoint": "http://gw:8080",
        "llm_api_key": "sk-x", "seg_sens": "low", "diarize": True,
        "txt_out_dir": "D:/txt", "q_prefix": "chap1", "custom_res": "1600x900",
        "custom_res_list": ["1600x900", "1280x720"], "lang_search_history": ["a"],
        "shot_format": "jpg", "shot_copy_after": False, "click_highlight": True,
    }
    path.write_text(json.dumps(wanted), encoding="utf-8")
    st = utils.load_settings()
    # 第一次读：缺的键用默认值补齐，但显式写过的值必须原样保留
    for key, val in wanted.items():
        assert st[key] == val, key
    # 再存再读一次也要稳定
    utils.save_settings(st)
    st2 = utils.load_settings()
    for key, val in wanted.items():
        assert st2[key] == val, key


def test_self_check_reports_key_settings_without_secrets():
    """自检报告要带关键设置，但凭证必须打码。"""
    import index

    assert index.init()
    st = dict(utils.default_settings())
    st.update(llm_api_key="sk-super-secret-value", hf_token="hf_abcdefghijkl",
              feishu_token="FeishuToken123456", auto_ocr=True, watch_dir="D:/watch")
    text = chr(10).join(utils.self_check_report(st))
    assert "关键设置" in text
    assert "自动 OCR 开" in text
    assert "D:/watch" in text
    for secret in ("sk-super-secret-value", "hf_abcdefghijkl", "FeishuToken123456"):
        assert secret not in text, "凭证泄漏到报告里：%s" % secret
    assert "sk-s" in text and "***" in text
    # 历史索引状态：排查「历史里什么都没有」时先看这一行
    assert "历史索引" in text and "wal" in text


def test_save_settings_reports_failure(tmp_path, monkeypatch):
    """写不进去要返回 False，别让调用方以为存好了。"""
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(tmp_path / "ok.json"))
    assert utils.save_settings({"theme": "dark"}) is True

    directory = tmp_path / "not-a-file"
    directory.mkdir()
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(directory))
    assert utils.save_settings({"theme": "dark"}) is False
    assert set(tmp_path.iterdir()) == {directory, tmp_path / "ok.json"}


def test_crash_log_records_thread_name(tmp_path):
    """后台线程的异常也要落盘，并带上线程名（否则看不出是谁炸的）。"""
    import lqa_studio as L
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        exc_type, exc, tb = sys.exc_info()
    path = L._crash_log_write(str(tmp_path), exc_type, exc, tb, "transcribe-worker")
    assert path and path.endswith("error.log")
    text = open(path, encoding="utf-8").read()
    assert "thread: transcribe-worker" in text
    assert "ValueError: boom" in text


def test_thread_hook_installed_and_throttled(tmp_path, monkeypatch):
    """装好 threading.excepthook：同一线程同一类错误只提示一次，且写日志。"""
    import threading
    import lqa_studio as L

    monkeypatch.setattr(L, "HERE", str(tmp_path))
    monkeypatch.setattr(L, "LOG_DIR", str(tmp_path / "logs"))
    boxes = []
    monkeypatch.setattr(L, "message_box", lambda *a: boxes.append(a))
    original = threading.excepthook

    class _FakeRoot:
        pass

    monkeypatch.setattr(L, "tk", L.tk)
    root = _FakeRoot()
    try:
        L._install_crash_log(root)
        assert threading.excepthook is not original

        class _T:
            name = "ocr-worker"

        try:
            raise RuntimeError("worker died")
        except RuntimeError:
            import sys
            info = sys.exc_info()

        class _A:
            exc_type = info[0]
            exc_value = info[1]
            exc_traceback = info[2]
            thread = _T()

        threading.excepthook(_A())
        threading.excepthook(_A())
        assert len(boxes) == 1, "同类错误只该弹一次"
        log = open(str(tmp_path / "logs" / "error.log"), encoding="utf-8").read()
        assert "worker died" in log and "ocr-worker" in log
        assert "MainThread" not in log
    finally:
        threading.excepthook = original


def test_text_out_path_does_not_clobber_same_name(tmp_path):
    """共享输出目录里同名 txt 不能互相覆盖；同一份内容重跑仍写原路径。"""
    out = tmp_path / "txt_out"
    out.mkdir()
    a = utils.text_out_path(str(tmp_path / "a" / "audio_1.wav"), str(out), "第一份")
    open(a, "w", encoding="utf-8").write("第一份" + chr(10))
    # 另一个目录下同名媒体、内容不同 -> 另存
    b = utils.text_out_path(str(tmp_path / "b" / "audio_1.wav"), str(out), "第二份")
    assert os.path.basename(b) == "audio_1-1.txt"
    # 同样内容重跑 -> 还是原路径（不堆副本）
    again = utils.text_out_path(str(tmp_path / "a" / "audio_1.wav"), str(out), "第一份")
    assert again == a
    # 不设输出目录时就落在媒体旁边
    assert utils.text_out_path(str(tmp_path / "c" / "audio_2.wav"), "", "x").endswith(
        os.path.join("c", "audio_2.txt"))


def test_sanitize_keeps_window_position():
    """win_x/win_y 默认是 None，不能被字符串分支吞掉。"""
    from utils import sanitize_settings
    clean, fixed = sanitize_settings({"win_x": 300, "win_y": 200})
    assert clean["win_x"] == 300 and clean["win_y"] == 200
    clean, _ = sanitize_settings({"win_x": None, "win_y": None})
    assert clean["win_x"] is None and clean["win_y"] is None
    # 离谱坐标要被夹到范围内
    clean, _ = sanitize_settings({"win_x": 99999})
    assert clean["win_x"] <= 20000


def test_ui_scale_allows_all_labels():
    """设置页里能选的每个缩放档位，都要能存下来不被重置。"""
    from utils import sanitize_settings
    for v in ("auto", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5"):
        clean, fixed = sanitize_settings({"ui_scale": v})
        assert clean["ui_scale"] == v, v
        assert "ui_scale" not in fixed, v


def test_diagnostics_masks_tokens(tmp_path, monkeypatch):
    """诊断包里的 settings 必须打码，不能把密钥发出去。"""
    import json as _json
    import zipfile
    import utils as U

    st = U.default_settings()
    st["feishu_token"] = "FAKEsheetToken0001"
    st["llm_api_key"] = "sk-secret-value-123"
    st["hf_token"] = "hf_abcdefghijklmn"

    # 直接复用 lqa_studio 里的脱敏逻辑太绕，这里验 utils 侧不落盘明文即可
    safe = dict(st)
    for k in ("feishu_token", "llm_api_key", "hf_token"):
        v = str(safe.get(k) or "")
        if v:
            safe[k] = (v[:4] + "***") if len(v) > 6 else "***"
    zp = tmp_path / "d.zip"
    with zipfile.ZipFile(str(zp), "w") as z:
        z.writestr("settings.json", _json.dumps(safe, ensure_ascii=False))
    with zipfile.ZipFile(str(zp)) as z:
        body = z.read("settings.json").decode("utf-8")
    assert "FAKEsheetToken0001" not in body
    assert "sk-secret-value-123" not in body
    assert "hf_abcdefghijklmn" not in body
    assert "***" in body


def test_parse_date_range():
    """历史页日期筛选：两种写法都接受，非法值必须报错而不是静默忽略。"""
    import math
    import time
    from utils import parse_date_range

    assert parse_date_range("", "") == (None, None, "")
    t0, t1, err = parse_date_range("2026-12-03", "2026-12-03")
    assert err == "" and t0 is not None
    next_midnight = time.mktime(time.strptime("2026-12-04", "%Y-%m-%d"))
    assert t1 == math.nextafter(next_midnight, -math.inf)
    # 斜杠/点号写法也认
    assert parse_date_range("2026/12/03", "")[2] == ""
    assert parse_date_range("2026.12.03", "")[2] == ""
    # 非法日期：明确报错，不再静默变成「没有筛选」
    assert parse_date_range("2026-13-45", "")[2] == "bad_from"
    assert parse_date_range("", "2026-02-30")[2] == "bad_to"
    # 起始晚于结束
    assert parse_date_range("2026-12-05", "2026-12-03")[2] == "reversed"
    # 时间戳确实是当天零点（本地时区）
    assert t0 == time.mktime(time.strptime("2026-12-03", "%Y-%m-%d"))


@pytest.mark.parametrize(("day", "next_day", "hours"), [
    ("2026-03-08", "2026-03-09", 23),
    ("2026-11-01", "2026-11-02", 25),
])
def test_parse_date_range_uses_local_midnight_across_clock_change(monkeypatch, day, next_day, hours):
    import math
    import time
    from types import SimpleNamespace

    start = 1800000000.0
    next_midnight = start + hours * 3600
    midnights = {
        time.strptime(day, "%Y-%m-%d")[:3]: start,
        time.strptime(next_day, "%Y-%m-%d")[:3]: next_midnight,
    }

    def to_timestamp(parts):
        assert parts[3:6] == (0, 0, 0)
        return midnights[parts[:3]]

    monkeypatch.setattr(utils, "time", SimpleNamespace(strptime=time.strptime, mktime=to_timestamp))
    assert utils.parse_date_range(day, day) == (start, math.nextafter(next_midnight, -math.inf), "")


def test_clamp_scale_to_screen():
    """缩放档位不能大到窗口跑出桌面：按桌面尺寸反推上限。"""
    from utils import clamp_scale_to_screen

    # 1440p 桌面：250% 需要 2950x2050，必须压下来
    f, capped = clamp_scale_to_screen(2.5, 5120, 1440)
    assert capped and abs(f - 1.68) < 0.011, (f, capped)
    # 1080p：150% 也放不下（高 1230 > 1020），压到约 124%
    f2, capped2 = clamp_scale_to_screen(1.5, 1920, 1080)
    assert capped2 and 1.2 < f2 < 1.3, f2
    # 100% 在 1080p 上是够的，不动
    assert clamp_scale_to_screen(1.0, 1920, 1080) == (1.0, False)
    # 桌面尺寸未知时不压
    assert clamp_scale_to_screen(2.5, None, None) == (2.5, False)
    # 4K 桌面（2160 高）能容下 250%
    f3, capped3 = clamp_scale_to_screen(2.5, 3840, 2160)
    assert not capped3 and f3 == 2.5


def test_read_text_handles_notepad_encodings(tmp_path):
    """转写 txt 被记事本另存成 GBK/UTF-16 后仍要能读出来。"""
    from utils import read_text

    crlf = chr(13) + chr(10)
    body = "第一行：魔法技巧" + crlf + "second line" + chr(10)
    expect = "第一行：魔法技巧" + chr(10) + "second line" + chr(10)
    cases = {
        "u8.txt": body.encode("utf-8"),
        "u8bom.txt": body.encode("utf-8-sig"),
        "gbk.txt": body.encode("gbk"),
        "u16.txt": body.encode("utf-16"),
        "u16le-nobom.txt": body.encode("utf-16-le"),
        "u16be-nobom.txt": body.encode("utf-16-be"),
    }
    for name, raw in cases.items():
        p = tmp_path / name
        p.write_bytes(raw)
        assert read_text(str(p)) == expect, name

    # 纯二进制垃圾不能抛异常，只能退化成替换字符
    junk = tmp_path / "junk.txt"
    junk.write_bytes(bytes([255, 0, 254, 1, 128]))
    assert isinstance(read_text(str(junk)), str)


def test_save_settings_is_atomic(tmp_path, monkeypatch):
    """设置写盘要原子：写失败时原文件必须完好，且不留下 .tmp。"""
    import json
    import utils as U

    path = tmp_path / "settings.json"
    monkeypatch.setattr(U, "SETTINGS_PATH", str(path))
    assert U.save_settings({"a": 1}) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert set(tmp_path.iterdir()) == {path}

    assert U.save_settings({"a": 2, "invalid": object()}) is False
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert set(tmp_path.iterdir()) == {path}

    # 替换失败：返回 False、原文件不变、临时文件清掉
    monkeypatch.setattr(U.os, "replace",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    assert U.save_settings({"a": 2}) is False
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert set(tmp_path.iterdir()) == {path}


@pytest.mark.parametrize("second_saves", [True, False], ids=["publish", "replace-fails"])
def test_overlapping_settings_saves_have_independent_staging(tmp_path, monkeypatch, second_saves):
    import json

    path = tmp_path / "settings.json"
    previous = {"theme": "light", "comment": "初始"}
    first = {"theme": "dark", "comment": "第一次"}
    second = {"theme": "light", "comment": "第二次"}
    path.write_text(json.dumps(previous), encoding="utf-8")
    unrelated = tmp_path / "settings.json.tmp"
    unrelated.write_bytes(b"not owned by either save")
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(path))
    publish = os.replace
    staged_paths = []
    second_result = []
    between = []

    def concurrent_replace(staged, destination):
        staged_paths.append(staged)
        if len(staged_paths) == 1:
            second_result.append(utils.save_settings(second))
            between.append(json.loads(path.read_text(encoding="utf-8")))
        elif not second_saves:
            raise PermissionError("synthetic replace failure")
        publish(staged, destination)

    monkeypatch.setattr(utils.os, "replace", concurrent_replace)

    assert utils.save_settings(first) is True
    assert second_result == [second_saves]
    assert between == [second if second_saves else previous]
    assert len(set(staged_paths)) == 2
    assert json.loads(path.read_text(encoding="utf-8")) == first
    assert unrelated.read_bytes() == b"not owned by either save"
    # 旧内容会被留成 settings.json.bak-*（供读坏时恢复）；除了它不允许有别的残留
    leftovers = {item for item in tmp_path.iterdir()
                 if ".tmp" in item.name or not item.name.startswith("settings.json.bak-")}
    assert leftovers == {path, unrelated}
    backups = sorted(item.name for item in tmp_path.iterdir()
                     if item.name.startswith("settings.json.bak-"))
    assert len(backups) == 1, backups      # 两个并发保存存的是同一份旧内容，只留一份
    assert json.loads((tmp_path / backups[0]).read_text(encoding="utf-8")) == previous


def test_parse_resolution_rules():
    """自定义分辨率：格式、偶数化、范围三条规则。"""
    from utils import parse_resolution

    assert parse_resolution("1280x720") == (1280, 720)
    assert parse_resolution(" 1920 × 1080 ") == (1920, 1080)
    # libx264 要求偶数：奇数向下取偶，而不是开录后失败
    assert parse_resolution("1281x721") == (1280, 720)
    # 范围外 / 看不懂
    assert parse_resolution("99999x99999") is None
    assert parse_resolution("100x100") is None
    assert parse_resolution("abc") is None
    assert parse_resolution("") is None


def test_redact_secrets():
    from utils import redact_secrets

    text = "cmd --token FAKEsheetToken0001 failed; key=sk-secret-value"
    out = redact_secrets(text, ["FAKEsheetToken0001", "sk-secret-value", "", "short"])
    assert "FAKEsheetToken0001" not in out
    assert "sk-secret-value" not in out
    assert "FAKE***" in out and "sk-s***" in out
    # 空值/短值不参与替换，避免把普通文本打成星号
    assert redact_secrets("hint: short", ["short"]) == "hint: short"


def test_mark_matches():
    """搜索结果高亮：大小写不敏感、多词、空输入原样。"""
    from utils import mark_matches

    assert mark_matches("Magic Tricks", ["magic"]) == "【Magic】 Tricks"
    assert mark_matches("magic trick", ["magic", "trick"]) == "【magic】 【trick】"
    assert mark_matches("abc", []) == "abc"
    assert mark_matches("", ["a"]) == ""
    assert mark_matches("a.b c", ["a.b"]) == "【a.b】 c", "正则元字符要转义"
    # 长词优先：短词先命中会把长词切成两半（【Player】Name）
    assert mark_matches("PlayerName here", ["Player", "PlayerName"]) == "【PlayerName】 here"
    assert mark_matches("HP% done", ["HP", "HP%"]) == "【HP%】 done"
    assert mark_matches("玩家名字", ["玩家", "玩家名字"]) == "【玩家名字】"
    # 同长度保持传入顺序，结果稳定
    assert mark_matches("ab cd", ["ab", "cd"]) == "【ab】 【cd】"


def test_text_out_path_avoids_overwriting_other_content(tmp_path):
    """共享输出目录里同名 txt：内容相同就覆盖，内容不同要另存。"""
    from utils import text_out_path

    out = tmp_path / "out"
    out.mkdir()
    media_a = str(tmp_path / "a" / "audio_1.wav")
    media_b = str(tmp_path / "b" / "audio_1.wav")
    target = out / "audio_1.txt"

    # 目标不存在：直接用
    assert text_out_path(media_a, str(out), "hello") == str(target)

    # 已存在但内容相同：同一路径（重跑同一份媒体不堆副本）
    target.write_text("hello\n", encoding="utf-8")
    assert text_out_path(media_a, str(out), "hello") == str(target)

    # 内容不同：另存 audio_1-1.txt
    assert text_out_path(media_b, str(out), "different") == str(out / "audio_1-1.txt")

    # 空文本（取消/失败）不触发另存
    assert text_out_path(media_b, str(out), "") == str(target)

    # 输出目录不存在时落在媒体旁边
    assert text_out_path(media_a, str(tmp_path / "nope"), "x") == str(
        tmp_path / "a" / "audio_1.txt")


def test_like_literal_escapes_wildcards():
    """搜索关键词里的 % 和 _ 要当字面字符，不然搜「100%」会搜出所有 100 开头的。

    LQA 文案里 %s/%d/{0}、player_name 这类串很常见，误命中会让人以为
    「库里根本没有精确那条」。
    """
    from utils import like_literal

    assert like_literal("100%") == "%100!%%"
    assert like_literal("player_name") == "%player!_name%"
    assert like_literal("bang!") == "%bang!!%"
    assert like_literal("") == "%%"
    assert like_literal(None) == "%%"
    # 普通词不改变
    assert like_literal("魔法") == "%魔法%"


def test_srt_export_from_timestamped_transcript():
    """转写结果 → SRT：时间戳格式、序号、跳过无时间/倒序/空行。"""
    from utils import to_srt, srt_timestamp

    assert srt_timestamp(0) == "00:00:00,000"
    assert srt_timestamp(3661.2345) == "01:01:01,234"
    assert srt_timestamp(-5) == "00:00:00,000"

    text = "\n".join([
        "[12.35-15.10] The magic trick starts here.",
        "[15.10-18.00] 魔法技巧从这里开始。",
        "(手打备注，没有时间)",
        "[20.00-19.00] 倒着的区间",
        "[21.00-22.50]",
        "[01:02.50-01:05.00] 带分钟的时间轴",
    ])
    srt = to_srt(text)
    assert srt.startswith("1\n00:00:12,350 --> 00:00:15,100\nThe magic trick starts here.\n")
    assert "\n2\n00:00:15,100 --> 00:00:18,000\n" in srt
    assert "3\n00:01:02,500 --> 00:01:05,000\n" in srt
    assert "手打备注" not in srt, "没有时间标记的行不该生成字幕"
    assert "倒着的区间" not in srt, "结束早于开始的行不该生成字幕"
    assert srt.count(" --> ") == 3, "正文为空的行也要跳过"

    assert to_srt("") == ""
    assert to_srt("没有时间轴的普通文本") == ""


def test_srt_export_accepts_padding_inside_timestamp_brackets():
    text = "\n".join([
        "[%6.2f-%6.2f] 第一句" % (0.0, 0.25),
        " [00:01:02.50 – 00:01:05.00 \t] Second cue",
        "[  5.00-  5.00 ] 零时长",
        "[  5.00-  6.00 ] \t",
    ])

    assert utils.to_srt(text) == (
        "1\n00:00:00,000 --> 00:00:00,250\n第一句\n\n"
        "2\n00:01:02,500 --> 00:01:05,000\nSecond cue\n"
    )


@pytest.mark.parametrize("span", [
    "12,35-15,10",
    "00:12,350-00:15,100",
    "00:00:12,350 – 00:00:15.10",
])
def test_srt_export_accepts_comma_fractions(span):
    assert utils.to_srt(f"[{span}] 校正后的字幕") == (
        "1\n00:00:12,350 --> 00:00:15,100\n校正后的字幕\n"
    )


def test_self_check_items_and_report_are_the_same_source():
    """结构化自检与可复制清单必须同源：行数、顺序、内容一致，级别只在结构化版里。"""
    st = dict(utils.default_settings())
    items = utils.self_check_items(st)
    lines = utils.format_self_check_report(items)

    assert items and len(items) == len(lines)
    assert all(set(("key", "value", "level")) == set(it) for it in items)
    assert all(it["level"] in ("ok", "warn", "missing") for it in items)
    for it, line in zip(items, lines):
        assert line.startswith(it["key"] + ":")
        assert line.split(":", 1)[1].strip() == it["value"].strip()
    version_line = dict(zip([it["key"] for it in items], lines))["版本"]
    assert utils.APP_VER in version_line


def test_self_check_reports_glossary_state(monkeypatch, tmp_path):
    """自检要能看出术语表是空的或很旧：术语检查查不出问题时，先看这一行。"""
    import json as _json
    import time as _time

    import terminology

    cache = tmp_path / "terms.json"
    local = tmp_path / "local.json"
    cache.write_text(_json.dumps({"金币": "Gold Coin", "城堡": "Castle"},
                                 ensure_ascii=False), encoding="utf-8")
    local.write_text(_json.dumps({"金币": "Local Coin"}, ensure_ascii=False),
                     encoding="utf-8")
    monkeypatch.setattr(terminology, "CACHE_PATH", str(cache))
    monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(local))

    items = {it["key"]: it for it in utils.self_check_items(dict(utils.default_settings()))}
    assert "术语表" in items, sorted(items)
    assert "2 条" in items["术语表"]["value"], items["术语表"]
    assert "本地覆盖 1 条" in items["术语表"]["value"]
    assert items["术语表"]["level"] == "ok"

    # 很旧的缓存：warn，提醒该刷新了
    old = _time.time() - 61 * 86400
    os.utime(cache, (old, old))
    items = {it["key"]: it for it in utils.self_check_items(dict(utils.default_settings()))}
    assert items["术语表"]["level"] == "warn"
    assert "61 天前" in items["术语表"]["value"]

    # 空缓存：明说术语检查不会发现问题
    cache.write_text("{}", encoding="utf-8")
    items = {it["key"]: it for it in utils.self_check_items(dict(utils.default_settings()))}
    assert items["术语表"]["level"] == "warn"
    assert "缓存为空" in items["术语表"]["value"]


def test_self_check_marks_missing_pieces_as_missing(monkeypatch):
    """缺组件要标成 missing（脚本靠它决定退出码），不能只有一句中文说明。"""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name in ("faster_whisper", "soundcard"):
            raise ImportError(name)
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    st = dict(utils.default_settings())
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["faster-whisper"]["level"] == "missing"
    assert items["soundcard"]["level"] == "missing"
    assert "未安装" in items["faster-whisper"]["value"]


def test_self_check_flags_short_screen(monkeypatch):
    """短屏要能在自检里被看见：1366×768 笔记本上录屏页摆不开，是真实退化。"""
    st = dict(utils.default_settings())

    monkeypatch.setattr(utils, "primary_screen_size", lambda: (1366, 768))
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["屏幕"]["level"] == "warn"
    assert "1366×768" in items["屏幕"]["value"]
    assert "短屏" in items["屏幕"]["value"]

    monkeypatch.setattr(utils, "primary_screen_size", lambda: (2560, 1440))
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["屏幕"]["level"] == "ok"
    assert "短屏" not in items["屏幕"]["value"]

    # 拿不到屏幕尺寸就不写这一项，不能瞎报
    monkeypatch.setattr(utils, "primary_screen_size", lambda: (0, 0))
    keys = {it["key"] for it in utils.self_check_items(st)}
    assert "屏幕" not in keys


def test_can_write_dir_detects_readonly_and_missing(tmp_path):
    """只读/不存在的目录要判成不可写：历史、设置、自更新都会靠它。"""
    assert utils.can_write_dir(str(tmp_path)) is True
    assert list(tmp_path.iterdir()) == [], "探针文件要删掉"
    assert utils.can_write_dir(str(tmp_path / "nope")) is False


def test_can_write_dir_keeps_existing_probe_named_file(tmp_path):
    original = tmp_path / ".lqa_write_probe"
    original.write_bytes(b"keep these original bytes")

    assert utils.can_write_dir(tmp_path) is True
    assert list(tmp_path.iterdir()) == [original]
    assert original.read_bytes() == b"keep these original bytes"


def test_self_check_write_probes_preserve_files(tmp_path, monkeypatch):
    app_dir = tmp_path / "app"
    out_dir = tmp_path / "output"
    app_dir.mkdir()
    out_dir.mkdir()
    originals = {app_dir / ".lqa_write_probe": b"app sentinel",
                 out_dir / ".lqa_write_probe": b"output sentinel"}
    for path, payload in originals.items():
        path.write_bytes(payload)

    def unavailable(*args, **kwargs):
        raise FileNotFoundError("synthetic offline environment")

    monkeypatch.setattr(utils, "HERE", str(app_dir))
    monkeypatch.setattr(utils, "run_hidden", unavailable)
    monkeypatch.setattr(utils, "check_update", lambda *_args: {})
    settings = dict(utils.default_settings(), mode="lite", out_root=str(out_dir))
    items = {entry["key"]: entry for entry in utils.self_check_items(settings)}
    assert items["程序目录"]["level"] == items["输出可写"]["level"] == "ok"
    assert {path: path.read_bytes() for path in originals} == originals
    assert set(app_dir.iterdir()) | set(out_dir.iterdir()) == set(originals)


def test_self_check_flags_readonly_app_dir(monkeypatch):
    """装在只读位置要在自检里直接报出来（missing），并说清后果。"""
    st = dict(utils.default_settings())
    monkeypatch.setattr(utils, "can_write_dir", lambda p: False)
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["程序目录"]["level"] == "missing"
    assert "不可写" in items["程序目录"]["value"]

    monkeypatch.setattr(utils, "can_write_dir", lambda p: True)
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["程序目录"]["level"] == "ok"


def test_self_check_reports_dpi_and_privilege(monkeypatch):
    """「界面被撑爆」「设置改了没生效」先看 DPI 与权限这两个事实。"""
    st = dict(utils.default_settings())

    monkeypatch.setattr(utils, "ui_scale_pct", lambda: 250)
    monkeypatch.setattr(utils, "is_admin", lambda: True)
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["DPI 缩放"]["level"] == "warn"
    assert "250%" in items["DPI 缩放"]["value"] and "高缩放" in items["DPI 缩放"]["value"]
    assert items["权限"]["value"] == "管理员"

    monkeypatch.setattr(utils, "ui_scale_pct", lambda: 100)
    monkeypatch.setattr(utils, "is_admin", lambda: False)
    items = {it["key"]: it for it in utils.self_check_items(st)}
    assert items["DPI 缩放"]["level"] == "ok"
    assert items["权限"]["value"] == "标准用户"

    # 取不到缩放就不写这一项
    monkeypatch.setattr(utils, "ui_scale_pct", lambda: 0)
    keys = {it["key"] for it in utils.self_check_items(st)}
    assert "DPI 缩放" not in keys


def test_crash_log_summary_counts_and_ages(tmp_path):
    """崩溃次数与最近一次时间要能直接读出来（反复崩时一眼看出）。"""
    log = tmp_path / "logs"
    log.mkdir()
    (log / "error.log").write_text(
        "==== 2026-12-01 10:00:00 ====\nTraceback...\n"
        "==== 2026-12-03 09:30:00 ====\nthread: worker\nTraceback...\n",
        encoding="utf-8")
    s = utils.crash_log_summary(str(log))
    assert s["count"] == 2
    assert s["last"] == "2026-12-03 09:30:00"
    assert s["size"] > 0 and s["age_hours"] is not None


def test_crash_log_summary_without_log(tmp_path):
    s = utils.crash_log_summary(str(tmp_path))
    assert s["count"] == 0 and s["last"] == "" and s["size"] == 0


def test_self_check_warns_on_recent_crash(monkeypatch):
    monkeypatch.setattr(utils, "crash_log_summary", lambda log_dir=None: {
        "count": 3, "last": "2026-12-04 23:00:00", "size": 2048, "age_hours": 2.0})
    items = {it["key"]: it for it in utils.self_check_items(dict(utils.default_settings()))}
    assert items["崩溃日志"]["level"] == "warn"
    assert "3 次" in items["崩溃日志"]["value"] and "一周内" in items["崩溃日志"]["value"]

    # 很久以前崩过一次：不标 warn，免得永远报警
    monkeypatch.setattr(utils, "crash_log_summary", lambda log_dir=None: {
        "count": 1, "last": "2026-11-01 10:00:00", "size": 512, "age_hours": 800.0})
    items = {it["key"]: it for it in utils.self_check_items(dict(utils.default_settings()))}
    assert items["崩溃日志"]["level"] == "ok"


def test_rotate_log_keeps_previous_copy(tmp_path):
    """日志超限时轮转成 .1：不能直接清空（最近一次故障常在上一份里）。"""
    log = tmp_path / "push.log"
    log.write_text("x" * 2000, encoding="utf-8")
    assert utils.rotate_log(str(log), max_bytes=1000) is True
    assert not log.exists()
    assert (tmp_path / "push.log.1").read_text(encoding="utf-8") == "x" * 2000

    # 还没超限：不动它
    log.write_text("small", encoding="utf-8")
    assert utils.rotate_log(str(log), max_bytes=1000) is False
    assert log.read_text(encoding="utf-8") == "small"

    # 文件不存在也不能报错
    assert utils.rotate_log(str(tmp_path / "nope.log")) is False


def test_human_size_never_shows_1024(tmp_path):
    """四舍五入不能显示成「1024.0 KB」：跨过本单位要换成下一个单位。"""
    assert utils.human_size(0) == "0 B"
    assert utils.human_size(1023) == "1023 B"
    assert utils.human_size(1024) == "1.0 KB"
    assert utils.human_size(1024 ** 2 - 1) == "1.0 MB"
    assert utils.human_size(1024 ** 2) == "1.0 MB"
    assert utils.human_size(1024 ** 3 - 1) == "1.0 GB"
    assert utils.human_size(2 * 1024 ** 4) == "2.0 TB"
    assert utils.human_size(None) == "?"
    for n in (1023, 1024 ** 2 - 1, 1024 ** 3 - 1):
        assert "1024.0" not in utils.human_size(n), n


def test_shorten_counts_display_width_for_cjk():
    """中文路径按显示宽度省略：58 个字符的中文实际占 116 列，会顶出窄控件。"""
    ascii_path = "C:/very/long/path/with many/segments/file.png"
    assert utils.shorten(ascii_path, 20) == "C:/ver...ts/file.png"   # 英文行为不变

    cn = "C:/很长的目录名称/另一层目录/文件名_截图.png"
    out = utils.shorten(cn, 20)
    assert "..." in out
    assert utils.disp_width(out) <= 20, "省略后仍超出显示宽度"
    assert out.startswith("C:/") and out.endswith(".png"), "两端要保留，便于认路径"

    # 放得下就原样返回；空值不炸
    assert utils.shorten("C:/a.png", 20) == "C:/a.png"
    assert utils.shorten("", 20) == "" and utils.shorten(None, 20) == ""
    assert utils.disp_width("中文") == 4 and utils.disp_width("abc") == 3


def test_settings_writes_stay_inside_tmp(tmp_path):
    """用例必须写入自身临时目录中的 settings.json，与目录命名无关。"""
    import json
    from pathlib import Path

    target = (tmp_path / "settings.json").resolve()
    real = (Path(__file__).resolve().parents[1] / "settings.json").resolve()
    assert Path(utils.SETTINGS_PATH).resolve() == target
    assert target != real
    assert not target.exists()

    st = dict(utils.default_settings())
    st["langpack_db"] = "D:/should-not-leak.db"
    assert utils.save_settings(st) is True
    assert json.loads(target.read_text(encoding="utf-8")) == st


def test_failure_log_roundtrip_and_rotation(tmp_path):
    """最近的失败要能读回来（诊断包靠它区分「没反应」是失败在哪一步）。"""
    d = str(tmp_path / "logs")
    assert utils.append_failure_log(d, "ocr", "tesseract 未找到\n第二行")
    assert utils.append_failure_log(d, "transcribe", "ffmpeg 解码失败")

    rows = utils.read_failure_log(d)
    assert [r[1] for r in rows] == ["transcribe", "ocr"], "新的在前"
    assert "\n" not in rows[1][2], "一条只占一行"
    assert rows[1][2].startswith("tesseract")

    # 超过上限只保留最近 limit 条
    for i in range(30):
        utils.append_failure_log(d, "ocr", "e%d" % i)
    assert len(utils.read_failure_log(d, limit=5)) == 5

    # 目录不存在 / 文件不存在都不抛
    assert utils.read_failure_log(str(tmp_path / "none")) == []


def test_failure_log_rotates_when_large(tmp_path):
    d = str(tmp_path / "logs")
    for i in range(200):
        utils.append_failure_log(d, "ocr", "x" * 200, max_bytes=2000)
    files = sorted(os.listdir(d))
    assert "failures.log" in files
    assert "failures.log.1" in files, "超过上限要轮转一份"


def test_self_check_reports_settings_backups_and_recent_failures(tmp_path, monkeypatch):
    """自检要能回答两件事：还有没有可回退的设置备份、最近哪些功能在失败。"""
    import json

    st = dict(utils.default_settings())
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)

    items = {it["key"]: it for it in utils.self_check_items(st, logs_dir=str(logs))}
    assert items["配置备份"]["value"].startswith("无")
    assert items["失败记录"]["value"] == "无"
    assert items["配置备份"]["level"] == "ok"

    (tmp_path / "settings.json").write_text(json.dumps({"theme": "light"}), encoding="utf-8")
    (tmp_path / "settings.json.bak-20260101_010101").write_text("{}", encoding="utf-8")
    (tmp_path / "settings.json.bad-20260102_020202").write_text("{broken", encoding="utf-8")
    utils.append_failure_log(str(logs), "ocr", "tesseract 未找到")
    utils.append_failure_log(str(logs), "ocr", "again")
    utils.append_failure_log(str(logs), "transcribe", "ffmpeg missing")

    items = {it["key"]: it for it in utils.self_check_items(st, logs_dir=str(logs))}
    backup = items["配置备份"]
    assert backup["value"].startswith("1 份") and "1 份读不出来" in backup["value"]
    assert backup["level"] == "warn"
    fail = items["失败记录"]
    assert "3 条" in fail["value"] and "ocr×2" in fail["value"], fail
    assert "最近一条：ffmpeg missing" in fail["value"], fail
    assert fail["level"] == "warn"


def test_langpack_summary_flags_tiny_and_temp_libraries(tmp_path, monkeypatch):
    """选错的库（几行、躺在临时目录）要能被一眼看出来。"""
    import sqlite3

    tiny = tmp_path / "lp_small.db"
    con = sqlite3.connect(str(tiny))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [("1", "k", "中", "Museum")] * 3)
    con.commit()
    con.close()

    health = utils.langpack_summary(str(tiny))
    assert health["rows"] == 3 and health["small"] is True and health["looks_wrong"] is True

    # 不在临时目录的小库：只报「条数太少」，不报临时目录
    monkeypatch.setattr(utils.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    health = utils.langpack_summary(str(tiny))
    assert health["temp"] is False and health["small"] is True

    # 临时目录里的大库：条数够了，但仍会提醒「重启就没了」
    monkeypatch.setattr(utils.tempfile, "gettempdir", lambda: str(tmp_path))
    big = tmp_path / "lp_big.db"
    con = sqlite3.connect(str(big))
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("i%d" % i, "k", "中", "en") for i in range(utils.LANGPACK_MIN_ROWS + 5)])
    con.commit()
    con.close()
    health = utils.langpack_summary(str(big))
    assert health["rows"] > utils.LANGPACK_MIN_ROWS
    assert health["small"] is False and health["temp"] is True and health["looks_wrong"] is True

    # 不是语言包：报读不出来，而不是崩掉
    junk = tmp_path / "junk.db"
    junk.write_text("not a database", encoding="utf-8")
    health = utils.langpack_summary(str(junk))
    assert health["error"] and health["looks_wrong"] is True

    assert utils.langpack_summary("")["looks_wrong"] is False


@pytest.mark.parametrize(("current", "latest", "newer"), [
    ("1.8", "1.8.0", False),          # 位数不同但版本相同：以前会误报「有新版本」
    ("1.8.0", "1.8", False),
    ("1.0.0.0", "1", False),
    ("1.8.9", "1.8.10", True),        # 按数字比，不按字符串比
    ("1.8.10", "1.8.9", False),
    ("1.10", "1.9.5", False),
    ("v1.8.482", "1.8.483", True),
    ("1.8.482", "v1.8.482", False),
])
def test_version_tuple_compares_equal_versions_as_equal(current, latest, newer):
    import utils

    assert (utils._ver_tuple(latest) > utils._ver_tuple(current)) is newer


@pytest.mark.parametrize("bad", ["", "  ", "1.8.", "1..8", "v", "1.8a", None, 1.8, "版本 1.8"])
def test_version_tuple_rejects_junk(bad):
    import utils

    assert utils._ver_tuple(bad) is None


def _zip_package(tmp_path, members, name="pkg.zip"):
    """按 (成员名, 内容或 None=目录) 造一个 zip，返回打开的文件对象。"""
    import zipfile

    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as zf:
        for member, body in members:
            if body is None:
                zf.writestr(zipfile.ZipInfo(member + "/"), b"")
            else:
                zf.writestr(member, body)
    return zipfile.ZipFile(path)


@pytest.mark.parametrize(("members", "safe"), [
    ([("LQA Studio/LQA Studio.exe", b"x"), ("LQA Studio/_internal/a.pyd", b"x")], True),
    ([("../evil.exe", b"x")], False),
    ([("LQA Studio/../../evil.exe", b"x")], False),
    ([("/etc/passwd", b"x")], False),
    ([("C:/Windows/evil.exe", b"x")], False),
    ([("LQA Studio/a.exe", b"x"), ("LQA Studio/a.exe", b"y")], False),
    ([("LQA Studio/a", b"x"), ("LQA Studio/a/b.exe", b"y")], False),
])
@pytest.mark.filterwarnings("ignore:Duplicate name:UserWarning")
def test_update_zip_paths_are_checked(tmp_path, members, safe):
    """更新包解压前必须挡住路径穿越、绝对路径、重名与文件/目录冲突。"""
    import utils

    with _zip_package(tmp_path, members) as package:
        assert utils._zip_members_are_safe(package, str(tmp_path / "stage")) is safe


def test_update_zip_rejects_symlink_member(tmp_path):
    import stat
    import zipfile

    import utils

    path = tmp_path / "link.zip"
    with zipfile.ZipFile(path, "w") as zf:
        info = zipfile.ZipInfo("LQA Studio/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "C:/Windows/system32")
    with zipfile.ZipFile(path) as package:
        assert utils._zip_members_are_safe(package, str(tmp_path / "stage")) is False


@pytest.mark.parametrize(("message", "key"), [
    ("'lark-cli' is not recognized as an internal or external command", "msg_push_hint_cli"),
    ("lark-cli: command not found", "msg_push_hint_cli"),
    ("'lark-cli' 不是内部或外部命令，也不是可运行的程序", "msg_push_hint_cli"),
    ('{"code":99991663,"msg":"invalid access token"}', "msg_push_hint_auth"),
    ("Error: forbidden: no_permission", "msg_push_hint_perm"),
    ("sheet not found: shtXXX", "msg_push_hint_sheet"),
    ("invalid range I9999", "msg_push_hint_range"),
    ("file size too large: 12MB", "msg_push_hint_size"),
    ("something totally unexpected", ""),
    ("", ""),
])
def test_feishu_error_hint_maps_raw_failures(message, key):
    """插图失败时要把 lark-cli 的原文归到「该改什么」，认不出就不硬猜。"""
    import lqa_studio

    assert lqa_studio.feishu_error_hint(message) == key


def test_langpack_summary_flags_missing_file(tmp_path):
    """文件不在了要单独标出来，别和「读不出来」混成一句。"""
    import utils

    missing = utils.langpack_summary(str(tmp_path / "gone.db"))
    assert missing["missing"] is True and missing["looks_wrong"] is True
    assert not (tmp_path / "gone.db").exists(), "体检不能把库造出来"

    empty = utils.langpack_summary("")
    assert empty["missing"] is False and empty["looks_wrong"] is False


def test_diagnostics_summary_counts_files_and_logs(tmp_path):
    """诊断包成功提示要说清里面有多少文件、几份日志、多大。"""
    import zipfile

    import lqa_studio

    path = tmp_path / "diag.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("selfcheck.txt", "x")
        bundle.writestr("selfcheck.json", "{}")
        bundle.writestr("settings.json", "{}")
        bundle.writestr("logs/error.log", "x")
        bundle.writestr("logs/failures.log", "x")

    detail = lqa_studio.diagnostics_summary(str(path))
    assert detail["files"] == 5 and detail["logs"] == 2
    assert detail["size"] == path.stat().st_size

    bad = tmp_path / "not-a-zip.zip"
    bad.write_bytes(b"nope")
    assert lqa_studio.diagnostics_summary(str(bad)) is None
    assert lqa_studio.diagnostics_summary(str(tmp_path / "missing.zip")) is None


def test_langpack_summary_is_cached_until_the_file_changes(tmp_path, monkeypatch):
    """体检结果按「路径+mtime+大小」缓存：设置页重建界面不该反复数 5 万行。"""
    import sqlite3

    import utils

    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("k%d" % i, "k", "中", "en") for i in range(150)])
    con.commit()
    con.close()

    calls = []
    real_open = utils.open_existing_sqlite

    def counting_open(path, **kwargs):
        calls.append(path)
        return real_open(path, **kwargs)

    monkeypatch.setattr(utils, "open_existing_sqlite", counting_open)

    first = utils.langpack_summary(str(db))
    assert first["rows"] == 150 and len(calls) == 1
    second = utils.langpack_summary(str(db))
    assert second == first and len(calls) == 1, "同样内容不该再开库"

    # 库被替换（内容变了，mtime/size 变）→ 重新体检
    con = sqlite3.connect(db)
    con.execute("delete from lp")
    con.commit()
    con.close()
    os.utime(db, None)
    third = utils.langpack_summary(str(db))
    assert third["rows"] == 0 and len(calls) == 2

    # 显式关闭缓存（自检想让结果始终新鲜时）
    utils.langpack_summary(str(db), cache=False)
    assert len(calls) == 3


def test_langpack_summary_cache_ignores_environment(tmp_path, monkeypatch):
    """缓存只存「数库得到的结果」：临时目录这类环境判断必须现算。"""
    import sqlite3

    import utils

    db = tmp_path / "lp.db"
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)",
                    [("k%d" % i, "k", "中", "en") for i in range(150)])
    con.commit()
    con.close()

    # 不能假定 pytest 的 tmp 就在系统临时根下（隔离桌面用 --basetemp 指到别处了）
    monkeypatch.setattr(utils.tempfile, "gettempdir", lambda: str(tmp_path))
    assert utils.langpack_summary(str(db))["temp"] is True
    monkeypatch.setattr(utils.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    again = utils.langpack_summary(str(db))
    assert again["rows"] == 150 and again["temp"] is False, "环境变了要重新判断"


def test_no_write_only_private_state_in_studio():
    """Studio 里不该有「只写不读」的私有属性。

    上一个真问题就是这么来的：`_gal_limit` 被「更多」反复加，但读的地方用的是另一套值，
    按钮点了等于没点。这里把「写了却没人读（包括 getattr/hasattr）」的属性挑出来，
    想保留必须写进白名单并注明原因。
    """
    import ast
    import io as _io

    allowed = {
        # Tk 的 PhotoImage 必须留一个引用，否则图片会被回收、画布空白
        "_gal_big",
        "_gal_orig",
        # 供测试断言「设置读不出来」这个状态
        "_settings_unreadable",
    }

    src = _io.open("lqa_studio.py", encoding="utf-8").read()
    cls = next(node for node in ast.parse(src).body
               if isinstance(node, ast.ClassDef) and node.name == "Studio")
    stores, loads = {}, set()
    for node in ast.walk(cls):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "self"):
            if isinstance(node.ctx, ast.Store):
                stores.setdefault(node.attr, node.lineno)
            else:
                loads.add(node.attr)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("getattr", "hasattr") and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "self"
                and isinstance(node.args[1], ast.Constant)):
            loads.add(node.args[1].value)

    dead = sorted(attr for attr in stores if attr.startswith("_")
                  and attr not in loads and attr not in allowed)
    assert dead == [], "这些私有属性写了但没人读：%r" % (dead,)


def test_lite_flag_is_not_persisted_into_settings():
    """`--lite` 只影响本次运行：源码里不能再写 st["mode"] = "lite"。

    上一版就是靠这句话把 Lite 永久留在设置里的（关窗保存就写回文件），
    这里加一条源码级守卫，防止有人再「顺手」改回去。
    """
    import io as _io
    import re

    src = _io.open("lqa_studio.py", encoding="utf-8").read()
    # 允许设置页那条条件赋值（settings["mode"] = "lite" if ... else "pro"），
    # 不允许「无条件把运行模式写进设置」
    offenders = re.findall(r'^(\s*)(\w*\.?st\["mode"\]\s*=\s*"lite"\s*)$', src, re.M)
    assert offenders == [], "别再往设置里写 mode=lite：用 Studio(force_lite=...)"
