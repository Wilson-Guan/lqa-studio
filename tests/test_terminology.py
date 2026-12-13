# -*- coding: utf-8 -*-
"""术语表比对逻辑单元测试（不依赖飞书/网络）。"""
import json
import os
import shutil
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("payload", [
    "{ broken", '["Castle"]', '{"城堡": "Castle", "金币": null}',
])
def test_corrupt_local_terms_is_backed_up_and_never_clobbered(tmp_path, monkeypatch, payload):
    """local_terms.json 坏了不能当成「没有术语」再写回去，把用户积累全抹掉。"""
    import terminology as tm

    path = tmp_path / "local_terms.json"
    monkeypatch.setattr(tm, "LOCAL_TERMS_PATH", str(path))
    path.write_text(payload, encoding="utf-8")

    assert tm.load_local_terms() == {}
    assert tm.LAST_LOAD_ERROR
    backups = [p for p in os.listdir(str(tmp_path)) if ".bad-" in p]
    assert backups, "坏文件应当被备份一份"

    with pytest.raises(RuntimeError, match="无法解析"):
        tm.add_local_term("源", "target")
    with pytest.raises(RuntimeError, match="无法解析"):
        tm.remove_local_term("城堡")
    assert path.read_text(encoding="utf-8") == payload
    assert all((tmp_path / backup).read_bytes() == path.read_bytes() for backup in backups)

    # 修好之后可以正常读写
    path.write_text("{}", encoding="utf-8")
    assert tm.add_local_term("源", "target") == 1
    assert tm.load_local_terms() == {"源": "target"}
    assert tm.LAST_LOAD_ERROR == ""


@pytest.mark.parametrize("legacy_exists", [False, True])
def test_corrupt_local_terms_backups_do_not_overwrite_within_same_second(monkeypatch, legacy_exists):
    path = Path(terminology.LOCAL_TERMS_PATH)
    stamp = "20261209_123456"
    monkeypatch.setattr(terminology.time, "strftime", lambda *args: stamp)
    expected = set()
    if legacy_exists:
        legacy = path.with_name(f"{path.name}.bad-{stamp}")
        legacy.write_bytes(b"previous recovery")
        expected.add(b"previous recovery")

    for payload in (b"{ first broken", b"{ second broken"):
        path.write_bytes(payload)
        assert terminology.load_local_terms() == {}
        expected.add(payload)
        backups = list(path.parent.glob(f"{path.name}.bad-{stamp}*"))
        assert {backup.read_bytes() for backup in backups} == expected
        assert any(backup.read_bytes() == payload and backup.name in terminology.LAST_LOAD_ERROR
                   for backup in backups)
        assert path.read_bytes() == payload


def test_corrupt_local_terms_failed_backup_does_not_leave_a_partial_copy(monkeypatch):
    path = Path(terminology.LOCAL_TERMS_PATH)
    path.write_bytes(b"{ broken")

    def write_part_and_fail(source, target):
        target.write(source.read(1))
        raise OSError("disk full")

    def copy_path_and_fail(source, target):
        with open(source, "rb") as original, open(target, "wb") as backup:
            write_part_and_fail(original, backup)

    monkeypatch.setattr(shutil, "copyfile", copy_path_and_fail)
    monkeypatch.setattr(shutil, "copyfileobj", write_part_and_fail)
    assert terminology.load_local_terms() == {}
    assert path.read_bytes() == b"{ broken"
    assert "无法解析" in terminology.LAST_LOAD_ERROR
    assert "已备份" not in terminology.LAST_LOAD_ERROR
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("payload", [
    '["Gold Coin"]', '"Gold Coin"', "42",
    '{"旧词": "Old Term", "金币": null}', '{"金币": ["Coin"]}',
])
def test_load_terms_refetches_invalid_cache(monkeypatch, payload):
    cache = Path(terminology.CACHE_PATH)
    local = Path(terminology.LOCAL_TERMS_PATH)
    cache.write_text(payload, encoding="utf-8")
    local.write_text('{"金币": "Local Coin"}', encoding="utf-8")
    original_local = local.read_bytes()
    fresh = {"金币": "Gold Coin", "城堡": "Castle"}
    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR_CODE", "")
    monkeypatch.setattr(terminology, "fetch_terms", lambda: dict(fresh))

    assert terminology.load_terms() == {"金币": "Local Coin", "城堡": "Castle"}
    assert json.loads(cache.read_text(encoding="utf-8")) == fresh
    assert local.read_bytes() == original_local
    assert not terminology.LAST_FETCH_ERROR


