# -*- coding: utf-8 -*-
"""平台抽象层：Windows / Mac 的平台相关操作。

Windows 实现与历史行为完全一致；Mac 分支为后续跨端预留（录屏/录音/窗口枚举等
在 Mac 上需分别用 avfoundation / Quartz / CoreAudio 实现，此处先给等价占位）。
"""
import io
import os
import subprocess
import sys
import time

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0


def _hidden_kw(kw):
    """打包成 --windowed 的 exe 后，每次起 ffmpeg/tesseract 都会闪一下黑框。"""
    if IS_WIN and NO_WINDOW and "creationflags" not in kw:
        kw = dict(kw)
        kw["creationflags"] = NO_WINDOW
    return kw


def run_hidden(cmd, **kw):
    """subprocess.run 的静默版本（Windows 下不弹控制台窗口）。"""
    return subprocess.run(cmd, **_hidden_kw(kw))


def popen_hidden(cmd, **kw):
    """subprocess.Popen 的静默版本。"""
    return subprocess.Popen(cmd, **_hidden_kw(kw))


def publish_new_file(staged, target):
    """同文件系统发布完整文件，不覆盖目标；调用方清理临时路径。"""
    if IS_WIN:
        os.rename(staged, target)
    else:
        os.link(staged, target)


def _external_open_blocked():
    """测试/批处理里禁止真的弹窗口（资源管理器、Finder、浏览器）。

    设 `LQA_STUDIO_NO_OPEN=1` 即可。pytest 的 conftest 会给每个用例打开它——
    否则像诊断包导出这种「打包完自动定位文件」的流程，每次跑测试都会在桌面上
    留一个资源管理器窗口。
    """
    return os.environ.get("LQA_STUDIO_NO_OPEN") == "1"


def _volume_root(path):
    """路径所在「卷」的根：Windows 是盘符/UNC 共享，macOS 外接盘是 /Volumes/<名字>。

    用来区分「文件被删了」和「整块盘不在」：后者 stat 同样报不存在，
    但盘根也一起 stat 不到。
    """
    try:
        abspath = os.path.abspath(path)
    except (OSError, ValueError):
        return ""
    drive, rest = os.path.splitdrive(abspath)
    if drive:
        sep = "\\" if IS_WIN else os.sep
        return drive.rstrip("\\/") + sep
    if rest.startswith(os.sep + "Volumes" + os.sep):
        parts = rest.strip(os.sep).split(os.sep)
        if len(parts) >= 2 and parts[0] == "Volumes":
            return os.sep + parts[0] + os.sep + parts[1]
    return ""


def is_path_confirmed_missing(path):
    """只有明确的文件或目录不存在才算失效；权限、共享盘故障、整块盘不在都不算。

    U 盘拔掉、映射的网络盘断开时，路径同样 stat 不到，但那不是文件被删：
    这时若判成失效，「清理失效」会把好好的索引记录一起清掉。
    """
    try:
        os.stat(path)
    except FileNotFoundError as error:
        if getattr(error, "winerror", None) not in (None, 2, 3):
            return False
        root = _volume_root(path)
        if root:
            try:
                os.stat(root)
            except (OSError, ValueError):
                return False        # 盘/共享/外接卷不在：不代表文件没了
        return True
    except (OSError, ValueError):
        return False
    return False


def open_path(path):
    """用系统默认程序打开文件/目录。返回是否真的发出去了。

    返回 False 时界面要说话：文件被移走/删掉时 `os.startfile` 会抛异常，
    以前整段吞掉，用户点了「打开」什么都不会发生。
    """
    if _external_open_blocked():
        return True          # 测试/批处理里主动拦下，不算失败
    try:
        if IS_WIN:
            os.startfile(path)
        else:
            subprocess.Popen(["open", path])
        return True
    except Exception:
        return False


