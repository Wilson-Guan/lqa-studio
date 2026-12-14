# -*- coding: utf-8 -*-
"""产物历史索引：SQLite 记录截图/录音/录屏元数据，支持搜索回溯。"""
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime
from uuid import uuid4

from i18n import t
from osutil import is_path_confirmed_missing
from utils import HERE, like_literal, open_existing_sqlite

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


LAST_REPAIR = ""      # 上次检测到并修复的库问题（界面提示一次）
LAST_WRITE_ERROR = ""  # 上次写库失败的原因（界面提示一次，别让记录悄悄消失）
_READY_PATH = None     # 已经建过表的库路径（每次写都跑一遍建表脚本会多抢一次写锁）


def _create():
    con = sqlite3.connect(DB_PATH, timeout=5)
    try:
        con.executescript(_SCHEMA)
        # WAL：读写互不阻塞（历史页搜索与后台 OCR 同时写时更稳）；
        # 网络盘/特殊文件系统上可能不支持，失败就退回默认日志模式。
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("PRAGMA busy_timeout=5000")
        except Exception:
            pass
        con.commit()
    finally:
        # 必须关：Windows 上没关的连接会让坏库文件挪不走（WinError 32），
        # 自愈逻辑就卡在「备份失败」这一步
        con.close()


def _recover_corrupt_db(error):
    global LAST_REPAIR, _READY_PATH
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup = f"{DB_PATH}.bad-{stamp}-{uuid4().hex[:8]}"
    moved = []
    try:
        for suffix in ("-wal", "-shm", "-journal", ""):
            source = DB_PATH + suffix
            if suffix and not os.path.lexists(source):
                continue
            destination = backup + suffix
            os.replace(source, destination)
            moved.append((source, destination))
    except OSError as backup_error:
        retained = []
        for source, destination in reversed(moved):
            try:
                if os.path.lexists(source):
                    raise FileExistsError(source)
                os.replace(destination, source)
            except OSError:
                retained.append(os.path.basename(destination))
        if retained:
            LAST_REPAIR = t("msg_hist_repair_partial") % (backup_error, ", ".join(retained))
        else:
            LAST_REPAIR = t("msg_hist_repair_backup_failed") % backup_error
        return False
    name = os.path.basename(backup)
    try:
        _create()
    except Exception as rebuild_error:
        LAST_REPAIR = t("msg_hist_repair_rebuild_failed") % (name, rebuild_error)
        return False
    _READY_PATH = DB_PATH
    LAST_REPAIR = t("msg_hist_repair_done") % (error, name)
    return True


def init():
    """建表/自愈。库文件损坏时先备份再重建，而不是让所有写入静默失败。

    以前这里一抛异常，add/search/count 就各自 `except: pass`：历史索引从此
    全是空的，界面看起来只是「没有记录」，用户不会知道索引已经废了。
    """
    global LAST_REPAIR, _READY_PATH
    # 标记过就跳过建表；但库文件可能被用户/同步盘中途删掉，这时缓存标记是错的，
    # 新文件里没有任何表，后续每条 INSERT 都会 "no such table" 且悄悄失败。
    if _READY_PATH == DB_PATH and os.path.exists(DB_PATH):
        return True
    try:
        _create()
        _READY_PATH = DB_PATH
        return True
    except sqlite3.DatabaseError as e:
        _READY_PATH = None
        code = getattr(e, "sqlite_errorcode", None)
        if code is None:
            damaged = str(e).lower() in ("database disk image is malformed", "file is not a database")
        else:
            damaged = (code & 0xff) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
        return _recover_corrupt_db(e) if damaged else False
    except Exception:
        return False


def take_write_error():
    """取走（并清空）上次写库失败的原因，供界面提示一次。"""
    global LAST_WRITE_ERROR
    msg, LAST_WRITE_ERROR = LAST_WRITE_ERROR, ""
    return msg


