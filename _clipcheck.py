# -*- coding: utf-8 -*-
"""在 1000x700 下扫全部页面：找出被裁的控件（请求宽/高 > 实际）。"""
import sys, os
import tkinter as tk
sys.path.insert(0, os.getcwd())
import utils, lqa_studio as L

L.load_settings = lambda: dict(utils.default_settings())
L.save_settings = lambda s: True
L.run_global_hotkeys = lambda *a, **k: 0
L.check_update = lambda *a, **k: {"ok": False, "error": "stub"}
L.quick_check = lambda: (True, [])
for name in ("_prewarm_encoder", "_list_endpoints", "_show_onboarding", "_update_root_size"):
    setattr(L.Studio, name, (lambda self: None))
L.Studio._deps = lambda self: ["x"]
L.Studio._load_gallery = lambda self: None

PAGES = ("shot", "audio", "screen", "text", "lang", "history", "settings", "about")

def walk(w, out):
    for c in w.winfo_children():
        out.append(c)
        walk(c, out)

def scan(app, root, tag):
    bad = []
    for page in PAGES:
        if page not in app.pages:
            continue
        app.select(page)
        for _ in range(8):
            root.update_idletasks(); root.update()
        ws = []
        walk(app.pages[page], ws)
        for w in ws:
            if not w.winfo_ismapped():
                continue
            try:
                rw, rh = w.winfo_reqwidth(), w.winfo_reqheight()
                aw, ah = w.winfo_width(), w.winfo_height()
            except Exception:
                continue
            if aw <= 1 or ah <= 1:
                continue
            if rw > aw + 2 and isinstance(w, (tk.Label, tk.Button, tk.Entry, tk.Canvas)):
                txt = ""
                try: txt = w.cget("text")
                except Exception: pass
                bad.append((page, w.winfo_class(), rw, aw, str(txt)[:28]))
    print("%s: %d 个横向被裁" % (tag, len(bad)))
    for row in bad[:25]:
        print("   %-9s %-8s req=%4d act=%4d %s" % row)
    return bad

root = tk.Tk()
app = L.Studio(root)
root.geometry("1000x700")
scan(app, root, sys.argv[1] if len(sys.argv) > 1 else "run")
root.destroy()
