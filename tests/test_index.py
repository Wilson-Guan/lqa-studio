# -*- coding: utf-8 -*-
"""历史索引（index.py，SQLite）单元测试。

这一层驱动历史页的搜索/过滤/统计/清理，参数多、易出错（此前就出现过
「标签说最多 200 条、SQL 实际 LIMIT 100」的对不上），先把行为钉住。
"""
import os

import pytest

import index


@pytest.fixture()
def db(monkeypatch, tmp_path):
    path = tmp_path / "history.db"
    monkeypatch.setattr(index, "DB_PATH", str(path))
    index.init()
    return path


def _mk(tmp_path, name, kind="shot", text="", age=0.0, size=None):
    p = tmp_path / name
    p.write_bytes(b"x" * (size if size is not None else 10))
    index.add(kind, str(p), text)
    if age:
        import sqlite3
        import time
        con = sqlite3.connect(index.DB_PATH)
        con.execute("UPDATE items SET created=? WHERE path=?", (time.time() - age, str(p)))
        con.commit()
        con.close()
    return str(p)


def test_add_and_search_by_name_and_text(db, tmp_path):
    _mk(tmp_path, "shot_a.png", text="damage tooltip")
    _mk(tmp_path, "audio_b.wav", kind="audio", text="voice line")
    assert len(index.search("")) == 2
    assert len(index.search("shot_a")) == 1
    assert len(index.search("tooltip")) == 1
    assert index.search("tooltip")[0][2] == "shot_a.png"


def test_search_kind_filter_and_limit(db, tmp_path):
    for i in range(5):
        _mk(tmp_path, "shot_%d.png" % i, kind="shot")
    _mk(tmp_path, "clip.mp4", kind="video")
    assert len(index.search("", kind="shot")) == 5
    assert len(index.search("", kind="video")) == 1
    assert len(index.search("", limit=3)) == 3
    assert index.count_matches("", kind="shot") == 5
    assert index.count_matches("", kind="video") == 1


def test_search_date_range(db):
    import sqlite3
    from contextlib import closing
    from datetime import datetime

    from utils import parse_date_range

    records = (
        ("old.png", datetime(2026, 1, 12, 12)),
        ("start.png", datetime(2026, 1, 15)),
        ("new.png", datetime(2026, 1, 15, 12)),
        ("last.png", datetime(2026, 1, 15, 23, 59, 59, 500000)),
        ("next.png", datetime(2026, 1, 16)),
    )
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executemany(
            "INSERT INTO items (kind, path, name, created) VALUES ('shot', ?, ?, ?)",
            [(name, name, created.timestamp()) for name, created in records],
        )

    lower, upper, error = parse_date_range("2026-01-15", "2026-01-15")
    assert not error
    assert [row[2] for row in index.search("", date_from=lower)] == [
        "next.png", "last.png", "new.png", "start.png",
    ]
    assert [row[2] for row in index.search("", date_to=upper)] == [
        "last.png", "new.png", "start.png", "old.png",
    ]
    filters = dict(date_from=lower, date_to=upper)
    expected = ["last.png", "new.png", "start.png"]
    assert [row[2] for row in index.search("", **filters)] == expected
    page, _, total = index.search_page("", len(expected), **filters)
    assert [row[2] for row in page] == expected
    assert total == index.count_matches("", **filters) == len(expected)


def test_search_order_by_size(db, tmp_path):
    _mk(tmp_path, "small.png", size=10)
    _mk(tmp_path, "big.png", size=5000)
    by_size = index.search("", order="size")
    assert by_size[0][2] == "big.png"


def test_stats_and_today_count(db, tmp_path):
    _mk(tmp_path, "a.png", kind="shot", size=100)
    _mk(tmp_path, "b.png", kind="shot", size=200)
    _mk(tmp_path, "c.wav", kind="audio", size=50)
    per_kind, total = index.stats()
    assert per_kind["shot"] == (2, 300)
    assert per_kind["audio"] == (1, 50)
    assert total == (3, 350)
    assert index.today_count() >= 3


def test_delete_by_path_and_missing(db, tmp_path):
    keep = _mk(tmp_path, "keep.png")
    gone = _mk(tmp_path, "gone.png")
    os.remove(gone)
    assert index.delete_missing() == 1
    names = [r[2] for r in index.search("")]
    assert names == ["keep.png"]
    assert index.delete_by_path(keep) == 1
    assert index.search("") == []
    assert index.count() == 0


def test_delete_missing_reports_only_rows_removed(db, tmp_path):
    registered = str(tmp_path / "registered.png")
    unregistered = str(tmp_path / "unregistered.png")
    assert index.add("shot", registered)

    assert index.delete_missing([registered, registered, unregistered]) == 1
    assert index.count() == 0


def test_judgment_stats(db):
    index.add_judgment("k1", "missing_term", "CD")
    index.add_judgment("k2", "missing_term", "CD")
    index.add_judgment("k3", "word_order", "")
    rows, total = index.judgment_stats()
    assert total == 3
    assert rows[0][2] == 2, "高频问题应排在最前"


def test_search_on_broken_db_returns_empty(monkeypatch, tmp_path):
    """数据库文件坏掉时不能抛异常，界面应拿到空结果。"""
    bad = tmp_path / "broken.db"
    bad.write_bytes(b"not a sqlite database")
    monkeypatch.setattr(index, "DB_PATH", str(bad))
    assert index.search("x") == []
    assert index.count_matches("x") == 0
    assert index.stats() == ({}, (0, 0))


def test_same_file_added_twice_keeps_single_row(db, tmp_path):
    """同一路径重复登记不能变成两条历史记录（旧条目的文本还是过期的）。"""
    p = tmp_path / "dup.png"
    p.write_bytes(b"x")
    index.add("shot", str(p), "old text")
    index.add("shot", str(p), "new text")
    rows = index.search("")
    assert len(rows) == 1
    assert rows[0][4] == "new text"


