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
