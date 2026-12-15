# -*- coding: utf-8 -*-
"""`语录体检.py` 的语言包定位与前置校验（不加载模型，跑得快）。"""
import importlib.util
import os
import sqlite3

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    path = os.path.join(ROOT, "语录体检.py")
    spec = importlib.util.spec_from_file_location("quotes_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_explicit_db_wins(tmp_path):
    mod = _load()
    db = tmp_path / "lp.db"
    sqlite3.connect(str(db)).close()
    assert mod.resolve_db(str(db)) == str(db)


def test_missing_explicit_db_returns_empty(tmp_path):
    mod = _load()
    assert mod.resolve_db(str(tmp_path / "nope.db")) == ""


@pytest.mark.parametrize("configured_db_exists", [True, False], ids=["configured", "fallback"])
def test_resolve_db_keeps_settings_file_unchanged(tmp_path, monkeypatch, configured_db_exists):
    import json

    import utils

    mod = _load()
    configured = tmp_path / "configured.db"
    fallback = tmp_path / "default.db"
    sqlite3.connect(str(fallback)).close()
    if configured_db_exists:
        sqlite3.connect(str(configured)).close()

    settings = tmp_path / "settings.json"
    original = json.dumps({"langpack_db": str(configured), "fps": "bad"}, indent=4).encode("utf-8")
    settings.write_bytes(original)
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(settings))
    monkeypatch.setattr(mod, "DB", str(fallback))
    monkeypatch.setattr(mod.sys, "path", list(mod.sys.path))

    assert mod.resolve_db() == str(configured if configured_db_exists else fallback)
    assert settings.read_bytes() == original


@pytest.mark.parametrize("mode", ["preview", "report"])
def test_quote_cli_stops_before_segmenting_failed_decode(tmp_path, monkeypatch, mode):
    import sys
    from subprocess import CompletedProcess
    from unittest.mock import Mock

    mod = _load()
    source = str(tmp_path / "sample.wav")
    report = tmp_path / "report.csv"
    report.write_bytes(b"previous report")
    argv = ["语录体检.py", source, "--prefix", "qa_", "--out", str(report)]
    if mode == "preview":
        argv.extend(["--dry-run", "--json"])

    partial = mod.np.full(mod.SR, 0.25, dtype="float32").tobytes()
    decoder = Mock(return_value=CompletedProcess([], 1, stdout=partial))
    segment = Mock(side_effect=AssertionError("failed decode reached segmentation"))
    monkeypatch.setattr(mod.subprocess, "run", decoder)
    monkeypatch.setattr(mod, "segment", segment)
    monkeypatch.setattr(mod, "resolve_db", lambda _explicit: "synthetic.db")
    monkeypatch.setattr(mod, "load_quotes", lambda *_args: [("qa_01", "台词", "Synthetic line")])
    monkeypatch.setattr(sys, "argv", argv)

    with pytest.raises(SystemExit) as failure:
        mod.main()

    assert str(failure.value) == "ffmpeg 解码失败：" + source
    decoder.assert_called_once()
    segment.assert_not_called()
    assert list(tmp_path.iterdir()) == [report]
    assert report.read_bytes() == b"previous report"


def test_quote_cli_reads_samples_after_success(monkeypatch):
    from subprocess import CompletedProcess

    mod = _load()
    samples = mod.np.array([0.25, -0.5], dtype="float32")
    monkeypatch.setattr(mod.subprocess, "run", lambda command, **kwargs:
                        CompletedProcess(command, 0, stdout=samples.tobytes()))

    mod.np.testing.assert_array_equal(mod.load_audio("sample.wav"), samples)


def test_load_quotes_uses_given_db(tmp_path):
    mod = _load()
    db = tmp_path / "lp.db"
    con = sqlite3.connect(str(db))
    con.executescript("CREATE TABLE lp (idx TEXT, zh TEXT, en TEXT);")
    con.executemany("INSERT INTO lp VALUES (?,?,?)", [
        ("1955150501", "黄昏", "At Dusk"),
        ("1955150502", "有中文没英文", ""),     # 没有 en 的会被过滤
        ("1955150503", "酒吧", "At the Bar"),
        ("2000", "别的", "Other"),
    ])
    con.commit()
    con.close()
    quotes = mod.load_quotes("19551505", str(db))
    assert [q[0] for q in quotes] == ["1955150501", "1955150503"]
    assert mod.load_quotes("99999999", str(db)) == []


def _rows(n, prefix="seg"):
    return [{"asr": "%s%d" % (prefix, i), "start": float(i), "end": float(i) + 1.0}
            for i in range(n)]


