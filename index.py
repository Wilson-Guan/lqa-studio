# -*- coding: utf-8 -*-
"""产物历史索引：SQLite 记录截图/录音/录屏元数据，支持搜索回溯。"""
import os
import sqlite3
import time

from utils import HERE

DB_PATH = os.path.join(HERE, "history.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    size INTEGER,
    text TEXT DEFAULT '',
    created REAL
);
CREATE INDEX IF NOT EXISTS idx_items_kind ON items(kind);
CREATE INDEX IF NOT EXISTS idx_items_created ON items(created);
CREATE TABLE IF NOT EXISTS judgments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idx TEXT,
    issue_type TEXT,
    detail TEXT DEFAULT '',
    created REAL
);
CREATE INDEX IF NOT EXISTS idx_judgments_type ON judgments(issue_type);
"""


def init():
    con = sqlite3.connect(DB_PATH)
    con.executescript(_SCHEMA)
    con.commit()
    con.close()


def add(kind, path, text=""):
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        size = os.path.getsize(path) if os.path.exists(path) else 0
        # 一个文件只留一条记录：同一个路径重复登记时先清掉旧的，
        # 否则历史页会出现两条同名条目（旧的那条文本还是过期的）
        con.execute("DELETE FROM items WHERE path=?", (path,))
        con.execute(
            "INSERT INTO items (kind, path, name, size, text, created) VALUES (?,?,?,?,?,?)",
            (kind, path, os.path.basename(path), size, text, time.time()))
        con.commit()
        con.close()
    except Exception:
        pass


def update_text(path, text):
    try:
        con = sqlite3.connect(DB_PATH)
        con.execute("UPDATE items SET text=? WHERE path=?", (text, path))
        con.commit()
        con.close()
    except Exception:
        pass


def search(query, limit=100, kind=None, date_from=None, date_to=None, order="created"):
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        like = "%" + (query or "") + "%"
        conds = ["(name LIKE ? OR text LIKE ?)"]
        args = [like, like]
        if kind:
            conds.append("kind=?")
            args.append(kind)
        if date_from:
            conds.append("created>=?")
            args.append(date_from)
        if date_to:
            conds.append("created<=?")
            args.append(date_to)
        order_sql = "size" if order == "size" else "created"
        sql = ("SELECT kind, path, name, size, text, created FROM items WHERE "
               + " AND ".join(conds) + " ORDER BY %s DESC LIMIT ?" % order_sql)
        args.append(limit)
        rows = con.execute(sql, args).fetchall()
        con.close()
        return rows
    except Exception:
        return []


def count_matches(query, kind=None, date_from=None, date_to=None):
    """当前条件下总共有多少条（用来区分「只显示了前 N 条」）。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        like = "%" + (query or "") + "%"
        conds = ["(name LIKE ? OR text LIKE ?)"]
        args = [like, like]
        if kind:
            conds.append("kind=?")
            args.append(kind)
        if date_from:
            conds.append("created>=?")
            args.append(date_from)
        if date_to:
            conds.append("created<=?")
            args.append(date_to)
        n = con.execute("SELECT COUNT(*) FROM items WHERE " + " AND ".join(conds),
                        args).fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


def count():
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        n = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


def stats():
    """返回 ({kind: (条数, 总字节)}, (总条数, 总字节))。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        rows = con.execute(
            "SELECT kind, COUNT(*), COALESCE(SUM(size),0) FROM items GROUP BY kind").fetchall()
        total = con.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM items").fetchone()
        con.close()
        return {kind: (n, sz) for kind, n, sz in rows}, tuple(total)
    except Exception:
        return {}, (0, 0)


def today_count():
    """今天的记录数。"""
    try:
        import datetime
        con = sqlite3.connect(DB_PATH)
        t0 = time.mktime(datetime.date.today().timetuple())
        n = con.execute("SELECT COUNT(*) FROM items WHERE created >= ?", (t0,)).fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


def delete_missing():
    """删除指向已不存在文件的记录。返回删除数。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        rows = con.execute("SELECT id, path FROM items").fetchall()
        gone = [r[0] for r in rows if not os.path.exists(r[1])]
        if gone:
            con.executemany("DELETE FROM items WHERE id=?", [(i,) for i in gone])
        con.commit()
        con.close()
        return len(gone)
    except Exception:
        return 0


def delete_by_path(path):
    """删除指定路径的记录（不删文件本身）。"""
    try:
        con = sqlite3.connect(DB_PATH)
        con.execute("DELETE FROM items WHERE path=?", (path,))
        con.commit()
        con.close()
    except Exception:
        pass


def delete_all():
    """清空所有记录（不删文件本身）。返回删除数。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        n = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        con.execute("DELETE FROM items")
        con.commit()
        con.close()
        return n
    except Exception:
        return 0


def add_judgment(idx, issue_type, detail=""):
    """记录一条判读发现的问题（台账）。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        con.execute("INSERT INTO judgments (idx, issue_type, detail, created) VALUES (?,?,?,?)",
                    (idx, issue_type, detail, time.time()))
        con.commit()
        con.close()
    except Exception:
        pass


def judgment_stats(limit=20):
    """统计高频问题：返回 [(问题类型+细节, 次数)]。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        rows = con.execute(
            "SELECT issue_type, detail, COUNT(*) c FROM judgments "
            "GROUP BY issue_type, detail ORDER BY c DESC LIMIT ?", (limit,)).fetchall()
        total = con.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]
        con.close()
        return rows, total
    except Exception:
        return [], 0