def test_corrupt_db_is_backed_up_and_rebuilt(tmp_path, monkeypatch):
    """history.db 坏了不能从此静默丢记录：应备份重建，并留下说明。"""
    import index

    db = tmp_path / "history.db"
    monkeypatch.setattr(index, "DB_PATH", str(db))
    db.write_bytes(b"not a sqlite database" * 50)

    assert index.init() is True
    assert index.LAST_REPAIR, "应记下修复说明"
    assert [p for p in os.listdir(str(tmp_path)) if ".bad-" in p], "坏库要备份"

    shot = tmp_path / "a.png"
    shot.write_bytes(b"x")
    index.add("shot", str(shot), "hello")
    assert index.count() == 1

    # 修复说明只取走一次，之后健康检查是干净的
    assert index.take_repair()
    assert index.take_repair() == ""
    assert index.health() == ""


@pytest.mark.parametrize("denied_suffix", ["", "-shm"], ids=["database", "sidecar"])
def test_corrupt_database_preserves_all_files_if_backup_fails(tmp_path, monkeypatch, denied_suffix):
    import sqlite3

    path = tmp_path / "history.db"
    contents = {"": b"damaged database", "-wal": b"unmerged history",
                "-shm": b"shared state", "-journal": b"rollback journal"}
    for suffix, payload in contents.items():
        path.with_name(path.name + suffix).write_bytes(payload)
    monkeypatch.setattr(index, "DB_PATH", str(path))
    create_calls = []

    def fail_to_create():
        create_calls.append("create")
        raise sqlite3.DatabaseError("file is not a database")

    replace = os.replace

    def denied(source, destination):
        if str(source) == str(path) + denied_suffix:
            raise PermissionError("synthetic backup access denied")
        replace(source, destination)

    monkeypatch.setattr(index, "_create", fail_to_create)
    monkeypatch.setattr(os, "replace", denied)
    assert index.init() is False
    assert {suffix: path.with_name(path.name + suffix).read_bytes() for suffix in contents} == contents
    assert tuple(tmp_path.glob("history.db.bad-*")) == ()
    assert create_calls == ["create"]
    assert "synthetic backup access denied" in index.take_repair()


def test_corrupt_database_reports_backup_path_if_restore_is_blocked(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "history.db"
    wal = path.with_name(path.name + "-wal")
    path.write_bytes(b"damaged database")
    wal.write_bytes(b"unmerged history")
    monkeypatch.setattr(index, "DB_PATH", str(path))
    replace = os.replace

    def fail_to_create():
        raise sqlite3.DatabaseError("file is not a database")

    def deny_partial(source, destination):
        if source == str(path) or destination == str(wal):
            raise PermissionError("synthetic move denied")
        replace(source, destination)

    monkeypatch.setattr(index, "_create", fail_to_create)
    monkeypatch.setattr(os, "replace", deny_partial)
    assert index.init() is False
    assert path.read_bytes() == b"damaged database"
    backups = list(tmp_path.glob("history.db.bad-*"))
    assert len(backups) == 1 and backups[0].read_bytes() == b"unmerged history"
    assert backups[0].name in index.take_repair()


def test_corrupt_database_reports_failed_rebuild_without_losing_backup(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "history.db"
    payload = b"damaged database"
    path.write_bytes(payload)
    monkeypatch.setattr(index, "DB_PATH", str(path))
    create_calls = iter((sqlite3.DatabaseError("file is not a database"),
                         PermissionError("synthetic rebuild access denied")))

    def fail_to_create():
        raise next(create_calls)

    monkeypatch.setattr(index, "_create", fail_to_create)
    assert index.init() is False
    backups = list(tmp_path.glob("history.db.bad-*"))
    assert len(backups) == 1 and backups[0].read_bytes() == payload
    assert "synthetic rebuild access denied" in index.take_repair()


def test_locked_schema_initialization_does_not_quarantine_database(db, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    shot = _mk(tmp_path, "kept.png", text="saved text")
    with (closing(sqlite3.connect(db)) as owner,
          closing(sqlite3.connect(db, timeout=0)) as contender):
        owner.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked") as busy:
            contender.execute("CREATE TABLE other (name TEXT)")
    monkeypatch.setattr(index, "_READY_PATH", None)
    real_create = index._create

    def fail_once():
        monkeypatch.setattr(index, "_create", real_create)
        raise busy.value

    monkeypatch.setattr(index, "_create", fail_once)
    assert index.init() is False
    assert index.LAST_REPAIR == ""
    assert list(tmp_path.glob("history.db.bad-*")) == []
    assert index.init() is True
    assert [(row[1], row[4]) for row in index.search("")] == [(shot, "saved text")]


@pytest.mark.parametrize("problem", [
    "attempt to write a readonly database",
    "disk I/O error",
    "database or disk is full",
    "unable to open database file",
])
def test_schema_access_error_is_not_treated_as_corruption(db, tmp_path, monkeypatch, problem):
    import sqlite3

    shot = _mk(tmp_path, "kept.png", text="saved text")
    monkeypatch.setattr(index, "_READY_PATH", None)

    def denied():
        raise sqlite3.OperationalError(problem)

    with monkeypatch.context() as access:
        access.setattr(index, "_create", denied)
        assert index.init() is False
    assert index.LAST_REPAIR == ""
    assert list(tmp_path.glob("history.db.bad-*")) == []
    assert [(row[1], row[4]) for row in index.search("")] == [(shot, "saved text")]


def test_add_judgments_batch(tmp_path, monkeypatch):
    """批量写判读问题：逐条要 10ms/条，全量扫描上千条就白等几十秒。"""
    import index

    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "h.db"))
    rows = [("1001", "术语", "A→B"), ("1002", "术语", "C→D")]
    assert index.add_judgments(rows) == 2
    stats, total = index.judgment_stats()
    assert total == 2
    assert index.add_judgments([]) == 0


def test_search_offset_pages_without_gaps_or_dupes(db, tmp_path):
    """「加载更多」靠 offset 翻页：同大小、同秒写入的条目也不能重复或漏行。"""
    for i in range(7):
        _mk(tmp_path, "shot_%02d.png" % i, kind="shot", size=100)   # 大小全相同
    pages = []
    for off in (0, 3, 6):
        pages.append([r[2] for r in index.search("", limit=3, offset=off)])
    flat = [n for page in pages for n in page]
    assert len(flat) == 7
    assert len(set(flat)) == 7, "翻页出现重复：%r" % flat
    assert flat == [r[2] for r in index.search("", limit=10)]
    assert index.search("", limit=3, offset=100) == []


@pytest.mark.parametrize("order", ["created", "size"])
def test_search_page_keeps_order_across_tied_and_null_sort_values(db, tmp_path, order):
    import sqlite3
    from contextlib import closing

    paths = [_mk(tmp_path, f"item_{number}.png", text="line 100%", size=8) for number in range(5)]
    _mk(tmp_path, "literal_decoy.png", text="line 100x")
    _mk(tmp_path, "wrong_kind.wav", kind="audio", text="line 100%")
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.executemany("UPDATE items SET created=1000 WHERE path=?",
                               [(path,) for path in paths])
        if order == "size":
            connection.executemany("UPDATE items SET size=NULL WHERE path=?",
                                   [(path,) for path in paths[1:3]])
        else:
            connection.executemany("UPDATE items SET created=NULL WHERE path=?",
                                   [(path,) for path in paths[1:3]])

    filters = dict(kind="shot", order=order)
    if order == "size":
        filters.update(date_from=900, date_to=1100)
        _mk(tmp_path, "wrong_date.png", text="line 100%")
    expected = index.search("100%", **filters)
    assert [row[1] for row in expected] == [paths[number] for number in (4, 3, 0, 2, 1)]
    page, cursor, total = index.search_page("100%", 2, **filters)
    assert page == expected[:2] and total == 5 and cursor is not None
    following, cursor, total = index.search_page("100%", 2, cursor=cursor, **filters)
    assert following == expected[2:4] and total is None and cursor is not None
    last, cursor, total = index.search_page("100%", 2, cursor=cursor, **filters)
    assert last == expected[4:] and cursor is None and total is None


def test_judgment_rows_newest_first_and_limited(db):
    import sqlite3
    import time
    for i in range(5):
        index.add_judgment("idx_%d" % i, "占位符", "detail %d" % i)
    # 手动错开时间，验证「最新在前」
    con = sqlite3.connect(index.DB_PATH)
    for i in range(5):
        con.execute("UPDATE judgments SET created=? WHERE idx=?", (time.time() - i, "idx_%d" % i))
    con.commit()
    con.close()
    rows = index.judgment_rows()
    assert [r[0] for r in rows] == ["idx_0", "idx_1", "idx_2", "idx_3", "idx_4"]
    assert len(index.judgment_rows(limit=2)) == 2


def test_write_error_is_reported_not_swallowed(tmp_path, monkeypatch):
    """写库失败要能报出来：静默失败会让截图「看起来进了历史」。"""
    bad = tmp_path / "no_such_dir" / "history.db"
    monkeypatch.setattr(index, "DB_PATH", str(bad))
    monkeypatch.setattr(index, "LAST_WRITE_ERROR", "")
    assert index.add("shot", str(tmp_path / "a.png")) is False
    err = index.take_write_error()
    assert err, "失败原因不能为空"
    assert index.take_write_error() == "", "取走一次后应清空"

    # 正常路径仍然返回 True 且不留下错误
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "ok.db"))
    monkeypatch.setattr(index, "LAST_WRITE_ERROR", "")
    assert index.add("shot", str(tmp_path / "b.png")) is True
    assert index.take_write_error() == ""


