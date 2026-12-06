import tkinter as tk
from tkinter import font as tkfont

import pytest

from theme import DARK, LIGHT, T


SPACIOUS_SCREEN = (3840, 2160)
SHORT_SCREEN = (2560, 1440)
PAGES = ("shot", "audio", "screen", "text", "lang", "history", "settings", "about")


def settle(root):
    for _ in range(3):
        root.update_idletasks()
        root.update()


def assert_in_window(widget, root, label):
    assert widget.winfo_ismapped(), (label, str(widget))
    width, height = widget.winfo_width(), widget.winfo_height()
    left = widget.winfo_rootx() - root.winfo_rootx()
    top = widget.winfo_rooty() - root.winfo_rooty()
    assert min(width, height) > 1, (label, str(widget), width, height)
    assert 0 <= left <= root.winfo_width() - width, (label, str(widget), left, width)
    assert 0 <= top <= root.winfo_height() - height, (label, str(widget), top, height)


def assert_canvas_text_fits(canvas, label):
    width, height = canvas.winfo_width(), canvas.winfo_height()
    for item in canvas.find_all():
        if canvas.type(item) == "text":
            left, top, right, bottom = canvas.bbox(item)
            assert -2 <= left < right <= width + 2, (label, canvas.itemcget(item, "text"))
            assert -2 <= top < bottom <= height + 2, (label, canvas.itemcget(item, "text"))


def assert_scroll_reachable(studio, root, page, label):
    if page not in ("settings", "about"):
        return
    scroll = getattr(studio, "sc_" + page)
    start, end = scroll.canvas.yview()
    if not scroll.scrollable():
        assert (start, end) == pytest.approx((0, 1)), (label, start, end)
        return
    assert start == 0 and 0 < end < 1, (label, start, end)
    scroll.canvas.yview_moveto(1)
    settle(root)
    start, end = scroll.canvas.yview()
    assert start > 0 and end == pytest.approx(1), (label, start, end)
    scroll.canvas.yview_moveto(0)
    settle(root)


@pytest.mark.parametrize("lang", ("zh", "en", "ja", "ko"))
@pytest.mark.parametrize("edition", ("pro", "lite"))
@pytest.mark.parametrize("palette", ("light", "dark"))
@pytest.mark.parametrize(
    "display,expected_scale",
    ((SPACIOUS_SCREEN, 2.5), (SHORT_SCREEN, 1.68)),
    ids=("full-250", "capped-168"),
)
def test_app_scale_min_window(monkeypatch, tmp_path, request, lang, edition, palette,
                              display, expected_scale):
    import i18n
    import lqa_studio as app
    import utils

    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")

    saved_lang, saved_dark = i18n.get_lang(), T.bg == DARK["bg"]
    saved_scale = T.scale
    saved_tk_scale = root.tk.call("tk", "scaling")
    root.withdraw()
    root.maxsize(*display)
    settings = dict(utils.default_settings(), ui_lang=lang, ui_scale="2.5", mode=edition,
                    theme=palette, onboarded=True, out_root=str(tmp_path / "out"))
    monkeypatch.setattr(app, "load_settings", lambda: settings.copy())
    monkeypatch.setattr(app, "save_settings", lambda _settings: True)
    monkeypatch.setattr(app, "virtual_screen", lambda: (0, 0, *display))
    monkeypatch.setattr(app, "enum_monitors", lambda: [(0, 0, *display)])
    monkeypatch.setattr(app, "enum_windows", lambda: [])
    monkeypatch.setattr(app, "run_global_hotkeys", lambda *args: None)
    for method in ("_prewarm_encoder", "_list_endpoints", "_check_update",
                   "_about_env_async", "_schedule_gallery"):
        monkeypatch.setattr(app.Studio, method, lambda self: None)

    callbacks = []
    root.report_callback_exception = lambda *error: callbacks.append(error)
    try:
        T.apply(palette)
        assert app.apply_ui_scale(root, settings["ui_scale"]) == expected_scale
        app.apply_ttk_style(root)
        studio = app.Studio(root)
        expected_cap = None if expected_scale == 2.5 else ("2.5", expected_scale)
        assert root._ui_scale_capped == expected_cap
        assert T.scale == expected_scale
        assert float(root.tk.call("tk", "scaling")) == pytest.approx(
            app.TK_SCALING_BASE * expected_scale, rel=0.02)
        assert studio.st["theme"] == palette
        assert T.bg == (LIGHT if palette == "light" else DARK)["bg"]
        assert studio.is_lite == (edition == "lite")
        assert i18n.get_lang() == lang
        pages = tuple(key for key in PAGES if edition == "pro" or key != "lang")
        assert tuple(studio.pages) == tuple(studio.nav) == pages

        min_width, min_height = root.minsize()
        min_design_height = 660 if edition == "lite" else 700
        assert (min_width, min_height) == (int(1000 * expected_scale),
                                          int(min_design_height * expected_scale))
        root.geometry(f"{min_width}x{min_height}+0+0")
        root.deiconify()
        studio.select("about")
        settle(root)

        evidence = request.config.pluginmanager.get_plugin("lqa_scale_evidence")
        for page in pages:
            button = studio.nav[page]
            button.event_generate("<Button-1>", x=button.winfo_width() // 2,
                                  y=button.winfo_height() // 2)
            settle(root)
            label = f"{edition}/{lang}/{palette}/{page} at {expected_scale:.0%}"
            assert studio.cur == page and button._active, label
            assert (root.winfo_width(), root.winfo_height()) == (min_width, min_height), label
            assert studio.lb_title.cget("text") == app.t("title_" + page), label
            assert sum(frame.winfo_ismapped() for frame in studio.pages.values()) == 1, label
            for control in (studio.pages[page], button, studio.lb_title, studio.lb_sub, studio.lb_status):
                assert_in_window(control, root, label)
            for title in (studio.lb_title, studio.lb_sub):
                face = tkfont.Font(root=root, font=title.cget("font"))
                assert face.measure(title.cget("text")) <= title.winfo_width(), label
            assert_canvas_text_fits(button, label)
            assert_scroll_reachable(studio, root, page, label)
            assert not callbacks, (label, callbacks)
            if evidence is not None:
                evidence.capture(studio, root, page, lang, edition, palette, display)
    finally:
        for timer in root.tk.splitlist(root.tk.call("after", "info")):
            root.tk.call("after", "cancel", timer)
        root.tk.call("tk", "scaling", saved_tk_scale)
        root.destroy()
        i18n.set_lang(saved_lang)
        T.apply("dark" if saved_dark else "light")
        T.set_scale(saved_scale)