def reveal_in_folder(path):
    """在文件管理器里定位这个文件（Windows 资源管理器、Mac Finder）。返回是否成功。"""
    if _external_open_blocked():
        return True
    try:
        if IS_WIN:
            subprocess.Popen(["explorer", "/select,%s" % os.path.normpath(path)])
            return True
        if IS_MAC:
            subprocess.Popen(["open", "-R", path])
            return True
        return open_path(os.path.dirname(path) or ".")
    except Exception:
        return open_path(os.path.dirname(path) or ".")


# --------------------------------------------------------------------------- 单实例
_INSTANCE_MUTEX = None
ERROR_ALREADY_EXISTS = 183


def claim_single_instance(name="LQAStudio"):
    """拿一个命名互斥体；已有实例在跑就返回 False。

    两个实例同时跑会：全局热键只有先来的能注册、settings.json 被后关的覆盖、
    两路录制抢 CPU。拿不到互斥体（权限/平台不支持）时当可用，不把用户挡在外面。
    """
    global _INSTANCE_MUTEX
    if not IS_WIN:
        return True
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        handle = k32.CreateMutexW(None, False, "Local\\%s" % name)
        if not handle:
            return True
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            try:
                k32.CloseHandle(ctypes.c_void_p(handle))
            except Exception:
                pass
            return False
        _INSTANCE_MUTEX = handle
        return True
    except Exception:
        return True


def activate_window(title):
    """把已经存在的同名窗口提到前面（单实例时的礼貌做法）。"""
    if not IS_WIN:
        return False
    try:
        import ctypes
        u = ctypes.windll.user32
        hwnd = u.FindWindowW(None, title)
        if not hwnd:
            return False
        u.ShowWindow(hwnd, 9)          # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def message_box(title, text):
    """不依赖 tkinter 的原生提示框（还没建窗口时用）。"""
    try:
        import ctypes
        if IS_WIN:
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)  # MB_ICONINFORMATION
            return True
    except Exception:
        pass
    try:
        print("%s: %s" % (title, text))
    except Exception:
        pass
    return False


def screen_scale():
    """Retina 缩放因子（逻辑点 → 物理像素）。非 Mac 返回 1.0。"""
    if IS_MAC:
        try:
            import Quartz
            did = Quartz.CGMainDisplayID()
            w = int(Quartz.CGDisplayBounds(did).size.width)
            pw = int(Quartz.CGDisplayPixelsWide(did))
            if w > 0 and pw > 0:
                return float(pw) / float(w)
        except Exception:
            pass
    return 1.0


def virtual_screen():
    """虚拟桌面 (x, y, w, h)，统一为物理像素。"""
    if IS_WIN:
        import ctypes
        u = ctypes.windll.user32
        return (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
                u.GetSystemMetrics(78), u.GetSystemMetrics(79))
    try:
        import Quartz
        m = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        scale = screen_scale()
        return (0, 0, int(m.size.width * scale), int(m.size.height * scale))
    except Exception:
        return (0, 0, 1440, 900)


def foreground_window_title():
    """当前前台窗口标题（含应用名），拿不到返回空串。

    截图报告里带上「窗口：xxx」，测试员写 bug 单时不用再自己回忆在哪个界面。
    """
    if IS_WIN:
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return ""
            title = win32gui.GetWindowText(hwnd) or ""
            return title.strip()
        except Exception:
            return ""
    if IS_MAC:
        try:
            import subprocess
            out = subprocess.run(
                ["osascript", "-e",
                 'tell application "System Events" to get name of first process whose frontmost is true'],
                capture_output=True, text=True, timeout=5)
            return (out.stdout or "").strip()
        except Exception:
            return ""
    return ""