def take_repair():
    """取走（并清空）上次的修复说明，供界面提示一次。"""
    global LAST_REPAIR
    msg, LAST_REPAIR = LAST_REPAIR, ""
    return msg


def health_meta():
    """诊断用：返回 (journal_mode, 条目数)；读不到时 ("?", 0)。"""
    try:
        with closing(open_existing_sqlite(DB_PATH)) as con:
            mode = con.execute("PRAGMA journal_mode").fetchone()[0]
            items = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            return str(mode or "?"), int(items)
    except (OSError, sqlite3.Error):
        return "?", 0


def recent_summary(limit=50):
    """只读返回诊断包所需的最近记录，不取文件路径或正文。"""
    try:
        with closing(open_existing_sqlite(DB_PATH)) as con:
            return con.execute(
                "SELECT kind, name, created FROM items ORDER BY created DESC, id DESC LIMIT ?",
                (limit,)).fetchall()
    except (OSError, sqlite3.Error):
        return []


def health():
    """只读检查现有数据库，不消耗待显示的修复提示。"""
    repair = LAST_REPAIR
    if is_path_confirmed_missing(DB_PATH):
        return repair
    try:
        with closing(open_existing_sqlite(DB_PATH)) as con:
            con.execute("SELECT 1 FROM items LIMIT 1").fetchone()
            row = con.execute("PRAGMA quick_check").fetchone()
        if row and row[0].lower() != "ok":
            return "history.db 自检异常：%s" % row[0][:80]
    except (OSError, sqlite3.Error) as e:
        return "history.db 无法读取：%s" % e
    return repair


def _write_with_retry(fn, attempts=6):
    """写库并带少量重试：第二个实例/杀毒/同步盘会短暂锁住 history.db。

    以前 `except: pass` 会直接把这条记录丢掉；现在至少确认写进去了，
    确实写不进去就把原因交给界面提示一次。
    """
    global LAST_WRITE_ERROR, _READY_PATH
    err = None
    for i in range(attempts):
        try:
            init()
            con = sqlite3.connect(DB_PATH, timeout=3)
            try:
                fn(con)
                con.commit()
            finally:
                con.close()
            LAST_WRITE_ERROR = ""
            return True
        except Exception as e:
            err = e
            msg = str(e).lower()
            if "no such table" in msg and i < attempts - 1:
                # 库文件被删/被换掉后，缓存标记会让建表被跳过 → 重建再写
                _READY_PATH = None
                continue
            transient = ("locked" in msg or "readonly" in msg or "busy" in msg)
            if transient and i < attempts - 1:
                # 0.1 / 0.2 / 0.4 / 0.8 / 1.0s（封顶）：杀毒扫描或另一个实例的
                # 事务偶尔会占住几秒，多等几轮比丢一行记录划算。
                # Windows 上还偶发「attempt to write a readonly database」（杀软/
                # 同步盘瞬间锁住文件），同样按 transient 处理并重查库是否还在。
                _READY_PATH = None
                time.sleep(min(0.1 * (2 ** i), 1.0))
                continue
            break
    LAST_WRITE_ERROR = "%s: %s" % (err.__class__.__name__, str(err)[:160])
    return False


def add(kind, path, text=""):
    size = os.path.getsize(path) if os.path.exists(path) else 0

    def _do(con):
        # 一个文件只留一条记录：同一个路径重复登记时先清掉旧的，
        # 否则历史页会出现两条同名条目（旧的那条文本还是过期的）
        con.execute("DELETE FROM items WHERE path=?", (path,))
        con.execute(
            "INSERT INTO items (kind, path, name, size, text, created) VALUES (?,?,?,?,?,?)",
            (kind, path, os.path.basename(path), size, text, time.time()))

    return _write_with_retry(_do)


def text_for(path):
    """这个路径在索引里存的识别文本（OCR / 转写）；没有就返回空串。"""
    return _read(lambda con: (con.execute(
        "SELECT text FROM items WHERE path=?", (path,)).fetchone() or ("",))[0] or "", "")


