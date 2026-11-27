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