def enum_windows():
    """枚举可见窗口 [(标题, (x, y, w, h))]，过滤最小化、过小和系统覆盖层窗口。"""
    # 系统覆盖层/悬浮窗：选它会截到透明层而不是真窗口
    _SKIP_WORDS = ("overlay", "default", "progman", "workerw", "shell_traywnd",
                   "nvoglv", "msctfime", "tooltips_class32",
                   "text input application", "输入法", "ime window")

    def _is_noise(title):
        low = (title or "").lower()
        if not low or len(low) < 2:
            return True
        return any(wd in low for wd in _SKIP_WORDS)

    if IS_WIN:
        try:
            import win32gui
            out = []

            def cb(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd)
                if _is_noise(title):
                    return
                # 工具窗口/无激活窗口通常是悬浮层，不当截图目标
                try:
                    ex = win32gui.GetWindowLong(hwnd, -20)  # GWL_EXSTYLE
                    if ex & 0x00000080:  # WS_EX_TOOLWINDOW
                        return
                    if ex & 0x00080000:  # WS_EX_LAYERED（透明覆盖层常见）
                        return
                except Exception:
                    pass
                x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)
                w, h = x2 - x1, y2 - y1
                if x1 <= -32000 or y1 <= -32000:
                    return
                if w < 120 or h < 80:
                    return
                out.append((title, (x1, y1, w, h)))

            win32gui.EnumWindows(cb, None)
            return out
        except Exception:
            return []
    # Mac：Quartz CGWindowListCopyWindowInfo（逻辑坐标 × scale = 像素，与截图一致）
    try:
        import Quartz
        scale = screen_scale()
        out = []
        opts = (Quartz.kCGWindowListOptionOnScreenOnly |
                Quartz.kCGWindowListExcludeDesktopElements)
        wins = Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID)
        for w in wins:
            name = w.get(Quartz.kCGWindowName, "") or ""
            if _is_noise(name):
                continue
            b = w.get(Quartz.kCGWindowBounds, {})
            x = int(b.get("X", 0) * scale)
            y = int(b.get("Y", 0) * scale)
            wd = int(b.get("Width", 0) * scale)
            ht = int(b.get("Height", 0) * scale)
            if wd < 60 or ht < 40:
                continue
            out.append((name, (x, y, wd, ht)))
        return out
    except Exception:
        return []


def enum_monitors():
    """逐块枚举显示器 (x, y, w, h)，主屏优先排序。"""
    if IS_WIN:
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
        rects.sort(key=lambda r: (0 if (r[0] <= 0 < r[0] + r[2] and r[1] <= 0 < r[1] + r[3]) else 1,
                                  r[0], r[1]))
        return rects
    # Mac：主屏
    vx, vy, vw, vh = virtual_screen()
    return [(0, 0, vw, vh)]


def grab_all():
    if IS_MAC:
        import tempfile
        from PIL import Image
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            subprocess.run(["screencapture", "-x", tmp], check=True, timeout=30)
            img = Image.open(tmp)
            img.load()
            return img
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=True)


CLIP_TRIES = 4
CLIP_WAIT = 0.08


def _with_clipboard(fn, tries=CLIP_TRIES):
    """Windows：拿到剪贴板后执行 fn(win32clipboard)，退避重试。"""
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
    if IS_WIN:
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
    # Mac：临时 PNG + osascript 写剪贴板
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.convert("RGB").save(tmp, "PNG")
        scpt = 'set the clipboard to (read (POSIX file "%s") as «class PNGf»)' % tmp
        subprocess.run(["osascript", "-e", scpt], capture_output=True, timeout=10)
        return True
    except Exception:
        return False
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def copy_text(s):
    if IS_WIN:
        try:
            def _put(cb):
                cb.EmptyClipboard()
                cb.SetClipboardText(s)
                return True

            return bool(_with_clipboard(_put))
        except Exception:
            return False
    # Mac：pbcopy
    try:
        p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
        p.communicate(s.encode("utf-8"))
        return p.returncode == 0
    except Exception:
        return False


def get_clipboard_text():
    """读剪贴板文本；失败返回空串。"""
    if IS_WIN:
        try:
            def _get(cb):
                if not cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
                    return ""
                return cb.GetClipboardData(cb.CF_UNICODETEXT) or ""

            return str(_with_clipboard(_get) or "")
        except Exception:
            return ""
    # Mac：pbpaste
    try:
        # 带超时：剪贴板服务偶尔卡住，主线程等它会整窗假死
        return subprocess.run(["pbpaste"], capture_output=True, text=True,
                              timeout=5).stdout
    except Exception:
        return ""