def test_load_terms_uses_local_terms_if_invalid_cache_cannot_refresh(monkeypatch):
    cache = Path(terminology.CACHE_PATH)
    local = Path(terminology.LOCAL_TERMS_PATH)
    cache.write_text('{"金币": 42}', encoding="utf-8")
    local.write_text('{"城堡": "Castle"}', encoding="utf-8")
    original_cache = cache.read_bytes()

    def unavailable():
        raise TimeoutError("offline")

    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR_CODE", "")
    monkeypatch.setattr(terminology, "fetch_terms", unavailable)

    assert terminology.load_terms() == {"城堡": "Castle"}
    assert terminology.LAST_FETCH_ERROR_CODE == "fetch_failed"
    assert cache.read_bytes() == original_cache


def test_load_terms_reuses_valid_cache_and_applies_local_override(monkeypatch):
    cache = Path(terminology.CACHE_PATH)
    local = Path(terminology.LOCAL_TERMS_PATH)
    cache.write_text('{"金币": "Gold Coin", "城堡": "Castle"}', encoding="utf-8")
    local.write_text('{"金币": "Local Coin"}', encoding="utf-8")
    original_cache = cache.read_bytes()
    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR", "previous refresh failed")
    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR_CODE", "fetch_failed")
    monkeypatch.setattr(terminology, "fetch_terms", lambda: pytest.fail("unexpected refresh"))

    assert terminology.load_terms() == {"金币": "Local Coin", "城堡": "Castle"}
    assert cache.read_bytes() == original_cache
    assert not terminology.LAST_FETCH_ERROR
    assert not terminology.LAST_FETCH_ERROR_CODE


@pytest.mark.parametrize(("error", "code"), [
    (TimeoutError("offline"), "fetch_failed"),
    (terminology.TermsError("need_token", "no token"), "need_token"),
    (None, "fetch_failed"),
])
def test_force_refresh_falls_back_to_cache_and_keeps_warning(monkeypatch, error, code):
    cache = Path(terminology.CACHE_PATH)
    local = Path(terminology.LOCAL_TERMS_PATH)
    cache.write_text('{"金币": "Gold Coin", "城堡": "Castle"}', encoding="utf-8")
    local.write_text('{"金币": "Local Coin"}', encoding="utf-8")
    original_cache = cache.read_bytes()
    original_local = local.read_bytes()

    def unavailable():
        if error is not None:
            raise error
        return {}

    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR_CODE", "")
    monkeypatch.setattr(terminology, "fetch_terms", unavailable)

    assert terminology.load_terms(force_refresh=True) == {"金币": "Local Coin", "城堡": "Castle"}
    assert terminology.LAST_FETCH_ERROR
    assert terminology.LAST_FETCH_ERROR_CODE == code
    if error is not None:
        assert str(error) in terminology.LAST_FETCH_ERROR
    assert cache.read_bytes() == original_cache
    assert local.read_bytes() == original_local


def test_force_refresh_replaces_cache_but_not_local_overrides(monkeypatch):
    cache = Path(terminology.CACHE_PATH)
    local = Path(terminology.LOCAL_TERMS_PATH)
    cache.write_text('{"金币": "Gold Coin", "城堡": "Castle"}', encoding="utf-8")
    local.write_text('{"金币": "Local Coin"}', encoding="utf-8")
    original_local = local.read_bytes()
    fresh = {"金币": "New Coin", "桥": "Bridge"}
    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR", "previous refresh failed")
    monkeypatch.setattr(terminology, "LAST_FETCH_ERROR_CODE", "fetch_failed")
    monkeypatch.setattr(terminology, "fetch_terms", lambda: dict(fresh))

    assert terminology.load_terms(force_refresh=True) == {"金币": "Local Coin", "桥": "Bridge"}
    assert json.loads(cache.read_text(encoding="utf-8")) == fresh
    assert local.read_bytes() == original_local
    assert not terminology.LAST_FETCH_ERROR
    assert not terminology.LAST_FETCH_ERROR_CODE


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