def update_text(path, text):
    return _write_with_retry(
        lambda con: con.execute("UPDATE items SET text=? WHERE path=?", (text, path)))


def relocate_video(previous_path, path, size):
    """更新录屏成片的路径和大小，不恢复已删掉的记录。"""
    return _write_with_retry(lambda con: con.execute(
        "UPDATE items SET path=?, name=?, size=? WHERE kind='video' AND path=?",
        (path, os.path.basename(path), size, previous_path)))


def _read(fn, default, attempts=3):
    """读库带少量重试：自动 OCR/另一个实例的写事务会短暂锁住库。

    以前读失败一律 `except: return []`，界面看起来就是「历史里什么都没有」，
    而实际上记录还在。读重试比写重试更便宜，值得多做两次。
    """
    global _READY_PATH
    for i in range(attempts):
        try:
            init()
            con = sqlite3.connect(DB_PATH, timeout=3)
            try:
                return fn(con)
            finally:
                con.close()
        except Exception as e:
            msg = str(e).lower()
            if "no such table" in msg and i < attempts - 1:
                # 库文件被删/被换掉：缓存说建过表，实际新文件是空的。重建后再读一次。
                _READY_PATH = None
                continue
            if "locked" in msg and i < attempts - 1:
                time.sleep(0.08 * (i + 1))
                continue
            return default
    return default


# 旧版本把录屏记成 kind='screen'，现在统一是 'video'：按类别查/清理时两者都算，
# 否则老库里的录屏记录在「录屏」筛选下看不到、按录屏清理也清不掉。
KIND_ALIASES = {"video": ("video", "screen"), "screen": ("screen", "video")}


def _kind_cond(kind):
    kinds = KIND_ALIASES.get(kind, (kind,))
    if len(kinds) == 1:
        return "kind=?", [kind]
    return "kind IN (%s)" % ",".join("?" * len(kinds)), list(kinds)


def _match_conditions(query, kind, date_from, date_to):
    # 关键词里的 % 和 _ 要当字面字符（LQA 文案里 %s、player_name 很常见）
    like = like_literal(query)
    conds = ["(name LIKE ? ESCAPE '!' OR text LIKE ? ESCAPE '!')"]
    args = [like, like]
    if kind:
        cond, kargs = _kind_cond(kind)
        conds.append(cond)
        args.extend(kargs)
    if date_from:
        conds.append("created>=?")
        args.append(date_from)
    if date_to:
        conds.append("created<=?")
        args.append(date_to)
    return conds, args


def _order_clause(order):
    """排序表达式 + 方向：时间/大小从新（大）到旧（小），名称按字母 A→Z。"""
    if order == "size":
        return "size", "DESC"
    if order == "name":
        # 大小写不敏感：混排 shot_A / shot_b 时不会因为大小写分成两段
        return "name COLLATE NOCASE", "ASC"
    return "created", "DESC"


def search(query, limit=100, kind=None, date_from=None, date_to=None, order="created",
           offset=0, *, readonly=False):
    """查询历史；只读调用不创建或修复数据库，读取错误向调用方报告。"""
    conds, args = _match_conditions(query, kind, date_from, date_to)
    order_expr, direction = _order_clause(order)
    # 排序加 id 兜底：同大小/同秒/同名的条目顺序稳定，翻页才不会重复或漏行
    sql = ("SELECT kind, path, name, size, text, created FROM items WHERE "
           + " AND ".join(conds)
           + " ORDER BY %s %s, id %s LIMIT ? OFFSET ?" % (order_expr, direction, direction))
    args.extend([max(int(limit or 0), 0), max(int(offset or 0), 0)])
    if readonly:
        if is_path_confirmed_missing(DB_PATH):
            return []
        with closing(open_existing_sqlite(DB_PATH)) as connection:
            return connection.execute(sql, args).fetchall()
    return _read(lambda con: con.execute(sql, args).fetchall(), [])