def dark_titlebar(root, dark=True):
    """Windows：标题栏深浅跟主题走，同时开 Win11 圆角；Mac 原生跟随系统，无需处理。"""
    if not IS_WIN:
        return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        flag = 1 if dark else 0
        for attr in (20, 19):
            val = ctypes.c_int(flag)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
        val = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(val), ctypes.sizeof(val))  # DWMWA_WINDOW_CORNER_PREFERENCE
    except Exception:
        pass


# --------------------------------------------------------------------------- 全局热键
HOTKEY_BINDINGS = (
    (1, 0x2 | 0x1, 0x53),  # Ctrl+Alt+S  全屏截图
    (2, 0x2 | 0x1, 0x41),  # Ctrl+Alt+A  区域截图
    (3, 0x2 | 0x1, 0x54),  # Ctrl+Alt+T  延时截图
    (4, 0x2 | 0x1, 0x52),  # Ctrl+Alt+R  开始/停止录音
    (5, 0x2 | 0x1, 0x56),  # Ctrl+Alt+V  开始/停止录屏
)


def _run_mac_hotkeys(on_hotkey, on_ready):
    """Mac 全局热键：pynput GlobalHotKeys（需要辅助功能权限）。"""
    try:
        from pynput import keyboard
    except Exception:
        if on_ready:
            try:
                on_ready(0, len(HOTKEY_BINDINGS))
            except Exception:
                pass
        return 0
    vk_map = {0x53: "s", 0x41: "a", 0x54: "t", 0x52: "r", 0x56: "v"}
    combos = {}
    for hot_id, _mods, vk in HOTKEY_BINDINGS:
        key = vk_map.get(vk)
        if key:
            combos["<ctrl>+<alt>+%s" % key] = hot_id
    if not combos:
        if on_ready:
            try:
                on_ready(0, len(HOTKEY_BINDINGS))
            except Exception:
                pass
        return 0
    try:
        hk = keyboard.GlobalHotKeys({
            combo: (lambda i=hid: on_hotkey(i)) for combo, hid in combos.items()
        })
        hk.start()
    except Exception:
        if on_ready:
            try:
                on_ready(0, len(HOTKEY_BINDINGS))
            except Exception:
                pass
        return 0
    if on_ready:
        try:
            on_ready(len(combos), len(HOTKEY_BINDINGS))
        except Exception:
            pass
    try:
        hk.wait()
    except Exception:
        pass
    return len(combos)


def run_global_hotkeys(on_hotkey, on_ready=None):
    """后台线程注册系统级热键（窗口失焦也可触发）。

    注册完成后通过 on_ready(成功数, 总数) 回报一次 —— 别的程序占着某个组合时
    RegisterHotKey 会静默失败，用户只会觉得「热键突然不管用」，得把数字说出来。
    """
    if IS_MAC:
        return _run_mac_hotkeys(on_hotkey, on_ready)
    if not IS_WIN:
        if on_ready:
            try:
                on_ready(0, len(HOTKEY_BINDINGS))
            except Exception:
                pass
        return 0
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
    if on_ready:
        try:
            on_ready(ok, len(HOTKEY_BINDINGS))
        except Exception:
            pass
    WM_HOTKEY = 0x0312
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            try:
                on_hotkey(msg.wParam)
            except Exception:
                pass


def run_click_recorder(on_click, stop_event):
    """后台轮询全局鼠标左键点击，回调 (相对秒数, x, y)。Windows only。"""
    if not IS_WIN:
        return
    import ctypes
    from ctypes import wintypes
    t0 = time.time()
    VK_LBUTTON = 0x01
    was_down = False
    while not stop_event.is_set():
        try:
            down = bool(ctypes.windll.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
        except Exception:
            down = False
        if down and not was_down:
            try:
                pt = wintypes.POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                on_click(time.time() - t0, pt.x, pt.y)
            except Exception:
                pass
        was_down = down
        time.sleep(0.01)
