#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LQA Studio —— 截图 / 录音 / 录屏 / 离线转写，一体化本地工具箱。

设计目标：不像脚本，像一个正经软件。深色主题、侧边导航、卡片式布局、
自绘控件（圆角按钮 / 开关 / 电平条 / 轻提示），设置持久化到 settings.json。

全部本地运行；输出默认落在本目录 captures/ 下。
"""
import io
import json
import math
import os
import queue
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import wave
import tkinter.font as tkfont

import numpy as np
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from collections import Counter
from contextlib import closing, contextmanager

import utils as utils_mod
from utils import (HERE, APP_NAME, APP_VER, SETTINGS_PATH, FFMPEG, SR, SR16, OCR_DEFAULT_LANG,
                   TK_SCALING_BASE, ui_scale_factor, clamp_scale_to_screen, read_text,
                   parse_resolution, redact_secrets, mark_matches,
                   default_settings, load_settings, save_settings,
                   decode_16k, virtual_screen, enum_monitors, enum_windows, grab_all, copy_image, copy_text,
                   get_clipboard_text,
                   clean_path, shorten, human_size, disk_free, dir_size, unique_path,
                   parse_date_range, like_literal, can_write_dir, clean_update_leftovers,
                   crash_log_summary, rotate_log, append_failure_log, read_failure_log,
                   sibling_with_suffix, text_out_target, match_transcript_timing, iter_transcript_rows,
                   to_srt, make_icon, check_update,
                   download_release, apply_update, DEFAULT_UPDATE_REPO, overlay_clicks, map_clicks_to_frame,
                   normalize_quotes, segment_quotes, score_quotes, word_diff, plan_windows,
                   grade_translation, check_placeholders, self_check_report, self_check_items,
                   format_self_check_report,
                   open_langpack_readonly, load_langpack_quotes,
                   quick_check,
                   tool_version,
                   diarize_audio, llm_judge, watch_directory,
                   dark_titlebar, round_rect, run_global_hotkeys, run_click_recorder, open_path,
                   reveal_in_folder, claim_single_instance, activate_window, message_box,
                   foreground_window_title, run_hidden, popen_hidden)

from theme import (T, I_SHOT, I_MIC, I_VIDEO, I_DOC, I_GEAR, I_INFO, I_COPY,
                   I_FOLDER, I_PLAY, I_STOP, I_SEARCH, I_HISTORY)


from widgets import (Button, NavItem, LevelMeter, Switch, ThinScroll, Progress,
                     Card, Toast, ScrollArea)


from audio import AudioCapture, DISK_FULL, SIZE_FULL
from i18n import t, tr, set_lang
from osutil import IS_MAC, is_path_confirmed_missing, publish_new_file
import index as history

# 录屏磁盘阈值：开录前低于 MIN 直接拒，低于 WARN 只提醒；录制中跌破 CRIT 自动收尾
GB = 1024 ** 3
CRASH_LOG_MAX = 1024 * 1024   # 崩溃日志超过 1MB 轮转一份 .1
HIST_EXPORT_CAP = 100000     # 历史导出上限（条数）；超过就提示已截断
LANG_EXPORT_CAP = 50000      # 语言包导出上限：再多就分批用筛选缩范围
SELF_CHECK_SCHEMA = 1        # --self-check --json / 诊断包 selfcheck.json 的结构版本
HIST_MISSING_SCAN = 5000      # 「只看失效」最多扫这么多条（够覆盖正常使用）
HIST_MISSING_SYNC = 400       # 超过这个条数就挪后台扫，别冻住界面
# 不进导出文件/诊断包的敏感项（导出是「剔除」，诊断包是「打码」：
# 打码文件如果再被导入，会把真 token 覆盖成 sk-a***）
SECRET_KEYS = ("feishu_token", "llm_api_key", "hf_token")
# 「恢复默认设置」时保留的东西：凭证（丢了不好补）与用户选定的位置/库
# （清掉会让人以为历史没了、语言包也没了，而它们其实只是设置项）
RESET_KEEPS = SECRET_KEYS + ("out_root", "langpack_db", "watch_dir", "txt_out_dir")

# 「恢复默认」会保留这些路径与密钥（否则一按默认，截图/录音全跑到别处）。
# 事后要能说清保留了哪几项，不然用户以为全清了
RESET_KEEP_LABELS = (("out_root", "msg_reset_keep_paths"),
                     ("langpack_db", "label_langpack"),
                     ("watch_dir", "label_watch"),
                     ("txt_out_dir", "label_txt_out"))

LOG_DIR = None      # 日志目录；None = 安装目录下的 logs（用例把它指到临时目录）


def log_dir():
    """日志目录的唯一出口。测试曾经直接往仓库 logs/ 里写「synthetic OCR failure」。"""
    return LOG_DIR or os.path.join(HERE, "logs")

VID_MIN_FREE = 3 * GB
VID_WARN_FREE = 8 * GB
VID_CRIT_FREE = int(1.5 * GB)

# 录音是边录边写盘：1 小时 48kHz 立体声约 690MB
AUDIO_DISK_MIN = 400 * 1024 * 1024      # 低于它直接拒录
AUDIO_DISK_WARN = 3 * 1024 * 1024 * 1024  # 低于它提示但不拦

# 界面缩放档位（设置里存 "auto" / "1.0" / "1.25" / "1.5"）
# 标签要跟界面语言走：以前英文界面里这一项仍显示中文「自动（跟随系统）」
SCALE_CHOICES = ("auto", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5")


def _mask_secret(value):
    s = str(value or "")
    if not s:
        return ""
    return s[:4] + "***" if len(s) > 6 else "***"


class _TranscriptSourceChanged(Exception):
    pass


@contextmanager
def _staged_export(path, *, prefix, encoding="utf-8", newline=None, replace_existing=False,
                   before_publish=None):
    """在目标目录写完整文件，关闭后才发布。"""
    folder = os.path.dirname(os.path.abspath(path))
    staged = tempfile.NamedTemporaryFile(
        mode="w", dir=folder, prefix=prefix, suffix=".tmp",
        delete=False, newline=newline, encoding=encoding,
    )
    try:
        with staged:
            yield staged
        publish = os.replace if replace_existing else publish_new_file
        if before_publish is not None:
            before_publish()
        publish(staged.name, path)
    finally:
        try:
            os.unlink(staged.name)
        except OSError:
            pass


@contextmanager
def _csv_writer(path, *, replace_existing=False):
    """关闭完整 CSV 后才发布，默认不覆盖同名文件。"""
    import csv

    with _staged_export(path, prefix=".lqa-csv-", encoding="utf-8-sig", newline="",
                        replace_existing=replace_existing) as stream:
        yield csv.writer(stream)


def _save_generated_text(media_path, out_dir, body):
    """保存或复用自动生成的 TXT，返回实际路径和写入错误。"""
    target, reuse_existing = text_out_target(media_path, out_dir, body)
    try:
        for attempt in range(3):
            if reuse_existing:
                break
            try:
                with _staged_export(target, prefix=".lqa-text-") as stream:
                    stream.write(body + "\n")
            except FileExistsError:
                if attempt == 2:
                    raise
                target, reuse_existing = text_out_target(media_path, out_dir, body)
            else:
                break
    except Exception as error:
        return target, error
    return target, None


def diagnostics_summary(path):
    """诊断包里有什么：文件数、日志份数、体积。读不出来时返回 None。

    成功提示只说一个文件名，用户分不清「12 个文件的完整包」和「只有两页的空包」，
    发出去以后对方也得多问一句。
    """
    import zipfile
    try:
        with zipfile.ZipFile(path) as bundle:
            names = bundle.namelist()
        size = os.path.getsize(path)
    except Exception:
        return None
    return {"files": len(names),
            "logs": sum(1 for name in names if name.startswith("logs/")),
            "size": size}


def build_diagnostics(st, path, lite=False):
    """完整写好诊断包后再替换 path；打包失败时保留旧文件。

    同一份逻辑给界面按钮与 `--diag` 命令行用：界面起不来的时候，同事
    仍然能生成一个包发过来（否则只能靠截图猜）。
    """
    target = os.path.realpath(path)
    staged = tempfile.NamedTemporaryFile(dir=os.path.dirname(target), prefix=".lqa-diag-",
                                         suffix=".tmp", delete=False)
    try:
        with staged:
            _write_diagnostics(st, staged, lite)
        os.replace(staged.name, target)
    except BaseException:
        try:
            os.unlink(staged.name)
        except OSError:
            pass
        raise
    return path


def _write_diagnostics(st, output, lite):
    import zipfile
    secret_values = [st.get(k) for k in SECRET_KEYS]
    check_items = self_check_items(st)
    check_missing = [item["key"].strip() for item in check_items if item["level"] == "missing"]
    check_warnings = [item["key"].strip() for item in check_items if item["level"] == "warn"]
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("selfcheck.txt", "\n".join(format_self_check_report(check_items)))
        bundle.writestr("selfcheck.json", json.dumps({
            "schema_version": SELF_CHECK_SCHEMA,
            "app": APP_NAME, "version": APP_VER,
            "mode": "lite" if lite else "pro",
            "items": [dict(key=item["key"].strip(), value=item["value"],
                           level=item["level"]) for item in check_items],
            "missing": check_missing, "warnings": check_warnings,
        }, ensure_ascii=False, indent=2))
        safe = dict(st)
        for k in SECRET_KEYS:
            if safe.get(k):
                safe[k] = _mask_secret(safe[k])
        bundle.writestr("settings.json", json.dumps(safe, ensure_ascii=False, indent=2))
        logs = log_dir()
        for name, keep in (("error.log", 300), ("push.log", 200), ("failures.log", 200)):
            src = os.path.join(logs, name)
            if not os.path.exists(src):
                continue
            try:
                with open(src, encoding="utf-8", errors="replace") as fh:
                    tail = "".join(fh.readlines()[-keep:])
            except Exception:
                continue
            bundle.writestr("logs/" + name, redact_secrets(tail, secret_values))
        try:
            lines = ["%s\t%s\t%s" % (
                time.strftime("%Y-%m-%d %H:%M", time.localtime(created or 0)),
                kind, name) for kind, name, created in history.recent_summary()]
        except Exception:
            pass
        else:
            bundle.writestr("history_recent.txt", "\n".join(lines))
        try:
            recent_failures = read_failure_log(log_dir, 20)
        except Exception:
            recent_failures = []
        try:
            _c = crash_log_summary(log_dir)
        except Exception:
            _c = {"count": 0, "last": ""}
        crash_count = int(_c.get("count") or 0)
        last_crash = _c.get("last") or ""
        lang_db = st.get("langpack_db", "")
        # 语言包有几条：查「为什么搜不到台词」时，先看它是不是选错库或库是空的
        lang_rows = -1
        if lang_db and os.path.exists(lang_db):
            try:
                with closing(open_langpack_readonly(lang_db)) as connection:
                    lang_rows = int(connection.execute("select count(*) from lp").fetchone()[0])
            except Exception:
                lang_rows = -1
        try:
            db_mode, db_items = history.health_meta()
        except Exception:
            db_mode, db_items = "?", 0
        # 「记录悄悄丢了」先看这两行：库文件多大、上一次写入失败说了什么
        try:
            db_size = os.path.getsize(history.DB_PATH)
        except Exception:
            db_size = 0
        db_last_error = str(getattr(history, "LAST_WRITE_ERROR", "") or "")
        try:
            _bak, _bak_ts = history.last_backup()
            db_last_backup = os.path.basename(_bak) if _bak else ""
            if _bak_ts:
                db_last_backup += " (%s)" % time.strftime("%Y-%m-%d %H:%M",
                                                          time.localtime(_bak_ts))
        except Exception:
            db_last_backup = ""
        bundle.writestr("meta.txt", "\n".join([
            "app=%s v%s" % (APP_NAME, APP_VER),
            "repo=%s" % utils_mod.DEFAULT_UPDATE_REPO,
            "mode=%s" % ("lite" if lite else "pro"),
            "python=%s" % sys.version.split()[0],
            "platform=%s" % sys.platform,
            "langpack=%s" % ("yes" if lang_db and os.path.exists(lang_db) else "no"),
            "langpack_name=%s" % (os.path.basename(lang_db) if lang_db else "-"),
            "langpack_rows=%s" % (lang_rows if lang_rows >= 0 else "?"),
            "watch=%s" % ("on" if st.get("watch_enabled") else "off"),
            "out_root=%s" % ("ok" if os.path.isdir(st.get("out_root", "")) else "missing"),
            "db=%s/%d items" % (db_mode, db_items),
            "db_size=%s" % human_size(db_size),
            "db_last_error=%s" % (db_last_error[:200] or "-"),
            "db_last_backup=%s" % (db_last_backup or "-"),
            "last_failures=%d" % len(recent_failures),
            "last_failure=%s" % ((" | ".join("%s:%s" % (k, m[:40])
                                             for _t, k, m in recent_failures[:2])) or "-"),
            "crashes=%d" % crash_count,
            "last_crash=%s" % (last_crash or "-"),
            "selfcheck_missing=%d" % len(check_missing),
            "selfcheck_warnings=%d" % len(check_warnings),
            "created=%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
        ]))

LANG_COLS = (("all", "label_all"), ("zh", "label_hit_zh"), ("en", "label_hit_en"))


def lang_col_labels():
    return [t(k) for _v, k in LANG_COLS]


def langpack_filter(words, col="all", idx_prefix="", only_empty=False):
    """把关键词与列选择变成 (where 片段列表, 参数列表)。

    界面与 `--lang-search` 共用一份，避免两处 SQL 写法各错一半。
    `%` 和 `_` 按字面匹配：查「100%」「player_name」时不该当通配符。
    """
    where, args = [], []
    if only_empty:
        # 「这条还没翻」：en 为空（含只有空格）。判断覆盖率时最常用的一档
        where.append("(en is null or trim(en) = '')")
    if idx_prefix:
        # 按语段前缀筛（19551501 → 某角色的全部台词）；和关键词是 AND 关系
        where.append("(idx like ? escape '!')")
        args.append(like_literal(idx_prefix, prefix=True))
    for w in words:
        like = like_literal(w)
        if col == "key":
            where.append("(key like ? escape '!')")
            args += [like]
        elif col == "zh":
            where.append("(zh like ? escape '!')")
            args += [like]
        elif col == "en":
            where.append("(en like ? escape '!')")
            args += [like]
        else:
            where.append("(key like ? escape '!' or zh like ? escape '!'"
                         " or en like ? escape '!')")
            args += [like, like, like]
    return where, args


PRUNE_KIND_ALIASES = {"shot": "shot", "audio": "audio", "video": "video",
                      "screen": "video"}


def prune_kind_value(raw):
    """`--prune-history --kind` 的取值归一：录屏在索引里存的是 video。

    以前 `--kind screen` 原样传给 prune（where kind='screen'），而库里根本没有这个
    kind——命令成功退出、一条也没删，用户以为清过了。
    """
    return PRUNE_KIND_ALIASES.get((raw or "").strip().lower(), "")


def langpack_probe(db):
    """检查这个文件能不能当语言包用：返回 (条目数, 错误文本)。

    选错库（比如随手点了一个普通 .db）时，界面会一直「搜不到台词」，
    而设置页看起来一切正常——选完当场验一次最省事。
    """
    import sqlite3
    try:
        con = sqlite3.connect(db)
        try:
            n = int(con.execute("select count(*) from lp").fetchone()[0])
        finally:
            con.close()
        return n, ""
    except Exception as e:
        return 0, str(e) or e.__class__.__name__


def langpack_count(db, words, col="all", idx_prefix="", only_empty=False):
    """当前条件下的命中总数（只数不取，脚本判断覆盖率时用）。"""
    where, args = langpack_filter(words, col, idx_prefix, only_empty)
    con = open_langpack_readonly(db)
    try:
        return int(con.execute("select count(*) from lp where " + " and ".join(where),
                               list(args)).fetchone()[0])
    finally:
        con.close()


def langpack_page(db, words, col="all", offset=0, limit=200, idx_prefix="",
                  only_empty=False):
    """按关键词取一页语言包条目（idx, key, zh, en）。"""
    where, args = langpack_filter(words, col, idx_prefix, only_empty)
    con = open_langpack_readonly(db)
    try:
        sql = ("select idx, key, zh, en from lp where " + " and ".join(where)
               + " order by idx limit ? offset ?")
        return con.execute(sql, list(args) + [int(limit), int(offset)]).fetchall()
    finally:
        con.close()


def lang_col_value(label, default=None):
    for val, key in LANG_COLS:
        if label == t(key):
            return val
    return default


def lang_col_label(value):
    """`lang_col_value` 的反向：值 → 当前界面语言下的显示文字。"""
    for val, key in LANG_COLS:
        if val == value:
            return t(key)
    return t("label_all")


def scale_label(key):
    if key == "auto":
        return t("scale_auto")
    try:
        return "%d%%" % round(float(key) * 100)
    except Exception:
        return str(key)


def scale_labels():
    return [scale_label(k) for k in SCALE_CHOICES]


def scale_value(label, default="auto"):
    for k in SCALE_CHOICES:
        if scale_label(k) == label:
            return k
    return default
HIST_PAGE = 200        # 历史页每页条数；「加载更多」按这个步长往后翻
GAL_THUMB = (72, 40)   # 画廊缩略图在 100% 下的尺寸
# 转写支持的文件类型（与「选文件」对话框一致）：粘贴路径时先按它挡一下
TRANSCRIBE_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".flac",
                   ".mp4", ".mov", ".mkv", ".avi")
SHOT_REPORT_WINDOW_LIMIT = 512
TRANSCRIBE_NO_SPEECH = "no_speech"   # 一整段音频没识别出任何一行

# 判读四档：utils.grade_translation() 保持纯函数（测试断言中文），界面再翻
GRADE_KEYS = {"致命": "grade_fatal", "需修": "grade_fix",
              "可接受": "grade_ok", "可入库": "grade_ship"}

# 语录体检的四档判定：库里/CSV 里存中文（数据稳定），界面日志按当前语言显示
QUOTE_VERDICT_KEYS = {"一致": "verdict_same", "部分": "verdict_partial",
                      "存疑": "verdict_doubt", "无匹配": "verdict_none"}


def quote_verdict_label(value):
    return t(QUOTE_VERDICT_KEYS.get(value, "verdict_doubt"))

def grade_label(grade):
    return t(GRADE_KEYS.get(grade, "grade_fix"))

# 录屏质量：下拉显示当前语言，存设置时再换回 high/medium/low
QUALITY_KEYS = (("q_high", "high"), ("q_medium", "medium"), ("q_low", "low"))


def quality_labels():
    return [t(k) for k, _v in QUALITY_KEYS]


def quality_value(label, default="medium"):
    for key, val in QUALITY_KEYS:
        if label == t(key):
            return val
    return default


COLOR_KEYS = (("c_red", "red"), ("c_yellow", "yellow"), ("c_green", "green"))


def color_labels():
    return [t(k) for k, _v in COLOR_KEYS]


def color_value(label, default="red"):
    for key, val in COLOR_KEYS:
        if label == t(key):
            return val
    return default


def color_label(value):
    for key, val in COLOR_KEYS:
        if val == value:
            return t(key)
    return t("c_red")


def quality_label(value):
    for key, val in QUALITY_KEYS:
        if val == value:
            return t(key)
    return t("q_medium")


def gal_page_size(avail, scale=1.0, thumb=GAL_THUMB[0], gap=6, more=40):
    """一页放几张缩略图：按卡片实际宽度算，并给「更多」按钮留位。

    以前固定按 72+6 与 46 预留，界面缩放后缩略图与按钮都变宽，预算偏大，
    行尾的「更多」会被挤出卡片右边缘（实测 168% 时只剩半个字）。
    """
    try:
        avail = float(avail)
        scale = max(0.75, min(3.0, float(scale)))
    except Exception:
        return 12
    if avail < 300:
        return 12
    per = max(24, int(thumb * scale) + gap)
    reserve = int((more + 6) * scale)
    n = max(3, int((avail - reserve) // per))
    return min(n, 24)



def _label_col_width(texts, floor=8):
    """设置页左侧标签列宽（字符数），按当前语言实测取最长的一条。

    原来写死 `width=8`：英文「Seg sensitivity」在 10pt 下被裁成「Seg sensiti」，
    而 Tk 的 Label width 以字符计，写死就一定会被别的语言撑破。先用当前字号
    量出像素，再折回「0」的宽度，CJK/韩文这种倍宽字形也算得准。
    """
    try:
        from tkinter import font as tkfont
        f = tkfont.Font(font=(T.f_ui, T.fs_label))
        unit = max(1, f.measure("0"))
        need = max([f.measure(x) for x in texts] or [0])
        return max(floor, -(-need // unit) + 1)
    except Exception:
        return floor


# --------------------------------------------------------------------------- 主应用
class Studio:
    def __init__(self, root, *, force_lite=False):
        self.root = root
        # `--lite` 只是本次运行的模式，不能写进设置：以前它直接改 st["mode"]，
        # 关窗保存/点保存设置就把 Lite 永久留下去了，下次启动莫名变成 Lite
        self._force_lite = bool(force_lite)
        self.st = load_settings()
        self.is_lite = self._force_lite or self.st.get("mode", "pro") == "lite"
        if not self.is_lite:
            try:
                import terminology  # noqa: F401
            except ImportError:
                # Lite 包裁剪了 terminology（判读核心），自动强制极速版
                self.is_lite = True
        self._settings_repaired = list(getattr(utils_mod, "LAST_REPAIRS", []))
        self._settings_load_error = str(getattr(utils_mod, "LAST_LOAD_ERROR", ""))
        # 消息本身留作记录，单独用一个标记控制「只提示一次」：
        # 以前提示完就把消息清空，既没法再显示（比如关于页想提），
        # 也让「提示是否已经弹过」取决于 after() 的时机
        self._settings_unreadable = bool(self._settings_load_error)
        self._settings_restored = str(getattr(utils_mod, "LAST_LOAD_RESTORED", ""))
        self._settings_kept = str(getattr(utils_mod, "LAST_LOAD_KEPT", ""))
        set_lang(self.st.get("ui_lang", "zh"))
        T.apply(self.st.get("theme", "dark"))
        self.q = queue.Queue()
        self._trans_cancel = threading.Event()
        self._trans_busy = False
        self._manual_transcript_started = False
        self._batch_pending = []
        # 所有转写共用同一个 WhisperModel，它不保证线程安全：转写页 / 批量 /
        # 监听目录 / 录音流水线可能同时开跑，必须串起来
        self._trans_lock = threading.Lock()
        self._watch_q = queue.Queue()
        self._watch_worker = None
        self._watch_lock = threading.Lock()
        self._watch_stop = None
        self._watch_dir_current = ""
        self._shot_delay_job = None
        self._shot_window_titles = {}
        self.cap = None
        self.cap_path = None
        self._audio_error_capture = None
        self._audio_stop_job = None
        self.video = None
        self.video_path = None
        self.video_t0 = None
        self._video_stop_job = None
        self._video_copy_token = None
        self._video_history_dirty = False
        self.pages = {}
        self.nav = {}
        self.cur = None

        self._dirs()
        self._build()
        try:
            S = T.scale
            w = int(int(self.st.get("win_w", 1180 if not self.is_lite else 1000)) * S)
            h = int(int(self.st.get("win_h", 820 if not self.is_lite else 700)) * S)
            if not self.is_lite and h < int(720 * S):
                h = int(820 * S)   # 旧设置存了偏矮的窗口，Pro 会压没底部按钮
            if w < int(1000 * S):
                w = int(1000 * S)
            # 缩放后的窗口不能超过桌面，否则会有一半在屏幕外、点不到
            try:
                _vx, _vy, vw, vh = virtual_screen()
                if vw > 100 and vh > 100:
                    w, h = min(w, vw - 20), min(h, vh - 60)
            except Exception:
                pass
            placed = False
            x, y = self.st.get("win_x"), self.st.get("win_y")
            if isinstance(x, int) and isinstance(y, int):
                # 显示器拔掉/改了布局时，旧坐标可能落在屏幕外 —— 先校验再恢复
                try:
                    import ctypes
                    from ctypes import wintypes
                    u = ctypes.windll.user32
                    # MONITOR_DEFAULTTONULL=0：点不在任何显示器上就返回 0
                    if u.MonitorFromPoint(wintypes.POINT(x + 60, y + 40), 0):
                        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
                        placed = True
                except Exception:
                    pass
            if not placed:
                self.root.geometry("%dx%d" % (w, h))
        except Exception:
            pass
        self.root.after(80, self._pump)
        self.select(self.st.get("last_page", "shot") if not self.is_lite else "shot")
        try:
            threading.Thread(target=run_global_hotkeys,
                             args=(lambda i: self.q.put(("hotkey", i)),
                                   lambda ok, total: self.q.put(("hotkeys", (ok, total)))),
                             daemon=True).start()
        except Exception:
            pass
        try:
            threading.Thread(target=self._prewarm_encoder, daemon=True).start()
        except Exception:
            pass
        try:
            threading.Thread(target=self._list_endpoints, daemon=True).start()
        except Exception:
            pass
        if not self.st.get("onboarded"):
            self.root.after(600, self._show_onboarding)
        try:
            threading.Thread(target=self._check_update, daemon=True).start()
        except Exception:
            pass
        # 画廊缩略图要解码整张 2K 截图（8 张约 1.8s）：不在启动时无条件加载，
        # 由 select("shot") 按需触发（见 _schedule_gallery），开在别的页不用白等
        if self._settings_load_error:
            self.root.after(500, self._warn_unreadable_settings)
        elif self._settings_repaired:
            self.root.after(600, self._warn_repaired_settings)
        if getattr(self, "_out_root_error", ""):
            self.root.after(900, self._warn_out_root)
        if not self.is_lite and self.st.get("langpack_db"):
            # 选错库时界面只会「搜不到台词」，不主动说的话没人会去翻那一行
            self.root.after(1050, self._warn_langpack_health)
        capped = getattr(self.root, "_ui_scale_capped", None)
        if capped:
            eff = int(round(capped[1] * 100))
            self.root.after(1200, lambda: self.toast.show(
                t("msg_scale_capped") % eff, "warn"))

    # ---------- 目录 ----------
    def _dirs(self):
        fallback = os.path.join(HERE, "captures")
        root = self.st.get("out_root") or fallback
        try:
            self._set_out_dirs(root)
        except Exception as e:
            # U 盘拔了、路径其实是个文件、网络盘掉线：不能因此起不来
            self._out_root_error = str(e) or e.__class__.__name__
            root = fallback
            self.st["out_root"] = fallback
            try:
                save_settings(self.st)
            except Exception:
                pass
            self._set_out_dirs(root)

    def _set_out_dirs(self, root):
        self.out_root = root          # 导出/另存默认位置，打包后安装目录不可写
        self.out_shot = os.path.join(root, "screenshots")
        self.out_audio = os.path.join(root, "audio")
        self.out_screen = os.path.join(root, "videos")
        for d in (self.out_shot, self.out_audio, self.out_screen):
            os.makedirs(d, exist_ok=True)
        self._migrate_legacy_dir(os.path.join(root, "screens"), self.out_shot)
        self._migrate_legacy_dir(os.path.join(root, "screen"), self.out_screen)
        self._migrate_legacy_dir(os.path.join(root, "recordings"), self.out_screen)

    def _migrate_legacy_dir(self, old, new):
        if not os.path.isdir(old):
            return
        try:
            os.makedirs(new, exist_ok=True)
            for fn in os.listdir(old):
                src = os.path.join(old, fn)
                dst = os.path.join(new, fn)
                if not os.path.exists(dst):
                    os.rename(src, dst)
            if not os.listdir(old):
                os.rmdir(old)
        except Exception:
            pass

    # ---------- 框架 ----------
    def _build(self):
        # 命令行 --shot-once：截一张就退出（脚本/热键外部调用）
        if not hasattr(self, "_shot_once"):
            self._shot_once = "--shot-once" in sys.argv
        self.root.title("%s · v%s" % (APP_NAME, APP_VER))
        # Pro 卡片多（判读按钮两行 + OCR 框 + 底部栏），680 高装不下会把底部按钮压没
        S = T.scale
        self.root.geometry("%dx%d" % (int(1180 * S), int(820 * S)) if not self.is_lite
                           else "%dx%d" % (int(1000 * S), int(700 * S)))
        # 最小尺寸也要夹到桌面内：250% 时 1000*2.5=2500 宽、700*2.5=1750 高，
        # 在 1440p 屏上这个最小值比屏幕还高，WM 会无视后面的 geometry 限制，
        # 窗口下半截永远在屏幕外。
        min_w, min_h = int(1000 * S), int((700 if not self.is_lite else 660) * S)
        try:
            _vx, _vy, vw, vh = virtual_screen()
            if vw > 100 and vh > 100:
                min_w, min_h = min(min_w, vw - 20), min(min_h, vh - 60)
        except Exception:
            pass
        self.root.minsize(max(min_w, 320), max(min_h, 240))
        self.root.configure(bg=T.bg)

        body = tk.Frame(self.root, bg=T.bg)
        body.pack(fill="both", expand=True)

        self._build_rail(body)
        tk.Frame(body, bg=T.border, width=max(1, int(round(S)))).pack(side="left", fill="y")
        right = tk.Frame(body, bg=T.bg)
        right.pack(side="left", fill="both", expand=True)
        self._build_workspace(right)

        self.toast = Toast(self.root)
        # 截图页左右方向键切换画廊图片（焦点在输入框里时不抢键）
        self.root.bind("<Left>", lambda e: self._gal_key(-1))
        self.root.bind("<Right>", lambda e: self._gal_key(1))

        self._page_shot()
        self._page_audio()
        self._load_audio_list()
        self._page_screen()
        self._page_text()
        if not self.is_lite:
            self._page_lang()
        self._page_history()
        self._page_settings()
        self._page_about()
        self._apply_watch_setting()
        self._update_root_size()

    def _build_rail(self, parent):
        scale = T.scale
        inset = round(12 * scale)
        rail = tk.Frame(parent, bg=T.rail, width=round(200 * scale))
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)

        brand = tk.Frame(rail, bg=T.rail)
        brand.pack(fill="x", padx=inset, pady=(round(15 * scale), round(13 * scale)))
        mark_size = round(36 * scale)
        mark = tk.Canvas(brand, width=mark_size, height=mark_size, bg=T.rail,
                         highlightthickness=0, bd=0)
        mark.pack(side="left", padx=(0, round(9 * scale)))
        round_rect(mark, 1, 1, mark_size - 1, mark_size - 1, round(11 * scale),
                   fill=T.accent, outline="")
        mark.create_text(mark_size / 2, mark_size / 2, text=I_SHOT, fill=T.on_accent,
                         font=(T.f_icon, T.fs_heading))
        identity = tk.Frame(brand, bg=T.rail)
        identity.pack(side="left", fill="x", expand=True)
        tk.Label(identity, text=APP_NAME, bg=T.rail, fg=T.text, padx=0, pady=0,
                 font=(T.f_ui, T.fs_heading, "bold")).pack(anchor="w")
        tk.Label(identity, text=t("app_subtitle"), bg=T.rail, fg=T.dim2, padx=0, pady=0,
                 font=(T.f_ui, T.fs_caption)).pack(anchor="w")

        footer = tk.Frame(rail, bg=T.rail)
        footer.pack(side="bottom", fill="x", padx=inset, pady=(0, round(12 * scale)))
        tk.Frame(footer, bg=T.border, height=max(1, round(scale))).pack(fill="x", pady=(0, round(10 * scale)))
        tk.Label(footer, text="LITE" if self.is_lite else "PRO",
                 bg=T.accent_soft, fg=T.accent, padx=round(7 * scale), pady=round(2 * scale),
                 font=(T.f_ui, T.fs_caption, "bold")).pack(side="left")
        tk.Label(footer, text="v%s" % APP_VER, bg=T.rail, fg=T.dim2, padx=0,
                 font=(T.f_num, T.fs_caption)).pack(side="right")

        for caption, entries in (
            (t("nav_group_workflow"), (("shot", I_SHOT, t("nav_shot")),
                                       ("audio", I_MIC, t("nav_audio")),
                                       ("screen", I_VIDEO, t("nav_screen")),
                                       ("text", I_DOC, t("nav_text")))),
            (t("nav_group_library"), (("lang", I_SEARCH, t("nav_lang")),
                                      ("history", I_HISTORY, t("nav_history")))),
            (t("nav_group_studio"), (("settings", I_GEAR, t("nav_settings")),
                                     ("about", I_INFO, t("nav_about")))),
        ):
            tk.Label(rail, text=caption, bg=T.rail, fg=T.dim2, padx=0, pady=0,
                     font=(T.f_ui, T.fs_caption, "bold")).pack(
                         anchor="w", padx=inset + round(8 * scale),
                         pady=(round(10 * scale), round(4 * scale)))
            for key, icon, label in entries:
                if self.is_lite and key == "lang":
                    continue
                item = NavItem(rail, icon, label, lambda k=key: self.select(k),
                               width=176, height=36)
                item.pack(padx=inset, pady=(0, round(3 * scale)))
                self.nav[key] = item

    def _build_workspace(self, parent):
        scale = T.scale
        gutter = round(16 * scale)
        stroke = max(1, round(scale))
        head = tk.Frame(parent, bg=T.bg)
        head.pack(fill="x", padx=gutter, pady=(round(12 * scale), round(8 * scale)))
        title_size = round(44 * scale)
        self.page_mark = tk.Canvas(head, width=title_size, height=title_size, bg=T.bg,
                                   highlightthickness=0, bd=0)
        self.page_mark.pack(side="left", padx=(0, round(12 * scale)))
        round_rect(self.page_mark, 1, 1, title_size - 1, title_size - 1,
                   round(12 * scale), fill=T.accent_soft, outline="")
        self._page_mark_icon = self.page_mark.create_text(
            title_size / 2, title_size / 2, fill=T.accent, font=(T.f_icon, T.fs_heading))
        titles = tk.Frame(head, bg=T.bg)
        titles.pack(side="left", fill="x", expand=True)
        self.lb_title = tk.Label(titles, text="", bg=T.bg, fg=T.text, padx=0, pady=0,
                                 font=(T.f_ui, T.fs_display, "bold"), anchor="w")
        self.lb_title.pack(fill="x")
        self.lb_sub = tk.Label(titles, text="", bg=T.bg, fg=T.dim, padx=0, pady=0,
                               font=(T.f_ui, T.fs_label), anchor="w")
        self.lb_sub.pack(fill="x")

        bar = tk.Frame(parent, bg=T.bg)
        bar.pack(side="bottom", fill="x", padx=gutter, pady=(round(7 * scale), round(7 * scale)))
        tk.Frame(bar, bg=T.border, height=stroke).pack(fill="x", pady=(0, round(6 * scale)))
        status = tk.Frame(bar, bg=T.bg)
        status.pack(fill="x")
        output = tk.Frame(status, bg=T.bg)
        output.pack(side="right", padx=(round(12 * scale), 0))
        tk.Label(output, text=I_FOLDER, bg=T.bg, fg=T.dim2, padx=0, pady=0,
                 font=(T.f_icon, T.fs_caption)).pack(side="left", padx=(0, round(6 * scale)))
        self.lb_out = tk.Label(output, text=tr("输出  ") + shorten(self.st.get("out_root"), 46),
                               bg=T.bg, fg=T.dim2, padx=0, pady=0,
                               font=(T.f_ui, T.fs_caption))
        self.lb_out.pack(side="left")
        self.lb_status = tk.Label(status, text=t("label_ready"), bg=T.bg, fg=T.dim,
                                  padx=0, pady=0, font=(T.f_ui, T.fs_caption), anchor="w")
        self.lb_status.pack(side="left", fill="x", expand=True)

        self.host = tk.Frame(parent, bg=T.bg)
        self.host.pack(fill="both", expand=True, padx=gutter)

    # ---------- 页面切换 ----------
    def select(self, key):
        if self.cur == key:
            return
        page = self.pages.get(key)
        if page is None:
            # Lite 版没有语言包页，但 F10 仍然绑着 select("lang")：直接按下去会抛 KeyError
            # （整段回调被 tkinter 吞掉，界面上什么都不会发生）
            try:
                self.toast.show(t("msg_lite_no_page"), "warn")
            except Exception:
                pass
            return
        for k, item in self.nav.items():
            item.set_active(k == key)
        self.cur = key
        if key == "shot":
            if not getattr(self, "_gal_loaded", False):
                self.root.after(200, self._schedule_gallery)
            else:
                # 目录里有新文件（外部拷进来）或在资源管理器里被删掉：
                # 切回这一页就重扫一次，别让画廊一直停在打开程序那一刻
                self.root.after(0, self._refresh_gallery_if_changed)
        if key == "audio":
            # 外部拷进来的录音 / 资源管理器里删掉的录音：切回这页就重扫一次
            self.root.after(0, self._refresh_audio_if_changed)
        if key == "history":
            # 每次进历史页都对一次数据库：刚截的图/刚删的条目要立刻反映出来，
            # 不能只等「视频合流完」那一次
            self._video_history_dirty = True
            self._refresh_video_history()
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        title = t("title_" + key)
        sub = t("sub_" + key)
        self.lb_title.configure(text=title)
        self.lb_sub.configure(text=sub)
        self.page_mark.itemconfigure(self._page_mark_icon, text=self.nav[key]._icon)

    # ---------- 截图页 ----------
    def _page_shot(self):
        p = tk.Frame(self.host, bg=T.bg, name="shot_workbench")
        self.pages["shot"] = p
        scale = T.scale
        px = lambda value: max(1, round(value * scale))
        gutter, gap = px(12), px(6)
        action_font = tkfont.Font(root=self.root, family=T.f_ui, size=T.fs_label)

        def label(parent, key, *, size=T.fs_label, bold=False, fg=None):
            return tk.Label(parent, text=t(key), bg=parent["bg"], fg=fg or T.dim,
                            font=(T.f_ui, size, "bold" if bold else "normal"),
                            padx=0, pady=0, anchor="w")

        def action_width(key, minimum=0, icon=None, suffix=""):
            inset = 46 if icon else 20
            return max(minimum, math.ceil(action_font.measure(t(key) + suffix) / scale + inset))

        def action(parent, key, cmd, kind="ghost", *, width=0, height=30, icon=None,
                   suffix="", keyboard=False):
            button = Button(parent, t(key) + suffix, kind, cmd,
                            width=action_width(key, width, icon, suffix), height=height,
                            icon=icon, radius=6)
            if parent["bg"] != T.surface:
                button.set_bg(parent["bg"])
            if keyboard:
                button.configure(takefocus=True)
                button.bind("<FocusIn>", button._on_enter)
                button.bind("<FocusOut>", button._on_leave)

                def invoke(_event):
                    if button._state == "normal":
                        cmd()
                    return "break"

                button.bind("<Return>", invoke)
                button.bind("<space>", invoke)
            return button

        # Disclosure panels float above the workbench. Opening one never moves the canvas.
        active = None
        dismissers = []

        def close_panel(_event=None):
            nonlocal active
            panel, active = active, None
            if panel is not None and panel[0].winfo_exists():
                panel[0].place_forget()

        def position_panel():
            if active is None:
                return
            panel, trigger, above = active
            right = p.winfo_width() - px(2)
            outer_width = min(panel.winfo_reqwidth(), max(1, right - px(2)))
            anchor_right = trigger.winfo_rootx() - p.winfo_rootx() + trigger.winfo_width()
            x = max(px(2), min(right - outer_width, anchor_right - outer_width))
            y = trigger.winfo_rooty() - p.winfo_rooty()
            y += -panel.winfo_reqheight() - gap if above else trigger.winfo_height() + gap
            panel.place(x=x, y=max(px(2), y), width=outer_width)

        def after_closing(cmd):
            def call():
                close_panel()
                return cmd()
            return call

        def panel_button(parent, key, *, above=False):
            panel = tk.Frame(p, bg=T.surface, highlightbackground=T.border,
                             highlightcolor=T.border, highlightthickness=px(1), bd=0, name=key)
            panel.grid_columnconfigure(0, weight=1)
            header = tk.Frame(panel, bg=T.surface)
            header.grid(row=0, column=0, sticky="ew", padx=gutter, pady=(px(9), gap))
            label(header, key, bold=True, fg=T.text).pack(side="left")
            close = action(header, "shot_panel_close", close_panel, height=24, keyboard=True)
            close.pack(side="right", padx=(gutter, 0))
            body = tk.Frame(panel, bg=T.surface)
            body.grid(row=1, column=0, sticky="ew", padx=gutter, pady=(0, gutter))

            def toggle():
                nonlocal active
                if active is not None and active[0] is panel:
                    close_panel()
                    trigger.focus_set()
                    return
                close_panel()
                panel.update_idletasks()
                active = (panel, trigger, above)
                position_panel()
                panel.lift()
                close.focus_set()

            trigger = action(parent, key, toggle, suffix=" \u25be", keyboard=True)

            def bind_dismiss(widget):
                def dismiss(_event):
                    close_panel()
                    trigger.focus_set()
                    return "break"
                widget.bind("<Escape>", dismiss, add="+")
                for child in widget.winfo_children():
                    bind_dismiss(child)

            # Existing ttk comboboxes keep their dropdown keyboard handling.
            dismissers.append(lambda: bind_dismiss(panel))
            trigger.bind("<Configure>", lambda _event: position_panel() if active else None, add="+")
            return trigger, body

        p.bind("<Unmap>", close_panel, add="+")
        p.bind("<Configure>", lambda _event: position_panel() if active else None, add="+")

        toolbar = tk.Frame(p, bg=T.surface, name="capture_toolbar")
        toolbar.pack(fill="x", pady=(0, px(8)))
        capture = tk.Frame(toolbar, bg=T.surface)
        capture.pack(fill="x", padx=gutter, pady=px(7))
        opts, settings = panel_button(capture, "shot_capture_options")
        opts.pack(side="right")
        action(capture, "btn_shot_full", after_closing(self.shot_full), "primary",
               height=32, icon=I_SHOT, keyboard=True).pack(side="left")
        action(capture, "btn_shot_region", after_closing(self.shot_region),
               height=32, keyboard=True).pack(side="left", padx=(gap, 0))
        tk.Frame(capture, width=px(2), bg=T.border).pack(
            side="left", fill="y", padx=gutter, pady=px(5))
        label(capture, "label_window", size=T.fs_caption).pack(side="left", padx=(0, gap))
        self.cb_win = ttk.Combobox(capture, values=[], state="readonly", width=20)
        self.cb_win.pack(side="left", fill="x", expand=True)
        action(capture, "btn_shot_window", after_closing(self.shot_window),
               height=32, keyboard=True).pack(side="left", padx=(gap, gutter))

        settings.grid_configure(pady=(0, px(9)))

        def capture_row(row, top=0):
            line = tk.Frame(settings, bg=T.surface)
            line.grid(row=row, column=0, sticky="ew", pady=(top, 0))
            return line

        timing = capture_row(0)
        self.btn_shot_delay = action(timing, "btn_shot_delay", after_closing(self.shot_delay),
                                     keyboard=True)
        self.btn_shot_delay.pack(side="left")
        self.cb_delay = ttk.Combobox(timing, values=["1", "3", "5", "10"],
                                     state="readonly", width=4)
        delay = str(self.st.get("shot_delay", "3") or "3")
        self.cb_delay.set(delay if delay in ("1", "3", "5", "10") else "3")
        self.cb_delay.pack(side="left", padx=(gap, 0))
        # 延时秒数以前写死回 3：选好的档位重建界面/重启就丢
        self.cb_delay.bind("<<ComboboxSelected>>",
                           lambda e: (self.st.__setitem__("shot_delay", self.cb_delay.get()),
                                      self._save_soon()))
        label(timing, "label_delay_sec").pack(side="left", padx=(gap, gutter))
        self.btn_burst = action(timing, "btn_burst", after_closing(self._do_burst),
                                keyboard=True)
        self.btn_burst.pack(side="left")
        fields = capture_row(1, gap)
        fields.grid_columnconfigure(1, weight=1)
        field_gap = px(3)
        label(fields, "label_format").grid(row=0, column=0, sticky="w",
                                           padx=(0, gap), pady=(0, field_gap))
        self.cb_shot_fmt = ttk.Combobox(fields, values=["PNG", "JPG"], state="readonly", width=6)
        self.cb_shot_fmt.set(self.st.get("shot_format", "png").upper())
        self.cb_shot_fmt.grid(row=0, column=1, sticky="w", pady=(0, field_gap))
        self.cb_shot_fmt.bind("<<ComboboxSelected>>",
                              lambda e: (self.st.__setitem__("shot_format",
                                                             self.cb_shot_fmt.get().lower()),
                                         self._save_soon()))
        label(fields, "label_module").grid(row=1, column=0, sticky="w", padx=(0, gap))
        self.en_module = tk.Entry(fields, width=21, bg=T.surface2, fg=T.text, insertbackground=T.text,
                                  relief="flat", font=(T.f_ui, T.fs_body), highlightthickness=1,
                                  highlightbackground=T.border)
        self.en_module.grid(row=1, column=1, sticky="ew", ipady=3)
        self.en_module.insert(0, self.st.get("shot_module", ""))
        self.en_module.bind("<KeyRelease>",
                            lambda e: (self.st.__setitem__("shot_module",
                                                           self.en_module.get().strip()),
                                       self._save_soon()))
        tk.Frame(settings, height=px(1), bg=T.border).grid(
            row=2, column=0, sticky="ew", pady=(gap, 0))

        def option(index, key, value, cmd):
            row = capture_row(index, gap if index == 3 else field_gap)
            switch = Switch(row, value, command=cmd, bg=T.surface)
            switch.pack(side="left", padx=(0, gap))
            label(row, key).pack(side="left")
            return switch

        self.sw_watermark = option(3, "label_watermark", self.st.get("shot_watermark", True),
                                   lambda v: (self.st.__setitem__("shot_watermark", v),
                                              self._save_soon()))
        self.sw_after = option(4, "label_auto_copy", bool(self.st.get("shot_copy_after", True)),
                               lambda v: (self.st.__setitem__("shot_copy_after", v), self._save_now()))
        if not self.is_lite:
            self.sw_ocr_after = option(5, "label_auto_ocr", bool(self.st.get("auto_ocr", False)),
                                       lambda v: (self.st.__setitem__("auto_ocr", v), self._save_now()))

        refresh = capture_row(6, gap)
        action(refresh, "shot_refresh_windows", self._refresh_windows,
               height=26, keyboard=True).pack(side="left")

        workspace = tk.Frame(p, bg=T.surface, name="preview_workspace")
        workspace.pack(fill="both", expand=True)
        foot = tk.Frame(workspace, bg=T.surface, name="delivery_bar")
        foot.pack(side="bottom", fill="x")
        tk.Frame(foot, bg=T.border, height=px(1)).pack(fill="x", padx=gutter)
        output = tk.Frame(foot, bg=T.surface)
        output.pack(fill="x", padx=gutter, pady=px(6))
        label(output, "shot_delivery", bold=True, fg=T.text).pack(side="left", padx=(0, gutter))
        action(output, "btn_open_dir", after_closing(
            lambda: self._open_out_dir(self.out_shot)), keyboard=True).pack(side="left")
        # 回到画廊里翻到之前那张图，想再贴一次：以前只能打开文件复制，或重截一张
        action(output, "btn_copy_image", after_closing(self._copy_shot_image),
               keyboard=True).pack(side="left", padx=(gap, 0))
        if not self.is_lite:
            exports, export_body = panel_button(output, "shot_review_export", above=True)
            exports.pack(side="left", padx=(gap, 0))
            for key, cmd in (("btn_diff", self._do_diff),
                             ("btn_diff_prev", self._diff_previous_shot),
                             ("btn_export_match", self._export_match_csv),
                             ("btn_export_update", self._export_lang_update_csv)):
                action(export_body, key, after_closing(cmd), keyboard=True).pack(anchor="w", pady=(0, gap))
        feishu, feishu_body = panel_button(output, "shot_feishu_delivery", above=True)
        feishu.pack(side="right")
        row = tk.Frame(feishu_body, bg=T.surface)
        row.pack(fill="x", pady=(0, gap))
        label(row, "label_buglist_row").pack(side="left", padx=(0, gap))
        self.var_feishu_row = tk.StringVar()
        tk.Entry(row, textvariable=self.var_feishu_row, width=7, bg=T.surface2, fg=T.text,
                 insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                 highlightthickness=1, highlightbackground=T.border).pack(side="left", ipady=3)
        row_actions = tk.Frame(feishu_body, bg=T.surface)
        row_actions.pack(fill="x")
        action(row_actions, "btn_push_feishu", after_closing(self._push_to_feishu),
               "secondary", keyboard=True).pack(side="left")
        action(row_actions, "btn_batch_push", after_closing(self._batch_push_feishu),
               keyboard=True).pack(side="left", padx=(gap, 0))

        self.gal_frame = tk.Frame(workspace, bg=T.surface)
        self.gal_frame.bind("<Configure>", self._layout_gallery_strip)
        self._gal_viewport = tk.Frame(self.gal_frame, bg=T.surface)
        self._gal_tiles = {}
        self._gal_strip_first = 0
        self._gal_has_more = False
        self._gal_more_width = action_width("btn_more", 48)
        self._gal_more_button = action(self.gal_frame, "btn_more", self._more_gallery,
                                       width=self._gal_more_width, height=GAL_THUMB[1])
        self._gal_strip_arrows = tuple(
            Button(self.gal_frame, glyph, "ghost",
                   lambda step=step: self._layout_gallery_strip(scroll=step),
                   width=28, height=GAL_THUMB[1], font_size=T.fs_heading)
            for glyph, step in (("\u2039", -1), ("\u203a", 1))
        )
        self.gal_frame.pack(side="bottom", fill="x", padx=gutter, pady=gap)

        header = tk.Frame(workspace, bg=T.surface, name="preview_header")
        header.pack(fill="x", padx=gutter, pady=(px(7), gap))
        copy_tools = (("btn_copy_path", self._copy_shot_path),
                      ("btn_copy_report", self._copy_shot_report))
        for key, cmd in reversed(copy_tools):
            action(header, key, after_closing(cmd), height=28, keyboard=True).pack(
                side="right", padx=(gap, 0))
        label(header, "hint_preview", size=T.fs_caption).pack(side="right", padx=(gutter, gap))
        label(header, "card_preview", size=T.fs_heading, bold=True, fg=T.text).pack(
            side="left", padx=(0, gutter))
        self._shot_caption_font = tkfont.Font(root=self.root, family=T.f_ui, size=T.fs_label)
        self._shot_caption = ("", None, False)
        self.lb_shot = tk.Label(header, text="\u2014", bg=T.surface, fg=T.dim,
                                font=self._shot_caption_font, width=1, anchor="w",
                                padx=0, pady=0, bd=0, highlightthickness=0)
        self.lb_shot.pack(side="left", fill="x", expand=True)
        self.lb_shot.bind("<Configure>", self._layout_shot_caption)

        body = tk.Frame(workspace, bg=T.surface)
        body.pack(fill="both", expand=True, padx=gutter)
        stage = tk.Frame(body, bg=T.surface2, name="preview_stage")
        # 预览只申请少量高度，把剩下的空间留给会随内容增长的缩略图和操作。
        self.shot_prev = tk.Canvas(stage, bg=T.surface2, highlightthickness=0, bd=0,
                                   cursor="arrow", height=round(48 * T.scale))
        empty_lines = [line for line in t("ph_shot_empty").splitlines() if line.strip()]
        empty_title = empty_lines[0] if empty_lines else ""
        empty_hint = "\n".join(empty_lines[1:])
        self._shot_empty_badge = self.shot_prev.create_oval(
            0, 0, 1, 1, fill=T.surface3, outline=T.surface3,
            tags=("shot_empty", "shot_empty_badge"))
        self._shot_empty_icon = self.shot_prev.create_text(
            0, 0, text=I_SHOT, fill=T.accent, font=(T.f_icon, T.fs_heading),
            tags=("shot_empty", "shot_empty_icon"))
        title_font = ((T.f_ui, T.fs_body, "bold") if empty_hint
                      else (T.f_ui, T.fs_body))
        self._shot_empty_title = self.shot_prev.create_text(
            0, 0, text=empty_title, fill=T.text, font=title_font, justify="center",
            tags=("shot_empty", "shot_empty_title"))
        self._shot_empty_hint = None
        if empty_hint:
            self._shot_empty_hint = self.shot_prev.create_text(
                0, 0, text=empty_hint, fill=T.dim, font=(T.f_ui, T.fs_caption),
                justify="center", tags=("shot_empty", "shot_empty_hint"))
        self.shot_prev.bind("<Configure>", self._layout_shot_empty_state, add="+")
        self.shot_prev.bind("<Configure>", self._queue_gallery_stage_fit, add="+")
        self.shot_prev.bind("<Map>", self._queue_gallery_stage_fit, add="+")
        self.shot_prev.bind("<Destroy>", self._cancel_gallery_stage_fit, add="+")
        # 标注会话状态（画框/遮挡）在进入标注模式时重置；这里先给个明确初值
        self._annotate_mode = False
        self._ann_mask_mode = False
        self.shot_prev.bind("<ButtonPress-1>", self._annotate_press)
        self.shot_prev.bind("<B1-Motion>", self._annotate_drag)
        self.shot_prev.bind("<ButtonRelease-1>", self._annotate_release)
        self.shot_prev.bind("<Control-z>", self._annotate_undo)
        self.shot_prev.bind("<Control-Z>", self._annotate_undo)
        self.shot_prev.bind("<ButtonRelease-1>", self._queue_gallery_stage_fit, add="+")
        self.shot_prev.bind("<Double-Button-1>", self._zoom_shot)
        self.shot_prev.bind("<MouseWheel>", self._zoom_wheel)

        self.shot_prev.bind("<ButtonPress-1>", close_panel, add="+")
        if not self.is_lite:
            panel = tk.Frame(body, bg=T.surface, name="review_panel")
            panel.pack(side="right", fill="y", padx=(gutter, 0))
            tk.Frame(body, bg=T.border, width=px(2)).pack(side="right", fill="y", padx=(gutter, 0))
            label(panel, "shot_process", bold=True, fg=T.text).pack(anchor="w", pady=(0, gap))
            rows = (
                (("btn_full_check", self._do_full_check, "secondary"),
                 ("btn_ocr", self._do_ocr, "ghost")),
                (("btn_annotate", self._do_annotate, "ghost"),
                 ("btn_annotate_mode", self._toggle_annotate_mode, "ghost")),
                (("btn_match_lang", self._match_ocr_to_lang, "ghost"),
                 ("btn_copy_ocr", self._copy_ocr_text, "ghost")),
            )
            widths = tuple(max(action_width(key, 80) for key, _, _ in column)
                           for column in zip(*rows))

            def review_row(parent, tools):
                line = tk.Frame(parent, bg=T.surface)
                line.pack(fill="x", pady=(0, gap))
                for col, (key, cmd, kind) in enumerate(tools):
                    button = action(line, key, after_closing(cmd), kind,
                                    width=widths[col], height=28, keyboard=True)
                    button.pack(side="left", padx=(gap if col else 0, 0))
                    if key == "btn_annotate_mode":
                        self.btn_ann_mode = button
                    elif key == "btn_annotate_undo":
                        self.btn_ann_undo = button

            review_row(panel, rows[0])
            review_row(panel, rows[1])
            review_row(panel, (("btn_annotate_undo", self._annotate_undo, "ghost"),
                               ("btn_ann_mask", self._toggle_ann_mask, "ghost")))
            self._sync_ann_undo()

            ocr = tk.Frame(panel, bg=T.surface)
            ocr.pack(fill="x", pady=(gap, gap))
            label(ocr, "shot_ocr_language", size=T.fs_caption).pack(side="left")
            self.cb_ocr_lang = ttk.Combobox(ocr, values=[OCR_DEFAULT_LANG, "eng", "chi_sim", "jpn", "kor"],
                                            state="readonly", width=11)
            self.cb_ocr_lang.set(self.st.get("ocr_lang", OCR_DEFAULT_LANG))
            self.cb_ocr_lang.pack(side="right")
            self.cb_ocr_lang.bind("<<ComboboxSelected>>",
                                  lambda e: (self.st.__setitem__("ocr_lang",
                                                                 self.cb_ocr_lang.get()),
                                             self._save_soon()))
            results_header = tk.Frame(panel, bg=T.surface)
            results_header.pack(fill="x", pady=(0, gap))
            label(results_header, "card_result", bold=True, fg=T.text).pack(side="left")
            self.btn_ocr_read = action(results_header, "btn_lang_read", self._enlarge_ocr,
                                       height=24, keyboard=True)
            self.btn_ocr_read.pack(side="right")
            self.btn_ocr_read.configure_state("disabled")
            lower = tk.Frame(panel, bg=T.surface)
            lower.pack(side="bottom", fill="x", pady=(gap, 0))
            review_row(lower, rows[2])

            self.txt_ocr = tk.Text(panel, bg=T.surface2, fg=T.dim, bd=0, relief="flat",
                                   font=(T.f_ui, T.fs_label), padx=gap, pady=gap,
                                   wrap="word", width=1, height=1)
            self.txt_ocr.pack(fill="both", expand=True)
            self.txt_ocr.configure(state="disabled")
            self._placeholder(self.txt_ocr, t("ph_ocr"))
            self.txt_ocr.bind("<Double-Button-1>", self._enlarge_ocr)
            self.txt_ocr.bind("<Control-Return>", self._enlarge_ocr)
            # 和录音/转写页一致：右键能复制（含匹配行的整段文本）与全选
            self.txt_ocr.bind("<Button-3>", self._ocr_txt_menu)

        stage.pack(fill="both", expand=True)
        self.shot_prev.pack(fill="both", expand=True)
        for bind_escape in dismissers:
            bind_escape()
        self._refresh_windows()

    # ---------- 录音页 ----------
    def _page_audio(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["audio"] = p

        left = Card(p, t("card_record"), prominent=True)
        left.pack(side="left", fill="y")
        dev_row = tk.Frame(left.inner, bg=T.surface)
        dev_row.pack(fill="x", pady=(0, 6))
        tk.Label(dev_row, text=t("label_endpoint"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.cb_adev = ttk.Combobox(dev_row, values=[t("label_endpoint_auto")],
                                    state="readonly", width=22)
        self.cb_adev.current(0)
        self.cb_adev.pack(side="left", padx=6)
        # 上次选的录音端点（如「耳机」）记下来：多输出设备的人不必每次重选
        self.cb_adev.bind("<<ComboboxSelected>>", self._on_adev_pick)
        Button(dev_row, t("btn_refresh"), "ghost", self.refresh_endpoints, width=64,
               height=26).pack(side="left")

        auto_row = tk.Frame(left.inner, bg=T.surface)
        auto_row.pack(fill="x", pady=(0, 6))
        tk.Label(auto_row, text=t("label_auto_stop"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.cb_a_autostop = ttk.Combobox(auto_row, values=["0", "30", "60", "120", "300"],
                                          state="readonly", width=6)
        # 定时停止要记住上次的选择：设成 60 秒的人每次都要重选一遍
        self.cb_a_autostop.set(self._autostop_value("audio_autostop",
                                                    self.cb_a_autostop["values"]))
        self.cb_a_autostop.bind("<<ComboboxSelected>>",
                                lambda e: (self.st.__setitem__(
                                    "audio_autostop", self.cb_a_autostop.get()),
                                    self._save_soon()))
        self.cb_a_autostop.pack(side="left", padx=6)
        tk.Label(auto_row, text=tr("秒（0=不限）"), bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption)).pack(side="left", padx=4)

        S = T.scale
        gap = round(8 * S)
        mid = tk.Frame(left.inner, bg=T.surface)
        head = tk.Frame(mid, bg=T.surface)
        head.pack(fill="x", pady=(0, gap))
        record_size = round(76 * S)
        self.btn_rec = tk.Canvas(head, width=record_size, height=record_size, bg=T.surface,
                                 highlightthickness=0, cursor="hand2")
        self.btn_rec.pack(side="left", padx=(0, round(14 * S)))
        self.btn_rec.bind("<Button-1>", lambda e: self.toggle_audio())
        self.btn_rec.bind("<Enter>", lambda e: self._rec_hover(True))
        self.btn_rec.bind("<Leave>", lambda e: self._rec_hover(False))
        self._draw_rec_button(False)

        clock = tk.Frame(head, bg=T.surface)
        clock.pack(side="left", fill="x", expand=True)
        self.lb_atimer = tk.Label(clock, text="00:00", bg=T.surface, fg=T.text,
                                  font=(T.f_num, T.fs_display, "bold"), padx=0, pady=0)
        self.lb_atimer.pack(anchor="w")
        tk.Label(clock, text=t("label_click_record"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption), padx=0, pady=0).pack(anchor="w", pady=(3, 0))

        self.wave = tk.Canvas(mid, width=1, height=round(40 * S), bg=T.surface2,
                              highlightthickness=1, highlightbackground=T.border,
                              highlightcolor=T.border)
        self.wave.pack(fill="x", pady=(0, round(4 * S)))
        self._wave = [0.0] * 105
        self.wave.bind("<Configure>", lambda _event: self._draw_wave())
        meter_row = tk.Frame(mid, bg=T.surface)
        meter_row.pack(fill="x")
        self.lb_level = tk.Label(meter_row, text="0%", bg=T.surface, fg=T.dim,
                                 padx=0, pady=0, width=4, anchor="e", font=(T.f_num, T.fs_caption))
        self.lb_level.pack(side="right", padx=(gap, 0))
        self.meter = LevelMeter(meter_row, width=170, height=8, bg=T.surface)
        self.meter.pack(side="left", fill="x", expand=True)
        self.lb_adev = tk.Label(mid, text=t("label_standby"), bg=T.surface, fg=T.dim2,
                                font=(T.f_ui, T.fs_caption), justify="left", anchor="w",
                                padx=0, pady=0)
        self.lb_adev.pack(fill="x", pady=(round(5 * S), 0))

        def wrap_device_label(event):
            if event.width > 1 and int(self.lb_adev.cget("wraplength")) != event.width:
                self.lb_adev.configure(wraplength=event.width)

        mid.bind("<Configure>", wrap_device_label, add="+")

        # 固定底部操作，并让标题和筛选贴在录音列表上方。
        abtn = tk.Frame(left.inner, bg=T.surface)
        abtn.pack(side="bottom", fill="x", pady=(gap, 0))
        Button(abtn, t("btn_play_audio"), "ghost", self._open_selected_audio, width=70, height=28).pack(side="left")
        Button(abtn, t("btn_retranscribe"), "ghost", self._retranscribe_selected, width=88, height=28).pack(side="left", padx=6)
        mid.pack(fill="x", pady=(round(4 * S), 0))
        tk.Frame(left.inner, bg=T.border, height=max(1, round(S))).pack(
            fill="x", pady=(round(12 * S), gap))
        tk.Label(left.inner, text=t("label_recent_audio"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption, "bold"), padx=0, pady=0).pack(anchor="w")
        self.var_audio_q = tk.StringVar()
        q_entry = tk.Entry(left.inner, textvariable=self.var_audio_q, bg=T.surface2, fg=T.text,
                           insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                           highlightthickness=1, highlightbackground=T.border,
                           highlightcolor=T.accent)
        q_entry.pack(fill="x", pady=(round(4 * S), round(6 * S)), ipady=3)

        self.audio_list = tk.Listbox(left.inner, bg=T.surface2, fg=T.text, bd=0, relief="flat",
                                     highlightthickness=0, selectbackground=T.accent,
                                     selectforeground=T.on_accent, font=(T.f_ui, T.fs_label),
                                     height=1, activestyle="none")
        self.audio_list.bind("<Double-Button-1>", lambda e: self._open_selected_audio())
        # 与历史列表一致：选中一条按 Enter 也能打开（不用必须双击）
        self.audio_list.bind("<Return>", self._audio_open_key)
        # Delete 删选中那条（与右键同一套确认与派生物清理）：整理一批录音时不用每次右键
        self.audio_list.bind("<Delete>", self._audio_delete_key)
        # 点一条录音就把它的稿子调出来：以前只有「打开 txt」按钮跟着选中项，正文不跟
        self.audio_list.bind("<<ListboxSelect>>", self._on_audio_select, add="+")
        self.audio_list.bind("<Button-3>", self._audio_menu)
        self.var_audio_q.trace_add("write", lambda *_: self._load_audio_list())
        self.audio_list.pack(fill="both", expand=True)
        # 列表只显示最近 20 条：不写清楚的话，录到第 21 条起就以为「旧的丢了」
        self.lb_audio_hint = tk.Label(left.inner, text="", bg=T.surface, fg=T.dim2,
                                      font=(T.f_ui, T.fs_caption), anchor="w", cursor="hand2")
        self.lb_audio_hint.pack(fill="x", pady=(round(2 * S), 0))
        # 列表只显示最近 N 条时，点这一行再放 20 条出来（以前更早的录音根本点不到）
        self.lb_audio_hint.bind("<Button-1>", lambda e: self._audio_show_more())

        def fit_audio_list(_e=None):
            """按录音区和底部操作之外的高度预留 2–7 行。"""
            try:
                avail = left.inner.winfo_height()
                cur = int(self.audio_list.cget("height")) or 1
                per_row = max(12.0, self.audio_list.winfo_reqheight() / float(cur))
            except (tk.TclError, ValueError):
                return
            if avail <= 1:
                return

            def pad_y(w):
                try:
                    info = w.pack_info()
                except tk.TclError:
                    return 0
                outer = info.get("pady", 0)
                inner = 2 * int(info.get("ipady", 0))
                if isinstance(outer, (tuple, list)):
                    return inner + sum(map(int, outer))
                return inner + 2 * int(outer)

            used = 0
            for child in left.inner.winfo_children():
                if child is self.audio_list:
                    continue          # 列表自己吃掉剩下的高度
                used += child.winfo_reqheight() + pad_y(child)
            rows = max(2, min(7, int((avail - used) // per_row)))
            if rows != cur:
                self.audio_list.configure(height=rows)

        left.inner.bind("<Configure>", fit_audio_list, add="+")
        mid.bind("<Configure>", fit_audio_list, add="+")
        self.root.after(160, fit_audio_list)

        right = Card(p, t("card_transcript"), t("hint_transcript"))
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        # 底部先留出操作空间，再让稿件填满剩余区域。
        footer_gap = round(4 * S)
        row_gap = round(5 * S)
        foot2 = tk.Frame(right.inner, bg=T.surface)
        foot2.pack(side="bottom", fill="x", pady=(footer_gap, 0))
        # 与截图页一致：目录被删/换盘时先建回来再打开（以前直接报「路径不存在」）
        Button(foot2, t("btn_open_dir"), "ghost",
               lambda: self._open_out_dir(self.out_audio),
               width=118, height=32, icon=I_FOLDER).pack(side="right")
        Button(foot2, t("btn_export_csv"), "ghost", lambda: self._export_csv_from(self.txt_a),
               width=96, height=32).pack(side="right", padx=(0, 8))
        # 录音稿也常拿去对字幕：转写页有「导出 SRT」，录音页以前只能导出 CSV
        Button(foot2, t("btn_export_srt"), "ghost", lambda: self._export_srt_from(self.txt_a),
               width=96, height=32).pack(side="right", padx=(0, 8))

        opt = tk.Frame(right.inner, bg=T.surface)
        opt.pack(side="bottom", fill="x", pady=(row_gap, 0))
        # 这两个开关以前只是本次运行有效：界面上的开关和截图页那两个长得一样，
        # 行为却不同（重启就回到关）。改成和截图页一样落盘。
        self.sw_auto_copy = Switch(opt, bool(self.st.get("audio_copy_after", False)),
                                   bg=T.surface,
                                   command=lambda v: (self.st.__setitem__("audio_copy_after", v),
                                                      self._save_soon()))
        self.sw_auto_copy.pack(side="left", padx=(0, 6))
        tk.Label(opt, text=t("label_auto_copy_t"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.sw_auto_open = Switch(opt, bool(self.st.get("audio_open_after", False)),
                                   bg=T.surface,
                                   command=lambda v: (self.st.__setitem__("audio_open_after", v),
                                                      self._save_soon()))
        self.sw_auto_open.pack(side="left", padx=(14, 6))
        tk.Label(opt, text=t("label_auto_open"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")

        histrow = tk.Frame(right.inner, bg=T.surface)
        histrow.pack(side="bottom", fill="x", pady=(row_gap, 0))
        tk.Label(histrow, text=t("label_hist_txt"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.cb_hist_txt = ttk.Combobox(histrow, values=[], state="readonly", width=24)
        self.cb_hist_txt.pack(side="left", fill="x", expand=True, padx=(gap, 0))
        self.cb_hist_txt.bind("<<ComboboxSelected>>", lambda e: self._load_hist_txt())
        # 下拉只列最近 15 份：多了要说一句，否则会以为更早的稿子没了
        self.lb_hist_txt_count = tk.Label(histrow, text="", bg=T.surface, fg=T.dim2,
                                          font=(T.f_ui, T.fs_caption))
        self.lb_hist_txt_count.pack(side="right", padx=(6, 0))

        # 紧跟稿件的操作：复制、另存和打开当前 TXT。
        foot = tk.Frame(right.inner, bg=T.surface)
        foot.pack(side="bottom", fill="x", pady=(row_gap, 0))
        Button(foot, t("btn_copy_all"), "secondary", self.copy_transcript, width=110,
               icon=I_COPY, height=32).pack(side="right")
        Button(foot, t("btn_open_txt"), "ghost", self._open_audio_txt, width=96,
               height=32).pack(side="right", padx=(0, 8))
        Button(foot, t("btn_save_as"), "ghost", lambda: self._save_as(self.txt_a),
               width=90, height=32).pack(side="right", padx=(0, 8))

        prow = tk.Frame(right.inner, bg=T.surface)
        prow.pack(side="bottom", fill="x", pady=(0, footer_gap))
        tk.Label(prow, text=t("label_progress"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.prog_a = Progress(prow, width=240)
        self.prog_a.pack(side="left", padx=8)
        self.lb_prog_a = tk.Label(prow, text="", bg=T.surface, fg=T.dim, font=(T.f_num, 8))
        self.lb_prog_a.pack(side="left")

        wrap = tk.Frame(right.inner, bg=T.surface)
        wrap.pack(fill="both", expand=True)
        self.txt_a = tk.Text(wrap, bg=T.surface2, fg=T.text, bd=0, relief="flat", height=1,
                             insertbackground=T.text, font=(T.f_ui, T.fs_body),
                             padx=round(8 * S), pady=round(9 * S),
                             spacing3=round(2 * S), wrap="word")
        ThinScroll(wrap, self.txt_a).pack(side="right", fill="y", padx=(6, 0))
        self.txt_a.pack(side="left", fill="both", expand=True)
        self.txt_a.configure(state="disabled")
        self._placeholder(self.txt_a, t("ph_audio"))
        self._audio_txt_path = None
        # 录音页的稿件同样带 `[起-止]`：右键给一档「不带时间轴」的复制，
        # 免得为了贴 bug 单还要切到转写页
        self.txt_a.bind("<Button-3>", self._audio_txt_menu)
        # 录音稿只读、又只占右栏：双击放到全文窗口里读
        self.txt_a.bind("<Double-Button-1>", self._enlarge_audio_txt)

    def _txt_candidates(self, media):
        """这份媒体的转写稿可能在哪：先看「转写输出目录」，再看媒体同目录。

        设置了自定义转写目录后，稿子落在那个目录里；以前「已转写」标记、
        「打开 txt」、「历史转写」下拉都只看媒体同目录，等于全都找不到。
        """
        if not media:
            return []
        base = os.path.splitext(os.path.basename(media))[0]
        out = []
        out_dir = (self.st.get("txt_out_dir") or "").strip()
        if out_dir and os.path.isdir(out_dir):
            out.append(os.path.join(out_dir, base + ".txt"))
        local = os.path.splitext(media)[0] + ".txt"
        if local not in out:
            out.append(local)
        return out

    def _refresh_audio_if_changed(self):
        """录音目录变了才重扫列表：外部拷进来的录音能直接看到。"""
        stamp = self._dir_stamp(self.out_audio)
        if stamp is not None and stamp == getattr(self, "_audio_dir_stamp", None):
            return
        self._load_audio_list()

    @staticmethod
    def _recent_entries(folder, exts):
        """目录里按修改时间倒序的文件：[(mtime, 文件名, 路径)]。

        用 scandir + entry.stat：Windows 下 listdir 之后逐个 getmtime 要另开句柄，
        2000 份转写稿实测 105ms → 8ms。这个列表在搜索框每敲一个字时都会重扫。
        """
        wanted = tuple(e.lower() for e in exts)
        found = []
        try:
            with os.scandir(folder or ".") as it:
                for entry in it:
                    if not entry.name.lower().endswith(wanted):
                        continue
                    try:
                        if not entry.is_file():
                            continue
                        found.append((entry.stat().st_mtime, entry.name, entry.path))
                    except OSError:
                        continue
        except OSError:
            return []
        found.sort(reverse=True)
        return found

    def _load_audio_list(self):
        self._warn_out_dir_gone(self.out_audio, "audio")
        files = self._recent_entries(self.out_audio, (".wav",))
        q = ""
        try:
            q = (self.var_audio_q.get() or "").strip().lower()
        except Exception:
            pass
        total = len(files)
        if q:
            files = [f for f in files if q in f[1].lower()]
        matched = len(files)
        self._audio_dir_stamp = self._dir_stamp(self.out_audio)
        limit = max(20, int(getattr(self, "_audio_limit", 20) or 20))
        files = files[:limit]
        self._set_audio_hint(q, matched, total, len(files), limit)
        # 搜索框每敲一个字都会重载列表：先记住选中的是哪条，
        # 重载后尽量把选择放回去，别让右边正在看的那份稿子与高亮行对不上
        selected = ""
        try:
            sel = self.audio_list.curselection()
            previous = getattr(self, "_audio_paths", []) or []
            if sel and 0 <= sel[0] < len(previous):
                selected = previous[sel[0]]
        except tk.TclError:
            selected = ""
        self._audio_paths = [p for _, _, p in files]
        self.audio_list.delete(0, "end")
        for _, fn, p in files:
            label = fn
            try:
                import wave as _wave
                with _wave.open(p) as w:
                    label = fn + (t("msg_audio_list_len")
                                  % (w.getnframes() / (w.getframerate() or 1)))
            except Exception:
                pass
            # 空 txt（写到一半/失败留下的 0 字节文件）不算已转写：批量转写也按「非空」判断，
            # 列表若打上 ✓ 会让人以为有稿，点开却是空的
            if any(os.path.isfile(c) and os.path.getsize(c) > 0
                   for c in self._txt_candidates(p)):
                label += "  " + t("msg_audio_transcribed_badge")
            self.audio_list.insert("end", label)
        if files:
            index = 0
            if selected:
                try:
                    key = os.path.normcase(os.path.abspath(selected))
                except Exception:
                    key = selected
                for i, (_, _, path) in enumerate(files):
                    if os.path.normcase(os.path.abspath(path)) == key:
                        index = i
                        break
            self.audio_list.selection_set(index)
        self._load_hist_txt_list()

    def _set_audio_hint(self, query, matched, total, shown, limit=20):
        """列表下面的计数行：显示了几条、一共几条、还有多少可以放出来。"""
        label = getattr(self, "lb_audio_hint", None)
        if label is None:
            return
        remaining = matched - shown
        if not total:
            text = ""
        elif query:
            text = t("msg_audio_filtered") % (matched, total)
            if remaining > 0:
                text += " · " + (t("msg_audio_more") % min(20, remaining))
        elif remaining > 0:
            text = (t("msg_audio_recent_only") % (shown, total)
                    + " · " + t("msg_audio_more") % min(20, remaining))
        else:
            text = t("msg_audio_recent_only") % (shown, total) if shown < total else ""
        try:
            label.configure(text=text)
        except Exception:
            pass

    def _audio_show_more(self):
        """点计数行：再多显示 20 条；搜索时也按当前筛选继续放。"""
        self._audio_limit = int(getattr(self, "_audio_limit", 20) or 20) + 20
        self._load_audio_list()

    def _load_hist_txt_list(self):
        try:
            files = []
            seen = set()
            dirs = [self.out_audio]
            out_dir = (self.st.get("txt_out_dir") or "").strip()
            if out_dir and os.path.isdir(out_dir) and os.path.abspath(out_dir) != os.path.abspath(self.out_audio):
                dirs.append(out_dir)
            for folder in dirs:
                for mtime, fn, p in self._recent_entries(folder, (".txt",)):
                    key = os.path.normcase(os.path.abspath(p))
                    if key in seen:
                        continue
                    seen.add(key)
                    files.append((mtime, fn, p))
            files.sort(reverse=True)
            self._hist_txt_paths = [p for _, _, p in files[:15]]
            self.cb_hist_txt["values"] = [fn for _, fn, _ in files[:15]]
            label = getattr(self, "lb_hist_txt_count", None)
            if label is not None:
                label.configure(text=(t("msg_hist_txt_limited") % (15, len(files)))
                                if len(files) > 15 else "")
            if files:
                names = [fn for _, fn, _ in files[:15]]
                # 重载不该把用户从下拉里挑过的稿子换掉（默认才回到最新一份）
                if (self.cb_hist_txt.get() or "").strip() not in names:
                    self.cb_hist_txt.set(names[0])
        except Exception:
            pass

    def _show_audio_txt(self, path):
        """把某份 txt 放进录音页正文；失败给出来源说明。"""
        try:
            content = read_text(path)
        except Exception as e:
            self.toast.show(tr("加载失败：%s") % e, "err")
            return False
        self.txt_a.configure(state="normal")
        self.txt_a.delete("1.0", "end")
        self.txt_a._ph = False
        self.txt_a.insert("end", content)
        self.txt_a.configure(state="disabled", fg=T.text)
        self._audio_txt_path = path
        return True

    def _load_hist_txt(self):
        paths = getattr(self, "_hist_txt_paths", [])
        idx = self.cb_hist_txt.current()
        if idx < 0 or idx >= len(paths):
            return
        self._show_audio_txt(paths[idx])

    def _on_audio_select(self, _event=None):
        """列表里换一条录音：有稿子就顺手调出来（手改过正文时不自动覆盖）。"""
        sel = self.audio_list.curselection()
        paths = getattr(self, "_audio_paths", []) or []
        if not sel or sel[0] >= len(paths):
            return
        media = paths[sel[0]]
        txt = next((c for c in self._txt_candidates(media) if os.path.isfile(c)), "")
        if not txt or txt == getattr(self, "_audio_txt_path", None):
            return
        try:
            if self.txt_a.edit_modified() and not self._save_transcript_before_discard():
                return          # 手改过：先按现有规则保存/放弃，别悄悄盖掉
        except Exception:
            pass
        if not self._show_audio_txt(txt):
            return
        values = list(self.cb_hist_txt["values"])
        name = os.path.basename(txt)
        if name in values:
            self.cb_hist_txt.set(name)

    def _open_audio_txt(self):
        """打开当前选中录音的转写稿。

        以前直接用 `_audio_txt_path`（最近一次转写落下的那份）：在列表里点中另一条录音
        再点这个按钮，打开的还是上一条的稿子——看起来「打开了错误的文件」。
        """
        sel = self.audio_list.curselection()
        media = ""
        if sel and getattr(self, "_audio_paths", []):
            index = sel[0]
            if 0 <= index < len(self._audio_paths):
                media = self._audio_paths[index]
        path = ""
        if media:
            path = next((c for c in self._txt_candidates(media) if os.path.isfile(c)), "")
            if not path:
                self.toast.show(t("msg_audio_txt_missing") % shorten(
                    os.path.basename(media), 40), "warn")
                return
        else:
            path = self._audio_txt_path
        if path and os.path.isfile(path):
            self._open_any(path)
        else:
            self.toast.show(tr("还没有转写结果 txt"), "warn")

    def _open_selected_audio(self):
        sel = self.audio_list.curselection()
        if not sel or not getattr(self, "_audio_paths", []):
            return
        self._open_any(self._audio_paths[sel[0]])

    def _audio_open_key(self, _event=None):
        """录音列表里按 Enter：打开选中那条录音（与双击一致）。"""
        self._open_selected_audio()
        return "break"

    def _audio_menu_items(self, path):
        """右键菜单项（抽出来方便测试，不用真的弹菜单）。"""
        return [
            (t("btn_open_file"), lambda: self._open_any(path)),
            (t("btn_open_dir"), lambda: self._open_any(path, reveal=True)),
            (t("btn_copy_path"), lambda: self._copy_audio_path(path)),
            (t("btn_retranscribe"), self._retranscribe_selected),
            (None, None),
            (t("btn_del_file"), lambda: self._del_audio(path)),
        ]

    def _copy_audio_path(self, path):
        ok = copy_text(path)
        self.toast.show(t("已复制路径") if ok else t("msg_copy_failed"), "ok" if ok else "err")

    def _audio_menu(self, e):
        """右键：先选中指针下的那一行，再按它出菜单。

        以前用的是**当前选中行**：右键第 3 行、而第 1 行还选着时，菜单里
        「删除/重新转写」作用在第 1 行上——删错录音。
        """
        paths = getattr(self, "_audio_paths", []) or []
        index = self.audio_list.nearest(e.y)
        if index < 0 or index >= len(paths):
            return
        self.audio_list.selection_clear(0, "end")
        self.audio_list.selection_set(index)
        self.audio_list.activate(index)
        path = paths[index]
        menu = tk.Menu(self.root, tearoff=0)
        for label, cmd in self._audio_menu_items(path):
            if label is None:
                menu.add_separator()
            else:
                menu.add_command(label=label, command=cmd)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _recording_in_progress(self, path):
        """这段还在录吗？WAV 头还在被追写：转写只会读到半截，删除会被系统拒绝。"""
        cap = getattr(self, "cap", None)
        cap_path = getattr(self, "cap_path", None)
        if not cap or not cap_path or not getattr(cap, "capturing", False):
            return False
        try:
            return (os.path.normcase(os.path.abspath(path))
                    == os.path.normcase(os.path.abspath(cap_path)))
        except Exception:
            return False

    def _del_audio(self, path):
        """删除录音：先确认，再把同名派生物（转写 txt、切段 wav）一起清掉。

        转写稿可能落在「转写输出目录」里（自定义目录），按 `_txt_candidates` 找全，
        否则默认布局会删、自定义布局却留着——同一个按钮两种结果。
        具体删除走 `_delete_media_files()`：与截图、录屏、历史页同一份实现。
        """
        if self._recording_in_progress(path):
            self.toast.show(t("msg_audio_recording_busy"), "warn")
            return
        self._delete_media_files(path, on_done=self._load_audio_list)

    def _audio_delete_key(self, _event=None):
        """录音列表里按 Delete：删除选中那条（确认与派生物清理都复用 `_del_audio`）。"""
        sel = self.audio_list.curselection()
        paths = getattr(self, "_audio_paths", []) or []
        if not sel or sel[0] >= len(paths):
            self.toast.show(tr("先选一条录音"), "warn")
            return "break"
        self._del_audio(paths[sel[0]])
        return "break"

    def _retranscribe_selected(self):
        sel = self.audio_list.curselection()
        if not sel or not getattr(self, "_audio_paths", []):
            self.toast.show(tr("先选一条录音"), "warn")
            return
        path = self._audio_paths[sel[0]]
        if self._recording_in_progress(path):
            self.toast.show(t("msg_audio_recording_busy"), "warn")
            return
        # 与转写页共用「正在转写」标记：连点两次、或转写页正在跑时再点
        # 「重新转写」，两路线程会把各自的结果交错写进同一个正文框
        if not self._claim_transcribe():
            return
        self.status(tr("重新转写中…"))
        self._audio_txt_path = None
        self.txt_a.configure(state="normal")
        self.txt_a.delete("1.0", "end")
        self.txt_a.configure(state="disabled")
        try:
            threading.Thread(target=self._retranscribe_job, args=(path,), daemon=True).start()
        except Exception:
            self._trans_busy = False
            raise

    def _retranscribe_job(self, path):
        try:
            # 用共享的取消事件：转写页的「停止」也能停掉重新转写
            self._transcribe(path, "log_a")
        finally:
            self._trans_busy = False
            # 状态行被改写成「重新转写中…」：跑完要归位
            self.q.put(("status", t("msg_ready")))

    def _rec_hover(self, v):
        self._rec_hovered = v
        self._draw_rec_button(bool(self.cap and self.cap.capturing))

    def _draw_wave(self):
        canvas = self.wave
        w, h = canvas.winfo_width(), canvas.winfo_height()
        pad = max(2, round(5 * T.scale))
        canvas.delete("all")
        if w <= 2 * pad or h <= 2 * pad:
            return
        data = self._wave[-105:]
        center = h / 2
        step = (w - 2 * pad) / max(1, len(data) - 1)
        canvas.create_line(pad, center, w - pad, center, fill=T.border)
        for i, value in enumerate(data):
            if value <= 0:
                continue
            x = pad + i * step
            amplitude = min(center - pad, max(1.0, value * 3.2 * h))
            canvas.create_line(x, center - amplitude, x, center + amplitude, fill=T.accent)

    def _draw_rec_button(self, recording):
        cv = self.btn_rec
        cv.delete("all")
        side = cv.winfo_reqwidth()
        center = side / 2
        inset = max(1, round(2 * T.scale))
        radius = round(side * 0.18)
        hov = getattr(self, "_rec_hovered", False)
        base = T.surface3 if hov else T.surface2
        cv.create_oval(inset, inset, side - inset, side - inset,
                       fill=base, outline=T.red if recording else T.border)
        bounds = (center - radius, center - radius, center + radius, center + radius)
        if recording:
            round_rect(cv, *bounds, round(5 * T.scale), fill=T.red, outline="")
        else:
            cv.create_oval(*bounds, fill=T.red, outline="")

    # ---------- 录屏页 ----------
    def _page_screen(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["screen"] = p
        # 短屏（768 高的笔记本、CI 的 1024×768）上六行参数卡 + 录制卡 + 日志卡
        # 比内容区高，pack 只能往里挤：先被牺牲的就是参数卡最后一行——
        # 「窗口」标签和「选窗口则优先录窗口…」提示被压到 10px（请求 22/20px）。
        # 放进滚动区：装得下时把内容拉到视口高度（日志照样 expand），装不下就滚动，
        # 控件永远保持请求高度。语言包页是同一个做法。
        sc = ScrollArea(p, bg=T.bg, fill_viewport=True)
        sc.pack(fill="both", expand=True)
        self.sc_screen = sc
        p = sc.inner

        c1 = Card(p, t("card_rec_params"))
        c1.pack(fill="x")
        row = tk.Frame(c1.inner, bg=T.surface)
        row.pack(fill="x")
        tk.Label(row, text=t("label_capture_area"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self._res_opts = self._res_options()
        crs = self.st.get("custom_res_list", [])
        cr = self.st.get("custom_res", "")
        if cr and cr not in crs:
            crs.append(cr)
        for cr in crs:
            if cr and cr not in [lb for lb, _ in self._res_opts]:
                m = re.match(r"(\d{2,5})x(\d{2,5})", cr)
                if m:
                    self._res_opts.append((cr, (int(m.group(1)), int(m.group(2)), 0, 0)))
        self.cb_res = ttk.Combobox(row, values=[lb for lb, _ in self._res_opts] + [t("label_custom")],
                                   state="readonly", width=20)
        self._set_res(self.st.get("video_w"), self.st.get("video_h"),
                      self.st.get("video_res"))
        self.cb_res.pack(side="left", padx=(8, 18))
        self.cb_res.bind("<<ComboboxSelected>>", lambda e: self._pick_custom_res())
        tk.Label(row, text=t("label_fps"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_fps = ttk.Combobox(row, values=["15", "24", "25", "30", "60"], state="readonly", width=6)
        self.cb_fps.set(str(self.st["fps"]))
        self.cb_fps.pack(side="left", padx=(8, 18))
        # 这两项以前只在「设置→保存设置」时才写回：在录屏页改了帧率/质量，
        # 关窗或切主题重建界面又回到旧值
        self.cb_fps.bind("<<ComboboxSelected>>",
                         lambda e: (self.st.__setitem__("fps", int(self.cb_fps.get())),
                                    self._save_soon()))
        # 和设置页那个开关是同一项设置：两边同步并即时落盘
        self.sw_va = Switch(row, self.st.get("video_audio", True),
                            command=self._set_video_audio, bg=T.surface)
        self.sw_va.pack(side="left")
        tk.Label(row, text=t("label_capture_audio"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left", padx=(8, 0))
        self.sw_hl = Switch(row, self.st.get("click_highlight", False),
                            command=lambda v: (self.st.__setitem__("click_highlight", v),
                                               self._save_soon()), bg=T.surface)
        self.sw_hl.pack(side="left", padx=(16, 6))
        tk.Label(row, text=t("label_click_hl"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        # 第二行：高亮时长/颜色 + 输出选项。和上一行挤在一起时请求宽度
        # 1024px（卡片只有 734px），颜色下拉和两个输出开关会被推出卡片
        rowB = tk.Frame(c1.inner, bg=T.surface)
        rowB.pack(fill="x", pady=(8, 0))
        tk.Label(rowB, text=t("label_hl_dur"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_hl_dur = ttk.Combobox(rowB, values=["0.3", "0.5", "1.0"], state="readonly", width=5)
        self.cb_hl_dur.set(self.st.get("click_hl_duration", "0.5"))
        self.cb_hl_dur.pack(side="left", padx=6)
        self.cb_hl_dur.bind("<<ComboboxSelected>>",
                            lambda e: (self.st.__setitem__("click_hl_duration",
                                                           self.cb_hl_dur.get()),
                                       self._save_soon()))
        tk.Label(rowB, text=t("label_sec"), bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption)).pack(side="left")
        tk.Label(rowB, text=t("label_hl_color"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left", padx=(16, 0))
        self.cb_hl_color = ttk.Combobox(rowB, values=color_labels(), state="readonly", width=7)
        self.cb_hl_color.set(color_label(self.st.get("click_hl_color", "red")))
        self.cb_hl_color.pack(side="left", padx=6)
        self.cb_hl_color.bind("<<ComboboxSelected>>",
                              lambda e: (self.st.__setitem__(
                                  "click_hl_color", color_value(self.cb_hl_color.get())),
                                  self._save_soon()))
        self.sw_open_dir = Switch(rowB, self.st.get("video_open_dir", False),
                                  command=lambda v: (self.st.__setitem__("video_open_dir", v),
                                                     self._save_soon()), bg=T.surface)
        self.sw_open_dir.pack(side="left", padx=(20, 6))
        tk.Label(rowB, text=t("label_open_dir"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.sw_copy_path = Switch(rowB, self.st.get("video_copy_path", False),
                                   command=lambda v: (self.st.__setitem__("video_copy_path", v),
                                                      self._save_soon()), bg=T.surface)
        self.sw_copy_path.pack(side="left", padx=(14, 6))
        tk.Label(rowB, text=t("label_copy_path"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")

        encrow = tk.Frame(c1.inner, bg=T.surface)
        encrow.pack(fill="x", pady=(8, 0))
        tk.Label(encrow, text=t("label_encoder"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.lb_enc = tk.Label(encrow, text=t("label_detecting"), bg=T.surface, fg=T.dim2,
                               font=(T.f_ui, T.fs_label))
        self.lb_enc.pack(side="left", padx=8)

        qrow = tk.Frame(c1.inner, bg=T.surface)
        qrow.pack(fill="x", pady=(8, 0))
        tk.Label(qrow, text=t("label_quality"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_quality = ttk.Combobox(qrow, values=quality_labels(), state="readonly", width=9)
        self.cb_quality.set(quality_label(self.st.get("video_quality", "medium")))
        self.cb_quality.pack(side="left", padx=8)
        self.cb_quality.bind(
            "<<ComboboxSelected>>",
            lambda e: (self.st.__setitem__("video_quality",
                                           quality_value(self.cb_quality.get())),
                       self._save_soon()))
        tk.Label(qrow, text=t("label_quality_hint"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        wrow = tk.Frame(c1.inner, bg=T.surface)
        wrow.pack(fill="x", pady=(8, 0))
        tk.Label(wrow, text=t("label_window"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_win_vid = ttk.Combobox(wrow, values=[], state="readonly", width=30)
        self.cb_win_vid.pack(side="left", padx=8)
        Button(wrow, t("btn_refresh"), "ghost", self._refresh_win_vid, width=64, height=28).pack(side="left", padx=8)
        tk.Label(wrow, text=tr("选窗口则优先录窗口，不选则按上方区域"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        c2 = Card(p, t("card_record"), prominent=True)
        c2.pack(fill="x", pady=10)
        row2 = tk.Frame(c2.inner, bg=T.surface)
        row2.pack(fill="x")
        row2.grid_columnconfigure(1, weight=1)
        gap = int(round(16 * T.scale))
        self.btn_vid = Button(row2, t("btn_vid_start"), "primary", self.toggle_video,
                              width=130, icon=I_PLAY)
        self.btn_vid.grid(row=0, column=0, sticky="nw", padx=(0, gap))

        readout = tk.Frame(row2, bg=T.surface)
        readout.grid(row=0, column=1, sticky="new", padx=(0, gap))
        self.lb_vtimer = tk.Label(readout, text="00:00", bg=T.surface, fg=T.text,
                                  font=(T.f_num, T.fs_heading, "bold"), bd=0, padx=0, pady=0)
        self.lb_vtimer.pack(anchor="w")
        self.lb_vpath = tk.Label(readout, text=tr("待机"), bg=T.surface, fg=T.dim,
                                 font=(T.f_ui, T.fs_caption), justify="left", anchor="w",
                                 bd=0, padx=0, pady=0)
        self.lb_vpath.pack(fill="x")

        def fit_status(event):
            # 文件名只占中间的弹性列，换行时不移动开始/停止和定时设置。
            if event.width > 1 and int(self.lb_vpath.cget("wraplength")) != event.width:
                self.lb_vpath.configure(wraplength=event.width)
            # Canvas 内的卡片已定高；状态折行后按新的内容高度重排。
            c2.after_idle(c2._sync_inner)

        readout.bind("<Configure>", fit_status)
        auto = tk.Frame(row2, bg=T.surface)
        auto.grid(row=0, column=2, sticky="ne")
        auto_labels = tk.Frame(auto, bg=T.surface)
        auto_labels.pack(side="left", padx=(0, int(round(8 * T.scale))))
        tk.Label(auto_labels, text=t("label_auto_stop"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label), bd=0, padx=0, pady=0, anchor="w").pack(fill="x")
        tk.Label(auto_labels, text=tr("秒（0=不限）"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption), bd=0, padx=0, pady=0, anchor="w").pack(fill="x")
        self.cb_autostop = ttk.Combobox(auto, values=["0", "10", "30", "60", "120", "300"],
                                        state="readonly", width=5)
        self.cb_autostop.set(self._autostop_value("video_autostop", self.cb_autostop["values"]))
        self.cb_autostop.bind("<<ComboboxSelected>>",
                              lambda e: (self.st.__setitem__("video_autostop",
                                                             self.cb_autostop.get()),
                                         self._save_soon()))
        self.cb_autostop.pack(side="left")
        # 录完的录像以前只能去文件夹里找；给一个「最近录像」入口，删也在这里删
        recent = Button(row2, t("btn_recent_video") + " ▾", "ghost", self._recent_video_menu,
                        width=104, height=30)
        recent.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.btn_recent_video = recent

        c3 = Card(p, t("card_log"))
        c3.pack(fill="both", expand=True)
        self.txt_v = tk.Text(c3.inner, bg=T.surface2, fg=T.dim, bd=0, relief="flat",
                             font=(T.f_num, T.fs_caption), padx=12, pady=10, wrap="word", height=1)
        self.txt_v.pack(fill="both", expand=True)
        self.txt_v.configure(state="disabled")
        self._placeholder(self.txt_v, t("ph_screen_log"))
        self._refresh_win_vid()

    def _latest_recording(self):
        """录像目录里最新的一段（按修改时间），没有就返回空串。

        只跳过点击高亮副本（`_hl`）：合流后的 `_av.mp4` 才是默认设置下真正留下的
        成片（无声音时才会保留原文件），以前连它一起跳过，「最近录像」在有声录像
        上永远显示「还没有录像」。
        """
        folder = getattr(self, "out_screen", "") or ""
        newest, newest_mtime = "", -1.0
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    if not entry.name.lower().endswith((".mp4", ".mov", ".mkv", ".avi", ".wmv")):
                        continue
                    stem = os.path.splitext(entry.name)[0].lower()
                    if stem.endswith("_hl"):
                        continue
                    try:
                        mtime = entry.stat().st_mtime
                    except OSError:
                        continue
                    if mtime > newest_mtime:
                        newest, newest_mtime = entry.path, mtime
        except OSError:
            pass
        return newest

    def _recent_video_menu_items(self, path):
        """录屏页「最近录像」菜单项（抽出来方便测试，不用真的弹菜单）。"""
        if not path:
            return [(t("msg_no_recording"), None)]
        return [
            ("%s  %s" % (t("btn_open_file"), shorten(os.path.basename(path), 40)),
             lambda: self._open_any(path)),
            (t("btn_open_dir"), lambda: self._open_any(os.path.dirname(path))),
            (t("btn_copy_path"), lambda: self._copy_recent_video_path(path)),
            (None, None),
            (t("btn_delete_file"),
             lambda: self._delete_media_files(path, on_done=self._refresh_recent_video_hint)),
        ]

    def _copy_with_toast(self, text):
        """复制一段文字并统一给一句提示（成功「已复制路径」/失败「复制失败」）。

        静默复制看不出成没成，剪贴板被占用时也不说——画廊的「复制路径」以前就是这样。
        """
        ok = bool(copy_text(text))
        self.toast.show(t("msg_path_copied") if ok else t("msg_copy_failed"),
                        "ok" if ok else "err")
        return ok

    def _copy_recent_video_path(self, path):
        """复制最近录像的完整路径：写 bug 单/发给别人时要贴的就是它。"""
        self._copy_with_toast(path)

    def _recent_video_menu(self):
        self._warn_out_dir_gone(getattr(self, "out_screen", "") or "", "screen")
        path = self._latest_recording()
        menu = tk.Menu(self.root, tearoff=0)
        for label, cmd in self._recent_video_menu_items(path):
            if label is None:
                menu.add_separator()
            elif cmd is None:
                menu.add_command(label=label, state="disabled")
            else:
                menu.add_command(label=label, command=cmd)
        try:
            button = getattr(self, "btn_recent_video", None)
            if button is not None:
                menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def _refresh_recent_video_hint(self):
        button = getattr(self, "btn_recent_video", None)
        if button is None:
            return
        try:
            button.set_text(t("btn_recent_video") + " ▾")
        except Exception:
            pass

    # ---------- 转写页 ----------
    def _page_text(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["text"] = p

        c1 = Card(p, t("card_pick_media"), t("hint_pick_media"), prominent=True)
        c1.pack(fill="x")

        row = tk.Frame(c1.inner, bg=T.surface)
        row.pack(fill="x")
        holder = tk.Frame(row, bg=T.surface2, highlightbackground=T.border,
                          highlightcolor=T.accent, highlightthickness=1)
        holder.pack(side="left", fill="x", expand=True)
        self.var_path = tk.StringVar()
        self.entry_path = tk.Entry(holder, textvariable=self.var_path, bg=T.surface2,
                                   fg=T.dim2, insertbackground=T.text, relief="flat",
                                   bd=0, font=(T.f_ui, T.fs_label), highlightthickness=0)
        self.entry_path.pack(fill="x", padx=10, pady=7)
        self._ph_path = t("ph_media_path")
        self.var_path.set(self._ph_path)
        self.entry_path.bind("<FocusIn>", self._path_focus_in)
        self.entry_path.bind("<FocusOut>", self._path_focus_out)
        self.entry_path.bind("<Return>", lambda e: self.run_pasted())
        self.entry_path.bind("<Control-v>", lambda e: (self._paste_path(), "break")[1])

        Button(row, t("btn_transcribe"), "primary", self.run_pasted, width=98, icon=I_PLAY).pack(side="left", padx=(8, 0))
        Button(row, t("btn_browse"), "ghost", self.pick_file, width=84).pack(side="left", padx=(8, 0))

        # 常用操作突出在路径输入行；批量/续跑/停止与语种选择移到次级工具行，
        # 给路径更多宽度，也让“开始转写”成为明确的主操作。
        actions = tk.Frame(c1.inner, bg=T.surface)
        action_group = tk.Frame(actions, bg=T.surface)
        action_group.pack(side="left")
        Button(action_group, t("btn_batch_transcribe"), "ghost", self._batch_transcribe,
               width=84, height=28).pack(side="left", padx=(0, 6))
        self.btn_resume = Button(action_group, t("btn_resume_batch"), "ghost",
                                 self._resume_batch, width=84, height=28)
        self.btn_resume.pack(side="left", padx=(0, 6))
        self._sync_batch_resume_button()
        Button(action_group, t("btn_stop_transcribe"), "ghost", self.stop_transcribe,
               width=76, height=28).pack(side="left")

        self.lb_hint = tk.Label(c1.inner, text=t("hint_media_path"),
                                bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption))
        self.lb_hint.pack(anchor="w", pady=(6, 0))
        self.lb_file = tk.Label(c1.inner, text="", bg=T.surface, fg=T.dim,
                                font=(T.f_ui, T.fs_caption))
        self.lb_file.pack(anchor="w", pady=(4, 0))
        actions.pack(fill="x", pady=(8, 0))

        langrow = tk.Frame(actions, bg=T.surface)
        langrow.pack(side="right")
        tk.Label(langrow, text=t("label_lang"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.cb_tlang = ttk.Combobox(langrow, values=["en", "zh", "auto"], state="readonly", width=8)
        self.cb_tlang.set(self.st["lang"])
        self.cb_tlang.pack(side="left", padx=6)
        # 与设置页的「语言」是同一项：在转写页改了也要写回并即时落盘，
        # 否则改主题/切语言重建界面、或重启后又变回旧值
        self.cb_tlang.bind("<<ComboboxSelected>>", self._on_tlang_pick)
        tk.Label(langrow, text=t("label_lang_override"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=(2, 0))
        p.bind("<Control-v>", lambda e: (self._paste_path(), "break")[1])

        c2 = Card(p, t("card_result"), padding=12, header_gap=8, prominent=True)
        c2.pack(fill="both", expand=True, pady=10)
        # 进度贴着结果标题显示，保留与下方稿件的视觉分隔。
        prow = tk.Frame(c2.header, bg=T.surface)
        prow.pack(side="right", padx=(round(12 * T.scale), 0))
        gap = round(8 * T.scale)
        # 先固定条体的右边缘，读数变长时只向左占空间。
        self.prog_t = Progress(prow, width=132, height=8)
        self.prog_t.pack(side="right")
        self.lb_prog_t = tk.Label(prow, text="", bg=T.surface, fg=T.text,
                                  font=(T.f_num, T.fs_label), bd=0, padx=2, pady=0)
        self.lb_prog_t.pack(side="right", padx=(gap, gap))
        tk.Label(prow, text=t("label_progress"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption), bd=0, padx=0, pady=0).pack(side="right")
        # 先分配操作行和保存提示，正文占据结果卡的其余高度。
        foot = tk.Frame(c2.inner, bg=T.surface)
        foot.pack(side="bottom", fill="x", pady=(6, 0))
        s = T.scale
        action_gap = round(6 * s)
        Button(foot, t("btn_play"), "secondary", self._play_media,
               width=84, height=32, icon=I_PLAY).pack(side="left", padx=(0, action_gap))
        Button(foot, t("btn_copy_all"), "ghost", lambda: self._copy_widget(self.txt_t),
               width=110, height=32, icon=I_COPY).pack(side="left")

        delivery = tk.Frame(foot, bg=T.surface)
        delivery.pack(side="right")
        Button(delivery, t("btn_save_as"), "ghost", lambda: self._save_as(self.txt_t),
               width=136, height=32).pack(side="left", padx=(0, action_gap))
        Button(delivery, t("btn_export_srt"), "ghost", self._export_srt,
               width=108, height=32).pack(side="left", padx=(0, action_gap))
        Button(delivery, t("btn_export_csv"), "ghost", self._export_csv,
               width=108, height=32).pack(side="left", padx=(0, action_gap))

        def show_more():
            try:
                menu.tk_popup(more.winfo_rootx(), more.winfo_rooty() + more.winfo_height())
            finally:
                menu.grab_release()

        more = Button(delivery, t("btn_more") + " ▾", "ghost", show_more, width=80, height=32)
        more.pack(side="left")
        menu = tk.Menu(more, tearoff=0)
        # 写 bug 单时多数只要台词：给一条去掉 `[起-止]` 前缀的复制
        menu.add_command(label=t("btn_copy_plain"), command=self._copy_plain_transcript)
        menu.add_command(label=t("btn_open_txt"),
                         command=lambda: self._open_last_txt(use_transcript_target=True))
        menu.add_command(label=t("btn_open_txt_dir"), command=self._open_txt_dir)
        menu.add_separator()
        if not self.is_lite:
            menu.add_command(label=t("btn_match_lang"), command=self._match_transcript_to_lang)
            menu.add_command(label=t("btn_export_match"), command=self._export_match_csv)
        menu.add_command(label=t("btn_export_update"), command=self._export_lang_update_csv)
        menu.add_separator()
        # 复测同一句台词时，手上有「上一版转写」或「策划给的稿」，直接看词级差异
        menu.add_command(label=t("btn_diff_text"), command=self._diff_transcript)

        self.lb_txt_saved = tk.Label(c2.inner, text="", bg=T.surface, fg=T.dim2,
                                    font=(T.f_ui, T.fs_caption), anchor="w", width=1)
        self.lb_txt_saved.pack(side="bottom", fill="x", pady=(6, 0))

        self._set_txt_edit_target(None)
        self.txt_t = tk.Text(
            c2.inner, bg=T.surface2, fg=T.text, bd=0, relief="flat",
            font=(T.f_ui, T.fs_body), wrap="word", height=1,
            padx=round(16 * s), pady=round(10 * s), spacing2=round(s), spacing3=round(4 * s),
            highlightthickness=1, highlightbackground=T.border, highlightcolor=T.accent,
            insertbackground=T.text, selectforeground=T.text, selectbackground=T.accent_soft,
            inactiveselectbackground=T.surface3,
        )
        ThinScroll(c2.inner, self.txt_t).pack(side="right", fill="y", padx=(round(4 * s), 0))
        self.txt_t.pack(side="left", fill="both", expand=True)
        self.txt_t.configure(state="disabled")
        self._placeholder(self.txt_t, t("ph_text"))
        # 改完自动写回 txt：用户纠完专名忘了点「另存为」，文件里还是旧内容
        self.txt_t.bind("<KeyRelease>", self._on_txt_edited, add="+")
        self.txt_t.bind("<<Paste>>", lambda e: self.root.after(60, self._on_txt_edited), add="+")
        self.txt_t.bind("<FocusOut>", self._flush_txt_autosave, add="+")

    # ---------- 语言包页 ----------
    def _btn_width(self, label, minimum=96, pad=30):
        """按当前语言的实际文案算按钮宽度。

        中文「导出本地术语」96px 够，韩文「로컬 용어집 내보내기」放不下，
        Button 的自适应会把字号一路缩到 8px 才勉强塞进去——看起来就是糊。
        """
        try:
            f = tkfont.Font(root=self.root, font=(T.f_ui, T.fs_label))
            return max(int(minimum),
                       int(math.ceil(f.measure(label) / max(T.scale, 0.01) + pad)))
        except Exception:
            return int(minimum)

    def _page_lang(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["lang"] = p
        # 装得下时把剩余高度留给结果；放大后工具溢出视口时，页底仍可滚到。
        class LangScrollArea(ScrollArea):
            result_text = None

            def _wheel(self, event):
                widget = event.widget
                # 弹窗的鼠标事件不滚动下方的页；正文较长时由 Text 自己滚动。
                if not self.winfo_ismapped() or not isinstance(widget, tk.Misc):
                    return None
                if widget.winfo_toplevel() is not self.winfo_toplevel():
                    return None
                if widget is self.result_text and widget.yview() != (0.0, 1.0):
                    return None
                return super()._wheel(event)

        sc = LangScrollArea(p, bg=T.bg, fill_viewport=True)
        sc.pack(fill="both", expand=True)
        self.sc_lang = sc
        p = sc.inner

        # 页面标题已说明搜索范围；先露出输入框和当前语言包。
        c1 = Card(p, padding=6)
        c1.pack(fill="x")
        row = tk.Frame(c1.inner, bg=T.surface)
        row.pack(fill="x")
        self.var_lang = tk.StringVar()
        self.cb_lang_q = ttk.Combobox(row, textvariable=self.var_lang,
                                      values=self.st.get("lang_search_history", []), width=30)
        self.cb_lang_q.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self.cb_lang_q.bind("<Return>", lambda e: self._do_lang_search())
        # 命中列过滤：查术语时通常只关心「英文列有没有这个词」
        columns = lang_col_labels()
        self.cb_lang_col = ttk.Combobox(row, values=columns, state="readonly")
        filter_font = tkfont.Font(root=self.root, font=self.cb_lang_col.cget("font"))
        label_width = max(map(filter_font.measure, columns))
        digit_width = max(1, filter_font.measure("0"))
        self.cb_lang_col.configure(width=max(9, math.ceil(label_width / digit_width) + 1))
        # 列选择要跨「切界面语言 / 重建界面」保留：只存显示文字的话，切到英文后
        # 旧的「中文命中」对不上新文案，`lang_col_value` 返回 None，搜索静默退回全列。
        # 上次选的命中列也写进了设置：重启后不用重选（未知值退回「全部」）
        stored_col = getattr(self, "_lang_col_sel", None) or self.st.get("lang_col", "all")
        self._lang_col_sel = lang_col_value(lang_col_label(stored_col), "all")
        self.cb_lang_col.set(lang_col_label(self._lang_col_sel))
        self.cb_lang_col.pack(side="left", padx=(0, 8))
        self.cb_lang_col.bind("<<ComboboxSelected>>", self._on_lang_col_pick)
        Button(row, t("btn_search"), "primary", self._do_lang_search, width=88, height=34,
               icon=I_SEARCH).pack(side="left")
        # 没有语言包库时这一页完全不能用：把路径和选择入口放在这里，
        # 不用再去设置页找（设置页那份仍然保留）
        dbrow = tk.Frame(c1.inner, bg=T.surface)
        dbrow.pack(fill="x", pady=(1, 0))
        tk.Label(dbrow, text=t("label_langpack"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")
        self.lb_langdb_lang = tk.Label(dbrow, text="", bg=T.surface, fg=T.dim2,
                                       font=(T.f_ui, T.fs_caption), anchor="w", width=1)
        self.lb_langdb_lang.pack(side="left", fill="x", expand=True, padx=8)
        Button(dbrow, t("btn_pick_langdb"), "ghost", self.pick_langdb,
               width=76, height=24).pack(side="right")
        # 只看缺译：只留 en 为空的条目（查「这批包还有哪些没翻」最常用的一档）。
        # 挂在这条「语言包」信息带上而不是搜索行/结果表头：那两行在最小窗口里
        # 只剩 360px 上下，第三个控件会把搜索框或右侧按钮挤没；这一行的路径是弹性的。
        # 记进设置：「这批包还有哪些没翻」是常用一档，重启后不该每次重拨
        self._lang_only_empty = bool(self.st.get("lang_only_empty", False))
        self.sw_lang_empty = Switch(dbrow, self._lang_only_empty,
                                    bg=T.surface, command=self._on_lang_empty_toggle)
        self.sw_lang_empty.pack(side="right", padx=(6, 8))
        tk.Label(dbrow, text=t("label_lang_missing_only"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="right")
        self._refresh_langdb_labels()

        self._build_lang_results(p)
        sc.result_text = self.txt_lang

        c1b = Card(p, t("card_quotes_check"), t("hint_quotes_check"),
                   padding=6, header_gap=4)
        c1b.pack(fill="x", pady=(4, 0))
        r = tk.Frame(c1b.inner, bg=T.surface)
        r.pack(fill="x")
        self.var_qpath = tk.StringVar()
        # width=1 让输入框只请求最小宽度、由 fill/expand 吃掉剩余空间：
        # 默认 20 字符的请求宽度在最小窗口里会把「导出 CSV」挤出卡片
        tk.Entry(r, textvariable=self.var_qpath, width=1, bg=T.surface2, fg=T.text,
                 insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                 highlightthickness=1, highlightbackground=T.border).pack(side="left",
                 fill="x", expand=True, ipady=4)
        tk.Label(r, text=t("label_prefix"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left", padx=(8, 4))
        self.var_qprefix = tk.StringVar(value=self.st.get("q_prefix", ""))
        tk.Entry(r, textvariable=self.var_qprefix, width=10, bg=T.surface2, fg=T.text,
                 insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                 highlightthickness=1, highlightbackground=T.border).pack(side="left", ipady=4)
        self.cb_q_lang = ttk.Combobox(r, values=["en", "zh", "auto"], state="readonly", width=6)
        self.cb_q_lang.set("en")
        self.cb_q_lang.pack(side="left", padx=(8, 0))
        Button(r, t("btn_quotes_check"), "secondary", self._do_quotes_check, width=92, height=30,
               icon=I_PLAY).pack(side="left", padx=(8, 0))
        Button(r, t("btn_export_scan"), "ghost", self._export_quotes_csv, width=76, height=30).pack(side="left", padx=(8, 0))

        c1c = Card(p, padding=6)
        c1c.pack(fill="x", pady=(4, 0))
        term_head = tk.Frame(c1c.inner, bg=T.surface)
        term_head.pack(fill="x", pady=(0, 4))
        tk.Label(term_head, text=t("card_term_check"), bg=T.surface, fg=T.text,
                 font=(T.f_ui, T.fs_heading, "bold"), padx=0, pady=0).pack(side="left")
        Button(term_head, t("btn_scan_all"), "ghost", self._do_scan_all,
               width=92, height=28).pack(side="right")
        Button(term_head, t("btn_ph_check"), "ghost", self._do_ph_check,
               width=92, height=28).pack(side="right", padx=(8, 0))
        Button(term_head, t("btn_export_term_check"), "ghost", self._export_term_csv,
               width=self._btn_width(t("btn_export_term_check")), height=28).pack(side="right", padx=(8, 0))
        tk.Label(term_head, text=t("hint_term_check"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption), anchor="e", width=1,
                 padx=0, pady=0).pack(side="right", fill="x", expand=True, padx=(8, 4))

        r2 = tk.Frame(c1c.inner, bg=T.surface)
        r2.pack(fill="x")
        # width=1：Text 默认请求 80 字符宽（约 570px），会把按钮挤到卡片外
        self.txt_term = tk.Text(r2, bg=T.surface2, fg=T.text, bd=0, relief="flat", width=1,
                                font=(T.f_ui, T.fs_label), height=2, padx=6, pady=3)
        self.txt_term.pack(side="left", fill="x", expand=True)
        Button(r2, t("btn_term_check"), "secondary", self._do_term_check, width=108, height=30,
               icon=I_PLAY).pack(side="left", padx=(8, 0))
        Button(r2, t("btn_term_refresh"), "ghost", self._refresh_terms, width=96, height=30).pack(side="left", padx=(8, 0))

        r3 = tk.Frame(c1c.inner, bg=T.surface)
        r3.pack(fill="x", pady=(3, 0))
        self.lb_local_terms = tk.Label(r3, text="", bg=T.surface, fg=T.dim2,
                                       font=(T.f_ui, T.fs_caption), cursor="hand2")
        self.lb_local_terms.pack(side="left", padx=(0, 6))
        self.lb_local_terms.bind("<Button-1>", lambda e: self._manage_local_terms())
        self.var_lt_zh = tk.StringVar()
        tk.Entry(r3, textvariable=self.var_lt_zh, width=1, bg=T.surface2, fg=T.text,
                 insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                 highlightthickness=1, highlightbackground=T.border).pack(
                     side="left", fill="x", expand=True, padx=(0, 4), ipady=3)
        self.var_lt_en = tk.StringVar()
        tk.Entry(r3, textvariable=self.var_lt_en, width=1, bg=T.surface2, fg=T.text,
                 insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                 highlightthickness=1, highlightbackground=T.border).pack(
                     side="left", fill="x", expand=True, padx=(0, 4), ipady=3)
        Button(r3, t("btn_add_term"), "ghost", self._add_local_term, width=70, height=28).pack(side="left", padx=6)
        Button(r3, t("btn_clear_terms"), "ghost", self._clear_local_terms, width=70, height=28).pack(side="left", padx=6)
        Button(r3, t("btn_export_local"), "ghost", self._export_local_terms,
               width=self._btn_width(t("btn_export_local")), height=28).pack(side="left", padx=6)
        self._refresh_local_terms()

    def _build_lang_results(self, parent):
        # 搜索后先读结果。结果卡吃剩余高度，体检和术语工具按内容定高。
        card = Card(parent, padding=10, prominent=True)
        card.pack(fill="both", expand=True, pady=(6, 2))
        header = tk.Frame(card.inner, bg=T.surface)
        header.pack(fill="x", pady=(0, 6))
        tk.Label(header, text=t("card_result"), bg=T.surface, fg=T.text, padx=0,
                 font=(T.f_ui, T.fs_heading, "bold")).pack(side="left")
        tk.Label(header, text="ZH → EN", bg=T.surface, fg=T.dim2, padx=0,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=(8, 0))
        self.lb_lang_info = tk.Label(header, text="", bg=T.surface, fg=T.dim2,
                                     font=(T.f_ui, T.fs_caption), anchor="w", width=1)
        self.lb_lang_info.pack(side="left", fill="x", expand=True, padx=(10, 4))
        self.btn_lang_read = Button(header, t("btn_lang_read"), "secondary",
                                    self._enlarge_lang, width=96, height=28)
        self.btn_lang_read.pack(side="right")
        self.btn_lang_read.configure_state("disabled")
        Button(header, t("btn_copy_result"), "ghost", lambda: self._copy_widget(self.txt_lang),
               width=110, icon=I_COPY, height=28).pack(side="right", padx=(0, 8))
        self.btn_lang_more = Button(header, t("btn_load_more"), "ghost",
                                    self._load_more_lang, width=96, height=28)

        # 先分配按钮行，阅读区才能拉伸而不挤掉操作。
        foot = tk.Frame(card.inner, bg=T.surface)
        foot.pack(side="bottom", fill="x", pady=(6, 0))
        Button(foot, t("btn_copy_idx"), "ghost", self._copy_lang_idx, width=96, height=28).pack(side="right")
        Button(foot, t("btn_stats"), "ghost", self._show_judgment_stats, width=76, height=28).pack(side="right", padx=(0, 8))
        Button(foot, t("btn_export_scan_csv"), "ghost", self._export_scan_csv,
               width=self._btn_width(t("btn_export_scan_csv")), height=28).pack(side="right", padx=(0, 8))
        Button(foot, t("btn_export_result"), "ghost", self._export_lang_csv,
               width=self._btn_width(t("btn_export_result")), height=28).pack(side="right", padx=(0, 8))
        self.prog_lang = Progress(foot, width=140)
        self.prog_lang.pack(side="left", padx=8)
        self.lb_prog_lang = tk.Label(foot, text="", bg=T.surface, fg=T.dim,
                                     font=(T.f_num, T.fs_caption))
        self.lb_prog_lang.pack(side="left")

        # 只请求两行，由结果卡把剩余空间分给正文。
        self.lang_result_host = tk.Frame(card.inner, bg=T.surface2,
                                         highlightbackground=T.border, highlightthickness=1)
        self.lang_result_host.pack(fill="both", expand=True)
        self.txt_lang = tk.Text(self.lang_result_host, bg=T.surface2, fg=T.text, bd=0,
                                relief="flat", height=2,
                                font=(T.f_ui, T.fs_body), padx=12, pady=8, wrap="word",
                                spacing1=max(2, round(3 * T.scale)),
                                spacing2=max(1, round(T.scale)),
                                spacing3=max(2, round(5 * T.scale)),
                                selectbackground=T.accent_soft, selectforeground=T.text,
                                inactiveselectbackground=T.accent_soft, highlightthickness=0)
        self.txt_lang.pack(side="left", fill="both", expand=True)
        self.lang_scroll = ThinScroll(self.lang_result_host, self.txt_lang, bg=T.surface2)
        self.lang_scroll.pack(side="right", fill="y", padx=(0, 4), pady=4)
        self.txt_lang.tag_configure("result_row_even", background=T.surface3)
        self.txt_lang.tag_configure("result_row_odd", background=T.surface2)
        self.txt_lang.tag_configure("result_row_hover", background=T.accent_soft)
        self.txt_lang.tag_configure("result_meta", foreground=T.dim,
                                    font=(T.f_num, T.fs_caption))
        self.txt_lang.tag_configure("result_divider", foreground=T.accent,
                                    background=T.accent_soft,
                                    font=(T.f_ui, T.fs_body, "bold"))
        self.txt_lang.tag_raise("sel")
        self.lang_empty_overlay, self.lb_lang_empty, self.lb_lang_empty_hint = (
            self._create_list_empty_state(
                self.lang_result_host, I_SEARCH, t("empty_lang_title"),
                t("empty_lang_hint")))
        self.txt_lang.bind("<Motion>", self._lang_row_hover, add="+")
        self.txt_lang.bind("<Leave>", self._lang_row_leave, add="+")
        self.lang_result_host.bind("<Configure>", self._lang_empty_resize, add="+")
        self.txt_lang.bind("<Double-Button-1>", self._enlarge_lang)
        # 引用某一条到单子上：右键给「复制这一行 / 复制这一行的 idx」
        self.txt_lang.bind("<Button-3>", self._lang_row_menu)
        self.txt_lang.bind("<Control-Return>", self._enlarge_lang)
        self._reset_lang_search()

    def _reset_lang_search(self):
        self._lang_db, self._lang_words, self._lang_col = "", (), None
        self._lang_rows = []
        self._lang_off = 0
        self._lang_hover_line = None
        self.txt_lang.configure(state="normal")
        self.txt_lang.delete("1.0", "end")
        self._placeholder(self.txt_lang, t("ph_lang"))
        self.lb_lang_info.configure(text="")
        self.btn_lang_more.pack_forget()
        self._set_lang_empty_state(t("empty_lang_title"))

    def _on_lang_col_pick(self, _event=None):
        """只选筛选列、还没搜索时也要记住：写进设置，重建/重启都保留；有词才立刻重搜。"""
        self._lang_col_sel = lang_col_value(self.cb_lang_col.get(),
                                            getattr(self, "_lang_col_sel", "all"))
        if self.st.get("lang_col") != self._lang_col_sel:
            self.st["lang_col"] = self._lang_col_sel
            self._save_soon()
        if self.var_lang.get().strip():
            self._do_lang_search()

    def _on_lang_empty_toggle(self, value):
        """切换「只看缺译」：写进设置（重启后还在），有词就立刻重搜。"""
        self._lang_only_empty = bool(value)
        try:
            self.sw_lang_empty.set(self._lang_only_empty)
        except Exception:
            pass
        if self.st.get("lang_only_empty") != self._lang_only_empty:
            self.st["lang_only_empty"] = self._lang_only_empty
            self._save_soon()
        if self.var_lang.get().strip():
            self._do_lang_search()
        elif self._lang_only_empty and (self.st.get("langpack_db") or "").strip():
            # 打开「只看缺译」且没输关键词：直接把库里缺译的条目列出来
            self._do_lang_search()
        elif not self._lang_only_empty:
            # 关掉后，之前列出的「全部缺译」不再对应当前筛选，清掉免得误读
            self._reset_lang_search()

    def _langdb_problem_message(self):
        """语言包库用不了时的一句话：分「没设置」和「路径失效」。

        以前两种情况都说「不存在，去设置里指定」——路径失效时（库被删、放在临时目录、
        盘符没挂上）用户看不到到底是哪个路径错了，只能猜。
        """
        db = (self.st.get("langpack_db") or "").strip()
        if not db:
            return t("msg_no_langdb")
        return t("msg_langdb_gone") % shorten(db, 60)

    def _do_lang_search(self):
        q = self.var_lang.get().strip()
        try:
            empty_on = bool(self.sw_lang_empty.get())
        except Exception:
            empty_on = bool(getattr(self, "_lang_only_empty", False))
        if not q and not empty_on:
            self.toast.show(tr("先输入关键词"), "warn")
            return
        if q:
            hist = self.st.get("lang_search_history", [])
            if q not in hist:
                hist.insert(0, q)
                hist = hist[:10]
                self.st["lang_search_history"] = hist
                self.cb_lang_q["values"] = hist
                save_settings(self.st)
        db = self.st.get("langpack_db", "")
        if not db or not os.path.exists(db):
            self.toast.show(self._langdb_problem_message(), "err")
            self._lang_reset_results(tr("数据库不存在：%s") % db)
            return
        # 多关键词：空格分隔，AND 语义（每一列都要各自命中全部词才算匹配）；
        # 「只看缺译」打开时允许空关键词：列出库里所有还没翻的条目
        words = [w for w in q.split() if w]
        col = lang_col_value(self.cb_lang_col.get(), getattr(self, "_lang_col_sel", "all"))
        self._lang_col_sel = col
        only_empty = bool(getattr(self, "_lang_only_empty", False))
        try:
            only_empty = bool(self.sw_lang_empty.get())
        except Exception:
            pass
        self._lang_only_empty = only_empty
        key = (db, tuple(words), col, only_empty)
        try:
            rows = langpack_page(db, words, col, only_empty=only_empty)
        except Exception as e:
            # 同一个库、同一个查询重试失败：旧结果留着（用户刚看到的还是那份数据，
            # 「加载更多 / 导出搜索结果」也还指向它）。换了库或换了词再失败就不一样了：
            # 屏幕上留着上一个库的命中会被当成新库的结果，必须清掉。
            msg = t("msg_query_fail") % e
            if getattr(self, "_lang_ok_key", None) != key:
                self._lang_reset_results(msg)
            self.toast.show(msg, "err")
            return
        self._lang_ok_key = key
        self._lang_total = None          # 换了查询：上一次的总数不能挂在新结果上
        self._lang_db, self._lang_words, self._lang_col = db, words, col
        self._lang_only = only_empty
        self._lang_rows = rows
        self._lang_off = len(rows)
        self.txt_lang.configure(state="normal")
        self.txt_lang.delete("1.0", "end")
        self.txt_lang._ph = False
        if not rows:
            no_hit = (t("msg_lang_no_hit") % q) if q else t("msg_lang_no_empty")
            self.txt_lang.insert("end", no_hit)
            self._set_lang_empty_state(no_hit, t("empty_lang_nohit_hint"))
        else:
            self._insert_lang_rows(rows)
            self._set_lang_empty_state()
        self.txt_lang.configure(state="disabled", fg=T.text)
        self._style_lang_result_rows()
        self._lang_info()
        self._start_lang_total(key)

    def _start_lang_total(self, key):
        """后台数一下总命中数：57k 行的常见词约 200ms，压在界面上会卡一下。"""
        db, words, col = key[0], key[1], key[2]

        def work():
            try:
                total = langpack_count(db, words, col, only_empty=key[3])
            except Exception:
                return
            self.q.put(("lang_total", (key, total)))

        try:
            threading.Thread(target=work, daemon=True).start()
        except Exception:
            pass

    def _apply_lang_total(self, key, total):
        """只接受「当前这次查询」的总数：连点搜索时旧线程的结果晚到不能改写状态。"""
        if key != getattr(self, "_lang_ok_key", None):
            return
        try:
            self._lang_info(total)
        except Exception:
            pass

    def _lang_page(self, offset, limit=200):
        """按当前关键词取一页（offset 翻页）。"""
        return langpack_page(self._lang_db, self._lang_words, self._lang_col, offset, limit,
                             only_empty=bool(getattr(self, "_lang_only", False)))

    def _create_list_empty_state(self, parent, icon, title, hint):
        overlay = tk.Frame(parent, bg=T.surface2)
        content = tk.Frame(overlay, bg=T.surface2)
        content.pack(expand=True, padx=int(24 * T.scale), pady=int(10 * T.scale))
        badge = tk.Label(content, text=icon, bg=T.surface3, fg=T.accent,
                         font=(T.f_icon, T.fs_heading), padx=int(10 * T.scale),
                         pady=int(7 * T.scale), bd=0)
        badge.pack(pady=(0, int(8 * T.scale)))
        label = tk.Label(content, text=title, bg=T.surface2, fg=T.text,
                         font=(T.f_ui, T.fs_body, "bold"), justify="center",
                         wraplength=0)
        label.pack(fill="x")
        hint_label = tk.Label(content, text=hint, bg=T.surface2, fg=T.dim2,
                              font=(T.f_ui, T.fs_caption), justify="center",
                              wraplength=0)
        hint_label.pack(fill="x", pady=(int(4 * T.scale), 0))

        def _fit(e):
            # 语言包结果区在最小窗口里很矮：先收起装饰与辅助说明，
            # 让最重要的标题完整可见；历史页空间充足时显示完整层级。
            wrap = max(int(120 * T.scale), e.width - int(48 * T.scale))
            label.configure(wraplength=wrap)
            hint_label.configure(wraplength=wrap)
            if e.height < int(152 * T.scale):
                if badge.winfo_manager():
                    badge.pack_forget()
                content.pack_configure(pady=int(4 * T.scale))
            elif not badge.winfo_manager():
                badge.pack(pady=(0, int(8 * T.scale)), before=label)
                content.pack_configure(pady=int(10 * T.scale))
            if e.height >= int(90 * T.scale):
                if not hint_label.winfo_manager():
                    hint_label.pack(fill="x", pady=(int(4 * T.scale), 0))
            elif hint_label.winfo_manager():
                hint_label.pack_forget()
        overlay.bind("<Configure>", _fit, add="+")
        return overlay, label, hint_label

    def _lang_reset_results(self, message=None):
        """结果区归零：清掉 rows/正文，空状态和状态行一起改写，避免旧结果与新提示互相矛盾。"""
        self._lang_rows, self._lang_words, self._lang_off = [], [], 0
        self._lang_total = None
        self.txt_lang.configure(state="normal")
        self.txt_lang.delete("1.0", "end")
        self.txt_lang.configure(state="disabled")
        if message:
            self._set_lang_empty_state(message)
            self.lb_lang_info.configure(text=message)
        more = getattr(self, "btn_lang_more", None)
        if more is not None:
            more.pack_forget()

    def _set_lang_empty_state(self, message=None, hint=None):
        if not hasattr(self, "lang_empty_overlay"):
            return
        if message:
            self._lang_empty_message = message
            self._lang_empty_hint_message = hint or t("empty_lang_hint")
            self.lb_lang_empty.configure(text=message)
            self.lb_lang_empty_hint.configure(text=self._lang_empty_hint_message)
            self.lang_empty_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.btn_lang_read.configure_state("disabled")
        else:
            self._lang_empty_message = ""
            self._lang_empty_hint_message = ""
            self.lang_empty_overlay.place_forget()
            self.btn_lang_read.configure_state("normal")

    def _lang_empty_resize(self, event):
        if not getattr(self, "_lang_empty_message", ""):
            return
        self.lb_lang_empty.configure(
            wraplength=max(int(120 * T.scale), event.width - int(48 * T.scale)))
        self.lb_lang_empty_hint.configure(
            wraplength=max(int(120 * T.scale), event.width - int(48 * T.scale)))

    def _style_lang_result_rows(self, start_line=1):
        if not hasattr(self, "txt_lang"):
            return
        start_line = max(1, int(start_line))
        if self._lang_hover_line is not None:
            old_line = self._lang_hover_line
            self.txt_lang.tag_remove("result_row_hover", "%d.0" % old_line,
                                     "%d.end+1c" % old_line)
            self._lang_hover_line = None
        for tag in ("result_row_even", "result_row_odd", "result_row_hover"):
            self.txt_lang.tag_remove(tag, "%d.0" % start_line, "end")
        if self._lang_empty_message:
            return
        try:
            line_count = int(self.txt_lang.index("end-1c").split(".")[0])
        except Exception:
            return
        for line in range(start_line, line_count + 1):
            if not self.txt_lang.get("%d.0" % line, "%d.end" % line).strip():
                continue
            tag = "result_row_even" if line % 2 else "result_row_odd"
            self.txt_lang.tag_add(tag, "%d.0" % line, "%d.end+1c" % line)
        self.txt_lang.tag_raise("sel")

    def _lang_row_hover(self, event):
        if self._lang_empty_message:
            return
        try:
            line = int(self.txt_lang.index("@%d,%d" % (event.x, event.y)).split(".")[0])
            if not self.txt_lang.get("%d.0" % line, "%d.end" % line).strip():
                line = None
        except Exception:
            line = None
        if line == self._lang_hover_line:
            return
        if self._lang_hover_line is not None:
            old_line = self._lang_hover_line
            self.txt_lang.tag_remove("result_row_hover", "%d.0" % old_line,
                                     "%d.end+1c" % old_line)
        self._lang_hover_line = line
        if line is not None:
            self.txt_lang.tag_add("result_row_hover", "%d.0" % line, "%d.end+1c" % line)
        self.txt_lang.tag_raise("sel")

    def _lang_row_leave(self, _event=None):
        if not hasattr(self, "txt_lang"):
            return
        old_line = self._lang_hover_line
        self._lang_hover_line = None
        if old_line is not None:
            self.txt_lang.tag_remove("result_row_hover", "%d.0" % old_line,
                                     "%d.end+1c" % old_line)

    def _style_hist_rows(self):
        # 这里只画条纹和悬停；选中高亮由 Listbox 依实际选区绘制。
        for index in range(self.lb_hist.size()):
            if index == self._hist_hover_row:
                background = T.surface3
            else:
                background = T.surface2 if index % 2 == 0 else T.surface3
            self.lb_hist.itemconfigure(index, background=background, foreground=T.text)

    def _hist_row_hover(self, event):
        index = self.lb_hist.nearest(event.y)
        box = self.lb_hist.bbox(index) if 0 <= index < self.lb_hist.size() else None
        if not box or not box[1] <= event.y < box[1] + box[3]:
            index = None
        if index == self._hist_hover_row:
            return
        self._hist_hover_row = index
        self._style_hist_rows()

    def _hist_row_leave(self, _event=None):
        if self._hist_hover_row is None:
            return
        self._hist_hover_row = None
        self._style_hist_rows()

    def _update_hist_empty_state(self):
        if not hasattr(self, "hist_empty_overlay"):
            return
        if self.lb_hist.size():
            self.hist_empty_overlay.place_forget()
        else:
            q, kind, date_from, date_to, _order = getattr(
                self, "_hist_flt", ("", None, None, None, ""))
            missing_only = bool(getattr(self, "sw_hist_missing", None)
                                and self.sw_hist_missing.get())
            filtered = bool(q or kind or date_from or date_to or missing_only)
            title_key = ("empty_hist_filtered_title" if filtered
                         else "empty_hist_title")
            hint_key = ("empty_hist_filtered_hint" if filtered
                        else "empty_hist_hint")
            self.lb_hist_empty.configure(text=t(title_key))
            self.lb_hist_empty_hint.configure(text=t(hint_key))
            self.hist_empty_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)

    def _insert_lang_rows(self, rows):
        """只给元信息和双语分隔符着样式，保留原有可复制文本。"""
        words = getattr(self, "_lang_words", [])
        spans = []
        for idx, key, zh, en in rows:
            if spans or self.txt_lang.compare("end-1c", ">", "1.0"):
                spans.extend(("\n", ()))
            spans.extend((str(idx), ("result_meta", "lang_idx"),
                          " | %s | " % mark_matches(key, words), ("result_meta",),
                          mark_matches(zh or "", words), (),
                          " | ", ("result_divider",), mark_matches(en or "", words), ()))
        if spans:
            self.txt_lang.insert("end", *spans)

    def _lang_info(self, total=None):
        """状态行。总数由后台线程补上后记在 `_lang_total` 里：后面「加载更多」只加行，
        不能把「共 N 条」又退回成「N 条匹配（已加载）」——那等于把刚问出来的答案丢了。"""
        n = len(getattr(self, "_lang_rows", []))
        if total is not None:
            self._lang_total = total
        total = getattr(self, "_lang_total", None)
        if total is None:
            self.lb_lang_info.configure(text=t("msg_match_count") % n)
        else:
            self.lb_lang_info.configure(text=t("msg_lang_total") % (total, n))
        # 这一页装满了 200 条就露出「加载更多」；没装满说明到底了
        last_page_full = n > 0 and n % 200 == 0
        if last_page_full:
            if not self.btn_lang_more.winfo_manager():
                self.btn_lang_more.pack(side="right", padx=(0, 8))
        else:
            self.btn_lang_more.pack_forget()

    def _load_more_lang(self):
        if not self._lang_db:
            return
        try:
            rows = self._lang_page(getattr(self, "_lang_off", 0))
        except Exception as e:
            self.toast.show(t("msg_query_fail") % e, "err")
            return
        if not rows:
            self.btn_lang_more.pack_forget()
            return
        self._lang_rows = list(getattr(self, "_lang_rows", [])) + rows
        self._lang_off = len(self._lang_rows)
        start_line = int(self.txt_lang.index("end-1c").split(".")[0])
        self.txt_lang.configure(state="normal")
        self._insert_lang_rows(rows)
        self.txt_lang.configure(state="disabled", fg=T.text)
        self._set_lang_empty_state()
        self._style_lang_result_rows(start_line)
        self._lang_info()

    def _do_term_check(self):
        text = self.txt_term.get("1.0", "end").strip()
        if not text:
            self.toast.show(t("msg_term_empty"), "warn")
            return
        token = self._term_request = object()
        self._term_results = []
        self._term_source = text          # 导出时据此判断「结果是不是改文本之前跑的」
        self.lb_lang_info.configure(text=t("msg_term_loading"))
        threading.Thread(target=self._term_worker, args=(text, token), daemon=True).start()

    def _term_worker(self, text, token):
        try:
            import terminology
            terms = terminology.load_terms()
            if not terms:
                # 空术语表下「没有可疑词」是假结论：说清楚原因，别让人以为译文干净
                warn = getattr(terminology, "LAST_FETCH_ERROR", "")
                if warn:
                    append_failure_log(log_dir(), "terms", warn)
                self.q.put(("term_done", token, None, self._term_warn_text(
                    getattr(terminology, "LAST_FETCH_ERROR_CODE", ""))))
                return
            mark = {"一致": "✓", "可疑": "?", "非术语": "·"}
            status = {"一致": t("status_ok"), "可疑": t("status_suspect"),
                      "非术语": t("status_notterm")}
            src_lines = [l.strip() for l in text.splitlines() if l.strip()]
            out_lines = []
            collect = []
            for line in src_lines:
                if len(src_lines) > 1:
                    out_lines.append("── %s ──" % line[:40])
                for w, st, zh in terminology.check_terms(line, terms):
                    out_lines.append("%s [%s] %s%s" % (mark.get(st, st), status.get(st, st), w,
                                                       ("  ← " + zh) if zh else ""))
                    collect.append((line[:40], st, w, zh))
            report = "\n".join(out_lines) or tr("(无匹配)")
        except Exception as error:
            collect = None
            report = tr("术语比对失败：%s") % error
        self.q.put(("term_done", token, collect, report))

    def _open_out_dir(self, folder):
        """打开输出目录；目录被删/换盘时按需重建再打开。

        点了「打开目录」却只收获一句「路径不存在」，用户还得自己去设置里改或手动建目录；
        这个目录本来就是程序自己在用的，建回来就行。
        """
        if not folder:
            return False
        if not os.path.isdir(folder):
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception as exc:
                self.toast.show(t("msg_out_dir_missing") % (shorten(folder, 40), exc), "err")
                return False
            self.toast.show(t("msg_out_dir_recreated") % shorten(folder, 48), "ok")
        return self._open_any(folder)

    def _open_any(self, path, reveal=False):
        """打开文件/目录（或在文件夹里定位）。失败要说话——点了没反应最让人困惑。"""
        if not path:
            return False
        ok = reveal_in_folder(path) if reveal else open_path(path)
        if not ok:
            key = "msg_open_missing" if not os.path.exists(path) else "msg_open_fail"
            self.toast.show(t(key) % shorten(str(path), 48), "err")
        return ok

    def _export_err(self, exc):
        """导出/另存失败时的说法：文件被占用要单独讲，否则用户只会重复点。

        Windows 上是 `PermissionError: [Errno 13]`，提示原文对用户没有信息量；
        最常见的原因就是「这个文件正在 Excel 里开着」。
        """
        text = str(exc)
        locked = (isinstance(exc, PermissionError)
                  or "permission" in text.lower()
                  or "errno 13" in text.lower()
                  or "being used" in text.lower()
                  or "拒绝访问" in text)
        if locked:
            name = ""
            filename = getattr(exc, "filename2", None) or getattr(exc, "filename", "")
            if filename:
                name = os.path.basename(str(filename))
            return t("msg_export_locked") % (name or "?")
        return t("msg_export_fail") % exc

    def _export_path(self, prefix, ext="csv"):
        """导出文件落输出目录（用户自己选的、一定可写），而不是安装目录。

        安装到 Program Files 时 HERE 不可写，一键导出只会报「导出失败」。
        """
        base = getattr(self, "out_root", "") or HERE
        try:
            os.makedirs(base, exist_ok=True)
        except Exception:
            base = HERE
        # 同一秒连点两次导出会撞名互相覆盖，交给 unique_path 加 -1/-2
        return unique_path(os.path.join(base, "%s_%s.%s" % (
            prefix, time.strftime("%Y%m%d_%H%M%S"), ext)))

    def _export_term_csv(self):
        results = getattr(self, "_term_results", None)
        if not results:
            self.toast.show(tr("先跑一次术语比对"), "warn")
            return
        path = self._export_path("term_check")
        try:
            with _csv_writer(path) as writer:
                writer.writerow(["原文", "状态", "词", "对应中文"])
                for src, st, word, zh in results:
                    writer.writerow([src, st, word, zh])
            stale = ""
            source = getattr(self, "_term_source", None)
            if source is not None:
                try:
                    now = self.txt_term.get("1.0", "end").strip()
                except Exception:
                    now = None
                if now is not None and now != source:
                    stale = t("msg_term_stale")
            if stale:
                self.toast.show("%s · %s" % (t("msg_exported_n_path") % (len(results), path),
                                             stale), "warn")
            else:
                self.toast.show(t("msg_exported_n_path") % (len(results), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _refresh_terms(self):
        if not self._claim_job("terms", t("btn_term_refresh")):
            return
        self.lb_lang_info.configure(text=t("msg_term_loading"))
        threading.Thread(target=self._term_refresh_worker, daemon=True).start()

    @staticmethod
    def _term_warn_text(code):
        """术语表拉取失败 → 当前语言的提示；原始错误只进 failures.log。"""
        return {"need_token": t("msg_term_need_token"),
                "empty": t("msg_term_glossary_empty"),
                "fetch_failed": t("msg_term_fetch_failed")}.get(code) \
            or t("msg_term_fetch_failed")

    def _term_refresh_worker(self):
        try:
            import terminology
            n = len(terminology.load_terms(force_refresh=True))
            warn = getattr(terminology, "LAST_FETCH_ERROR", "")
            code = getattr(terminology, "LAST_FETCH_ERROR_CODE", "")
            if warn:
                # 「0 条」不是刷新成功：术语检查会一条都查不出来。
                # 中文原文只进日志/命令行；界面按 code 翻，别让英日韩界面弹简中。
                if code != "need_token":
                    append_failure_log(log_dir(), "terms", warn)
                self.q.put(("toast", (self._term_warn_text(code), "err")))
            else:
                self.q.put(("info", tr("术语表已刷新：%d 条") % n))
                self.q.put(("toast", (tr("术语表已刷新：%d 条") % n, "ok")))
            if warn:
                self.q.put(("info", ""))     # 失败原因在弹窗里，别让状态行一直显示「加载中」
        except Exception as e:
            self.q.put(("info", ""))
            self.q.put(("toast", (tr("刷新失败：%s") % e, "err")))
        finally:
            self._finish_job("terms")

    def _do_scan_all(self):
        if not self._claim_job("scan", t("btn_scan_all")):
            return
        self.lb_lang_info.configure(text=t("msg_term_loading"))
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _do_ph_check(self):
        db = self.st.get("langpack_db", "")
        if not db or not os.path.exists(db):
            self.toast.show(self._langdb_problem_message(), "err")
            return
        if not self._claim_job("ph", tr("格式校验")):
            return
        self.lb_lang_info.configure(text=tr("格式校验中…"))
        threading.Thread(target=self._ph_worker, args=(db,), daemon=True).start()

    def _add_local_term(self):
        zh = self.var_lt_zh.get().strip()
        en = self.var_lt_en.get().strip()
        if not zh or not en:
            self.toast.show(tr("中文和英文都要填"), "warn")
            return
        try:
            import terminology
            n = terminology.add_local_term(zh, en)
            self.toast.show(tr("已加本地术语，共 %d 条") % n, "ok")
            self.var_lt_zh.set("")
            self.var_lt_en.set("")
            self._refresh_local_terms()
        except Exception as e:
            self.toast.show(tr("添加失败：%s") % e, "err")

    def _refresh_local_terms(self):
        try:
            import terminology
            local = terminology.load_local_terms()
            err = getattr(terminology, "LAST_LOAD_ERROR", "")
            if err:
                # 文件坏了要让用户知道：否则术语检查看起来「没有问题」
                self.lb_local_terms.configure(text=tr("本地术语读取失败"))
                self.toast.show(err, "err")
                return
            self.lb_local_terms.configure(
                text=(tr("本地术语 %d 条") % len(local)) + " · " + t("btn_manage_terms"))
        except Exception as e:
            self.lb_local_terms.configure(text=tr("本地术语读取失败"))
            self.toast.show(tr("读取本地术语失败：%s") % e, "err")

    def _remove_local_term(self, zh):
        """删一条本地术语并刷新计数；失败返回 -1。"""
        try:
            import terminology
            n = terminology.remove_local_term(zh)
            self._refresh_local_terms()
            self.toast.show(t("msg_term_removed") % shorten(zh, 30), "ok")
            return n
        except Exception as e:
            self.toast.show(tr("删除失败：%s") % e, "err")
            return -1

    def _manage_local_terms(self):
        """查看本地术语并逐条删除（只影响本地 json，不碰飞书共享表）。"""
        try:
            import terminology
            local = terminology.load_local_terms()
            err = getattr(terminology, "LAST_LOAD_ERROR", "")
        except Exception as e:
            self.toast.show(tr("读取本地术语失败：%s") % e, "err")
            return
        if err:
            self.toast.show(err, "err")
            return
        if not local:
            self.toast.show(tr("没有本地术语"), "warn")
            return
        rows = list(local.items())
        top = tk.Toplevel(self.root)
        top.title(t("btn_manage_terms"))
        top.configure(bg=T.bg)
        top.transient(self.root)
        top.geometry("560x420+%d+%d" % (
            max(0, self.root.winfo_rootx() + 140), max(0, self.root.winfo_rooty() + 110)))
        wrap = tk.Frame(top, bg=T.bg)
        wrap.pack(fill="both", expand=True, padx=16, pady=16)
        bar = tk.Frame(wrap, bg=T.bg)
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        listbox = tk.Listbox(wrap, bg=T.surface2, fg=T.text, bd=0, relief="flat",
                             font=(T.f_ui, T.fs_body), selectbackground=T.accent,
                             selectforeground="#08101E", activestyle="none",
                             highlightthickness=0)
        listbox.pack(side="left", fill="both", expand=True)
        ThinScroll(wrap, listbox).pack(side="right", fill="y", padx=(6, 0))

        def fill():
            listbox.delete(0, "end")
            for zh, en in rows:
                listbox.insert("end", "%s  →  %s" % (zh, en))

        def delete_sel():
            sel = listbox.curselection()
            if not sel:
                self.toast.show(t("msg_pick_term"), "warn")
                return
            zh = rows[sel[0]][0]
            n = self._remove_local_term(zh)
            if n < 0:
                return
            rows.pop(sel[0])
            fill()
            if not rows:
                top.destroy()

        fill()
        Button(bar, t("btn_close"), "ghost", top.destroy, width=88, height=30).pack(side="right")
        Button(bar, t("btn_del_selected"), "ghost", delete_sel, width=104,
               height=30).pack(side="right", padx=(0, 8))
        top.bind("<Escape>", lambda e: top.destroy())
        top.focus_set()
        try:
            dark_titlebar(top, dark=self.st.get("theme", "dark") != "light")
        except Exception:
            pass

    def _clear_local_terms(self):
        """清空本地术语：先确认，并说清只动本地覆盖（不碰飞书共享表与语言包）。"""
        try:
            import terminology
            count = len(terminology.load_local_terms() or {})
        except Exception as e:
            self.toast.show(tr("清空失败：%s") % e, "err")
            return
        if not count:
            self.toast.show(tr("没有本地术语"), "warn")
            return
        if not messagebox.askyesno(APP_NAME, t("msg_clear_local_terms") % count):
            return
        try:
            import terminology
            if terminology.clear_local_terms():
                self.toast.show(tr("本地术语已清空"), "ok")
                self._refresh_local_terms()
            else:
                self.toast.show(tr("清空失败"), "err")
        except Exception as e:
            self.toast.show(tr("清空失败：%s") % e, "err")

    def _export_local_terms(self):
        try:
            import terminology
            local = terminology.load_local_terms()
            if not local:
                self.toast.show(tr("没有本地术语"), "warn")
                return
            path = self._export_path("local_terms")
            with _csv_writer(path) as writer:
                writer.writerow(["中文", "English"])
                for zh, en in local.items():
                    writer.writerow([zh, en])
            self.toast.show(t("msg_exported_n_path") % (len(local), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _ph_worker(self, db):
        try:
            with closing(open_langpack_readonly(db)) as con:
                rows = con.execute("select idx, zh, en from lp where en is not null and en != ''").fetchall()
            bad = []
            for idx, zh, en in rows:
                z, e = check_placeholders(zh, en)
                zn, en_ = (zh or "").count("\n"), (en or "").count("\n")
                zs = bool(zh) and zh != zh.strip()
                es = bool(en) and en != en.strip()
                lr = (len(en) / max(1, len(zh))) if (zh and en) else 1.0
                len_bad = lr > 10 or lr < 0.2
                if z or e or zn != en_ or zs or es or len_bad:
                    bad.append((idx, zh, en, z, e, zn, en_, zs, es, lr))
            lines, rows_j = [], []
            for idx, zh, en, z, e, zn, en_, zs, es, lr in bad:
                parts = []
                yn = (t("yn_yes"), t("yn_no"))
                if z or e:
                    detail = "zh缺:%s en缺:%s" % ("、".join(e), "、".join(z))
                    parts.append(tr("zh缺:%s en缺:%s") % ("、".join(e), "、".join(z)))
                    rows_j.append((idx, "占位符", detail))
                if zn != en_:
                    detail = "zh%d/en%d" % (zn, en_)
                    parts.append(tr("换行 %s") % detail)
                    rows_j.append((idx, "换行", detail))
                if zs or es:
                    parts.append(tr("首尾空格 zh%s/en%s")
                                 % (yn[0] if zs else yn[1], yn[0] if es else yn[1]))
                if lr > 10 or lr < 0.2:
                    detail = "%.1f" % lr
                    parts.append(tr("长度比 %s") % detail)
                    rows_j.append((idx, "长度", detail))
                lines.append((idx, "%s | %s" % (tr("；").join(parts), en[:36])))
            # 逐条写库实测 10ms/项，本机真实语言包一次就有上千项
            written = history.add_judgments(rows_j)
            self._hist_check_write()
            shown = lines[:300]
            head = t("msg_ph_summary") % (len(bad), written, len(rows))
            if len(lines) > len(shown):
                head += "\n" + (t("msg_scan_truncated") % (len(shown), len(lines)))
            self.q.put(("lang_report", (head, shown, tr("(格式全部一致)"))))
            self.q.put(("toast", (t("msg_ph_done") % len(bad), "ok")))
            self.q.put(("status", t("msg_ready")))
        except Exception as e:
            self.q.put(("log_lang", t("msg_ph_fail") % e))
            self.q.put(("toast", (t("msg_ph_fail") % e, "err")))
            self.q.put(("status", t("msg_ready")))
        finally:
            self._finish_job("ph")

    def _copy_lang_idx(self):
        widget = self.txt_lang
        if getattr(widget, "_ph", True) or widget.compare("end-1c", "==", "1.0"):
            self.toast.show(tr("先搜索"), "warn")
            return
        bounds = widget.tag_ranges("lang_idx")
        idxs = {}
        for start, end in zip(bounds[::2], bounds[1::2]):
            idx = widget.get(start, end).strip()
            if re.fullmatch(r"\d{6,}", idx):
                idxs[idx] = None
        if not idxs:
            self.toast.show(tr("没解析到 idx"), "warn")
            return
        self.toast.show(tr("已复制 %d 个 idx") % len(idxs),
                        "ok" if copy_text(",".join(idxs)) else "err")

    def _show_judgment_stats(self):
        # 多取一行判断是否被截断：只列 20 类却不说，用户会以为台账里就这么多种问题
        rows, total = history.judgment_stats(21)
        if not rows:
            self.toast.show(tr("还没有判读记录，先跑一次校验/扫描"), "warn")
            return
        truncated = len(rows) > 20
        rows = rows[:20]
        lines = [t("msg_judgments_summary") % total]
        for issue_type, detail, count in rows:
            lines.append("%-6s · %-24s · %d" % (issue_type, detail, count))
        if truncated:
            lines.append("")
            lines.append(t("msg_judgments_top_n") % len(rows))
        self._text_window(t("btn_stats"), "\n".join(lines), self._export_judgment_csv,
                          extra=[(t("btn_clear_ledger"), lambda top: lambda: self._clear_ledger(top))])

    def _text_window(self, title, body, export_cmd=None, extra=None, *, reading=False):
        """阅读模式为长句换行，台账等窗口仍保持列对齐。"""
        top = tk.Toplevel(self.root)
        top.title(title)
        top.configure(bg=T.bg)
        top.transient(self.root)
        top.geometry("640x420+%d+%d" % (
            max(0, self.root.winfo_rootx() + 120), max(0, self.root.winfo_rooty() + 90)))
        wrap = tk.Frame(top, bg=T.bg)
        wrap.pack(fill="both", expand=True, padx=16, pady=16)
        surface = tk.Canvas(wrap, bg=T.bg, width=1, height=1,
                            highlightthickness=0, bd=0)
        surface.place(x=0, y=0, relwidth=1, relheight=1)

        def draw_surface(_event=None):
            surface.delete("dialog-bg")
            w, h = wrap.winfo_width(), wrap.winfo_height()
            if w <= 2 or h <= 2:
                return
            lift = max(1, int(round(2 * T.scale)))
            radius = max(4, int(round(12 * T.scale)))
            round_rect(surface, 1, 1 + lift, w - 1, h - 1, radius,
                       fill=T.shadow, outline=T.shadow, tags="dialog-bg")
            round_rect(surface, 1, 1, w - 2, h - 1 - lift, radius,
                       fill=T.surface, outline=T.border, tags="dialog-bg")
            surface.tag_lower("dialog-bg")

        wrap.bind("<Configure>", draw_surface, add="+")
        header = tk.Frame(wrap, bg=T.surface)
        header.pack(fill="x", padx=16, pady=(16, 8))
        accent = tk.Canvas(header, width=4, height=16, bg=T.surface,
                           highlightthickness=0, bd=0)
        accent.pack(side="left", padx=(0, 8))
        accent.create_rectangle(0, 2, 3, 14, fill=T.accent, outline="")
        tk.Label(header, text=title, bg=T.surface, fg=T.text,
                 font=(T.f_ui, T.fs_heading, "bold")).pack(side="left")
        # 按钮行先钉底部：Text 默认请求 24 行，反过来 pack 会把按钮挤出窗口
        bar = tk.Frame(wrap, bg=T.surface)
        bar.pack(side="bottom", fill="x", padx=16, pady=(12, 16))
        Button(bar, t("btn_close"), "ghost", top.destroy, width=88, height=30).pack(side="right")
        Button(bar, t("btn_copy_result"), "ghost",
               lambda: self.toast.show(t("msg_copied") % len(body),
                                       "ok" if copy_text(body) else "err"),
               width=104, height=30).pack(side="right", padx=(0, 8))
        if export_cmd:
            Button(bar, t("btn_export_csv"), "primary", export_cmd,
                   width=96, height=30).pack(side="right", padx=(0, 8))
        for label, factory in (extra or []):
            try:
                Button(bar, label, "ghost", factory(top), width=104,
                       height=30).pack(side="right", padx=(0, 8))
            except Exception:
                pass
        tk.Frame(wrap, bg=T.border, height=1).pack(
            side="bottom", fill="x", padx=16, pady=(12, 0))
        txt = tk.Text(wrap, bg=T.surface2, fg=T.text, bd=0, relief="flat", height=1,
                      font=(T.f_ui, T.fs_body) if reading else (T.f_num, T.fs_caption),
                      padx=12, pady=10, wrap="word" if reading else "none",
                      highlightthickness=1, highlightbackground=T.border,
                      highlightcolor=T.accent, insertbackground=T.text)
        if reading:
            ThinScroll(wrap, txt, bg=T.surface).pack(side="right", fill="y", padx=(0, 16))
        txt.pack(fill="both", expand=True, padx=(16, 4) if reading else 16)
        txt.insert("1.0", body)
        txt.configure(state="disabled")
        top.bind("<Escape>", lambda e: top.destroy())
        top.focus_set()
        try:
            dark_titlebar(top, dark=self.st.get("theme", "dark") != "light")
        except Exception:
            pass

    def _enlarge_check(self, e=None):
        """双击/Ctrl+Enter 自检结果：输出常常二十几行，小框看不全。"""
        text = self.txt_check.get("1.0", "end").strip()
        if not text or getattr(self.txt_check, "_ph", True):
            return
        self._text_window(t("card_selfcheck"), text)

    def _enlarge_ocr(self, e=None):
        """打开 OCR 或判读结果的全文阅读窗口。"""
        text = self.txt_ocr.get("1.0", "end").strip()
        if not text or getattr(self.txt_ocr, "_ph", True):
            return
        self._text_window(t("btn_ocr"), text, reading=True)

    def _lang_line_at(self, x, y):
        """指针所在的结果行文本；点到空行或没有 idx 的行返回空串。"""
        try:
            index = self.txt_lang.index("@%d,%d" % (x, y))
            line = self.txt_lang.get(index + " linestart", index + " lineend").strip()
        except Exception:
            return ""
        return line if re.match(r"^\d{6,}\s*\|", line) else ""

    def _lang_row_menu(self, e):
        line = self._lang_line_at(e.x, e.y)
        menu = tk.Menu(self.root, tearoff=0)
        if line:
            menu.add_command(label=t("btn_copy_row"), command=lambda: self._copy_row_text(line, "row"))
            idx = line.split("|", 1)[0].strip()
            menu.add_command(label=t("btn_copy_row_idx"),
                             command=lambda: self._copy_row_text(idx, "idx"))
            menu.add_separator()
        menu.add_command(label=t("btn_lang_read"), command=self._enlarge_lang)
        menu.add_command(label=t("btn_copy_idx"), command=self._copy_lang_idx)
        menu.add_command(label=t("btn_select_all"),
                         command=lambda: self._select_all(self.txt_lang))
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _copy_row_text(self, text, kind):
        """复制结果区的一行（kind="row"）或它的 idx（kind="idx"），完成后报复制了什么。"""
        label = t("msg_copied_row") if kind == "row" else t("msg_copied_row_idx")
        if kind == "row":
            # 结果区给命中词套了【】：那是屏幕上的高亮，贴到单子上就是噪声
            text = text.replace("【", "").replace("】", "")
        if copy_text(text):
            self.toast.show("%s：%s" % (label, shorten(text, 48)), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def _enlarge_lang(self, e=None):
        """在全文窗口里按窗口宽度阅读搜索结果。"""
        text = self.txt_lang.get("1.0", "end").strip()
        if not text or getattr(self.txt_lang, "_ph", True):
            return
        self._text_window(t("card_result"), text, self._export_lang_csv, reading=True)

    def _clear_ledger(self, top=None):
        """清空判读台账：只删统计，不动截图/转写与历史索引。"""
        if not messagebox.askyesno(APP_NAME, t("msg_clear_ledger_confirm")):
            return 0
        n = history.clear_judgments()
        if n < 0:
            # 以前这里借的是「导出失败：clear judgments failed」——清台账失败跟导出无关
            self.toast.show(t("msg_ledger_clear_fail"), "err")
            return -1
        self.toast.show(t("msg_ledger_cleared") % n, "ok")
        if top is not None:
            try:
                top.destroy()
            except Exception:
                pass
        return n

    def _judgment_csv(self, path):
        rows = history.judgment_rows()
        if not rows:
            return 0
        with _csv_writer(path) as writer:
            writer.writerow(["idx", "问题类型", "细节", "时间"])
            for idx, issue_type, detail, created in rows:
                writer.writerow([idx, issue_type, detail or "",
                                 time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(created or 0))])
        return len(rows)

    def _export_judgment_csv(self):
        path = self._export_path("judgments")
        try:
            n = self._judgment_csv(path)
        except Exception as e:
            self.toast.show(self._export_err(e), "err")
            return
        if not n:
            self.toast.show(tr("还没有判读记录，先跑一次校验/扫描"), "warn")
            return
        self.toast.show(t("msg_exported_n_path") % (n, path), "ok")

    def _lang_export_tag(self):
        """导出文件名里带上「这次是哪份结果」：关键词 + 只看缺译。

        不写清楚就会出现同一个目录里两份 `lang_search_20261211_093000.csv`，
        一份是全部命中、一份只看缺译，事后分不出来；关键词也一样要能看出来。
        """
        tag = ""
        words = getattr(self, "_lang_words", ()) or ()
        if words:
            part = re.sub(r"[^\w\-]+", "_", "_".join(words))[:24].strip("_")
            if part:
                tag += "_" + part
        if getattr(self, "_lang_only", False):
            tag += "_missing"
        return tag

    def _export_lang_csv(self):
        if not getattr(self, "_lang_rows", None):
            self.toast.show(tr("先搜索"), "warn")
            return
        # 导出应是「这次搜索的全部命中」，而不是屏幕上已加载的那一页：
        # 界面上是 200 条一页、按了「加载更多」才有下一页，导出却只给 200 条会很坑
        try:
            rows = self._lang_all_rows(cap=LANG_EXPORT_CAP + 1)
        except Exception as exc:
            self.toast.show(t("msg_query_fail") % exc, "err")
            return
        if not rows:
            self.toast.show(t("msg_lang_no_hit") % " ".join(self._lang_words), "warn")
            return
        truncated = len(rows) > LANG_EXPORT_CAP
        if truncated:
            rows = rows[:LANG_EXPORT_CAP]
        path = self._export_path("lang_search" + self._lang_export_tag())
        try:
            with _csv_writer(path) as writer:
                writer.writerow(["idx", "key", "zh", "en"])
                for idx, key, zh, en in rows:
                    writer.writerow([idx, key, zh or "", en or ""])
            if truncated:
                self.toast.show(t("msg_export_truncated") % LANG_EXPORT_CAP, "warn")
            else:
                # 只说路径看不出导了多少条：配合「只看缺译」，条数本身就是结论
                self.toast.show(t("msg_exported_rows") % (len(rows), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _lang_all_rows(self, cap=None):
        """一次限量查询，避免把数据库更新前后的结果拼进同一次导出。"""
        if not getattr(self, "_lang_db", None):
            return []
        return self._lang_page(0, cap or LANG_EXPORT_CAP)

    def _export_scan_csv(self):
        results = getattr(self, "_scan_results", None)
        if not results:
            self.toast.show(tr("先跑一次全量扫描"), "warn")
            return
        path = self._export_path("term_scan")
        try:
            with _csv_writer(path) as writer:
                writer.writerow(["idx", "en", "可疑词", "标准中文"])
                written = 0
                for idx, en, sus in results:
                    for word, zh in sus:
                        writer.writerow([idx, en, word, zh])
                        written += 1
            # 按可疑词展开：报「写了多少行」比报「多少条」更接近用户看到的表
            stale = ""
            src_db = getattr(self, "_scan_db", None)
            now_db = self.st.get("langpack_db", "")
            if src_db and now_db and src_db != now_db:
                stale = t("msg_scan_stale") % (shorten(os.path.basename(src_db), 30),
                                               shorten(os.path.basename(now_db), 30))
            if stale:
                self.toast.show("%s · %s" % (t("msg_exported_n_path") % (written, path),
                                             stale), "warn")
            else:
                self.toast.show(t("msg_exported_n_path") % (written, path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _export_match_csv(self):
        results = getattr(self, "_match_results", None)
        if not results:
            self.toast.show(tr("先跑一次「匹配语言包」"), "warn")
            return
        # 原来直接写安装目录：打包后装在 Program Files 下没有写权限，
        # 点导出只会弹「失败」。这里改成让用户自己选位置，默认落输出目录
        default = os.path.join(self.out_root,
                               "match_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
        path = filedialog.asksaveasfilename(
            title=t("btn_export_match"), defaultextension=".csv",
            initialfile=os.path.basename(default), initialdir=self.out_root,
            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with _csv_writer(path, replace_existing=True) as writer:
                writer.writerow(["OCR文本", "idx", "en", "得分", "术语可疑"])
                for line, idx, en, sc, term_bad in results:
                    writer.writerow([line, idx, en, "%.2f" % sc, "、".join(term_bad)])
            self.toast.show(t("msg_exported_n_path") % (len(results), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _export_lang_update_csv(self):
        """把匹配结果导出成「语言包更新建议」CSV（idx + 建议 en + 差异），供外部工具导入。"""
        results = getattr(self, "_match_results", None)
        if not results:
            self.toast.show(tr("先跑一次「匹配语言包」"), "warn")
            return
        rows = [(idx, en, line) for line, idx, en, sc, _tb in results if idx]
        if not rows:
            self.toast.show(tr("没有匹配成功的条目"), "warn")
            return
        default = os.path.join(self.out_root,
                               "lang_update_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
        path = filedialog.asksaveasfilename(
            title=t("btn_export_update"), defaultextension=".csv",
            initialfile=os.path.basename(default), initialdir=self.out_root,
            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with _csv_writer(path, replace_existing=True) as writer:
                writer.writerow(["idx", "语言包 en", "OCR/转写建议", "差异"])
                for idx, en, line in rows:
                    difference = word_diff(normalize_quotes(line), normalize_quotes(en))
                    writer.writerow([idx, en, line, difference])
            self.toast.show(t("msg_exported_n_path") % (len(rows), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _scan_worker(self):
        try:
            import terminology
            db = self.st.get("langpack_db", "")
            if not db or not os.path.exists(db):
                self.q.put(("toast", (self._langdb_problem_message(), "err")))
                return
            terms = terminology.load_terms()
            warn = getattr(terminology, "LAST_FETCH_ERROR", "")
            if warn:
                # 与「刷新术语表」同一套：原始中文错误只进 failures.log，
                # 日志框与弹窗都按当前语言说（以前英日韩界面会弹一整句简中）
                if getattr(terminology, "LAST_FETCH_ERROR_CODE", "") != "need_token":
                    append_failure_log(log_dir(), "terms", warn)
                message = self._term_warn_text(
                    getattr(terminology, "LAST_FETCH_ERROR_CODE", ""))
                self.q.put(("log_lang", message))
                self.q.put(("toast", (message, "err")))
            self.q.put(("log_lang", tr("全量扫描中（%d 条术语）…") % len(terms)))

            def prog(a, b):
                self.q.put(("progress", "log_lang", int(a * 100 / max(1, b))))
            results = terminology.scan_all_terms(terms, db, progress=prog)
            lines, rows = [], []
            for idx, en, sus in results:
                s = "、".join("%s→%s" % (w, z) for w, z in sus)
                lines.append((idx, "%s | %s: %s" % (en[:70], t("status_suspect"), s)))
                for w, z in sus:
                    rows.append((idx, "术语", "%s→%s" % (w, z)))
            # 一次事务写完：逐条写要 10ms/条，上千条就是几十秒白等
            written = history.add_judgments(rows)
            self._hist_check_write()
            shown = lines[:300]
            head = t("msg_scan_summary") % (len(results), written, len(terms))
            if len(lines) > len(shown):
                head += "\n" + (t("msg_scan_truncated") % (len(shown), len(lines)))
            self.q.put(("lang_report", (head, shown, tr("(无可疑条目)"))))
            self.q.put(("scan_done", (db, results)))
            self.q.put(("toast", (t("msg_scan_done") % len(results), "ok")))
            self.q.put(("info", t("msg_scan_done") % len(results)))
            self.q.put(("status", t("msg_ready")))
        except Exception as e:
            self.q.put(("info", t("msg_ready")))
            # 以前 toast 借用的是「更新失败」：扫描出错时提示去更新，看着莫名其妙
            message = tr("全量扫描失败：%s") % e
            self.q.put(("log_lang", message))
            self.q.put(("toast", (message, "err")))
        finally:
            self._finish_job("scan")

    def _do_quotes_check(self):
        path = self.var_qpath.get().strip()
        prefix = self.var_qprefix.get().strip()
        lang = self.cb_q_lang.get()
        if not path or not prefix:
            self.toast.show(tr("填录音路径和前缀"), "warn")
            return
        self.st["q_prefix"] = prefix
        self._save_now()
        if not os.path.exists(path):
            self.toast.show(t("msg_audio_missing") % shorten(path, 40), "err")
            return
        db = self.st.get("langpack_db", "")
        if not db or not os.path.exists(db):
            self.toast.show(self._langdb_problem_message(), "err")
            return
        if not self._claim_job("quotes", t("btn_quotes_check")):
            return
        self._quote_results = None
        self.lb_lang_info.configure(text=tr("语录体检中…"))
        threading.Thread(target=self._quotes_worker, args=(path, prefix, db, lang), daemon=True).start()

    def _export_quotes_csv(self):
        results = getattr(self, "_quote_results", None)
        if not results:
            self.toast.show(tr("先跑一次语录体检"), "warn")
            return
        # 输入框已改成别的文件/前缀：导出照做，但要说清这份结果来自哪里
        stale = ""
        source = getattr(self, "_quote_source", None)
        if source:
            src_path, src_prefix = source
            try:
                now_path = self.var_qpath.get().strip()
                now_prefix = self.var_qprefix.get().strip()
            except Exception:
                now_path = now_prefix = None
            # 路径框空着（还没选）不算「换了输入」，别给一句莫名的提醒
            if now_path and (now_path != src_path or now_prefix != src_prefix):
                stale = t("msg_quotes_stale") % (shorten(os.path.basename(src_path), 32),
                                                 shorten(os.path.basename(now_path or "-"), 32))
        try:
            path = self._export_path("quotes")
            with _csv_writer(path) as writer:
                writer.writerow(["开始", "结束", "判定", "得分", "idx", "转写文本"])
                for start, end, verdict, score, idx, text in results:
                    writer.writerow(["%.2f" % start, "%.2f" % end, verdict, "%.2f" % score, idx, text])
            if stale:
                self.toast.show("%s · %s" % (t("msg_exported_n_path") % (len(results), path),
                                             stale), "warn")
            else:
                self.toast.show(t("msg_exported_n_path") % (len(results), path), "ok")
        except Exception as exc:
            self.toast.show(self._export_err(exc), "err")

    def _quotes_worker(self, path, prefix, db, lang):
        completed_rows = None
        try:
            audio = decode_16k(path)
            if not len(audio):
                self.q.put(("log_lang", tr("解码失败或无音轨")))
                return
            segs = segment_quotes(audio)
            quotes = load_langpack_quotes(db, prefix)
            self.q.put(("log_lang", t("msg_quotes_summary") %
                        (len(audio) / 16000.0, len(segs), len(quotes), prefix)))
            if not quotes:
                self.q.put(("log_lang", tr("前缀没有匹配到台词，检查前缀是否正确")))
                return
            self.q.put(("log_lang", tr("模型加载中…")))
            lock = getattr(self, "_trans_lock", None)
            if lock is not None:
                lock.acquire()          # 与转写共用同一个模型，不能同时跑
            hit = 0
            results = []
            try:
                m = self._get_model()
                for k, (s, e) in enumerate(segs, 1):
                    clip = audio[int(s * 16000):int(e * 16000)]
                    if len(clip) < int(0.2 * 16000):
                        continue
                    peak = float(np.abs(clip).max()) or 1.0
                    clip = clip / peak * 0.9
                    out, _ = m.transcribe(clip, language=lang, beam_size=8, vad_filter=False,
                                          condition_on_previous_text=False, temperature=0.0)
                    text = " ".join(x.text.strip() for x in out).strip()
                    n = normalize_quotes(text)
                    ranked = sorted(((score_quotes(n, normalize_quotes(en)), idx, en)
                                     for idx, _zh, en in quotes), reverse=True)[:3]
                    best = ranked[0] if ranked else (0.0, "", "")
                    verdict = ("一致" if best[0] >= 0.55 else
                               ("部分" if best[0] >= 0.3 else ("存疑" if text else "无匹配")))
                    if verdict == "一致":
                        hit += 1
                    results.append((s, e, verdict, best[0], best[1] or "", text))
                    self.q.put(("log_lang", "[%2d] %5.2f-%5.2f %s %.2f %s | %s" % (
                        k, s, e, quote_verdict_label(verdict), best[0], best[1] or "-",
                        text[:80])))
            finally:
                if lock is not None:
                    try:
                        lock.release()
                    except Exception:
                        pass
            completed_rows = results
            self.q.put(("log_lang", t("msg_quotes_done") % (hit, len(segs))))
            self.q.put(("toast", (tr("语录体检完成"), "ok")))
        except Exception as e:
            self.q.put(("log_lang", t("msg_quotes_fail") % e))
            self.q.put(("toast", (t("msg_quotes_fail") % e, "err")))
        finally:
            # 带上「这份结果来自哪个文件/前缀」：换了输入还在导出旧结论是最容易误判的
            self.q.put(("quotes_done", (path, prefix, completed_rows)))

    # ---------- 历史页 ----------
    def _page_history(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["history"] = p

        gap = round(8 * T.scale)
        filters = Card(p, padding=12, prominent=True)
        filters.pack(fill="x")
        row = tk.Frame(filters.inner, bg=T.surface)
        row.pack(fill="x")
        self.var_hist = tk.StringVar()
        ent = tk.Entry(row, textvariable=self.var_hist, bg=T.surface2, fg=T.text,
                       insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_body),
                       highlightthickness=1, highlightbackground=T.border,
                       highlightcolor=T.accent)
        ent.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        ent.bind("<Return>", lambda e: self._do_history_search())

        def filter_choice(values):
            combo = ttk.Combobox(row, values=values, state="readonly")
            font = tkfont.Font(root=self.root, font=combo.cget("font") or "TkDefaultFont")
            unit = max(1, font.measure("0"))
            combo.configure(width=max(8, math.ceil(max(map(font.measure, values)) / unit) + 1))
            combo.current(0)
            combo.pack(side="left", padx=(0, gap))
            combo.bind("<<ComboboxSelected>>", lambda e: self._do_history_search())
            return combo

        self.cb_hist_kind = filter_choice(
            [t("label_all"), t("nav_shot"), t("nav_audio"), t("nav_screen")])
        self.cb_hist_order = filter_choice(
            [t("label_sort_time"), t("label_sort_size"), t("label_sort_name")])
        Button(row, t("btn_search"), "primary", self._do_history_search, width=88,
               height=34, icon=I_SEARCH).pack(side="left")
        Button(row, t("btn_clear_filters"), "ghost", self._clear_hist_filters,
               width=104, height=34).pack(side="left", padx=(gap, 0))
        # 日期单独一行：和搜索框、两个下拉、按钮挤在一行时，窗口宽度 1000 会把
        # 结束日期挤出卡片外（实测只能看到起始日期的输入框）
        row2 = tk.Frame(filters.inner, bg=T.surface)
        row2.pack(fill="x", pady=(gap, 0))
        self.var_hist_from = tk.StringVar()
        ent_from = tk.Entry(row2, textvariable=self.var_hist_from, width=10, bg=T.surface2, fg=T.text,
                            insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                            highlightthickness=1, highlightbackground=T.border)
        ent_from.pack(side="left", padx=(0, 2), ipady=3)
        ent_from.bind("<Return>", lambda e: self._do_history_search())
        tk.Label(row2, text="~", bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.var_hist_to = tk.StringVar()
        ent_to = tk.Entry(row2, textvariable=self.var_hist_to, width=10, bg=T.surface2, fg=T.text,
                          insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                          highlightthickness=1, highlightbackground=T.border)
        ent_to.pack(side="left", padx=(2, 0), ipady=3)
        ent_to.bind("<Return>", lambda e: self._do_history_search())
        tk.Label(row2, text=t("label_date_fmt"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=6)
        tk.Label(row2, text=t("hist_date_hint"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left")
        # 查「今天的截图」要手敲两遍日期：给一个快捷下拉（当菜单用，选完回到首项）
        self.cb_hist_quick = ttk.Combobox(
            row2, values=[t("hist_quick_menu"), t("hist_quick_today"),
                          t("hist_quick_yesterday"), t("hist_quick_week")],
            state="readonly", width=9)
        self.cb_hist_quick.current(0)
        self.cb_hist_quick.pack(side="left", padx=(6, 0))
        self.cb_hist_quick.bind("<<ComboboxSelected>>", self._on_hist_quick)
        # 只看失效：清理前先看清有哪些（清完就无从对照了）
        self.sw_hist_missing = Switch(row2, False, bg=T.surface,
                                      command=lambda v: self._do_history_search())
        self.sw_hist_missing.pack(side="right", padx=(8, 0))
        tk.Label(row2, text=t("label_hist_missing_only"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_caption)).pack(side="right")
        c2 = Card(p, padding=12)
        c2.pack(fill="both", expand=True, pady=round(10 * T.scale))
        # 先留出两排操作和选中详情，结果列表再占用剩余高度。
        brow = tk.Frame(c2.inner, bg=T.surface)
        brow.pack(side="bottom", fill="x", pady=(6, 0))
        tk.Label(brow, text=t("hist_hint_open"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption), anchor="w", width=1).pack(side="left", fill="x", expand=True)
        Button(brow, t("btn_clear_all"), "ghost", self._clear_all_hist, width=96,
               height=30).pack(side="right")
        self.btn_hist_clean = Button(brow, t("btn_clean_missing"), "ghost",
                                     self._clean_missing, width=96, height=30)
        self.btn_hist_clean.pack(side="right", padx=(8, 0))
        # 清理只删索引、不动文件：换回清理前的库，那些截图/录音又能搜到
        self.btn_hist_restore = Button(brow, t("btn_restore_history"), "ghost",
                                       self._restore_history, width=110, height=30)
        self.btn_hist_restore.pack(side="right", padx=(8, 0))
        self._sync_hist_restore()
        Button(brow, t("btn_prune_old"), "ghost", self._prune_old_history, width=100,
               height=30).pack(side="right", padx=(8, 0))
        Button(brow, t("btn_export_csv"), "ghost", self._export_hist_csv, width=96,
               height=30).pack(side="right", padx=(8, 0))

        arow = tk.Frame(c2.inner, bg=T.surface)
        arow.pack(side="bottom", fill="x", pady=(gap, 0))
        Button(arow, t("btn_open_dir"), "ghost", self._open_hist_dir, width=118,
               height=30, icon=I_FOLDER).pack(side="right")
        Button(arow, t("btn_open_file"), "ghost", self._open_hist_selected, width=96,
               height=30).pack(side="right", padx=(8, 0))
        Button(arow, t("btn_copy_path"), "ghost", self._copy_hist_path, width=96,
               height=30).pack(side="right", padx=(8, 0))
        Button(arow, t("btn_copy_content"), "ghost", self._copy_hist_text, width=96,
               height=30).pack(side="right", padx=(8, 0))
        Button(arow, t("btn_preview"), "ghost", self._preview_hist, width=96,
               height=30).pack(side="right", padx=(8, 0))

        self.lb_hist_sel = tk.Label(c2.inner, text="", bg=T.surface, fg=T.dim,
                                    font=(T.f_num, T.fs_caption), anchor="w", justify="left",
                                    padx=0, pady=0)
        self.lb_hist_sel.pack(side="bottom", fill="x", pady=(gap, 0))

        def wrap_selection(event):
            if event.width > 1 and int(self.lb_hist_sel.cget("wraplength")) != event.width:
                self.lb_hist_sel.configure(wraplength=event.width)

        c2.inner.bind("<Configure>", wrap_selection, add="+")

        summary = tk.Frame(c2.inner, bg=T.surface)
        summary.pack(fill="x", pady=(0, gap))
        overview = tk.Frame(summary, bg=T.surface)
        overview.pack(side="left", fill="x", expand=True)
        heading = tk.Frame(overview, bg=T.surface)
        heading.pack(fill="x")
        tk.Label(heading, text=t("card_result"), bg=T.surface, fg=T.text,
                 font=(T.f_ui, T.fs_heading, "bold"), padx=0, pady=0).pack(side="left")
        self.lb_hist_info = tk.Label(heading, text="", bg=T.surface, fg=T.dim,
                                     font=(T.f_ui, T.fs_label), anchor="w", padx=0, pady=0)
        self.lb_hist_info.pack(side="left", fill="x", expand=True, padx=(gap, 0))
        stats = tk.Frame(overview, bg=T.surface)
        stats.pack(fill="x", pady=(round(3 * T.scale), 0))
        tk.Label(stats, text=t("card_stats"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption, "bold"), padx=0, pady=0).pack(side="left")
        self.lb_hist_stats = tk.Label(stats, text="", bg=T.surface, fg=T.dim2,
                                      font=(T.f_ui, T.fs_caption), anchor="w", padx=0, pady=0)
        self.lb_hist_stats.pack(side="left", fill="x", expand=True, padx=(gap, 0))
        self.btn_hist_more = Button(summary, t("btn_load_more"), "ghost",
                                    self._load_more_hist, width=96, height=28)

        self.hist_list_host = tk.Frame(c2.inner, bg=T.surface2,
                                       highlightbackground=T.border, highlightthickness=1)
        self.hist_list_host.pack(fill="both", expand=True)
        self.lb_hist = tk.Listbox(self.hist_list_host, bg=T.surface2, fg=T.text, bd=0,
                                  relief="flat", font=(T.f_ui, T.fs_body),
                                  selectbackground=T.accent, selectforeground=T.on_accent,
                                  activestyle="none", selectborderwidth=0,
                                  exportselection=False, highlightthickness=0)
        self.lb_hist.pack(side="left", fill="both", expand=True)
        self.hist_scroll = ThinScroll(self.hist_list_host, self.lb_hist, bg=T.surface2)
        self.hist_scroll.pack(side="right", fill="y", padx=(2, 4), pady=4)
        self.hist_empty_overlay, self.lb_hist_empty, self.lb_hist_empty_hint = (
            self._create_list_empty_state(
                self.hist_list_host, I_HISTORY, t("empty_hist_title"),
                t("empty_hist_hint")))
        self._hist_hover_row = None
        self.lb_hist.bind("<<ListboxSelect>>", self._hist_sel_changed)
        self.lb_hist.bind("<Return>", self._open_hist_selected)
        # Delete 删选中那件（函数自带确认弹窗与派生物清单），整理产物不用每次右键
        self.lb_hist.bind("<Delete>", self._delete_hist_key)
        self.lb_hist.bind("<Double-Button-1>", self._open_hist_selected)
        self.lb_hist.bind("<Button-3>", self._hist_menu)
        self.lb_hist.bind("<Motion>", self._hist_row_hover, add="+")
        self.lb_hist.bind("<Leave>", self._hist_row_leave, add="+")

        self._hist_paths = []
        self._hist_texts = []
        self._hist_flt = None
        self._hist_cursor = None
        self._hist_total = 0
        self._refresh_hist_stats()
        self._do_history_search()

    def _hist_check_write(self):
        """写库失败时提示一次：记录悄悄丢了比报错更糟。"""
        try:
            err = history.take_write_error()
        except Exception:
            err = ""
        if err:
            # 可能来自后台线程（转写/监听目录），统一交给界面队列
            self.q.put(("toast", (t("msg_hist_write_fail") % shorten(err, 70), "err")))
        return not err

    def _hist_add(self, kind, path, text=""):
        ok = history.add(kind, path, text)
        self._hist_check_write()
        return ok

    def _hist_update_text(self, path, text):
        ok = history.update_text(path, text)
        self._hist_check_write()
        return ok

    def _refresh_video_history(self, previous=None, final=None):
        if not self._video_history_dirty:
            return
        self._video_history_dirty = False
        selected = self._hist_selected_path(quiet=True)
        self._refresh_hist_stats()
        self._do_history_search()
        if selected == previous and selected not in self._hist_paths:
            selected = final
        if selected in self._hist_paths:
            row = self._hist_paths.index(selected)
            self.lb_hist.selection_set(row)
            self.lb_hist.see(row)
            self._hist_sel_changed()

    def _refresh_hist_stats(self):
        try:
            d, total = history.stats()
            names = {"shot": t("nav_shot"), "audio": t("nav_audio"),
                     "screen": t("nav_screen"), "video": t("nav_screen")}
            # 老库的 screen 与新库的 video 都是录屏：计数合成一项，别显示两段「录屏」
            merged = {}
            for k, (n, sz) in d.items():
                key = "video" if k in ("video", "screen") else k
                old_n, old_sz = merged.get(key, (0, 0))
                merged[key] = (old_n + n, old_sz + sz)
            parts = ["%s %d" % (names.get(k, k), n) for k, (n, _sz) in sorted(merged.items())]
            self.lb_hist_stats.configure(
                text=t("msg_hist_stats") % (total[0], human_size(total[1]), " · ".join(parts) or "—")
                + "  ·  " + tr("今日 %d") % history.today_count())
            repair = getattr(history, "take_repair", lambda: "")()
            if repair:
                # 索引曾经坏过、已重建：不提示的话用户会以为历史记录「自己没了」
                self.toast.show(repair, "warn")
        except Exception as e:
            self.lb_hist_stats.configure(text=tr("历史索引读取失败：%s") % e)

    def _clean_missing(self):
        # 「只看失效」打开时只清理当前筛选列出的条目：用户看到什么就清什么，
        # 不会顺手删掉筛选外的失效记录
        subset = None
        try:
            missing_only = self.sw_hist_missing.get()
        except Exception as exc:
            self.toast.show(t("msg_query_fail") % exc, "err")
            return
        if missing_only:
            flt = self._hist_filters()
            if flt is None:
                return
            rows = self._current_hist_missing_rows(flt, "msg_hist_search_before_clean")
            if rows is None:
                return
            subset = [row[1] for row in rows]
        # 清理前先说清楚范围与条数：只删索引、不动文件，但用户有权先知道会删几条
        try:
            confirmed = history.missing_entries(subset)
        except Exception as exc:
            self.toast.show(t("msg_query_fail") % exc, "err")
            return
        pending = len(confirmed)
        if not pending:
            self.toast.show(t("msg_clean_none"), "warn")
            return
        ask = (t("msg_clean_confirm_filtered") % pending if subset is not None
               else t("msg_clean_confirm") % pending)
        if not messagebox.askyesno(APP_NAME, ask):
            return
        try:
            n = history.delete_confirmed_missing(confirmed)
        except Exception as exc:
            self.toast.show(t("msg_clean_failed") % exc, "err")
            return
        if not n:
            self.toast.show(t("msg_clean_none"), "warn")
            self._refresh_hist_stats()
            self._do_history_search()
            return
        if subset is not None:
            msg = t("msg_clean_done_filtered") % n
        else:
            msg = t("msg_clean_done") % n
        self.toast.show(msg, "ok")
        self._refresh_hist_stats()
        self._do_history_search()
        # 清理前已整库备份：「恢复上次清理」按钮随之可用
        self._sync_hist_restore()

    def _clear_all_hist(self):
        if not messagebox.askyesno(APP_NAME, t("msg_clear_all_confirm")):
            return
        try:
            removed = history.delete_all()
        except Exception as exc:
            self.toast.show(t("msg_clean_failed") % exc, "err")
            return
        if not removed:
            self.toast.show(tr("没有历史记录"), "warn")
            return
        self.toast.show(t("msg_clear_all_done") % removed, "ok")
        self._refresh_hist_stats()
        self._do_history_search()
        # 清空也会先整库备份：按钮随之变成「可撤销」
        self._sync_hist_restore()

    @staticmethod
    def _hist_kind_value(label):
        """历史页的类型下拉标签 → 索引里的 kind（「全部」返回 None）。"""
        for kind, key in (("shot", "nav_shot"), ("audio", "nav_audio"),
                          ("video", "nav_screen")):
            if label == t(key):
                return kind
        return None

    def _prune_days(self, raw):
        """把输入框里的天数变成整数；不合法就提示并返回 None（0/空/字母都不算）。"""
        try:
            days = int(str(raw).strip())
        except Exception:
            days = 0
        if days < 1:
            self.toast.show(t("msg_prune_bad_days"), "warn")
            return None
        return days

    def _prune_preview(self, days, kind):
        """预览会清理多少条旧索引；出错返回 -1（已提示）。

        这里**不吃**历史页那个「只看失效」开关：按天数清理只数过期记录，
        失效记录归「清理失效」按钮管。以前顺手把开关传进去，开着开关时
        「保留最近 30 天」会连今天刚失效的记录一起删。
        """
        try:
            return history.prune(days, dry_run=True, kind=kind)
        except Exception as exc:
            self.toast.show(t("msg_prune_preview_failed") % exc, "err")
            return -1

    def _prune_apply(self, days, kind):
        """真清理：只删索引、不动文件；清理前 prune() 会整库备份。返回条数或 -1。"""
        try:
            removed = history.prune(days, kind=kind)
        except Exception as exc:
            self.toast.show(t("msg_prune_apply_failed") % exc, "err")
            return -1
        self._refresh_hist_stats()
        self._do_history_search()
        self._sync_hist_restore()
        return removed

    def _prune_old_history(self):
        """按「保留最近 N 天」清理旧索引。命令行 --prune-history 一直有，界面一直没有。"""
        top = tk.Toplevel(self.root)
        top.withdraw()
        top.title(t("dlg_prune_title"))
        top.configure(bg=T.bg)
        box = tk.Frame(top, bg=T.bg)
        box.pack(fill="both", expand=True, padx=16, pady=14)

        row = tk.Frame(box, bg=T.bg)
        row.pack(fill="x")
        tk.Label(row, text=t("label_prune_keep"), bg=T.bg, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        var_days = tk.StringVar(value="30")
        ent = tk.Entry(row, textvariable=var_days, width=6, bg=T.surface2, fg=T.text,
                       insertbackground=T.text, relief="flat", bd=0,
                       font=(T.f_ui, T.fs_label), highlightthickness=1,
                       highlightbackground=T.border)
        ent.pack(side="left", padx=8, ipady=3)
        tk.Label(row, text=t("label_prune_days"), bg=T.bg, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")

        row2 = tk.Frame(box, bg=T.bg)
        row2.pack(fill="x", pady=(10, 0))
        tk.Label(row2, text=t("label_prune_kind"), bg=T.bg, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        kinds = [t("label_all"), t("nav_shot"), t("nav_audio"), t("nav_screen")]
        cb = ttk.Combobox(row2, values=kinds, state="readonly")
        cb.current(0)
        cb.pack(side="left", padx=8)

        hint = tk.Label(box, text=t("hint_prune_old"), bg=T.bg, fg=T.dim2,
                        font=(T.f_ui, T.fs_caption), wraplength=380, justify="left")
        hint.pack(fill="x", pady=(10, 0))
        lb_preview = tk.Label(box, text="", bg=T.bg, fg=T.text,
                              font=(T.f_ui, T.fs_label), anchor="w")
        lb_preview.pack(fill="x", pady=(8, 0))

        def read_days():
            return self._prune_days(var_days.get())

        def preview():
            days = read_days()
            if days is None:
                return None
            n = self._prune_preview(days, self._hist_kind_value(cb.get()))
            if n >= 0:
                lb_preview.configure(text=t("msg_prune_preview") % (days, n))
            return n

        def apply():
            days = read_days()
            if days is None:
                return
            kind = self._hist_kind_value(cb.get())
            n = self._prune_preview(days, kind)
            if n < 0:
                return
            if not n:
                self.toast.show(t("msg_prune_none") % days, "warn")
                lb_preview.configure(text=t("msg_prune_preview") % (days, 0))
                return
            if not messagebox.askyesno(APP_NAME, t("msg_prune_confirm") % (days, n)):
                return
            removed = self._prune_apply(days, kind)
            if removed >= 0:
                self.toast.show(t("msg_prune_done") % removed, "ok")
                top.destroy()

        foot = tk.Frame(box, bg=T.bg)
        foot.pack(fill="x", pady=(14, 0))
        Button(foot, t("btn_close"), "ghost", top.destroy, width=82, height=30).pack(side="right")
        Button(foot, t("btn_prune_now"), "primary", apply, width=100, height=30).pack(
            side="right", padx=(0, 8))
        Button(foot, t("btn_preview"), "ghost", preview, width=82, height=30).pack(
            side="right", padx=(0, 8))

        ent.focus_set()
        top.bind("<Escape>", lambda e: top.destroy())
        top.transient(self.root)
        top.resizable(False, False)
        top.update_idletasks()
        top.deiconify()
        try:
            top.grab_set()
        except Exception:
            pass
        return top

    def _sync_hist_restore(self):
        """有备份才可点「恢复上次清理」：没有时置灰，别让人点了才发现没得退。"""
        btn = getattr(self, "btn_hist_restore", None)
        if btn is None:
            return
        try:
            path, _stamp = history.last_backup()
            btn.configure_state("normal" if path else "disabled")
        except Exception:
            pass

    def _restore_history(self):
        """撤销上一次历史清理：换回清理前那份 history.db 备份。"""
        try:
            path, stamp = history.last_backup()
        except Exception as exc:
            self.toast.show(t("msg_hist_restore_fail") % exc, "err")
            return
        if not path:
            self.toast.show(t("msg_hist_restore_none"), "warn")
            self._sync_hist_restore()
            return
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp or 0))
        if not messagebox.askyesno(APP_NAME, t("msg_hist_restore_confirm") % when):
            return
        try:
            restored, used, before = history.restore_backup(path)
        except Exception as exc:
            self.toast.show(t("msg_hist_restore_fail") % exc, "err")
            return
        self._refresh_hist_stats()
        self._do_history_search()
        self._sync_hist_restore()
        self.toast.show(t("msg_hist_restored") % (restored, before), "ok")
        self.status(t("msg_hist_restored") % (restored, before))

    def _hist_selected_path(self, quiet=False):
        sel = self.lb_hist.curselection()
        if not sel:
            if not quiet:
                self.toast.show(t("msg_hist_select"), "warn")
            return None
        idx = sel[0]
        if idx >= len(self._hist_paths):
            return None
        return self._hist_paths[idx]

    def _hist_sel_changed(self, _=None):
        self._style_hist_rows()
        path = self._hist_selected_path(quiet=True)
        if not path:
            self.lb_hist_sel.configure(text="")
            return
        mark = "  " + t("hist_missing") if is_path_confirmed_missing(path) else ""
        preview = ""
        sel = self.lb_hist.curselection()
        if sel:
            texts = getattr(self, "_hist_texts", [])
            idx = sel[0]
            if idx < len(texts) and texts[idx]:
                one = texts[idx].replace("\n", " ").strip()
                one = one[:60] + chr(8230) if len(one) > 60 else one
                try:
                    words = [w for w in (self.var_hist.get() or '').split() if w]
                except Exception:
                    words = []
                preview = "  |  " + mark_matches(one, words)
        self.lb_hist_sel.configure(text=shorten(path, 72) + mark + preview)

    @staticmethod
    def _hist_quick_range(label, today=None):
        """快捷日期 → (起, 止)；认不出来返回 None。"""
        from datetime import date as _date, timedelta as _td
        today = today or _date.today()
        if label == t("hist_quick_today"):
            return today, today
        if label == t("hist_quick_yesterday"):
            day = today - _td(days=1)
            return day, day
        if label == t("hist_quick_week"):
            return today - _td(days=6), today
        return None

    def _on_hist_quick(self, _event=None):
        try:
            label = self.cb_hist_quick.get()
        except Exception:
            return
        rng = self._hist_quick_range(label)
        try:
            self.cb_hist_quick.current(0)     # 选完回到「快捷日期」，当菜单用
        except Exception:
            pass
        if rng is None:
            return
        start, end = rng
        self.var_hist_from.set(start.strftime("%Y-%m-%d"))
        self.var_hist_to.set(end.strftime("%Y-%m-%d"))
        self._do_history_search()

    def _hist_filters(self, quiet=False):
        """收集历史页当前筛选条件。日期不合法/区间反了就提示并返回 None。

        以前这里 `except: pass`，输入 2026-13-45 会被静默忽略、结果看起来
        像没筛选，用户会以为“这一天真没记录”。
        """
        q = self.var_hist.get().strip()
        sel = self.cb_hist_kind.get()
        kind = None
        for k, lbl in (("shot", t("nav_shot")), ("audio", t("nav_audio")),
                       ("video", t("nav_screen")), ("screen", t("nav_screen"))):
            if sel == lbl:
                kind = k
                break
        date_from, date_to, err = parse_date_range(self.var_hist_from.get(),
                                                   self.var_hist_to.get())
        if err and not quiet:
            if err == "reversed":
                self.toast.show(t("msg_date_reversed"), "warn")
            else:
                bad = self.var_hist_from.get().strip() if err == "bad_from" else self.var_hist_to.get().strip()
                self.toast.show(t("msg_date_bad") % shorten(bad, 20), "warn")
        order = {t("label_sort_size"): "size",
                 t("label_sort_name"): "name"}.get(self.cb_hist_order.get(), "created")
        return None if err else (q, kind, date_from, date_to, order)

    def _current_hist_missing_rows(self, flt, retry_message):
        if flt == self._hist_flt:
            if self._hist_missing_pending:
                self.toast.show(t("msg_hist_checking") % self._hist_missing_pending, "warn")
                return None
            if self._hist_missing_rows is not None:
                return self._hist_missing_rows
        self.toast.show(t(retry_message), "warn")
        return None

    def _clear_hist_filters(self):
        self.var_hist.set("")
        self.var_hist_from.set("")
        self.var_hist_to.set("")
        self.cb_hist_kind.set(t("label_all"))
        self.cb_hist_order.set(t("label_sort_time"))
        if getattr(self, "sw_hist_missing", None) is not None:
            self.sw_hist_missing.set(False)
        self._do_history_search()

    def _hist_append(self, rows, *, known_missing=False):
        kinds = {"shot": t("nav_shot"), "audio": t("nav_audio"),
                 "video": t("nav_screen"), "screen": t("nav_screen")}
        gone = t("hist_missing").strip()
        for rkind, path, name, size, text, created in rows:
            when = time.strftime("%m-%d %H:%M", time.localtime(created))
            kind = kinds.get(rkind, rkind)
            missing = known_missing or is_path_confirmed_missing(path)
            # 把类型和失效提示留在行首，长文件名裁切时也能辨认。
            label = f"{kind}  {gone}" if missing else kind
            self.lb_hist.insert("end", f"  {label}   ·   {when}   ·   {human_size(size or 0)}   ·   {name}")
            self._hist_paths.append(path)
            self._hist_texts.append(text or "")
        self._style_hist_rows()

    def _hist_info(self, total):
        shown = len(self._hist_paths)
        try:
            missing_only = bool(self.sw_hist_missing.get())
        except Exception:
            missing_only = False
        if missing_only:
            # 「只看失效」时条数就是失效数，写「N 条匹配」会让人误以为是全库
            msg = t("hist_missing_count") % shown
            if self._hist_missing_scan_capped:
                msg += "  ·  " + t("hist_missing_scan_capped") % HIST_MISSING_SCAN
        elif total > shown:
            msg = t("hist_match_total") % (total, shown)
        else:
            msg = t("hist_match_count") % shown
        try:
            # 按钮文案跟着范围变：全库清理 vs 只清理当前列出的这批
            self.btn_hist_clean.set_text(
                t("btn_clean_missing_filtered") if missing_only
                else t("btn_clean_missing"))
        except Exception:
            pass
        q, kind, date_from, date_to, order = self._hist_flt or ("", None, None, None, "")
        if q or kind or date_from or date_to:
            msg += "  ·  " + t("hist_filtered")
        self.lb_hist_info.configure(text=msg)
        # 还有下一页就露出「加载更多」，翻到底就收起
        if not missing_only and self._hist_cursor is not None:
            if not self.btn_hist_more.winfo_manager():
                self.btn_hist_more.pack(side="right")
        else:
            self.btn_hist_more.pack_forget()

    def _do_history_search(self):
        flt = self._hist_filters()
        if flt is None:
            return
        seq = getattr(self, "_hist_missing_seq", 0) + 1
        self._hist_missing_seq = seq
        self._hist_flt = flt
        self._hist_cursor = None
        self._hist_missing_rows = None
        self._hist_missing_pending = 0
        self._hist_missing_scan_capped = False
        q, kind, date_from, date_to, order = flt
        missing_only = bool(getattr(self, "sw_hist_missing", None)
                            and self.sw_hist_missing.get())
        if missing_only:
            rows = history.search(q, HIST_MISSING_SCAN + 1, kind, date_from, date_to, order)
            self._hist_missing_scan_capped = len(rows) > HIST_MISSING_SCAN
            if self._hist_missing_scan_capped:
                rows = rows[:HIST_MISSING_SCAN]
            if len(rows) > HIST_MISSING_SYNC:
                # 上千条逐条查文件：网络盘上能把窗口冻住十几秒。
                # 超过阈值就挪到后台，算完从队列回来再填。
                self._hist_total = len(rows)
                self._hist_missing_pending = len(rows)
                self._fill_hist_rows([], missing_only=True)
                self.lb_hist_info.configure(text=t("msg_hist_checking") % len(rows))
                threading.Thread(target=self._hist_missing_worker,
                                 args=(rows, seq), daemon=True).start()
                return
            rows = [row for row in rows if is_path_confirmed_missing(row[1])]
            self._apply_hist_missing(seq, rows)
            return
        rows, self._hist_cursor, self._hist_total = history.search_page(
            q, HIST_PAGE, kind, date_from, date_to, order) or ([], None, 0)
        self._fill_hist_rows(rows)

    def _hist_missing_worker(self, rows, seq):
        """探测失效路径；筛选已变更时不再继续检查或交回旧结果。"""
        missing = []
        try:
            for row in rows:
                if seq != self._hist_missing_seq:
                    return
                if is_path_confirmed_missing(row[1]):
                    missing.append(row)
        except Exception:
            missing = []
        if seq == self._hist_missing_seq:
            self.q.put(("hist_missing_rows", (seq, missing)))

    def _apply_hist_missing(self, seq, rows):
        """后台结果回来：请求已经旧了（用户改了筛选）就直接丢掉。"""
        if seq != getattr(self, "_hist_missing_seq", 0):
            return
        self._hist_missing_rows = rows
        self._hist_missing_pending = 0
        self._hist_total = len(rows)
        self._fill_hist_rows(rows, missing_only=True)

    def _fill_hist_rows(self, rows, missing_only=False):
        self.lb_hist.delete(0, "end")
        self._hist_paths = []
        self._hist_texts = []
        self._hist_hover_row = None
        self._hist_append(rows, known_missing=missing_only)
        self._style_hist_rows()
        self._update_hist_empty_state()
        self._hist_info(self._hist_total)
        try:
            self.lb_hist_sel.configure(text="")
        except Exception:
            pass

    def _load_more_hist(self):
        missing_switch = getattr(self, "sw_hist_missing", None)
        if missing_switch is not None and missing_switch.get():
            return
        flt = getattr(self, "_hist_flt", None)
        if not flt or self._hist_cursor is None:
            return
        q, kind, date_from, date_to, order = flt
        page = history.search_page(q, HIST_PAGE, kind, date_from, date_to, order,
                                   cursor=self._hist_cursor)
        if page is None:
            return
        rows, self._hist_cursor, _total = page
        self._hist_append(rows)
        self._style_hist_rows()
        self._update_hist_empty_state()
        shown = len(self._hist_paths)
        self._hist_total = (shown if self._hist_cursor is None
                            else max(self._hist_total, shown + 1))
        self._hist_info(self._hist_total)

    def _hist_menu_items(self, path, has_text=False):
        """历史页右键菜单项（抽出来方便测试，不用真的弹菜单）。"""
        items = [
            (t("btn_open_file"), lambda: self._open_hist_selected()),
            (t("btn_open_dir"), self._open_hist_dir),
            (t("btn_copy_path"), self._copy_hist_path),
            (t("btn_copy_name"), lambda: self._copy_hist_name(path)),
            (t("btn_copy_row"), self._copy_hist_row),
        ]
        if path.lower().endswith((".png", ".jpg", ".jpeg")):
            items.append((t("btn_preview"), self._preview_hist))
        if has_text:
            items.append((t("btn_copy_content"), self._copy_hist_text))
        items += [(None, None),
                  (t("btn_copy_all_paths") % len(getattr(self, "_hist_paths", []) or []),
                   self._copy_hist_all_paths),
                  (t("btn_remove_from_hist"), self._remove_hist_selected),
                  (t("btn_delete_file"), self._delete_hist_file)]
        return items

    def _hist_menu(self, e):
        """右键：先选中指针下的那一行，再弹出菜单。

        历史页原来没有单条删除：只能「清理失效」（要文件真的没了）或
        「清空全部」。某条记错了、或者不想让它在列表里，只能删文件。
        """
        idx = self.lb_hist.nearest(e.y)
        if idx < 0 or idx >= len(self._hist_paths):
            return
        self.lb_hist.selection_clear(0, "end")
        self.lb_hist.selection_set(idx)
        self.lb_hist.activate(idx)
        path = self._hist_paths[idx]
        texts = getattr(self, "_hist_texts", [])
        has_text = idx < len(texts) and bool(texts[idx])
        menu = tk.Menu(self.root, tearoff=0)
        for label, cmd in self._hist_menu_items(path, has_text):
            if label is None:
                menu.add_separator()
            else:
                menu.add_command(label=label, command=cmd)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _copy_hist_all_paths(self):
        """复制当前列表里的全部路径（换行分隔）：一次贴进脚本或 bug 单。"""
        paths = [p for p in (getattr(self, "_hist_paths", []) or []) if p]
        if not paths:
            self.toast.show(t("msg_no_history_rows"), "warn")
            return
        if copy_text(chr(10).join(paths)):
            self.toast.show(t("msg_copied_paths") % len(paths), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def _copy_hist_row(self):
        """复制列表里这一行的文字（类型 · 时间 · 大小 · 文件名）。

        写日报/bug 单时经常要「哪张图、什么时候、多大」，以前只能复制路径或文件名，
        时间和大小得自己另看。
        """
        try:
            idx = self.lb_hist.curselection()[0]
            row = self.lb_hist.get(idx)
        except (IndexError, tk.TclError):
            self.toast.show(t("msg_pick_row"), "warn")
            return
        text = re.sub(r"\s+", " ", str(row)).strip()
        if not text:
            self.toast.show(t("msg_pick_row"), "warn")
            return
        if copy_text(text):
            self.toast.show("%s：%s" % (t("msg_copied_row"), shorten(text, 48)), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def _remove_hist_selected(self):
        """只从历史索引里移除这一条，文件不动。"""
        path = self._hist_selected_path()
        if not path:
            return
        name = os.path.basename(path)
        try:
            removed = history.delete_by_path(path, strict=True)
        except Exception as exc:
            self.toast.show(t("msg_clean_failed") % exc, "err")
            return
        self._refresh_hist_stats()
        self._do_history_search()
        if not removed:
            self.toast.show(t("msg_hist_entry_gone"), "warn")
            return
        self.toast.show(t("msg_hist_removed") % shorten(name, 40), "ok")

    HIST_IMAGE_EXTS = (".png", ".jpg", ".jpeg")
    HIST_AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".flac")
    HIST_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".wmv")

    def _hist_derived_files(self, path):
        """按类型列出同名的派生物：截图有标注/圈注/差异图，录音有切段，录屏有高亮/合流版。"""
        ext = os.path.splitext(path)[1].lower()
        stem = os.path.splitext(path)[0]
        # 转写/OCR 文本可能落在自定义输出目录里，三类媒体都按同一套找法走
        found = list(self._txt_candidates(path))
        if ext in self.HIST_IMAGE_EXTS:
            found.extend(self._shot_derived(path))
        else:
            if ext in self.HIST_AUDIO_EXTS:
                found.append(stem + "_seg.wav")
            elif ext in self.HIST_VIDEO_EXTS:
                for suffix in ("hl", "av"):
                    found.append("%s_%s%s" % (stem, suffix, os.path.splitext(path)[1]))
        out, seen = [], set()
        for p in found:
            key = os.path.normcase(os.path.abspath(p))
            if key in seen or os.path.normcase(key) == os.path.normcase(os.path.abspath(path)):
                continue
            if os.path.exists(p):
                seen.add(key)
                out.append(p)
        return out

    def _delete_media_files(self, path, on_done=None):
        """删除一个媒体文件连同它的派生物。返回删掉的件数（0 表示取消或失败）。

        历史页右键和录屏页「最近录像」共用这一条路径：确认文案、派生物清单、
        失败处理都只有一份，两个入口不会给出不一样的件数。
        """
        if not path:
            return 0
        if not os.path.exists(path):
            if not is_path_confirmed_missing(path):
                # 盘/共享整块不在（U 盘拔掉、映射盘断开）：文件很可能还在，
                # 这时删索引等于把它从历史里弄丢，先让用户把盘接回来
                self.toast.show(t("msg_file_volume_gone") % shorten(path, 60), "warn")
                return 0
            # 文件已经不在了：只剩索引这条，直接清索引比弹「删除失败」有用
            try:
                history.delete_by_path(path)
            except Exception as exc:
                self.toast.show(t("msg_clean_failed") % exc, "err")
                return 0
            if on_done:
                on_done()
            # 文件已经不在了：别再说「已从历史移除（文件保留）」——文件根本没保留
            self.toast.show("%s：%s" % (t("msg_file_missing_short"),
                                        shorten(os.path.basename(path), 40)), "warn")
            return 0
        derived = self._hist_derived_files(path)
        if not messagebox.askyesno(
                APP_NAME, t("msg_del_file_confirm") % (os.path.basename(path), len(derived))):
            return 0
        gone = 0
        for target in [path] + derived:
            try:
                os.remove(target)
                self._shot_window_titles.pop(target, None)
                history.delete_by_path(target)
                gone += 1
            except Exception as exc:
                self.toast.show(t("msg_delete_fail") % exc, "err")
                break
        if on_done:
            on_done()
        if gone:
            self.toast.show(t("msg_deleted") if gone == 1
                            else t("msg_deleted_files") % gone, "ok")
        return gone

    def _delete_hist_key(self, _event=None):
        """历史列表里按 Delete：删除选中那个文件（没选中时 `_hist_selected_path` 会提示）。"""
        self._delete_hist_file()
        return "break"

    def _delete_hist_file(self):
        """删除选中的文件（连同派生物）。

        历史页以前只能「从历史移除」（只删索引，文件还在），录屏更是完全没有删除入口，
        只能自己去文件夹里翻。这里补上真删，先确认、再逐条删，件数如实报出来。
        """
        self._delete_media_files(self._hist_selected_path(),
                                 on_done=lambda: (self._do_history_search(),
                                                  self._refresh_hist_stats()))

    def _open_hist_selected(self, e=None):
        path = self._hist_selected_path()
        if not path:
            return "break" if e is not None else None
        if os.path.exists(path):
            if path.lower().endswith((".png", ".jpg", ".jpeg")):
                self._preview_hist()
            else:
                self._open_any(path)
        else:
            self.toast.show(t("msg_audio_missing") % shorten(path, 40), "err")
        return "break" if e is not None else None

    def _open_hist_dir(self):
        path = self._hist_selected_path()
        if not path:
            return
        if not os.path.exists(path):
            self.toast.show(t("msg_audio_missing") % shorten(path, 40), "err")
            return
        self._open_any(path, reveal=True)

    def _audio_error_text(self, reason):
        """录音中途停下的原因换成用户看得懂的一句（界面语言）。"""
        if reason == DISK_FULL:
            return t("msg_audio_disk_stop")
        if reason == SIZE_FULL:
            # 不是磁盘满，是 WAV 头 32 位长度到顶（48kHz 立体声约 6 小时）
            return t("msg_audio_size_stop")
        return reason

    def _copy_hist_name(self, path=None):
        """只复制文件名：报 bug 时常常只要这个，不用把整条路径贴进去。"""
        if path is None:
            path = self._hist_selected_path()
        if not path:
            return
        name = os.path.basename(str(path))
        ok = copy_text(name)
        self.toast.show(t("msg_name_copied") if ok else t("msg_copy_failed"),
                        "ok" if ok else "err")

    def _copy_hist_path(self):
        path = self._hist_selected_path()
        if not path:
            return
        self._copy_with_toast(path)

    def _copy_hist_text(self):
        sel = self.lb_hist.curselection()
        if not sel:
            self.toast.show(t("msg_hist_select"), "warn")
            return
        idx = sel[0]
        texts = getattr(self, "_hist_texts", [])
        if idx >= len(texts) or not texts[idx]:
            self.toast.show(tr("这条没有 OCR/转写文本"), "warn")
            return
        ok = copy_text(texts[idx])
        self.toast.show(tr("已复制内容") if ok else t("msg_copy_failed"),
                        "ok" if ok else "err")

    def _export_hist_csv(self):
        flt = self._hist_filters()
        if flt is None:
            return
        missing_switch = getattr(self, "sw_hist_missing", None)
        if missing_switch is not None and missing_switch.get():
            rows = self._current_hist_missing_rows(flt, "msg_hist_search_before_export")
            if rows is None:
                return
        else:
            q, kind, date_from, date_to, order = flt
            try:
                rows = history.search(q, HIST_EXPORT_CAP + 1, kind, date_from, date_to, order,
                                      readonly=True)
            except Exception as exc:
                self.toast.show(t("msg_query_fail") % exc, "err")
                return
        if not rows:
            self.toast.show(tr("没有历史记录"), "warn")
            return
        truncated = len(rows) > HIST_EXPORT_CAP
        if truncated:
            rows = rows[:HIST_EXPORT_CAP]
        path = self._export_path("history")
        try:
            with _csv_writer(path) as writer:
                # 「文本长度」列写真实长度：正文只导出前 200 字（便于在表格里看），
                # 没有这列的话，看到 200 字会以为原文就这么长
                # 表头写清「前 200 字」：拿到表的人不必去猜正文为什么比 文本长度 短
                writer.writerow(["类型", "路径", "名称", "大小", "文本（前 200 字）",
                                 "文本长度", "时间"])
                for kind, item_path, name, size, text, created in rows:
                    body = text or ""
                    writer.writerow([kind, item_path, name, size or 0, body[:200], len(body),
                                     time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(created))])
            if truncated:
                self.toast.show(t("msg_export_truncated") % HIST_EXPORT_CAP, "warn")
            else:
                self.toast.show(t("msg_hist_exported") % (len(rows), path), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _preview_hist(self):
        path = self._hist_selected_path(quiet=True)
        if not path:
            self.toast.show(t("msg_hist_select"), "warn")
            return
        if not os.path.exists(path):
            self.toast.show(t("hist_missing"), "warn")
            return
        try:
            from PIL import Image, ImageTk
            im = Image.open(path)
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            im.thumbnail((int(sw * 0.85), int(sh * 0.85)))
            top = tk.Toplevel(self.root)
            top.title(os.path.basename(path))
            top.configure(bg="black")
            tkimg = ImageTk.PhotoImage(im)
            lb = tk.Label(top, image=tkimg, bg="black")
            lb.image = tkimg
            lb.pack(fill="both", expand=True)
            top.bind("<Escape>", lambda e: top.destroy())
            top.bind("<Double-Button-1>", lambda e: top.destroy())
            top.focus_set()
        except Exception as ex:
            self.toast.show(tr("预览失败（可能不是图片）：%s") % ex, "err")

    # ---------- 设置页 ----------
    def _page_settings(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["settings"] = p
        sc = ScrollArea(p, bg=T.bg)
        sc.pack(fill="both", expand=True)
        self.sc_settings = sc
        body = sc.inner
        section_gap = round(10 * T.scale)
        LW = _label_col_width([
            t("label_model"), t("label_lang"), "beam", t("label_trans_window"),
            t("label_seg_sens"), t("label_llm_ep"), t("label_ui_lang"),
            tr("主题"), tr("界面缩放"), t("label_mode"), t("label_dir"),
            t("label_txt_out"), t("label_langpack"), t("label_shot_col"),
            "token", "sheet_id",
        ])

        c_ui = Card(body, t("card_ui"), header_gap=8, prominent=True)
        c_ui.pack(fill="x", pady=(0, section_gap))
        r_ui = tk.Frame(c_ui.inner, bg=T.surface)
        r_ui.pack(fill="x", pady=2)
        tk.Label(r_ui, text=t("label_ui_lang"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_ui_lang = ttk.Combobox(r_ui, values=["zh", "en", "ja", "ko"], state="readonly", width=14)
        self.cb_ui_lang.set(self.st.get("ui_lang", "zh"))
        self.cb_ui_lang.pack(side="left", padx=8)
        tk.Label(r_ui, text=tr("中文 / English / 日本語 / 한국어（立即生效）"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        r_theme = tk.Frame(c_ui.inner, bg=T.surface)
        r_theme.pack(fill="x", pady=2)
        tk.Label(r_theme, text=tr("主题"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_theme = ttk.Combobox(r_theme, values=["dark", "light"], state="readonly", width=14)
        self.cb_theme.set(self.st.get("theme", "dark"))
        self.cb_theme.pack(side="left", padx=8)
        tk.Label(r_theme, text=tr("深色 / 浅色（立即生效）"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        r_scale = tk.Frame(c_ui.inner, bg=T.surface)
        r_scale.pack(fill="x", pady=2)
        tk.Label(r_scale, text=tr("界面缩放"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_scale = ttk.Combobox(r_scale, values=scale_labels(),
                                     state="readonly", width=14)
        self.cb_scale.set(scale_label(self.st.get("ui_scale", "auto")))
        self.cb_scale.pack(side="left", padx=8)
        tk.Label(r_scale, text=tr("高分屏字太小就调大，立即生效"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        r_mode = tk.Frame(c_ui.inner, bg=T.surface)
        r_mode.pack(fill="x", pady=2)
        tk.Label(r_mode, text=t("label_mode"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_mode = ttk.Combobox(r_mode, values=[t("mode_pro"), t("mode_lite")], state="readonly", width=14)
        # 显示的是「设置里的模式」，不是本次运行强制的：`--lite` 跑一次不该让这一栏显示 Lite
        self.cb_mode.set(t("mode_lite")
                         if self.st.get("mode", "pro") == "lite" else t("mode_pro"))
        self.cb_mode.pack(side="left", padx=8)
        tk.Label(r_mode, text=t("hint_mode"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        c1 = Card(body, t("card_transcribe"), header_gap=8)
        c1.pack(fill="x", pady=(0, section_gap))
        r1 = tk.Frame(c1.inner, bg=T.surface)
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text=t("label_model"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_model = ttk.Combobox(r1, values=["small", "medium", "large-v3"],
                                     state="readonly", width=14)
        self.cb_model.set(self.st["model"])
        self.cb_model.pack(side="left", padx=8)
        tk.Label(r1, text=tr("small≈460MB / medium≈1.5GB / large-v3≈3GB，首次使用会下载"),
                 bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption)).pack(side="left", padx=10)

        r2 = tk.Frame(c1.inner, bg=T.surface)
        r2.pack(fill="x", pady=2)
        tk.Label(r2, text=t("label_lang"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_lang = ttk.Combobox(r2, values=["en", "zh", "auto"], state="readonly", width=14)
        self.cb_lang.set(self.st["lang"])
        self.cb_lang.pack(side="left", padx=8)

        r4 = tk.Frame(c1.inner, bg=T.surface)
        r4.pack(fill="x", pady=2)
        tk.Label(r4, text="beam", width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_beam = ttk.Combobox(r4, values=["1", "5", "8"], state="readonly", width=8)
        self.cb_beam.set(str(self.st.get("beam_size", 5)))
        self.cb_beam.pack(side="left", padx=8)
        tk.Label(r4, text=tr("越小越快，越大越准"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)
        self.sw_vad = Switch(r4, self.st.get("vad_filter", True), bg=T.surface)
        self.sw_vad.pack(side="left", padx=(16, 6))
        tk.Label(r4, text=tr("VAD 滤静音"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")

        r4b = tk.Frame(c1.inner, bg=T.surface)
        r4b.pack(fill="x", pady=2)
        tk.Label(r4b, text=t("label_trans_window"), width=LW, anchor="w", bg=T.surface,
                 fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_trans_window = ttk.Combobox(
            r4b, values=["6", "10", "20", "32"], state="readonly", width=8)
        self.cb_trans_window.set(str(self.st.get("trans_window", 20)))
        self.cb_trans_window.pack(side="left", padx=8)
        tk.Label(r4b, text=t("hint_trans_window"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        r5 = tk.Frame(c1.inner, bg=T.surface)
        r5.pack(fill="x", pady=2)
        tk.Label(r5, text=t("label_seg_sens"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.cb_seg = ttk.Combobox(r5, values=["low", "mid", "high"], state="readonly", width=10)
        self.cb_seg.set(self.st.get("seg_sens", "mid"))
        self.cb_seg.pack(side="left", padx=8)
        tk.Label(r5, text=t("hint_seg_sens"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        if not self.is_lite:
            r6 = tk.Frame(c1.inner, bg=T.surface)
            r6.pack(fill="x", pady=2)
            self.sw_diarize = Switch(r6, self.st.get("diarize", False), bg=T.surface)
            self.sw_diarize.pack(side="left")
            tk.Label(r6, text=t("label_diarize"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)
            self.var_hf_token = tk.StringVar(value=self.st.get("hf_token", ""))
            tk.Entry(r6, textvariable=self.var_hf_token, width=30, bg=T.surface2, fg=T.text,
                     insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                     highlightthickness=1, highlightbackground=T.border, show="*").pack(side="left", padx=8, ipady=3)
            tk.Label(r6, text=t("hint_diarize"), bg=T.surface, fg=T.dim2,
                     font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

            r7 = tk.Frame(c1.inner, bg=T.surface)
            r7.pack(fill="x", pady=2)
            self.sw_llm = Switch(r7, self.st.get("llm_judge", False), bg=T.surface)
            self.sw_llm.pack(side="left")
            tk.Label(r7, text=t("label_llm"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)
            self.cb_llm_backend = ttk.Combobox(r7, values=["ollama", "openai"], state="readonly", width=7)
            self.cb_llm_backend.set(self.st.get("llm_backend", "ollama"))
            self.cb_llm_backend.pack(side="left", padx=6)
            self.var_llm_model = tk.StringVar(value=self.st.get("llm_model", "qwen3.5:4b"))
            tk.Entry(r7, textvariable=self.var_llm_model, width=16, bg=T.surface2, fg=T.text,
                     insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                     highlightthickness=1, highlightbackground=T.border).pack(side="left", padx=6, ipady=3)

            r8 = tk.Frame(c1.inner, bg=T.surface)
            r8.pack(fill="x", pady=2)
            tk.Label(r8, text=t("label_llm_ep"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                     font=(T.f_ui, T.fs_label)).pack(side="left")
            self.var_llm_ep = tk.StringVar(value=self.st.get("llm_endpoint", "http://localhost:11434"))
            tk.Entry(r8, textvariable=self.var_llm_ep, width=30, bg=T.surface2, fg=T.text,
                     insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                     highlightthickness=1, highlightbackground=T.border).pack(side="left", padx=8, ipady=3)
            self.var_llm_key = tk.StringVar(value=self.st.get("llm_api_key", ""))
            tk.Entry(r8, textvariable=self.var_llm_key, width=22, bg=T.surface2, fg=T.text,
                     insertbackground=T.text, relief="flat", bd=0, font=(T.f_ui, T.fs_label),
                     highlightthickness=1, highlightbackground=T.border, show="*").pack(side="left", padx=8, ipady=3)
            tk.Label(r8, text=t("label_llm_key"), bg=T.surface, fg=T.dim2,
                     font=(T.f_ui, T.fs_caption)).pack(side="left", padx=4)

        c2 = Card(body, t("card_output"))
        c2.pack(fill="x", pady=(0, section_gap))
        r3 = tk.Frame(c2.inner, bg=T.surface)
        r3.pack(fill="x", pady=3)
        tk.Label(r3, text=t("label_dir"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.lb_root = tk.Label(r3, text=shorten(self.st["out_root"], 62), bg=T.surface,
                                fg=T.text, font=(T.f_ui, T.fs_label), anchor="w")
        self.lb_root.pack(side="left", padx=8)
        self.lb_root_size = tk.Label(r3, text="", bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption))
        self.lb_root_size.pack(side="left")
        box = tk.Frame(c2.inner, bg=T.surface)
        box.pack(fill="x", pady=(8, 0))
        Button(box, t("btn_pick_root"), "ghost", self.pick_root, width=112, height=30,
               icon=I_FOLDER).pack(side="left")
        Button(box, t("btn_open_dir"), "ghost", lambda: self._open_any(self.st["out_root"]),
               width=112, height=30).pack(side="left", padx=8)
        r_watch = tk.Frame(c2.inner, bg=T.surface)
        r_watch.pack(fill="x", pady=(8, 0))
        self.sw_watch = Switch(r_watch, self.st.get("watch_enabled", False), bg=T.surface)
        self.sw_watch.pack(side="left")
        tk.Label(r_watch, text=t("label_watch"), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)
        self.lb_watch = tk.Label(r_watch, text=shorten(self.st.get("watch_dir", ""), 40),
                                 bg=T.surface, fg=T.text, font=(T.f_ui, T.fs_label), anchor="w")
        self.lb_watch.pack(side="left", padx=8)
        Button(r_watch, t("btn_pick_watch"), "ghost", self.pick_watch, width=76, height=26).pack(side="right")
        r_txt_out = tk.Frame(c2.inner, bg=T.surface)
        r_txt_out.pack(fill="x", pady=(8, 0))
        tk.Label(r_txt_out, text=t("label_txt_out"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.lb_txt_out = tk.Label(r_txt_out, text=shorten(self.st.get("txt_out_dir", ""), 40) or tr("（和媒体同目录）"),
                                   bg=T.surface, fg=T.text, font=(T.f_ui, T.fs_label), anchor="w")
        self.lb_txt_out.pack(side="left", padx=8)
        Button(r_txt_out, t("btn_pick_watch"), "ghost", self.pick_txt_out, width=76, height=26).pack(side="right")
        r_as = tk.Frame(c2.inner, bg=T.surface)
        r_as.pack(fill="x", pady=(8, 0))
        self.sw_autosave = Switch(r_as, self.st.get("autosave_transcript", True),
                                  command=self._set_autosave_txt, bg=T.surface)
        self.sw_autosave.pack(side="left")
        tk.Label(r_as, text=t("label_autosave_txt"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)
        tk.Label(r_as, text=t("hint_autosave_txt"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)
        if not self.is_lite:
            r_db = tk.Frame(c2.inner, bg=T.surface)
            r_db.pack(fill="x", pady=(8, 0))
            tk.Label(r_db, text=t("label_langpack"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                     font=(T.f_ui, T.fs_label)).pack(side="left")
            self.lb_langdb = tk.Label(r_db, text=shorten(self.st.get("langpack_db", ""), 50),
                                      bg=T.surface, fg=T.text, font=(T.f_ui, T.fs_label), anchor="w")
            self.lb_langdb.pack(side="left", padx=8)
            Button(r_db, t("btn_pick_langdb"), "ghost", self.pick_langdb, width=76, height=26).pack(side="right")

        c2b = Card(body, t("card_screen"))
        c2b.pack(fill="x", pady=(0, section_gap))
        r = tk.Frame(c2b.inner, bg=T.surface)
        r.pack(fill="x", pady=3)
        self.sw_keep_raw = Switch(r, self.st.get("keep_raw_video", False), bg=T.surface)
        self.sw_keep_raw.pack(side="left")
        tk.Label(r, text=t("label_keep_raw"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)
        r2 = tk.Frame(c2b.inner, bg=T.surface)
        r2.pack(fill="x", pady=3)
        self.sw_va_default = Switch(r2, self.st.get("video_audio", True),
                                    command=self._set_video_audio, bg=T.surface)
        self.sw_va_default.pack(side="left")
        tk.Label(r2, text=t("label_default_audio"), bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left", padx=8)

        c_f = Card(body, t("card_feishu"))
        c_f.pack(fill="x", pady=(0, section_gap))
        r1 = tk.Frame(c_f.inner, bg=T.surface)
        r1.pack(fill="x", pady=3)
        tk.Label(r1, text="token", width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.var_feishu_token = tk.StringVar(value=self.st.get("feishu_token", ""))
        tk.Entry(r1, textvariable=self.var_feishu_token, bg=T.surface2, fg=T.text,
                 relief="flat", bd=0, font=(T.f_ui, T.fs_label), highlightthickness=1,
                 highlightbackground=T.border, show="*").pack(side="left", fill="x", expand=True, padx=8, ipady=3)
        r2 = tk.Frame(c_f.inner, bg=T.surface)
        r2.pack(fill="x", pady=3)
        tk.Label(r2, text="sheet_id", width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.var_feishu_sheet = tk.StringVar(value=self.st.get("feishu_sheet", ""))
        tk.Entry(r2, textvariable=self.var_feishu_sheet, bg=T.surface2, fg=T.text,
                 relief="flat", bd=0, font=(T.f_ui, T.fs_label), highlightthickness=1,
                 highlightbackground=T.border).pack(side="left", fill="x", expand=True, padx=8, ipady=3)
        r3 = tk.Frame(c_f.inner, bg=T.surface)
        r3.pack(fill="x", pady=3)
        tk.Label(r3, text=t("label_shot_col"), width=LW, anchor="w", bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(side="left")
        self.var_feishu_col = tk.StringVar(value=self.st.get("feishu_col", "I"))
        tk.Entry(r3, textvariable=self.var_feishu_col, width=8, bg=T.surface2, fg=T.text,
                 relief="flat", bd=0, font=(T.f_ui, T.fs_label), highlightthickness=1,
                 highlightbackground=T.border).pack(side="left", padx=8, ipady=3)
        tk.Label(r3, text=tr("默认截图列 I"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption)).pack(side="left", padx=8)

        c_bak = Card(body, t("card_backup"), t("hint_backup"))
        c_bak.pack(fill="x", pady=(0, section_gap))
        r_bak = tk.Frame(c_bak.inner, bg=T.surface)
        r_bak.pack(fill="x")
        self.lb_backup = tk.Label(r_bak, text="", bg=T.surface, fg=T.dim,
                                  font=(T.f_ui, T.fs_label), anchor="w")
        self.lb_backup.pack(side="left")
        self.btn_restore_backup = Button(r_bak, t("btn_restore_backup"), "ghost",
                                         self.restore_settings_backup, width=132, height=28)
        self.btn_restore_backup.pack(side="right")
        # 读不出来的旧设置单独一行：和「有几份可恢复的备份」混在一句里会太长
        self.lb_backup_broken = tk.Label(c_bak.inner, text="", bg=T.surface, fg=T.amber,
                                         font=(T.f_ui, T.fs_caption), anchor="w")
        self._refresh_backup_row()

        cshort = Card(body, t("card_shortcuts"))
        cshort.pack(fill="x")
        for key, label in self.SHORTCUT_ROWS:
            r = tk.Frame(cshort.inner, bg=T.surface)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=key, width=14, anchor="w", bg=T.surface, fg=T.accent,
                     font=(T.f_num, 9)).pack(side="left")
            tk.Label(r, text=t(label), bg=T.surface, fg=T.dim, font=(T.f_ui, T.fs_label)).pack(side="left")
        tk.Frame(body, bg=T.bg, height=round(4 * T.scale)).pack(fill="x")

        # 操作栏和滚动内容是同级，保存一直可见。右边缘和上方卡片对齐。
        dock = Card(p, padding=8, radius=11)
        gap = round(8 * T.scale)
        dock.pack(before=sc, side="bottom", fill="x", pady=(gap, 0),
                  padx=(0, sc.bar.winfo_reqwidth()))
        action_font = tkfont.Font(root=self.root, family=T.f_ui, size=T.fs_label)

        def action(key, command, kind="ghost", minimum=0):
            label = t(key)
            width = max(minimum, math.ceil(action_font.measure(label) / T.scale + 28))
            return Button(dock.inner, label, kind, command, width=width, height=32,
                          font_size=T.fs_label)

        action("btn_save", self.save_st, "primary", 112).pack(side="right")
        for key, command in (("btn_reset", self.reset_settings),
                             ("btn_export_cfg", self.export_settings),
                             ("btn_import_cfg", self.import_settings),
                             ("btn_check_update", self._do_update)):
            action(key, command).pack(side="left", padx=(0, gap))

    # ---------- 关于页 ----------
    def _page_about(self):
        p = tk.Frame(self.host, bg=T.bg)
        self.pages["about"] = p
        sc = ScrollArea(p, bg=T.bg)
        sc.pack(fill="both", expand=True)
        self.sc_about = sc
        p = sc.inner
        c1 = Card(p, t("card_version"), prominent=True)
        c1.pack(fill="x")
        info = tk.Frame(c1.inner, bg=T.surface)
        info.pack(fill="x")
        identity = tk.Frame(info, bg=T.surface)
        identity.pack(fill="x", pady=(0, 8))
        brand = tk.Frame(identity, bg=T.surface)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(brand, text=APP_NAME, bg=T.surface, fg=T.text,
                 font=(T.f_ui, T.fs_display, "bold")).pack(anchor="w")
        tk.Label(brand, text=t("msg_local_only") % APP_VER, bg=T.surface, fg=T.dim,
                 font=(T.f_ui, T.fs_body)).pack(anchor="w", pady=(1, 0))
        # 体检要跑 ffmpeg/tesseract 子进程（本机 3.5s），不能在启动路径上等
        #
        # 挂在 identity 里而不是 info 里：pack 的 side="right" 会把右侧那一竖
        # 从整个父框里切出去，下面的按钮行/依赖格子都只能拿到 633px（真宽
        # 721px），右边白白空出一条。放在品牌行里，只占这一行。
        self.lb_env = tk.Label(identity, text=t("env_checking"), bg=T.accent_soft,
                               fg=T.dim2, font=(T.f_ui, T.fs_label, "bold"),
                               padx=10, pady=5)
        self.lb_env.pack(side="right", anchor="n", padx=(12, 0), pady=(2, 0))
        urow = tk.Frame(info, bg=T.surface)
        urow.pack(fill="x", pady=(0, 6))
        Button(urow, t("btn_check_update"), "ghost", self._do_update, width=110, height=28).pack(side="left")
        Button(urow, t("btn_open_releases"), "ghost", self._open_releases,
               width=118, height=28).pack(side="left", padx=8)
        self.lb_update = tk.Label(urow, text="", bg=T.surface, fg=T.dim2,
                                  font=(T.f_ui, T.fs_caption), anchor="w")
        self.lb_update.pack(side="left", padx=8)
        self._render_update_state()
        # 更新源写出来：以后换仓库/排查 404 时，不用去翻代码常量
        tk.Label(info, text=t("msg_update_source") % (self.st.get("update_repo") or DEFAULT_UPDATE_REPO),
                 bg=T.surface, fg=T.dim2, font=(T.f_ui, T.fs_caption),
                 wraplength=650, justify="left").pack(anchor="w", pady=(0, 7))
        tk.Label(info, text=t("label_dependencies"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption, "bold")).pack(anchor="w", pady=(0, 4))
        self.deps_box = tk.Frame(info, bg=T.surface)
        self.deps_box.pack(fill="x")
        cached_env = getattr(self, "_about_env", None)
        if cached_env:
            self._apply_about_env(cached_env)
        else:
            self.root.after(120, self._about_env_async)

        c3 = Card(p, t("card_quick_access"))
        c3.pack(fill="x", pady=(10, 0))
        access_row = tk.Frame(c3.inner, bg=T.surface)
        access_row.pack(fill="x")
        Button(access_row, t("btn_open_dir"), "ghost",
               lambda: self._open_any(self.st["out_root"]),
               width=140, icon=I_FOLDER, height=32).pack(side="left")
        Button(access_row, t("btn_open_settings"), "ghost",
               self._open_settings_file, width=140, height=32).pack(side="left", padx=8)
        Button(access_row, t("btn_repo"), "ghost",
               lambda: self._open_any("https://github.com/Wilson-Guan/lqa-studio"),
               width=140, height=32).pack(side="left", padx=8)
        Button(access_row, t("btn_onboard"), "ghost",
               self._show_onboarding, width=120, height=32).pack(side="left")
        tk.Frame(c3.inner, bg=T.border, height=1).pack(fill="x", pady=(10, 7))
        tk.Label(c3.inner, text=t("card_license"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption, "bold")).pack(anchor="w", pady=(0, 2))
        tk.Label(c3.inner, text=t("msg_license"), bg=T.surface, fg=T.dim2,
                 font=(T.f_ui, T.fs_caption), wraplength=620,
                 justify="left").pack(anchor="w")

        ck = Card(p, t("card_selfcheck"), t("hint_selfcheck"))
        ck.pack(fill="x", pady=(10, 0))
        crow = tk.Frame(ck.inner, bg=T.surface)
        crow.pack(fill="x")
        Button(crow, t("btn_run_check"), "primary", self._run_self_check, width=120,
               height=30).pack(side="left")
        Button(crow, t("btn_copy_report"), "ghost",
               lambda: self._copy_widget(self.txt_check), width=120,
               height=30).pack(side="left", padx=8)
        Button(crow, t("btn_diag_zip"), "ghost", self._export_diagnostics, width=120,
               height=30).pack(side="left", padx=8)
        Button(crow, t("btn_open_logs"), "ghost", self._open_log_dir, width=120,
               height=30).pack(side="left")
        # 自检输出可能二十几行：以前既没有滚动条、也没有别的入口看全，
        # 后面的「功能」卡还被这块空白顶到屏幕外
        check_wrap = tk.Frame(ck.inner, bg=T.surface)
        check_wrap.pack(fill="x", pady=(10, 0))
        self.txt_check = tk.Text(check_wrap, bg=T.surface2, fg=T.text, bd=0, relief="flat",
                                 font=(T.f_num, T.fs_caption), padx=10, pady=8,
                                 wrap="word", height=6)
        ThinScroll(check_wrap, self.txt_check).pack(side="right", fill="y", padx=(6, 0))
        self.txt_check.pack(side="left", fill="x", expand=True)
        self.txt_check.configure(state="disabled")
        self._placeholder(self.txt_check, t("ph_selfcheck"))
        self.txt_check.bind("<Double-Button-1>", self._enlarge_check)
        self.txt_check.bind("<Control-Return>", self._enlarge_check)

        c0 = Card(p, t("card_features"))
        c0.pack(fill="x", pady=(10, 0))
        feats = [(t("nav_shot"), t("feat_shot")),
                 (t("nav_audio"), t("feat_audio")),
                 (t("nav_screen"), t("feat_screen")),
                 (t("nav_text"), t("feat_text"))]
        if not self.is_lite:
            feats.append((t("nav_lang"), t("feat_lang")))
        feats += [(t("nav_history"), t("feat_history")),
                  ("LQA Studio", t("feat_global_lite") if self.is_lite else t("feat_global"))]
        feature_font = tkfont.Font(root=self.root, family=T.f_ui, size=T.fs_label)
        feature_key_width = max((feature_font.measure(k) for k, _ in feats), default=0)
        feature_descriptions = []
        for k, v in feats:
            row = tk.Frame(c0.inner, bg=T.surface)
            row.pack(fill="x", pady=2)
            # 模块名放进固定宽度的槽位：直接 side="left" 时，每行说明都从
            # 自己那行的名字后面开始，「文字起こし」与「スクリーンショット」
            # 让说明列参差不齐（换行后的第二行看起来像掉回左边）。
            key_box = tk.Frame(row, bg=T.surface, width=feature_key_width + 14)
            key_box.pack(side="left", fill="y")
            key_box.pack_propagate(False)
            tk.Label(key_box, text=k, anchor="nw", bg=T.surface, fg=T.accent,
                     font=(T.f_ui, T.fs_label)).pack(anchor="nw", fill="x")
            desc = tk.Label(row, text=v, bg=T.surface, fg=T.dim,
                            font=(T.f_ui, T.fs_label), wraplength=560,
                            justify="left", anchor="w")
            desc.pack(side="left", anchor="n", fill="x", expand=True)
            feature_descriptions.append(desc)

        def resize_feature_copy(event):
            # Measure names in the active script instead of reserving a fixed number
            # of characters; CJK and Latin labels share the same clean column.
            width = max(260, event.width - feature_key_width - 48)
            try:
                for desc in feature_descriptions:
                    if desc.winfo_exists():
                        desc.configure(wraplength=width)
            except tk.TclError:
                pass

        c0.inner.bind("<Configure>", resize_feature_copy, add="+")
        if self.is_lite:
            lite_hint = tk.Label(c0.inner, text=t("hint_lite_upgrade"),
                                 bg=T.surface, fg=T.dim2,
                                 font=(T.f_ui, T.fs_caption), wraplength=600,
                                 justify="left", anchor="w")
            lite_hint.pack(anchor="w", fill="x", pady=(7, 0))

            def resize_lite_hint(event):
                try:
                    if lite_hint.winfo_exists():
                        lite_hint.configure(wraplength=max(300, event.width - 32))
                except tk.TclError:
                    pass

            c0.inner.bind("<Configure>", resize_lite_hint, add="+")

        c2 = Card(p, t("card_shortcuts"))
        c2.pack(fill="x", pady=10)
        shortcut_font = tkfont.Font(root=self.root, family=T.f_num, size=T.fs_caption)
        shortcut_key_width = max((shortcut_font.measure(k) for k, _ in self.SHORTCUT_ROWS),
                                 default=0)
        shortcut_grid = tk.Frame(c2.inner, bg=T.surface)
        shortcut_grid.pack(fill="x")
        shortcut_grid.grid_columnconfigure(0, minsize=shortcut_key_width + 20)
        shortcut_grid.grid_columnconfigure(1, weight=1)
        for row_index, (k, key) in enumerate(self.SHORTCUT_ROWS):
            tk.Label(shortcut_grid, text=k, anchor="w", bg=T.accent_soft, fg=T.accent,
                     font=(T.f_num, T.fs_caption), padx=8, pady=3).grid(
                         row=row_index, column=0, sticky="w", pady=2)
            tk.Label(shortcut_grid, text=t(key), bg=T.surface, fg=T.dim,
                     font=(T.f_ui, T.fs_label), anchor="w").grid(
                         row=row_index, column=1, sticky="ew", padx=(8, 0), pady=2)
        self.lb_hotkeys = tk.Label(c2.inner, text=self._hotkey_text(), bg=T.surface,
                                  fg=T.dim2, font=(T.f_ui, T.fs_caption))
        self.lb_hotkeys.pack(anchor="w", pady=(8, 0))
        self._bind_keys()
        tk.Frame(p, bg=T.bg, height=4).pack(fill="x")

    def _show_onboarding(self):
        """首次运行引导：企业分发时新人装完不知道怎么用。"""
        try:
            top = tk.Toplevel(self.root)
        except Exception:
            return
        top.title(t("onboard_title"))
        top.configure(bg=T.bg)
        top.resizable(False, False)
        top.transient(self.root)
        try:
            top.geometry("620x520+%d+%d" % (
                max(0, self.root.winfo_x() + 120), max(0, self.root.winfo_y() + 60)))
        except Exception:
            pass

        wrap = tk.Frame(top, bg=T.bg)
        wrap.pack(fill="both", expand=True, padx=26, pady=22)
        tk.Label(wrap, text=t("onboard_title"), bg=T.bg, fg=T.text,
                 font=(T.f_ui, 15, "bold")).pack(anchor="w")
        tk.Label(wrap, text=t("onboard_sub"), bg=T.bg, fg=T.dim,
                 font=(T.f_ui, T.fs_label)).pack(anchor="w", pady=(6, 16))

        steps = [(t("onboard_s1_t"), t("onboard_s1_d")),
                 (t("onboard_s2_t"), t("onboard_s2_d")),
                 (t("onboard_s3_t"), t("onboard_s3_d"))]
        for idx, (title, desc) in enumerate(steps, 1):
            row = tk.Frame(wrap, bg=T.bg)
            row.pack(fill="x", pady=6)
            badge = tk.Canvas(row, width=22, height=22, bg=T.bg, highlightthickness=0)
            badge.pack(side="left", anchor="n")
            round_rect(badge, 0, 0, 22, 22, 11, fill=T.accent, outline="")
            badge.create_text(11, 11, text=str(idx), fill="#08101E", font=(T.f_num, 10, "bold"))
            box = tk.Frame(row, bg=T.bg)
            box.pack(side="left", fill="x", expand=True, padx=(10, 0))
            tk.Label(box, text=title, bg=T.bg, fg=T.text,
                     font=(T.f_ui, T.fs_body, "bold")).pack(anchor="w")
            tk.Label(box, text=desc, bg=T.bg, fg=T.dim, font=(T.f_ui, T.fs_label),
                     wraplength=500, justify="left").pack(anchor="w", pady=(2, 0))

        tk.Label(wrap, text=t("onboard_tip") % (
                     "%s v%s" % (t("mode_lite") if self.is_lite else t("mode_pro"), APP_VER)),
                 bg=T.bg, fg=T.dim2, font=(T.f_ui, T.fs_caption),
                 wraplength=520, justify="left").pack(anchor="w", side="bottom", pady=(0, 4))

        foot = tk.Frame(wrap, bg=T.bg)
        foot.pack(fill="x", side="bottom", pady=(10, 0))

        def _done():
            self.st["onboarded"] = True
            save_settings(self.st)
            try:
                top.destroy()
            except Exception:
                pass

        Button(foot, t("onboard_start"), "primary", _done, width=130, height=36).pack(side="right")
        Button(foot, t("btn_run_check"), "ghost",
               lambda: (self.select("about"), self._run_self_check(), _done()),
               width=120, height=36).pack(side="right", padx=8)
        Button(foot, t("onboard_later"), "ghost",
               lambda: (self.st.__setitem__("onboarded", True), save_settings(self.st),
                        top.destroy()),
               width=100, height=36).pack(side="right", padx=8)
        top.protocol("WM_DELETE_WINDOW", _done)

    def _export_diagnostics(self):
        """一键打包诊断信息：选路径 → build_diagnostics() 落盘 → 提示并定位。"""
        name = "LQA-diagnostics_%s.zip" % time.strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".zip", initialfile=name,
            filetypes=[("Zip", "*.zip")], title=t("btn_diag_zip"))
        if not path:
            return
        try:
            build_diagnostics(self.st, path, lite=self.is_lite)
            detail = diagnostics_summary(path)
            if detail:
                self.toast.show(t("msg_diag_done_detail") % (
                    os.path.basename(path), detail["files"],
                    human_size(detail["size"]), detail["logs"]), "ok")
            else:
                self.toast.show(t("msg_diag_done") % os.path.basename(path), "ok")
            try:
                self._open_any(path, reveal=True)
            except Exception:
                pass
        except Exception as e:
            self.toast.show(t("msg_diag_fail") % e, "err")

    def _open_log_dir(self):
        """崩溃提示都说「日志在 logs/」，但界面上一直没地方能打开它。"""
        d = log_dir()
        try:
            os.makedirs(d, exist_ok=True)
        except Exception as ex:
            self.toast.show(tr("打开日志目录失败：%s") % ex, "err")
            return
        err = os.path.join(d, "error.log")
        if os.path.isfile(err):
            self._open_any(err, reveal=True)
        else:
            self._open_any(d)
            self.status(t("msg_no_crash_log"))

    def _run_self_check(self):
        if not self._claim_job("selfcheck", t("btn_run_check")):
            return
        self.txt_check.configure(state="normal")
        self.txt_check.delete("1.0", "end")
        self.txt_check._ph = False
        self.txt_check.insert("end", t("msg_check_running"))
        self.txt_check.configure(state="disabled", fg=T.dim)
        threading.Thread(target=self._self_check_worker, daemon=True).start()

    def _self_check_worker(self):
        try:
            text = "\n".join(self_check_report(self.st))
        except Exception as e:
            text = t("msg_check_fail") % e
        finally:
            self._finish_job("selfcheck")
        self.q.put(("selfcheck", text))

    def _about_env_async(self):
        """后台算体检结论与依赖版本，算完再填标签 —— 窗口先出来。"""
        if getattr(self, "_about_env_running", False):
            return
        self._about_env_running = True

        def work():
            try:
                ok, issues = quick_check()
                env = {"ok": ok, "issues": issues, "deps": self._deps()}
            except Exception as e:
                env = {"ok": False, "issues": [str(e)], "deps": []}
            self.q.put(("about_env", env))

        threading.Thread(target=work, daemon=True).start()

    def _apply_about_env(self, env):
        self._about_env = env
        self._about_env_running = False
        ok = env.get("ok")
        text = t("env_ok") if ok else (t("env_missing") % "、".join(env.get("issues") or []))
        try:
            self.lb_env.configure(text=text, fg=(T.green if ok else T.amber))
        except Exception:
            pass
        # 缺依赖只提示一次：新机器上没人会主动去翻关于页，没了 ffmpeg/OCR
        # 却什么都不知道，点按钮才发现「什么都没发生」
        if not ok and not getattr(self, "_env_warned", False):
            self._env_warned = True
            issues = "、".join((env.get("issues") or [t("env_missing_short")])[:2])
            self.toast.show(t("msg_env_not_ready") % issues, "warn")
        box = getattr(self, "deps_box", None)
        if box is None:
            return
        for child in box.winfo_children():
            child.destroy()
        deps = env.get("deps") or []
        dep_labels = []
        grid_state = {"cols": 3}      # 首帧先按三列排，量到实际宽度再重排
        card = box.master
        while card is not None and not isinstance(card, Card):
            card = getattr(card, "master", None)
        sync_state = {"pending": False}

        def sync_about_card(attempt=0, last_req=None):
            """把卡片高度重算到能装下依赖格子。

            依赖版本是在卡片第一帧布局之后才到的：网格一行行长出来，卡片
            还是旧高度，整块依赖就被压在 1px 里（界面上就是「依赖环境」
            下面一片空白）。控件从“已 grid”到“算出请求尺寸”之间隔着一趟
            布局，after_idle 常常赶不上，因此等请求高度稳定下来才收手。
            """
            if card is None:
                return
            try:
                if not card.winfo_exists():
                    return
                req = card.inner.winfo_reqheight()
                card._sync_inner()
                # 重排（三列换两列）要等下一趟布局才算出新的请求高度，
                # 所以「高度够了」不能当停止条件：看着够了，下一拍还会长高。
                # 只有请求高度不再变化才算稳定。
                if attempt < 3 and req != last_req:
                    self.root.after(80, lambda: sync_about_card(attempt + 1, req))
            except tk.TclError:
                pass

        def request_card_sync():
            # 重排（换列数/换行宽）也会让格子变高，不能只在体检回调里同步一次
            if card is None or sync_state["pending"]:
                return
            sync_state["pending"] = True

            def run():
                sync_state["pending"] = False
                sync_about_card(0)

            self.root.after(30, run)

        for index, line in enumerate(deps):
            label = tk.Label(box, text=line, bg=T.surface2, fg=T.dim,
                             font=(T.f_num, T.fs_caption), anchor="w",
                             justify="left", padx=8, pady=4, wraplength=220)
            label.grid(row=index // 3, column=index % 3, sticky="ew",
                       padx=(0, 6), pady=(0, 4))
            dep_labels.append(label)

        def layout_dependencies(box_width):
            # 三列在最小窗口（内容区约 630px）只有 205px 一格，ffmpeg 那行
            # “8.1.1-full_build-www.gyan.dev” 这种长版本号放不下，会被卡片
            # 边缘切掉半截——依赖清单本来就是给人对版本的，切了就没用了。
            # 窄的时候改排两列，字宽跟着格子重算（换行宽度要扣掉 label 的
            # padx，否则文字仍会顶到右边被裁）。
            if box_width <= 1:
                return                  # 还没上屏，等真正的 Configure
            cols = 3 if box_width >= 760 else 2
            # 每格可用字宽 = 列宽 − 格间 6px − label 自己的左右 padx 16px
            text_width = max(120, (box_width - (cols - 1) * 6) // cols - 6 - 2 * 8)
            if cols != grid_state["cols"]:
                grid_state["cols"] = cols
                for col in range(3):
                    if col < cols:
                        box.grid_columnconfigure(col, weight=1, uniform="dependency")
                    else:
                        # 空列不能留在 uniform 组里：权重 0 的等宽列仍会
                        # 占掉三分之一，两列的格子就只剩 172px 了
                        box.grid_columnconfigure(col, weight=0, uniform="")
                for index, label in enumerate(dep_labels):
                    if label.winfo_exists():
                        label.grid_configure(row=index // cols, column=index % cols)
            try:
                for label in dep_labels:
                    if label.winfo_exists() and int(label.cget("wraplength")) != text_width:
                        label.configure(wraplength=text_width)
            except tk.TclError:
                pass
            request_card_sync()

        # 重新体检会再走一遍这里：先解绑上一次的处理函数，别让更新次数越攒越多
        box.unbind("<Configure>")
        box.bind("<Configure>", lambda e: layout_dependencies(e.width), add="+")
        layout_dependencies(box.winfo_width())
        request_card_sync()

    def _warn_out_root(self):
        err = getattr(self, "_out_root_error", "")
        if not err or getattr(self, "_out_root_warned", False):
            return
        self._out_root_warned = True      # 只提示一次，但错误状态留着（自检报告要用）
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        msg = t("msg_out_root_fallback") % (err[:60], shorten(self.st.get("out_root", ""), 40))
        self.toast.show(msg, "warn")
        self.status(msg)

    def _warn_unreadable_settings(self):
        """设置文件读不出来时明说一句：用的是默认值还是备份，原文件留哪了。"""
        why = getattr(self, "_settings_load_error", "")
        if not why or getattr(self, "_settings_warned", False):
            return
        self._settings_warned = True
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        kept = os.path.basename(self._settings_kept) if self._settings_kept else "-"
        self.toast.show(t("msg_settings_unreadable") % (shorten(why, 48), shorten(kept, 44)), "err")
        if self._settings_restored:
            self.status(t("msg_settings_restored")
                        % shorten(os.path.basename(self._settings_restored), 44))
        else:
            self.status(t("msg_settings_defaults"))

    def _langpack_health_reason(self, health):
        if not health:
            return ""
        if health.get("missing"):
            return t("msg_langdb_gone_short")
        if health["error"]:
            return t("msg_langdb_unreadable")
        if health["temp"]:
            return t("msg_langdb_temp")
        if health["small"]:
            return t("msg_langdb_few") % health["rows"]
        return ""

    def _warn_langpack_health(self):
        """启动时体检一次语言包库：临时目录/就几行/读不出来都直接说，别等用户搜不到。

        老板机上真的遇到过：settings.json 里的 langpack 指向一次测试留下的 3 行库，
        界面上一切正常，语言包页却什么都搜不到。
        """
        db = self.st.get("langpack_db", "")
        if not db:
            return
        try:
            health = utils_mod.langpack_summary(db)
        except Exception:
            return
        reason = self._langpack_health_reason(health)
        if not reason:
            return
        msg = t("msg_langpack_health_warn") % reason
        self.toast.show(msg, "warn")
        self.status(msg)

    def _warn_repaired_settings(self):
        keys = getattr(self, "_settings_repaired", [])
        if not keys:
            return
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        shown = "、".join(keys[:5]) + ("…" if len(keys) > 5 else "")
        self.toast.show(t("msg_settings_repaired") % (len(keys), shown), "warn")
        self.status(t("msg_settings_repaired") % (len(keys), shown))
        self._settings_repaired = []

    def _open_settings_file(self):
        if not os.path.exists(SETTINGS_PATH):
            save_settings(self.st)
        try:
            self._open_any(SETTINGS_PATH)
        except Exception as e:
            self.toast.show(t("msg_open_settings_fail") % e, "err")

    @staticmethod
    def _tool_summary(name, line, limit=48):
        """把 `xxx -version` 首行缩成格子里能看的一句。

        原来直接 [:50]：ffmpeg 那行会停在
        “8.1.1-full_build-www.gyan.dev Copyright (c) 2000-2”，半个数字
        看着像版本号；tesseract 那行又会被加上第二遍名字。
        这里只留版本号本身，真超过宽度才用省略号。
        """
        text = (line or "").strip()
        for prefix in ("ffmpeg version ", "ffmpeg ", "tesseract "):
            if text.lower().startswith(prefix.lower()):
                text = text[len(prefix):].strip()
                break
        if len(text) > 1 and text[0] in "vV" and text[1].isdigit():
            text = text[1:]
        for cut in (" Copyright", " copyright", " (c)", ","):
            idx = text.find(cut)
            if idx > 0:
                text = text[:idx].strip()
        if not text:
            return name
        if len(text) > limit:
            text = text[:limit - 1].rstrip() + "…"
        return "%s %s" % (name, text)

    # 缺失时顺手给出「去哪装」：只写「缺失」，新同事只能去搜
    DEP_HINTS = {
        "faster-whisper": "pip install faster-whisper",
        "soundcard": "pip install soundcard",
        "Pillow": "pip install Pillow",
        "numpy": "pip install numpy",
        "ffmpeg": "winget install Gyan.FFmpeg",
        "tesseract": "winget install UB-Mannheim.TesseractOCR",
    }

    def _dep_line(self, name, version=None):
        """一行依赖状态：装了写版本，缺了写「缺失」并附安装提示（认不出的不给）。"""
        if version:
            return "%s %s" % (name, version)
        hint = self.DEP_HINTS.get(name, "")
        base = "%s %s" % (name, t("dep_missing"))     # dep_missing 自带括号，别再包一层
        return "%s · %s" % (base, hint) if hint else base

    def _deps(self):
        out = []
        for mod, name in (("faster_whisper", "faster-whisper"), ("soundcard", "soundcard"),
                          ("PIL", "Pillow"), ("numpy", "numpy")):
            try:
                m = __import__(mod)
                v = getattr(m, "__version__", "") or "installed"
                out.append(self._dep_line(name, v))
            except Exception:
                out.append(self._dep_line(name, None))
        ver = tool_version([FFMPEG, "-version"])
        out.append(self._tool_summary("ffmpeg", ver) if ver
                   else self._dep_line("ffmpeg", None))
        ver = tool_version(["tesseract", "--version"])
        out.append(self._tool_summary("tesseract", ver) if ver
                   else self._dep_line("tesseract", None))
        return out

    # 关于页的快捷键表：与 _bind_keys / osutil.HOTKEY_BINDINGS 保持一致
    SHORTCUT_ROWS = (
        ("F1 F2 F3 F4", "sk_pages"),
        ("F5", "sk_audio"),
        ("F6", "sk_video"),
        ("F7", "sk_shot"),
        ("F8 F9", "sk_settings_about"),
        ("F10", "sk_lang"),
        ("Esc", "sk_region_cancel"),
        ("Ctrl+Alt+S", "sk_g_shot"),
        ("Ctrl+Alt+A", "sk_g_region"),
        ("Ctrl+Alt+T", "sk_g_delay"),
        ("Ctrl+Alt+R", "sk_g_audio"),
        ("Ctrl+Alt+V", "sk_g_video"),
    )

    def _hotkey_text(self):
        ok, total = getattr(self, "_hotkeys_ok", (None, None))
        if ok is None:
            return t("msg_hotkeys_wait")
        return t("msg_hotkeys_ready") % (ok, total)

    def _bind_keys(self):
        # Ctrl+A：Tk 的 Text/Entry 默认不认这个快捷键（正文里按下去只会跳到行首）
        self.root.bind("<Control-a>", self._select_all_focused, add="+")
        self.root.bind("<Control-A>", self._select_all_focused, add="+")
        self.root.bind("<F1>", lambda e: self.select("shot"))
        self.root.bind("<F2>", lambda e: self.select("audio"))
        self.root.bind("<F3>", lambda e: self.select("screen"))
        self.root.bind("<F4>", lambda e: self.select("text"))
        self.root.bind("<F5>", lambda e: self.toggle_audio())
        self.root.bind("<F6>", lambda e: self.toggle_video())
        self.root.bind("<F7>", lambda e: self.shot_full())
        self.root.bind("<F8>", lambda e: self.select("settings"))
        self.root.bind("<F9>", lambda e: self.select("about"))
        self.root.bind("<F10>", lambda e: self.select("lang"))

    def _on_hotkey(self, i):
        if i == 1:
            self.shot_full()
        elif i == 2:
            self.shot_region()
        elif i == 3:
            # 热键用来「重新计时」：按错了想改秒数，再按一次就是新的倒计时
            # （界面上的按钮才是开关：倒计时里它写着「取消延时」）
            if getattr(self, "_delay_running", False):
                self._cancel_shot_delay()
            self.shot_delay(cancel_if_running=False)
        elif i == 4:
            self.toggle_audio()
        elif i == 5:
            self.toggle_video()

    def _set_progress(self, sink, pct):
        if sink == "log_watch_t":
            if self._preserve_manual_transcript():
                return
            t0 = getattr(self, "_watch_trans_t0", None)
        else:
            t0 = getattr(self, "_trans_t0", None)
        text = "%d%%" % pct
        if t0 and 0 < pct < 99:
            elapsed = time.time() - t0
            if elapsed > 2 and pct > 0:
                remaining = elapsed * (100 - pct) / pct
                text += " · " + (t("label_progress_eta") % self._fmt_secs(remaining))
        if sink in ("log_t", "log_watch_t"):
            self.prog_t.set(pct)
            self.lb_prog_t.configure(text=text)
        elif sink == "log_a":
            self.prog_a.set(pct)
            self.lb_prog_a.configure(text=text)
        elif sink == "log_lang":
            self.prog_lang.set(pct)
            self.lb_prog_lang.configure(text="%d%%" % pct)

    def _fmt_secs(self, s):
        s = int(s)
        return "%ds" % s if s < 60 else "%d:%02d" % (s // 60, s % 60)

    def _list_endpoints(self):
        try:
            import soundcard as sc
            if sys.platform == "darwin":
                eps = [(str(s.id), s.name) for s in sc.all_microphones()]
            else:
                eps = [(str(s.id), s.name) for s in sc.all_speakers()]
        except Exception:
            eps = []
        self.q.put(("endpoints", eps))

    def _on_adev_pick(self, _event=None):
        value = self.cb_adev.get()
        saved = "" if value == t("label_endpoint_auto") else value
        if self.st.get("audio_device", "") != saved:
            self.st["audio_device"] = saved
            self._save_soon()

    def _set_endpoints(self, eps):
        self._endpoints = eps
        names = [t("label_endpoint_auto")] + [n for _, n in eps]
        self.cb_adev["values"] = names
        self.cb_adev.current(0)
        # 设置里记着的端点还在就选它（列表顺序会变，按名字找）；
        # 不在了就回到自动，不报错
        saved = (self.st.get("audio_device") or "").strip()
        if saved and saved in names[1:]:
            self.cb_adev.set(saved)

    def refresh_endpoints(self):
        """插拔耳机后不用重启：重新枚举一次输出端点。"""
        self.status(t("msg_scanning_devices"))
        threading.Thread(target=self._list_endpoints, daemon=True).start()

    def _check_update(self):
        r = check_update(APP_VER, self.st.get("update_repo") or None)
        if r.get("ok") and r.get("newer"):
            self.q.put(("update", (r["latest"], r["url"])))

    def _set_update_state(self, text, level="ok"):
        """更新状态挂在关于页那一行上：toast 会消失，这行一直在。"""
        self._update_state = (text, level)
        self._render_update_state()

    def _render_update_state(self):
        label = getattr(self, "lb_update", None)
        state = getattr(self, "_update_state", None)
        if label is None or not state:
            return
        text, level = state
        try:
            label.configure(text=text, fg=T.amber if level == "warn" else
                            (T.red if level == "err" else T.green))
        except Exception:
            pass

    def _show_update(self, latest, html):
        self._set_update_state(t("msg_update_available") % latest, "warn")
        self.toast.show(t("msg_update_available") % latest, "ok")
        self.status(t("msg_update_available") % latest)

    def _open_releases(self):
        """直接打开当前更新源的 Release 页（发版/核对资产时少一步手打 URL）。"""
        repo = (self.st.get("update_repo") or DEFAULT_UPDATE_REPO).strip().strip("/")
        try:
            self._open_any("https://github.com/%s/releases" % repo)
        except Exception as e:
            self.toast.show(t("msg_open_settings_fail") % e, "err")

    def _do_update(self):
        # 连点会把同一个 _update.zip 交给两个下载线程，甚至拉出两个 update.bat
        # 各拷一遍文件再各重启一次
        if getattr(self, "_update_busy", False):
            self.toast.show(t("msg_update_busy"), "warn")
            return
        self._update_busy = True
        self.status(t("msg_checking_update"))
        try:
            threading.Thread(target=self._update_worker, daemon=True).start()
        except Exception as e:
            self._update_busy = False
            self.toast.show(t("msg_update_fail_reason") % e, "err")

    def _update_worker(self):
        handed_off = False
        try:
            script = self._update_worker_inner()
            if script is not None:
                self.q.put(("install_update", script))
                handed_off = True
        finally:
            if not handed_off:
                self._update_busy = False

    def _update_worker_inner(self):
        repo = self.st.get("update_repo") or None
        lite = bool(getattr(self, "is_lite", False))
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            executable = os.path.basename(sys.executable).casefold()
            lite = {"lqa studio.exe": False, "lqa studio lite.exe": True}.get(executable, lite)
        r = check_update(APP_VER, repo)
        if not r.get("ok"):
            # 查不到 ≠ 已是最新：把原因说出来，否则用户会以为检查过了
            why = r.get("error") or "?"
            message = (t("msg_update_invalid_version") if why == "invalid_release_version"
                       else t("msg_update_fail_reason") % why)
            self.q.put(("toast", (message, "err")))
            self.q.put(("status", t("msg_update_fail")))
            self.q.put(("update_state", (message, "err")))
            return
        if not r.get("newer"):
            self.q.put(("toast", (t("msg_up_to_date"), "ok")))
            self.q.put(("status", t("msg_ready")))
            self.q.put(("update_state",
                        (t("msg_update_checked_at") % (APP_VER, time.strftime("%H:%M")), "ok")))
            return
        latest = r["latest"]
        if not can_write_dir(HERE):
            # 程序目录只读（装在 Program Files 等）：先把话说清楚，别白下 100MB
            self.q.put(("toast", (t("msg_update_dir_readonly") % HERE, "err")))
            self.q.put(("status", t("msg_ready")))
            return
        zip_path = os.path.join(HERE, "_update.zip")
        self.q.put(("status", t("msg_downloading") % latest))

        def prog(done, total):
            pct = done * 100.0 / max(1, total)
            self.q.put(("status", t("msg_downloading") % ("%.0f%% · %.0fMB" % (pct, done / 1048576.0))))
        # 传 lite：release 里同时有 Pro/Lite 两个 zip，别把 Pro 用户换成 Lite
        ok, res = download_release(latest, zip_path, repo=repo, progress=prog,
                                    lite=lite)
        if not ok:
            code, detail = res
            if detail:
                append_failure_log(log_dir(), "update", detail)
            if code == "no_asset":
                reason = t("msg_download_no_asset")
            elif code == "incomplete":
                reason = t("msg_download_incomplete")
            elif code == "invalid_zip":
                reason = t("msg_download_invalid_zip")
            else:
                reason = t("msg_download_retry")
            self.q.put(("toast", (t("msg_download_fail") % reason, "err")))
            self.q.put(("status", t("msg_ready")))
            return
        self.q.put(("status", t("msg_applying")))
        ok, script = apply_update(zip_path, HERE, lite=lite)
        if not ok:
            reason_key = {
                "missing_app": "msg_apply_missing_app",
                "stage_busy": "msg_apply_stage_busy",
                "unsafe_archive": "msg_apply_unsafe_archive",
            }.get(script)
            reason = t(reason_key) if reason_key else script
            self.q.put(("toast", (t("msg_apply_fail") % reason, "err")))
            self.q.put(("status", t("msg_ready")))
            return
        return script

    def _install_update(self, script):
        launched = False
        try:
            self._cancel_txt_autosave()
            if not self._save_transcript_before_discard():
                return
            try:
                if sys.platform == "darwin":
                    subprocess.Popen(["bash", script])
                else:
                    subprocess.Popen(["cmd", "/c", script])
            except Exception as error:
                append_failure_log(log_dir(), "update", str(error))
                self.toast.show(t("msg_apply_fail") % t("msg_apply_launch_fail"), "err")
                return
            launched = True
            self._handle(("quit_app", None))
        finally:
            self._update_busy = False
            if not launched:
                self.status(t("msg_ready"))

    # ---------- 通用 ----------
    def _set_title_state(self, text):
        """窗口标题带上「录音中 00:12」之类，切到游戏窗口时也能一眼看到状态。"""
        title = "%s · v%s" % (APP_NAME, APP_VER)
        if text:
            title = "%s  —  %s" % (title, text)
        try:
            if self.root.title() != title:
                self.root.title(title)
        except Exception:
            pass

    def status(self, s):
        self.lb_status.configure(text=s)

    def _pump(self):
        """界面队列泵：单条消息出错不能把整个泵弄死，否则界面从此不再刷新。"""
        try:
            for _ in range(200):
                try:
                    item = self.q.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle(item)
                except Exception as e:
                    # 单条消息处理失败不弄死泵，但也不能一声不响丢掉
                    self._log_ui_error(item[0] if item else "?", e)
        finally:
            try:                     # 窗口已在销毁时不要再排下一轮，否则会抛 TclError
                if self.root.winfo_exists():
                    self.root.after(80, self._pump)
            except Exception:
                pass

    def _log_ui_error(self, kind, exc):
        """队列消息处理异常落盘（同类只记前 20 次），第一次同时提示用户。"""
        seen = getattr(self, "_ui_err_seen", None)
        if seen is None:
            seen = self._ui_err_seen = {}
        key = (str(kind), type(exc).__name__)
        n = seen.get(key, 0)
        seen[key] = n + 1
        if n >= 20:
            return
        try:
            _crash_log_write(log_dir(), type(exc), exc,
                             exc.__traceback__ if hasattr(exc, "__traceback__") else None,
                             "ui:%s" % kind)
        except Exception:
            pass
        if n == 0:
            try:
                self.q.put(("toast", (t("msg_ui_handler_fail") % kind, "err")))
            except Exception:
                pass

    def _handle(self, item):
        kind = item[0]
        val = item[1] if len(item) == 2 else item[1:]
        if kind in ("vtime", "vsize", "video_stop"):
            process, val = val
            if process is not self.video:
                return
        if kind == "level":
            self.meter.set(val)
            try:
                self.lb_level.configure(text="%d%%" % min(100, int(val * 100)))
            except Exception:
                pass
            try:
                self._wave.append(val)
                if len(self._wave) > 105:
                    self._wave = self._wave[-105:]
                self._draw_wave()
            except Exception:
                pass
        elif kind == "atime":
            clock = "%02d:%02d" % (val // 60, val % 60)
            self.lb_atimer.configure(text=clock)
            self._set_title_state(t("status_recording") + " " + clock if val else "")
        elif kind == "vtime":
            clock = "%02d:%02d" % (val // 60, val % 60)
            self.lb_vtimer.configure(text=clock)
            self._set_title_state(t("status_screen_rec") + " " + clock if val else "")
        elif kind == "vsize":
            self.lb_vpath.configure(text="%s · %s" % (os.path.basename(self.video_path), val))
        elif kind == "log_a":
            self._append(self.txt_a, val)
        elif kind == "audio_txt_path":
            self._audio_txt_path = val
            if val:
                # 刚转写出的稿子：把「历史稿」下拉也指到它，别让下拉还停在上一条
                self._load_hist_txt_list()
                name = os.path.basename(val)
                if name in list(self.cb_hist_txt["values"]):
                    self.cb_hist_txt.set(name)
        elif kind == "audio_reload":
            # 转写收尾后重载列表：新录音的时长、✓已转写标记要立刻出现，
            # 而不是等到下次搜索/改设置才刷新
            try:
                self._load_audio_list()
            except Exception:
                pass
        elif kind == "auto_copy_a":
            if copy_text(val):
                self.toast.show(tr("已自动复制转写结果"), "ok")
        elif kind == "auto_open_txt":
            self._open_any(val)
        elif kind == "log_v":
            self._append(self.txt_v, val)
        elif kind == "video_ready":
            raw, path, copy_token = val
            self._video_history_dirty = True
            # 合成后的路径才是文件夹里真正留下的那个：录屏页的「文件」行要跟着改，
            # 否则它一直写着合流后已被清掉的 raw 名字
            if getattr(self, "video_path", None) == path:
                try:
                    self.lb_vpath.configure(text="%s · %s" % (
                        os.path.basename(path), human_size(os.path.getsize(path))))
                except Exception:
                    pass
            if self.cur == "history":
                self._refresh_video_history(raw, path)
            if copy_token is not None and copy_token is self._video_copy_token:
                self._video_copy_token = None
                try:
                    if os.path.isfile(path) and copy_text(path):
                        self._append(self.txt_v, tr("已复制视频路径"))
                except Exception:
                    pass
        elif kind in ("log_t", "log_watch_t"):
            if kind == "log_watch_t" and self._preserve_manual_transcript():
                return
            self._set_txt_edit_target(None)
            self._append(self.txt_t, val)
        elif kind == "log_lang":
            self._append(self.txt_lang, val)
        elif kind == "lang_total":
            self._apply_lang_total(*val)
        elif kind == "lang_report":
            head, rows, empty = val
            if not rows:
                self._append(self.txt_lang, head + "\n" + empty)
            else:
                spans = []
                for idx, detail in rows:
                    spans.extend(("\n", (), str(idx), ("lang_idx",), " | " + detail, ()))
                self._append(self.txt_lang, head, *spans)
        elif kind == "scan_done":
            src_db, rows = val
            self._scan_results = rows
            self._scan_db = src_db
        elif kind == "match_done":
            owner, rows = val
            if owner and owner != getattr(self, "_gal_cur", None):
                return          # 结果回来时已经切到别的图了：丢弃，别挂到新图上
            self._match_results = rows
            self._match_shot = owner
        elif kind == "quotes_done":
            src_path, src_prefix, rows = val
            self._quote_results = rows
            self._quote_source = (src_path, src_prefix)
            self._finish_job("quotes")
        elif kind == "batch_pending":
            pending = self._sync_batch_resume_button()
            if pending:
                self.toast.show(t("msg_batch_pending") % pending, "warn")
        elif kind == "term_done":
            token, rows, report = val
            if token is not getattr(self, "_term_request", None):
                return
            self._term_results = rows if rows is not None else []
            self._append(self.txt_lang, report)
            # 失败时也要把「术语比对中…」收掉，否则状态行一直停在那句话上
            ready = t("msg_ready")
            self.status(ready)
            self.lb_lang_info.configure(text=ready)
        elif kind == "root_size":
            try:
                self.lb_root_size.configure(text=tr("占 %s") % val)
            except Exception:
                pass
        elif kind == "adev_idle":
            try:
                self.lb_adev.configure(text=val)
            except Exception:
                pass
        elif kind == "status":
            self.status(val)
        elif kind == "hotkey":
            self._on_hotkey(val)
        elif kind == "audio_err":
            capture, path, reason = val
            if capture is not self.cap or capture is not self._audio_error_capture or self.video:
                return
            self._audio_error_capture = None
            self._cancel_audio_stop_timer()
            # 录制中途出错（设备被拔/被独占/磁盘写满）：已录部分已落盘，交给转写流水线
            # 磁盘那条别把 "disk_full" 直接摆给用户看
            shown = self._audio_error_text(reason)
            self._draw_rec_button(False)
            self.lb_adev.configure(text=t("msg_audio_interrupted") % shown)
            self.status(t("status_rec_failed"))
            self.toast.show(t("msg_audio_interrupted") % shown, "err")
            if path and os.path.exists(path) and os.path.getsize(path) > 1024:
                # 已录到的部分还有内容，才值得走一遍切段+转写
                threading.Thread(target=self._audio_pipeline,
                                 args=(path,), daemon=True).start()
        elif kind == "hotkeys":
            self._hotkeys_ok = val
            ok, total = val
            try:
                self.lb_hotkeys.configure(text=self._hotkey_text())
            except Exception:
                pass
            if ok < total:
                # 被别的程序占着时 RegisterHotKey 静默失败，不说出来用户只会觉得「热键失灵」
                self.toast.show(t("msg_hotkey_conflict") % (ok, total), "warn")
        elif kind == "enc_status":
            self.lb_enc.configure(text=self._enc_label(val))
        elif kind == "progress":
            self._set_progress(*val)
        elif kind == "endpoints":
            self._set_endpoints(val)
        elif kind == "update":
            self._show_update(*val)
        elif kind == "update_state":
            self._set_update_state(*val)
        elif kind == "install_update":
            self._install_update(val)
        elif kind in ("ocr", "ocr_notice"):
            path, result = val
            if self.is_lite or path != getattr(self, "_gal_cur", None):
                return
            if kind == "ocr_notice":
                message, level = result
                self.status(message)
                self.toast.show(message, level)
            else:
                self._show_shot_ocr(result)
                self.status(t("msg_ocr_done"))
        elif kind in ("txt_path", "watch_txt_path"):
            if kind == "watch_txt_path" and self._preserve_manual_transcript():
                return
            self._last_txt = val
            try:
                self.lb_txt_saved.configure(text=t("msg_saved_at") % shorten(val, 70))
            except Exception:
                pass
        elif kind == "hist_missing_rows":
            self._apply_hist_missing(*val)
        elif kind == "gallery_reload":
            self._load_gallery()
        elif kind == "show_gal":
            self._show_gal(val)
        elif kind == "video_stop":
            self._auto_stop_video(val)
        elif kind == "video_died":
            if val is not self.video:
                return
            self.q.put(("log_v", t("msg_video_died")))
            self.toast.show(t("msg_video_died"), "err")
            # 交给正常收尾：把已录部分合流/登记，而不是留个半成品在目录里
            self.stop_video()
        elif kind == "quit_app":
            try:
                self.root.destroy()
            except Exception:
                pass
        elif kind == "about_env":
            self._apply_about_env(val)
        elif kind == "selfcheck":
            self.txt_check.configure(state="normal")
            self.txt_check.delete("1.0", "end")
            self.txt_check._ph = False
            self.txt_check.insert("end", val)
            self.txt_check.configure(state="disabled", fg=T.text)
            self.status(t("msg_check_done"))
        elif kind in ("edit_t", "watch_edit_t"):
            if kind == "watch_edit_t" and self._preserve_manual_transcript():
                return
            self._set_txt_edit_target(val)
            self.txt_t.configure(state="normal")
            self.txt_t._ph = False
            self._tag_timestamps()
            self.txt_t.edit_modified(False)
        elif kind == "toast":
            self.toast.show(val[0], val[1] if len(val) > 1 else "ok")
        elif kind == "info":
            try:
                self.lb_lang_info.configure(text=val or "")
            except Exception:
                pass

    def _saved_ocr_text(self, path):
        """这张截图以前 OCR 过的文本：先看同名 txt（用户可能改过），再看历史索引。

        以前切到别的图再切回来结果框就空了——txt 明明躺在旁边，报告里却写
        「尚未做 OCR」，只能再跑一遍。
        """
        if not path:
            return ""
        base = os.path.splitext(os.path.basename(path))[0]
        stems = [os.path.splitext(path)[0]]
        out_dir = (self.st.get("txt_out_dir") or "").strip()
        if out_dir:
            stems.insert(0, os.path.join(out_dir, base))
        for stem in stems:
            txt = stem + ".txt"
            try:
                if os.path.exists(txt):
                    body = read_text(txt).strip()
                    if body:
                        return body
            except Exception:
                continue
        try:
            return (history.text_for(path) or "").strip()
        except Exception:
            return ""

    def _show_shot_ocr(self, text=None):
        if text is None:
            text = self._saved_ocr_text(getattr(self, "_gal_cur", "")) or None
        self.txt_ocr.configure(state="normal")
        self.txt_ocr.delete("1.0", "end")
        if text is None:
            self._placeholder(self.txt_ocr, t("ph_ocr"))
        else:
            self.txt_ocr._ph = False
            self.txt_ocr.insert("end", text)
            self.txt_ocr.configure(state="disabled", fg=T.text)
        self.btn_ocr_read.configure_state("normal" if text and text.strip() else "disabled")

    def _placeholder(self, w, text):
        w.configure(state="normal")
        w.insert("1.0", text)
        w.configure(state="disabled", fg=T.dim2)
        w._ph = True

    def _layout_shot_empty_state(self, event):
        if not self.shot_prev.find_withtag("shot_empty"):
            return
        s = T.scale
        cx, cy = event.width / 2, event.height / 2
        compact = event.height < round(96 * s)
        for item in (self._shot_empty_badge, self._shot_empty_icon):
            self.shot_prev.itemconfigure(item, state="hidden" if compact else "normal")
        margin = round(24 * s)
        text_width = max(1, event.width - 2 * margin)
        self.shot_prev.itemconfigure(self._shot_empty_title, width=text_width)
        if self._shot_empty_hint is not None:
            self.shot_prev.itemconfigure(self._shot_empty_hint, width=text_width)
        if compact:
            if self._shot_empty_hint is None:
                self.shot_prev.coords(self._shot_empty_title, cx, cy)
            else:
                title_box = self.shot_prev.bbox(self._shot_empty_title)
                hint_box = self.shot_prev.bbox(self._shot_empty_hint)
                gap = round(4 * s)
                self.shot_prev.coords(self._shot_empty_title, cx, cy - (hint_box[3] - hint_box[1] + gap) / 2)
                self.shot_prev.coords(self._shot_empty_hint, cx, cy + (title_box[3] - title_box[1] + gap) / 2)
            return

        radius = max(1, int(17 * s))
        icon_y = cy - int(18 * s)
        self.shot_prev.coords(self._shot_empty_badge,
                              cx - radius, icon_y - radius,
                              cx + radius, icon_y + radius)
        self.shot_prev.coords(self._shot_empty_icon, cx, icon_y)
        self.shot_prev.coords(self._shot_empty_title, cx, cy + int(7 * s))
        if self._shot_empty_hint is not None:
            self.shot_prev.coords(self._shot_empty_hint, cx, cy + int(29 * s))

    def _append(self, w, text, *spans):
        start_line = 1
        if getattr(w, "_ph", False):
            w.configure(state="normal")
            w.delete("1.0", "end")
            w.configure(fg=T.text)
            w._ph = False
        elif w is getattr(self, "txt_lang", None):
            try:
                start_line = int(w.index("end-1c").split(".")[0])
            except Exception:
                start_line = 1
        w.configure(state="normal")
        if spans:
            w.insert("end", text, (), *spans, "\n", ())
        else:
            w.insert("end", text + "\n")
        w.see("end")
        w.configure(state="disabled")
        if w is getattr(self, "txt_lang", None):
            self._set_lang_empty_state()
            self._style_lang_result_rows(start_line)

    def _copy_widget(self, w):
        text = "" if getattr(w, "_ph", False) else w.get("1.0", "end").strip()
        if not text:
            self.toast.show(tr("没有可复制的内容"), "warn")
            return
        if copy_text(text):
            self.toast.show(t("msg_copied") % len(text), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def _plain_transcript(self, text):
        """去掉每行开头的 `[起-止]` 时间轴；没有时间轴的行（手写备注）原样留下。"""
        out = []
        for raw in str(text or "").splitlines():
            timing = match_transcript_timing(raw)
            out.append(raw[timing[0].end():].strip() if timing else raw.rstrip())
        return chr(10).join(out).strip()

    def _audio_txt_menu_items(self):
        """录音页稿件右键菜单项（抽出来方便测试，不用真的弹菜单）。"""
        return [
            (t("btn_copy_all"), self.copy_transcript),
            (t("btn_copy_plain"), lambda: self._copy_plain_text(self.txt_a)),
            (None, None),
            (t("btn_lang_read"), self._enlarge_audio_txt),
            (t("btn_select_all"), lambda: self._select_all(self.txt_a)),
        ]

    def _audio_txt_menu(self, e):
        """录音页稿件右键：带/不带时间轴复制、全文、全选。"""
        menu = tk.Menu(self.root, tearoff=0)
        for label, cmd in self._audio_txt_menu_items():
            if label is None:
                menu.add_separator()
            else:
                menu.add_command(label=label, command=cmd)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _enlarge_audio_txt(self, e=None):
        """把录音稿放到全文窗口里读：正文框只占右栏，长稿看着费劲。"""
        widget = self.txt_a
        text = widget.get("1.0", "end").strip()
        if not text or getattr(widget, "_ph", True):
            return
        self._text_window(t("card_transcript"), text, reading=True)

    def _select_all_focused(self, event=None):
        """Ctrl+A：在获得焦点的文本框里全选。非文本控件原样放行。"""
        widget = getattr(event, "widget", None)
        if widget is None:
            return None
        try:
            kind = widget.winfo_class()
        except Exception:
            return None
        try:
            if kind == "Text":
                widget.tag_add("sel", "1.0", "end-1c")
                widget.mark_set("insert", "1.0")
                widget.see("insert")
            elif kind in ("Entry", "TEntry", "TCombobox", "Combobox"):
                widget.selection_range(0, "end")
                widget.icursor("end")
            else:
                return None
        except Exception:
            return None
        return "break"

    def _select_all(self, widget):
        try:
            widget.tag_add("sel", "1.0", "end-1c")
            widget.mark_set("insert", "1.0")
        except Exception:
            pass

    def _copy_plain_text(self, widget):
        """任意文本控件：去掉行首时间轴后复制。"""
        text = "" if getattr(widget, "_ph", False) else widget.get("1.0", "end")
        body = self._plain_transcript(text)
        if not body:
            self.toast.show(t("msg_need_text"), "warn")
            return
        if copy_text(body):
            self.toast.show(t("msg_copied_plain") % len(body), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def _copy_plain_transcript(self):
        text = "" if getattr(self.txt_t, "_ph", False) else self.txt_t.get("1.0", "end")
        body = self._plain_transcript(text)
        if not body:
            self.toast.show(t("msg_need_text"), "warn")
            return
        if copy_text(body):
            self.toast.show(t("msg_copied_plain") % len(body), "ok")
        else:
            self.toast.show(t("msg_copy_failed"), "err")

    def copy_transcript(self):
        self._copy_widget(self.txt_a)

    def _current_txt(self, require_exists=True, *, use_transcript_target=False):
        """有明确的转写来源时用实际路径；否则保持同名 TXT、上次结果的查找顺序。

        `require_exists=False` 用于定位原目录，即使 TXT 已被移动或删除。
        """
        target = getattr(self, "_txt_edit_target", None) if use_transcript_target else None
        if target:
            return target if not require_exists or os.path.isfile(target) else None
        media = getattr(self, "_cur_media", None)
        if not media:
            try:
                media = clean_path(self.var_path.get())
            except Exception:
                media = ""
        # 输入框里可能是占位文案（没有扩展名），别当成路径
        if media and os.path.splitext(media)[1]:
            cands = self._txt_candidates(media)
            for cand in cands:
                if os.path.exists(cand):
                    return cand
            if not require_exists and cands:
                return cands[0]
        p = getattr(self, "_last_txt", None)
        if p and (os.path.exists(p) or not require_exists):
            return p
        return None

    def _open_last_txt(self, *, use_transcript_target=False):
        p = self._current_txt(use_transcript_target=use_transcript_target)
        if p:
            self._open_any(p)
        else:
            self.toast.show(tr("还没有转写结果 txt"), "warn")

    def _set_autosave_txt(self, value):
        self.st["autosave_transcript"] = bool(value)
        self._save_now()

    @staticmethod
    def _read_txt_edit_source(path):
        with open(path, encoding="utf-8", newline="") as stream:
            return stream.read()

    def _set_txt_edit_target(self, path, *, published=None):
        self._txt_edit_target = path
        self._txt_edit_source = None
        if published is not None:
            self._txt_edit_source = published.replace("\n", os.linesep)
        elif path:
            try:
                self._txt_edit_source = self._read_txt_edit_source(path)
            except (OSError, UnicodeError):
                pass

    def _on_txt_edited(self, _event=None):
        """编辑后防抖刷新点播时码，另按设置安排写回 TXT。"""
        if getattr(self, "_trans_busy", False):
            return                      # 还在往里追加，等它写完
        widget = getattr(self, "txt_t", None)
        if widget is not None and not getattr(widget, "_ph", False) and widget.edit_modified():
            self._cancel_txt_timing()
            self._txt_timing_job = self.root.after(250, self._refresh_txt_timing, widget)
        if not self.st.get("autosave_transcript", True):
            return
        self._cancel_txt_autosave()
        self._txt_autosave_job = self.root.after(1500, self._flush_txt_autosave)

    def _refresh_txt_timing(self, widget):
        self._txt_timing_job = None
        if self.txt_t is widget and widget.winfo_exists() and not widget._ph:
            self._tag_timestamps()

    def _cancel_txt_timing(self):
        job = getattr(self, "_txt_timing_job", None)
        self._txt_timing_job = None
        if job:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

    def _cancel_txt_autosave(self):
        job = getattr(self, "_txt_autosave_job", None)
        self._txt_autosave_job = None
        if job:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

    def _pending_transcript_edit(self):
        if not self.st.get("autosave_transcript", True):
            return None
        txt = getattr(self, "txt_t", None)
        target = getattr(self, "_txt_edit_target", None)
        if not target or txt is None or getattr(txt, "_ph", False) or not txt.edit_modified():
            return None
        return txt, target

    def _flush_txt_autosave(self, _event=None):
        """把编辑后的转写结果写回它来源的那个 txt（不新建文件）。"""
        self._cancel_txt_autosave()
        if getattr(self, "_trans_busy", False):
            return False
        edit = self._pending_transcript_edit()
        if not edit or not os.path.isfile(edit[1]):
            return False
        return self._write_transcript_edit(*edit)

    def _write_transcript_edit(self, txt, target):
        source = self._txt_edit_source

        def read_source():
            try:
                return self._read_txt_edit_source(target)
            except (FileNotFoundError, UnicodeError) as error:
                raise _TranscriptSourceChanged from error

        def check_source():
            if read_source() != source:
                raise _TranscriptSourceChanged

        try:
            text = txt.get("1.0", "end-1c").rstrip() + "\n"
            current = read_source()
            if current.replace("\r\n", "\n").replace("\r", "\n") == text:
                self._txt_edit_source = current
                txt.edit_modified(False)
                return False
            if current != source:
                raise _TranscriptSourceChanged
            with _staged_export(target, prefix=".lqa-text-", replace_existing=True,
                                before_publish=check_source) as stream:
                stream.write(text)
        except _TranscriptSourceChanged:
            self.toast.show(t("msg_txt_autosave_conflict"), "warn")
            return False
        except Exception as error:
            self.toast.show(t("msg_txt_autosave_fail") % error, "err")
            return False
        self._set_txt_edit_target(target, published=text)
        txt.edit_modified(False)
        try:
            self.lb_txt_saved.configure(text=t("msg_saved_at") % shorten(target, 70))
        except Exception:
            pass
        return True

    def _save_as(self, widget):
        """把转写结果另存到指定位置（默认文件名带时间戳）。"""
        try:
            text = widget.get("1.0", "end").strip()
        except Exception:
            text = ""
        if not text or getattr(widget, "_ph", False):
            self.toast.show(tr("还没有转写结果 txt"), "warn")
            return
        init = "transcript_%s.txt" % time.strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".txt", initialfile=init,
            filetypes=[("Text", "*.txt"), (t("filetype_all"), "*.*")], title=t("btn_save_as"))
        if not path:
            return
        try:
            with _staged_export(path, prefix=".lqa-text-", replace_existing=True) as stream:
                stream.write(text + "\n")
            if widget is self.txt_t:
                self._last_txt = path
                self._set_txt_edit_target(path, published=text + "\n")
                widget.edit_modified(False)
            elif widget is self.txt_a:
                self._audio_txt_path = path
            self.toast.show(t("msg_saved_at") % path, "ok")
        except Exception as e:
            self.toast.show(t("msg_txt_save_fail") % (shorten(path, 30), e), "err")

    def _open_txt_dir(self):
        p = self._current_txt(require_exists=False, use_transcript_target=True)
        if p and os.path.exists(p):
            self._open_any(p, reveal=True)
        elif p:
            if not self._open_any(os.path.dirname(p)):
                self.toast.show(tr("还没有转写结果 txt"), "warn")
        else:
            self.toast.show(tr("还没有转写结果 txt"), "warn")

    def _match_transcript_to_lang(self):
        text = self.txt_t.get("1.0", "end").strip()
        if not text or getattr(self.txt_t, "_ph", False):
            self.toast.show(tr("先转写或粘贴文本"), "warn")
            return
        db = self.st.get("langpack_db", "")
        if not db or not os.path.exists(db):
            self.toast.show(self._langdb_problem_message(), "err")
            return
        self.status(tr("匹配语言包中…"))
        threading.Thread(target=self._ocr_match_worker, args=(text, db, "log_t"), daemon=True).start()

    def _play_media(self):
        p = getattr(self, "_cur_media", None)
        if not p or not os.path.exists(p):
            self.toast.show(t("msg_no_media"), "warn")
            return
        try:
            popen_hidden(["ffplay", "-nodisp", "-autoexit", p])
        except Exception as e:
            self.toast.show(t("msg_play_fail") % e, "err")

    def _tag_timestamps(self):
        self.txt_t.tag_remove("ts", "1.0", "end")
        self.txt_t.tag_remove("cjk_wrap", "1.0", "end")
        self.txt_t.tag_config("ts", foreground=T.dim2, font=(T.f_num, T.fs_caption), underline=True)
        self.txt_t.tag_config("cjk_wrap", wrap="char")
        text = self.txt_t.get("1.0", "end")
        cjk = re.compile(r"[^\S\n]*[\u3000-\u30ff\u3400-\u9fff]")
        for line_number, line in enumerate(text.split("\n"), 1):
            timing = match_transcript_timing(line)
            if timing is None:
                continue
            start_column, end_column = timing[0].span("marker")
            start = f"{line_number}.{start_column}"
            end = f"{line_number}.{end_column}"
            self.txt_t.tag_add("ts", start, end)
            # 连续汉字和假名允许在字间换行，避免时间戳落在单独一行。
            if cjk.match(line, end_column):
                self.txt_t.tag_add("cjk_wrap", start + " linestart", end + " lineend")
        if self.txt_t.tag_bind("ts", "<Button-1>", None):
            return
        # Text 标签不支持 cursor 配置；用进出标签事件切换光标。
        # 指针停在时间戳上时关窗口，<Leave> 会在控件销毁后触发：
        # 直接 configure 会抛 TclError（全量用例里偶发一次），先探活。
        def _set_cursor(shape):
            try:
                if self.txt_t.winfo_exists():
                    self.txt_t.configure(cursor=shape)
            except tk.TclError:
                pass

        self.txt_t.tag_bind("ts", "<Enter>", lambda e: _set_cursor("hand2"))
        self.txt_t.tag_bind("ts", "<Leave>", lambda e: _set_cursor("xterm"))
        self.txt_t.tag_bind("ts", "<Button-1>", self._jump_ts)

    def _play_from(self, seconds):
        """从第 seconds 秒开始播放当前媒体；失败要说出来（以前是静默 pass）。"""
        p = getattr(self, "_cur_media", None)
        if not p or not os.path.exists(p):
            self.toast.show(t("msg_no_media"), "warn")
            return False
        try:
            popen_hidden(["ffplay", "-nodisp", "-autoexit", "-ss", str(seconds), p])
            return True
        except Exception as e:
            # 常见是没装 ffplay（它随 ffmpeg 一起发行，但有的精简包只有 ffmpeg.exe）：
            # 以前点时间戳毫无反应，看起来像按钮坏了
            self.toast.show(t("msg_play_fail") % e, "err")
            return False

    def _jump_ts(self, e=None):
        try:
            position = self.txt_t.index("@%d,%d" % (e.x, e.y))
            line_start = self.txt_t.index(position + " linestart")
            line = self.txt_t.get(line_start, line_start + " lineend")
        except (AttributeError, tk.TclError):
            return
        timing = match_transcript_timing(line)
        if timing is None:
            return
        match, start_seconds, _end_seconds = timing
        start_column, end_column = match.span("marker")
        if not start_column <= int(position.split(".")[1]) < end_column:
            return
        start_text = match.group("start")
        seconds = str(start_seconds) if ":" in start_text else start_text.replace(",", ".")
        self._play_from(seconds)

    def _diff_transcript(self):
        """当前转写和另一份 txt 的词级差异：复测时看这句到底改没改。"""
        current = self.txt_t.get("1.0", "end").strip()
        if not current or getattr(self.txt_t, "_ph", False):
            self.toast.show(t("msg_need_text"), "warn")
            return
        other = filedialog.askopenfilename(
            filetypes=[("Text", "*.txt"), (t("filetype_all"), "*.*")],
            title=t("diff_text_title"))
        if not other:
            return
        try:
            body = read_text(other)
        except (OSError, UnicodeError) as e:
            self.toast.show(t("msg_diff_read_fail") % shorten(str(e), 80), "err")
            return
        # 两边都要归一（引号、大小写、标点）：只归一一边，差异里会冒出成片的
        # 「start→Start」这种其实没改的替换，真正改动的那一处被淹掉
        before, after = normalize_quotes(body).strip(), normalize_quotes(current).strip()
        if before == after:
            self.toast.show(t("msg_text_diff_same"), "ok")
            return
        lines = [t("rep_shot") % other, t("msg_text_diff_legend"), "", word_diff(before, after)]
        self._text_window(t("diff_text_title"), chr(10).join(lines), reading=True)

    def _export_csv(self):
        self._export_csv_from(self.txt_t)

    def _export_csv_from(self, widget):
        text = widget.get("1.0", "end").strip()
        if not text:
            self.toast.show(tr("没有可导出的转写结果"), "warn")
            return
        rows = list(iter_transcript_rows(text))
        if not rows:
            self.toast.show(tr("没解析到带时间戳的行"), "warn")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")],
                                            title=t("dlg_export_transcript"))
        if not path:
            return
        try:
            with _csv_writer(path, replace_existing=True) as writer:
                writer.writerow(["start", "end", "text"])
                writer.writerows(rows)
            self.toast.show(t("msg_exported") % len(rows), "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    def _export_srt(self):
        self._export_srt_from(self.txt_t)

    def _export_srt_from(self, widget):
        """把转写结果另存为 SRT 字幕（时间轴来自每行的 [起-止]）。

        转写页与录音页共用：两边的稿子格式相同（都是 `[起-止] 正文`），
        只有文本框不同，别再各写一份。
        """
        text = widget.get("1.0", "end").strip()
        if not text or getattr(widget, "_ph", False):
            self.toast.show(tr("没有可导出的转写结果"), "warn")
            return
        srt = to_srt(text)
        if not srt:
            self.toast.show(tr("没解析到带时间戳的行"), "warn")
            return
        path = filedialog.asksaveasfilename(defaultextension=".srt",
                                            filetypes=[("SRT", "*.srt")],
                                            title=t("btn_export_srt"))
        if not path:
            return
        try:
            with _staged_export(path, prefix=".lqa-text-", replace_existing=True) as stream:
                stream.write(srt)
            n = srt.count(" --> ")
            self.toast.show(t("msg_exported") % n, "ok")
        except Exception as e:
            self.toast.show(self._export_err(e), "err")

    # ---------- 截图 ----------
    def _ensure_out_folder(self, folder):
        """截图/录音/录屏前确认目录还在：运行中把 captures 删掉、挪走、盘符重连都很常见。

        没有这一步时，目录一没，所有捕获都只报一句「截图失败/录制失败」，
        用户得重启程序才会好。
        """
        try:
            os.makedirs(folder, exist_ok=True)
            return True
        except Exception as exc:
            self.toast.show(t("msg_out_dir_missing") % (shorten(folder, 40), exc), "err")
            return False

    def _save_area_shot(self, img, box, window_title=""):
        """区域截图落盘：窗口标题由调用方在覆盖层出现前抓好传进来。"""
        return self._save_shot(img.crop(box), "_area", window_title=window_title)

    def _save_shot(self, img, tag="", *, window_title=None):
        if not self._ensure_out_folder(self.out_shot):
            return ""
        if self.st.get("shot_watermark", True):
            import annotate
            img = annotate.watermark(img, self.st.get("shot_module", ""))
        fmt = self.st.get("shot_format", "png")
        ext = ".jpg" if fmt == "jpg" else ".png"
        preferred = os.path.join(
            self.out_shot, "shot_%s%s%s" % (time.strftime("%Y%m%d_%H%M%S"), tag, ext))
        if fmt == "jpg":
            img = img.convert("RGB")
        staged = tempfile.NamedTemporaryFile(
            mode="wb", dir=os.path.dirname(os.path.abspath(preferred)),
            prefix=".lqa-shot-", suffix=".tmp", delete=False,
        )
        try:
            with staged:
                if fmt == "jpg":
                    # 截图大多是文字：Pillow 默认 quality=75 且 4:2:0 色度抽样，
                    # 小字边缘会被糊出彩色噪点。92 + 不做抽样能把字形留住
                    # （体积约为默认档的 1.5–2 倍，仍远小于 PNG）。
                    img.save(staged, format="JPEG", quality=92, subsampling=0)
                else:
                    img.save(staged, format="PNG")
            for attempt in range(3):
                path = unique_path(preferred)
                try:
                    publish_new_file(staged.name, path)
                except FileExistsError:
                    if attempt == 2:
                        raise
                else:
                    break
        finally:
            try:
                os.unlink(staged.name)
            except OSError:
                pass
        if window_title is None:
            try:
                window_title = foreground_window_title()
            except Exception:
                window_title = ""
        self._shot_window_titles.pop(path, None)
        if window_title:
            self._shot_window_titles[path] = window_title
            if len(self._shot_window_titles) > SHOT_REPORT_WINDOW_LIMIT:
                self._shot_window_titles.pop(next(iter(self._shot_window_titles)))
        self._hist_add("shot", path)
        # 画廊刷新要重建缩略图（约 0.2s）、写剪贴板约 0.13s，都别压在截图动作上；
        # 但先指好当前截图，否则「存完自动 OCR」会去读上一张
        self._set_current_shot(path)
        self.root.after(150, self._load_gallery)
        self._set_shot_caption(path, img.size)
        try:
            want_copy = bool(self.sw_after.get())
        except Exception:
            want_copy = True
        if want_copy:
            def _copy():
                if not copy_image(img):
                    return
                # 记下来：150ms 后的画廊刷新会重设这行文字，得让它知道这张已复制
                self._shot_copied_path = path
                try:
                    if getattr(self, "_gal_cur", None) == path:
                        self._set_shot_caption(path, img.size, copied=True)
                except Exception:
                    pass
            self.root.after(80, _copy)
        self.toast.show(t("msg_saved") % os.path.basename(path), "ok")
        if getattr(self, "sw_ocr_after", None) is not None and self.sw_ocr_after.get():
            # 截图页开关：存完自动做一次 OCR，省掉再点一次按钮
            # 60ms 内用户可能已经点了别的画廊图片：把这张钉死在闭包里
            self.root.after(60, lambda p=path: self._do_ocr(p))
        return path

    def _schedule_gallery(self):
        """切到截图页时再解码缩略图；同一时间只排一次。"""
        if getattr(self, "_gal_loaded", False):
            return
        self._gal_loaded = True
        self._load_gallery()

    OUT_DIR_LABELS = {"shot": "msg_out_dir_gone_shot",
                      "audio": "msg_out_dir_gone_audio",
                      "screen": "msg_out_dir_gone_screen"}

    def _autostop_value(self, key, choices):
        """读设置里的定时停止秒数；不在可选列表里就退回「0（不限）」。"""
        try:
            stored = str(self.st.get(key, "0") or "0").strip()
        except Exception:
            stored = "0"
        return stored if stored in tuple(choices) else "0"

    def _warn_out_dir_gone(self, folder, kind="shot"):
        """输出目录被删/换盘时提醒一次：列表只会空着，看起来像「什么都没做」。

        截图、录音、录像三类目录各自记一次（`_out_dir_gone_warned` 存路径集合），
        目录回来后从集合里去掉，下次再丢还能再提醒。
        """
        warned = getattr(self, "_out_dir_gone_warned", None)
        if not isinstance(warned, set):
            warned = self._out_dir_gone_warned = set()
        try:
            key = os.path.normcase(os.path.abspath(folder or "."))
        except Exception:
            key = folder or ""
        try:
            gone = not os.path.isdir(folder)
        except Exception:
            gone = False
        if not gone:
            warned.discard(key)
            return
        if key in warned:
            return
        warned.add(key)
        msg = t(self.OUT_DIR_LABELS.get(kind, "msg_out_dir_gone_shot")) % shorten(folder, 60)
        self.status(msg)
        self.toast.show(msg, "warn")

    @staticmethod
    def _dir_stamp(folder):
        """目录的「版本号」：文件增删会改动目录 mtime（截图/录音两条列表共用）。"""
        try:
            return os.stat(folder).st_mtime_ns
        except (OSError, ValueError):
            return None

    def _refresh_gallery_if_changed(self):
        """目录变了才重扫画廊：外部拷进来的截图、被删掉的文件都能反映出来。

        重扫会重建缩略图并自动选一张展示；这里把当前这张设为优先，别让
        「切回页面」把你正在看的那张换掉（它已经不在目录里时才会退到最新一张）。
        """
        if not getattr(self, "_gal_loaded", False):
            return
        stamp = self._dir_stamp(self.out_shot)
        if stamp is not None and stamp == getattr(self, "_gal_dir_stamp", None):
            return
        current = getattr(self, "_gal_cur", None)
        if current not in (getattr(self, "_gal_all", None) or []):
            current = None
        self._gal_prefer = current
        self._load_gallery()

    def _load_gallery(self):
        try:
            if not self.root.winfo_exists() or not self.gal_frame.winfo_exists():
                return
        except Exception:
            return
        d = self.out_shot
        self._warn_out_dir_gone(d, "shot")
        files = []
        mt = {}
        try:
            # 用 scandir + entry.stat()：Windows 下 os.path.getmtime 每个文件要单开
            # 一次句柄（杀软还会插一脚），1500 张截图光取时间就 0.19s；
            # FindFirstFile 已经带回了时间，这里能降到 0.01s。
            with os.scandir(d) as it:
                for entry in it:
                    if entry.name.lower().endswith((".png", ".jpg", ".jpeg")):
                        try:
                            m = entry.stat().st_mtime
                        except OSError:
                            continue
                        files.append((m, entry.path))
                        mt[entry.path] = m
        except Exception:
            pass
        # 同一秒连拍时 mtime 相同，得再按 -1/-2 后缀排，否则最新那张会排到后面
        def _order(item):
            mtime, path = item
            stem = os.path.splitext(os.path.basename(path))[0]
            m = re.search(r"-(\d+)$", stem)
            return (mtime, stem[:m.start()] if m else stem, int(m.group(1)) if m else 0)

        files.sort(key=_order, reverse=True)
        self._gal_dir_stamp = self._dir_stamp(d)
        self._gal_all = [p for _, p in files]
        limit = self._gallery_limit()
        files = files[:limit]
        for w in self._gal_viewport.winfo_children():
            w.destroy()
        self._gal_tiles = {}
        self._gal_thumbs = []
        self._gal_paths = [p for _, p in files]
        from PIL import Image, ImageTk
        cache = getattr(self, "_thumb_cache", {})
        new_cache = {}
        width = int(GAL_THUMB[0] * T.scale)
        height = round(GAL_THUMB[1] * T.scale)
        inset = max(2, round(3 * T.scale))
        thumb_size = (max(1, width - 2 * inset), max(1, height - 2 * inset))
        for p in self._gal_paths:
            # 缩略图缓存：2K 截图解码一次约 0.13s，12 张就是 1.6s；
            # 每次截图都重解一遍会让连拍明显卡顿
            # 时间取上面扫到的那份，别再 stat 一次；尺寸进 key，换缩放要重解
            key = (p, mt.get(p, 0), thumb_size)
            tkimg = cache.get(key)
            new_cache[key] = tkimg
            try:
                if tkimg is None:
                    with Image.open(p) as im:
                        im.thumbnail(thumb_size)
                        tkimg = ImageTk.PhotoImage(im)
                    new_cache[key] = tkimg
                self._gal_thumbs.append(tkimg)
                tile = tk.Canvas(self._gal_viewport, width=width, height=height, bg=T.surface2,
                                 bd=0, highlightthickness=0, cursor="hand2")
                tile.create_rectangle(0, 0, width - 1, height - 1, outline=T.border)
                tile.create_image(width / 2, height / 2, image=tkimg)
                tile.create_rectangle(1, 1, width - 2, height - 2, outline=T.accent,
                                      width=max(2, round(2 * T.scale)),
                                      state="hidden", tags="selected")
                tile.bind("<Button-1>", lambda e, path=p: self._show_gal(path))
                tile.bind("<Button-3>", lambda e, path=p: self._gal_menu(e, path))
                self._gal_tiles[p] = tile
            except Exception:
                continue
        self._gal_has_more = len(self._gal_all) > limit
        self._gal_strip_first = 0
        self.gal_frame.configure(height=height if self._gal_tiles or self._gal_has_more else 1)
        self._thumb_cache = new_cache
        prefer = getattr(self, "_gal_prefer", None)
        self._gal_prefer = None
        target = prefer if prefer in self._gal_tiles else (
            self._gal_paths[0] if self._gal_paths else None)
        if target:
            self._show_gal(target)
        else:
            self._layout_gallery_strip()

    def _layout_gallery_strip(self, _event=None, *, scroll=0):
        """Arrange whole thumbnails in one row and keep the existing More action visible."""
        right = self.gal_frame.winfo_width()
        if right <= 1:
            return
        more = self._gal_more_button
        if self._gal_has_more and right >= more.winfo_reqwidth():
            right -= more.winfo_reqwidth()
            more.place(x=right, y=0)
        else:
            more.place_forget()
        tiles = tuple(self._gal_tiles.items())
        previous, following = self._gal_strip_arrows
        if not tiles:
            self._gal_viewport.place_forget()
            previous.place_forget()
            following.place_forget()
            return

        gap = 6
        tile = tiles[0][1]
        step = tile.winfo_reqwidth() + gap
        capacity = right // step
        arrow_step = previous.winfo_reqwidth() + gap
        if capacity < len(tiles) and right >= 2 * arrow_step + step:
            right -= 2 * arrow_step
            capacity = right // step
            previous.place(x=right, y=0)
            following.place(x=right + arrow_step, y=0)
        else:
            previous.place_forget()
            following.place_forget()

        if capacity:
            self._gal_viewport.place(x=0, y=0, width=right, height=tile.winfo_reqheight())
        else:
            self._gal_viewport.place_forget()
        first = max(0, min(len(tiles) - capacity, self._gal_strip_first + scroll))
        if not scroll and capacity:
            selected = next((i for i, (path, _) in enumerate(tiles)
                             if path == getattr(self, "_gal_cur", None)), None)
            if selected is not None:
                first = max(min(first, selected), selected - capacity + 1)
        self._gal_strip_first = first
        last = first + capacity
        for i, (_, tile) in enumerate(tiles):
            if first <= i < last:
                tile.place(x=(i - first) * step, y=0)
            else:
                tile.place_forget()
        for arrow, enabled in ((previous, first > 0), (following, last < len(tiles))):
            state = "normal" if enabled else "disabled"
            if arrow._state in ("disabled", "normal") and arrow._state != state:
                arrow.configure_state(state)

    def _gal_page_size(self):
        """每页缩略图数：按卡片实际宽度与当前界面缩放算，留出「更多」按钮的位置。"""
        try:
            # 窗口还没布局完（首次加载常见）：先用默认值，布局完成后的刷新会修正
            return gal_page_size(self.gal_frame.winfo_width(), T.scale,
                                 more=self._gal_more_width)
        except Exception:
            return 12

    def _gallery_limit(self):
        """当前显示几张缩略图：至少一页，或「更多」累计到的数量。

        以前 `_more_gallery` 只加了 `_gal_limit`，`_load_gallery` 却硬用一页的数，
        于是「更多」点了跟没点一样，更早的截图在界面上永远看不到。
        """
        try:
            page = int(self._gal_page_size())
        except Exception:
            page = 1
        try:
            wanted = int(getattr(self, "_gal_limit", 0) or 0)
        except Exception:
            wanted = 0
        return max(page, wanted)

    def _more_gallery(self):
        self._gal_limit = getattr(self, "_gal_limit", self._gal_page_size()) + self._gal_page_size()
        self._load_gallery()

    def _gal_menu_items(self, path):
        """画廊右键菜单项（抽出来方便测试，不用真的弹菜单）。"""
        return [
            (t("btn_open_file"), lambda: self._open_any(path)),
            (t("btn_copy_path"), lambda: self._copy_with_toast(path)),
            (t("btn_open_dir"), lambda: self._open_any(path, reveal=True)),
            (t("btn_file_info"), lambda: self._gal_info(path)),
            (None, None),
            (t("btn_del_file"), lambda: self._del_gal(path)),
        ]

    def _gal_menu(self, e, path):
        menu = tk.Menu(self.root, tearoff=0)
        for label, cmd in self._gal_menu_items(path):
            if label is None:
                menu.add_separator()
            else:
                menu.add_command(label=label, command=cmd)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _gal_info(self, path):
        try:
            size = human_size(os.path.getsize(path))
            from PIL import Image
            with Image.open(path) as im:
                dim = "%dx%d" % im.size
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
            self.toast.show("%s · %s · %s" % (dim, size, when), "ok")
        except Exception as ex:
            self.toast.show(tr("读取信息失败：%s") % ex, "err")

    SHOT_DERIVED_TAGS = ("_annotated", "_suspect", "_diff")

    def _shot_derived(self, path):
        """截图的同名派生物：OCR 文本、标注图、圈注图、差异图。

        后缀可以叠加：在 `x_annotated.png` 上再跑一次判读圈注会出 `x_annotated_suspect.png`，
        只按「原图 + 一个后缀」拼名字会漏掉它，删完画廊里还留着一张。
        所以按「词干以原图开头、剩下部分全是已知后缀」判断，叠几层都能认出来。
        """
        stem, ext = os.path.splitext(path)
        folder, base = os.path.split(stem)
        tags = tuple(tag.lower() for tag in self.SHOT_DERIVED_TAGS)
        ext = ext.lower()

        def is_derived_stem(other_stem):
            if not other_stem or not other_stem.lower().startswith(base.lower()):
                return False
            rest = other_stem[len(base):].lower()
            while rest:
                for tag in tags:
                    if rest.startswith(tag):
                        rest = rest[len(tag):]
                        break
                else:
                    return False
            return True

        found = []
        try:
            names = os.listdir(folder or ".")
        except OSError:
            names = []
        for name in names:
            other_stem, other_ext = os.path.splitext(name)
            if other_stem == base or not is_derived_stem(other_stem):
                continue
            if other_ext.lower() not in (ext, ".txt"):
                continue
            found.append(os.path.join(folder, name))
        plain_txt = stem + ".txt"
        if os.path.exists(plain_txt) and plain_txt not in found:
            found.append(plain_txt)
        return found

    def _del_gal(self, path):
        """删除截图：确认后连同名派生物一起删，并清掉历史索引。

        与录音/录屏/历史页共用 `_delete_media_files()`：确认文案与「删了几个」只有一份口径。
        """
        self._delete_media_files(path, on_done=self._load_gallery)

    def _gal_key(self, delta):
        """截图页按 ←/→ 翻画廊。焦点在输入类控件里时不动，避免抢走光标移动。"""
        if self.cur != "shot":
            return None
        try:
            w = self.root.focus_get()
            if w is not None and w.winfo_class() in (
                    "Entry", "TEntry", "Text", "TCombobox", "Listbox", "Spinbox"):
                return None
        except Exception:
            pass
        paths = getattr(self, "_gal_paths", [])
        if len(paths) < 2:
            return None
        try:
            idx = paths.index(getattr(self, "_gal_cur", None))
        except ValueError:
            idx = 0
        idx = max(0, min(len(paths) - 1, idx + delta))
        if paths[idx] != getattr(self, "_gal_cur", None):
            self._show_gal(paths[idx])
        return "break"

    def _set_current_shot(self, path):
        if getattr(self, "_gal_cur", None) != path:
            self._gal_cur = path
            # 标注模式下换了图：标注会话跟着换到新图。以前 _ann_src 还指着上一张，
            # 在新图上拖框会把框画到旧图上，画面还会跳回旧图的标注版。
            if getattr(self, "_annotate_mode", False) and path != getattr(self, "_ann_out", ""):
                self._ann_src = path
                self._ann_boxes = []
                self._ann_out = ""
                self._ann_created = False
                self._sync_ann_undo()
            if not self.is_lite:
                self._show_shot_ocr()
            # 匹配结果属于某一张图：换图后旧结果不能再被导出成「这一张」的
            if getattr(self, "_match_shot", None) not in (None, path):
                self._match_results = None
                self._match_shot = None

    def _show_gal(self, path):
        if getattr(self, "_gal_cur", None) != path:
            self._gal_zoom = 1.0  # 换图重置缩放
        self._set_current_shot(path)
        for candidate, tile in self._gal_tiles.items():
            tile.itemconfigure("selected", state="normal" if candidate == path else "hidden")
        self._layout_gallery_strip()
        self._gal_origin = (0, 0)
        try:
            from PIL import Image
            with Image.open(path) as im:
                orig_w, orig_h = im.size
                self._set_shot_caption(path, (orig_w, orig_h),
                                       copied=getattr(self, "_shot_copied_path", None) == path)
                z = getattr(self, "_gal_zoom", 1.0)
                # 缩略图行和底部文件名都可能改变预览区高度，等布局后再按画布大小适配。
                # 在别的页面用热键截图时画布可能还没布局，先用工作区尺寸估算。
                cv = self.shot_prev
                cv.update_idletasks()
                visible = cv.winfo_viewable() and cv.winfo_width() > 1 and cv.winfo_height() > 1
                if visible:
                    w, h = cv.winfo_width(), cv.winfo_height()
                else:
                    w = max(320, self.host.winfo_width() - 80)
                    h = max(180, self.host.winfo_height() - 320)
                self._paint_gallery_stage(im, (w, h), z, visible)
                cv._gallery_image_path = path
        except Exception as e:
            self.shot_prev.delete("all")
            self.shot_prev.create_text(20, 20, anchor="nw", text=tr("无法预览：%s") % e, fill=T.dim2)
            self._set_shot_caption(path)

    def _set_shot_caption(self, path, size=None, *, copied=False):
        self._shot_caption = (os.path.basename(path), size, copied)
        self._layout_shot_caption()

    def _layout_shot_caption(self, _event=None):
        name, size, copied = self._shot_caption
        width = self.lb_shot.winfo_width()
        if not name or width <= 1:
            return
        measure = self._shot_caption_font.measure
        details = []
        if size and not self.is_lite:
            details.append("%d×%d" % size)
        if copied:
            details.append(t("shot_image_copied"))
        separator, mark = " · ", "…"
        suffix = "".join(separator + part for part in details)
        text = name + suffix
        if measure(text) > width:
            # Keep the filename's differentiating tail and extension, using actual glyph widths.
            tail = name[max(1, len(name) - 11):]
            while details and measure(mark + tail + suffix) > width:
                details.pop(0)
                suffix = "".join(separator + part for part in details)
            text = name + suffix
            if measure(text) > width:
                while tail and measure(mark + tail + suffix) > width:
                    tail = tail[1:]
                lo, hi = 0, max(0, len(name) - len(tail) - 1)
                fixed = mark + tail + suffix
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if measure(name[:mid] + fixed) <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                text = name[:lo] + fixed if measure(fixed) <= width else ""
        self.lb_shot.configure(text=text, fg=T.text)

    def _paint_gallery_stage(self, im, area, zoom, center, *, refit=False):
        from PIL import ImageTk

        w, h = area
        orig_w, orig_h = im.size
        im.thumbnail((max(1, int(w * zoom)), max(1, int(h * zoom))))
        origin = (max(0, (w - im.width) // 2), max(0, (h - im.height) // 2)) if center else (0, 0)
        cv = self.shot_prev
        photo = ImageTk.PhotoImage(im, master=cv)
        if refit:
            cv.itemconfigure("gallery_image", image=photo)
            cv.coords("gallery_image", *origin)
        else:
            cv.delete("all")
            cv.create_image(*origin, anchor="nw", image=photo, tags="gallery_image")
        self._gal_big = photo
        self._gal_origin = origin
        self._gal_scale = (im.width / max(1, orig_w), im.height / max(1, orig_h))
        self._gal_orig = (orig_w, orig_h)
        cv._gallery_image_area = area if center else None

    def _queue_gallery_stage_fit(self, event):
        cv = event.widget
        if getattr(self, "_gal_zoom", 1.0) != 1.0 or not cv.find_withtag("gallery_image"):
            return
        self._cancel_gallery_stage_fit(event)
        area = cv.winfo_width(), cv.winfo_height()
        if min(area) > 1 and area != getattr(cv, "_gallery_image_area", None):
            # Wait for resize events to settle before decoding the selected image again.
            cv._gallery_fit_job = cv.after(75, self._fit_gallery_stage, cv)

    def _cancel_gallery_stage_fit(self, event):
        cv = event.widget
        job = getattr(cv, "_gallery_fit_job", None)
        if job is not None:
            cv.after_cancel(job)
            cv._gallery_fit_job = None

    def _fit_gallery_stage(self, cv):
        cv._gallery_fit_job = None
        # Leave manual zoom and an annotation already being dragged in place.
        if (cv is not self.shot_prev or not cv.winfo_viewable()
                or getattr(self, "_gal_zoom", 1.0) != 1.0 or hasattr(self, "_ann_start")
                or not cv.find_withtag("gallery_image")):
            return
        area = cv.winfo_width(), cv.winfo_height()
        if min(area) <= 1 or area == getattr(cv, "_gallery_image_area", None):
            return
        from PIL import Image

        try:
            # The current capture can change before its preview is painted.
            with Image.open(cv._gallery_image_path) as im:
                self._paint_gallery_stage(im, area, 1.0, True, refit=True)
        except OSError:
            # Keep the last painted image if the file is no longer readable.
            pass

    def _push_to_feishu(self):
        row = self.var_feishu_row.get().strip()
        if not row.isdigit():
            self.toast.show(t("msg_need_row"), "warn")
            return
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        tok = self.st.get("feishu_token", "")
        sheet = self.st.get("feishu_sheet", "")
        col = (self.st.get("feishu_col", "I") or "I").upper()
        if not tok or not sheet:
            self.toast.show(t("msg_no_feishu"), "err")
            return
        # 列也校验一下（批量插图那边本来就有这道检查）：列写错时 lark-cli 的报错
        # 很难看懂，不如先说清「I、J 这种字母」
        if not col.isalpha() or len(col) > 2:
            self.toast.show(t("msg_bad_column") % col, "err")
            return
        d = os.path.dirname(path)
        fn = os.path.basename(path)
        cmd = ('lark-cli sheets +cells-set-image --as user --spreadsheet-token %s '
               '--sheet-id %s --range %s%s --image "./%s"' % (tok, sheet, col, row, fn))
        self.status(tr("插图到飞书 %s%s…") % (col, row))
        try:
            r = run_hidden(cmd, shell=True, cwd=d, capture_output=True,
                               text=True, encoding="utf-8", timeout=90)
        except Exception as e:
            self.toast.show(t("msg_push_fail") % e, "err")
            self.status(t("msg_ready"))
            return
        try:
            ok = bool(json.loads(r.stdout).get("ok"))
        except Exception:
            ok = False
        if ok:
            self.toast.show(tr("已插入 %s%s") % (col, row), "ok")
            self.status(tr("已插入 %s%s") % (col, row))
            # 一张接一张往下填 buglist：成功后行号自动 +1，少敲一次、也少一次
            # 「忘了改行号又把图贴到上一行」的返工
            try:
                self.var_feishu_row.set(str(int(row) + 1))
            except Exception:
                pass
        else:
            # 原因写在状态栏里没人看得到：toast 也带上，token 过期/表 id 写错时才知道改哪。
            # 认不出 JSON 说明 lark-cli 根本没按约定回话（没装、登录态失效、只打了横幅）：
            # 原因取 stderr，什么都没有就报退出码
            err = ((r.stderr or "").strip() or (r.stdout or "").strip()
                   or (t("msg_push_exit_code") % r.returncode))
            hint_key = feishu_error_hint(err)
            # 认得出原因就先把「该去改什么」说在前面，原文仍然附在后面备查
            head = t(hint_key) if hint_key else ""
            body = "%s · %s%s" % (t("msg_push_failed"),
                                  (head + "：" if head else ""), err[:80])
            self.toast.show(body, "err")
            self.status(t("msg_push_fail") % ((head + "：" if head else "") + err[:60]))

    def _batch_push_feishu(self):
        # 连点两次会开两个线程往同一列写图，行号错位很难擦——直接挡住
        if getattr(self, "_push_busy", False):
            self.toast.show(t("msg_push_busy"), "warn")
            return
        start = self.var_feishu_row.get().strip()
        if not start.isdigit():
            self.toast.show(tr("先填起始行号（数字）"), "warn")
            return
        start = int(start)
        paths = getattr(self, "_gal_paths", []) or []
        if not paths:
            self.toast.show(tr("画廊里没有截图"), "warn")
            return
        ordered = list(reversed(paths))  # 最旧 → 最新
        col = (self.st.get("feishu_col", "I") or "I").upper()
        end = start + len(ordered) - 1
        if not col.isalpha() or len(col) > 2:
            self.toast.show(t("msg_bad_column") % col, "err")
            return
        # 这一步会往真实表格里写图，写错行很难擦，先让人看一眼范围
        if not messagebox.askyesno(APP_NAME, t("msg_batch_confirm") % (
                len(ordered), col, start, end, self.st.get("feishu_sheet", "") or "?")):
            self.toast.show(t("msg_cancelled"), "warn")
            return
        self.status(t("msg_batch_pushing") % (col, start, end))
        self.toast.show(t("msg_batch_pushing") % (col, start, end), "ok")
        self._push_busy = True
        try:
            threading.Thread(target=self._batch_worker, args=(ordered, start),
                             daemon=True).start()
        except Exception as e:
            self._push_busy = False
            self.toast.show(t("msg_batch_done") % (0, len(ordered)) + " · %s" % e, "err")

    def _batch_worker(self, paths, start):
        tok = self.st.get("feishu_token", "")
        sheet = self.st.get("feishu_sheet", "")
        col = (self.st.get("feishu_col", "I") or "I").upper()
        ok, failed, hints = 0, [], []
        try:
            if not tok or not sheet:
                self.q.put(("toast", (t("msg_no_feishu"), "err")))
                return
            for i, path in enumerate(paths):
                row = start + i
                d = os.path.dirname(path)
                fn = os.path.basename(path)
                cmd = ('lark-cli sheets +cells-set-image --as user --spreadsheet-token %s '
                       '--sheet-id %s --range %s%d --image "./%s"' % (tok, sheet, col, row, fn))
                reason = ""
                try:
                    r = run_hidden(cmd, shell=True, cwd=d, capture_output=True,
                                       text=True, encoding="utf-8", timeout=90)
                except Exception as e:
                    reason = str(e)[:160]
                else:
                    try:
                        payload = json.loads(r.stdout or "{}")
                    except ValueError:
                        # stdout 不是 JSON：以前这里把 JSONDecodeError 当成失败原因，
                        # 界面上只剩「Expecting value: line 1 column 1」，
                        # 真正有用的 stderr（比如 token 过期）反而被丢掉
                        payload = None
                    if isinstance(payload, dict) and payload.get("ok"):
                        ok += 1
                    else:
                        # 优先用 stderr：stdout 往往只是那行 {"ok": false} 的 JSON
                        reason = ((r.stderr or "").strip()
                                  or (r.stdout or "").strip()
                                  or (t("msg_push_exit_code") % r.returncode))[:160]
                if reason:
                    # 失败原因得留下：lark-cli 的报错原来被 except: pass 全吞了
                    failed.append(fn)
                    hint_key = feishu_error_hint(reason)
                    if hint_key:
                        hints.append(hint_key)
                    head = (t(hint_key) + "：") if hint_key else ""
                    self._push_log("%s%d %s -> %s%s" % (
                        col, row, fn, head, reason.replace("\n", " ")))
                    self.q.put(("toast", (t("msg_push_one_fail") % (fn, head + reason[:80]),
                                          "err")))
                self.q.put(("status", t("msg_batch_progress") % (i + 1, len(paths))
                            + " · " + fn + " · "
                            + self._batch_counts(ok, len(failed), "msg_batch_ok_sofar")))
            if failed:
                head = self._names_brief(failed)
                body = (t("msg_batch_done") % (ok, len(paths))
                        + " · " + t("msg_push_failed_list") % head)
                # 整批都栽在同一个原因上时，把「该改什么」补在最后：一次修好就能重跑
                if hints and len(set(hints)) == 1:
                    body += " · " + t(hints[0])
                self.q.put(("toast", (body, "err")))
            else:
                self.q.put(("toast", (t("msg_batch_done") % (ok, len(paths)), "ok")))
            self.q.put(("status", t("msg_ready")))
        finally:
            self._push_busy = False

    def _push_log(self, line):
        """批量插图的失败明细：logs/push.log（自检/排查用，不含 token）。"""
        try:
            d = log_dir()
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "push.log")
            # 反复失败时这个文件会一直涨：跟崩溃日志一样按 1MB 轮转
            rotate_log(path, CRASH_LOG_MAX)
            with io.open(path, "a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
        except Exception:
            pass

    def _copy_shot_path(self):
        path = getattr(self, "_gal_cur", None)
        if path and copy_text(path):
            self.toast.show(tr("已复制路径"), "ok")
        else:
            self.toast.show(t("msg_pick_shot"), "warn")

    def _copy_or_show(self, text, what=""):
        """复制到剪贴板；失败（被其它程序占着）就弹窗展示，让用户手动 Ctrl+C。"""
        if copy_text(text):
            self.toast.show(t("msg_copied") % len(text), "ok")
            return True
        try:
            top = tk.Toplevel(self.root)
            top.title(t("copy_fallback_title") % (what or ""))
            top.configure(bg=T.bg)
            top.geometry("640x420")
            bar = tk.Frame(top, bg=T.bg)
            bar.pack(fill="x", padx=14, pady=(12, 6))
            tk.Label(bar, text=t("copy_fallback_hint"), bg=T.bg, fg=T.dim,
                     font=(T.f_ui, T.fs_label)).pack(side="left")
            box = tk.Text(top, bg=T.surface2, fg=T.text, bd=0, relief="flat",
                          font=(T.f_num, 9), padx=10, pady=8, wrap="word")
            box.pack(fill="both", expand=True, padx=14, pady=(0, 10))
            box.insert("1.0", text)
            box.tag_add("all", "1.0", "end")
            box.focus_set()

            def _retry():
                if copy_text(text):
                    top.destroy()
                    self.toast.show(t("msg_copied") % len(text), "ok")
                else:
                    self.toast.show(t("msg_copy_failed"), "err")

            bf = tk.Frame(top, bg=T.bg)
            bf.pack(fill="x", padx=14, pady=(0, 12))
            Button(bf, t("btn_copy_retry"), "primary", _retry, width=120, height=32).pack(side="right")
            Button(bf, t("btn_close"), "ghost", top.destroy, width=90, height=32).pack(side="right", padx=8)
        except Exception:
            self.toast.show(t("msg_copy_failed"), "err")
        return False

    def _ocr_txt_menu(self, e):
        """OCR 结果框右键：复制全文 / 全选（匹配结果也是文本，同样能复制）。"""
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label=t("btn_copy_ocr"), command=self._copy_ocr_text)
        menu.add_separator()
        menu.add_command(label=t("btn_select_all"),
                         command=lambda: self._select_all(self.txt_ocr))
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def _copy_ocr_text(self):
        """OCR 识别结果一键复制（只有文本，不带路径/时间）。"""
        try:
            if getattr(self.txt_ocr, "_ph", True):
                self.toast.show(t("msg_need_ocr"), "warn")
                return
            text = self.txt_ocr.get("1.0", "end").strip()
        except Exception:
            text = ""
        if not text:
            self.toast.show(t("msg_need_ocr"), "warn")
            return
        self._copy_or_show(text, t("btn_copy_ocr"))

    def _copy_shot_image(self):
        """把当前选中的截图本身复制到剪贴板（存图时自动复制的那个动作，手动再来一次）。"""
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        try:
            from PIL import Image
            with Image.open(path) as im:
                im.load()
                size = im.size
                ok = copy_image(im)
        except Exception as exc:
            self.toast.show(t("msg_copy_image_fail") % shorten(str(exc), 60), "err")
            return
        if not ok:
            self.toast.show(t("msg_copy_image_fail") % t("msg_clipboard_busy"), "err")
            return
        self._shot_copied_path = path
        try:
            self._set_shot_caption(path, size, copied=True)
        except Exception:
            pass
        self.toast.show(t("msg_copy_image_done") % size, "ok")

    def _copy_shot_report(self):
        """把当前截图拼成一段能直接贴进 bug 单的 Markdown。"""
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        try:
            when = time.strftime("%Y-%m-%d %H:%M:%S",
                                 time.localtime(os.path.getmtime(path)))
        except Exception:
            when = "?"
        size = "?"
        try:
            from PIL import Image
            with Image.open(path) as im:
                size = "%dx%d" % im.size
        except Exception:
            pass
        lines = [t("rep_shot") % path, t("rep_time") % when, t("rep_size") % size]
        # 模块名和水印用的是同一项设置：报告里也带上，bug 单的「模块」一栏直接抄
        module = (self.st.get("shot_module") or "").strip()
        if module:
            lines.append(t("rep_module") % module)
        win = self._shot_window_titles.get(path)
        if win:
            lines.append(t("rep_window") % win)
        if not self.is_lite:
            ocr = "" if getattr(self.txt_ocr, "_ph", True) else self.txt_ocr.get("1.0", "end").strip()
            # 跑过「匹配语言包」后结果框里是判读行（含 "=> ["），标题不能还写 OCR
            lines.append(t("rep_match") if re.search(r"=>\s*\[", ocr) else t("rep_ocr"))
            lines.append("```")
            lines.append(ocr or t("rep_no_ocr"))
            lines.append("```")
        text = chr(10).join(lines)
        self._copy_or_show(text, t("btn_copy_report"))

    def _do_annotate(self):
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        if not self._claim_job("annotate", t("btn_annotate")):
            return
        self.status(tr("判读圈注中…"))
        threading.Thread(target=self._annotate_worker, args=(path,), daemon=True).start()

    def _do_full_check(self):
        self._do_ocr(match_after=True)

    SHOT_DERIVED_SUFFIX = ("_annotated", "_suspect", "_diff")

    def _previous_gallery_shot(self, path):
        """画廊里比这张更早的最近一张（跳过标注图/圈注图/差异图这些派生物）。"""
        def is_derived(candidate):
            stem = os.path.splitext(candidate)[0].lower()
            return stem.endswith(tuple(s.lower() for s in self.SHOT_DERIVED_SUFFIX))

        shots = [p for p in (getattr(self, "_gal_all", None) or []) if not is_derived(p)]
        try:
            index = next(i for i, p in enumerate(shots) if os.path.abspath(p) == os.path.abspath(path))
        except StopIteration:
            return None
        return shots[index + 1] if index + 1 < len(shots) else None

    def _diff_previous_shot(self):
        """和上一张截图对比：改完一个 bug 又截了一张，不用每次去文件对话框里翻。"""
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        previous = self._previous_gallery_shot(path)
        if not previous or not os.path.exists(previous):
            self.toast.show(t("msg_diff_no_prev"), "warn")
            return
        self._do_diff(against=previous)

    def _do_diff(self, against=None):
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        other = against or filedialog.askopenfilename(
            filetypes=[(t("filetype_image"), "*.png *.jpg *.jpeg")],
            title=t("diff_title"))
        if not other:
            return
        if os.path.abspath(other) == os.path.abspath(path):
            self.toast.show(t("msg_diff_same"), "warn")
            return
        try:
            import annotate
            from PIL import Image
            with Image.open(path) as first, Image.open(other) as second:
                first.load()
                second.load()
                size1, size2 = first.size, second.size
                out = annotate.diff_images(first, second)
            # 输出名按扩展名派生：以前是 `path.replace(ext, "_diff.png")`，
            # 目录名里带 ".png" 会把目录也替换掉（写进不存在的路径），
            # 没有扩展名时 replace("") 会在每个字符之间塞后缀——两种都只报「对比失败」。
            out_path = os.path.splitext(path)[0] + "_diff.png"
            out.save(out_path)
            self._hist_add("shot", out_path)
            self._load_gallery()
            self._show_gal(out_path)
            if size1 != size2:
                # 尺寸不同只能等比缩放后比：说清楚，免得把「整体错位」当成真差异
                self.toast.show(t("msg_diff_resized") % (
                    size1[0], size1[1], size2[0], size2[1]), "warn")
            else:
                self.toast.show(tr("差异图已生成：%s") % os.path.basename(out_path), "ok")
        except Exception as e:
            self.toast.show(tr("对比失败：%s") % e, "err")

    def _annotate_worker(self, path):
        try:
            import annotate
            import terminology
            from PIL import Image
            terms = terminology.load_terms()
            if not terms:
                # 判读圈注全靠术语表：空表时「没有可疑术语」等于什么都没查
                warn = getattr(terminology, "LAST_FETCH_ERROR", "")
                if warn:
                    append_failure_log(log_dir(), "terms", warn)
                self.q.put(("toast", (self._term_warn_text(
                    getattr(terminology, "LAST_FETCH_ERROR_CODE", "")), "err")))
                self.q.put(("status", t("msg_ready")))
                return
            img = Image.open(path)
            out, n, details = annotate.annotate_suspicious(img, path, terms)
            if n == 0:
                self.q.put(("toast", (t("msg_annotate_none"), "warn")))
                self.q.put(("status", t("msg_ready")))
                return
            out_path = self._suspect_output_path(path)
            out.save(out_path)
            self._hist_add("shot", out_path)
            # 线程里不能直接刷新画廊/切图：会抛 main thread is not in main loop，
            # 结果图存出来了、界面却没反应
            self.q.put(("gallery_reload", None))
            self.q.put(("show_gal", out_path))
            shown = details[:20]
            lines = ["%s  |  %s: %s" % (txt[:60], t("status_suspect"),
                                         "、".join("%s→%s" % (w, z) for w, z in sus))
                     for txt, sus in shown]
            if len(details) > len(shown):
                # 明细只列前 20 条：不说的话，用户会以为可疑的就这么多
                lines.append(t("msg_annotate_more") % (len(details) - len(shown)))
            # 队列里 ocr 一律是 (图路径, 正文) 两元组：以前这里只塞了一个字符串，
            # 界面侧 `path, result = val` 直接 ValueError，判读明细一行都显示不出来
            self.q.put(("ocr", (out_path, "\n".join(lines))))
            self.q.put(("toast", (t("msg_annotate_done") % n, "ok")))
            self.q.put(("status", t("msg_ready")))
        except FileNotFoundError:
            # tesseract 没装：以前只说「更新失败」，和 OCR 页那句可操作的提示对不上
            append_failure_log(log_dir(), "annotate", "tesseract 未找到")
            self.q.put(("toast", (t("msg_ocr_no_tool"), "err")))
            self.q.put(("status", t("msg_ready")))
        except Exception as e:
            detail = " ".join(str(e).split())[:160]
            append_failure_log(log_dir(), "annotate", detail)
            self.q.put(("toast", (t("msg_annotate_fail") % detail, "err")))
            self.q.put(("status", t("msg_ready")))
        finally:
            self._finish_job("annotate")

    def _toggle_annotate_mode(self):
        self._annotate_mode = not getattr(self, "_annotate_mode", False)
        if self._annotate_mode:
            path = getattr(self, "_gal_cur", "") or ""
            if not path or not os.path.exists(path):
                # 没有任何图时进标注模式，只是兜一个十字光标：拖半天什么也不会发生
                self._annotate_mode = False
                self.toast.show(t("msg_pick_shot"), "warn")
                return
        self.shot_prev.configure(cursor="crosshair" if self._annotate_mode else "arrow")
        if self._annotate_mode:
            # 每进一次标注模式就是一个会话：从当前这张图重新开始画
            self._ann_src = getattr(self, "_gal_cur", "") or ""
            self._ann_boxes = []
            self._ann_out = ""
            self._ann_created = False
            self._ann_mask_mode = False
            self.toast.show(t("msg_annotate_on"), "ok")
        else:
            self._ann_mask_mode = False
            self.toast.show(t("msg_annotate_off"), "ok")
        self._sync_ann_undo()

    def _toggle_ann_mask(self):
        """遮挡模式：拖出来的框整块涂黑。客户名/ID/手机号要发出去时，画框盖不住。"""
        if not getattr(self, "_annotate_mode", False):
            self.toast.show(t("msg_annotate_first"), "warn")
            return
        self._ann_mask_mode = not getattr(self, "_ann_mask_mode", False)
        self.shot_prev.configure(cursor="crosshair" if self._annotate_mode else "arrow")
        self.toast.show(t("msg_ann_mask_on" if self._ann_mask_mode else "msg_ann_mask_off"), "ok")

    def _sync_ann_undo(self):
        """「撤销画框」只在标注模式下、有框可撤时才可点。"""
        btn = getattr(self, "btn_ann_undo", None)
        if btn is None:
            return
        enabled = bool(getattr(self, "_annotate_mode", False)) and bool(
            getattr(self, "_ann_boxes", []))
        try:
            btn.configure_state("normal" if enabled else "disabled")
        except Exception:
            pass

    def _zoom_shot(self, e=None):
        if getattr(self, "_annotate_mode", False):
            return
        path = getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            return
        try:
            from PIL import Image, ImageTk
            with Image.open(path) as source:
                alpha = "A" in source.getbands() or "transparency" in source.info
                im = source.convert("RGBA" if alpha else "RGB")
            iw, ih = im.size
            top = tk.Toplevel(self.root)
            top.withdraw()
            top.title(os.path.basename(path))
            top.configure(bg=T.surface)

            pad, mat = round(12 * T.scale), round(8 * T.scale)
            head_top, head_bottom = round(10 * T.scale), round(8 * T.scale)
            surface = tk.Frame(top, bg=T.surface)
            surface.pack(fill="both", expand=True)
            heading = tk.Frame(surface, bg=T.surface)
            heading.pack(fill="x", padx=pad, pady=(head_top, head_bottom))
            tk.Label(heading, text=t("card_preview"), bg=T.surface, fg=T.text,
                     font=(T.f_ui, T.fs_heading, "bold"), padx=0, pady=0).pack(side="left")
            tk.Label(heading, text=f"{iw} × {ih} px", bg=T.surface, fg=T.dim,
                     font=(T.f_num, T.fs_caption), padx=0, pady=0).pack(side="right", padx=(pad, 0))

            preview = tk.Label(surface, bg=T.surface2, bd=0, highlightthickness=1,
                               highlightbackground=T.border, padx=0, pady=0, width=1, height=1)
            preview.pack(fill="both", expand=True, padx=pad, pady=(0, pad))
            photo = drawn_size = pending = None

            def fit_image():
                nonlocal photo, drawn_size, pending
                pending = None
                w, h = preview.winfo_width(), preview.winfo_height()
                fraction = min(1.0, max(1, w - 2 * mat) / iw, max(1, h - 2 * mat) / ih)
                size = (max(1, round(iw * fraction)), max(1, round(ih * fraction)))
                if size != drawn_size:
                    # Always resample from the source, including after several resizes.
                    frame = im if size == im.size else im.resize(
                        size, Image.Resampling.LANCZOS, reducing_gap=2.0)
                    photo = ImageTk.PhotoImage(frame, master=preview)
                    preview.configure(image=photo)
                    drawn_size = size

            def schedule_fit(_event):
                nonlocal pending
                if pending is None:
                    pending = preview.after_idle(fit_image)

            def cancel_fit(_event):
                if pending is not None:
                    preview.after_cancel(pending)

            preview.bind("<Configure>", schedule_fit)
            preview.bind("<Destroy>", cancel_fit)
            top.update_idletasks()
            header_height = heading.winfo_reqheight() + head_top + head_bottom
            min_w = max(round(380 * T.scale), heading.winfo_reqwidth() + 2 * pad)
            min_h = header_height + round(190 * T.scale)
            max_w = int(self.root.winfo_screenwidth() * 0.9)
            max_h = int(self.root.winfo_screenheight() * 0.9)
            top.minsize(min(min_w, max_w), min(min_h, max_h))
            w = min(max_w, max(min_w, iw + 2 * (pad + mat + 1)))
            h = min(max_h, max(min_h, ih + header_height + pad + 2 * (mat + 1)))
            top.geometry(f"{w}x{h}")
            top.deiconify()
            dark_titlebar(top, dark=self.st.get("theme", "dark") != "light")
            top.bind("<Escape>", lambda e: top.destroy())
            top.bind("<Double-Button-1>", lambda e: top.destroy())
            top.focus_set()
        except Exception as ex:
            self.toast.show(tr("放大失败：%s") % ex, "err")

    def _zoom_wheel(self, e):
        if not getattr(self, "_gal_cur", None) or getattr(self, "_annotate_mode", False):
            return
        z = getattr(self, "_gal_zoom", 1.0)
        z = min(4.0, z * 1.2) if e.delta > 0 else max(0.2, z / 1.2)
        self._gal_zoom = z
        self._show_gal(self._gal_cur)

    def _annotate_press(self, e):
        if not getattr(self, "_annotate_mode", False):
            return
        self._ann_start = (e.x, e.y)
        if getattr(self, "_ann_mask_mode", False):
            # 遮挡时要看到「真的盖住了」：拖动过程就画成实心块
            self._ann_rect = self.shot_prev.create_rectangle(
                e.x, e.y, e.x, e.y, outline=T.red, fill=T.text, stipple="gray50", width=1)
        else:
            self._ann_rect = self.shot_prev.create_rectangle(
                e.x, e.y, e.x, e.y, outline=T.red, width=2)

    def _annotate_drag(self, e):
        if not getattr(self, "_annotate_mode", False) or not hasattr(self, "_ann_rect"):
            return
        x0, y0 = self._ann_start
        self.shot_prev.coords(self._ann_rect, x0, y0, e.x, e.y)

    def _annotate_release(self, e):
        if not getattr(self, "_annotate_mode", False) or not hasattr(self, "_ann_start"):
            return
        x0, y0 = self._ann_start
        x1, y1 = e.x, e.y
        del self._ann_start
        if hasattr(self, "_ann_rect"):
            self.shot_prev.delete(self._ann_rect)
            del self._ann_rect
        if abs(x1 - x0) < 6 or abs(y1 - y0) < 6:
            return
        sx, sy = getattr(self, "_gal_scale", (1, 1))
        # 鼠标坐标在画布上，标注仍按原图坐标保存。
        ox, oy = getattr(self, "_gal_origin", (0, 0))
        bx = sorted((int((x0 - ox) / sx), int((x1 - ox) / sx)))
        by = sorted((int((y0 - oy) / sy), int((y1 - oy) / sy)))
        self._add_annot_box(bx, by)

    def _add_annot_box(self, bx, by):
        """记下新画的一个框并重绘。bx/by 是原图像素里排好序的 (x0, x1) / (y0, y1)。"""
        if not getattr(self, "_annotate_mode", False):
            return
        if not getattr(self, "_ann_src", ""):
            self._ann_src = getattr(self, "_gal_cur", "") or ""
            self._ann_boxes = []
        self._ann_boxes = list(getattr(self, "_ann_boxes", []))
        left, right = sorted((int(bx[0]), int(bx[1])))
        top, bottom = sorted((int(by[0]), int(by[1])))
        kind = "mask" if getattr(self, "_ann_mask_mode", False) else "box"
        self._ann_boxes.append((left, top, right - left, bottom - top, kind))
        self._render_annotations()

    def _annotate_undo(self, _event=None):
        """撤掉最后一个框。以前画错一个只能重新截一张，或者将就着用。"""
        if not getattr(self, "_annotate_mode", False):
            return
        boxes = list(getattr(self, "_ann_boxes", []))
        if not boxes:
            self.toast.show(t("msg_annotate_undo_none"), "warn")
            return
        boxes.pop()
        self._ann_boxes = boxes
        self._render_annotations()

    def _suspect_output_path(self, path):
        """判读圈注的落点：跟手动画框（`_annotated`）分开，谁后跑都不该改对方的图。

        两个功能以前都写 `x_annotated.png`：先手动画了框，再点一次「判读圈注」，
        手工的框就被机器结果整张覆盖（反之亦然），而界面上只看到「圈注完成」。
        """
        stem = os.path.splitext(path)[0]
        if stem.endswith("_suspect"):
            return path          # 已经在圈注图上再跑一次：就改这一份，不再加后缀
        return sibling_with_suffix(path, "suspect")

    def _ann_output_path(self):
        """标注图的落点：同一张图整个会话只用一个文件名。

        以前每画一个框都从当前图（已是标注图）再派生一次，于是
        `x_annotated.png` → `x_annotated_annotated.png` 一路涨，
        画廊里一堆半成品，还分不清哪个是最终版。
        """
        src = getattr(self, "_ann_src", "") or ""
        out = getattr(self, "_ann_out", "") or ""
        if out:
            return out
        stem = os.path.splitext(src)[0]
        self._ann_out = src if stem.endswith("_annotated") else sibling_with_suffix(src, "annotated")
        return self._ann_out

    def _render_annotations(self):
        """按「原图 + 全部框」重画并覆盖同一份文件，撤销才有意义。"""
        src = getattr(self, "_ann_src", "") or ""
        if not src or not os.path.exists(src):
            return
        self._sync_ann_undo()
        boxes = list(getattr(self, "_ann_boxes", []))
        if not boxes:
            # 框全撤了：预览回原图。本次会话自己写出的标注文件一并删掉，
            # 免得画廊里留一张「只剩一个框」的半成品；不是本次写的就不动它。
            path = getattr(self, "_ann_out", "") or ""
            stale = path and path != src and getattr(self, "_ann_created", False)
            removed = False
            if stale:
                try:
                    os.remove(path)
                    removed = True
                except OSError:
                    removed = False
                if removed:
                    try:
                        history.delete_by_path(path)
                    except Exception:
                        pass
            if removed:
                self._ann_out = ""
                self._ann_created = False
            self._load_gallery()
            self._show_gal(src)
            self.toast.show(t("msg_annotate_cleared" if not stale or removed
                             else "msg_annotate_cleared_kept"), "ok")
            return
        try:
            import annotate
            from PIL import Image
            with Image.open(src) as source:
                out = annotate.apply_marks(source, boxes)
            path = self._ann_output_path()
            fresh = not os.path.exists(path)
            out.save(path)
            if fresh:
                self._ann_created = True
        except Exception as ex:
            self.toast.show(t("msg_annotate_fail") % ex, "err")
            return
        self._hist_add("shot", path)
        self._load_gallery()
        self._show_gal(path)
        self.toast.show(t("msg_annotate_boxes") % len(boxes), "ok")

    def _ocr_guard(self):
        """惰性初始化 OCR 串行锁；同一张图正在识别时返回 False。"""
        if getattr(self, "_ocr_lock", None) is None:
            self._ocr_lock = threading.Lock()
            self._ocr_inflight = set()
        return self._ocr_lock

    def _ocr_claim(self, path):
        self._ocr_guard()
        with self._ocr_lock:
            if path in self._ocr_inflight:
                return False
            self._ocr_inflight.add(path)
        return True

    def _ocr_release(self, path):
        self._ocr_guard()
        with self._ocr_lock:
            self._ocr_inflight.discard(path)

    def _do_ocr(self, path=None, *, match_after=False):
        path = path or getattr(self, "_gal_cur", None)
        if not path or not os.path.exists(path):
            self.toast.show(t("msg_pick_shot"), "warn")
            return
        if not self._ocr_claim(path):
            # 自动 OCR 每存一张就触发一次；同一张图上重复点/连点没必要再起一个进程
            self.status(t("msg_ocr_dup"))
            return
        # 语言必须在这里（主线程）读出来再传进线程：Tk 控件方法从后台线程调用会
        # 抛 "main thread is not in main loop"，之前 OCR 因此一直直接失败。
        cb = getattr(self, "cb_ocr_lang", None)
        try:
            langs = cb.get() if cb is not None else OCR_DEFAULT_LANG
        except Exception:
            langs = OCR_DEFAULT_LANG
        self.status(t("msg_ocr_running"))
        threading.Thread(target=self._ocr_worker, args=(path, langs),
                         kwargs={"match_after": match_after}, daemon=True).start()

    def _ocr_worker(self, path, langs=OCR_DEFAULT_LANG, *, match_after=False):
        def notify(message, level="err"):
            self.q.put(("ocr_notice", (path, (message, level))))

        try:
            try:
                with self._ocr_guard():
                    result = run_hidden(["tesseract", path, "stdout", "-l", langs],
                                        capture_output=True, text=True, encoding="utf-8",
                                        timeout=180)
            except FileNotFoundError:
                append_failure_log(log_dir(), "ocr", "tesseract 未找到")
                notify(t("msg_ocr_no_tool"))
                return
            if result.returncode != 0:
                detail = " ".join((result.stderr or "").split())[:200] or "tesseract (%d)" % result.returncode
                append_failure_log(log_dir(), "ocr", detail)
                notify(t("msg_ocr_fail") % detail)
                return
            text = (result.stdout or "").strip()
            if not text:
                notify(t("msg_ocr_empty"), "warn")
                return
            self.q.put(("ocr", (path, text)))
            self._hist_update_text(path, text)
            txt_path, save_error = _save_generated_text(path, "", text)
            if save_error is not None:
                message = t("msg_txt_save_fail") % (os.path.basename(txt_path), save_error)
                self.q.put(("toast", (message, "err")))
            if match_after:
                db = self.st.get("langpack_db", "")
                if db and os.path.exists(db):
                    self.q.put(("status", tr("匹配语言包中…")))
                    self._ocr_match_worker(text, db, shot_path=path)
        except Exception as error:
            append_failure_log(log_dir(), "ocr", error)
            notify(t("msg_ocr_fail") % " ".join(str(error).split())[:200])
        finally:
            self._ocr_release(path)

    def _match_ocr_to_lang(self):
        text = self.txt_ocr.get("1.0", "end").strip()
        if not text or getattr(self.txt_ocr, "_ph", False):
            self.toast.show(t("msg_need_ocr"), "warn")
            return
        db = self.st.get("langpack_db", "")
        if not db or not os.path.exists(db):
            self.toast.show(self._langdb_problem_message(), "err")
            return
        self.status(tr("匹配语言包中…"))
        threading.Thread(target=self._ocr_match_worker, args=(text, db),
                         kwargs={"shot_path": self._gal_cur}, daemon=True).start()

    def _ocr_match_worker(self, text, db, sink="ocr", *, shot_path=None):
        def publish_result(result):
            self.q.put((sink, (shot_path, result) if sink == "ocr" else result))

        try:
            with closing(open_langpack_readonly(db)) as con:
                en_rows = con.execute("select idx, en from lp where en is not null and en != ''").fetchall()
            cands = []
            for idx, en in en_rows:
                n = normalize_quotes(en)
                if n:
                    cands.append((idx, en, n))
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            import terminology
            try:
                terms = terminology.load_terms()
            except Exception:
                terms = {}
            out = []
            results = []
            for line in lines:
                nl = normalize_quotes(line)
                if not nl:
                    continue
                words = set(w for w in nl.split() if len(w) >= 3)
                pool = []
                for idx, en, n in cands:
                    if words and not (words & set(w for w in n.split() if len(w) >= 3)):
                        continue
                    pool.append((idx, en, n))
                if not pool:
                    out.append("%s  =>  %s" % (line, t("out_no_match")))
                    results.append((line, "", "", 0.0, []))
                    continue
                ranked = sorted(((score_quotes(nl, n), idx, en) for idx, en, n in pool),
                                reverse=True)[:3]
                best = ranked[0] if ranked else None
                if best and best[0] >= 0.3:
                    term_bad = []
                    for w, st, zh in terminology.check_terms(best[2], terms):
                        if st == "可疑":
                            term_bad.append("%s→%s" % (w, zh))
                    gs, gg = grade_translation(best[0], term_bad)
                    suffix = ""
                    if term_bad:
                        suffix = "\n        " + t("out_term_bad") % "、".join(term_bad[:5])
                    llm_suffix = ""
                    if self.st.get("llm_judge", False):
                        jr = llm_judge(line, best[2], self.st.get("llm_backend", "ollama"),
                                       self.st.get("llm_model", "qwen3.5:4b"),
                                       self.st.get("llm_endpoint", "http://localhost:11434"),
                                       self.st.get("llm_api_key", ""))
                        if jr:
                            llm_suffix = "\n        " + t("out_llm") % (jr[0], jr[1])
                    alt = ""
                    if len(ranked) > 1 and ranked[1][0] >= 0.25:
                        alt = "\n        " + t("out_alt") % "、".join(
                            "%s(%.2f)" % (idx, sc) for sc, idx, en in ranked[1:])
                    diff_suffix = ""
                    d = word_diff(normalize_quotes(line), normalize_quotes(best[2]))
                    if d:
                        diff_suffix = "\n        " + t("out_diff") % d
                    out.append("%s  =>  [%s] %s | %s%s%s%s%s" % (
                        line, t("out_pts") % (gs, grade_label(gg)),
                        best[1], best[2], suffix, llm_suffix, alt, diff_suffix))
                    results.append((line, best[1], best[2], best[0], term_bad))
                else:
                    out.append("%s  =>  %s" % (line, t("out_no_match")))
                    results.append((line, "", "", 0.0, []))
            publish_result("\n".join(out))
            # 带上所属截图：切到别的图以后，这份结果就不该再被当成「当前的」
            self.q.put(("match_done", (shot_path, results)))
            self.q.put(("status", t("msg_match_done")))
            self.q.put(("toast", (t("msg_match_done"), "ok")))
        except Exception as e:
            publish_result(t("msg_match_fail") % e)
            self.q.put(("toast", (t("msg_match_fail") % e, "err")))

    def shot_full(self):
        self.root.withdraw()
        self.root.after(180, self._do_full)

    def _refresh_windows(self):
        self._windows = enum_windows()
        self.cb_win["values"] = [t for t, _ in self._windows]
        if self._windows:
            self.cb_win.current(0)

    def _live_window_rect(self, title, fallback=None):
        """按标题实时取窗口位置。返回 (矩形, 枚举是否成功)。

        窗口列表是手动刷新的，用户很可能刷新完才去移动/最大化窗口；
        按刷新时的旧坐标去抓，会截到别的地方。
        """
        try:
            windows = enum_windows()
        except Exception:
            return fallback, False
        for name, rect in windows:
            if name == title:
                return rect, True
        return None, True

    def shot_window(self):
        if not getattr(self, "_windows", None):
            self._refresh_windows()
        sel = self.cb_win.current()
        if sel < 0 or sel >= len(self._windows):
            self.toast.show(t("msg_no_window"), "warn")
            return
        title, stale = self._windows[sel]
        rect, listed = self._live_window_rect(title, fallback=stale)
        if rect is None and listed:
            # 窗口关了或标题变了：宁可提示重选，也别截一块别的东西
            self.toast.show(t("msg_window_gone") % shorten(title, 30), "warn")
            self._refresh_windows()
            return
        x, y, w, h = rect or stale
        try:
            self.root.withdraw()
            self.root.after(200, self._do_window_shot, x, y, w, h, title)
        except Exception as e:
            self.toast.show(t("msg_shot_fail") % e, "err")

    def _do_window_shot(self, x, y, w, h, window_title):
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            self._save_shot(img, "_win", window_title=window_title)
        except Exception as e:
            self.toast.show(t("msg_shot_fail") % e, "err")
        finally:
            self.root.deiconify()

    def _do_full(self):
        once = getattr(self, "_shot_once", False)
        try:
            path = self._save_shot(grab_all())
            if once:
                # 脚本用 --shot-once 拿路径：打到 stdout，随后退出
                _cli_say(path or "", 0 if path else 1)
        except Exception as e:
            if once:
                _cli_say("SHOT_FAIL: %s" % e, 1)
            self.toast.show(t("msg_shot_fail") % e, "err")
        finally:
            if once:
                # 原来存完不退出：窗口已经 withdraw，进程却一直挂着，
                # 还占着单实例锁，下次启动会提示「已经在运行」
                self.q.put(("quit_app", None))
            else:
                self.root.deiconify()

    def shot_delay(self, *, cancel_if_running=True):
        if cancel_if_running and getattr(self, "_delay_running", False):
            # 倒计时里再点一次就是取消：以前这里只是重新开始，用户点错了没法撤
            self._cancel_shot_delay()
            self.toast.show(t("msg_delay_cancelled"), "warn")
            self.status(t("msg_delay_cancelled"))
            return
        try:
            secs = int(self.cb_delay.get())
        except Exception:
            secs = 3
        secs = max(1, min(30, secs))
        if self._shot_delay_job is not None:
            self.root.after_cancel(self._shot_delay_job)
        self._delay_running = True
        self._set_delay_button(True)
        self._shot_delay_tick(time.monotonic() + secs)

    def _set_delay_button(self, running):
        btn = getattr(self, "btn_shot_delay", None)
        if btn is None:
            return
        try:
            btn.set_text(t("btn_delay_cancel") if running else t("btn_shot_delay"))
        except Exception:
            pass

    def _cancel_shot_delay(self):
        if self._shot_delay_job is not None:
            try:
                self.root.after_cancel(self._shot_delay_job)
            except Exception:
                pass
        self._shot_delay_job = None
        self._delay_running = False
        self._set_delay_button(False)

    def _shot_delay_tick(self, deadline):
        self._shot_delay_job = None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._delay_running = False
            self._set_delay_button(False)
            self.shot_full()
            return
        self.status(tr("%d 秒后截图…") % math.ceil(remaining))
        self._shot_delay_job = self.root.after(
            min(1000, math.ceil(remaining * 1000)), self._shot_delay_tick, deadline)

    def _do_burst(self):
        if getattr(self, "_burst_running", False):
            self._stop_burst()
            return
        try:
            from tkinter import simpledialog
            # 上次用的数量/间隔直接当默认值：连拍往往是同一组参数反复用
            n = simpledialog.askinteger(t("burst_title"), t("burst_count"), parent=self.root,
                                        minvalue=1, maxvalue=60,
                                        initialvalue=int(self.st.get("burst_count", 5) or 5))
            if not n:
                return
            iv = simpledialog.askinteger(t("burst_title"), t("burst_interval"), parent=self.root,
                                         minvalue=1, maxvalue=60,
                                         initialvalue=int(self.st.get("burst_interval", 2) or 2))
            if not iv:
                return
            self.st["burst_count"], self.st["burst_interval"] = n, iv
            self._save_soon()
        except Exception:
            return
        self._burst_n = n
        self._burst_i = 0
        self._burst_fail = []
        self._burst_interval = iv * 1000
        self._burst_running = True
        self._burst_job = None
        self._set_burst_button(True)
        self._burst_next()

    def _set_burst_button(self, running):
        btn = getattr(self, "btn_burst", None)
        if btn is None:
            return
        try:
            btn.set_text(t("btn_burst_stop") if running else t("btn_burst"))
        except Exception:
            pass

    def _stop_burst(self):
        """中途停止连拍（以前窗口藏起来一小时后才回来，中途没有任何入口）。"""
        if not getattr(self, "_burst_running", False):
            return
        job = getattr(self, "_burst_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._burst_job = None
        self._finish_burst(stopped=True)

    def _burst_next(self):
        self._burst_job = None
        if not getattr(self, "_burst_running", False):
            return
        fails = getattr(self, "_burst_fail", None)
        if fails is None:
            fails = self._burst_fail = []
        if self._burst_i >= self._burst_n:
            self._finish_burst()
            return
        self._burst_i += 1
        try:
            # 只在真正抓图的那一刻隐藏窗口：连拍间隔里窗口可见，才能点「停止连拍」
            self.root.withdraw()
            self.root.update_idletasks()
            try:
                self._save_shot(grab_all(), "_burst")
            finally:
                self.root.deiconify()
        except Exception as e:
            fails.append(str(e)[:120] or e.__class__.__name__)
            try:
                self.root.deiconify()
            except Exception:
                pass
        self._burst_job = self.root.after(self._burst_interval, self._burst_next)

    def _finish_burst(self, stopped=False):
        self._burst_running = False
        self._burst_job = None
        self._set_burst_button(False)
        try:
            self.root.deiconify()
        except Exception:
            pass
        fails = getattr(self, "_burst_fail", [])
        taken = max(0, getattr(self, "_burst_i", 0) - len(fails))
        if stopped:
            self.toast.show(t("msg_burst_stopped") % taken, "warn")
        elif fails:
            # 磁盘满/目录不可写时连拍 10 张只坏了 7 张，结束时不能照样说「完成 10 张」
            self.toast.show(t("msg_burst_partial") % (
                getattr(self, "_burst_n", 0) - len(fails), len(fails), fails[0]), "err")
        else:
            self.toast.show(t("msg_burst_done") % getattr(self, "_burst_n", 0), "ok")
        self.status(t("msg_ready"))

    def shot_region(self):
        self.root.withdraw()
        self.root.after(200, self._do_region)

    def _do_region(self):
        vx, vy, vw, vh = virtual_screen()
        img = grab_all()
        # 覆盖层出现、窗口 deiconify 之后，前台可能变成本程序：报告里的「窗口」
        # 就会写成 LQA Studio。趁窗口还藏着，先把前台窗口名记下来。
        try:
            window_title = foreground_window_title()
        except Exception:
            window_title = ""
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
        top.attributes("-alpha", 0.32, "-topmost", True)
        top.configure(bg="black")
        cv = tk.Canvas(top, bg="black", highlightthickness=0, cursor="cross")
        cv.pack(fill="both", expand=True)
        cv.create_text(vw // 2, 44, text=tr("拖拽选区域 · Shift 正方形 · Esc 取消"), fill="#E9EDF4",
                       font=(T.f_ui, 16))
        st = {"x": 0, "y": 0, "rect": None, "size_text": None}

        def press(e):
            st["x"], st["y"] = e.x, e.y
            if st["rect"]:
                cv.delete(st["rect"])
            if st["size_text"]:
                cv.delete(st["size_text"])
            st["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline=T.accent, width=2)
            st["size_text"] = cv.create_text(e.x, e.y - 10, text="", fill="#E9EDF4",
                                             font=(T.f_ui, 12), anchor="sw")

        def drag(e):
            if st["rect"]:
                x2, y2 = e.x, e.y
                if e.state & 0x0001:  # Shift 按住：正方形
                    dx = abs(x2 - st["x"])
                    dy = abs(y2 - st["y"])
                    d = max(dx, dy)
                    x2 = st["x"] + (d if x2 >= st["x"] else -d)
                    y2 = st["y"] + (d if y2 >= st["y"] else -d)
                cv.coords(st["rect"], st["x"], st["y"], x2, y2)
                if st["size_text"]:
                    cv.coords(st["size_text"], st["x"], st["y"] - 10)
                    cv.itemconfigure(st["size_text"], text="%d × %d" % (abs(x2 - st["x"]), abs(y2 - st["y"])))

        def release(e):
            x1, y1, x2, y2 = st["x"], st["y"], e.x, e.y
            top.destroy()
            self.root.deiconify()
            box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            if box[2] - box[0] < 6 or box[3] - box[1] < 6:
                self.status(tr("已取消"))
                return
            try:
                self._save_area_shot(img, box, window_title)
            except Exception as ex:
                self.toast.show(t("msg_shot_fail") % ex, "err")

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", lambda e: (top.destroy(), self.root.deiconify(), self.status(tr("已取消"))))
        top.focus_force()

    # ---------- 转写 ----------
    def _get_model(self, name=None):
        """取（或加载）缓存里的模型。语录体检与转写共用同一个实例，省内存也省加载时间。"""
        name = name or self.st["model"]
        if getattr(self, "_wm", None) is None or getattr(self, "_wm_key", None) != name:
            from faster_whisper import WhisperModel
            self._wm = WhisperModel(name, device="cpu", compute_type="int8")
            self._wm_key = name
        return self._wm

    def _transcribe(self, path, sink, model=None, lang=None, cancel=None,
                    quiet=False, bind_edit_target=False, *, history_path=None):
        """跑一次转写。成功返回实际保存路径，失败返回 False，取消返回 None。

        quiet=True 时不弹单条 toast（批量转写里十条提示会刷屏，只留最后的总结）。
        """
        model = model or self.st["model"]
        if cancel is None:
            cancel = self._trans_cancel
        if getattr(self, "_trans_lock", None) is None:
            self._trans_lock = threading.Lock()
        watching = sink == "log_watch_t"
        self._trans_lock.acquire()
        try:
            if sink == "log_a":
                self.q.put(("audio_txt_path", None))
            if watching:
                self._watch_trans_t0 = time.time()
            else:
                self._trans_t0 = time.time()
            self.q.put((sink, t("msg_transcribing") % model))
            self.q.put(("progress", sink, 0))
            audio = decode_16k(path, cancel)
            if cancel.is_set():
                self.q.put((sink, t("msg_cancel_decode")))
                self.q.put(("progress", sink, 0))
                return None
            if not len(audio):
                self.q.put((sink, tr("解码失败或无音轨")))
                self.q.put(("progress", sink, 100))
                return False
            self.q.put((sink, t("msg_audio_len") % (len(audio) / 16000.0)))
            if getattr(self, "_wm", None) is None or getattr(self, "_wm_key", None) != model:
                self.q.put((sink, tr("加载模型中…")))
            m = self._get_model(model)
            self.q.put((sink, tr("开始识别…")))
            kw = dict(beam_size=int(self.st.get("beam_size", 5)),
                      vad_filter=bool(self.st.get("vad_filter", True)),
                      condition_on_previous_text=False)
            lang = lang or self.st["lang"]
            if lang != "auto":
                kw["language"] = lang
            # 块越小，「停止」最多只需等一块解码完：medium 一块 20s 约 10-20s，
            # 调成 6s 就只等几秒（代价是段边界更碎、总耗时略增）
            try:
                target = float(self.st.get("trans_window", 20) or 20)
            except Exception:
                target = 20.0
            target = min(60.0, max(4.0, target))
            wins = plan_windows(audio, target=target,
                                min_len=min(8.0, target / 2.0),
                                max_len=max(12.0, target * 1.6))
            lines = []
            stopped = False
            total = len(audio) / float(SR16)
            self.q.put((sink, tr("———— 结果 ————")))
            for (a, b) in wins:
                if cancel.is_set():
                    stopped = True
                    break
                chunk = audio[a:b]
                if not len(chunk):
                    continue
                segs, _info = m.transcribe(chunk, **kw)
                off = a / float(SR16)
                for s in segs:
                    if cancel.is_set():
                        stopped = True
                        break
                    line = "[%6.2f-%6.2f] %s" % (s.start + off, s.end + off, s.text.strip())
                    lines.append(line)
                    self.q.put((sink, line))
                    if total:
                        self.q.put(("progress", sink,
                                    min(99, int((off + s.end) / total * 100))))
                if stopped:
                    break
            if stopped or cancel.is_set():
                self.q.put((sink, t("msg_cancel_partial") % len(lines)))
                self.q.put(("progress", sink, 0))
                return None
            if not lines:
                # 不写一份「(没识别出语音)」的 txt：批量转写按「有没有 txt」判断跳过，
                # 写了就再也不会重跑（录到静音、设备选错时很常见）；文件正文以前还
                # 写死中文，和界面语言对不上。
                self.q.put((sink, tr("(没识别出语音)")))
                self.q.put(("progress", sink, 100))
                if not quiet:
                    self.q.put(("toast", (tr("(没识别出语音)"), "warn")))
                return TRANSCRIBE_NO_SPEECH
            if self.st.get("diarize", False):
                # 说话人分离要在写 txt 之前做：以前只在保存后的日志里打一行
                # 「说话人：…」，txt 正文里根本没有说话人，开了开关像没开一样
                self.q.put((sink, tr("说话人分离中…")))
                try:
                    seg = diarize_audio(path, self.st.get("hf_token") or None)
                except Exception:
                    seg = None
                if seg:
                    lines = self._prefix_speakers(lines, seg)
                    self.q.put((sink, tr("说话人：%s") % "、".join(
                        "%s %.1f-%.1fs" % (sp, a, b) for sp, a, b in seg)))
                else:
                    self.q.put((sink, tr("说话人分离失败（需 HF token + 接受 pyannote 模型条款）")))
            body = "\n".join(lines)
            out_dir = self.st.get("txt_out_dir", "")
            if out_dir and not os.path.isdir(out_dir):
                # 自定义输出目录被删/换盘：`text_out_target` 会静默回退到媒体同目录，
                # 结果文件不会出现在用户以为的地方，必须说清楚
                gone = t("msg_txt_dir_gone") % shorten(out_dir, 50)
                self.q.put((sink, gone))
                if not quiet:
                    self.q.put(("toast", (gone, "warn")))
            default_name = os.path.splitext(os.path.basename(path))[0] + ".txt"
            out_txt, save_error = _save_generated_text(path, out_dir, body)
            saved = save_error is None
            if not saved:
                message = t("msg_txt_save_fail") % (os.path.basename(out_txt), save_error)
                self.q.put((sink, message))
                if not quiet:
                    self.q.put(("toast", (message, "err")))
            else:
                saved_name = os.path.basename(out_txt)
                if saved_name != default_name:
                    self.q.put((sink, tr("同名结果已存在，另存为 %s") % saved_name))
                self.q.put((sink, t("msg_saved_txt") % saved_name))
                nchars = sum(len(l.split("] ", 1)[-1]) for l in lines) if lines else 0
                self.q.put((sink, tr("共 %d 行 · %d 字") % (len(lines), nchars)))
                if sink == "log_a":
                    self.q.put(("audio_txt_path", out_txt))
                else:
                    self.q.put(("watch_txt_path" if watching else "txt_path", out_txt))
                self._hist_update_text(history_path if history_path is not None else path,
                                       "\n".join(lines))
            self.q.put(("progress", sink, 100))
            if saved and not quiet:
                self.q.put(("toast", (t("msg_transcribe_done"), "ok")))
            if sink == "log_t":
                self.q.put(("edit_t", out_txt if saved and bind_edit_target else None))
            elif watching:
                self.q.put(("watch_edit_t", None))
            return out_txt if saved else False
        except FileNotFoundError as e:
            missing = "faster-whisper" if "whisper" in str(e).lower() else "ffmpeg"
            append_failure_log(log_dir(), "transcribe", "%s 未找到" % missing)
            msg = t("msg_missing_tool") % missing
            self.q.put((sink, msg))
            self.q.put(("progress", sink, 100))
            if not quiet:
                self.q.put(("toast", (msg, "err")))
            return False
        except Exception as e:
            append_failure_log(log_dir(), "transcribe", e)
            self.q.put((sink, t("msg_transcribe_fail") % e))
            self.q.put(("progress", sink, 100))
            if not quiet:
                self.q.put(("toast", (t("msg_transcribe_fail") % e, "err")))
            return False
        finally:
            try:
                self._trans_lock.release()
            except Exception:
                pass

    @staticmethod
    def _prefix_speakers(lines, seg):
        """把说话人前缀插在每行时码后面：`[1.00-2.50] 说话人 1: 文本`。

        按说话人首次出现的顺序编号（SPEAKER_00 → 说话人 1），没落在任何分段里的行原样保留。
        """
        order = {}
        for sp, _a, _b in seg:
            if sp not in order:
                order[sp] = len(order) + 1
        out = []
        for line in lines:
            timing = match_transcript_timing(line)
            if timing is None:
                out.append(line)
                continue
            match, start, _end = timing
            who = ""
            for sp, a, b in seg:
                if a <= start < b:
                    who = sp
                    break
            if not who:
                out.append(line)
                continue
            label = t("diarize_speaker") % order[who]
            rest = line[match.end():].lstrip()
            out.append("%s %s: %s" % (line[:match.end()], label, rest))
        return out

    def _claim_transcribe(self):
        if self._trans_busy:
            self.toast.show(t("msg_transcribe_busy"), "warn")
            return False
        self._trans_cancel.clear()
        self._trans_busy = True
        return True

    def stop_transcribe(self):
        if not self._trans_busy:
            self.toast.show(t("msg_no_transcribe"), "warn")
            return
        self._trans_cancel.set()
        self.status(t("status_stopping"))
        self.toast.show(t("msg_stopping_segment"), "warn")

    def _transcribe_job(self, path, lang=None):
        try:
            self._transcribe(path, "log_t", lang=lang, bind_edit_target=True)
        finally:
            self._trans_busy = False
            # 「停止」会把状态行改成「正在停止…」，转写线程结束时必须归位，
            # 否则跑完/停下之后状态行一直停在那句话上
            self.q.put(("status", t("msg_ready")))

    def _save_transcript_before_discard(self):
        edit = self._pending_transcript_edit()
        if edit:
            txt, target = edit
            if not os.path.isfile(target):
                detail = t("msg_path_missing") % shorten(target, 42)
                self.toast.show(t("msg_txt_autosave_fail") % detail, "err")
                return False
            self._write_transcript_edit(txt, target)
            if txt.edit_modified():
                return False
        return True

    def _reset_transcript_output(self):
        """开启下一份转写前先保存旧稿，失败时保持当前正文。"""
        if not self._save_transcript_before_discard():
            return False
        self._cancel_txt_autosave()
        self._set_txt_edit_target(None)
        self._manual_transcript_started = True
        self.txt_t.configure(state="normal")
        self.txt_t.delete("1.0", "end")
        self.txt_t.configure(state="disabled", fg=T.text)
        self.txt_t._ph = False
        return True

    def _path_focus_in(self, _=None):
        if self.var_path.get() == self._ph_path:
            self.var_path.set("")
            self.entry_path.configure(fg=T.text)

    def _path_focus_out(self, _=None):
        if not self.var_path.get().strip():
            self.var_path.set(self._ph_path)
            self.entry_path.configure(fg=T.dim2)

    def _paste_path(self):
        data = get_clipboard_text()
        if not data.strip():
            self.toast.show(tr("剪贴板里没有可用的文本"), "warn")
            return
        self._path_focus_in()
        if self.entry_path.selection_present():
            self.entry_path.delete("sel.first", "sel.last")
        if self.entry_path.focus_get() is self.entry_path:
            self.entry_path.insert("insert", clean_path(data))
        else:
            self.var_path.set(clean_path(data))
        self.entry_path.focus_set()
        self.entry_path.icursor("end")

    def run_pasted(self):
        raw = self.var_path.get()
        path = "" if raw == getattr(self, "_ph_path", None) else clean_path(raw)
        if not path:
            self.toast.show(tr("先粘贴一个文件路径"), "warn")
            return
        if not os.path.exists(path):
            self.toast.show(t("msg_path_missing") % shorten(path, 42), "err")
            return
        if os.path.isdir(path):
            # 从资源管理器复制路径时很容易复制成文件夹：直接转写只会得到
            # 「解码失败或无音轨」，不如说清该用「批量…」选里面的文件
            self.toast.show(t("msg_path_is_dir") % shorten(path, 42), "warn")
            return
        ext = os.path.splitext(path)[1].lower()
        if ext and ext not in TRANSCRIBE_EXTS:
            self.toast.show(t("msg_path_not_media") % (shorten(os.path.basename(path), 30), ext),
                            "warn")
            return
        self._start_single_transcribe(path)

    def _last_media_dir(self):
        """文件对话框从上次选过的地方开始：转写常在同一个证据目录里翻文件。"""
        for candidate in (self.st.get("last_media_dir") or "", self.out_root):
            if candidate and os.path.isdir(candidate):
                return candidate
        return ""

    def _remember_media_dir(self, path):
        folder = os.path.dirname(os.path.abspath(path or ""))
        if folder and os.path.isdir(folder) and self.st.get("last_media_dir") != folder:
            self.st["last_media_dir"] = folder
            self._save_soon()

    def _media_dialog_kwargs(self):
        options = {
            "title": t("dlg_pick_media"),
            "filetypes": [(t("filetype_media"),
                           "*.wav *.mp3 *.m4a *.aac *.flac *.mp4 *.mov *.mkv *.avi"),
                          (t("filetype_all"), "*.*")],
        }
        start = self._last_media_dir()
        if start:
            options["initialdir"] = start
        return options

    def pick_file(self):
        path = filedialog.askopenfilename(**self._media_dialog_kwargs())
        if path:
            self._remember_media_dir(path)
            self._start_single_transcribe(path)

    def _on_tlang_pick(self, _event=None):
        value = self.cb_tlang.get()
        if value not in ("en", "zh", "auto"):
            return
        self.st["lang"] = value
        other = getattr(self, "cb_lang", None)
        if other is not None:
            try:
                other.set(value)
            except Exception:
                pass
        self._save_soon()

    def _start_single_transcribe(self, path):
        if not self._claim_transcribe():
            return
        try:
            if not self._reset_transcript_output():
                self._trans_busy = False
                return
            self.var_path.set(path)
            self._cur_media = path
            try:
                finfo = "（%s）" % human_size(os.path.getsize(path))
            except OSError:
                finfo = ""
            self.lb_file.configure(text=t("msg_processing") + os.path.basename(path) + finfo)
            threading.Thread(target=self._transcribe_job,
                             args=(path, self.cb_tlang.get()), daemon=True).start()
        except Exception as error:
            self._trans_busy = False
            self.toast.show(t("msg_transcribe_fail") % error, "err")

    def _batch_transcribe(self):
        if not self._claim_transcribe():
            return
        files = ()
        try:
            options = self._media_dialog_kwargs()
            options["title"] = t("dlg_pick_media_multi")
            files = filedialog.askopenfilenames(**options)
        except tk.TclError as error:
            self.toast.show(t("msg_batch_picker_fail") % error, "err")
        finally:
            if not files:
                self._trans_busy = False
        if files:
            self._remember_media_dir(files[0])
            reuse = self._batch_reuse_choice(files)
            if reuse is None:
                self._trans_busy = False
                return
            self._start_batch(files, reuse_sidecars=reuse)

    def _batch_reuse_choice(self, files):
        """批量转写前：这批里有旧稿就先问「跳过还是重跑」。

        以前写死跳过已有 txt：换了更大的模型再跑批量，界面报「完成 N 个」，
        实际一个都没重跑，用户以为换了模型就变准了。没有旧稿时不问（常见情况）。
        返回 True=跳过旧稿 / False=全部重跑 / None=取消。
        """
        existing = 0
        for media in files:
            for candidate in self._txt_candidates(media):
                try:
                    if os.path.isfile(candidate) and read_text(candidate).strip():
                        existing += 1
                        break
                except OSError:
                    continue
        if not existing:
            return True
        answer = messagebox.askyesnocancel(
            t("btn_batch_transcribe"), t("msg_batch_existing") % existing)
        if answer is None:
            return None
        return bool(answer)

    def _start_batch(self, files, *, reuse_sidecars=True):
        try:
            if not self._reset_transcript_output():
                self._trans_busy = False
                return
            self._cur_media = None
            self.lb_file.configure(text=t("msg_batch_transcribe") % len(files))
            threading.Thread(target=self._batch_transcribe_worker,
                             args=(list(files), reuse_sidecars), daemon=True).start()
        except Exception as e:
            self._trans_busy = False
            self.toast.show(t("msg_transcribe_fail") % e, "err")

    def _batch_transcribe_worker(self, files, reuse_sidecars=True):
        total, done, failed, cancelled = len(files), 0, [], False
        no_speech = []
        outputs = {}

        def has_nonempty_sidecar(path):
            try:
                info = os.stat(path)
            except OSError:
                return False
            return stat.S_ISREG(info.st_mode) and info.st_size > 0

        def sidecar_has_text(path):
            if not has_nonempty_sidecar(path):
                return False
            try:
                return bool(read_text(path).strip())
            except OSError:
                return False

        try:
            sidecar_candidates = {}
            if reuse_sidecars:
                # 已转写判断要按「转写输出目录 → 媒体同目录」找：只拼媒体同目录时，
                # 设了自定义输出目录的机器会以为一条都没转写过，整批重跑并生成 -2 副本
                sidecars = {}
                for media in files:
                    cands = self._txt_candidates(media)
                    if not cands:
                        continue
                    sidecars[media] = next((c for c in cands if os.path.exists(c)), cands[0])
                keys = {media: os.path.normcase(os.path.abspath(path)) for media, path in sidecars.items()}
                counts = Counter(keys.values())
                sidecar_candidates = {media: path for media, path in sidecars.items()
                                      if counts[keys[media]] == 1 and has_nonempty_sidecar(path)}
            for i, media in enumerate(files, 1):
                if self._trans_cancel.is_set():
                    cancelled = True
                    break
                txt = sidecar_candidates.get(media)
                name = os.path.basename(media)
                if txt and sidecar_has_text(txt):
                    self.q.put(("log_t", tr("==== [%d/%d] %s ==== （已有 txt，跳过）") % (i, total, name)))
                    done += 1
                    outputs[media] = txt
                    continue
                self.q.put(("log_t", "==== [%d/%d] %s ====" % (i, total, name)))
                self.q.put(("status", t("msg_transcribe_progress") % (i, total)
                            + " · " + self._batch_counts(done, len(failed))))
                res = self._transcribe(media, "log_t", quiet=True)
                if res is None:          # 用户点了停止
                    cancelled = True
                    break
                if res is TRANSCRIBE_NO_SPEECH:
                    no_speech.append(name)
                    self.q.put(("log_t", t("msg_no_speech_skip") % name))
                elif res:
                    done += 1
                    outputs[media] = res
                else:
                    # 单个坏文件（损坏、没音轨）不该把后面的一起带走
                    failed.append(name)
                    self.q.put(("log_t", tr("!! %s 转写失败，已跳过") % name))
            if cancelled:
                self.q.put(("toast", (t("msg_batch_cancelled") % (done, total), "warn")))
            elif failed:
                head = self._names_brief(failed)
                self.q.put(("toast", (t("msg_batch_partial") % (done, len(failed), head), "err")))
            elif no_speech:
                self.q.put(("toast", (t("msg_batch_no_speech") % (done, len(no_speech)), "warn")))
            else:
                self.q.put(("toast", (t("msg_batch_trans_done") % total, "ok")))
            if not cancelled and total > 1:
                self._batch_summary(files, outputs, failed, no_speech)
            # 记下没跑完的，界面可一键续跑（取消 / 失败都算）
            self._batch_pending = [
                media for media in files if media not in outputs
                and (media not in sidecar_candidates or not sidecar_has_text(sidecar_candidates[media]))
            ] if cancelled or failed or no_speech else []
            self.q.put(("batch_pending", len(self._batch_pending)))
            self.q.put(("status", t("msg_ready")))
        finally:
            self._trans_busy = False

    def _sync_batch_resume_button(self):
        pending = len(self._batch_pending)
        self.btn_resume.configure_state("normal" if pending else "disabled")
        return pending

    def _resume_batch(self):
        """按上次记录的待办续跑，不用同名 TXT 猜测是否完成。"""
        files = [path for path in self._batch_pending if os.path.exists(path)]
        if not files:
            self._batch_pending = []
            self._sync_batch_resume_button()
            self.toast.show(t("msg_batch_nothing_pending"), "warn")
            return
        if not self._claim_transcribe():
            return
        self._start_batch(files, reuse_sidecars=False)

    def _names_brief(self, names):
        """失败名单的短写：最多两个名字 + 「等」。

        以前分隔符和「等」都写死在字符串里，英文/日文/韩文界面跑批量
        会看到「a、b等」这种半截中文。
        """
        names = list(names)
        head = t("msg_name_sep").join(names[:2])
        return head + t("msg_names_more") if len(names) > 2 else head

    def _batch_counts(self, done, failed=0, done_key="msg_batch_done_sofar"):
        """批量进度行的尾部：「已完成 N · 失败 M」，标签跟界面语言。"""
        text = t(done_key) % done
        if failed:
            text += " · " + (t("msg_batch_failed_sofar") % failed)
        return text

    def _batch_summary(self, files, outputs, failed=(), no_speech=()):
        """把这一批的转写正文拼成一份汇总；有失败/无语音时先在开头写清是哪几个。

        以前汇总只收成功的那几段：一批里失败两个、无语音一个，留下来的 txt 里
        看不出少了谁（toast 一消失就查不到了）。
        """
        try:
            def name_list(items):
                # 名单太长只列前 20 个，但要说清还有几个——汇总文件是留下来的凭证
                shown = t("msg_name_sep").join(list(items)[:20])
                extra = len(items) - 20
                return "%s %s" % (shown, t("msg_summary_more") % extra) if extra > 0 else shown

            parts = []
            if failed or no_speech:
                parts.append(t("msg_summary_counts") % (len(outputs), len(failed),
                                                        len(no_speech)))
                if failed:
                    parts.append(t("msg_summary_failed") % name_list(failed))
                if no_speech:
                    parts.append(t("msg_summary_no_speech") % name_list(no_speech))
            for media in files:
                path = outputs.get(media)
                if not path:
                    continue
                name = os.path.basename(media)
                try:
                    content = read_text(path).strip() if os.path.isfile(path) else ""
                except OSError:
                    content = ""
                if not content:
                    self.q.put(("log_t", t("msg_batch_summary_skipped") % name))
                    continue
                parts.append("==== %s ====\n%s" % (name, content))
            if not parts:
                return
            summary = unique_path(os.path.join(
                os.path.dirname(files[0]),
                "batch_summary_%s.txt" % time.strftime("%Y%m%d_%H%M%S")))
            with _staged_export(summary, prefix=".lqa-text-") as stream:
                stream.write("\n\n".join(parts) + "\n")
            self.q.put(("log_t", tr("汇总已保存：%s") % summary))
            self.q.put(("txt_path", summary))
            try:
                self._open_any(summary)
            except Exception:
                pass
        except Exception as e:
            self.q.put(("log_t", tr("汇总失败：%s") % e))

    # ---------- 录音 ----------
    def _capture_conflict(self, want):
        """同一时刻只允许一路捕获。

        录屏（带声音）和单独录音共用一个 self.cap / self.cap_path，
        两路同时跑会互相覆盖：停止时停错对象、合流时合错音轨，最终视频静悄悄丢声音。
        """
        if want == "audio" and self.video:
            self.toast.show(t("msg_rec_busy_video"), "warn")
            self.status(t("status_rec_busy"))
            return True
        if want == "video" and self.cap and self.cap.capturing:
            self.toast.show(t("msg_rec_busy_audio"), "warn")
            self.status(t("status_rec_busy"))
            return True
        return False

    def toggle_audio(self):
        if self.video:
            self._capture_conflict("audio")
            return
        if self.cap and self.cap.capturing:
            self.stop_audio()
        else:
            self.start_audio()

    def start_audio(self):
        if self._capture_conflict("audio"):
            return
        if self.cap and self.cap.capturing:
            return
        if not self._ensure_out_folder(self.out_audio):
            return
        # 录音是边录边写盘的：先看一眼剩余空间。1 小时 48kHz 立体声约 690MB，
        # 写满了才发现就晚了（录到一半停、还占着盘）
        free = disk_free(self.out_audio)
        if free is not None:
            if free < AUDIO_DISK_MIN:
                self.toast.show(t("msg_audio_disk_full") % human_size(free), "err")
                self.status(t("status_rec_failed"))
                return
            if free < AUDIO_DISK_WARN:
                self.toast.show(t("msg_audio_disk_low") % human_size(free), "warn")
        self._cancel_audio_stop_timer()
        path = unique_path(os.path.join(
            self.out_audio, "audio_%s.wav" % time.strftime("%Y%m%d_%H%M%S")))
        capture = AudioCapture(lambda v: self.q.put(("level", v)),
                               lambda t: self.q.put(("atime", t)),
                               lambda reason: self.q.put(("audio_err", (capture, path, reason))))
        self.cap, self.cap_path = capture, path
        self._audio_error_capture = capture
        sel = self.cb_adev.current()
        name = None
        if sel and sel > 0 and hasattr(self, "_endpoints") and sel - 1 < len(self._endpoints):
            name = self._endpoints[sel - 1][1]
        dev = capture.start(path, speaker_name=name)
        if not dev:
            # 设备不可用/被独占：别把异常扔进 tkinter 回调，给一句人话
            reason = getattr(capture, "error", "") or ""
            self.cap = None
            self._audio_error_capture = None
            self._draw_rec_button(False)
            self.lb_adev.configure(text=t("msg_audio_no_device"))
            self.status(t("status_rec_failed"))
            self.toast.show(t("msg_audio_no_device"), "err")
            if reason:
                self._append(self.txt_a, t("msg_audio_err_reason") % reason)
            return
        self._draw_rec_button(True)
        self._reset_level_meter()      # 上一段的波形不能留在新一段上
        self._adev_idle = dev          # 收尾时把「处理中…」换回设备名
        self.lb_adev.configure(text=dev)
        self.status(tr("录音中"))
        # WASAPI loopback 在端点没声音时会一直阻塞，用户只看到「录音中」却在存空文件
        self.root.after(3000, lambda c=self.cap: self._check_audio_flow(c))
        self.toast.show(tr("开始录音"), "ok")
        try:
            auto = int(self.cb_a_autostop.get())
        except Exception:
            auto = 0
        if auto > 0:
            self._audio_stop_job = self.root.after(auto * 1000, self._auto_stop_audio, self.cap)

    def _cancel_audio_stop_timer(self):
        if self._audio_stop_job is not None:
            self.root.after_cancel(self._audio_stop_job)
            self._audio_stop_job = None

    def _auto_stop_audio(self, capture):
        if capture is not self.cap or self._audio_stop_job is None:
            return
        self._audio_stop_job = None
        if not self.video and capture.capturing and not getattr(self, "_audio_stopping", False):
            self.q.put(("log_a", tr("定时到，自动停止录音")))
            self.stop_audio()

    def _check_audio_flow(self, cap=None):
        cap = cap or getattr(self, "cap", None)
        if cap is not getattr(self, "cap", None):
            return                  # 已经换了一次录音，这条提示过期了
        if not cap or not getattr(cap, "capturing", False):
            return
        if getattr(cap, "frames", 0) > 0:
            return
        self.toast.show(tr("还没采集到音频：确认游戏/播放器正在出声，或换一个端点"), "warn")
        self.status(tr("已开始，但还没收到声音"))

    def _reset_level_meter(self):
        """把电平与波形清零：停录/开录时都要做，否则表上留着上一段的读数。

        停录后电平还停在最后一个值（比如 42%）、波形也还是上一段的形状，
        看起来像还在监听——设备拔了声音没了也不一定能看出来。
        """
        try:
            self.meter.set(0.0)
        except Exception:
            pass
        try:
            self._wave = [0.0] * 105
            self._draw_wave()
        except Exception:
            pass
        try:
            self.lb_level.configure(text="0%")
        except Exception:
            pass

    def stop_audio(self):
        cap = self.cap
        # 连点两次停止 / 自动停与手停撞车：第二遍 cap.capturing 已是 False，
        # 再跑一遍会重复转写同一段录音、重复登记历史
        if not cap or not getattr(cap, "capturing", False):
            if not getattr(self, "_audio_stopping", False):
                # 设备中途异常、或本来就没在录：以前再点「停止」毫无反应
                self.toast.show(t("msg_no_audio_recording"), "warn")
            return
        if getattr(self, "_audio_stopping", False):
            return
        self._audio_error_capture = None
        self._cancel_audio_stop_timer()
        self._audio_stopping = True
        path = self.cap_path
        self._set_title_state("")
        self._draw_rec_button(False)
        self._reset_level_meter()
        self.status(tr("已停止"))
        self.lb_adev.configure(text=tr("处理中…"))
        self._load_audio_list()
        # 开关必须在主线程读：后台线程里 self.sw_xxx.get() 会抛
        # "main thread is not in main loop"，整段收尾逻辑就断了
        try:
            auto_copy = bool(self.sw_auto_copy.get())
            auto_open = bool(self.sw_auto_open.get())
        except Exception:
            auto_copy, auto_open = False, False
        # cap.stop() 会 join 录音线程（最长 15s）：放主线程上点一下停止就假死，
        # 所以收尾整体挪进后台，由 _audio_finish 串起「停采 → 处理」
        threading.Thread(target=self._audio_finish,
                         args=(cap, path, auto_copy, auto_open), daemon=True).start()

    def _audio_finish(self, cap, path, auto_copy=False, auto_open=False):
        try:
            finished = cap.stop()
        except Exception as e:
            self.q.put(("log_a", t("msg_process_fail") % e))
        else:
            if finished is False:
                # 端点卡在 record 里：文件收尾了，但尾部可能缺一点，得说清楚
                self.q.put(("log_a", t("msg_audio_stop_timeout")))
                self.q.put(("toast", (t("msg_audio_stop_timeout"), "warn")))
        finally:
            self._audio_pipeline(path, auto_copy, auto_open)

    @staticmethod
    def _mono_chunk(raw, ch):
        """一段原始 int16 PCM → 单声道 float（-1..1）。"""
        a = np.frombuffer(raw, dtype="<i2")
        usable = (len(a) // ch) * ch if ch > 0 else 0
        if usable <= 0:
            return np.zeros(0, "float32")
        return a[:usable].reshape(-1, ch).mean(axis=1) / 32768.0

    def _cut_audio(self, src_path, dst_path, start_sec, end_sec, ch):
        """按秒区间把 src 的 [start, end) 写成单声道 wav，按块拷，不整段入内存。"""
        staged = tempfile.NamedTemporaryFile(
            dir=os.path.dirname(os.path.abspath(dst_path)), prefix=".lqa-seg-", suffix=".tmp",
            delete=False)
        try:
            with staged, wave.open(src_path, "rb") as source, wave.open(staged, "wb") as output:
                rate = source.getframerate() or SR
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(rate)
                first_frame = min(int(start_sec * rate), source.getnframes())
                last_frame = min(int(end_sec * rate), source.getnframes())
                source.setpos(first_frame)
                remaining = last_frame - first_frame
                while remaining > 0:
                    pcm = self._mono_chunk(source.readframes(min(rate, remaining)), ch)
                    if not len(pcm):
                        raise wave.Error(t("msg_audio_cut_incomplete"))
                    output.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
                    remaining -= len(pcm)
                if not output.getnframes():
                    raise wave.Error(t("msg_audio_cut_incomplete"))
            for attempt in range(3):
                target = unique_path(dst_path)
                try:
                    publish_new_file(staged.name, target)
                except FileExistsError:
                    if attempt == 2:
                        raise
                else:
                    return target
        finally:
            try:
                os.unlink(staged.name)
            except OSError:
                pass

    def _audio_pipeline(self, path, auto_copy=False, auto_open=False):
        self.q.put(("audio_txt_path", None))
        try:
            w = wave.open(path)
            ch = w.getnchannels()
            rate = w.getframerate() or SR
            nf = w.getnframes()
            self.q.put(("log_a", tr("采样率 %dHz · %d 声道 · %.1fs") % (rate, ch, nf / rate)))
            rms, pk = [], []
            peak = 0.0
            try:
                # 按秒读：2 小时录音整段读进内存要 1.3GB，读一次就翻一倍，
                # 长会话正好撞在内存最紧的时候。
                while True:
                    raw = w.readframes(rate)
                    if not raw:
                        break
                    a = self._mono_chunk(raw, ch)
                    if not len(a):
                        break
                    rms.append(float(np.sqrt((a ** 2).mean())))
                    pk.append(float(np.abs(a).max()))
                    peak = max(peak, pk[-1])
            finally:
                w.close()
            secs = len(rms)
            cut = path
            if rms:
                floor = float(np.percentile(rms, 25))
                sens = {"high": 1.3, "mid": 1.6, "low": 2.0}.get(
                    self.st.get("seg_sens", "mid"), 1.6)
                thr = max(floor * sens, 0.012)
                loud = [(rms[i] > thr) or (pk[i] > max(floor * 4, 0.06)) for i in range(secs)]
                frac = sum(loud) / float(secs)
                self.q.put(("log_a", t("msg_level") % (floor, thr, frac * 100)))
                if 0.05 < frac <= 0.9:
                    a = loud.index(True)
                    b = secs - 1 - loud[::-1].index(True)
                    a, b = max(0, a - 1), min(secs, b + 2)
                    try:
                        cut = self._cut_audio(path, sibling_with_suffix(path, "seg"), a, b, ch)
                    except (OSError, wave.Error, EOFError) as error:
                        self.q.put(("log_a", t("msg_audio_cut_fallback") % error))
                    else:
                        self.q.put(("log_a", tr("切出语音段 %d–%ds") % (a, b)))
                elif frac <= 0.05 and peak < 0.05:
                    self.q.put(("log_a", tr("几乎全程静音：设备不对或当时没声音")))
                    # 说清文件在哪：这段不登记历史，想删掉它只能回录音目录找
                    self.q.put(("log_a", t("msg_silent_kept") % os.path.basename(path)))
                    self.q.put(("toast", (tr("没有检测到声音"), "warn")))
                    return
            self._hist_add("audio", path)
            saved = self._transcribe(cut, "log_a", cancel=threading.Event(), history_path=path)
            if saved:
                if auto_copy:
                    try:
                        body = read_text(saved).removesuffix("\n")
                    except OSError as error:
                        self.q.put(("log_a", t("msg_process_fail") % error))
                    else:
                        if body.strip():
                            self.q.put(("auto_copy_a", body))
                if auto_open:
                    self.q.put(("auto_open_txt", saved))
            self.q.put(("status", t("msg_ready")))
        except Exception as e:
            self.q.put(("log_a", t("msg_process_fail") % e))
        finally:
            self._audio_stopping = False
            # 「处理中…」与「已停止」不能留到最后：静音早退和异常分支以前都不复位，
            # 录完一条以后设备行一直写着「处理中…」，看着像还在忙
            try:
                idle = getattr(self, "_adev_idle", "") or t("label_endpoint_auto")
                self.q.put(("adev_idle", idle))
            except Exception:
                pass
            self.q.put(("status", t("msg_ready")))
            self.q.put(("audio_reload", None))

    # ---------- 录屏 ----------
    def _res_options(self):
        """可抓取区域：逐块屏幕 + 全部屏幕 + 常用档位。返回 [(标签, (w, h, ox, oy))]。"""
        opts, seen = [], set()
        mons = enum_monitors()
        vx, vy, vw_max, vh_max = virtual_screen()
        for i, (x, y, w, h) in enumerate(mons):
            label = "%s %dx%d" % (t("label_primary_screen") if i == 0 else t("label_screen_n") % (i + 1), w, h)
            opts.append((label, (w, h, max(0, x), max(0, y))))
            seen.add((w, h))
        if len(mons) > 1:
            vx, vy, vw, vh = virtual_screen()
            if vw > 0 and vh > 0 and (vw, vh) not in seen:
                opts.append((t("label_all_screens") + " %dx%d" % (vw, vh), (vw, vh, max(0, vx), max(0, vy))))
                seen.add((vw, vh))
        for w, h in ((2560, 1440), (1920, 1080), (3840, 2160)):
            if (w, h) in seen:
                continue
            # 比桌面还大的档位选下去 gdigrab 会直接报「extends outside window」，按当前桌面过滤
            if mons and (w > vw_max or h > vh_max):
                continue
            opts.append(("%dx%d" % (w, h), (w, h, 0, 0)))
            seen.add((w, h))
        return opts

    def _cur_res(self):
        label = self.cb_res.get()
        for lb, geo in getattr(self, "_res_opts", []):
            if lb == label:
                return geo
        geo = parse_resolution(label)
        if geo:
            return (geo[0], geo[1], 0, 0)
        # 标签认不出来时回落到已保存的设置，而不是写死 2560x1440
        try:
            return (int(self.st.get("video_w") or 2560),
                    int(self.st.get("video_h") or 1440), 0, 0)
        except Exception:
            return (2560, 1440, 0, 0)

    def _set_res(self, w=None, h=None, label=None):
        opts = getattr(self, "_res_opts", [])
        if label:
            for lb, _ in opts:
                if lb == label:
                    self.cb_res.set(lb)
                    return
        for lb, geo in opts:
            if w and geo[0] == int(w) and geo[1] == int(h or 0):
                self.cb_res.set(lb)
                return
        if opts:
            self.cb_res.set(opts[0][0])

    def _pick_custom_res(self):
        if self.cb_res.get() != t("label_custom"):
            return
        try:
            from tkinter import simpledialog
            s = simpledialog.askstring(t("dlg_custom_res_title"),
                                       t("dlg_custom_res_prompt"))
        except Exception:
            s = None
        if not s:
            self._set_res(self.st.get("video_w"), self.st.get("video_h"),
                          self.st.get("video_res"))
            return
        geo = parse_resolution(s)
        if not geo:
            # 区分「写法不对」与「超出范围」：用户下一步要做的事不一样
            looks_like = bool(re.match(r"\s*\d{2,5}\s*[xX×]\s*\d{2,5}\s*$", s))
            if looks_like:
                lo = "%dx%d" % utils_mod.RES_MIN
                hi = "%dx%d" % utils_mod.RES_MAX
                self.toast.show(t("msg_res_range") % (lo, hi), "warn")
            else:
                self.toast.show(tr("格式不对，如 1280x720"), "warn")
            self._set_res(self.st.get("video_w"), self.st.get("video_h"),
                          self.st.get("video_res"))
            return
        w, h = geo
        label = "%dx%d" % (w, h)
        if label not in [lb for lb, _ in self._res_opts]:
            self._res_opts.append((label, (w, h, 0, 0)))
            self.cb_res["values"] = [lb for lb, _ in self._res_opts] + [t("label_custom")]
        self.cb_res.set(label)
        crs = self.st.get("custom_res_list", [])
        if label not in crs:
            crs.append(label)
            self.st["custom_res_list"] = crs[:10]
        self.st["custom_res"] = label
        self._save_now()

    def _pick_video_encoder(self):
        if getattr(self, "_video_enc", None):
            return self._video_enc
        enc = "libx264"
        try:
            r = run_hidden([FFMPEG, "-hide_banner", "-encoders"],
                           capture_output=True, timeout=15)
            if IS_MAC:
                if b"h264_videotoolbox" in r.stdout:
                    enc = "h264_videotoolbox"
            elif b"h264_nvenc" in r.stdout:
                enc = "h264_nvenc"
        except Exception:
            pass
        self._video_enc = enc
        return enc

    def _prewarm_encoder(self):
        try:
            enc = self._pick_video_encoder()
            self.q.put(("enc_status", enc))
        except Exception:
            self.q.put(("enc_status", "unknown"))

    def _enc_label(self, enc):
        if enc == "h264_nvenc":
            return t("enc_nvenc")
        if enc == "h264_videotoolbox":
            return t("enc_videotoolbox")
        if enc == "libx264":
            return t("enc_libx264")
        return t("enc_unknown")

    def toggle_video(self):
        if self.video:
            self.stop_video()
        else:
            self.start_video()

    def _refresh_win_vid(self):
        """刷新窗口列表。第 0 项是「按上方区域」——刷新后不能自动选中第一个窗口，
        否则「不选窗口就按区域录」这条路再也走不回去（只读下拉没法清空选择）。

        但选过的窗口要保住：点「刷新」往往正是因为游戏重启过，刷新一下选择就跳回
        「按上方区域」，接着按下开始录的就是区域——录错对象比列不出来更麻烦。
        """
        previous = self._selected_window_title()
        self._win_vid = enum_windows()
        titles = [title for title, _ in self._win_vid]
        self.cb_win_vid["values"] = [t("win_region")] + titles
        self.cb_win_vid.current(0)
        if previous and previous in titles:
            self.cb_win_vid.current(titles.index(previous) + 1)

    def _selected_window_title(self):
        try:
            sel = self.cb_win_vid.current() - 1      # 第 0 项是「按上方区域」
            if 0 <= sel < len(getattr(self, "_win_vid", [])):
                return self._win_vid[sel][0]
        except Exception:
            pass
        return None

    def _fallback_encoder(self):
        """NVENC 起不来：退回软编，并把「编码器」状态一起改掉。

        以前只改内部变量、只写一行日志，页面上仍写着「NVENC（硬件加速）」，
        实际用的是 CPU——卡顿时对不上号。
        """
        self._video_enc = "libx264"
        self.q.put(("log_v", t("msg_nvenc_fallback")))
        self.q.put(("enc_status", "libx264"))

    def start_video(self):
        if self._capture_conflict("video"):
            return
        if not self._ensure_out_folder(self.out_screen):
            return
        fps = int(self.cb_fps.get())
        try:
            _w, _h, _ox, _oy = self._cur_res()
            res_tag = "%dx%d" % (_w, _h)
        except Exception:
            res_tag = "rec"
        self.video_path = unique_path(os.path.join(
            self.out_screen, "screen_%s_%s.mp4" % (res_tag, time.strftime("%Y%m%d_%H%M%S"))))
        free = disk_free(self.out_screen)
        if free is not None:
            if free < VID_MIN_FREE:
                self.q.put(("log_v", t("msg_disk_low") % human_size(free)))
                self.toast.show(t("msg_disk_low") % human_size(free), "err")
                self.status(t("status_rec_blocked"))
                return
            self.q.put(("log_v", t("msg_disk_free") % human_size(free)))
            if free < VID_WARN_FREE:
                self.toast.show(t("msg_disk_warn") % human_size(free), "warn")
        enc = self._pick_video_encoder()
        cq, crf = {"high": ("20", "18"), "medium": ("26", "23"), "low": ("32", "28")}.get(
            self.st.get("video_quality", "medium"), ("26", "23"))
        if enc == "h264_nvenc":
            enc_args = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", cq]
        elif enc == "h264_videotoolbox":
            enc_args = ["-c:v", "h264_videotoolbox", "-q:v", "55"]
        else:
            enc_args = ["-c:v", "libx264", "-preset", "veryfast", "-crf", crf]
        # 分片 MP4：普通 mp4 的索引（moov）在收尾时才写，进程被杀/断电/编码器崩溃
        # 之后文件「有内容但打不开」。分片写法则每段都可播，已录部分至少能看。
        enc_args += ["-movflags", "+frag_keyframe+empty_moov", "-flush_packets", "1"]
        win_title = self._selected_window_title()
        if IS_MAC:
            cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "avfoundation",
                   "-framerate", str(fps), "-i", "1:none", "-an"] + enc_args + \
                ["-pix_fmt", "yuv420p", "-y", self.video_path]
            area_label = t("label_primary_screen")
        elif win_title:
            cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "gdigrab",
                   "-framerate", str(fps), "-i", "title=%s" % win_title, "-an"] + enc_args + \
                ["-pix_fmt", "yuv420p", "-y", self.video_path]
            area_label = win_title
            try:
                sel = self.cb_win_vid.current() - 1   # 第 0 项是「按上方区域」
                self._rec_box = self._win_vid[sel][1]
            except Exception:
                self._rec_box = None
        else:
            w, h, ox, oy = self._cur_res()
            vx, vy, vw, vh = virtual_screen()
            if vw > 0 and vh > 0 and (ox + w > vx + vw or oy + h > vy + vh):
                self.toast.show(t("msg_area_out") % (w, h, vw, vh), "err")
                self.status(tr("录屏区域超出桌面"))
                return
            cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "gdigrab",
                   "-framerate", str(fps)]
            if ox or oy:
                cmd += ["-offset_x", str(ox), "-offset_y", str(oy)]
            cmd += ["-video_size", "%dx%d" % (w, h), "-i", "desktop", "-an"] + enc_args + \
                ["-pix_fmt", "yuv420p", "-y", self.video_path]
            area_label = self.cb_res.get()
            self._rec_box = (ox, oy, w, h)
        try:
            self.video = popen_hidden(cmd, stdin=subprocess.PIPE)
        except Exception as e:
            self.toast.show(t("msg_rec_start_fail") % e, "err")
            self.video = None
            return
        time.sleep(0.8)
        if self.video.poll() is not None:
            self.video = None
            if enc == "h264_nvenc":
                self._fallback_encoder()
                self.start_video()
                return
            self.toast.show(t("msg_enc_unavailable"), "err")
            self.status(tr("录屏失败"))
            return
        self.q.put(("log_v", t("msg_encoder_area") % (enc, area_label)))
        self.video_t0 = time.time()
        self.btn_vid._text = t("btn_vid_stop")
        self.btn_vid._kind = "danger"
        self.btn_vid._icon = I_STOP
        self.btn_vid._draw()
        self.lb_vpath.configure(text=os.path.basename(self.video_path))
        self.status(tr("录屏中"))
        if self.sw_va.get():
            self.cap = AudioCapture(lambda v: self.q.put(("level", v)),
                                    lambda t: self.q.put(("atime", t)))
            self.cap_path = unique_path(os.path.join(
            self.out_audio, "audio_%s.wav" % time.strftime("%Y%m%d_%H%M%S")))
            self.cap.start(self.cap_path)
            self.q.put(("log_v", t("msg_capture_audio_from") % self.cap.device_name))
        threading.Thread(target=self._vtick,
                         args=(self.video, self.video_path, self.video_t0),
                         daemon=True).start()
        # 记录鼠标点击时间戳（复现 bug 路径用）
        self._clicks = []
        self._click_stop = threading.Event()
        threading.Thread(target=run_click_recorder,
                         args=(self._clicks.append, self._click_stop), daemon=True).start()
        try:
            auto = int(self.cb_autostop.get())
        except Exception:
            auto = 0
        if auto > 0:
            self._video_stop_job = self.root.after(auto * 1000, self._auto_stop_timer, self.video)

    def _auto_stop_timer(self, process):
        if process is None or process is not self.video:
            return
        self._video_stop_job = None
        self.q.put(("log_v", t("msg_auto_stop")))
        self.stop_video()

    def _vtick(self, process, path, started_at):
        tick = 0
        while process is self.video and process.poll() is None:
            self.q.put(("vtime", process, time.time() - started_at))
            try:
                self.q.put(("vsize", process, human_size(os.path.getsize(path))))
            except Exception:
                pass
            tick += 1
            if tick % 8 == 0:      # 约每 3.2 秒查一次盘，录到写满才停就白录了
                free = disk_free(self.out_screen)
                if free is not None and free < VID_CRIT_FREE:
                    self.q.put(("video_stop", process, free))
                    break
            time.sleep(0.4)
        self.q.put(("vtime", process, 0))
        if process is self.video and process.poll() is not None:
            # ffmpeg 自己退出（编码器崩了、输出被占用、磁盘异常）：界面还写着「录屏中」，
            # 计时器却停住，用户不知道已经没在录了
            self.q.put(("video_died", process))

    def _auto_stop_video(self, free=None):
        """磁盘快满时自动收尾：保住已录内容，而不是等写满后得到一个碎文件。"""
        if not self.video:
            return
        left = human_size(free) if free is not None else "?"
        self._append(self.txt_v, t("msg_disk_critical") % left)
        self.toast.show(t("msg_disk_critical") % left, "err")
        self.stop_video()

    def _overlay_clicks_bg(self, video, clicks, out):
        try:
            dur = float(self.st.get("click_hl_duration", "0.5"))
        except Exception:
            dur = 0.5
        color = self.st.get("click_hl_color", "red")
        res = overlay_clicks(video, clicks, out, duration=dur, color=color)
        if res != video:
            self.q.put(("log_v", tr("点击高亮已生成：%s") % os.path.basename(res)))
        else:
            self.q.put(("log_v", tr("点击高亮失败，保留原视频")))

    def stop_video(self):
        # 双击停止、自动停与手停撞一起，都会进两次：第二次没有 video 可停，
        # 若继续往下走会重复提示「已保存」、重复登记历史、重复起一个合流线程
        if not self.video:
            return
        if self._video_stop_job is not None:
            self.root.after_cancel(self._video_stop_job)
            self._video_stop_job = None
        try:
            self.video.stdin.write(b"q")
            self.video.stdin.flush()
            self.video.wait(timeout=15)
        except Exception:
            try:
                self.video.kill()
            except Exception:
                pass
        self.video = None
        self.lb_vtimer.configure(text="00:00")
        self._set_title_state("")
        self.btn_vid._text = t("btn_vid_start")
        self.btn_vid._kind = "primary"
        self.btn_vid._icon = I_PLAY
        self.btn_vid._draw()
        self.status(tr("已停止"))
        try:
            size = os.path.getsize(self.video_path)
        except Exception:
            size = 0
        empty = size < 1024          # 编码器没起来 / 秒停，正文没有内容
        capture = self.cap if self.cap and self.cap.capturing else None
        copy_token = None
        if empty:
            self.q.put(("log_v", t("msg_video_empty") % os.path.basename(self.video_path)))
            self.toast.show(t("msg_video_empty") % os.path.basename(self.video_path), "warn")
        else:
            vinfo = "（%s）" % human_size(size)
            self.q.put(("log_v", t("msg_video_saved") % (os.path.basename(self.video_path), vinfo)))
            if capture is not None:
                # 还要合流：这个 raw 文件随后会被清掉，别在 toast 里报它的名字
                self.q.put(("toast", (t("msg_video_stopping"), "ok")))
            else:
                self.toast.show(tr("录屏已保存：%s") % os.path.basename(self.video_path), "ok")
            self._hist_add("video", self.video_path)
            if self.st.get("video_copy_path", False):
                copy_token = self._video_copy_token = object()
            if capture is None:
                self.q.put(("video_ready", (self.video_path, self.video_path, copy_token)))
        if not empty and self.st.get("video_open_dir", False):
            try:
                self._open_any(self.out_screen)
            except Exception:
                pass
        highlighter = None
        if getattr(self, "_click_stop", None):
            self._click_stop.set()
            clicks = getattr(self, "_clicks", [])
            if clicks:
                self.q.put(("log_v", tr("点击时间戳：%s") % "、".join("%.1fs(%d,%d)" % c for c in clicks)))
                if self.st.get("click_highlight", False):
                    out = sibling_with_suffix(self.video_path, "hl")
                    box = getattr(self, "_rec_box", None)
                    mapped = map_clicks_to_frame(clicks, box)
                    if len(mapped) != len(clicks):
                        self.q.put(("log_v", tr("有 %d 次点击在录制区域外，已跳过")
                                    % (len(clicks) - len(mapped))))
                    if mapped:
                        highlighter = threading.Thread(target=self._overlay_clicks_bg,
                                                       args=(self.video_path, mapped, out), daemon=True)
                        highlighter.start()
        if not empty and capture is not None:
            # 把「这一段的」对象和路径钉死在参数里：合流是后台线程，若用户立刻开录
            # 下一段，self.cap / self.cap_path / self.video_path 都会被改写，
            # 结果会把下一段的声音合进这一段视频
            threading.Thread(target=self._mux,
                             args=(capture, self.video_path, self.cap_path, copy_token, highlighter),
                             daemon=True).start()
        elif capture is not None:
            # 空录屏也要把抓声停掉，否则 wav 一直写下去
            try:
                capture.stop()
            except Exception:
                pass
        if empty:
            # 空录屏不会走合流线程：状态行别一直挂着「已停止」
            self.q.put(("status", t("msg_ready")))

    def _mux(self, cap=None, vid=None, wav=None, copy_token=None, highlighter=None):
        cap = cap if cap is not None else self.cap
        vid = vid or self.video_path
        wav = wav or self.cap_path
        try:
            self._mux_once(cap, vid, wav, copy_token, highlighter)
        finally:
            # 合流不成功、成功、异常都一样：状态行从「已停止」回到就绪
            self.q.put(("status", t("msg_ready")))

    def _mux_once(self, cap, vid, wav, copy_token=None, highlighter=None):
        result = self._mux_recording(cap, vid, wav)
        if result is None:
            if vid:
                self.q.put(("video_ready", (vid, vid, copy_token)))
            return
        final, indexed = result
        self.q.put(("video_ready", (vid, final, copy_token)))
        if self.st.get("keep_raw_video", False):
            self.q.put(("log_v", tr("已按设置保留原始文件与临时音频")))
        elif indexed:
            if highlighter is not None:
                highlighter.join()
            removed = []
            for raw in (vid, wav):
                try:
                    if os.path.exists(raw):
                        os.remove(raw)
                        removed.append(os.path.basename(raw))
                except Exception:
                    pass
            if removed:
                self.q.put(("log_v", tr("已清理中间产物：%s") % "、".join(removed)))

    def _mux_recording(self, cap, vid, wav):
        try:
            cap.stop()
        except Exception:
            pass
        if not (vid and wav and os.path.exists(wav) and os.path.exists(vid)):
            return
        if getattr(cap, "frames", 0) == 0:
            # 端点静音时录到的 wav 只有文件头，合流必然失败；别报「合流失败」糊弄人
            self.q.put(("log_v", tr("录屏期间没有采集到声音（端点静音），已保留无声视频")))
            self.q.put(("toast", (tr("录屏已保存（无声）"), "warn")))
            try:
                os.remove(wav)
            except Exception:
                pass
            if self.video_path == vid:
                self.cap_path = None
            return
        self.q.put(("log_v", tr("合流中…")))
        preferred = sibling_with_suffix(vid, "av")
        staged = None
        try:
            with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(vid)),
                                             prefix=".lqa-mux-", suffix=".mp4", delete=False) as stream:
                staged = stream.name
            result = run_hidden([FFMPEG, "-v", "error", "-y", "-i", vid, "-i", wav, "-c:v", "copy",
                                 "-c:a", "aac", "-b:a", "160k", "-shortest", staged],
                                capture_output=True, timeout=900)
            if result.returncode != 0:
                detail = (result.stderr or b"").decode("utf-8", "ignore")[:200]
                raise OSError(detail or str(result.returncode))
            size = os.path.getsize(staged)
            if not size:
                raise OSError(t("msg_video_empty") % os.path.basename(preferred))
            for attempt in range(3):
                out = unique_path(preferred)
                try:
                    publish_new_file(staged, out)
                except FileExistsError:
                    if attempt == 2:
                        raise
                else:
                    break
        except subprocess.TimeoutExpired:
            self.q.put(("log_v", tr("合流超时（15 分钟），已保留原始视频与音频")))
            self.q.put(("toast", (tr("合流超时"), "err")))
            return
        except OSError as error:
            self.q.put(("log_v", tr("合流失败：%s") % error))
            self.q.put(("toast", (tr("合流失败"), "err")))
            return
        finally:
            if staged is not None:
                try:
                    os.unlink(staged)
                except OSError:
                    pass
        indexed = history.relocate_video(vid, out, size)
        self._hist_check_write()
        vinfo = "（%s）" % human_size(size)
        self.q.put(("log_v", t("msg_video_muxed") % (os.path.basename(out), vinfo)))
        if self.video_path == vid:      # 已经开始录下一段就别动它的路径
            self.video_path = out
            self.cap_path = None
        # 合成后的成片才是用户要去找的那个文件：toast 里报它的名字与大小
        # （以前只报「录屏已合成」，而开头那句报的是随后被清掉的 raw）
        self.q.put(("toast", (t("msg_video_saved") % (os.path.basename(out), vinfo), "ok")))
        return out, indexed

    # ---------- 设置 ----------
    def pick_root(self):
        d = filedialog.askdirectory(title=t("btn_pick_root"))
        if not d:
            return
        old_root = self.out_root
        self.st["out_root"] = d
        # 以前只改标签：out_shot/out_audio 还指向旧目录，截图继续落在老地方，
        # 用户以为没生效。这里真正切换目录并立刻保存。
        self._dirs()
        self._save_now()
        root_dir = self.st.get("out_root", d)
        self.lb_root.configure(text=shorten(root_dir, 62))
        self.lb_out.configure(text=tr("输出  ") + shorten(root_dir, 46))
        self._update_root_size()
        try:
            self._load_audio_list()
        except Exception:
            pass
        changed = (os.path.normcase(os.path.abspath(old_root or ""))
                   != os.path.normcase(os.path.abspath(root_dir)))
        if changed:
            # 画廊和「当前截图」还指着旧目录：切完立刻按新目录重载，
            # 否则新截图进新目录、画廊还在翻旧的，两批文件混着看
            self._gal_cur = None
            self._gal_loaded = False
            self._thumb_cache = {}
            try:
                if self.cur == "shot":
                    self._load_gallery()
            except Exception:
                pass
        msg = t("msg_out_dir_applied") % shorten(root_dir, 40)
        if changed and old_root:
            msg += t("msg_out_dir_old") % shorten(old_root, 40)
        self.toast.show(msg, "ok")

    def _update_root_size(self):
        try:
            self.lb_root_size.configure(text=tr("计算中…"))
        except Exception:
            pass
        threading.Thread(target=self._root_size_worker, daemon=True).start()

    def _root_size_worker(self):
        try:
            d = self.st.get("out_root", "")
            sz = dir_size(d) if d else 0
            self.q.put(("root_size", human_size(sz)))
        except Exception:
            pass

    def _save_soon(self, delay=400):
        """把「改一下就希望留着」的控件改动合并成一次落盘（连点/连续输入不噎磁盘）。

        以前这些下拉/输入只写进内存，关窗时才落盘：被任务管理器关掉、断电、
        或者程序崩一次，刚选好的截图格式、OCR 语言、高亮时长就都回去了。
        """
        job = getattr(self, "_save_soon_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        try:
            self._save_soon_job = self.root.after(delay, self._flush_save_soon)
        except Exception:
            self._save_soon_job = None
            self._save_now()

    def _flush_save_soon(self):
        self._save_soon_job = None
        self._save_now()

    def _save_now(self):
        """即时保存（开关/目录选择）：失败要明确提示，不能假装存上了。"""
        ok = save_settings(self.st)
        if ok is False:
            self.toast.show(t("msg_settings_save_fail") % shorten(SETTINGS_PATH, 40), "err")
        else:
            self._refresh_backup_row()
        return ok

    def _set_video_audio(self, v):
        """「同时抓声音」在录屏页与设置页是同一项设置：同步两边并立刻保存。"""
        self.st["video_audio"] = bool(v)
        for attr in ("sw_va", "sw_va_default"):
            sw = getattr(self, attr, None)
            if sw is not None:
                try:
                    if bool(sw.get()) != bool(v):
                        sw.set(bool(v))
                except Exception:
                    pass
        self._save_now()

    def _refresh_langdb_labels(self):
        """语言包路径 + 体检结论：条目数、是否在临时目录、是不是少得不像真库。

        选错库（比如测试留下的小库）时界面只会「搜不到台词」，设置页看起来一切正常；
        把体检结论直接写在这行上，才看得出该重选。
        """
        path = self.st.get("langpack_db", "")
        health = utils_mod.langpack_summary(path) if path else None
        for attr, n in (("lb_langdb", 50), ("lb_langdb_lang", 60)):
            lb = getattr(self, attr, None)
            if lb is None:
                continue
            text = shorten(path, n) if path else t("none_selected")
            level = None
            if health is not None:
                if health.get("missing"):
                    text += " · " + t("msg_langdb_gone_short")
                    level = "warn"
                elif health["error"]:
                    text += " · " + t("msg_langdb_unreadable")
                    level = "warn"
                elif health["temp"]:
                    text += " · " + t("msg_langdb_temp")
                    level = "warn"
                elif health["small"]:
                    text += " · " + (t("msg_langdb_few") % health["rows"])
                    level = "warn"
                else:
                    text += " · " + (t("msg_langdb_rows") % health["rows"])
            try:
                lb.configure(text=text, fg=(T.amber if level == "warn" else
                                            (T.text if path else T.dim2)))
            except Exception:
                pass

    def pick_langdb(self):
        options = {"title": t("btn_pick_langdb"),
                   "filetypes": [("SQLite", "*.db *.sqlite"), (t("filetype_all"), "*.*")]}
        current = (self.st.get("langpack_db") or "").strip()
        if current and os.path.isdir(os.path.dirname(os.path.abspath(current))):
            # 语言包常放在同一个共享目录：从当前库所在目录开始，别每次都从系统默认目录翻
            options["initialdir"] = os.path.dirname(os.path.abspath(current))
        path = filedialog.askopenfilename(**options)
        if path:
            rows, error = langpack_probe(path)
            if error:
                # 选错了就别写进设置：否则原来的好配置被换掉，界面只会「搜不到台词」
                self.toast.show(t("msg_langdb_bad") % shorten(error, 60), "err")
                return
            if not self.is_lite and self._lang_db:
                current = os.path.normcase(os.path.abspath(self._lang_db))
                if os.path.normcase(os.path.abspath(path)) != current:
                    self._reset_lang_search()
            self.st["langpack_db"] = path
            # 以前只改内存和设置页标签，没写盘：重启后又要重新选
            self._save_now()
            self._refresh_langdb_labels()
            self.toast.show(t("msg_langdb_ok") % rows, "ok")

    def pick_watch(self):
        d = filedialog.askdirectory(title=tr("选择监听目录（拖文件进去自动处理）"))
        if d:
            self.st["watch_dir"] = d
            self.lb_watch.configure(text=shorten(d, 40))
            self._save_now()
            self._apply_watch_setting()     # 换目录即刻生效，不用重启

    def pick_txt_out(self):
        d = filedialog.askdirectory(title=tr("选择转写输出目录（留空=和媒体同目录）"))
        if d:
            self.st["txt_out_dir"] = d
            self.lb_txt_out.configure(text=shorten(d, 40))
            # 选完就落盘：和监听目录/语言包库一致，不用再点「保存设置」
            self._save_now()

    def _apply_watch_setting(self):
        """按当前设置启停「监听目录」，改完设置立刻生效，不用重启。"""
        want = bool(self.st.get("watch_enabled", False))
        d = self.st.get("watch_dir", "")
        running = self._watch_stop is not None and not self._watch_stop.is_set()
        if running and (not want or not d or d != self._watch_dir_current):
            try:
                self._watch_stop.set()
            except Exception:
                pass
            self._watch_stop = None
            self._watch_dir_current = ""
            running = False
        if not want or running:
            return
        if (not d or not os.path.isdir(d)) and not getattr(self, "_watch_warned", False):
            # 开关是开的、目录却不在了（U 盘拔掉/目录改名）：以前静默不监听，
            # 用户以为文件会被自动处理。提示一次，开关保持原样方便改回正确目录。
            self._watch_warned = True
            msg = (t("msg_watch_no_dir") if not d
                   else t("msg_watch_dir_missing") % shorten(d, 40))
            try:
                self.toast.show(msg, "warn")
            except Exception:
                pass
        if d:
            self._watch_stop = watch_directory(d, self._on_watch_file)
            self._watch_dir_current = d

    WATCH_IMAGE_EXTS = (".png", ".jpg", ".jpeg")
    WATCH_AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".flac")
    # 转写链路本来就是 ffmpeg 解码，视频同样能转：以前监听目录里丢 mp4 什么都不会发生
    WATCH_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".wmv")

    def _on_watch_file(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext in self.WATCH_IMAGE_EXTS:
            self.q.put(("log_lang", tr("监听：新图片 %s → OCR") % os.path.basename(path)))
            threading.Thread(target=self._watch_ocr, args=(path,), daemon=True).start()
        elif ext in self.WATCH_AUDIO_EXTS:
            self.q.put(("log_watch_t", tr("监听：新音频 %s → 转写") % os.path.basename(path)))
            threading.Thread(target=self._watch_transcribe, args=(path,), daemon=True).start()
        elif ext in self.WATCH_VIDEO_EXTS:
            self.q.put(("log_watch_t", tr("监听：新视频 %s → 转写") % os.path.basename(path)))
            threading.Thread(target=self._watch_transcribe, args=(path,), daemon=True).start()

    def _preserve_manual_transcript(self):
        return bool(self._trans_busy or self._manual_transcript_started or self._txt_edit_target
                    or (self.txt_t.cget("state") == "normal" and self.txt_t.edit_modified()))

    def _watch_ocr(self, path):
        if not self._ocr_claim(path):
            return
        try:
            langs = self.st.get("ocr_lang", OCR_DEFAULT_LANG)
            with self._ocr_guard():
                result = run_hidden(["tesseract", path, "stdout", "-l", langs],
                                    capture_output=True, text=True, encoding="utf-8",
                                    timeout=180)
            if result.returncode != 0:
                detail = " ".join((result.stderr or "").split())[:200]
                raise RuntimeError(detail or "tesseract (%d)" % result.returncode)
            text = (result.stdout or "").strip()
            name = os.path.basename(path)
            self._hist_add("shot", path, text)
            self.q.put(("log_lang", "OCR %s：\n%s" % (name, text[:200])))
            # 监听目录的结果要能在任何页面看到：以前只写进「语言包」页的日志框，
            # 人在截图页等结果时完全不知道这张图处理完没有
            if text:
                self.q.put(("toast", (t("msg_watch_ocr_done")
                                      % (name, len(text.replace("\n", ""))), "ok")))
            else:
                self.q.put(("toast", (t("msg_watch_ocr_empty") % name, "warn")))
            # 手动 OCR 会落一份同名 txt，监听目录这条自动化路径以前不落：
            # 之后在截图页打开这张图，结果框是空的（只有索引里还有文字）
            if text:
                txt_path, save_error = _save_generated_text(path, "", text)
                if save_error is not None:
                    self.q.put(("log_lang", t("msg_txt_save_fail")
                                % (os.path.basename(txt_path), save_error)))
                else:
                    self.q.put(("log_lang", tr("OCR 结果已存：%s") % os.path.basename(txt_path)))
        except Exception as error:
            detail = str(error)
            append_failure_log(log_dir(), "ocr", detail)
            name = os.path.basename(path)
            self.q.put(("log_lang", tr("OCR 失败 %s：%s") % (name, detail)))
            self.q.put(("toast", (t("msg_watch_ocr_fail")
                                  % (name, " ".join(detail.split())[:60]), "err")))
        finally:
            self._ocr_release(path)

    def _watch_transcribe(self, path):
        """排队串行转写：同时落地多个音频时，别让多个线程抢同一个模型。"""
        with self._watch_lock:
            self._watch_q.put(path)
            if self._watch_worker is not None and self._watch_worker.is_alive():
                return
            self._watch_worker = threading.Thread(target=self._watch_worker_loop, daemon=True)
            self._watch_worker.start()

    def _watch_worker_loop(self):
        while True:
            with self._watch_lock:
                try:
                    path = self._watch_q.get_nowait()
                except queue.Empty:
                    self._watch_worker = None
                    return
            name = os.path.basename(path)
            try:
                saved = self._transcribe(path, "log_watch_t", cancel=threading.Event())
            except Exception as e:
                self.q.put(("log_watch_t", tr("监听转写失败 %s：%s") % (name, e)))
                self.q.put(("toast", (t("msg_watch_trans_fail")
                                      % (name, " ".join(str(e).split())[:60]), "err")))
                continue
            # 排队静默转写，跑完也给一句：否则在录音页/截图页等着的人只能凭日志猜
            if saved:
                self.q.put(("toast", (t("msg_watch_trans_done") % name, "ok")))
            elif saved is False:
                self.q.put(("toast", (t("msg_watch_trans_fail") % (name, ""), "err")))

    def _claim_job(self, key, label=""):
        """长任务防重入：同一个 key 在跑时返回 False 并提示一句。

        全量扫描/格式检查/自检都是几十秒的 CPU 或子进程，连点两次就真的跑两遍，
        而且两边的结果会互相盖掉对方写进文本框的内容。
        """
        running = getattr(self, "_jobs_running", None)
        if running is None:
            running = self._jobs_running = set()
        if key in running:
            self.toast.show(t("msg_job_running") % (label or key), "warn")
            return False
        running.add(key)
        return True

    def _finish_job(self, key):
        running = getattr(self, "_jobs_running", None)
        if running is not None:
            running.discard(key)

    def _task_busy(self):
        """正在录屏/录音/转写时不能重建界面：会丢掉按钮状态和进行中的提示。"""
        return bool(self.video or (self.cap and self.cap.capturing) or self._trans_busy)

    def _rebuild_ui(self):
        """重建全部界面。tk 控件的颜色与字号在创建时就定死了，换主题/语言/缩放/模式只能重建。"""
        cur = self.cur or "shot"
        self.is_lite = getattr(self, "_force_lite", False) or \
            self.st.get("mode", "pro") == "lite"
        if self.is_lite and cur == "lang":
            cur = "shot"
        try:
            w, h = self.root.winfo_width(), self.root.winfo_height()
        except Exception:
            w, h = 0, 0
        old_factor = T.scale
        keep_path = self.var_path.get()
        keep_row = self.var_feishu_row.get()
        # 换主题/语言只是换外观，不该把「正在看哪张图、历史筛了什么」清掉
        keep_shot = getattr(self, "_gal_cur", None)
        keep_hist = None
        try:
            keep_hist = (self.var_hist.get(), self.var_hist_from.get(), self.var_hist_to.get(),
                         self.cb_hist_kind.get(), self.cb_hist_order.get(),
                         bool(self.sw_hist_missing.get()))
        except Exception:
            keep_hist = None
        keep_audio_q = ""
        try:
            keep_audio_q = self.var_audio_q.get()
        except Exception:
            pass
        keep_lang = None
        try:
            keep_lang = (self.var_lang.get(), self.cb_lang_col.get())
        except Exception:
            pass
        # 录音页右边正在看的稿子：换主题/语言后不能变回占位符
        keep_audio_txt = None
        try:
            if getattr(self, "_audio_txt_path", None) and not getattr(self.txt_a, "_ph", True):
                keep_audio_txt = self._audio_txt_path
        except Exception:
            keep_audio_txt = None
        transcript = self.txt_t
        keep_transcript = None
        if not transcript._ph:
            keep_transcript = (
                transcript.get("1.0", "end-1c"), transcript.cget("state"),
                transcript.edit_modified(), self._txt_edit_target, self._txt_edit_source,
                bool(self.lb_txt_saved.cget("text")),
            )
        resume_autosave = bool(getattr(self, "_txt_autosave_job", None))
        self._cancel_txt_timing()
        self._cancel_txt_autosave()
        self._cancel_shot_delay()
        if getattr(self, "_save_soon_job", None) is not None:
            # 还有没落盘的控件改动：重建前先冲掉，别等下一个 after 去碰已销毁的控件
            try:
                self.root.after_cancel(self._save_soon_job)
            except Exception:
                pass
            self._save_soon_job = None
            self._save_now()
        try:                      # 旧 toast 的定时器要撤，不然 destroy 后回调报错
            if getattr(self.toast, "_job", None):
                self.toast.after_cancel(self.toast._job)
                self.toast._job = None
        except Exception:
            pass
        for child in list(self.root.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        self.pages.clear()
        self.nav.clear()
        T.apply(self.st.get("theme", "dark"))
        apply_ui_scale(self.root, self.st.get("ui_scale", "auto"))
        apply_ttk_style(self.root)
        self._build()
        if keep_transcript is not None:
            body, state, modified, target, source, had_saved_hint = keep_transcript
            self._txt_edit_target = target
            self._txt_edit_source = source
            transcript = self.txt_t
            transcript.configure(state="normal", fg=T.text)
            transcript.delete("1.0", "end")
            transcript.insert("1.0", body)
            transcript._ph = False
            if state == "normal":
                self._tag_timestamps()
            transcript.configure(state=state)
            transcript.edit_modified(modified)
            if target and had_saved_hint:
                self.lb_txt_saved.configure(text=t("msg_saved_at") % shorten(target, 70))
            if resume_autosave and self._pending_transcript_edit():
                self._on_txt_edited()
        if w > 1 and h > 1:
            # 换了缩放档位就把窗口按比例放大，否则字变大、窗口不变又挤成一团
            ratio = T.scale / max(old_factor, 0.01)
            nw, nh = int(w * ratio), int(h * ratio)
            try:
                _vx, _vy, vw, vh = virtual_screen()
                if vw > 100 and vh > 100:
                    nw, nh = min(nw, vw - 20), min(nh, vh - 60)
            except Exception:
                pass
            self.root.geometry("%dx%d" % (nw, nh))
        self.cur = None
        self.select(cur)
        if keep_path:
            self.var_path.set(keep_path)
            try:
                self.entry_path.configure(fg=T.text)
            except Exception:
                pass
        try:
            self.var_feishu_row.set(keep_row)
        except Exception:
            pass
        self._restore_view_state(cur, keep_shot, keep_hist, keep_audio_q, keep_lang,
                                 keep_audio_txt)
        # 画廊缩略图要解码 2K 截图（约 1.5s）、标题栏要跑一次全量布局，
        # 都别压在这条切换动作上：先让新界面出来，再补这两件。
        self._gal_loaded = False
        if self.cur == "shot":
            self.root.after(300, self._schedule_gallery)
        dark = self.st.get("theme", "dark") != "light"
        self.root.after(60, lambda: dark_titlebar(self.root, dark=dark))

    def _restore_view_state(self, cur, keep_shot, keep_hist, keep_audio_q, keep_lang,
                            keep_audio_txt=None):
        """界面重建后把「我在看什么」放回去：选中的截图、历史筛选、录音搜索、
        语言包查询，以及录音页正在看的稿子。"""
        if keep_shot and os.path.exists(keep_shot):
            # 画廊是懒加载的，等它建好再选回那张（一次性，别影响之后新截的图）
            self._gal_prefer = keep_shot
        if keep_hist is not None:
            try:
                self.var_hist.set(keep_hist[0])
                self.var_hist_from.set(keep_hist[1])
                self.var_hist_to.set(keep_hist[2])
                if keep_hist[3]:
                    self.cb_hist_kind.set(keep_hist[3])
                if keep_hist[4]:
                    self.cb_hist_order.set(keep_hist[4])
                self.sw_hist_missing.set(keep_hist[5])
            except Exception:
                pass
        if keep_audio_q:
            try:
                self.var_audio_q.set(keep_audio_q)      # trace 会把列表重新载入
            except Exception:
                pass
        if keep_lang is not None:
            try:
                # 只放回关键词：列选择由 `_lang_col_sel` 自己恢复成**新语言**的文案，
                # 这里再塞旧文案会把「中文命中」塞进英文界面
                self.var_lang.set(keep_lang[0])
            except Exception:
                pass
        if keep_audio_txt and os.path.isfile(keep_audio_txt):
            try:
                if self._show_audio_txt(keep_audio_txt):
                    name = os.path.basename(keep_audio_txt)
                    if name in list(self.cb_hist_txt["values"]):
                        self.cb_hist_txt.set(name)
                    for i, media in enumerate(getattr(self, "_audio_paths", []) or []):
                        if keep_audio_txt in self._txt_candidates(media):
                            self.audio_list.selection_clear(0, "end")
                            self.audio_list.selection_set(i)
                            break
            except Exception:
                pass
        if cur == "history":
            try:
                self._do_history_search()
            except Exception:
                pass

    def export_settings(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("JSON", "*.json")],
            initialfile="lqa_studio_settings.json")
        if not path:
            return
        try:
            data = dict(self.st)
            # 以前只剔除飞书 token：llm_api_key / hf_token 会被原样写进导出文件，
            # 传给同事就等于把密钥发出去了
            stripped = [k for k in SECRET_KEYS + ("feishu_sheet",) if k in data]
            for k in SECRET_KEYS + ("feishu_sheet",):
                data.pop(k, None)
            with _staged_export(path, prefix=".lqa-settings-", replace_existing=True) as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            # 回执要说清剔掉了什么：只提「飞书 token」会让用户以为 llm key / HF token 也一起带走了
            self.toast.show((t("msg_cfg_exported_secrets") % len(stripped)) if stripped
                            else t("msg_cfg_exported_all"), "ok")
        except Exception as e:
            self.toast.show(t("msg_cfg_export_fail") % e, "err")

    def import_settings(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError(tr("不是设置文件（顶层应为键值表）"))
            kept_local = [k for k in ("feishu_token", "feishu_sheet")
                          if not data.get(k) and self.st.get(k)]
            for k in ("feishu_token", "feishu_sheet"):
                if not data.get(k) and self.st.get(k):
                    data[k] = self.st[k]
            msg = self._apply_settings_dict(data, "msg_cfg_imported")
            if msg:
                if kept_local:
                    # 文件里没有飞书配置：本机原来的会留着，说一句免得用户以为被清空
                    msg += " · " + t("msg_cfg_kept_local") % len(kept_local)
                self.toast.show(msg, "ok")
        except Exception as e:
            self.toast.show(t("msg_cfg_import_fail") % e, "err")

    def _sync_page_controls(self):
        """把散在各页上的设置控件同步成当前 `self.st`。

        这些控件（转写语种、延时秒数、录屏帧率/质量、录音端点/定时停止）不在设置页，
        却和设置页读写同一批键；保存设置或导入配置后要一起变，否则两处各说各话。
        """
        for attr, key in (("cb_tlang", "lang"), ("cb_delay", "shot_delay")):
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                value = self.st.get(key)
                if value is not None:
                    widget.set(str(value))
            except Exception:
                pass
        try:
            if getattr(self, "cb_fps", None) is not None:
                self.cb_fps.set(str(self.st.get("fps", 30)))
            if getattr(self, "cb_quality", None) is not None:
                self.cb_quality.set(quality_label(self.st.get("video_quality", "medium")))
        except Exception:
            pass
        try:
            if getattr(self, "cb_adev", None) is not None and hasattr(self, "_endpoints"):
                self._set_endpoints(self._endpoints or [])
            if getattr(self, "cb_a_autostop", None) is not None:
                self.cb_a_autostop.set(self._autostop_value(
                    "audio_autostop", self.cb_a_autostop["values"]))
            if getattr(self, "cb_autostop", None) is not None:
                self.cb_autostop.set(self._autostop_value(
                    "video_autostop", self.cb_autostop["values"]))
        except Exception:
            pass

    def _apply_settings_dict(self, data, done_key):
        """把一份设置（导入的文件 / 自动备份）校验、落盘、应用。返回提示文案或空串。

        别人的 settings.json 或旧版备份可能缺键、手改过、或有拼错的键：
        先过一遍校验，坏值回落默认，而不是原样写进设置再让界面读不动。
        """
        old_theme = self.st.get("theme", "dark")
        old_lang = self.st.get("ui_lang", "zh")
        old_scale = self.st.get("ui_scale", "auto")
        old_langdb = self.st.get("langpack_db", "")
        merged = dict(self.st)
        merged.update(data)
        clean, fixed = utils_mod.sanitize_settings(merged)
        if save_settings(clean) is False:
            self.toast.show(t("msg_settings_save_fail") % shorten(SETTINGS_PATH, 40), "err")
            return ""
        self.st = clean
        self._sync_page_controls()
        visual_changed = (self.st.get("theme") != old_theme
                          or self.st.get("ui_lang") != old_lang
                          or self.st.get("ui_scale") != old_scale)
        if visual_changed:
            set_lang(self.st.get("ui_lang", "zh"))
        self._dirs()
        try:
            self._apply_watch_setting()
        except Exception:
            pass
        if self._task_busy():
            # 录制/转写中不能重建：外观变化要靠下次启动（其它项已在 st 里，落盘无碍）
            msg = t("msg_cfg_imported_restart") if visual_changed else t(done_key)
        else:
            # 即使外观没变也重建：设置页/各页控件还显示旧值，用户接着点「保存设置」
            # 会把刚导入的值又盖回去
            self._rebuild_ui()
            msg = t(done_key)
        if fixed:
            msg += " · " + (t("msg_cfg_fixed") % len(fixed))
        # 没重建界面时（只换了路径/模型等），设置页那几行路径与体检结论还是旧的
        try:
            self._refresh_langdb_labels()
        except Exception:
            pass
        # 语言包库换了：之前搜出来的结果属于旧库，继续留着会和新路径对不上
        if self.st.get("langpack_db", "") != old_langdb:
            try:
                self._reset_lang_search()
            except Exception:
                pass
        self._refresh_backup_row()
        return msg

    def _refresh_backup_row(self):
        """设置页那行备份信息：几份、最近一份什么时候、有没有读不出来的旧文件。"""
        label = getattr(self, "lb_backup", None)
        if label is None:
            return
        backups = utils_mod.settings_backups()
        broken = utils_mod.settings_broken()
        if backups:
            newest = time.strftime("%m-%d %H:%M", time.localtime(backups[0][1]))
            text = t("msg_backup_count") % (len(backups), newest)
        else:
            text = t("msg_backup_none")
        try:
            label.configure(text=text)
            if broken:
                self.lb_backup_broken.configure(text=t("msg_backup_broken") % len(broken))
                if not self.lb_backup_broken.winfo_manager():
                    self.lb_backup_broken.pack(fill="x", pady=(4, 0))
            else:
                self.lb_backup_broken.configure(text="")
            self.btn_restore_backup.configure_state("normal" if backups else "disabled")
        except Exception:
            pass

    def restore_settings_backup(self):
        """用最近一份能读的备份覆盖当前设置：改坏了配置时的退路。"""
        usable = [(path, stamp) for path, stamp in utils_mod.settings_backups()
                  if utils_mod.read_settings_copy(path)]
        if not usable:
            self.toast.show(t("msg_backup_missing"), "warn")
            self._refresh_backup_row()
            return
        path, stamp = usable[0]
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
        if not messagebox.askyesno(APP_NAME, t("msg_backup_confirm") % when):
            return
        data = utils_mod.read_settings_copy(path)
        if not data:
            self.toast.show(t("msg_backup_unreadable") % os.path.basename(path), "err")
            return
        msg = self._apply_settings_dict(data, "msg_backup_restored")
        if msg:
            # 回执里带上「哪一份」：备份是按时间自动挑最新的，用户事后要能对上账
            self.toast.show("%s · %s（%s）" % (msg, when, os.path.basename(path)), "ok")

    def save_st(self):
        settings = dict(self.st)
        settings["model"] = self.cb_model.get()
        settings["lang"] = self.cb_lang.get()
        try:
            settings["video_w"], settings["video_h"], _ox, _oy = self._cur_res()
            settings["video_res"] = self.cb_res.get()
            settings["fps"] = int(self.cb_fps.get())
        except Exception:
            pass
        settings["keep_raw_video"] = self.sw_keep_raw.get()
        settings["video_audio"] = self.sw_va_default.get()
        # 录屏页的点击高亮/输出选项平时靠控件回调即时写 st；这里再按当前
        # 控件状态兜一次，导入设置或程序化改值后也不会存到旧值
        for attr, key in (("sw_hl", "click_highlight"),
                          ("sw_open_dir", "video_open_dir"),
                          ("sw_copy_path", "video_copy_path")):
            sw = getattr(self, attr, None)
            if sw is not None:
                try:
                    settings[key] = bool(sw.get())
                except Exception:
                    pass
        try:
            settings["click_hl_duration"] = self.cb_hl_dur.get()
            settings["click_hl_color"] = color_value(self.cb_hl_color.get())
        except Exception:
            pass
        settings["feishu_token"] = self.var_feishu_token.get().strip()
        settings["feishu_sheet"] = self.var_feishu_sheet.get().strip()
        settings["feishu_col"] = self.var_feishu_col.get().strip().upper() or "I"
        settings["beam_size"] = int(self.cb_beam.get())
        try:
            settings["trans_window"] = int(self.cb_trans_window.get())
        except Exception:
            settings["trans_window"] = int(settings.get("trans_window", 20))
        settings["vad_filter"] = self.sw_vad.get()
        settings["seg_sens"] = self.cb_seg.get()
        if not self.is_lite:
            settings["auto_ocr"] = bool(self.sw_ocr_after.get())
            settings["diarize"] = self.sw_diarize.get()
            settings["hf_token"] = self.var_hf_token.get().strip()
            settings["llm_judge"] = self.sw_llm.get()
            settings["llm_model"] = self.var_llm_model.get().strip() or "qwen3.5:4b"
            # 这三项原来根本没写回设置：选了后端、改了端点、填了 key 都会被丢掉
            settings["llm_backend"] = self.cb_llm_backend.get() or "ollama"
            settings["llm_endpoint"] = self.var_llm_ep.get().strip() or "http://localhost:11434"
            settings["llm_api_key"] = self.var_llm_key.get().strip()
        settings["watch_enabled"] = self.sw_watch.get()
        settings["video_quality"] = quality_value(self.cb_quality.get())
        old_lang = self.st.get("ui_lang", "zh")
        old_theme = self.st.get("theme", "dark")
        old_scale = self.st.get("ui_scale", "auto")
        old_mode = self.st.get("mode", "pro")
        settings["ui_lang"] = self.cb_ui_lang.get()
        settings["theme"] = self.cb_theme.get()
        settings["ui_scale"] = scale_value(self.cb_scale.get())
        settings["mode"] = "lite" if self.cb_mode.get() == t("mode_lite") else "pro"
        # 用户在本次运行里改了模式：以保存的值为准，不再沿用 --lite 的临时强制
        if settings["mode"] != ("lite" if self.is_lite else "pro"):
            self._force_lite = False
        changed = (settings["ui_lang"] != old_lang or settings["theme"] != old_theme
                   or settings["ui_scale"] != old_scale or settings["mode"] != old_mode)
        if save_settings(settings) is False:
            msg = t("msg_settings_save_fail") % shorten(SETTINGS_PATH, 40)
            self.toast.show(msg, "err")
            self.status(msg)
            return
        self.st = settings
        self._sync_page_controls()
        busy = self._task_busy()
        # 正在录屏/录音/转写时不重建界面；这时也不能把运行语言切过去，
        # 否则页头按新语言重画、页面里的控件还是旧语言（英文标题配中文按钮）。
        set_lang(old_lang if (changed and busy) else self.st["ui_lang"])
        self._dirs()
        try:
            self._apply_watch_setting()
        except Exception:
            pass
        if changed:
            if busy:
                self.toast.show(t("msg_visual_restart"), "warn")
            else:
                self._rebuild_ui()
                self.toast.show(t("msg_visual_applied"), "ok")
        else:
            self.toast.show(tr("设置已保存"), "ok")

    def reset_settings(self):
        if not messagebox.askyesno(APP_NAME, t("msg_reset_confirm")):
            return
        defaults = default_settings()
        kept = [k for k in RESET_KEEPS if self.st.get(k)]
        for key in kept:
            defaults[key] = self.st[key]
        if save_settings(defaults) is False:
            self.toast.show(t("msg_settings_save_fail") % shorten(SETTINGS_PATH, 40), "err")
            return
        self.st = defaults
        set_lang(self.st.get("ui_lang", "zh"))
        self._dirs()
        # 旧实现只手工回填了几项控件，主题/语言/缩放/飞书/自动 OCR 等都还是旧值，
        # 界面与刚写回的 settings.json 会对不上。直接重建界面最稳。
        self._rebuild_ui()
        # 恢复默认不动路径与密钥：说清楚留了哪几项，免得用户以为截图/录音会被挪走
        # 只数「这次真的从旧设置里留下来的」那几项：默认值里本来就有 out_root，
        # 按 defaults 判断会把没改过的默认路径也说成「保留」
        kept_names = [t(key) for name, key in RESET_KEEP_LABELS if name in kept]
        if kept_names:
            self.toast.show(t("msg_reset_done_kept") % (len(kept_names),
                                                        "、".join(kept_names[:4])), "ok")
        else:
            self.toast.show(t("msg_reset_done"), "ok")


def apply_ttk_style(root):
    """ttk 控件不跟着 tk 的 bg/fg 走，必须按当前 T.* 显式配一遍。

    主题在 Studio.__init__ 里用 T.apply 切换，所以样式必须在那之后配；
    启动时先读设置再调本函数，否则浅色主题会顶着一堆深色下拉框。
    """
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TCombobox", fieldbackground=T.surface2, background=T.surface2,
                    foreground=T.text, arrowcolor=T.dim, bordercolor=T.border,
                    lightcolor=T.surface2, darkcolor=T.surface2, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", T.surface2)],
              foreground=[("readonly", T.text)])
    # 下拉展开后是个 tk Listbox，系统默认白底，深浅两套都得单独指定
    for opt, col in (("background", T.surface2), ("foreground", T.text),
                     ("selectBackground", T.accent), ("selectForeground", T.on_accent)):
        try:
            root.option_add("*TCombobox*Listbox.%s" % opt, col)
        except Exception:
            pass
    style.configure("TSeparator", background=T.border)
    style.layout("Dark.Vertical.TScrollbar", [
        ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("Dark.Vertical.TScrollbar", background=T.surface3,
                    troughcolor=T.surface, bordercolor=T.surface, arrowcolor=T.surface,
                    width=9, relief="flat")
    return style


def apply_ui_scale(root, choice):
    """按设置调 tk 的字号缩放（tk scaling = 每 pt 的像素数）。改变后需重建界面才生效。

    同时把倍数交给 T.scale：控件尺寸（按钮/卡片/开关/导航）是写死的像素，
    跟着一起缩才能保证字大了不会顶出背景；窗口尺寸在 _build / __init__ 里
    也按它放大。

    缩放档位超过桌面能容纳的上限时按上限生效（记在 root._ui_scale_capped，
    界面起来后提示一次）：250% 需要 2950x2050 的窗口，1440p 桌面放不下，
    硬用会让窗口下半截跑到屏幕外、底部按钮点不到。
    """
    factor = ui_scale_factor(choice)
    capped = False
    try:
        _vx, _vy, vw, vh = virtual_screen()
        factor, capped = clamp_scale_to_screen(factor, vw, vh)
    except Exception:
        pass
    T.set_scale(factor)
    try:
        root.tk.call("tk", "scaling", TK_SCALING_BASE * factor)
    except Exception:
        pass
    try:
        root._ui_scale_capped = (choice, factor) if capped else None
    except Exception:
        pass
    return factor


def _crash_log_write(log_dir, exc_type, exc, tb, thread_name=""):
    """把一次异常追到 logs/error.log，返回路径（失败返回空串）。

    线程名要写进去：后台转写/OCR/录屏串行跑，只有主线程的栈看不出是谁炸的。
    """
    import traceback
    try:
        os.makedirs(log_dir, exist_ok=True)   # 目录被删/没建过时也要能落盘
        path = os.path.join(log_dir, "error.log")
        # 长期运行的机器上这个文件只增不减：超过 1MB 就轮转一份 .1
        rotate_log(path, CRASH_LOG_MAX)
        with io.open(path, "a", encoding="utf-8") as fh:
            fh.write("\n==== %s ====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            if thread_name:
                fh.write("thread: %s\n" % thread_name)
            traceback.print_exception(exc_type, exc, tb, file=fh)
        return path
    except Exception:
        return ""


def _install_crash_log(root):
    """未捕获异常写 logs/error.log，并弹窗提示日志位置。"""
    logs = log_dir()
    try:
        os.makedirs(logs, exist_ok=True)
    except Exception:
        pass

    def _write(exc_type, exc, tb, thread_name=""):
        return _crash_log_write(logs, exc_type, exc, tb, thread_name)

    def _hook(exc_type, exc, tb):
        path = _write(exc_type, exc, tb)
        try:
            if path:
                message_box(APP_NAME, "程序出错了，日志已存到：\n%s" % path)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _hook

    def _tk_hook(exc, val, tb):
        path = _write(type(val), val, tb)
        try:
            if path:
                message_box(APP_NAME, "界面出错了，日志已存到：\n%s" % path)
        except Exception:
            pass

    root.report_callback_exception = _tk_hook

    # 后台线程的未捕获异常：默认只打到 stderr，打包成 --windowed 后等于看不见，
    # 表现是「转写一直转圈 / 录屏没反应」。这里落盘并提示，同一种错误只弹一次。
    seen = set()

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        tname = getattr(getattr(args, "thread", None), "name", "")
        if tname == "MainThread":
            return          # 主线程由 sys.excepthook 管
        path = _write(args.exc_type, args.exc_value, args.exc_traceback, tname)
        key = (args.exc_type.__name__, tname)
        first = key not in seen
        seen.add(key)
        if not first or not path:
            return
        try:
            message_box(APP_NAME, "后台任务出错了（%s），日志已存到：\n%s"
                        % (tname or "worker", path))
        except Exception:
            pass

    threading.excepthook = _thread_hook


def _cli_print(text):
    """打一行到 stdout：编码打不出中文就降级替换，打包成窗口程序时 stdout 为空也不报错。

    PyInstaller 的 --windowed 程序在双击运行时 `sys.stdout is None`，
    此时 print 会抛 AttributeError；`--version`/`--self-check`/`--diag`
    这些命令行开关正是给脚本和排查用的，不能因为「没有控制台」而以异常结束。
    """
    text = str(text)
    if sys.stdout is None:
        return
    try:
        print(text)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        try:
            print(text.encode(enc, "replace").decode(enc, "replace"))
        except Exception:
            pass
    except Exception:
        pass


CLI_EXIT = {"code": 0}      # 脚本类命令行动作（--shot-once / --smoke-*）的最严重退出码


def _cli_say(text, code=0):
    """命令行动作的结果行：打到 stdout，并记住最严重的退出码。

    这些动作是给脚本/CI 用的：以前失败也只 `print` 一句就 `root.destroy()`，
    进程仍然以 0 退出——调用方分不清「拍到了」和「没拍到」。
    """
    global CLI_EXIT
    text = str(text)
    if code:
        CLI_EXIT["code"] = max(CLI_EXIT["code"], int(code))
    _cli_print(text)


def _cli_print_err(text):
    """往 stderr 打一行：不污染 `--count` 这类只读 stdout 的脚本输出。"""
    text = str(text)
    stream = sys.stderr
    if stream is None:
        return
    try:
        stream.write(text + "\n")
    except Exception:
        pass


# 命令行走法：两个独立 CLI（批量插图.py / 语录体检.py）早就有 --help，
# 主程序以前只能去 README 里翻。这里保持一份人读的清单，--help 原样打印。
CLI_HELP = (
    "用法：LQA Studio [开关]",
    "",
    "不带开关直接启动界面。",
    "",
    "  --version, -V            打印版本后退出",
    "  --help, -h               打印这份用法后退出",
    "  --lite                   本次以极速版运行，不写进设置",
    "  --shot-once              截一张全屏图后退出，并打印文件路径",
    "  --smoke-shot             冒烟：存一张截图，打印 SMOKE_SHOT_OK",
    "  --smoke-win-shot         冒烟：按窗口截一张，打印窗口标题与尺寸",
    "  --smoke-video            冒烟：录约 4 秒，打印 SMOKE_VIDEO_OK",
    "  --self-check [--json]    环境自检；--json 机器可读，缺依赖退出码 2",
    "  --diag [目标.zip]        不开界面生成诊断包（目录不可写时落到临时目录）",
    "  --lang-search [关键词]   查语言包：--col --idx-prefix --limit --count --only-empty --json --db",
    "  --prune-history 天数     清理早于 N 天的索引：--dry-run --kind shot|audio|screen|video --missing",
)


GUI_LAUNCH_FLAGS = ("--lite", "--shot-once", "--smoke-shot", "--smoke-win-shot",
                    "--smoke-video")


def gui_unknown_flags(argv, known=GUI_LAUNCH_FLAGS):
    """开界面这条路上不认识的参数，比如把 `--lang-search` 写成 `--lang-seach`。

    不拦着开窗（用户多半是双击快捷方式、或者脚本里多带了一个开关），
    但也不能当没发生：静默进界面，脚本会以为查询跑过了。回到界面上给一句提示。
    """
    return [raw for raw in argv[1:] if raw.startswith("-") and raw not in known]


FEISHU_HINTS = (
    # (匹配用的关键字, 文案键)：lark-cli 的错误原文是一长串 JSON/英文，
    # 直接甩给用户等于没说；按最常见的几类翻成「该去改什么」
    (("is not recognized", "command not found", "no such file or directory",
      "不是内部或外部命令"), "msg_push_hint_cli"),
    (("99991663", "99991661", "invalid access token", "token expired", "unauthorized"),
     "msg_push_hint_auth"),
    (("forbidden", "permission", "no_permission", "99991672"), "msg_push_hint_perm"),
    (("not found", "not_found", "404", "wrong sheet", "no such sheet", "sheet not exist"),
     "msg_push_hint_sheet"),
    (("out of range", "exceeds", "range", "invalid range"), "msg_push_hint_range"),
    (("too large", "file size", "exceed", "size limit"), "msg_push_hint_size"),
)


def feishu_error_hint(text):
    """把 lark-cli 的报错原文归到一条「该改什么」的提示上；认不出返回空串。"""
    low = str(text or "").lower()
    for needles, key in FEISHU_HINTS:
        if any(needle in low for needle in needles):
            return key
    return ""


def cli_unknown_flags(argv, values=(), switches=()):
    """挑出这个模式下不认识的 `--xxx` 参数。

    命令行是给脚本用的：写错的开关不能静默忽略，否则脚本退出码 0、结果却不是
    它以为的那份（`--lang-search --only-empty` 曾经就这样把「有没有漏翻」判反）。
    `values` 是后面要跟一个值的开关，`switches` 是独立的开关。
    """
    known = set(values) | set(switches)
    unknown, expect_value = [], False
    for raw in argv:
        if expect_value:
            expect_value = False
            if not raw.startswith("--"):
                continue
        if raw in values:
            expect_value = True
            continue
        if raw in switches:
            continue
        if raw.startswith("--"):
            unknown.append(raw)
    return unknown


def main():
    # 支持问答/脚本用的小开关：不进界面、不抢单实例锁
    if "--version" in sys.argv or "-V" in sys.argv:
        # 走 _cli_print：打包成窗口程序时 sys.stdout 是 None，print 会抛异常
        _cli_print("%s v%s" % (APP_NAME, APP_VER))
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        # 先于读设置与单实例锁：问用法不该改任何东西，也不该被「已在运行」拦住
        _cli_print(chr(10).join(CLI_HELP))
        return
    # 先按设置把主题定下来，再建窗口和 ttk 样式；顺序反了浅色主题就不完整
    preview_prune = "--prune-history" in sys.argv and "--dry-run" in sys.argv
    _st = load_settings(persist_repairs=False) if preview_prune else load_settings()
    if "--self-check" in sys.argv or "--print-check" in sys.argv:
        # 无界面自检：同事机器上「把这几行发我」比截图快
        if "--json" in sys.argv:
            # 机器可读版：脚本/CI 判断「缺哪一项」，不要靠解析中文行
            items = self_check_items(_st)
            payload = {
                # 结构版本：将来给 items 加字段/改语义时递增，消费方据此判断兼容
                "schema_version": SELF_CHECK_SCHEMA,
                "app": APP_NAME,
                "version": APP_VER,
                "platform": sys.platform,
                "items": [dict(key=it["key"].strip(), value=it["value"],
                               level=it["level"]) for it in items],
                "missing": [it["key"].strip() for it in items if it["level"] == "missing"],
                "warnings": [it["key"].strip() for it in items if it["level"] == "warn"],
            }
            _cli_print(json.dumps(payload, ensure_ascii=False, indent=2))
            # 供自动化使用：缺必需组件时非零退出；纯人读的 --self-check 仍是 0
            raise SystemExit(2 if payload["missing"] else 0)
        _cli_print(chr(10).join(self_check_report(_st)))
        return
    if "--lang-search" in sys.argv:
        # 无界面查语言包：脚本要确认某句台词在不在、idx 是多少，不必开窗口
        pos = sys.argv.index("--lang-search")
        q = sys.argv[pos + 1] if len(sys.argv) > pos + 1 else ""
        if q.startswith("--"):
            # 紧跟的是下一个开关而不是关键词（`--lang-search --only-empty`）：
            # 以前把开关名当关键词查，退出码 0、命中 0 条，脚本以为「没有漏翻」
            q = ""
        only_empty = "--only-empty" in sys.argv
        if not q.strip() and not only_empty:
            _cli_print("用法：--lang-search <关键词> [--col all|key|zh|en] "
                       "[--idx-prefix 19551501] [--limit N] [--count] [--only-empty] "
                       "[--json] [--db 语言包.sqlite]（配 --only-empty 时关键词可省）")
            raise SystemExit(2)
        unknown = cli_unknown_flags(sys.argv[1:], values=("--lang-search", "--col", "--db",
                                                          "--idx-prefix", "--limit"),
                                    switches=("--count", "--only-empty", "--json"))
        if unknown:
            _cli_print_err("不认识的参数：%s（--lang-search 支持 --col / --idx-prefix / "
                           "--limit / --count / --only-empty / --json / --db）" % unknown[0])
            raise SystemExit(2)
        explicit_db = "--db" in sys.argv
        if explicit_db:
            db_pos = sys.argv.index("--db") + 1
            db = sys.argv[db_pos] if db_pos < len(sys.argv) else ""
            if not db.strip() or db.startswith("--"):
                _cli_print_err("--db 需要一个语言包数据库文件路径")
                raise SystemExit(2)
        else:
            db = _st.get("langpack_db") or ""
        col = "all"
        if "--col" in sys.argv:
            col_pos = sys.argv.index("--col") + 1
            col = sys.argv[col_pos].strip().lower() if col_pos < len(sys.argv) else ""
        if col not in ("all", "key", "zh", "en"):
            _cli_print_err("--col 需要指定 all / key / zh / en")
            raise SystemExit(2)
        prefix = ""
        if "--idx-prefix" in sys.argv:
            prefix_pos = sys.argv.index("--idx-prefix") + 1
            prefix = sys.argv[prefix_pos].strip() if prefix_pos < len(sys.argv) else ""
            if not prefix or prefix.startswith("--"):
                _cli_print_err("--idx-prefix 需要一个非空的语段编号前缀")
                raise SystemExit(2)
        limit = 200
        if "--limit" in sys.argv:
            limit_pos = sys.argv.index("--limit") + 1
            try:
                limit = int(sys.argv[limit_pos])
            except (IndexError, ValueError):
                limit = 0
            max_limit = (1 << 63) - 1
            if not 1 <= limit <= max_limit:
                _cli_print_err("--limit 需要一个正整数（最大 %d）" % max_limit)
                raise SystemExit(2)
        if not os.path.isfile(db):
            if explicit_db:
                _cli_print_err("--db 指定的语言包数据库不是文件：%s" % db)
            else:
                _cli_print_err("找不到语言包数据库：请用 --db 指定（或先在设置里选好）")
            raise SystemExit(2)
        if not explicit_db:
            # 没显式给 --db 时说明实际用的是哪个库：多项目多语言包时防止查错库
            _cli_print_err("语言包：%s" % db)
        # 和界面上那个「只看缺译」同一个条件：只留有 idx/key/zh 但 en 还没填的条目；
        # 配 --only-empty 时关键词可为空（列出全部缺译条目）
        words = [w for w in q.split() if w]
        as_json = "--json" in sys.argv
        if "--count" in sys.argv:
            # 只要个数：脚本核对「这批术语在不在库里」时不必打印整页
            try:
                count = langpack_count(db, words, col, prefix, only_empty)
            except Exception as e:
                _cli_print_err("查询失败：%s" % e)
                raise SystemExit(1)
            _cli_print(json.dumps({"count": count}) if as_json else str(count))
            raise SystemExit(0)
        try:
            rows = langpack_page(db, words, col, 0, limit, prefix, only_empty)
        except Exception as e:
            _cli_print_err("查询失败：%s" % e)
            raise SystemExit(1)
        if as_json and sys.stdout is not None:
            # 带引号/换行的正文用 TSV 传很容易解析错（README 里得专门叮嘱），给一档 JSON
            _cli_print(json.dumps(
                [{"idx": i, "key": k, "zh": zh, "en": en} for i, k, zh, en in rows],
                ensure_ascii=False))
        elif rows and sys.stdout is not None:
            import csv

            stream = sys.stdout
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(newline="", errors="replace")
            csv.writer(stream, dialect="excel-tab").writerows(rows)
        if not rows:
            if q:
                detail = "关键词 %s%s" % (q, "，只看缺译" if only_empty else "")
            else:
                detail = "只看缺译"
            _cli_print_err("没有匹配的条目（%s）" % detail)
        raise SystemExit(0)
    if "--prune-history" in sys.argv:
        # 无界面清理旧索引：长期用下来老记录会拖慢搜索/统计，脚本也能定期跑
        pos = sys.argv.index("--prune-history")
        want = ""
        if len(sys.argv) > pos + 1 and not sys.argv[pos + 1].startswith("-"):
            want = sys.argv[pos + 1]
        try:
            days = int(want)
            if days < 0:
                raise ValueError
        except Exception:
            _cli_print("用法：--prune-history <保留天数> [--dry-run]（只删索引，不动文件）")
            raise SystemExit(2)
        dry = preview_prune
        kind = ""
        if "--kind" in sys.argv:
            kpos = sys.argv.index("--kind")
            raw_kind = sys.argv[kpos + 1] if len(sys.argv) > kpos + 1 else ""
            kind = prune_kind_value(raw_kind)
            if not kind:
                _cli_print("--kind 只能是 shot / audio / screen / video")
                raise SystemExit(2)
        with_missing = "--missing" in sys.argv
        try:
            size_before = os.path.getsize(history.DB_PATH)
        except Exception:
            size_before = 0
        try:
            n = history.prune(days, dry_run=dry, kind=kind or None, missing=with_missing)
        except history.PruneBackupError as error:
            set_lang(_st.get("ui_lang", "zh"))
            _cli_print_err(t("msg_prune_backup_failed") % error)
            raise SystemExit(1)
        except history.PrunePreviewError as error:
            set_lang(_st.get("ui_lang", "zh"))
            _cli_print_err(t("msg_prune_preview_failed") % error)
            raise SystemExit(1)
        except history.PruneApplyError as error:
            set_lang(_st.get("ui_lang", "zh"))
            _cli_print_err(t("msg_prune_apply_failed") % error)
            raise SystemExit(1)
        try:
            size_after = os.path.getsize(history.DB_PATH)
        except Exception:
            size_after = 0
        scope = ("「%s」类" % kind) if kind else ""
        if with_missing:
            # 失效记录不看日期（文件都没了），措辞上不能只说「早于 N 天」
            body = "%d 条%s索引记录（早于 %d 天的，加上指向已删文件的）" % (n, scope, days)
        else:
            body = "%d 条%s早于 %d 天前的索引记录" % (n, scope, days)
        if dry:
            _cli_print("将删除 %s（未删除任何记录；去掉 --dry-run 才真删）" % body)
        else:
            _cli_print("已删除 %s（只删索引，文件都在原处）" % body)
            if size_before and size_after:
                # 删完立刻给个体积对比：用户能确认「确实腾出了空间」，而不是只看到一句话
                _cli_print("历史库：%s → %s（%s）" % (
                    human_size(size_before), human_size(size_after),
                    os.path.abspath(history.DB_PATH)))
            bak = getattr(history, "LAST_PRUNE_BACKUP", "")
            if bak:
                _cli_print("删前已整库备份：%s（要恢复就把它复制回 history.db）" % bak)
        raise SystemExit(0)
    if "--diag" in sys.argv:
        # 无界面诊断包：界面起不来（缺依赖、崩溃）时也要能生成一份发过来
        pos = sys.argv.index("--diag")
        target = ""
        if len(sys.argv) > pos + 1 and not sys.argv[pos + 1].startswith("-"):
            target = sys.argv[pos + 1]
        if not target:
            target = os.path.join(tempfile.gettempdir(),
                                  "LQA-diagnostics_%s.zip" % time.strftime("%Y%m%d_%H%M%S"))
        else:
            # 指定的目录可能不可写（只读盘、不存在的盘符、权限受限的共享盘）：
            # 诊断包本来就是「求助用」的，宁可落到临时目录也别直接失败
            folder = os.path.dirname(os.path.abspath(target)) or "."
            if not can_write_dir(folder):
                alt = os.path.join(tempfile.gettempdir(), os.path.basename(target))
                _cli_print("目标目录不可写（%s），改写到：%s" % (folder, alt))
                target = alt
        try:
            build_diagnostics(_st, target, lite=(_st.get("mode") == "lite"))
        except Exception as e:
            _cli_print("diagnostics failed: %s" % e)
            raise SystemExit(1)
        _cli_print(target)
        raise SystemExit(0)
    # `--lite` 通过构造参数传入，不改 _st：设置里的 mode 保持原样
    force_lite = "--lite" in sys.argv
    set_lang(_st.get("ui_lang", "zh"))
    if not claim_single_instance("LQAStudio"):
        # 两个实例会抢热键、互相覆盖 settings.json，直接提醒并退出
        if not activate_window(APP_NAME) and "--shot-once" not in sys.argv:
            # 脚本/自动化带的叫不要在无人盯的模态框上卡住
            message_box(APP_NAME, t("msg_already_running"))
        return
    # 自更新留下的整包/解压目录：正常路径会自己删，失败路径不会，攒着白占几百 MB
    try:
        clean_update_leftovers(HERE)
    except Exception:
        pass
    _theme = _st.get("theme", "dark")
    T.apply(_theme)
    root = tk.Tk()
    try:
        _icon = make_icon()
        root.iconphoto(True, _icon)
        root._icon = _icon
    except Exception:
        pass
    try:
        apply_ui_scale(root, _st.get("ui_scale", "auto"))
    except Exception:
        pass
    apply_ttk_style(root)
    _install_crash_log(root)
    app = Studio(root, force_lite=force_lite)
    unknown_gui = gui_unknown_flags(sys.argv)
    if unknown_gui:
        # 参数写错（--lang-seach）：窗口照开，但要说清楚这个参数没人认，别让脚本以为跑过了
        app.toast.show(t("msg_unknown_arg") % unknown_gui[0], "warn")
    dark_titlebar(root, dark=(_theme != "light"))

    def on_close():
        try:
            app._cancel_txt_timing()
            app._cancel_txt_autosave()
            if not app._save_transcript_before_discard():
                return
        except Exception:
            pass
        try:
            if app.video:
                app.stop_video()
        except Exception:
            pass
        try:
            if app.cap and app.cap.capturing:
                app.cap.stop()
        except Exception:
            pass
        try:
            # 存设计像素：下次换缩放档位时再乘回去，不会反复放大
            _S = max(T.scale, 0.01)
            app.st["win_w"] = int(root.winfo_width() / _S)
            app.st["win_h"] = int(root.winfo_height() / _S)
            app.st["win_x"] = root.winfo_x()
            app.st["win_y"] = root.winfo_y()
            app.st["last_page"] = app.cur
            save_settings(app.st)
        except Exception:
            pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    if "--shot-once" in sys.argv:
        root.after(700, app.shot_full)
    if "--smoke-shot" in sys.argv:
        def _smoke():
            try:
                app._save_shot(grab_all(), "_smoke")
                _cli_say("SMOKE_SHOT_OK")
            except Exception as e:
                _cli_say("SMOKE_SHOT_FAIL: %s" % e, 1)
            finally:
                root.destroy()
        root.after(800, _smoke)
    if "--smoke-win-shot" in sys.argv:
        def _smoke_win():
            try:
                wins = enum_windows()
                if not wins:
                    _cli_say("SMOKE_WIN_NO_WINDOWS", 1)
                    root.destroy()
                    return
                title, (x, y, w, h) = wins[0]
                from PIL import ImageGrab
                img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
                app._save_shot(img, "_win", window_title=title)
                _cli_say("SMOKE_WIN_OK: %s %s" % (title, img.size))
            except Exception as e:
                _cli_say("SMOKE_WIN_FAIL: %s" % e, 1)
            finally:
                root.destroy()
        root.after(800, _smoke_win)
    if "--smoke-video" in sys.argv:
        def _smoke_video():
            try:
                app.start_video()

                def _stop():
                    try:
                        app.stop_video()
                        if os.path.exists(app.video_path):
                            _cli_say("SMOKE_VIDEO_OK: %s %s" % (
                                app.video_path, os.path.getsize(app.video_path)))
                        else:
                            _cli_say("SMOKE_VIDEO_NO_FILE", 1)
                    except Exception as e:
                        _cli_say("SMOKE_VIDEO_STOP_FAIL: %s" % e, 1)
                    finally:
                        root.destroy()
                root.after(4000, _stop)
            except Exception as e:
                _cli_say("SMOKE_VIDEO_FAIL: %s" % e, 1)
                root.destroy()
        root.after(800, _smoke_video)
    root.mainloop()
    # 脚本类动作失败要以非零退出，别让调用方把「没拍到/没录到」当成成功
    if CLI_EXIT["code"]:
        raise SystemExit(CLI_EXIT["code"])


if __name__ == "__main__":
    main()