def search_page(query, limit, kind=None, date_from=None, date_to=None, order="created",
                *, cursor=None):
    """返回历史页、下一页游标、首屏匹配总数；读取失败返回 None。

    游标固定本次查询的最大 ID，再从上一页末尾的排序值和 ID 继续。
    所以新行等刷新再出现；即使末尾那一行已被删除，仍能向后翻。
    """
    limit = max(int(limit), 1)
    order_expr, direction = _order_clause(order)
    ascending = direction == "ASC"

    def read_page(con):
        conds, args = _match_conditions(query, kind, date_from, date_to)
        total = None
        if cursor is None:
            con.execute("BEGIN")
            max_id = con.execute("SELECT COALESCE(MAX(id), 0) FROM items").fetchone()[0]
        else:
            max_id, last_value, last_id = cursor
        conds.append("id<=?")
        args.append(max_id)
        if cursor is None:
            total = con.execute("SELECT COUNT(*) FROM items WHERE " + " AND ".join(conds),
                                args).fetchone()[0]
        elif ascending:
            # 名称非空：只按 (name, id) 往后翻
            conds.append(f"(({order_expr}, id) > (?, ?))")
            args.extend([last_value, last_id])
        elif last_value is None:
            conds.append(f"{order_expr} IS NULL AND id<?")
            args.append(last_id)
        else:
            conds.append(f"(({order_expr}, id)<(?, ?) OR {order_expr} IS NULL)")
            args.extend([last_value, last_id])
        sql = ("SELECT kind, path, name, size, text, created, id FROM items WHERE "
               + " AND ".join(conds)
               + f" ORDER BY {order_expr} {direction}, id {direction} LIMIT ?")
        found = con.execute(sql, [*args, limit + 1]).fetchall()
        next_cursor = None
        if len(found) > limit:
            last = found[limit - 1]
            if order == "name":
                last_value = last[2]
            elif order == "size":
                last_value = last[3]
            else:
                last_value = last[5]
            next_cursor = (max_id, last_value, last[6])
        return [row[:6] for row in found[:limit]], next_cursor, total

    return _read(read_page, None)


def count_matches(query, kind=None, date_from=None, date_to=None):
    """当前条件下总共有多少条（用来区分「只显示了前 N 条」）。"""
    conds, args = _match_conditions(query, kind, date_from, date_to)
    sql = "SELECT COUNT(*) FROM items WHERE " + " AND ".join(conds)
    return _read(lambda con: con.execute(sql, args).fetchone()[0], 0)


def count():
    return _read(lambda con: con.execute("SELECT COUNT(*) FROM items").fetchone()[0], 0)


def stats():
    """返回 ({kind: (条数, 总字节)}, (总条数, 总字节))。"""
    def _q(con):
        rows = con.execute(
            "SELECT kind, COUNT(*), COALESCE(SUM(size),0) FROM items GROUP BY kind").fetchall()
        total = con.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM items").fetchone()
        return {kind: (n, sz) for kind, n, sz in rows}, tuple(total)

    return _read(_q, ({}, (0, 0)))


def today_count():
    """今天的记录数。"""
    import datetime
    t0 = time.mktime(datetime.date.today().timetuple())
    return _read(
        lambda con: con.execute("SELECT COUNT(*) FROM items WHERE created >= ?",
                                (t0,)).fetchone()[0], 0)


def missing_entries(paths=None):
    """取已确认失效的索引 ID 和路径；只读，不扩展指定范围。"""
    scope = set(paths) if paths is not None else None
    if scope == set() or is_path_confirmed_missing(DB_PATH):
        return []
    with closing(open_existing_sqlite(DB_PATH)) as connection:
        rows = connection.execute("SELECT id, path FROM items").fetchall()
    return [(entry_id, path) for entry_id, path in rows
            if (scope is None or path in scope) and is_path_confirmed_missing(path)]


