# -*- coding: utf-8 -*-
"""LQA Studio 常量、设置与工具函数。"""
import io
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np

if getattr(sys, "frozen", False):
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "LQA Studio"
APP_VER = "1.7.0"
SETTINGS_PATH = os.path.join(HERE, "settings.json")
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
FFMPEG = "ffmpeg"
SR = 48000


def default_settings():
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
        "langpack_db": os.path.normpath(os.path.join(
            HERE, "..", "..", "bot_1794293694328_6w9b2k", "workspace", "langpack", "langpack.db")),
        "feishu_token": "Txj2sKJY3hnzExtP0HTcpei9npd",
        "feishu_sheet": "dRvwfm",
        "feishu_col": "I",
        "beam_size": 5,
        "vad_filter": True,
        "win_w": 1000,
        "win_h": 680,
        "last_page": "shot",
        "ui_lang": "zh",
        "theme": "dark",
        "video_quality": "medium",
    }


def load_settings():
    s = default_settings()
    try:
        with io.open(SETTINGS_PATH, encoding="utf-8") as fh:
            s.update(json.load(fh))
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        with io.open(SETTINGS_PATH, "w", encoding="utf-8") as fh:
            json.dump(s, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass


def decode_16k(path, cancel=None):
    """解码成 16k 单声道 float32。传 cancel（Event）时可在解码中途真的停下。

    有 cancel 时先写临时文件再读，避免 stdout 管道写满把 ffmpeg 卡死。
    """
    if cancel is None:
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
                              "-f", "f32le", "-"], capture_output=True).stdout
        return np.frombuffer(raw, dtype="float32")
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".f32", prefix="lqa_dec_")
    os.close(fd)
    try:
        p = subprocess.Popen([FFMPEG, "-v", "error", "-y", "-i", path, "-ac", "1",
                              "-ar", "16000", "-f", "f32le", tmp],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while p.poll() is None:
            if cancel.is_set():
                try:
                    p.kill()
                except Exception:
                    pass
                break
            time.sleep(0.1)
        try:
            p.wait(timeout=5)
        except Exception:
            pass
        return np.fromfile(tmp, dtype="float32")
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def virtual_screen():
    import ctypes
    u = ctypes.windll.user32
    return (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
            u.GetSystemMetrics(78), u.GetSystemMetrics(79))


def enum_windows():
    """枚举可见窗口，返回 [(标题, (x, y, w, h))]，过滤最小化和过小的窗口。"""
    try:
        import win32gui
        out = []

        def cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not title or len(title) < 2:
                return
            x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)
            w, h = x2 - x1, y2 - y1
            if x1 <= -32000 or y1 <= -32000:
                return
            if w < 60 or h < 40:
                return
            out.append((title, (x1, y1, w, h)))

        win32gui.EnumWindows(cb, None)
        return out
    except Exception:
        return []


def _ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v).lstrip("vV").split("."))
    except Exception:
        return (0,)


def check_update(current_ver, repo="xindong/lqa-studio"):
    """检查 GitHub 最新 release，返回 (latest_tag, html_url) 或 None。"""
    import json as _json
    import subprocess as _sp
    import urllib.request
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
        latest = data.get("tag_name", "")
        html = data.get("html_url", "")
        if latest and _ver_tuple(latest) > _ver_tuple(current_ver):
            return latest, html
    except Exception:
        pass
    return None


def enum_monitors():
    """逐块枚举显示器：(x, y, w, h)，按 主屏优先 + 左上到右下 排序。"""
    rects = []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                    ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def _cb(_hmon, _hdc, lprc, _lparam):
            r = lprc.contents
            rects.append((int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)))
            return True

        user32.EnumDisplayMonitors(None, None, proc_t(_cb), 0)
    except Exception:
        return []
    rects = [r for r in rects if r[2] > 0 and r[3] > 0]
    # 主屏（包含原点）排第一，其余按 x、y 排，录屏下拉的顺序才稳定
    rects.sort(key=lambda r: (0 if (r[0] <= 0 < r[0] + r[2] and r[1] <= 0 < r[1] + r[3]) else 1,
                              r[0], r[1]))
    return rects


