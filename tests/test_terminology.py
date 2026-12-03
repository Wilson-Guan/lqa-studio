# -*- coding: utf-8 -*-
"""术语表比对逻辑单元测试（不依赖飞书/网络）。"""
import os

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


def test_and_or_does_not_glue_two_entities():
    """「A and B」是两个实体，拼成一个短语会既报错又漏掉用对的术语。"""
    terms = {"王族": "Royal Families", "联合矿业商会": "United Mining Industry"}
    res = terminology.check_terms("Royal Families and United Mining Industry", terms)
    states = {w: st for w, st, _zh in res}
    assert states.get("Royal Families") == "一致"
    assert "Royal Families and United Mining Industry" not in states


def test_close_enough_needs_high_overlap():
    """共享词太少/短语过长时不算可疑，避免把正常行文报成术语错误。"""
    assert terminology._close_enough(("royal", "families", "umi"), ("united", "mining", "industry")) is False
    assert terminology._close_enough(("finance", "museum", "art"), ("museum", "finance")) is True
    assert terminology._close_enough(("her", "majesty's"), ("her", "majesty's", "grace")) is True
    # 短语比术语长太多
    assert terminology._close_enough(("a", "b", "c", "d"), ("a", "b")) is False


def test_corrupt_local_terms_is_backed_up_and_never_clobbered(tmp_path, monkeypatch):
    """local_terms.json 坏了不能当成「没有术语」再写回去，把用户积累全抹掉。"""
    import terminology as tm

    path = tmp_path / "local_terms.json"
    monkeypatch.setattr(tm, "LOCAL_TERMS_PATH", str(path))
    path.write_text("{ broken", encoding="utf-8")

    assert tm.load_local_terms() == {}
    assert tm.LAST_LOAD_ERROR
    backups = [p for p in os.listdir(str(tmp_path)) if ".bad-" in p]
    assert backups, "坏文件应当被备份一份"

    # 关键：读失败时拒绝写入，原文件保持原样（用户还能自己修）
    try:
        tm.add_local_term("源", "target")
    except RuntimeError as e:
        assert "无法解析" in str(e)
    else:
        raise AssertionError("读失败时不该允许覆盖")
    assert path.read_text(encoding="utf-8") == "{ broken"

    # 修好之后可以正常读写
    path.write_text("{}", encoding="utf-8")
    assert tm.add_local_term("源", "target") == 1
    assert tm.load_local_terms() == {"源": "target"}
    assert tm.LAST_LOAD_ERROR == ""


def test_fetch_failure_does_not_raise_and_is_reported(tmp_path, monkeypatch):
    """拉不到术语表时不能抛异常，也不能让「0 条」看起来像成功。"""
    import json as _json
    import terminology as tm

    monkeypatch.setattr(tm, "CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(tm, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))

    def boom(*a, **k):
        raise TimeoutError("lark-cli 超时")

    monkeypatch.setattr(tm, "feishu_token", lambda: "fake-token")
    monkeypatch.setattr(tm.subprocess, "run", boom)
    assert tm.load_terms(force_refresh=True) == {}
    assert "超时" in tm.LAST_FETCH_ERROR


def test_terms_skip_header_and_use_whole_column(tmp_path, monkeypatch):
    """整列拉取时表头不能被当成术语；新术语不该被 2700 行上限截掉。"""
    import json as _json
    import terminology as tm

    monkeypatch.setattr(tm, "CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(tm, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))
    assert tm.TERMS_RANGE == "D:E", "不该再写死行号上限"

    rows = ["[row=1] Chinese_PRC,English", "[row=2] 埃德加,Edgar",
            "[row=3] 金币,Gold Coin"]

    class R:
        stdout = _json.dumps({"data": {"annotated_csv": chr(10).join(rows)}})

    monkeypatch.setattr(tm, "feishu_token", lambda: "fake-token")
    monkeypatch.setattr(tm.subprocess, "run", lambda *a, **k: R())
    terms = tm.load_terms(force_refresh=True)
    assert terms == {"埃德加": "Edgar", "金币": "Gold Coin"}
    assert "Chinese_PRC" not in terms


def test_remove_local_term(tmp_path, monkeypatch):
    """本地术语要能逐条删除，而不是只能整表清空。"""
    import importlib
    t = importlib.import_module("terminology")
    monkeypatch.setattr(t, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))
    assert t.add_local_term("魔法", "magic") == 1
    assert t.add_local_term("城堡", "castle") == 2
    assert t.remove_local_term("魔法") == 1
    assert t.load_local_terms() == {"城堡": "castle"}
    # 删不存在的键不报错、也不多删
    assert t.remove_local_term("不存在") == 1


def test_feishu_token_comes_from_env_or_settings(monkeypatch):
    """表格 token 不能写死在源码里：优先环境变量，其次设置。"""
    import importlib
    import pytest
    import utils

    t = importlib.import_module("terminology")
    monkeypatch.setenv("LQA_TERMS_TOKEN", "env-token-123")
    assert t.feishu_token() == "env-token-123"

    monkeypatch.delenv("LQA_TERMS_TOKEN", raising=False)
    monkeypatch.setattr(utils, "load_settings", lambda: {"feishu_token": "set-token-456"})
    assert t.feishu_token() == "set-token-456"

    monkeypatch.setattr(utils, "load_settings", lambda: {})
    assert t.feishu_token() == ""
    with pytest.raises(RuntimeError) as ei:
        t.fetch_terms()
    assert "LQA_TERMS_TOKEN" in str(ei.value) or "token" in str(ei.value)


def test_feishu_sheet_precedence(monkeypatch):
    """术语表页签：环境变量 > 设置 > 内置默认（不再只能改源码）。"""
    import importlib
    import utils

    tm = importlib.import_module("terminology")
    monkeypatch.setenv("LQA_TERMS_SHEET", "env-tab")
    assert tm.feishu_sheet() == "env-tab"

    monkeypatch.delenv("LQA_TERMS_SHEET", raising=False)
    monkeypatch.setattr(utils, "load_settings", lambda: {"terms_sheet": "set-tab"})
    assert tm.feishu_sheet() == "set-tab"

    monkeypatch.setattr(utils, "load_settings", lambda: {})
    assert tm.feishu_sheet() == tm.FEISHU_SHEET_DEFAULT