def test_scan_all_terms_optimized_matches_naive_reference(tmp_path):
    """倒排表加速后结果必须和「逐条遍历全部术语」的朴素实现完全一致。"""
    import sqlite3

    terms = {
        "金融博物馆": "Museum of Finance",
        "皇家海军": "Royal Navy",
        "联合矿业商会": "United Mining Industry",
        "关键命中": "Critical Hits",
        "皇家礼堂": "Royal Hall",
        "矿业公司": "Mining Company",
        "旧市政厅": "Old Town Hall",
    }
    lines = [
        "Welcome to the Museum of Finance",          # 完全一致 → 不报
        "The Finance Museum of Art is amazing",      # 像但不一样 → 报
        "Royal Air Navy recruiting now",             # 共享 1 词 → 不报
        "Meet me at the Royal Hall tonight",         # 完全一致 → 不报
        "Critical Damage increased",                 # 共享 1 词 → 不报
        "The Old Miner Hall is closed",              # 共享 1 词 → 不报
        "United Mining Industries are hiring",       # 像但不一样 → 报
        "Nothing to see here",
    ]
    db = str(tmp_path / "ref.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, zh text, en text)")
    for i, en in enumerate(lines):
        con.execute("insert into lp values (?,?,?)", (str(i), "", en))
    con.commit()
    con.close()

    def naive():
        en_std, en_words = {}, {}
        for zh, en in terms.items():
            low = en.lower()
            en_std[low] = zh
            seq = terminology._seq(low)
            if len(seq) >= 2:
                en_words[low] = (zh, seq)
        out = []
        for idx, en in enumerate(lines):
            suspicious, seen = [], set()
            for w in terminology.TERM_RE.findall(en):
                low = w.lower()
                if low in seen or low in terminology.STOPWORDS or len(low) < 4:
                    continue
                seen.add(low)
                if low in en_std:
                    continue
                seq = terminology._seq(low)
                if len(seq) < 2:
                    continue
                zh = ""
                for _e, (z, e_seq) in en_words.items():
                    if seq != e_seq and terminology._close_enough(seq, e_seq):
                        zh = z
                        break
                if zh:
                    suspicious.append((w, zh))
            if suspicious:
                out.append((str(idx), en, suspicious))
        return out

    assert terminology.scan_all_terms(terms, db) == naive()


def test_local_terms_write_is_atomic(tmp_path, monkeypatch):
    """写本地术语必须是「先写 .tmp 再替换」：中途失败时原文件仍完整。"""
    path = tmp_path / "local_terms.json"
    monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(path))
    monkeypatch.setattr(terminology, "LAST_LOAD_ERROR", "", raising=False)

    terminology.add_local_term("金融城", "Financial District")
    terminology.add_local_term("联合矿业", "United Mining")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "金融城": "Financial District", "联合矿业": "United Mining"}
    assert set(tmp_path.iterdir()) == {path}
    original = path.read_bytes()

    def boom(_source, _destination):
        raise OSError("磁盘满了")

    with monkeypatch.context() as failed_replace:
        failed_replace.setattr(terminology.os, "replace", boom)
        with pytest.raises(OSError, match="磁盘满了"):
            terminology.add_local_term("新词", "New Term")

    assert path.read_bytes() == original
    assert set(tmp_path.iterdir()) == {path}


