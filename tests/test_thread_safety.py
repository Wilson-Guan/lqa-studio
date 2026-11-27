# -*- coding: utf-8 -*-
"""静态检查：后台线程里不许碰 Tk 控件。

起因：OCR 在 `_ocr_worker`（线程）里读 `cb_ocr_lang.get()`，每次必抛
`RuntimeError: main thread is not in main loop`；录音流水线与自动更新收尾也
各有一处。这类错误只在运行期炸、pytest 抓不到，用 AST 扫一遍最省事。
"""
import ast
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "lqa_studio.py")

# Tk 控件/窗口的典型方法：在线程里调用都不安全
TK_METHODS = {
    "get", "set", "configure", "config", "cget", "insert", "delete", "see",
    "curselection", "selection_set", "selection_clear", "index", "itemconfigure",
    "winfo_height", "winfo_width", "winfo_exists", "winfo_rootx", "yview", "xview",
    "after", "after_idle", "update", "update_idletasks", "focus_set", "icursor",
    "place", "pack", "pack_forget", "destroy", "lift", "bind", "event_generate",
    "tk_popup", "grab_release",
}
# self.st 是普通 dict、self.q 是队列，线程里用是安全的
SAFE_RECEIVERS = {"st", "q", "_endpoints", "_wm", "_gal_paths", "video", "cap"}


def _tree():
    with io.open(TARGET, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def test_no_tk_calls_inside_thread_targets():
    tree = _tree()
    targets = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "Thread":
            for kw in node.keywords:
                if kw.arg == "target":
                    v = kw.value
                    if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name)                             and v.value.id == "self":
                        targets.add(v.attr)
                    elif isinstance(v, ast.Name):
                        targets.add(v.id)
    assert targets, "没找到线程目标，检查脚本是否失效"

    funcs = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef):
                    funcs[fn.name] = fn
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            funcs[node.name] = node

    problems = {}
    for name in sorted(targets):
        fn = funcs.get(name)
        if fn is None:
            continue
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                method, recv = sub.func.attr, sub.func.value
                if method not in TK_METHODS:
                    continue
                if (isinstance(recv, ast.Attribute) and isinstance(recv.value, ast.Name)
                        and recv.value.id == "self" and recv.attr not in SAFE_RECEIVERS):
                    problems.setdefault(name, []).append(
                        "%d: self.%s.%s" % (sub.lineno, recv.attr, method))
    assert not problems, "线程里有 Tk 调用，会抛 main thread is not in main loop: %r" % problems


def _class_methods(tree):
    funcs = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef):
                    funcs[fn.name] = fn
    return funcs


def _touches_tk(fn):
    """这个方法体内是否直接对控件调用了 Tk 方法（self.<控件>.<方法>）。"""
    for sub in ast.walk(fn):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            recv = sub.func.value
            if (sub.func.attr in TK_METHODS
                    and isinstance(recv, ast.Attribute)
                    and isinstance(recv.value, ast.Name)
                    and recv.value.id == "self"
                    and recv.attr not in SAFE_RECEIVERS):
                return True
    return False


def test_thread_targets_do_not_call_widget_touching_helpers():
    """线程里调用「自身会碰控件」的方法同样不安全。

    起因：`_annotate_worker`（线程）里调 `self._load_gallery()` / `self._show_gal()`。
    它们内部操作画廊控件，于是每次圈注都会抛 main thread is not in main loop ——
    图存出来了、界面却没刷新。第一条用例只看直接调用，看不到这一层。
    """
    tree = _tree()
    targets = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "Thread":
            for kw in node.keywords:
                if kw.arg == "target":
                    v = kw.value
                    if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) \
                            and v.value.id == "self":
                        targets.add(v.attr)
                    elif isinstance(v, ast.Name):
                        targets.add(v.id)
    assert targets, "没找到线程目标，检查脚本是否失效"

    funcs = _class_methods(tree)
    widget_helpers = {name for name, fn in funcs.items() if _touches_tk(fn)}
    assert widget_helpers, "没识别出会碰控件的方法，检查扫描规则"

    problems = {}
    for name in sorted(targets):
        fn = funcs.get(name)
        if fn is None:
            continue
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                recv = sub.func.value
                if (isinstance(recv, ast.Name) and recv.id == "self"
                        and sub.func.attr in widget_helpers):
                    problems.setdefault(name, []).append(
                        "%d: self.%s()" % (sub.lineno, sub.func.attr))
    assert not problems, (
        "线程里调用了会碰控件的方法，会抛 main thread is not in main loop"
        "（改成 self.q.put(...) 交给主线程）：%r" % problems)