def count_missing(paths=None):
    """有多少条记录指向的文件已不存在（paths 给了就只数这些）。"""
    try:
        return len(missing_entries(paths))
    except (OSError, sqlite3.Error):
        return 0


LAST_PRUNE_BACKUP = ""
BACKUP_KEEP = 3          # 只留最近几份 history.db.bak-*，否则备份本身也会把盘塞满


class PruneBackupError(RuntimeError):
    """清理前的历史库备份未能保存。"""


class PrunePreviewError(RuntimeError):
    """无法读取要预览的历史库。"""


class PruneApplyError(RuntimeError):
    """无法完成历史索引清理。"""


def _managed_history_backups():
    folder, name = os.path.split(os.path.abspath(DB_PATH))
    prefix = name + ".bak-"
    suffix = re.compile(r"[0-9]{8}_[0-9]{6}(?:_[0-9]{6}-[a-z0-9_]+)?")
    with os.scandir(folder) as entries:
        backups = sorted(
            entry.name for entry in entries
            if entry.name.startswith(prefix) and suffix.fullmatch(entry.name[len(prefix):])
            and entry.is_file(follow_symlinks=False)
        )
    return folder, backups


def trim_backups(keep=BACKUP_KEEP):
    """只轮转应用命名的历史库备份，保留最近 keep 份。返回删掉的文件名列表。

    每次清理都整库备份一份，备份文件名带时间戳、按字典序即时间序，所以
    排序后从尾部留 keep 份即可。
    """
    try:
        folder, backups = _managed_history_backups()
        doomed = backups[:-keep] if keep > 0 else backups
        for filename in doomed:
            try:
                os.remove(os.path.join(folder, filename))
            except Exception:
                pass
        return doomed
    except Exception:
        return []


def last_backup():
    """最近一份应用命名的历史库备份：返回 (路径, 时间戳)；没有则 ("", 0)。

    诊断包里带上它，「记录怎么变少了」就能一眼分出是用户自己清理过、
    还是索引出了问题。
    """
    try:
        folder, backups = _managed_history_backups()
        if not backups:
            return "", 0.0
        full = os.path.join(folder, backups[-1])
        return full, os.path.getmtime(full)
    except Exception:
        return "", 0.0


class RestoreError(RuntimeError):
    """无法把历史索引换回备份。"""


def restore_backup(path=None, *, strict=True):
    """把 history.db 换回一份备份（默认最近一份）。返回 (恢复后条数, 备份路径, 换前条数)。

    清理历史只删索引、不动文件，所以撤销是有意义的：换回清理前的库，那些
    截图/录音又能搜到。换之前先把当前库也备份一份——撤销本身也能再撤销。
    调用方负责刷新界面（搜索、统计、当前选中项）。
    """
    source = path or last_backup()[0]
    if not source or not os.path.exists(source):
        raise RestoreError("no backup")
    try:
        before = count()
    except Exception:
        before = 0
    # 先把当前库留一份（失败不挡恢复：备份本身就是退路）
    try:
        _snapshot_before_prune()
        trim_backups()
    except Exception:
        pass
    try:
        # 当前库的 WAL/SHM 绝不能跟备份混在一起：SQLite 会把旧日志重放到新库上
        for suffix in ("-wal", "-shm"):
            try:
                os.remove(DB_PATH + suffix)
            except OSError:
                pass
        shutil.copyfile(source, DB_PATH)
        global _READY_PATH
        _READY_PATH = None
        if not init():
            raise RestoreError("restored database is not usable")
        restored = count()
    except Exception as error:
        if strict:
            raise RestoreError(str(error)) from error
        return 0, source, before
    return restored, source, before