def grab_all():
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=True)


CLIP_TRIES = 4
CLIP_WAIT = 0.08


def _with_clipboard(fn, tries=CLIP_TRIES):
    """拿到剪贴板后执行 fn(win32clipboard)。

    Windows 上 Excel / 微信 / 远程桌面经常占着剪贴板，OpenClipboard 会直接报错；
    这不是「复制不了」，只是此刻抢不到，退避重试一下基本都能拿到。
    打开成功但读/写失败的（对方在中间抢回去了）同样重试。
    """
    import win32clipboard
    last = None
    for i in range(tries):
        try:
            win32clipboard.OpenClipboard()
        except Exception as e:
            last = e
            time.sleep(CLIP_WAIT * (i + 1))
            continue
        try:
            return fn(win32clipboard)
        except Exception as e:
            last = e
            time.sleep(CLIP_WAIT * (i + 1))
        finally:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass
    raise last if last is not None else OSError("clipboard busy")


def copy_image(img):
    try:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        dib = buf.getvalue()[14:]

        def _put(cb):
            cb.EmptyClipboard()
            cb.SetClipboardData(cb.CF_DIB, dib)
            return True

        return bool(_with_clipboard(_put))
    except Exception:
        return False


def copy_text(s):
    try:
        def _put(cb):
            cb.EmptyClipboard()
            cb.SetClipboardText(s)
            return True

        return bool(_with_clipboard(_put))
    except Exception:
        return False


def get_clipboard_text():
    """读剪贴板文本。占用多次抢不到或里面不是文本时返回 ""。"""
    try:
        def _get(cb):
            if not cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
                return ""
            return cb.GetClipboardData(cb.CF_UNICODETEXT) or ""

        return str(_with_clipboard(_get) or "")
    except Exception:
        return ""


def clean_path(text):
    """资源管理器「复制为路径」会带双引号，去空白、去引号、展开 ~。"""
    if not text:
        return ""
    p = text.strip().strip('"').strip("'").strip()
    if p.startswith("file:///"):
        p = p[8:].replace("/", "\\")
    return os.path.expanduser(p)


def shorten(path, maxlen=58):
    if not path or len(path) <= maxlen:
        return path or ""
    head = maxlen // 3
    tail = maxlen - head - 3
    return path[:head] + "..." + path[-tail:]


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


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%d B" % n if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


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


def normalize_quotes(s):
    s = (s or "").lower()
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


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


def dark_titlebar(root):
    """Win10/11 深色标题栏 + Win11 圆角，让窗口和深色界面连成一体。"""
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        for attr in (20, 19):
            val = ctypes.c_int(1)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
        val = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(val), ctypes.sizeof(val))  # DWMWA_WINDOW_CORNER_PREFERENCE
    except Exception:
        pass


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


# --------------------------------------------------------------------------- 全局热键
HOTKEY_BINDINGS = (
    (1, 0x2 | 0x1, 0x53),  # Ctrl+Alt+S  全屏截图
    (2, 0x2 | 0x1, 0x41),  # Ctrl+Alt+A  区域截图
    (3, 0x2 | 0x1, 0x54),  # Ctrl+Alt+T  延时截图
    (4, 0x2 | 0x1, 0x52),  # Ctrl+Alt+R  开始/停止录音
    (5, 0x2 | 0x1, 0x56),  # Ctrl+Alt+V  开始/停止录屏
)


def run_global_hotkeys(on_hotkey):
    """后台线程注册系统级热键（窗口失焦也可触发）。返回成功注册数。"""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    msg = wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
    ok = 0
    for hot_id, mods, vk in HOTKEY_BINDINGS:
        try:
            if user32.RegisterHotKey(None, hot_id, mods | 0x4000, vk):
                ok += 1
        except Exception:
            pass
    WM_HOTKEY = 0x0312
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            try:
                on_hotkey(msg.wParam)
            except Exception:
                pass
