# -*- coding: utf-8 -*-
"""LQA Studio 常量、设置与工具函数。"""
import codecs
import difflib
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing
from datetime import date, timedelta

import numpy as np

from osutil import (IS_WIN, open_path, reveal_in_folder, claim_single_instance, activate_window,
                    foreground_window_title, run_hidden, popen_hidden,
                    message_box, virtual_screen, enum_windows, enum_monitors,
                    grab_all, copy_image, copy_text, get_clipboard_text,
                    dark_titlebar, run_global_hotkeys, run_click_recorder, HOTKEY_BINDINGS,
                    publish_new_file)

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "LQA Studio"
APP_VER = "1.8.599"
LOGS_DIR = os.path.join(HERE, "logs")
SETTINGS_PATH = os.path.join(HERE, "settings.json")
SECRETS_PATH = os.path.join(HERE, "secrets.json")
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
FFMPEG = "ffmpeg"
SR = 48000
SR16 = 16000          # decode_16k 的采样率；别拿 SR 换算 16k 音频的时间
DECODE_TIMEOUT = 600  # 单个文件解码超时（秒）：损坏/超大文件不能无限挂着
TK_SCALING_BASE = 1.2  # 本工具在 96 DPI 下的字体基准
OCR_DEFAULT_LANG = "eng+chi_sim"


