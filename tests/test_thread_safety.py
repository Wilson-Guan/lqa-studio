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