def test_merge_segments_default_stops_at_three():
    """默认最多拼 3 段：4 段的长台词接不上（所以给了 --max-merge）。"""
    mod = _load()

    def best(text):
        n = len(text.split())
        return (1.0 if n >= 4 else 0.2, "idx%d" % n, "en")

    items = mod.merge_segments(_rows(4), best, 3)
    assert [it["k"] for it in items] == [1, 1, 1, 1], "拼不出 4 段时应退回单段"


def test_merge_segments_honours_max_merge():
    """放宽到 4 段后，同一批语音能拼成一条。"""
    mod = _load()

    def best(text):
        n = len(text.split())
        return (1.0 if n >= 4 else 0.2, "idx%d" % n, "en")

    items = mod.merge_segments(_rows(4), best, 4)
    assert len(items) == 1
    assert items[0]["k"] == 4
    assert items[0]["start"] == 0.0 and items[0]["end"] == 4.0
    assert items[0]["asr"] == "seg0 seg1 seg2 seg3"


def test_merge_segments_never_merges_below_one():
    mod = _load()
    items = mod.merge_segments(_rows(3), lambda t: (0.5, "x", "y"), 0)
    assert all(it["k"] == 1 for it in items), "上限非法时退化成逐段"
    assert mod.merge_segments([], lambda t: (0.0, "", ""), 3) == []


def test_write_csv_falls_back_when_target_is_locked(tmp_path):
    """报告同名文件被占用（Excel 开着）时换个名字写，不把整轮结果丢掉。"""
    mod = _load()
    target = tmp_path / "report.csv"
    target.mkdir()          # 让同名路径不可写

    out = mod.write_csv(str(target), ["a", "b"], [{"a": 1, "b": "x"}])
    assert out != str(target)
    assert os.path.basename(out) == "report_2.csv"
    assert "x" in open(out, encoding="utf-8-sig").read()

    # 正常情况仍写原名
    free = tmp_path / "ok.csv"
    assert mod.write_csv(str(free), ["a"], [{"a": 2}]) == str(free)
    assert "2" in free.read_text(encoding="utf-8-sig")


def test_write_csv_leaves_existing_reports_untouched(tmp_path):
    import csv
    from pathlib import Path

    mod = _load()
    requested = tmp_path / "report.csv"
    occupied = tmp_path / "report_2.csv"
    requested.write_bytes(b"old report")
    occupied.write_bytes(b"another old report")

    actual = Path(mod.write_csv(str(requested), ["quote"], [{"quote": "Synthetic line"}]))

    assert actual == tmp_path / "report_3.csv"
    assert requested.read_bytes() == b"old report"
    assert occupied.read_bytes() == b"another old report"
    with actual.open(encoding="utf-8-sig", newline="") as handle:
        assert list(csv.DictReader(handle)) == [{"quote": "Synthetic line"}]


@pytest.mark.parametrize("has_existing", [False, True])
def test_write_csv_does_not_leave_a_partial_report(tmp_path, has_existing):
    mod = _load()
    target = tmp_path / "report.csv"
    originals = {target: b"old report"} if has_existing else {}
    for path, content in originals.items():
        path.write_bytes(content)

    def rows():
        yield {"quote": "Synthetic line"}
        raise OSError("simulated CSV write failure")

    with pytest.raises(OSError, match="simulated CSV write failure"):
        mod.write_csv(str(target), ["quote"], rows())
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == originals


def test_write_csv_cleans_its_stage_if_publication_fails(tmp_path, monkeypatch):
    from pathlib import Path

    mod = _load()
    target = tmp_path / "report.csv"

    def reject(staged, destination):
        assert Path(destination) == target
        assert Path(staged).parent == tmp_path
        assert not target.exists()
        assert Path(staged).read_text(encoding="utf-8-sig").splitlines() == [
            "quote", "Synthetic line",
        ]
        raise OSError("simulated publication failure")

    monkeypatch.setattr(mod, "publish_new_file", reject)
    with pytest.raises(OSError, match="simulated publication failure"):
        mod.write_csv(str(target), ["quote"], [{"quote": "Synthetic line"}])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("interrupted_summary", [False, True], ids=["success", "interrupted-summary"])
