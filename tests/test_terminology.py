# -*- coding: utf-8 -*-
"""术语表比对逻辑单元测试（不依赖飞书/网络）。"""
import terminology


def test_check_terms_exact_match():
    terms = {"爱八卦的居民": "Gossiping Citizen"}
    res = terminology.check_terms("Gossiping Citizen", terms)
    states = {w: st for w, st, zh in res}
    assert states.get("Gossiping Citizen") == "一致"


def test_check_terms_suspicious():
    terms = {"金融博物馆": "Museum of Finance"}
    # 顺序颠倒 → 词序列不同但共享 2 词 → 可疑
    res = terminology.check_terms("Finance Museum", terms)
    states = {w: st for w, st, zh in res}
    assert states.get("Finance Museum") == "可疑"


def test_scan_all_terms(tmp_path):
    import sqlite3
    db = str(tmp_path / "test.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, zh text, en text)")
    con.execute("insert into lp values ('1', 'a', 'Visit the Museum of Finance')")
    con.execute("insert into lp values ('2', 'b', 'The Finance Museum of Art is amazing')")
    con.commit()
    con.close()
    terms = {"金融博物馆": "Museum of Finance"}
    results = terminology.scan_all_terms(terms, db)
    idxs = [r[0] for r in results]
    assert "2" in idxs
    assert "1" not in idxs
