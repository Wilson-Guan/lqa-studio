# -*- coding: utf-8 -*-
"""annotate.ocr_lines：把 tesseract TSV 正确还原成「文本行」。

坑：很多 tesseract 构建里 level=4（行）的 `text` 是空的，文字挂在 level=5（词）上。
原来只取「level==4 且 text 非空」，结果永远是 0 行——「判读圈注」实际没生效。
"""
import annotate

HEADER = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
          "left\ttop\twidth\theight\tconf\ttext")


def _tsv(*rows):
    return HEADER + "\n" + "\n".join(rows) + "\n"


class _R:
    def __init__(self, stdout):
        self.returncode = 0
        self.stdout = stdout
        self.stderr = ""


def test_groups_words_into_lines(monkeypatch):
    stdout = _tsv(
        "4\t1\t1\t1\t1\t0\t10\t20\t200\t30\t-1\t",       # 行：text 为空
        "5\t1\t1\t1\t1\t1\t10\t20\t60\t30\t90\tMuseum",
        "5\t1\t1\t1\t1\t2\t80\t20\t120\t30\t90\tof Finance",
        "4\t1\t1\t1\t2\t0\t10\t60\t120\t30\t-1\t",
        "5\t1\t1\t1\t2\t1\t10\t60\t120\t30\t90\tGold",
        "1\t1\t0\t0\t0\t0\t0\t0\t800\t600\t-1\t",       # 页面级，忽略
    )
    monkeypatch.setattr("osutil.run_hidden", lambda *a, **k: _R(stdout))
    lines = annotate.ocr_lines("shot.png")
    assert len(lines) == 2
    x, y, w, h, text = lines[0]
    assert text == "Museum of Finance"
    assert (x, y) == (10, 20)
    assert lines[1][4] == "Gold"


def test_synthesises_line_when_no_line_row(monkeypatch):
    stdout = _tsv(
        "5\t1\t2\t1\t1\t1\t30\t40\t50\t20\t88\tKnight",
        "5\t1\t2\t1\t1\t2\t90\t40\t60\t20\t88\tCommander",
    )
    monkeypatch.setattr("osutil.run_hidden", lambda *a, **k: _R(stdout))
    lines = annotate.ocr_lines("shot.png")
    assert len(lines) == 1
    x, y, w, h, text = lines[0]
    assert text == "Knight Commander"
    assert x == 30 and y == 40 and w == 120 and h == 20


def test_bad_rows_do_not_crash(monkeypatch):
    stdout = _tsv(
        "4\tx\tx\tx\tx\t0\tleft\t0\t0\t0\t-1\t",
        "5\t1\t1\t1\t1\t1\t10\t10\t10\t10\t90\tok",
    )
    monkeypatch.setattr("osutil.run_hidden", lambda *a, **k: _R(stdout))
    lines = annotate.ocr_lines("shot.png")
    assert [l[4] for l in lines] == ["ok"]


def test_empty_output(monkeypatch):
    monkeypatch.setattr("osutil.run_hidden", lambda *a, **k: _R(""))
    assert annotate.ocr_lines("shot.png") == []


def test_highlight_boxes_returns_new_image_no_mutation():
    from PIL import Image

    img = Image.new("RGB", (60, 40), (0, 0, 0))
    out = annotate.highlight_boxes(img, [(10, 10, 20, 10)])
    assert out.size == (60, 40)
    # 框内像素应被画上颜色
    assert out.getpixel((10, 10)) != (0, 0, 0)


def test_watermark_text_fits_narrow_screenshot():
    """窄截图（对话框/道具提示）上的信息条不能画到边界外。"""
    from PIL import Image, ImageDraw
    import annotate

    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    long_text = "2026-12-04 12:00:00 · 截图 · 1920x1080"
    font, text = annotate._fit_font(draw, long_text, 20, 300)
    assert annotate._text_w(draw, text, font) <= 300
    assert text.startswith("2026-12-04"), "时间戳这段必须保留"

    # 极窄：缩到最小字号仍放不下 → 截断 + 省略号，宽度仍受控
    font2, text2 = annotate._fit_font(draw, long_text, 20, 120)
    assert annotate._text_w(draw, text2, font2) <= 120
    assert text2.endswith("…")

    # 放得下时不该缩小/截断
    font3, text3 = annotate._fit_font(draw, "ok", 18, 300)
    assert (text3, getattr(font3, "size", 18)) == ("ok", 18)


def test_watermark_keeps_bar_inside_image_width():
    from PIL import Image
    import annotate

    img = Image.new("RGB", (150, 120), (10, 10, 12))
    out = annotate.watermark(img, "截图")
    assert out.size == (150, 120)
    # 信息条不透明；文字必须止于右边界之内（最右两列只应该有底色）
    px = out.load()
    bar_y = 120 - 1
    for x in (148, 149):
        assert px[x, bar_y] == (22, 22, 26), "文字画到边界外了：x=%d" % x


def test_fit_into_keeps_aspect_ratio_and_centers():
    """两图分辨率不同时不能拉伸：等比缩放 + 居中留边。"""
    from PIL import Image
    import annotate

    src = Image.new("RGB", (400, 200), (60, 60, 60))     # 2:1
    out = annotate.fit_into(src, (400, 400), bg=(24, 24, 28))
    assert out.size == (400, 400)
    px = out.load()
    assert px[200, 10] == (24, 24, 28), "上边应留边"
    assert px[200, 200] == (60, 60, 60), "中间应是原图"
    assert px[200, 390] == (24, 24, 28), "下边应留边"


def test_diff_images_with_different_sizes_does_not_flag_everything():
    """同样的纯色画面，只是分辨率不同：不该整张标红（拉伸会整片误报）。"""
    from PIL import Image
    import annotate

    a = Image.new("RGB", (800, 450), (40, 40, 40))
    b = Image.new("RGB", (400, 225), (40, 40, 40))
    out = annotate.diff_images(a, b)
    assert out.size == a.size
    px = out.load()
    for xy in ((400, 225), (10, 10), (790, 440)):
        assert px[xy] == (40, 40, 40), "纯色同画面却标红了：%r" % (xy,)


def test_diff_images_flags_real_change_at_different_sizes():
    from PIL import Image, ImageDraw
    import annotate

    a = Image.new("RGB", (800, 450), (40, 40, 40))
    b = Image.new("RGB", (800, 450), (40, 40, 40))
    d = ImageDraw.Draw(b)
    d.rectangle([100, 100, 300, 200], fill=(200, 200, 200))
    out = annotate.diff_images(a, b)
    px = out.load()
    assert px[200, 150] == (255, 60, 60), "改动处应标红"
    assert px[600, 400] == (40, 40, 40), "没改的地方不该标红"