def _snapshot_before_prune():
    folder, name = os.path.split(os.path.abspath(DB_PATH))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    with tempfile.NamedTemporaryFile(dir=folder, prefix=f".{name}.bak-{stamp}-",
                                     suffix=".tmp", delete=False) as temporary:
        staged = temporary.name
    backup = os.path.join(folder, os.path.basename(staged).removeprefix(".").removesuffix(".tmp"))
    try:
        with (closing(open_existing_sqlite(DB_PATH)) as source,
              closing(sqlite3.connect(staged)) as target):
            source.backup(target)
        os.replace(staged, backup)
        return backup
    finally:
        try:
            os.unlink(staged)
        except FileNotFoundError:
            pass


def prune(days, dry_run=False, backup=True, kind=None, missing=False):
    """删掉登记时间早于 days 天的索引记录（只删索引，不动文件）。返回会删/已删的条数。

    长期使用后 history.db 会一直涨：老的截图/转写早被移走或不要了，记录却还在，
    搜索越来越慢、统计也被旧数据拖着。`kind` 给了就只清这一类（shot/audio/screen/video）；
    `missing=True` 时顺带清掉指向已不存在文件的记录（这类不看日期，文件都没了）。

    真删之前先整库备份一份（`history.db.bak-时间戳`）：这是不可撤销的操作，
    而库本身只有几十 KB~几 MB，备份比事后懊悔便宜。
    """
    global LAST_PRUNE_BACKUP
    LAST_PRUNE_BACKUP = ""
    try:
        cutoff = time.time() - max(0.0, float(days)) * 86400
        conds, args = ["created < ?"], [cutoff]
        if kind:
            cond, kargs = _kind_cond(kind)
            conds.append(cond)
            args.extend(kargs)
        where = " AND ".join(conds)
        try:
            os.stat(DB_PATH)
        except FileNotFoundError:
            return 0
        with closing(open_existing_sqlite(DB_PATH, writable=not dry_run)) as con, con:
            con.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
            n = con.execute("SELECT COUNT(*) FROM items WHERE " + where,
                            args).fetchone()[0]
            gone = []
            if missing:
                sel = "SELECT id, path FROM items WHERE (created >= ? OR created IS NULL)"
                sel_args = [cutoff]
                if kind:
                    cond, kargs = _kind_cond(kind)
                    sel += " AND " + cond
                    sel_args.extend(kargs)
                rows = con.execute(sel, sel_args).fetchall()
                gone = [entry_id for entry_id, path in rows if is_path_confirmed_missing(path)]
            total = n + len(gone)
            if not dry_run and total:
                if backup:
                    try:
                        LAST_PRUNE_BACKUP = _snapshot_before_prune()
                    except (OSError, sqlite3.Error) as error:
                        raise PruneBackupError(str(error)) from error
                con.execute("DELETE FROM items WHERE " + where, args)
                if gone:
                    con.executemany("DELETE FROM items WHERE id=?", [(entry_id,) for entry_id in gone])
        if LAST_PRUNE_BACKUP:
            trim_backups()
        return int(total)
    except (OSError, sqlite3.Error) as error:
        failure = PrunePreviewError if dry_run else PruneApplyError
        raise failure(str(error)) from error


def delete_missing(paths=None):
    """删除指向已不存在文件的记录；返回实际删除数，错误向调用方报告。

    paths 给了就只检查/删除这些路径（历史页「只看失效」+ 当前筛选下的清理，
    不动筛选外的条目）；不给就是全库清理。
    """
    return delete_confirmed_missing(missing_entries(paths))


def delete_confirmed_missing(entries):
    """仅清理确认过且仍失效的行；同路径重新登记的行不在范围内。

    删之前和按天清理/清空一样先整库备份：界面上「清理失效」与「按天清理」并排放、
    「恢复上次清理」也是同一颗按钮，前者没有备份就撤不回来。备份失败就不删。
    """
    gone = [entry for entry in entries if is_path_confirmed_missing(entry[1])]
    if not gone or is_path_confirmed_missing(DB_PATH):
        return 0
    try:
        _snapshot_before_prune()
        trim_backups()
    except (OSError, sqlite3.Error) as error:
        raise PruneBackupError(str(error)) from error
    with closing(open_existing_sqlite(DB_PATH, writable=True)) as connection, connection:
        return connection.executemany("DELETE FROM items WHERE id=? AND path=?", gone).rowcount


