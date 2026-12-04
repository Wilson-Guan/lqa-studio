# -*- coding: utf-8 -*-
"""`语录体检.py` 的语言包定位与前置校验（不加载模型，跑得快）。"""
import importlib.util
import os
import sqlite3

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