def test_clear_judgments_keeps_items(db, tmp_path):
    """清台账只清统计，历史条目和文件都不动。"""
    _mk(tmp_path, "keep.png")
    for i in range(4):
        index.add_judgment("idx_%d" % i, "占位符", "x")
    assert index.judgment_stats()[1] == 4
    assert index.clear_judgments() == 4
    assert index.judgment_stats()[1] == 0
    assert index.count() == 1, "历史条目不能被台账清空带走"


def test_init_runs_schema_once_per_path(tmp_path, monkeypatch):
    """同一路径不重复建表：每次写都跑一遍建表脚本会多抢一次写锁。"""
    calls = []
    real_create = index._create

    def counting():
        calls.append(1)
        real_create()

    monkeypatch.setattr(index, "_create", counting)
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "a.db"))
    monkeypatch.setattr(index, "_READY_PATH", None)
    index.init()
    index.init()
    index.init()
    assert len(calls) == 1, calls

    # 换成另一个库（测试里很常见）要重新建表
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "b.db"))
    index.init()
    assert len(calls) == 2, calls


def test_burst_adds_all_land(tmp_path, monkeypatch):
    """连续 300 次登记不能丢：写锁争用时靠重试，不靠运气。"""
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "burst.db"))
    monkeypatch.setattr(index, "_READY_PATH", None)
    for i in range(300):
        p = tmp_path / ("f%03d.png" % i)
        p.write_bytes(b"x")
        assert index.add("shot", str(p)) is True, i
    assert index.count() == 300


def test_read_retries_on_locked(db, tmp_path, monkeypatch):
    """读库遇到一次 database is locked 要重试，而不是当成「没有记录」。"""
    import sqlite3
    _mk(tmp_path, "one.png")
    real = sqlite3.connect
    calls = []

    def flaky(*a, **k):
        if not calls:
            calls.append(1)
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)

    monkeypatch.setattr(index.sqlite3, "connect", flaky)
    assert index.count() == 1, "第一次锁失败后应重试成功"
    assert len(index.search("")) == 1