def test_quote_cli_does_not_overwrite_any_report(tmp_path, monkeypatch, interrupted_summary):
    import csv
    import json
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    mod = _load()
    primary = tmp_path / "report.CSV"
    separate_items = tmp_path / "report_2_条目.csv"
    separate_summary = tmp_path / "report_2_summary.json"
    originals = {primary: b"old CSV", separate_items: b"old items",
                 separate_summary: b'{"old": true}'}
    for path, content in originals.items():
        path.write_bytes(content)

    def model(*args, **kwargs):
        return SimpleNamespace(transcribe=lambda *args, **kwargs: (
            [SimpleNamespace(text="Synthetic line")], None))

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=model))
    monkeypatch.setattr(mod, "resolve_db", lambda _explicit: "synthetic.db")
    monkeypatch.setattr(mod, "load_quotes", lambda *_args: [("qa_01", "合成台词", "Synthetic line")])
    monkeypatch.setattr(mod, "load_audio", lambda _path: mod.np.ones(mod.SR, dtype="float32"))
    monkeypatch.setattr(mod, "segment", lambda *_args, **_kwargs: [(0.0, 1.0)])
    monkeypatch.setattr(sys, "argv", ["语录体检.py", str(tmp_path / "sample.wav"),
                                      "--prefix", "qa_", "--out", str(primary), "--json"])

    if interrupted_summary:
        def interrupted_dump(_data, handle, **_options):
            handle.write('{"prefix":')
            raise OSError("simulated JSON write failure")

        monkeypatch.setattr(mod, "json", SimpleNamespace(dump=interrupted_dump))
        with pytest.raises(OSError, match="simulated JSON write failure"):
            mod.main()
    else:
        assert mod.main() == 0

    assert {path: path.read_bytes() for path in originals} == originals
    segments = tmp_path / "report_2.CSV"
    items = tmp_path / "report_2_条目_2.csv"
    for report in (segments, items):
        with report.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == 1 and rows[0]["asr"] == "Synthetic line"
    if interrupted_summary:
        assert set(tmp_path.iterdir()) == {*originals, segments, items}
    else:
        summary = json.loads((tmp_path / "report_2_summary_2.json").read_text(encoding="utf-8"))
        assert Path(summary["reports"]["segments"]) == segments
        assert Path(summary["reports"]["items"]) == items


def test_verdict_threshold_is_adjustable():
    """「一致」的阈值可按项目调：默认 0.55，调高后同样的分数会降级。"""
    mod = _load()
    assert mod.verdict_for(0.60) == "一致"
    assert mod.verdict_for(0.60, 0.75) == "部分", "阈值调高后 0.60 不再算一致"
    assert mod.verdict_for(0.90, 0.75) == "一致"
    assert mod.verdict_for(0.10, 0.55, has_text=False) == "无匹配"
    assert mod.verdict_for(0.10, 0.55, has_text=True) == "存疑"
    # 阈值越高，「部分」的下限也跟着抬，避免出现「部分」比「一致」还难
    assert mod.verdict_for(0.45, 0.9) == "存疑"


@pytest.mark.parametrize("bad_gap", ["0", "-0.5", "nan", "inf"])
def test_quote_cli_rejects_bad_min_gap(tmp_path, monkeypatch, capsys, bad_gap):
    """`--min-gap 0` / 负数 / nan 会让切段条件恒真，整段录音被切碎或吞掉。"""
    import sys

    mod = _load()
    monkeypatch.setattr(sys, "argv", ["语录体检.py", str(tmp_path / "sample.wav"),
                                      "--prefix", "qa_", "--min-gap", bad_gap,
                                      "--dry-run"])
    assert mod.main() == 2
    out = capsys.readouterr().out
    assert "--min-gap" in out


def test_item_verdict_with_empty_transcript_is_unmatched():
    """条目级拼出来的是空文本时，应和段级一样报「无匹配」而不是「存疑」。"""
    mod = _load()
    assert mod.item_verdict({"score": 0.0, "asr": ""}) == "无匹配"
    assert mod.item_verdict({"score": 0.0, "asr": "   "}) == "无匹配"
    assert mod.item_verdict({"score": 0.0, "asr": "something"}) == "存疑"
    assert mod.item_verdict({"score": 0.9, "asr": "something"}) == "一致"


def test_quote_cli_item_table_reports_empty_asr_as_unmatched(tmp_path, monkeypatch, capsys):
    import sys
    from types import SimpleNamespace

    mod = _load()

    def model(*args, **kwargs):
        return SimpleNamespace(transcribe=lambda *args, **kwargs: ([], None))

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=model))
    monkeypatch.setattr(mod, "resolve_db", lambda _explicit: "synthetic.db")
    monkeypatch.setattr(mod, "load_quotes", lambda *_args: [("qa_01", "合成台词", "Synthetic line")])
    monkeypatch.setattr(mod, "load_audio", lambda _path: mod.np.ones(mod.SR, dtype="float32"))
    monkeypatch.setattr(mod, "segment", lambda *_args, **_kwargs: [(0.0, 1.0)])
    monkeypatch.setattr(sys, "argv", ["语录体检.py", str(tmp_path / "sample.wav"),
                                      "--prefix", "qa_", "--out", str(tmp_path / "r.csv")])
    assert mod.main() == 0
    out = capsys.readouterr().out
    table = out.split("===== 条目级 =====", 1)[1].splitlines()
    assert any("无匹配" in line for line in table), table
    assert not any("存疑" in line for line in table[:3]), table