def delete_by_path(path, *, strict=False):
    """移除已有索引并返回实际删除数；严格模式报告异常。"""
    try:
        with closing(open_existing_sqlite(DB_PATH, writable=True)) as connection, connection:
            return connection.execute("DELETE FROM items WHERE path=?", (path,)).rowcount
    except Exception:
        if strict:
            raise
        return 0


def delete_all(*, backup=True):
    """清空已有历史记录（不删文件或判读台账）；返回实际删除数。

    和按天清理一样先整库备份一份：「清空全部」是最容易误触的按钮，
    而它只删索引、不动文件，有备份就能用「恢复上次清理」整体撤回。
    备份失败就中止（不能既清空又没有退路）。
    """
    if is_path_confirmed_missing(DB_PATH):
        return 0
    if backup and count():
        try:
            _snapshot_before_prune()
            trim_backups()
        except (OSError, sqlite3.Error) as error:
            raise PruneBackupError(str(error)) from error
    with closing(open_existing_sqlite(DB_PATH, writable=True)) as connection, connection:
        removed = connection.execute("DELETE FROM items").rowcount
    if removed:
        vacuum()
    return removed


def vacuum():
    """回收空闲页（失败无妨：只影响磁盘占用，不影响数据）。"""
    try:
        with closing(open_existing_sqlite(DB_PATH, writable=True)) as connection:
            connection.execute("VACUUM")
        return True
    except Exception:
        return False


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


def add_judgments(rows):
    """批量记录判读问题：rows=[(idx, issue_type, detail)]。返回写入条数。

    单条 add_judgment 每次都要 init()（executescript 一遍建表语句）+ connect +
    commit，实测 300 条要 2.95s；全量扫描一次能出上千条，串着写就是几十秒白等。
    """
    rows = list(rows)
    if not rows:
        return 0
    now = time.time()
    payload = [(idx, kind, detail, now) for idx, kind, detail in rows]

    def _do(con):
        con.executemany(
            "INSERT INTO judgments (idx, issue_type, detail, created) VALUES (?,?,?,?)",
            payload)

    # 走带重试的写入：以前只有一次尝试 + `except: pass`，被锁一下就整批静静地丢掉，
    # 汇总里只写「记录 0 项」，用户看不出是写库失败还是本来就没问题
    if not _write_with_retry(_do):
        return 0
    return len(rows)


def judgment_stats(limit=20):
    """统计高频问题：返回 [(问题类型+细节, 次数)]。"""
    def _q(con):
        rows = con.execute(
            "SELECT issue_type, detail, COUNT(*) c FROM judgments "
            "GROUP BY issue_type, detail ORDER BY c DESC LIMIT ?", (limit,)).fetchall()
        total = con.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]
        return rows, total

    return _read(_q, ([], 0))


def clear_judgments():
    """清空判读台账（只删统计记录，不动 items 与任何文件）。返回删除条数。"""
    try:
        init()
        con = sqlite3.connect(DB_PATH)
        n = con.execute("SELECT COUNT(*) FROM judgments").fetchone()[0]
        con.execute("DELETE FROM judgments")
        con.commit()
        con.close()
        return n
    except Exception:
        return -1


def judgment_rows(limit=100000):
    """判读台账明细（最新在前），供导出 CSV。"""
    return _read(lambda con: con.execute(
        "SELECT idx, issue_type, detail, created FROM judgments "
        "ORDER BY created DESC, id DESC LIMIT ?", (max(int(limit), 0),)).fetchall(), [])