def test_concurrent_writes_and_reads_stay_consistent(tmp_path, monkeypatch):
    """并发登记 + 同时搜索：不丢记录、读不报错（自动 OCR/监听目录会这样跑）。"""
    import threading

    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "cc.db"))
    monkeypatch.setattr(index, "_READY_PATH", None)
    files = []
    for i in range(60):
        p = tmp_path / ("cc_%02d.png" % i)
        p.write_bytes(b"x")
        files.append(str(p))

    start = threading.Barrier(5)
    errors = []
    write_ok = []

    def writer(chunk):
        start.wait()
        for p in chunk:
            try:
                write_ok.append(index.add("shot", p))
            except Exception as e:
                errors.append(e)

    def reader():
        start.wait()
        for _ in range(40):
            try:
                index.search("cc_", 50)
                index.count()
                index.count_matches("cc_")
            except Exception as e:
                errors.append(e)

    writers = [threading.Thread(target=writer, args=(files[i::3],)) for i in range(3)]
    readers = [threading.Thread(target=reader) for _ in range(2)]
    for t in writers + readers:
        t.start()
    for t in writers + readers:
        t.join(20)

    assert not errors, errors[:3]
    assert all(write_ok), "所有写入都应成功（锁冲突靠重试解决）"
    assert index.count() == 60, index.count()


def test_delete_missing_can_be_scoped(db, tmp_path):
    """清理失效可以只清理指定路径（历史页当前筛选），不碰筛选外。"""
    a = _mk(tmp_path, "a.png")
    b = _mk(tmp_path, "b.png")
    c = _mk(tmp_path, "c.png")
    import os
    os.remove(a)
    os.remove(b)
    # 只清理 a
    assert index.delete_missing([a]) == 1
    left = [r[1] for r in index.search("")]
    assert a not in left and b in left and c in left
    # 全库清理把 b 也清掉
    assert index.delete_missing() == 1
    assert [r[1] for r in index.search("")] == [c]


def test_write_retry_survives_long_lock(db, monkeypatch):
    """写锁被占好几轮也要等到（以前 4 次×0.1s 就放弃，偶发丢一条）。"""
    import sqlite3
    calls = []

    def fn(con):
        calls.append(1)
        if len(calls) < 5:
            raise sqlite3.OperationalError("database is locked")
        con.execute("INSERT INTO items (kind, path, name, size, text, created) "
                    "VALUES ('shot','p','p',0,'',0)")

    monkeypatch.setattr(index.time, "sleep", lambda s: None)
    assert index._write_with_retry(fn) is True
    assert len(calls) == 5
    assert index.count() == 1


def test_count_missing_scoped(db, tmp_path):
    """清理前要知道会删几条；给了路径就只数这些。"""
    a = _mk(tmp_path, "a.png")
    b = _mk(tmp_path, "b.png")
    import os
    os.remove(a)
    assert index.count_missing() == 1
    assert index.count_missing([a]) == 1
    assert index.count_missing([b]) == 0


@pytest.mark.parametrize("operation", ["scoped", "all", "prune"])
def test_missing_cleanup_keeps_entries_that_cannot_be_checked(db, tmp_path, monkeypatch, operation):
    gone = str(tmp_path / "gone.png")
    denied = str(tmp_path / "denied.png")
    offline = str(tmp_path / "offline.png")
    present = _mk(tmp_path, "present.png")
    for path in (gone, denied, offline):
        assert index.add("shot", path)
    stat = os.stat

    def stat_with_unavailable_paths(path, *args, **kwargs):
        if path == denied:
            raise PermissionError("synthetic access denied")
        if path == offline:
            unavailable = FileNotFoundError("synthetic network path unavailable")
            unavailable.winerror = 53
            raise unavailable
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat_with_unavailable_paths)
    if operation == "prune":
        count = index.prune(30, dry_run=True, missing=True)
        removed = index.prune(30, missing=True)
    else:
        scope = [gone, denied, offline] if operation == "scoped" else None
        count = index.count_missing(scope)
        removed = index.delete_missing(scope)
    assert (count, removed) == (1, 1)
    assert {row[1] for row in index.search("")} == {present, denied, offline}


def test_write_retry_treats_readonly_as_transient(db, monkeypatch):
    """Windows 上偶发「attempt to write a readonly database」也要重试。"""
    import sqlite3
    calls = []

    def fn(con):
        calls.append(1)
        if len(calls) < 3:
            raise sqlite3.OperationalError("attempt to write a readonly database")
        con.execute("INSERT INTO items (kind, path, name, size, text, created) "
                    "VALUES ('shot','p','p',0,'',0)")

    monkeypatch.setattr(index.time, "sleep", lambda s: None)
    assert index._write_with_retry(fn) is True
    assert len(calls) == 3
    assert index.count() == 1
    assert index.take_write_error() == ""
def test_write_retries_transient_readonly(monkeypatch, tmp_path):
    """Windows 上杀毒/同步盘会短暂把 history.db 变成「只读」，要重试而不是丢记录。

    实测：连续写 250 条时偶尔有一条抛 `attempt to write a readonly database`，
    以前只认 "locked"，这条就直接判失败、记录消失。
    """
    import sqlite3
    import index as ix

    db = tmp_path / "h.db"
    monkeypatch.setattr(ix, "DB_PATH", str(db))
    monkeypatch.setattr(ix, "_READY_PATH", None)
    ix.LAST_WRITE_ERROR = ""

    real = sqlite3.connect
    state = {"n": 0}

    def flaky(path, *a, **kw):
        state["n"] += 1
        if state["n"] == 2:      # 第二刀模拟瞬时只读
            raise sqlite3.OperationalError("attempt to write a readonly database")
        return real(path, *a, **kw)

    monkeypatch.setattr(ix.sqlite3, "connect", flaky)
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    ok = ix.add("shot", str(f))
    monkeypatch.setattr(ix.sqlite3, "connect", real)
    assert ok is True, ix.take_write_error()
    assert ix.count() == 1


def test_db_uses_wal_and_sidecars_are_gitignored(db):
    """历史库用 WAL：读写互不阻塞；伴随文件不应进版本库。"""
    import sqlite3
    con = sqlite3.connect(index.DB_PATH)
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    con.close()
    assert mode.lower() == "wal", mode

    # .gitignore 覆盖 WAL 伴随文件
    import io
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with io.open(os.path.join(root, ".gitignore"), encoding="utf-8") as fh:
        body = fh.read()
    assert "*-wal" in body and "*-shm" in body


def test_health_meta_reports_mode_and_count(db, tmp_path):
    """诊断用：日志模式与条目数要能取到。"""
    _mk(tmp_path, "a.png")
    _mk(tmp_path, "b.png")
    mode, items = index.health_meta()
    assert mode.lower() == "wal", mode
    assert items == 2