def _load_secrets():
    """读本地敏感配置（飞书 token / 语言包路径等，不进 git）。"""
    try:
        with io.open(SECRETS_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def default_settings():
    secrets = _load_secrets()
    return {
        "model": "medium",
        "lang": "en",
        "out_root": os.path.join(HERE, "captures"),
        "video_w": 2560,
        "video_h": 1440,
        "video_res": "",
        "fps": 30,
        "keep_raw_video": False,
        "video_audio": True,
        "langpack_db": secrets.get("langpack_db", ""),
        "feishu_token": secrets.get("feishu_token", ""),
        "feishu_sheet": secrets.get("feishu_sheet", ""),
        "feishu_col": secrets.get("feishu_col", "I"),
        "beam_size": 5,
        "trans_window": 20,          # 分块转写每块目标秒数：越小「停止」响应越快
        "vad_filter": True,
        "win_w": 1000,
        "win_x": None,
        "win_y": None,
        "win_h": 680,
        "last_page": "shot",
        "last_media_dir": "",        # 转写/选文件对话框上次所在的目录
        "ui_lang": "zh",
        "theme": "dark",
        "ui_scale": "auto",
        "video_quality": "medium",
        # 下面这些原来没声明，sanitize 只按 defaults 建表，于是保存了也会在
        # 下次启动时被丢掉（自动 OCR、监听目录、语料前缀、LLM 判读…都中招）
        "auto_ocr": False,
        "ocr_lang": OCR_DEFAULT_LANG,
        "shot_copy_after": True,
        "shot_format": "png",
        "shot_watermark": True,
        "shot_module": "",
        "shot_delay": "3",           # 延时截图秒数（截图抓取面板里选的那一档）
        "audio_device": "",          # 上次选的录音端点名；空 = 自动
        "lang_only_empty": False,    # 语言包页「只看缺译」开关
        "lang_col": "all",           # 语言包页「命中列」筛选（all/key/zh/en）
        "diarize": False,
        "hf_token": secrets.get("hf_token", ""),
        "llm_judge": False,
        "llm_model": "qwen3.5:4b",
        "llm_backend": "ollama",
        "llm_endpoint": "http://localhost:11434",
        "llm_api_key": "",
        "seg_sens": "mid",
        "watch_enabled": False,
        "watch_dir": "",
        "txt_out_dir": "",
        "autosave_transcript": True,
        "q_prefix": "",
        "click_highlight": False,
        "click_hl_duration": "0.5",
        "click_hl_color": "red",
        "video_open_dir": False,
        "video_copy_path": False,
        "lang_search_history": [],
        "custom_res": "",
        "custom_res_list": [],
    }


LAST_REPAIRS = []          # 上次读取时被纠正的字段名，界面据此提示一次
LAST_LOAD_ERROR = ""       # 上次读取设置失败的原因（文件坏了/类型不对），界面提示一次
LAST_LOAD_RESTORED = ""    # 设置读不出来时，从哪份 settings.json.bak-* 恢复的
LAST_LOAD_KEPT = ""        # 读不出来的那份原文件另存到哪（settings.json.bad-*）
SETTINGS_BACKUP_KEEP = 3   # 只留最近几份备份；坏文件也留，但备份本身别把盘塞满

_TRUE = {"1", "true", "yes", "on", "y"}
_FALSE = {"0", "false", "no", "off", "n"}


def _as_bool(v, dv):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
    return dv


def _as_int(v, dv, lo, hi):
    try:
        n = int(str(v).strip())
    except Exception:
        return dv
    return max(lo, min(hi, n))


def _as_str(v, dv, allowed=None):
    if not isinstance(v, str):
        return dv
    v = v.strip()
    if not v:
        return dv
    if allowed is not None and v not in allowed:
        return dv
    return v


def sanitize_settings(raw):
    """把读到的设置纠正成合法值。返回 (clean, fixed_keys)。

    settings.json 是给人看的、也能从「关于页 → 打开设置文件」直接改；
    改错（`"out_root": 42`、`"fps": "abc"`）不该让程序起不来。
    """
    defaults = default_settings()
    clean, fixed = {}, []
    for key, dv in defaults.items():
        v = raw.get(key, dv) if isinstance(raw, dict) else dv
        if key in ("win_x", "win_y"):
            # 默认值是 None（表示「上次没记录位置」），不能走字符串分支否则会丢
            clean[key] = None if v is None else _as_int(v, 0, -20000, 20000)
            continue
        if isinstance(dv, bool):
            out = _as_bool(v, dv)
        elif isinstance(dv, int):
            if key == "fps":
                out = _as_int(v, dv, 1, 120)
            elif key == "beam_size":
                out = _as_int(v, dv, 1, 20)
            elif key in ("video_w", "video_h"):
                out = _as_int(v, dv, 320, 7680)
            elif key in ("win_w", "win_h"):
                out = _as_int(v, dv, 600, 8000)
            elif key in ("win_x", "win_y"):
                if v is None:
                    out = None
                else:
                    out = _as_int(v, 0, -20000, 20000)
            else:
                out = _as_int(v, dv, 0, 1 << 20)
        elif isinstance(dv, list):
            if isinstance(v, list):
                out = [str(x) for x in v][:20]
            else:
                out = list(dv)
        else:
            allowed = None
            if key == "theme":
                allowed = ("dark", "light")
            elif key == "lang":
                allowed = ("en", "zh", "auto")
            elif key == "ui_lang":
                allowed = ("zh", "en", "ja", "ko")
            elif key == "video_quality":
                allowed = ("high", "medium", "low")
            elif key == "ui_scale":
                allowed = ("auto", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5", "0.9")
            elif key == "shot_format":
                allowed = ("png", "jpg")
            elif key == "llm_backend":
                allowed = ("ollama", "openai")
            elif key == "seg_sens":
                allowed = ("high", "mid", "low")
            elif key == "click_hl_color":
                allowed = ("red", "yellow", "green")
            out = _as_str(v, dv, allowed)
        clean[key] = out
        if out != v:
            fixed.append(key)
    # 未知键（比如以后新增、或用户自己加的）不能被丢掉
    if isinstance(raw, dict):
        for key, v in raw.items():
            if key not in clean:
                clean[key] = v
    return clean, fixed


def _settings_copies(suffix):
    """同目录下 `settings.json.<suffix>-*` 的副本，按名字（即时间戳）从旧到新。"""
    folder = os.path.dirname(os.path.abspath(SETTINGS_PATH))
    prefix = os.path.basename(SETTINGS_PATH) + "." + suffix + "-"
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return [os.path.join(folder, name) for name in sorted(n for n in names if n.startswith(prefix))]


def _prune_settings_copies(suffix, keep=None):
    keep = SETTINGS_BACKUP_KEEP if keep is None else keep
    copies = _settings_copies(suffix)
    doomed = copies[:-keep] if keep > 0 else copies
    for path in doomed:
        try:
            os.remove(path)
        except OSError:
            pass


def _write_settings_copy(suffix, data):
    """把一份设置内容另存成 `settings.json.<suffix>-时间戳`，返回路径（失败给空串）。"""
    if not data:
        return ""
    # 内容与最新一份一样就不再存：关窗存设置时内容常没变，备份不该一真堆
    existing = _settings_copies(suffix)
    if existing:
        try:
            with io.open(existing[-1], "rb") as fh:
                if fh.read() == data:
                    return existing[-1]
        except Exception:
            pass
    base = "%s.%s-%s" % (SETTINGS_PATH, suffix, time.strftime("%Y%m%d_%H%M%S"))
    path, n = base, 1
    while os.path.exists(path):      # 同一秒里存两次别互相覆盖
        n += 1
        path = "%s-%d" % (base, n)
    try:
        with io.open(path, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
    except Exception:
        return ""
    _prune_settings_copies(suffix)
    return path


def settings_copies(suffix, newest_first=True):
    """列出 `settings.json.<suffix>-*` 副本：[(路径, 修改时间)]。

    设置页据此显示「有几份备份、最近一份是什么时候」，坏文件也一样列出来
    （bad-* 是读不出来时保留的原文件，供人工比对，不是可恢复的备份）。
    """
    found = []
    for path in _settings_copies(suffix):
        try:
            found.append((path, os.path.getmtime(path)))
        except OSError:
            continue
    return list(reversed(found)) if newest_first else found


def settings_backups():
    return settings_copies("bak")


def settings_broken():
    return settings_copies("bad")


LANGPACK_MIN_ROWS = 100   # 少于这么多条几乎肯定是选错了库（真实语言包几万条）


_LANGPACK_COUNT_CACHE = {}


def _langpack_counts(db):
    """数一遍 lp 表，带缓存（按「路径 + mtime + 大小」）。

    只缓存「数库得到」的结果（条目数 / 读取错误）：临时目录、文件在不在这些
    跟环境有关的结论每次都要现算——把整份结果一起缓存，改环境后就会读到旧判断。
    """
    key = None
    try:
        info = os.stat(db)
        key = (os.path.normcase(os.path.abspath(db)), info.st_mtime_ns, info.st_size)
    except OSError:
        key = (os.path.normcase(os.path.abspath(db)), None, None)
    hit = _LANGPACK_COUNT_CACHE.get(key)
    if hit is not None:
        return hit
    try:
        # 只读打开：自检/界面探一下不能把「不存在的库」创建出来
        with closing(open_existing_sqlite(db)) as con:
            rows = int(con.execute("select count(*) from lp").fetchone()[0])
        out = (rows, "")
    except Exception as error:
        out = (0, str(error) or error.__class__.__name__)
    if len(_LANGPACK_COUNT_CACHE) > 8:
        _LANGPACK_COUNT_CACHE.clear()
    _LANGPACK_COUNT_CACHE[key] = out
    return out


def langpack_summary(db, *, cache=True):
    """语言包库体检：{rows, error, temp, small, looks_wrong}。

    「选错库」在界面上只是「搜不到台词」，而设置页看起来一切正常；这里给出
    条目数、是否躺在临时目录（重启就没）、是否少得不像真库，供界面和自检提示。

    条目数按文件缓存（设置页重建界面会反复调用）；`cache=False` 用于确实要重新数的场合。
    """
    out = {"rows": 0, "error": "", "temp": False, "small": False,
           "missing": False, "looks_wrong": False}
    if not db:
        return out
    # 「文件不在了」和「读不出来」要分开：前者用户去设置里重选就好，
    # 后者才可能是权限/损坏。三处提示（启动警告、设置页、搜索失败）口径一致
    out["missing"] = not os.path.exists(db)
    try:
        folder = os.path.normcase(os.path.abspath(os.path.dirname(db)))
        temp_root = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
        out["temp"] = folder == temp_root or folder.startswith(temp_root + os.sep)
    except Exception:
        pass
    if cache:
        rows, error = _langpack_counts(db)
    else:
        _LANGPACK_COUNT_CACHE.clear()
        rows, error = _langpack_counts(db)
    out["rows"], out["error"] = rows, error
    if error:
        out["small"] = False
    else:
        out["small"] = rows < LANGPACK_MIN_ROWS
    out["looks_wrong"] = bool(out["error"] or out["small"] or out["temp"]
                              or out["missing"])
    return out


def read_settings_copy(path):
    """读一份设置副本成字典；读不出来或不是对象时返回 None。"""
    try:
        with io.open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def load_settings(*, persist_repairs=True):
    """读设置。文件坏了不许静默当默认值用——原文件要留、要提示、能恢复。

    以前 json.load 失败就 `raw = {}`：界面上一切正常，实际全是默认值；下一次
    保存（关窗就会存）直接把坏文件覆盖掉，输出目录、语言包位置、凭证全没了。
    现在读不出来时：① 原文件另存一份 `settings.json.bad-*`；② 试最近一份
    `settings.json.bak-*` 恢复；③ 把原因记进 LAST_LOAD_ERROR 供界面提示一次。
    恢复成功才回写；一份备份都没有就保持默认值、不写盘，坏文件原样留着。
    """
    global LAST_LOAD_ERROR, LAST_LOAD_RESTORED, LAST_LOAD_KEPT
    defaults = default_settings()
    LAST_LOAD_ERROR = LAST_LOAD_RESTORED = LAST_LOAD_KEPT = ""
    raw = {}
    bad = ""
    try:
        with io.open(SETTINGS_PATH, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        text = None
    except OSError as exc:
        text, bad = None, "%s: %s" % (type(exc).__name__, exc)
    if text is not None and not bad:
        try:
            raw = json.loads(text)
        except ValueError as exc:
            bad = "%s: %s" % (type(exc).__name__, exc)
        else:
            if not isinstance(raw, dict):
                bad = "%s 里不是一份设置对象（%s）" % (os.path.basename(SETTINGS_PATH),
                                                 type(raw).__name__)
                raw = {}
    if bad:
        LAST_LOAD_ERROR = bad
        try:
            with io.open(SETTINGS_PATH, "rb") as fh:
                LAST_LOAD_KEPT = _write_settings_copy("bad", fh.read())
        except Exception:
            LAST_LOAD_KEPT = ""
        for path in reversed(_settings_copies("bak")):
            try:
                with io.open(path, encoding="utf-8") as fh:
                    candidate = json.load(fh)
            except Exception:
                continue
            if isinstance(candidate, dict):
                raw = candidate
                LAST_LOAD_RESTORED = path
                break
    s = dict(defaults)
    if isinstance(raw, dict):
        clean, fixed = sanitize_settings(raw)
        s.update(clean)
        del LAST_REPAIRS[:]
        LAST_REPAIRS.extend(fixed)
        # 自愈：坏字段已经改回合法值，别每次启动都纠一遍；
        # 从备份恢复出来的也要落盘，否则下次启动又要先坏一遍
        if persist_repairs and (fixed or LAST_LOAD_RESTORED):
            save_settings(s)
    return s


def save_settings(s):
    """写设置文件。返回是否写成——写失败（磁盘满、文件被占用）不能假装成功。

    在同目录独占一个临时文件，写完再原子替换。重叠的保存不会共享临时文件，
    最后成功替换的那份完整设置生效。替换成功后才把被替换掉的旧内容留一份
    `settings.json.bak-时间戳`：写失败不该多出文件，而设置读坏时正是靠它恢复。
    """
    try:
        body = json.dumps(s, ensure_ascii=False, indent=2)
    except Exception:
        return False
    data = body.encode("utf-8")
    try:
        with io.open(SETTINGS_PATH, "rb") as fh:
            previous = fh.read()
    except Exception:
        previous = b""
    tmp = None
    try:
        # 二进制写：文本模式在 Windows 会把 \n 换成 \r\n，下面「旧内容 == 新内容」
        # 就永远不相等，每存一次都白留一份备份
        with tempfile.NamedTemporaryFile(
                mode="wb", dir=os.path.dirname(os.path.abspath(SETTINGS_PATH)),
                prefix=".lqa-settings-", suffix=".tmp", delete=False) as fh:
            tmp = fh.name
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
        os.replace(tmp, SETTINGS_PATH)
    except Exception:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False
    if previous and previous != data and _is_settings_object(previous):
        _write_settings_copy("bak", previous)
    return True


def _is_settings_object(raw):
    """这份字节能不能当成一份可用的旧设置？（坏文件不配当「好副本」）"""
    try:
        return isinstance(json.loads(raw.decode("utf-8")), dict)
    except Exception:
        return False


def decode_16k(path, cancel=None):
    """解码成 16k 单声道 float32。传 cancel（Event）时可在解码中途真的停下。

    有 cancel 时使用临时文件，避免 stdout 管道写满。仅在解码成功后读取样本。
    """
    empty = np.empty(0, dtype="float32")
    if cancel is None:
        try:
            completed = run_hidden(
                [FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                capture_output=True, timeout=DECODE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return empty
        return np.frombuffer(completed.stdout, dtype="float32") if completed.returncode == 0 else empty
    if cancel.is_set():
        return empty
    fd, tmp = tempfile.mkstemp(suffix=".f32", prefix="lqa_dec_")
    os.close(fd)
    try:
        process = popen_hidden(
            [FFMPEG, "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", tmp],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + DECODE_TIMEOUT
        interrupted = False
        while process.poll() is None:
            if cancel.is_set() or time.monotonic() >= deadline:
                interrupted = True
                try:
                    process.kill()
                except OSError:
                    pass
                break
            time.sleep(0.1)
        try:
            exit_code = process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return empty
        if interrupted or cancel.is_set() or exit_code != 0:
            return empty
        return np.fromfile(tmp, dtype="float32")
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _ver_tuple(version):
    """版本号 → 可比较的元组；末尾的 0 去掉，位数不同也能正确比较。

    以前直接返回 `tuple(int(x) ...)`：`1.8` 得到 `(1, 8)`，`1.8.0` 得到 `(1, 8, 0)`，
    Python 元组比较认为 `(1, 8) < (1, 8, 0)`——同一个版本会被判成「有新版本」，
    用户每次检查更新都被提示一次其实并不存在的升级。
    """
    if not isinstance(version, str) or not re.fullmatch(
            r"[vV]?[0-9]+(?:\.[0-9]+)*", version):
        return None
    try:
        parts = [int(part) for part in version.lstrip("vV").split(".")]
    except ValueError:
        return None
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


DEFAULT_UPDATE_REPO = "Wilson-Guan/lqa-studio"


def check_update(current_ver, repo=None):
    """查 GitHub 最新 release。

    返回 {"ok", "latest", "url", "newer", "error"}。ok=False 表示**根本没查成**
    （网络不通、仓库不存在、没有 release），不能当成「已是最新」——这两件事
    对用户是完全不同的结论，以前都被揉成一个 None。
    """
    import json as _json
    import subprocess as _sp
    import urllib.request
    out = {"ok": False, "latest": "", "url": "", "newer": False, "error": ""}
    repo = (repo or DEFAULT_UPDATE_REPO or "").strip().strip("/")
    if not repo:
        out["error"] = "no repo"
        return out
    try:
        url = "https://api.github.com/repos/%s/releases/latest" % repo
        headers = {"User-Agent": "LQA-Studio"}
        try:
            token = _sp.run(["gh", "auth", "token"], capture_output=True,
                            text=True, timeout=5).stdout.strip()
            if token:
                headers["Authorization"] = "token " + token
        except Exception:
            pass
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as r:
            data = _json.loads(r.read().decode("utf-8"))
        latest = data.get("tag_name") if isinstance(data, dict) else None
        latest_version = _ver_tuple(latest)
        current_version = _ver_tuple(current_ver)
        if latest_version is None or current_version is None:
            out["error"] = "invalid_release_version"
            return out
        out.update(ok=True, latest=latest, url=data.get("html_url", ""),
                   newer=latest_version > current_version)
    except Exception as e:
        out["error"] = str(e) or e.__class__.__name__
    return out


def _gh_token():
    import subprocess as _sp
    try:
        return _sp.run(["gh", "auth", "token"], capture_output=True,
                       text=True, timeout=5).stdout.strip()
    except Exception:
        return ""


def pick_release_asset(assets, lite=False):
    """从 release 资产里挑该下哪一个 zip。

    一个 release 同时挂着 Pro 与 Lite 两个 zip（还有两个 Setup.exe）：原来取
    「第一个 .zip」等于按上传顺序赌，Pro 用户可能被静默换成 Lite（少了语言包
    判读、术语、LLM），而且装完才知道。这里按版本明确挑：
    Lite 找名字里带 lite 的，Pro 找不带 lite 的；缺本版 ZIP 时不更新。
    """
    zips = [a for a in (assets or [])
            if str(a.get("name", "")).lower().endswith(".zip")]
    if not zips:
        return None
    want_lite = bool(lite)

    def is_lite(asset):
        return "lite" in str(asset.get("name", "")).lower()

    for a in zips:
        if is_lite(a) == want_lite:
            return a
    return None


def download_release(tag, dest, repo=None, progress=None, lite=False):
    """校验下载后再替换 dest。失败时返回 (False, (原因代码, 诊断细节))。"""
    import json as _json
    import urllib.request
    from zipfile import BadZipFile, ZipFile

    repo = (repo or DEFAULT_UPDATE_REPO or "").strip().strip("/")
    token = _gh_token()
    staged = None
    try:
        api = "https://api.github.com/repos/%s/releases/tags/%s" % (repo, tag)
        h1 = {"User-Agent": "LQA-Studio"}
        if token:
            h1["Authorization"] = "token " + token
        req = urllib.request.Request(api, headers=h1)
        with urllib.request.urlopen(req, timeout=20) as r:
            data = _json.loads(r.read().decode("utf-8"))
        asset = pick_release_asset(data.get("assets", []), lite=lite)
        zip_url = asset.get("url") if asset else None
        if not zip_url:
            return False, ("no_asset", "")
        metadata_size = asset.get("size")
        if type(metadata_size) is not int or metadata_size <= 0:
            metadata_size = 0
        h2 = {"User-Agent": "LQA-Studio", "Accept": "application/octet-stream"}
        if token:
            h2["Authorization"] = "token " + token
        req = urllib.request.Request(zip_url, headers=h2)
        with urllib.request.urlopen(req, timeout=1200) as r:
            header_size = int(r.headers.get("Content-Length", 0) or 0)
            total = metadata_size or header_size
            done = 0
            with tempfile.NamedTemporaryFile(
                    mode="wb", dir=os.path.dirname(os.path.abspath(dest)),
                    prefix=".lqa-update-", suffix=".tmp", delete=False) as fh:
                staged = fh.name
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(done, total)
        for size in (metadata_size, header_size):
            if size and done != size:
                return False, ("incomplete", f"{done}/{size} bytes")
        try:
            with ZipFile(staged) as package:
                if not any(not entry.is_dir() for entry in package.infolist()):
                    return False, ("invalid_zip", "ZIP contains no files")
        except BadZipFile as error:
            return False, ("invalid_zip", str(error))
        os.replace(staged, dest)
        staged = None
        return True, dest
    except Exception as e:
        return False, ("failed", redact_secrets(str(e), (token,)))
    finally:
        if staged is not None:
            try:
                os.unlink(staged)
            except OSError:
                pass


def clean_update_leftovers(app_dir, tmp_age_hours=1):
    """清掉自更新留下的 `_update.zip` 与旧 `_update_tmp`，返回删掉的名字列表。

    `_update.zip` 是 100MB 级的整包：下载完用户点了「取消」、或替换脚本失败，
    它就永远躺在程序目录里。`_update_tmp`（解压出来的新版本）同样留着。
    目录只在足够旧时才清——刚更新完的那次启动，替换脚本可能还在用它。
    """
    removed = []
    try:
        zip_path = os.path.join(app_dir, "_update.zip")
        if os.path.isfile(zip_path):
            os.remove(zip_path)
            removed.append("_update.zip")
    except Exception:
        pass
    try:
        tmp = os.path.join(app_dir, "_update_tmp")
        if os.path.isdir(tmp):
            age = time.time() - os.path.getmtime(tmp)
            if age > tmp_age_hours * 3600:
                shutil.rmtree(tmp, ignore_errors=True)
                if not os.path.isdir(tmp):
                    removed.append("_update_tmp")
    except Exception:
        pass
    return removed


def _zip_members_are_safe(package, destination):
    """检查更新包成员路径及其目标是否唯一、无文件/目录冲突。"""
    root = os.path.normcase(os.path.abspath(destination))
    members = {}
    parents = set()
    for member in package.infolist():
        normalized = member.orig_filename.replace(chr(92), "/")
        parts = normalized.split("/")
        if (not normalized or "\x00" in normalized or normalized.startswith("/")
                or ".." in parts or re.match(r"^[A-Za-z]:", normalized)):
            return False
        if os.name == "nt" and any(re.search(r'[<>:"|?*]|[. ]$', part)
                                   for part in parts if part not in ("", ".")):
            return False
        candidate = os.path.normcase(os.path.abspath(os.path.join(root, *parts)))
        try:
            inside = os.path.commonpath((root, candidate)) == root
        except ValueError:
            inside = False
        if not inside:
            return False
        mode = (member.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            return False
        is_dir = member.is_dir()
        if (candidate == root or candidate in members
                or (not is_dir and candidate in parents)):
            return False
        parent = os.path.dirname(candidate)
        while parent != root and parent not in parents:
            if members.get(parent) is False:
                return False
            parents.add(parent)
            parent = os.path.dirname(parent)
        members[candidate] = is_dir
    return True


def apply_update(zip_path, app_dir, *, lite=False):
    """解压 zip，生成替换脚本（Windows update.bat / Mac update.sh）。返回 (True, 脚本路径) 或 (False, 错误)。"""
    import shutil as _shutil
    import zipfile as _zipfile
    try:
        tmp = os.path.join(os.path.dirname(zip_path), "_update_tmp")
        with _zipfile.ZipFile(zip_path) as z:
            if not _zip_members_are_safe(z, tmp):
                return False, "unsafe_archive"
            if os.path.isdir(tmp):
                try:
                    _shutil.rmtree(tmp)
                except OSError as error:
                    append_failure_log(os.path.join(app_dir, "logs"), "update", str(error))
                    return False, "stage_busy"
            z.extractall(tmp)
        is_mac = sys.platform == "darwin"
        exe_name = "LQA Studio Lite.exe" if lite else "LQA Studio.exe"
        new_dir = None
        if is_mac:
            for root, dirs, _files in os.walk(tmp):
                if "LQA Studio.app" in dirs:
                    new_dir = root
                    break
        else:
            for root, _dirs, files in os.walk(tmp):
                if exe_name in files:
                    new_dir = root
                    break
        if new_dir is None:
            return False, "missing_app"
        if is_mac:
            sh = os.path.join(tmp, "_update.sh")
            lines = [
                "#!/bin/bash",
                "sleep 2",
                'rm -rf "%s/LQA Studio.app"' % app_dir,
                'cp -R "%s/LQA Studio.app" "%s/"' % (new_dir, app_dir),
                'open "%s/LQA Studio.app"' % app_dir,
                'rm -f "$0"',
            ]
            with open(sh, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            os.chmod(sh, 0o755)
            return True, sh
        bat = os.path.join(tmp, "_update.bat")
        app_exe = "%s\\%s" % (app_dir, exe_name)
        lines = [
            "@echo off",
            "chcp 65001 >nul",
            "timeout /t 2 /nobreak >nul",
            'rd /s /q "%s\\_internal" 2>nul' % app_dir,
            'del /q "%s" 2>nul' % app_exe,
            'xcopy /e /y /q "%s\\*" "%s\\" >nul' % (new_dir, app_dir),
            'start "" "%s"' % app_exe,
            'del "%%~f0"',
        ]
        with open(bat, "w", encoding="utf-8") as fh:
            fh.write("\r\n".join(lines))
        return True, bat
    except Exception as e:
        return False, str(e)


def map_clicks_to_frame(clicks, box):
    """把屏幕坐标的点击换算成录制画面内坐标。

    鼠标钩子拿到的是**屏幕**坐标，而 overlay 画在**录制帧**上：按窗口或按副屏
    录制时两者差一个原点，不换算就会画到画面外（等于没有高亮）。
    box = (x, y, w, h) 为录制区域；box 为空时原样返回。
    """
    if not clicks or not box:
        return list(clicks or [])
    ox, oy = box[0], box[1]
    w, h = (box[2], box[3]) if len(box) > 3 else (None, None)
    out = []
    for t, x, y in clicks:
        fx, fy = x - ox, y - oy
        if w is not None and not (0 <= fx < w and 0 <= fy < h):
            continue
        out.append((t, fx, fy))
    return out


def overlay_clicks(video, clicks, out, duration=0.5, color="red", budget=12000):
    """在视频的点击位置叠加短暂高亮圈。clicks=[(t, x, y)]。返回输出路径或原路径。

    一次长录像可能有几百次点击，全塞进一个 -vf 会超过 Windows 命令行 32767 字符
    上限（实测 600 个就整条命令失败、功能静默失效）。所以按字符预算分批，多次
    pass 串联。
    """
    if not clicks:
        return video

    def box(t, x, y):
        return ("drawbox=x=%d:y=%d:w=48:h=48:color=%s@0.8:t=fill:enable='between(t,%.2f,%.2f)'"
                % (max(0, x - 24), max(0, y - 24), color, t, t + duration))

    batches, cur, size = [], [], 0
    for c in clicks:
        one = box(*c)
        if cur and size + len(one) + 1 > budget:
            batches.append(cur)
            cur, size = [], 0
        cur.append(one)
        size += len(one) + 1
    if cur:
        batches.append(cur)

    base_dir = os.path.dirname(os.path.abspath(out))
    src, staged = video, []
    try:
        for batch in batches:
            with tempfile.NamedTemporaryFile(dir=base_dir, prefix=".lqa-hl-", suffix=".mp4",
                                             delete=False) as stream:
                dst = stream.name
                staged.append(dst)
            cmd = [FFMPEG, "-v", "error", "-y", "-i", src, "-vf", ",".join(batch),
                   "-c:a", "copy", dst]
            result = run_hidden(cmd, capture_output=True, timeout=600)
            if result.returncode != 0 or not os.path.getsize(dst):
                return video
            src = dst
        for attempt in range(3):
            target = unique_path(out)
            try:
                publish_new_file(src, target)
            except FileExistsError:
                continue
            return target
    except (OSError, subprocess.SubprocessError, ValueError):
        return video
    finally:
        for path in staged:
            try:
                os.unlink(path)
            except OSError:
                pass
    return video


def system_dpi():
    """系统 DPI（96 = 100% 缩放）。取不到就当 96，不让界面死在探测上。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        try:
            dpi = int(u.GetDpiForSystem())
        except Exception:
            hdc = u.GetDC(0)
            dpi = int(ctypes.windll.gdi32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
            u.ReleaseDC(0, hdc)
        return dpi if dpi > 0 else 96
    except Exception:
        return 96


def ui_scale_factor(choice):
    """设置里的缩放档位 → 倍数（1.0 = 100%）。auto 跟随系统 DPI。"""
    if choice in (None, "", "auto"):
        return max(0.75, min(2.5, system_dpi() / 96.0))
    try:
        return max(0.75, min(2.5, float(choice)))
    except Exception:
        return 1.0


# 100% 缩放下窗口的设计尺寸（Pro）；缩放档位要按它和桌面大小算上限
DESIGN_W, DESIGN_H = 1180, 820


RES_MIN = (320, 200)
RES_MAX = (7680, 4320)


def parse_resolution(text, min_wh=RES_MIN, max_wh=RES_MAX):
    """解析 "1280x720"（x / X / × 都认），返回偶数宽高；格式或范围不对返回 None。

    libx264 的 yuv420p 要求宽高为偶数，奇数会直接编码失败，所以向下取偶；
    超出范围（<320x200 或 >7680x4320）也不接受，否则 ffmpeg 要到开录后才报错。
    """
    m = re.match(r"\s*(\d{2,5})\s*[xX×]\s*(\d{2,5})\s*$", text or "")
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    w, h = max(2, w - (w % 2)), max(2, h - (h % 2))
    if not (min_wh[0] <= w <= max_wh[0] and min_wh[1] <= h <= max_wh[1]):
        return None
    return (w, h)


def clamp_scale_to_screen(factor, screen_w=None, screen_h=None,
                          design=(DESIGN_W, DESIGN_H), margin=(20, 60)):
    """把缩放倍数压到桌面装得下的最大值。

    250% 时窗口需要 2950x2050，而笔记本/1440p 桌面只有 1920x1080 ——
    窗口下半截会在屏幕外，底部按钮点不到。这里按桌面尺寸反推上限
    （留出标题栏与任务栏的余量），并返回是否被压过。
    """
    try:
        f = float(factor)
    except Exception:
        return 1.0, False
    f = max(0.75, min(3.0, f))
    if not screen_w or not screen_h:
        return f, False
    try:
        max_w = (float(screen_w) - margin[0]) / max(float(design[0]), 1.0)
        max_h = (float(screen_h) - margin[1]) / max(float(design[1]), 1.0)
        cap = max(0.75, min(max_w, max_h))
    except Exception:
        return f, False
    if f > cap:
        return round(cap, 2), True
    return f, False


def read_text(path):
    """读用户可能用记事本改过的 txt：自动识别 UTF-8(BOM) / UTF-16 / GBK。

    转写结果鼓励测试员打开改错别字（「结果可编辑」），Windows 记事本另存
    成 GBK 或 UTF-16 之后，界面里再用 utf-8 硬读就抛 UnicodeDecodeError，
    只会显示「加载失败」，文件看起来像坏了。行尾统一成 LF，文本框与
    词数统计才不会把 CR 算进去。
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        encs = ("utf-16", "utf-8-sig", "gbk")
    else:
        utf16_guess = ()
        if len(raw) >= 4 and len(raw) % 2 == 0:
            units = len(raw) // 2
            even_nuls = raw[::2].count(b"\x00")
            odd_nuls = raw[1::2].count(b"\x00")
            threshold = max(2, units // 5)
            if odd_nuls >= threshold and odd_nuls > even_nuls:
                utf16_guess = ("utf-16-le",)
            elif even_nuls >= threshold and even_nuls > odd_nuls:
                utf16_guess = ("utf-16-be",)
        encs = utf16_guess + ("utf-8-sig", "gbk", "utf-16")
    text = None
    for enc in encs:
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    cr, lf = chr(13), chr(10)
    return text.replace(cr + lf, lf).replace(cr, lf)


def sibling_with_suffix(path, suffix):
    """同目录派生文件名：a.jpg -> a_<suffix>.jpg（保留原扩展名）。

    不能用 `path.replace(".png", ...)`：截图可以存成 jpg，那样替换不到，
    结果等于把标注图写回原文件、把用户原图覆盖掉。
    """
    stem, ext = os.path.splitext(path)
    return "%s_%s%s" % (stem, suffix, ext)


def unique_path(path):
    """同名文件已存在时加 -1 / -2 …，避免同一秒内连拍、连续录制互相覆盖。"""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    for i in range(1, 1000):
        cand = "%s-%d%s" % (base, i, ext)
        if not os.path.exists(cand):
            return cand
    return "%s-%d%s" % (base, int(time.time() * 1000), ext)


def text_out_target(media_path, out_dir, text=""):
    """返回目标路径以及是否可直接复用已有正文。新路径仍需以不覆盖方式发布。"""
    base = os.path.splitext(os.path.basename(media_path))[0]
    if out_dir and os.path.isdir(out_dir):
        target = os.path.join(out_dir, base + ".txt")
    else:
        target = os.path.splitext(media_path)[0] + ".txt"
    if not text or not os.path.exists(target):
        return target, False
    try:
        with io.open(target, encoding="utf-8", errors="replace") as fh:
            old = fh.read()
    except OSError:
        return unique_path(target), False
    if old.strip() == text.strip():
        return target, True
    return unique_path(target), False


def text_out_path(media_path, out_dir, text=""):
    """只查询结果路径；传入正文时避开内容不同或读不到的已有结果。"""
    return text_out_target(media_path, out_dir, text)[0]


def clean_path(text):
    """资源管理器「复制为路径」会带双引号，去空白、去引号、展开 ~。

    浏览器/开发工具复制出来的是 `file://` 链接：以前只认 `file:///` 前缀、
    把所有斜杠换成反斜杠——`%20` 不解码，带空格的路径照样打不开；
    网络路径会被拼坏；Mac 上则整条被换成正斜杠以外的写法（路径直接失效）。
    """
    if not text:
        return ""
    p = str(text).strip().strip('"').strip("'").strip()
    if p[:7].lower() == "file://":
        from urllib.parse import unquote, urlparse
        parts = urlparse(p)
        path = unquote(parts.path or "")
        if parts.netloc:
            path = ("\\\\" + parts.netloc + path.replace("/", "\\")) if IS_WIN \
                else ("/" + parts.netloc + path)
        elif IS_WIN:
            path = path.replace("/", "\\")
            if re.match(r"^\\[A-Za-z]:", path):
                path = path[1:]      # file:///C:/... → 去掉开头的斜杠
        if path:
            p = path
    return os.path.expanduser(p)


def disp_width(text):
    """文本显示宽度：中日韩等全角字符按 2 计（等距字体下对齐用）。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text or "")


def shorten(path, maxlen=58):
    """按**显示宽度**省略中间部分。

    原来按字符数截断：中文路径每个字占两列，`maxlen=58` 实际摊出来接近 116 列，
    在窄控件/最小窗口里就顶出边界。ASCII 路径的行为保持不变。
    """
    if not path:
        return ""
    if disp_width(path) <= maxlen:
        return path
    if disp_width(path) == len(path):
        # 纯窄字符（英文路径）：沿用原来的切法，界面上的显示不变
        head = maxlen // 3
        tail = maxlen - head - 3
        return path[:head] + "..." + path[-tail:]
    # 从两端各取一段，凑到 maxlen 列（"..." 占 3 列）
    budget = max(0, maxlen - 3)
    head_budget = budget // 3
    tail_budget = budget - head_budget

    def take(text, limit, from_end=False):
        out = []
        used = 0
        chars = reversed(text) if from_end else text
        for ch in chars:
            w = disp_width(ch)
            if used + w > limit:
                break
            out.append(ch)
            used += w
        if from_end:
            out.reverse()
        return "".join(out)

    return take(path, head_budget) + "..." + take(path, tail_budget, from_end=True)


def dir_size(path, max_files=5000):
    """计算目录总大小（限制文件数避免卡）。返回字节。"""
    total = 0
    n = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                    n += 1
                    if n >= max_files:
                        return total
                except Exception:
                    pass
    except Exception:
        pass
    return total


def _probe_dir_write(path):
    """独占创建一个临时文件，写完仅清理本次创建的探针。"""
    with tempfile.NamedTemporaryFile(mode="wb", dir=path, prefix=".lqa_write_probe-") as probe:
        probe.write(b"ok")


def can_write_dir(path):
    """能否在目录里创建文件（真的写一个探针再删掉，不靠权限位推断）。

    装在 Program Files 之类只读位置时：history.db 记不进去、settings 存不下来、
    自更新也下载不了——表现都是「什么都做了但没生效」，所以要能提前判定。
    """
    try:
        if not os.path.isdir(path):
            return False
        _probe_dir_write(path)
        return True
    except Exception:
        return False


def disk_free(path):
    """path 所在磁盘的剩余字节；目录还不存在时向上找第一个存在的祖先；取不到返 None。"""
    p = os.path.abspath(path or ".")
    for _ in range(8):
        if os.path.isdir(p):
            break
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p).free
    except Exception:
        return None


def parse_date_range(frm, to):
    """解析历史页的日期输入。返回 (ts_from, ts_to, err)。

    err 取值："" 正常 / "bad_from" / "bad_to" 格式不对 / "reversed" 起始晚于结束。
    两侧都空时返回 (None, None, "")。结束日上限是当地次日零点之前的最大时间戳。
    接受 2026-12-03、2026/12/03、2026.12.03 三种写法。
    """
    def one(value, end=False):
        value = (value or "").strip().replace("/", "-").replace(".", "-")
        if not value:
            return None
        day = time.strptime(value, "%Y-%m-%d")
        if not end:
            return time.mktime(day)
        next_day = date(*day[:3]) + timedelta(days=1)
        return math.nextafter(time.mktime(next_day.timetuple()), -math.inf)

    try:
        t0 = one(frm)
    except Exception:
        return None, None, "bad_from"
    try:
        t1 = one(to, end=True)
    except Exception:
        return None, None, "bad_to"
    if t0 is not None and t1 is not None and t0 > t1:
        return t0, t1, "reversed"
    return t0, t1, ""


def mark_matches(text, words, left="【", right="】"):
    """给文本里的命中词两侧加标记（大小写不敏感），用于搜索结果高亮。

    words 为空、文本为空或全是空串时原样返回；标记本身不改变大小写。
    """
    text = str(text or "")
    words = [w for w in (words or []) if w]
    if not text or not words:
        return text
    # 长词优先：查询里同时有 `Player` 和 `PlayerName` 时，短词先命中的话
    # 高亮会变成「【Player】Name」，看起来像只匹配了一半。同长度按原顺序。
    ordered = sorted(dict.fromkeys(words), key=len, reverse=True)
    pat = re.compile("(" + "|".join(re.escape(w) for w in ordered) + ")", re.IGNORECASE)
    return pat.sub(lambda m: left + m.group(1) + right, text)


def _ts_seconds(text):
    """把 `12.35` / `01:02.50` / `00:01:02,500` 都读成秒；读不出返 None。"""
    parts = str(text or "").strip().replace(",", ".").split(":")
    try:
        secs = 0.0
        for part in parts:
            secs = secs * 60 + float(part)
        return secs
    except (TypeError, ValueError):
        return None


def srt_timestamp(seconds):
    """秒 → SRT 时间戳 `HH:MM:SS,mmm`（四舍五入到毫秒）。"""
    ms = int(round(max(0.0, float(seconds or 0)) * 1000))
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    secs, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, ms)


_TRANSCRIPT_TIMING = re.compile(
    r"\s*(?P<marker>\[\s*(?P<start>[\d:.,]+)\s*[-–]\s*(?P<end>[\d:.,]+)\s*\])"
)


def match_transcript_timing(line):
    """读取行首时码，返回 (匹配、起始秒、结束秒)，无法解析则返回 None。"""
    match = _TRANSCRIPT_TIMING.match(line)
    if match is None:
        return None
    start, end = _ts_seconds(match.group("start")), _ts_seconds(match.group("end"))
    if start is None or end is None:
        return None
    return match, start, end


def iter_transcript_rows(text):
    """解析转写的 `[起-止]` 行，产出 (起始秒, 结束秒, 正文)。"""
    for raw in str(text or "").splitlines():
        timing = match_transcript_timing(raw)
        if timing is not None:
            match, start, end = timing
            yield start, end, raw[match.end():].strip()


def to_srt(text):
    """带 `[起-止]` 标记的转写文本 → SRT 字幕。

    支持转写生成的秒数和手动校正的时码，例如 `[00:00:12,350-00:00:15,100]`。
    没有时间标记的行（手打的备注）不生成字幕。
    结束时间不大于开始时间、或正文为空的行同样跳过。
    """
    cues = ((start, end, body) for start, end, body in iter_transcript_rows(text)
            if end > start and body)
    blocks = ["%d\n%s --> %s\n%s\n" % (i, srt_timestamp(a), srt_timestamp(b), body)
              for i, (a, b, body) in enumerate(cues, 1)]
    return "\n".join(blocks)


def redact_secrets(text, values):
    """把文本里出现的密钥值替换成 `前4位***`。

    诊断包会把日志尾部一起打包发给同事；日志里理论上不该有 token，但命令回显、
    报错原文都可能带出来，发送前统一做一次替换最稳。
    """
    out = str(text or "")
    for v in values or []:
        v = str(v or "")
        if len(v) >= 6 and v in out:
            out = out.replace(v, v[:4] + "***")
    return out


def like_literal(text, *, prefix=False):
    """把用户输入变成 LIKE 的字面匹配模式；prefix 为真时只匹配开头。

    LQA 文案里 `%s`/`%d`/`{0}` 和 `player_name` 这类串很常见：直接拼成
    `%查询%` 会把 % 和 _ 当通配符——搜「100%」能搜出所有以 100 开头的，
    搜「player_name」也会命中「playerXname」。
    拼接后的模式要配合 `LIKE ? ESCAPE '!'` 使用（转义符用 ! 不用反斜杠：
    SQL 与 Python 字符串各要再转义一次，反斜杠写错会被静默吞掉）。
    """
    s = str(text or "")
    s = s.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return ("" if prefix else "%") + s + "%"


def human_size(n):
    """字节数转人读大小。

    四舍五入后可能跨过本单位（1024²-1 字节 = 1023.999 KB → 显示成「1024.0 KB」），
    所以按«显示出来的值»再判断一次单位，避免出现 1024.0 KB / 1024.0 MB 这种看着像错的数。
    """
    try:
        n = float(n)
    except Exception:
        return "?"
    units = ("B", "KB", "MB", "GB", "TB")
    for i, unit in enumerate(units):
        last = i == len(units) - 1
        if n < 1024 or last:
            if unit == "B":
                return "%d B" % n
            # 显示值进位（1.0 KB 之类）时换到下一个单位再算一遍
            if not last and round(n, 1) >= 1024:
                n /= 1024.0
                continue
            return "%.1f %s" % (n, unit)
        n /= 1024.0


_TOOL_VER_CACHE = {}


def tool_version(cmd, timeout=10):
    """跑一次 `<cmd> -version` 并缓存首行；工具不存在时返回空串。

    这台机器上 ffmpeg -version 要 3.5 秒，启动路径里每调一次就卡一次，
    所以结果必须缓存。
    """
    key = tuple(cmd)
    if key in _TOOL_VER_CACHE:
        return _TOOL_VER_CACHE[key]
    text = ""
    try:
        r = run_hidden(list(cmd), capture_output=True, text=True, timeout=timeout)
        lines = (r.stdout or "").strip().splitlines()
        if lines:
            text = lines[0].strip()
    except Exception:
        text = ""
    _TOOL_VER_CACHE[key] = text
    return text


def module_present(name):
    """只查装没装，不真的 import —— import faster_whisper 要 1.3 秒。"""
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def quick_check():
    """环境体检：返回 (是否就绪, 缺失/问题项列表)。走缓存，可在后台调。"""
    issues = []
    if not tool_version([FFMPEG, "-version"]):
        issues.append("ffmpeg")
    if not tool_version(["tesseract", "--version"]):
        issues.append("tesseract")
    for mod, name in (("faster_whisper", "faster-whisper"), ("soundcard", "soundcard"),
                      ("PIL", "Pillow"), ("numpy", "numpy")):
        if not module_present(mod):
            issues.append(name)
    return (not issues, issues)


def rotate_log(path, max_bytes=1024 * 1024):
    """日志超过 max_bytes 就轮转一份 `.1`，返回是否轮转了。

    只增不减的日志最后要么打开要等半天，要么被人顺手删掉（连带丢掉最近的证据）。
    轮转而不是清空：最近一次故障往往就压在上一份里。
    """
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
        os.replace(path, path + ".1")
        return True
    except Exception:
        return False


def append_failure_log(log_dir, kind, message, max_bytes=512 * 1024):
    """把一次「功能失败」记进 logs/failures.log（一行一条，带时间与类别）。

    和崩溃日志分开：OCR/转写失败多半不是崩溃，但用户嘴里都是「它就是没反应」，
    诊断包里能看到「最近失败了几次、失败在哪一步」才问得下去。
    """
    try:
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, "failures.log")
        rotate_log(path, max_bytes)
        line = "%s\t%s\t%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), kind,
                                str(message or "").replace("\n", " ")[:300])
        with io.open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return True
    except Exception:
        return False


def read_failure_log(log_dir, limit=20):
    """读最近的失败记录，返回 [(时间, 类别, 说明)]（新的在前）。"""
    path = os.path.join(log_dir or "", "failures.log")
    out = []
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) == 3:
                    out.append(tuple(parts))
    except Exception:
        return []
    return list(reversed(out[-limit:]))


def crash_log_summary(log_dir=None):
    """数一下 logs/error.log 里有几次崩溃、最近一次是什么时候。

    返回 {"count", "last", "size", "age_hours"}；没有日志时 count=0。
    同事发来自检/诊断包时，这里能直接看出「是不是反复崩」。
    """
    path = os.path.join(log_dir or LOGS_DIR, "error.log")
    out = {"count": 0, "last": "", "size": 0, "age_hours": None}
    try:
        out["size"] = os.path.getsize(path)
    except Exception:
        return out
    stamps = []
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("====") and line.endswith("===="):
                    stamps.append(line.strip("= ").strip())
    except Exception:
        return out
    out["count"] = len(stamps)
    if stamps:
        out["last"] = stamps[-1]
        try:
            when = time.mktime(time.strptime(stamps[-1], "%Y-%m-%d %H:%M:%S"))
            out["age_hours"] = max(0.0, (time.time() - when) / 3600.0)
        except Exception:
            pass
    return out


def is_admin():
    """当前进程是否有管理员权限（Windows）。拿不到就当没有。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        pass
    return False


def ui_scale_pct():
    """系统 DPI 缩放百分比（150 表示 150%）；取不到返回 0。"""
    try:
        from osutil import screen_scale
        return int(round(float(screen_scale()) * 100))
    except Exception:
        return 0


def primary_screen_size():
    """主屏物理像素 (宽, 高)；拿不到返回 (0, 0)。不依赖 Tk，自检/脚本可用。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            u = ctypes.windll.user32
            return int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
        from osutil import virtual_screen
        _x, _y, w, h = virtual_screen()
        return int(w), int(h)
    except Exception:
        return 0, 0


def open_existing_sqlite(db, *, writable=False):
    """打开已有 SQLite 库；路径失效时不创建新库。"""
    import sqlite3
    from pathlib import Path

    uri = Path(db).absolute().as_uri()
    if not uri.startswith("file:///"):
        uri = uri.replace("file://", "file:////", 1)
    mode = "rw" if writable else "ro"
    return sqlite3.connect(uri + "?mode=" + mode, uri=True)


def open_langpack_readonly(db):
    """只读打开已有语言库。"""
    return open_existing_sqlite(db)


def load_langpack_quotes(db, prefix):
    """读取指定字面前缀下具有英文台词的语段。"""
    with closing(open_langpack_readonly(db)) as connection:
        rows = connection.execute(
            "select idx, zh, en from lp where idx like ? escape '!' order by idx",
            (like_literal(prefix, prefix=True),)).fetchall()
    return [(idx, zh or "", en) for idx, zh, en in rows if en]


def self_check_items(st, out_dirs=None, logs_dir=None):
    """环境自检的结构化版本：返回 [{key, value, level}]，level ∈ ok/warn/missing。

    给 `--self-check --json` 和测试用；人读的那份由 self_check_report() 渲染，
    两边同源，不会出现「报告说没事、JSON 说缺依赖」的分叉。
    """
    items = []

    # 日志目录默认是安装目录下的 logs；用例可以指到临时目录，免得读到真实日志
    logs = logs_dir or LOGS_DIR
    items = []

    def add(key, val, level="ok"):
        items.append({"key": key, "value": str(val), "level": level})

    add("版本", "%s v%s" % (APP_NAME, APP_VER))
    try:
        add("运行环境", "%s, %d-bit, %s" % (
            sys.platform, 64 if sys.maxsize > 2 ** 32 else 32,
            "打包 exe" if getattr(sys, "frozen", False) else "python"))
    except Exception:
        pass
    # 屏幕高度决定窗口能不能按 1000×700 摆开：<780 的机器（1366×768 笔记本很常见）
    # 上录屏页会挤压。把这件事变成自检里能读到的一行，比让用户描述「窗口怪怪的」快
    try:
        sw, sh = primary_screen_size()
        if sw and sh:
            short = sh < 780
            add("屏幕", "%d×%d%s" % (sw, sh, "（短屏：窗口摆不开 1000×700，录屏页会挤压；"
                                            "建议 900 高以上）" if short else ""),
                "warn" if short else "ok")
    except Exception:
        pass
    # DPI 与权限：「界面被撑爆」「设置改了没生效」这类反馈，先看这两个事实
    try:
        pct = ui_scale_pct()
        if pct:
            add("DPI 缩放", "%d%%%s" % (pct, "（高缩放：界面元素会放大，窗口更吃屏幕）"
                                        if pct >= 200 else ""),
                "warn" if pct >= 200 else "ok")
    except Exception:
        pass
    try:
        add("权限", "管理员" if is_admin() else "标准用户")
    except Exception:
        pass
    # 崩溃日志：反复崩的时候，同事先说「它就是不好使」，这条能给出次数与时间
    try:
        c = crash_log_summary(logs)
        if c["count"]:
            recent = c["age_hours"] is not None and c["age_hours"] <= 24 * 7
            add("崩溃日志", "%d 次，最近 %s（%s）%s" % (
                c["count"], c["last"] or "?", human_size(c["size"]),
                "（一周内还有崩溃）" if recent else ""),
                "warn" if recent else "ok")
        else:
            add("崩溃日志", "无（%s）" % human_size(c["size"]))
    except Exception:
        pass

    # 配置备份：用户说「设置全变了 / 全没了」时，先看有没有能回退的副本
    try:
        backups = settings_backups()
        broken = settings_broken()
        if backups:
            newest = time.strftime("%Y-%m-%d %H:%M", time.localtime(backups[0][1]))
            note = "%d 份，最近 %s" % (len(backups), newest)
            if broken:
                note += "；另有 %d 份读不出来的旧设置（bad-*）" % len(broken)
        else:
            note = "无（保存一次设置后自动生成）"
            if broken:
                note += "；%d 份读不出来的旧设置留在原处（bad-*）" % len(broken)
        add("配置备份", note, "warn" if broken else "ok")
    except Exception:
        pass
    # 最近功能失败（OCR / 转写 / 更新…）：不崩但「就是没反应」的常见原因
    try:
        rows = read_failure_log(logs, 200)
        if rows:
            kinds = Counter(row[1] for row in rows)
            top = "、".join("%s×%d" % (kind, n) for kind, n in kinds.most_common(3))
            # 带上最近一条的说明：「ocr×38」还要再点开日志才知道卡在哪一步
            latest = (rows[0][2] or "").replace("\t", " ").strip()[:40]
            add("失败记录", "%d 条，最近 %s（%s）%s" % (
                len(rows), rows[0][0], top, "；最近一条：%s" % latest if latest else ""),
                "warn")
        else:
            add("失败记录", "无")
    except Exception:
        pass

    # ffmpeg + 编码器
    try:
        r = run_hidden([FFMPEG, "-hide_banner", "-version"], capture_output=True,
                           text=True, timeout=10)
        head = (r.stdout or "").strip().splitlines()
        add("ffmpeg", (head[0].replace("ffmpeg version ", "")[:56] if head else "?"))
    except Exception:
        add("ffmpeg", "未找到（录屏/录音/解码全部不可用）", "missing")
    try:
        r = run_hidden([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, timeout=15)
        enc = [n for n in ("h264_nvenc", "libx264") if n.encode() in (r.stdout or b"")]
        add("视频编码", ", ".join(enc) or "无 H.264 编码器（录屏不可用）",
            "ok" if enc else "missing")
    except Exception:
        add("视频编码", "检测失败", "warn")

    # tesseract
    try:
        r = run_hidden(["tesseract", "--version"], capture_output=True, text=True, timeout=10)
        head = (r.stdout or "").strip().splitlines()
        add("tesseract", head[0][:56] if head else "?")
        r2 = run_hidden(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10)
        langs = [l.strip() for l in (r2.stdout or "").splitlines()[1:] if l.strip()]
        have = [l for l in ("eng", "chi_sim") if l in langs]
        add("OCR 语言包", ", ".join(have) or "缺 eng / chi_sim（OCR 判读不可用）",
            "ok" if have else "missing")
    except Exception:
        add("tesseract", "未找到（OCR 判读不可用）", "missing")

    # faster-whisper + 已下载模型
    try:
        import faster_whisper
        add("faster-whisper", getattr(faster_whisper, "__version__", "已安装"))
    except Exception:
        add("faster-whisper", "未安装（转写不可用）", "missing")
    try:
        hub = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
        sizes = []
        for n in ("tiny", "base", "small", "medium", "large-v3"):
            p = os.path.join(hub, "models--Systran--faster-whisper-%s" % n)
            if os.path.isdir(p):
                sizes.append("%s:%s" % (n, human_size(dir_size(p, 2000))))
        add("已下载模型", ", ".join(sizes) or "无（首次转写会下载）")
    except Exception:
        add("已下载模型", "无法读取缓存目录", "warn")

    # 目录 / 空间 / 语言包
    root = st.get("out_root") or HERE
    note = ""
    level = "ok"
    if not os.path.isdir(root):
        try:
            os.makedirs(root, exist_ok=True)
            note = "（已创建）"
        except Exception as e:
            note = "（无法创建：%s）" % e
            level = "missing"
    add("输出目录", shorten(root, 48) + note, level)
    lite = st.get("mode") == "lite"
    db = st.get("langpack_db") or ""
    if not lite:
        if not db:
            add("语言包库", "未配置", "warn")
        elif not os.path.exists(db):
            add("语言包库", "不存在：%s" % shorten(db, 48), "missing")
        else:
            health = langpack_summary(db)
            note = "（%d 条）" % health["rows"] if not health["error"] else "（读不出 lp 表）"
            if health["temp"]:
                note += "（在临时目录里，重启可能就没了）"
            elif health["small"]:
                note += "（少得不像真库，可能选错了）"
            add("语言包库", shorten(db, 48) + note,
                "warn" if health["looks_wrong"] else "ok")
    try:
        os.makedirs(root, exist_ok=True)
        _probe_dir_write(root)
        add("输出可写", "是")
    except Exception as e:
        add("输出可写", "否：%s" % e, "missing")
    free = disk_free(root)
    add("磁盘剩余", human_size(free) if free is not None else "未知",
        "ok" if free is None or free > 1024 ** 3 else "warn")
    if db and os.path.exists(db) and not lite:
        try:
            with closing(open_langpack_readonly(db)) as con:
                n = con.execute("select count(*) from lp").fetchone()[0]
            add("语言包条目", "%d 条" % n)
        except Exception as e:
            add("语言包条目", "读取失败：%s" % e, "warn")

    # 术语表：空表或很旧的缓存会让「术语检查」一条都查不出来，界面却看着正常。
    # 延迟导入 terminology：它在模块级依赖 utils，放到函数里才不成环。
    if not lite:
        try:
            import terminology
            count, days, local = 0, 0, 0
            cache = getattr(terminology, "CACHE_PATH", "")
            try:
                with io.open(cache, encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    count = len([k for k, v in data.items()
                                 if k and isinstance(v, str) and v.strip()])
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                add("术语表", "缓存读不出来（%s）：术语检查只能靠本地覆盖"
                    % os.path.basename(cache or "?"), "warn")
                count = -1
            if count == 0:
                add("术语表", "缓存为空（点「刷新术语表」拉一次，否则术语检查不会发现问题）",
                    "warn")
            elif count > 0:
                try:
                    days = int(max(0, (time.time() - os.path.getmtime(cache)) // 86400))
                except OSError:
                    days = 0
                try:
                    with io.open(getattr(terminology, "LOCAL_TERMS_PATH", ""),
                                 encoding="utf-8") as fh:
                        local_data = json.load(fh)
                    local = len(local_data) if isinstance(local_data, dict) else 0
                except (OSError, ValueError):
                    local = 0
                text = "%d 条，%s" % (count, "今天更新过" if not days else "缓存 %d 天前" % days)
                if local:
                    text += "（另有本地覆盖 %d 条）" % local
                add("术语表", text, "warn" if days > 60 else "ok")
        except Exception:
            pass

    # 程序目录可写：只读安装位置会让历史/设置/自更新全部悄悄失效
    if can_write_dir(HERE):
        add("程序目录", shorten(HERE, 48))
    else:
        add("程序目录", "%s（不可写：历史记录、设置保存、自更新都会失败；"
                        "请换到用户目录或改用安装包重装）" % shorten(HERE, 48),
            "missing")

    # 飞书回填依赖
    tok, sheet, col = (st.get("feishu_token") or "", st.get("feishu_sheet") or "",
                       st.get("feishu_col") or "")
    cfg = "已填" if (tok and sheet and col) else "未填全（单张/批量插图不可用）"
    try:
        cli = shutil.which("lark-cli") or shutil.which("lark-cli.cmd")
    except Exception:
        cli = None
    add("飞书配置", "%s；lark-cli %s" % (cfg, "已安装" if cli else "未找到"),
        "ok" if (tok and sheet and col and cli) else "warn")

    # 关键设置（token 打码）：行为怪的时侯先看这一段，比让用户复述设置有用来得多
    def _mask(v):
        s = str(v or "")
        if not s:
            return "空"
        return (s[:4] + "***") if len(s) > 6 else "***"

    try:
        add("关键设置", "模型 %s / 语种 %s" % (st.get("model"), st.get("lang")))
        add("  界面", "主题 %s / 语言 %s / 缩放 %s" % (
            st.get("theme"), st.get("ui_lang"), st.get("ui_scale")))
        add("  录屏", "%s %sx%s@%sfps 质量 %s 抓声 %s" % (
            st.get("video_res") or "-", st.get("video_w"), st.get("video_h"),
            st.get("fps"), st.get("video_quality"),
            "开" if st.get("video_audio") else "关"))
        if lite:
            add("  自动", "存后复制 %s" % (
                "开" if st.get("shot_copy_after", True) else "关"))
            add("  密钥", "飞书 %s" % _mask(tok))
        else:
            add("  自动", "自动 OCR %s / 存后复制 %s / 监听目录 %s" % (
                "开" if st.get("auto_ocr") else "关",
                "开" if st.get("shot_copy_after", True) else "关",
                shorten(st.get("watch_dir") or "", 36) or "未设"))
            add("  LLM", "%s %s 判读 %s key %s" % (
                st.get("llm_backend"), st.get("llm_model"),
                "开" if st.get("llm_judge") else "关", _mask(st.get("llm_api_key"))))
            add("  密钥", "飞书 %s / HF %s" % (
                _mask(tok), _mask(st.get("hf_token"))))
    except Exception as e:
        add("关键设置", "读取失败：%s" % e, "warn")

    # 历史索引状态：「历史里什么都没有」先看这里（库坏了/在写只读区/条数为 0）
    try:
        import index as _index
        mode, items_n = _index.health_meta()
        missing_n = _index.count_missing()
        health_note = _index.health()
        val = "%s / %d 条%s" % (
            mode, items_n, ("（%d 条文件已不存在）" % missing_n) if missing_n else "")
        if health_note:
            val += "；%s" % health_note
        add("历史索引", val, "warn" if health_note else "ok")
    except Exception as e:
        add("历史索引", "读取失败：%s" % e, "warn")
    if cli:
        try:
            r = run_hidden([cli, "auth", "status"], capture_output=True, text=True,
                               encoding="utf-8", timeout=20)
            out = (r.stdout or "") + (r.stderr or "")
            authed = ("ok" in out.lower() and "true" in out.lower()) or "已登录" in out or "logged in" in out.lower()
            add("飞书登录", "已登录" if authed else "未登录", "ok" if authed else "warn")
        except Exception:
            add("飞书登录", "检测失败", "warn")
    else:
        add("飞书登录", "（lark-cli 未安装，跳过）", "warn")

    # 其它组件
    for mod, name in (("soundcard", "soundcard"), ("PIL", "Pillow"),
                      ("numpy", "numpy"), ("win32clipboard", "pywin32")):
        try:
            m = __import__(mod)
            add(name, getattr(m, "__version__", "") or "已安装")
        except Exception:
            add(name, "未安装", "missing")

    # 最新版本（网络，失败不影响其它项）
    try:
        r = check_update(APP_VER)
        if r.get("ok"):
            add("最新版本", r.get("latest") or "?")
            add("可更新", "是" if r.get("newer") else "否（已最新）")
    except Exception:
        pass

    # LLM 判读（本地 ollama）：Lite 不含判读功能，跳过免得误导
    if lite:
        return items
    try:
        import json as _json
        import urllib.request
        req = urllib.request.Request("http://localhost:11434/api/tags",
                                     headers={"User-Agent": "LQA-Studio"})
        with urllib.request.urlopen(req, timeout=5) as r:
            tags = _json.loads(r.read().decode("utf-8"))
        models = [m.get("name", "") for m in tags.get("models", [])]
        add("LLM 判读", "ollama 可用（%s）" % ", ".join(models[:3])
            if models else "ollama 可用（无模型）")
    except Exception:
        add("LLM 判读", "ollama 未运行（LLM 判读不可用，可在设置页改用公司网关）", "warn")
    return items


def self_check_report(st, out_dirs=None):
    """采集并渲染一份可复制的环境自检清单。"""
    return format_self_check_report(self_check_items(st, out_dirs))


def format_self_check_report(items):
    """把已采集的自检项渲染为人读文本，不重复执行检测。"""
    def disp_len(text):
        # 中文是双宽，直接 %-12s 会排得参差不齐
        return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)

    lines = []
    for it in items:
        head = it["key"] + ":"
        lines.append("%s %s" % (head + " " * max(1, 12 - disp_len(head)), it["value"]))
    return lines


def make_icon():
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([2, 2, 62, 62], radius=14, fill=(76, 141, 255, 255))
    try:
        font = ImageFont.truetype("segoeui.ttf", 34)
    except Exception:
        font = ImageFont.load_default()
    d.text((32, 31), "L", fill=(8, 16, 30, 255), font=font, anchor="mm")
    return ImageTk.PhotoImage(img)


def _iter_placeholders(text):
    if not text:
        return
    # C 风格：%s / %d / %1$s / %-5.2f / %02d
    printf_pattern = r"%%|%(?:\d+\$)?[-+ #0]*\d*(?:\.\d+)?[sdifxXeEgGc]"
    yield from (token for token in re.findall(printf_pattern, text) if token != "%%")
    # 花括号：{0} / {name} / {0:F1} / { name }（内部空白归一到无空格）
    for token in re.findall(r"\{\s*[A-Za-z0-9_]+\s*(?::[^{}]*)?\}", text):
        yield re.sub(r"\s+", "", token)
    yield from re.findall(r"</?[a-zA-Z][^>]*>", text)
    yield from re.findall(r"@[A-Za-z_][A-Za-z0-9_]*", text)
    if "\\n" in text or "\n" in text:
        yield "\\n"


def extract_placeholders(s):
    """提取文本里的占位符：%s/%d/%f、{0}、<color>等标签、@名字、换行。返回集合。"""
    return set(_iter_placeholders(s))


def check_placeholders(zh, en):
    """返回两侧多出的占位符列表，保留差额次数，不比较顺序。"""
    source = Counter(_iter_placeholders(zh))
    translation = Counter(_iter_placeholders(en))
    return sorted((source - translation).elements()), sorted((translation - source).elements())


def normalize_quotes(s):
    s = (s or "").lower()
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def plan_windows(audio, sr=16000, target=20.0, min_len=8.0, max_len=32.0):
    """把长音频切成若干窗口，切点尽量落在最平静的 20ms 帧上。

    为什么要分块：faster-whisper 的 transcribe() 是生成器，只有吐出下一段时才
    轮得到检查取消标志，长音频上按一次「停止」要等几十秒。分块后最坏只等一块。
    切点挨着静声处，避免把一个词切成两半。返回 [(起始采样, 结束采样)]。
    """
    n = len(audio)
    hop = int(sr * 0.02)
    if n <= int(target * 1.2 * sr) or hop <= 0:
        return [(0, n)]
    frames = n // hop
    if frames < 2:
        return [(0, n)]
    rms = np.sqrt((audio[:frames * hop].reshape(frames, hop) ** 2).mean(axis=1))
    wins, start = [], 0
    while start < n:
        if n - start <= int(max_len * sr):
            wins.append((start, n))
            break
        lo = start + int(min_len * sr)
        hi = min(start + int(max_len * sr), n)
        f0 = max(lo // hop, (start + int(target * 0.8 * sr)) // hop)
        f1 = min(frames, (start + int(target * 1.4 * sr)) // hop)
        if f1 > f0:
            cut = (f0 + int(np.argmin(rms[f0:f1]))) * hop
        else:
            cut = start + int(target * sr)
        cut = max(lo, min(cut, hi))
        if cut <= start:
            cut = min(n, start + int(target * sr))
        wins.append((start, cut))
        start = cut
    return wins


def segment_quotes(audio, sr=16000, min_seg=0.28, min_gap=0.60, pad=0.10):
    frame = int(sr * 0.02)
    n = len(audio) // frame
    if n == 0:
        return []
    rms = np.array([float(np.sqrt((audio[i * frame:(i + 1) * frame] ** 2).mean())) for i in range(n)])
    floor = float(np.percentile(rms, 20))
    thr = max(floor * 2.2, 0.006)
    voiced = rms > thr
    segs, i = [], 0
    while i < n:
        if voiced[i]:
            j = i
            gap = 0
            while j < n:
                if voiced[j]:
                    gap = 0
                else:
                    gap += 1
                    if gap * 0.02 >= min_gap:
                        break
                j += 1
            end = j - gap
            if (end - i) * 0.02 >= min_seg:
                segs.append((max(0.0, i * 0.02 - pad), min(len(audio) / sr, end * 0.02 + pad)))
            i = j
        else:
            i += 1
    return segs


def score_quotes(asr_norm, en_norm):
    aw, ew = asr_norm.split(), en_norm.split()
    if not aw or not ew:
        return 0.0
    sm = difflib.SequenceMatcher(None, aw, ew)
    common = sum(b.size for b in sm.get_matching_blocks())
    prec = common / float(len(aw))
    rec = common / float(len(ew))
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return round(0.65 * f1 + 0.35 * sm.ratio(), 3)


def grade_translation(match_score, term_bad=None):
    """判读四档评分：返回 (分数 0-100, 档位)。
    0-29 致命 / 30-59 需修 / 60-89 可接受 / 90-100 可入库。"""
    if match_score is None:
        return (0, "致命")
    score = match_score * 100
    if term_bad:
        score = max(0, score - 10 * len(term_bad))
    if score >= 90:
        grade = "可入库"
    elif score >= 60:
        grade = "可接受"
    elif score >= 30:
        grade = "需修"
    else:
        grade = "致命"
    return (int(score), grade)


def diarize_audio(path, token=None):
    """说话人分离：返回 [(start, end, speaker)]，失败（无 token/无模型/太慢）返回 None。"""
    try:
        from pyannote.audio import Pipeline
        pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1",
                                            use_auth_token=token or None)
        dia = pipeline(path)
        out = []
        for turn, _t, speaker in dia.itertracks(yield_label=True):
            out.append((round(turn.start, 2), round(turn.end, 2), speaker))
        return out
    except Exception:
        return None


def llm_judge(asr_text, ref_en, backend="ollama", model="qwen3.5:4b",
              endpoint="http://localhost:11434", api_key=""):
    """LLM 判读画面文本与语言包英文是否语义一致。
    backend: ollama（本地）或 openai（OpenAI 兼容网关，如公司 Nova AI Gateway）。
    返回 (判断, 理由)，判断∈一致/存疑/不一致；失败返回 None。"""
    import json as _json
    import urllib.request
    prompt = (
        "你是游戏本地化质检员。判断「画面文本」和「语言包英文」语义是否一致。\n"
        "画面文本: %s\n语言包英文: %s\n"
        "只回复 JSON：{\"verdict\": \"一致|存疑|不一致\", \"reason\": \"一句话理由\"}"
        % (asr_text, ref_en)
    )
    try:
        if backend == "openai":
            payload = _json.dumps({
                "model": model,
                "messages": [
                    {"role": "system", "content": "你是游戏本地化质检员，只回复 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
            }).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = "Bearer " + api_key
            url = endpoint.rstrip("/")
            if not url.endswith("/chat/completions"):
                url += "/v1/chat/completions"
            req = urllib.request.Request(url, data=payload, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as r:
                data = _json.loads(r.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
        else:
            req = urllib.request.Request(
                endpoint.rstrip("/") + "/api/generate",
                data=_json.dumps({"model": model, "prompt": prompt, "stream": False,
                                  "format": "json"}).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = _json.loads(r.read().decode("utf-8"))
            content = data.get("response", "{}")
        resp = _json.loads(content or "{}")
        verdict = resp.get("verdict", "存疑")
        if verdict not in ("一致", "存疑", "不一致"):
            verdict = "存疑"
        return (verdict, resp.get("reason", ""))
    except Exception:
        return None


def watch_directory(dir_path, on_new_file, interval=2.0, settle=2.0):
    """轮询目录，按文件标识、大小和修改时间识别新文件或同名更新。

    跳过启动时已有的版本；新版本至少观察两次。同名更新必须稳定 settle 秒，
    新路径若已有较老的修改时间可提前处理。目录暂时不可读时保留已见记录；
    启动时不可读则用第一次成功的列表建立基线。
    返回用于停止后台轮询的事件。
    """
    import threading as _th

    def paths():
        return [os.path.join(dir_path, name) for name in os.listdir(dir_path)] if dir_path else []

    def fingerprint(path):
        try:
            info = os.stat(path)
        except OSError:
            return None
        if stat.S_ISREG(info.st_mode):
            return (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino)
        return None

    stop = _th.Event()
    try:
        initial_seen = {path: fingerprint(path) for path in paths()}
    except OSError:
        initial_seen = None
    pending = {}

    def run():
        seen = initial_seen
        while not stop.is_set():
            try:
                current = paths()
            except OSError:
                pending.clear()
                stop.wait(interval)
                continue

            if seen is None:
                seen = {path: fingerprint(path) for path in current}
                stop.wait(interval)
                continue

            present = set(current)
            for missing in seen.keys() - present:
                del seen[missing]
            for missing in pending.keys() - present:
                del pending[missing]
            for path in current:
                if stop.is_set():
                    break
                mark = fingerprint(path)
                if mark is None:
                    pending.pop(path, None)
                    continue
                if path in seen and seen[path] is None:
                    seen[path] = mark
                size, mtime, _, _ = mark
                known = path in seen
                if size <= 0 or mark == seen.get(path):
                    pending.pop(path, None)
                    continue
                now = time.monotonic()
                previous = pending.get(path)
                if previous is None or previous[0] != mark:
                    pending[path] = (mark, now)
                    continue
                if now - previous[1] < settle and (
                        known or time.time_ns() - mtime < settle * 1_000_000_000):
                    continue
                seen[path] = mark
                pending.pop(path, None)
                try:
                    on_new_file(path)
                except Exception:
                    pass
            stop.wait(interval)
    _th.Thread(target=run, daemon=True).start()
    return stop


def word_diff(a, b):
    """词级差异：返回 -多出 / +缺失 / ~替换 的标注。"""
    aw, bw = a.split(), b.split()
    if not aw or not bw:
        return ""
    sm = difflib.SequenceMatcher(None, aw, bw)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            ops.append("-[" + " ".join(aw[i1:i2]) + "]")
        elif tag == "insert":
            ops.append("+[" + " ".join(bw[j1:j2]) + "]")
        elif tag == "replace":
            ops.append("~[" + " ".join(aw[i1:i2]) + "→" + " ".join(bw[j1:j2]) + "]")
    return " ".join(ops)


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)