def test_overlapping_term_cache_writes_have_distinct_staging_files(tmp_path, monkeypatch):
    path = tmp_path / "terms_cache.json"
    outer = {"城堡": "Castle"}
    inner = {"金币": "Gold Coin"}
    stages = []
    original_replace = terminology.os.replace

    def interleave(source, destination):
        stages.append(Path(source))
        assert Path(destination) == path
        assert Path(source).parent == tmp_path
        if len(stages) == 1:
            terminology._write_json_atomic(str(path), inner)
            assert json.loads(path.read_text(encoding="utf-8")) == inner
        original_replace(source, destination)

    monkeypatch.setattr(terminology.os, "replace", interleave)
    terminology._write_json_atomic(str(path), outer)

    assert len(set(stages)) == 2
    assert json.loads(path.read_text(encoding="utf-8")) == outer
    assert set(tmp_path.iterdir()) == {path}


@pytest.mark.parametrize("fail_write", [False, True], ids=["complete", "partial"])
def test_term_write_preserves_existing_tmp_file(tmp_path, monkeypatch, fail_write):
    path = tmp_path / "local_terms.json"
    tmp_file = path.with_suffix(".json.tmp")
    tmp_file.write_bytes(b"existing file")
    original = '{"旧词": "Old Term"}'.encode("utf-8")
    path.write_bytes(original)
    replacement = {"新词": "New Term"}

    def interrupted(_data, stream, **_options):
        stream.write("{")
        raise OSError("simulated write failure")

    if fail_write:
        with monkeypatch.context() as failed_write:
            failed_write.setattr(terminology.json, "dump", interrupted)
            with pytest.raises(OSError, match="simulated write failure"):
                terminology._write_json_atomic(str(path), replacement)
        assert path.read_bytes() == original
    else:
        terminology._write_json_atomic(str(path), replacement)
        assert json.loads(path.read_text(encoding="utf-8")) == replacement

    assert tmp_file.read_bytes() == b"existing file"
    assert set(tmp_path.iterdir()) == {path, tmp_file}


def test_clear_local_terms_leaves_valid_empty_file(tmp_path, monkeypatch):
    import json

    path = tmp_path / "local_terms.json"
    monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(path))
    monkeypatch.setattr(terminology, "LAST_LOAD_ERROR", "", raising=False)
    terminology.add_local_term("甲", "A")
    assert terminology.clear_local_terms() is True
    assert json.loads(path.read_text(encoding="utf-8")) == {}


def test_fetch_terms_reports_missing_cli_output(monkeypatch, tmp_path):
    """lark-cli 没跑起来（没装、登录失效）时给可读原因，不再只剩 JSONDecodeError。"""
    import types

    monkeypatch.setattr(terminology, "CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))
    monkeypatch.setattr(terminology, "feishu_token", lambda: "fake")
    monkeypatch.setattr(terminology.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(
                            returncode=1, stdout="",
                            stderr="'lark-cli' is not recognized as a command"))
    assert terminology.load_terms(force_refresh=True) == {}
    assert terminology.LAST_FETCH_ERROR_CODE == "fetch_failed"
    assert "退出码 1" in terminology.LAST_FETCH_ERROR
    assert "not recognized" in terminology.LAST_FETCH_ERROR


def test_fetch_terms_reports_non_json_output_and_error_payload(monkeypatch, tmp_path):
    """返回的不是 JSON、或 ok=false，都要带上真正的原因（不再「Expecting value」）。"""
    import json as _json
    import types

    monkeypatch.setattr(terminology, "CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(terminology, "LOCAL_TERMS_PATH", str(tmp_path / "local.json"))
    monkeypatch.setattr(terminology, "feishu_token", lambda: "fake")

    monkeypatch.setattr(terminology.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(
                            returncode=0, stdout="<html>login required</html>", stderr=""))
    assert terminology.load_terms(force_refresh=True) == {}
    assert terminology.LAST_FETCH_ERROR_CODE == "fetch_failed"
    assert "不是 JSON" in terminology.LAST_FETCH_ERROR

    monkeypatch.setattr(terminology.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(
                            returncode=0,
                            stdout=_json.dumps({"ok": False,
                                                "error": {"message": "token expired"}}),
                            stderr=""))
    assert terminology.load_terms(force_refresh=True) == {}
    assert terminology.LAST_FETCH_ERROR_CODE == "fetch_failed"
    assert "token expired" in terminology.LAST_FETCH_ERROR