def test_delete_by_path_does_not_create_a_missing_database(tmp_path, monkeypatch):
    database = tmp_path / "never-created.db"
    monkeypatch.setattr(index, "DB_PATH", str(database))

    assert index.delete_by_path(str(tmp_path / "not-indexed.png")) == 0
    assert not database.exists()


def test_delete_all_does_not_create_a_missing_database(tmp_path, monkeypatch):
    database = tmp_path / "never-created.db"
    monkeypatch.setattr(index, "DB_PATH", str(database))

    assert index.delete_all() == 0
    assert not database.exists()
    assert index.vacuum() is False
    assert not database.exists()


def test_delete_all_reclaims_space(db, tmp_path):
    """「清空全部」后库文件占用应回落（删空只留 freelist 等于没释放）。"""
    import os
    import sqlite3

    for i in range(300):
        _mk(tmp_path, "big_%03d.png" % i, text="x" * 800)
    size_before = os.path.getsize(index.DB_PATH)
    assert index.delete_all() == 300
    con = sqlite3.connect(index.DB_PATH)
    free = con.execute("PRAGMA freelist_count").fetchone()[0]
    con.close()

    assert index.count() == 0
    assert free == 0, "VACUUM 之后不应残留空闲页"
    assert os.path.getsize(index.DB_PATH) <= size_before


def test_search_treats_wildcards_as_literal(db, tmp_path):
    """搜「100%」「player_name」不能把 % / _ 当通配符（LQA 文案里很常见）。"""
    _mk(tmp_path, "a.png", text="100% done")
    _mk(tmp_path, "b.png", text="1000 done")
    _mk(tmp_path, "c.png", text="player_name here")
    _mk(tmp_path, "d.png", text="playerXname here")

    assert [os.path.basename(r[1]) for r in index.search("100%")] == ["a.png"]
    assert index.count_matches("100%") == 1
    assert sorted(os.path.basename(r[1]) for r in index.search("100")) == ["a.png", "b.png"]

    assert [os.path.basename(r[1]) for r in index.search("player_name")] == ["c.png"]
    assert index.count_matches("player_name") == 1
    assert len(index.search("player")) == 2


def test_survives_db_file_deleted_underneath(db, tmp_path):
    """库文件被删/被同步盘换掉后要自愈：不能因为「建过表」的缓存标记就永远写不进去。"""
    import os

    _mk(tmp_path, "one.png")
    assert index.count() == 1

    os.remove(index.DB_PATH)

    assert index.count() == 0          # 不是 1（旧记录确实没了），也不该抛异常
    _mk(tmp_path, "two.png")
    assert index.count() == 1
    assert [r[2] for r in index.search("")] == ["two.png"]


def test_prune_by_age_dry_run_and_delete(db, tmp_path):
    """按天数清理旧记录：dry-run 只报数，真删只删索引不动文件。"""
    import time as _t
    import os

    old = _mk(tmp_path, "old.png")
    new = _mk(tmp_path, "new.png")
    import sqlite3
    con = sqlite3.connect(index.DB_PATH)
    con.execute("UPDATE items SET created=? WHERE path=?",
                (_t.time() - 40 * 86400, old))
    con.commit()
    con.close()

    assert index.prune(30, dry_run=True) == 1
    assert index.count() == 2, "dry-run 不能真删"

    assert index.prune(30) == 1
    assert index.count() == 1
    names = [r[2] for r in index.search("")]
    assert names == ["new.png"]
    assert os.path.exists(old), "只删索引，文件要留着"

    assert index.prune(30) == 0
    assert index.prune(0) >= 0


def test_prune_backs_up_before_deleting(db, tmp_path):
    """真删之前整库备份：不可撤销的操作要留退路；dry-run 不备份。"""
    import glob
    import os
    import time as _t

    old = _mk(tmp_path, "old.png")
    _mk(tmp_path, "new.png")
    import sqlite3
    con = sqlite3.connect(index.DB_PATH)
    con.execute("UPDATE items SET created=? WHERE path=?", (_t.time() - 40 * 86400, old))
    con.commit()
    con.close()

    assert index.prune(30, dry_run=True) == 1
    assert glob.glob(index.DB_PATH + ".bak-*") == [], "dry-run 不该备份"
    assert index.LAST_PRUNE_BACKUP == ""

    assert index.prune(30) == 1
    baks = glob.glob(index.DB_PATH + ".bak-*")
    assert index.last_backup()[0] in baks
    assert len(baks) == 1, "真删前要留一份备份"
    assert index.LAST_PRUNE_BACKUP == baks[0]
    # 备份里仍是删之前的完整数据（2 条）
    con = sqlite3.connect(baks[0])
    assert con.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2
    con.close()
    assert os.path.exists(old)

    # 显式关掉备份也不行留残留
    assert index.prune(0, backup=False) >= 0


@pytest.mark.parametrize("state", ["missing", "damaged", "schema-missing"])
def test_prune_preview_does_not_create_repair_or_migrate_history(tmp_path, monkeypatch, state):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "history # 100%.db"
    monkeypatch.setattr(index, "DB_PATH", str(path))
    if state == "missing":
        assert index.prune(30, dry_run=True) == 0
        assert list(tmp_path.iterdir()) == []
        return
    if state == "damaged":
        path.write_bytes(b"not a database")
    else:
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("CREATE TABLE unrelated(value TEXT)")
    original = path.read_bytes()

    with pytest.raises(RuntimeError, match="not a database|no such table"):
        index.prune(30, dry_run=True)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    assert index.take_repair() == ""
    assert index.LAST_PRUNE_BACKUP == ""


def test_prune_preview_reads_committed_wal_rows(db, tmp_path):
    import sqlite3
    from contextlib import closing

    old = _mk(tmp_path, "old.png", age=40 * 86400)
    with closing(sqlite3.connect(db)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT path FROM items").fetchall() == [(old,)]
        new_missing = str(tmp_path / "missing.png")
        assert index.add("shot", new_missing)
        original = db.read_bytes()
        assert index.prune(30, dry_run=True, missing=True) == 2
        assert db.read_bytes() == original
    assert {row[1] for row in index.search("")} == {old, new_missing}


@pytest.mark.parametrize("state", ["missing", "damaged", "schema-missing"])
def test_prune_apply_does_not_create_or_rebuild_history(tmp_path, monkeypatch, state):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "history # 100%.db"
    monkeypatch.setattr(index, "DB_PATH", str(path))
    if state == "missing":
        assert index.prune(30) == 0
        assert list(tmp_path.iterdir()) == []
        return
    if state == "damaged":
        path.write_bytes(b"not a database")
    else:
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("CREATE TABLE unrelated(value TEXT)")
    original = path.read_bytes()

    with pytest.raises(RuntimeError, match="not a database|no such table"):
        index.prune(30)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    assert index.take_repair() == ""


def test_prune_apply_reports_an_active_writer_without_discarding_rows(db, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    old = _mk(tmp_path, "old.png", age=40 * 86400)
    connect = sqlite3.connect

    def connect_without_wait(*args, **kwargs):
        kwargs["timeout"] = 0
        return connect(*args, **kwargs)

    with closing(connect(db)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        monkeypatch.setattr(index.sqlite3, "connect", connect_without_wait)
        with pytest.raises(RuntimeError, match="locked"):
            index.prune(30)
    assert [row[1] for row in index.search("")] == [old]
    assert index.LAST_PRUNE_BACKUP == ""
    assert not list(tmp_path.glob("history.db.bak-*"))
    assert os.path.isfile(old)


def test_prune_keeps_history_if_backup_cannot_be_published(db, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    old = _mk(tmp_path, "old.png", age=40 * 86400, text="keep this OCR")
    real_replace = os.replace

    def reject_backup(source, destination):
        if os.path.basename(destination).startswith("history.db.bak-"):
            raise PermissionError("synthetic backup is not writable")
        return real_replace(source, destination)

    monkeypatch.setattr(os, "replace", reject_backup)
    assert index.prune(30, dry_run=True) == 1
    with pytest.raises(RuntimeError, match="synthetic backup is not writable"):
        index.prune(30)
    assert index.LAST_PRUNE_BACKUP == ""
    assert not list(tmp_path.glob("history.db.bak-*"))
    assert not list(tmp_path.glob(".history.db.bak-*"))
    assert index.search("keep this OCR")[0][1] == old
    assert os.path.isfile(old)
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_prune_snapshots_committed_wal_with_reader_active(db, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    old = _mk(tmp_path, "old.png", age=40 * 86400)
    with closing(sqlite3.connect(db)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT path FROM items").fetchall() == [(old,)]
        recent = _mk(tmp_path, "recent.png", text="committed in WAL")
        real_connect = sqlite3.connect

        def short_connection(path, *args, **kwargs):
            kwargs.setdefault("timeout", 0.05)
            return real_connect(path, *args, **kwargs)

        monkeypatch.setattr(index.sqlite3, "connect", short_connection)
        assert index.prune(30) == 1
        assert reader.execute("SELECT path FROM items").fetchall() == [(old,)]
        with closing(real_connect(index.LAST_PRUNE_BACKUP)) as backup:
            assert backup.execute("SELECT path FROM items ORDER BY id").fetchall() == [(old,), (recent,)]
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert [entry[1] for entry in index.search("")] == [recent]
    assert os.path.isfile(old)


def test_trim_backups_keeps_newest(tmp_path, monkeypatch):
    """备份只留最近几份：不然每次清理都攒一份，库本身没多大、备份反占盘。"""
    import os

    db = tmp_path / "history.db"
    db.write_bytes(b"x")
    monkeypatch.setattr(index, "DB_PATH", str(db))
    for stamp in ("20260101_010101", "20260102_010101", "20260103_010101",
                  "20260104_010101", "20260105_010101"):
        (tmp_path / ("history.db.bak-" + stamp)).write_bytes(b"y")

    removed = index.trim_backups(keep=3)
    assert removed == ["history.db.bak-20260101_010101", "history.db.bak-20260102_010101"]
    left = sorted(f for f in os.listdir(str(tmp_path)) if f.startswith("history.db.bak-"))
    assert len(left) == 3
    assert left[-1] == "history.db.bak-20260105_010101", "最新那份必须留着"

    # 没有备份 / 目录不可读也不能抛
    assert index.trim_backups(keep=3) == []


def test_last_backup_reports_newest(tmp_path, monkeypatch):
    """诊断包靠它判断「记录变少」是不是用户自己清理过。"""
    db = tmp_path / "history.db"
    db.write_bytes(b"x")
    monkeypatch.setattr(index, "DB_PATH", str(db))
    assert index.last_backup() == ("", 0.0)

    for stamp in ("20260101_010101", "20260102_010101"):
        (tmp_path / ("history.db.bak-" + stamp)).write_bytes(b"y")
    path, ts = index.last_backup()
    assert path.endswith("history.db.bak-20260102_010101")
    assert ts > 0


def test_backup_rotation_ignores_unmanaged_files_and_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "history.db"))
    old = tmp_path / "history.db.bak-20261208_110000"
    recent = tmp_path / "history.db.bak-20261209_110000_142857-ab12cd34"
    manual = tmp_path / "history.db.bak-0-manual"
    directory = tmp_path / "history.db.bak-20261209_120000"
    old.write_bytes(b"legacy backup")
    recent.write_bytes(b"recent backup")
    manual.write_bytes(b"manual backup")
    directory.mkdir()

    assert index.trim_backups(keep=1) == [old.name]
    assert not old.exists()
    assert recent.read_bytes() == b"recent backup"
    assert manual.read_bytes() == b"manual backup"
    assert directory.is_dir()


def test_last_backup_ignores_unmanaged_files_and_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "DB_PATH", str(tmp_path / "history.db"))
    manual = tmp_path / "history.db.bak-manual"
    manual.write_bytes(b"manual backup")
    (tmp_path / "history.db.bak-20261209_120000").mkdir()
    assert index.last_backup() == ("", 0.0)

    backup = tmp_path / "history.db.bak-20261209_110000_142857-ab12cd34"
    backup.write_bytes(b"automatic backup")
    assert index.last_backup() == (str(backup), backup.stat().st_mtime)


def test_prune_can_limit_to_one_kind(db, tmp_path):
    """只清某一类旧记录：截图清掉、录音留着。"""
    import time as _t
    import sqlite3

    shot = _mk(tmp_path, "old_shot.png")
    audio = _mk(tmp_path, "old_audio.wav")
    # _mk 默认记成 shot，这里把录音那条改成 audio 且都设成 40 天前
    con = sqlite3.connect(index.DB_PATH)
    con.execute("UPDATE items SET created=?", (_t.time() - 40 * 86400,))
    con.execute("UPDATE items SET kind='audio' WHERE path=?", (audio,))
    con.commit()
    con.close()

    assert index.prune(30, kind="shot", dry_run=True) == 1
    assert index.prune(30, kind="shot") == 1
    left = [r[2] for r in index.search("")]
    assert left == ["old_audio.wav"], "只该清掉截图那条"
    # 全部类清：剩下的录音这条也走
    assert index.prune(30) == 1
    assert index.count() == 0


def test_prune_can_also_drop_missing_files(db, tmp_path):
    """--missing：顺带清掉指向已删文件的记录（这类不看日期）。"""
    import time as _t
    import os
    import sqlite3

    alive = _mk(tmp_path, "alive.png")
    gone = _mk(tmp_path, "gone.png")
    con = sqlite3.connect(index.DB_PATH)
    con.execute("UPDATE items SET created=?", (_t.time(),))     # 都是「今天」的
    con.commit()
    con.close()
    os.remove(gone)

    assert index.prune(30) == 0, "只看日期的话今天的不该被删"
    assert index.prune(30, missing=True, dry_run=True) == 1
    assert index.count() == 2, "dry-run 不真删"

    assert index.prune(30, missing=True) == 1
    assert [r[2] for r in index.search("")] == ["alive.png"]
    assert os.path.exists(alive)


@pytest.mark.parametrize("dry_run", [True, False], ids=["preview", "apply"])
def test_prune_counts_old_and_missing_rows_only_once(db, tmp_path, dry_run):
    import sqlite3
    from contextlib import closing

    old_present = _mk(tmp_path, "old-present.png", age=40 * 86400)
    current_present = _mk(tmp_path, "keep.png")
    old_missing = str(tmp_path / "old-missing.png")
    current_missing = str(tmp_path / "current-missing.png")
    undated_missing = str(tmp_path / "undated-missing.png")
    other_kind = str(tmp_path / "other-kind.wav")
    for name, kind in ((old_missing, "shot"), (current_missing, "shot"),
                       (undated_missing, "shot"), (other_kind, "audio")):
        assert index.add(kind, name)
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("UPDATE items SET created=0 WHERE path IN (?, ?)",
                           (old_missing, other_kind))
        connection.execute("UPDATE items SET created=NULL WHERE path=?", (undated_missing,))

    assert index.prune(30, kind="shot", missing=True, dry_run=dry_run) == 4
    expected = {current_present, other_kind}
    if dry_run:
        expected.update((old_present, old_missing, current_missing, undated_missing))
    assert {row[1] for row in index.search("")} == expected
    assert os.path.exists(old_present) and os.path.exists(current_present)


def test_restore_backup_brings_records_back_and_snapshots_current(db, tmp_path):
    """清理只删索引、不动文件：换回清理前的库，那些记录又能搜到。"""
    a = _mk(tmp_path, "keep_a.png", text="before prune")
    b = _mk(tmp_path, "keep_b.png", text="before prune")
    old = _mk(tmp_path, "old_c.png", age=90 * 86400)
    assert index.prune(30) == 1, "老记录该被清掉"
    assert index.count() == 2

    restored, used, before = index.restore_backup()

    assert (restored, before) == (3, 2)
    assert os.path.basename(used).startswith("history.db.bak-")
    assert {row[1] for row in index.search("")} == {a, b, old}
    # 撤销前那份（2 条）也要留成备份，撤销本身能再撤销
    backups = [n for n in os.listdir(str(tmp_path)) if n.startswith("history.db.bak-")]
    assert len(backups) >= 2, backups


def test_restore_backup_drops_stale_wal(db, tmp_path):
    """恢复前必须清掉当前库的 -wal/-shm：否则旧日志会被重放到换回来的库上。"""
    import sqlite3

    _mk(tmp_path, "wal_a.png")
    snapshot = index._snapshot_before_prune()
    con = sqlite3.connect(index.DB_PATH)
    con.execute("DELETE FROM items")
    con.commit()
    con.close()
    assert index.count() == 0
    # 模拟上次异常退出留下的 WAL/SHM（正常关闭时 SQLite 会自己清掉）
    for suffix in ("-wal", "-shm"):
        with open(index.DB_PATH + suffix, "wb") as fh:
            fh.write(b"stale")

    restored, _used, _before = index.restore_backup(snapshot)

    assert restored == 1
    assert not os.path.exists(index.DB_PATH + "-wal"), "旧 WAL 没清掉"
    assert not os.path.exists(index.DB_PATH + "-shm"), "旧 SHM 没清掉"


def test_restore_backup_reports_missing_backup(db):
    with pytest.raises(index.RestoreError):
        index.restore_backup(str(db) + ".bak-20200101_000000")


def test_delete_all_snapshots_first_and_can_be_undone(db, tmp_path):
    """「清空全部」也要先整库备份：只删索引、不动文件，所以能整体撤回。"""
    a = _mk(tmp_path, "clear_a.png")
    b = _mk(tmp_path, "clear_b.wav", kind="audio")
    assert index.delete_all() == 2
    assert index.count() == 0

    backups = [n for n in os.listdir(str(tmp_path)) if n.startswith("history.db.bak-")]
    assert len(backups) == 1, backups

    restored, _used, before = index.restore_backup()
    assert (restored, before) == (2, 0)
    assert {row[1] for row in index.search("")} == {a, b}


def test_delete_all_aborts_when_backup_fails(db, tmp_path, monkeypatch):
    """备份失败就不能清空：宁可让用户重试，也不要留下「清了且没得撤」。"""
    _mk(tmp_path, "safe.png")

    def boom():
        raise OSError("disk full")

    monkeypatch.setattr(index, "_snapshot_before_prune", boom)
    with pytest.raises(index.PruneBackupError):
        index.delete_all()

    assert index.count() == 1
    assert not [n for n in os.listdir(str(tmp_path)) if n.startswith("history.db.bak-")]


def test_text_for_returns_stored_text(db, tmp_path):
    """按路径取回识别文本：切图后要能把以前的 OCR 结果读回来。"""
    a = _mk(tmp_path, "ocr_a.png", text="damage tooltip")
    _mk(tmp_path, "ocr_b.png", text="")
    assert index.text_for(a) == "damage tooltip"
    assert index.text_for(str(tmp_path / "never.png")) == ""


def test_add_judgments_goes_through_the_retrying_writer(db, monkeypatch):
    """判读台账整批写入要走带重试的写法：被锁一下不能整批静静丢掉。"""
    calls = []
    real = index._write_with_retry

    def spy(fn, attempts=6):
        calls.append(attempts)
        return real(fn, attempts)

    monkeypatch.setattr(index, "_write_with_retry", spy)

    written = index.add_judgments([("idx_%d" % i, "术语", "detail") for i in range(5)])

    assert written == 5
    assert calls == [6], "应该交给 6 次重试的写法"
    rows = index.judgment_rows()
    assert len(rows) == 5
    assert index.take_write_error() == ""


def test_add_judgments_reports_write_failure(db, monkeypatch):
    """确实写不进去时返回 0，并把原因留给界面提示（而不是假装成功）。"""
    import os
    import stat as stat_mod

    monkeypatch.setattr(index.time, "sleep", lambda s: None)
    target = str(db)
    os.chmod(target, stat_mod.S_IREAD)
    try:
        assert index.add_judgments([("idx_1", "术语", "detail")]) == 0
        error = index.take_write_error()
        assert error, "写失败要把原因留下来"
        assert "readonly" in error.lower() or "permission" in error.lower(), error
    finally:
        os.chmod(target, stat_mod.S_IWRITE | stat_mod.S_IREAD)


def _absent_drive():
    for letter in "QRSTUVWXYZ":
        if not os.path.exists(letter + ":\\"):
            return letter + ":"
    return ""


def test_unplugged_drive_is_not_treated_as_missing(db, tmp_path):
    """U 盘拔掉/网络盘断开时，盘上的记录不能算「失效」。

    盘符整块不在时路径同样 stat 不到；以前一律判失效，历史页会把它们标成
    「失效」，「清理失效」还会把这些好好的索引记录一起删掉。
    """
    if os.name != "nt":
        pytest.skip("盘符语义只在 Windows 上成立")
    drive = _absent_drive()
    if not drive:
        pytest.skip("本机没有空着的盘符")

    gone_local = tmp_path / "gone.png"
    gone_local.write_bytes(b"x")
    os.remove(gone_local)                     # 本机真的删掉了
    on_drive = drive + "/captures/shot_1.png"

    index.add("shot", str(gone_local))
    index.add("shot", on_drive)

    assert [path for _, path in index.missing_entries()] == [str(gone_local)]
    assert index.count_missing() == 1

    # 清理失效：只删本机那条，拔掉的盘上的记录留着
    assert index.delete_missing() == 1
    assert [row[1] for row in index.search("")] == [on_drive]


def test_name_sort_is_case_insensitive_and_pages_without_gaps(db, tmp_path):
    """按名称排序：A→Z、大小写不敏感，翻页不重复不漏行。"""
    for name in ("Delta.png", "alpha.png", "charlie.png", "bravo.png", "echo.png"):
        _mk(tmp_path, name)
    expected = ["alpha.png", "bravo.png", "charlie.png", "Delta.png", "echo.png"]

    assert [row[2] for row in index.search("", order="name")] == expected

    page, cursor, total = index.search_page("", 2, order="name")
    seen = [row[2] for row in page]
    while cursor:
        page, cursor, _ = index.search_page("", 2, order="name", cursor=cursor)
        seen += [row[2] for row in page]
    assert seen == expected
    assert total == 5


def test_legacy_screen_kind_is_treated_as_video(db, tmp_path):
    """老库把录屏记成 kind='screen'：按录屏筛选/计数/清理时要一起算上。"""
    _mk(tmp_path, "old_rec.mp4", kind="screen")
    _mk(tmp_path, "new_rec.mp4", kind="video")
    _mk(tmp_path, "shot.png", kind="shot")

    assert sorted(row[1] for row in index.search("", kind="video")) == [
        str(tmp_path / "new_rec.mp4"), str(tmp_path / "old_rec.mp4")]
    assert index.count_matches("", kind="video") == 2
    page, _cursor, total = index.search_page("", 10, kind="video")
    assert total == 2 and len(page) == 2

    # 按录屏清理旧记录：老的 screen 行也要处理
    import sqlite3
    import time as _time
    con = sqlite3.connect(index.DB_PATH)
    con.execute("UPDATE items SET created=?", (_time.time() - 40 * 86400,))
    con.commit()
    con.close()
    assert index.prune(30, dry_run=True, kind="video") == 2


def test_clean_missing_backs_up_and_can_be_restored(db, tmp_path):
    """清理失效也要先整库备份：与按天清理同一颗「恢复上次清理」按钮，能撤回。"""
    keep = tmp_path / "keep.png"
    keep.write_bytes(b"x")
    index.add("shot", str(keep))
    gone = tmp_path / "gone.png"
    gone.write_bytes(b"x")
    index.add("shot", str(gone))
    gone.unlink()

    assert index.delete_missing() == 1
    assert index.last_backup()[0], "清理失效前应先留一份整库备份"
    restored, used, before = index.restore_backup()
    assert restored == 2 and before == 1, (restored, before)
