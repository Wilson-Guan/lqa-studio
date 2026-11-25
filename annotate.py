# -*- coding: utf-8 -*-
"""截图标注：自动元数据水印 + 问题框圈注。"""
import time

from PIL import Image, ImageDraw, ImageFont


def _font(size):
    size = max(8, int(size))
    for name in ("segoeui.ttf", "arial.ttf",
                 "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
                 "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def watermark(img, module=""):
    """在截图底部加信息条：时间戳 + 模块名 + 尺寸。返回新图。"""
    img = img.convert("RGB")
    w, h = img.size
    bar_h = max(22, int(h * 0.028))
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    text = stamp
    if module:
        text += " · " + module
    text += " · %dx%d" % (w, h)
    draw = ImageDraw.Draw(img)
    font = _font(bar_h - 8)
    pad = 4
    draw.rectangle([0, h - bar_h, w, h], fill=(22, 22, 26))
    draw.text((pad, h - bar_h + (bar_h - font.size) // 2), text,
              fill=(238, 238, 240), font=font)
    return img


def highlight_boxes(img, boxes, color=(235, 72, 72), width=3):
    """在图上画矩形框。boxes=[(x, y, w, h)]（像素坐标）。返回新图。"""
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    for x, y, bw, bh in boxes:
        draw.rectangle([x, y, x + bw, y + bh], outline=color, width=width)
    return img


def ocr_lines(path, langs="eng+chi_sim"):
    """tesseract TSV 提取文本行（含坐标）。返回 [(x, y, w, h, text)]。"""
    import csv
    import io
    import subprocess
    r = subprocess.run(["tesseract", path, "stdout", "-l", langs, "tsv"],
                       capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = []
    for row in csv.DictReader(io.StringIO(r.stdout), delimiter="\t"):
        try:
            txt = (row.get("text") or "").strip()
            if not txt or int(row.get("level", 0)) != 4:
                continue
            x, y = int(row["left"]), int(row["top"])
            w, h = int(row["width"]), int(row["height"])
            lines.append((x, y, w, h, txt))
        except Exception:
            continue
    return lines


def annotate_suspicious(img, path, terms, langs="eng+chi_sim"):
    """OCR + 术语比对：对可疑行画红框。返回 (新图, 可疑行数, 明细列表)。"""
    from terminology import check_terms
    lines = ocr_lines(path, langs)
    boxes = []
    details = []
    for x, y, w, h, txt in lines:
        res = check_terms(txt, terms)
        sus = [(wd, zh) for wd, st, zh in res if st == "可疑"]
        if sus:
            boxes.append((x, y, w, h))
            details.append((txt, sus))
    img = highlight_boxes(img, boxes) if boxes else img.convert("RGB")
    return img, len(boxes), details


def diff_images(img1, img2, threshold=30):
    """两张截图差异高亮：灰度差分 + 阈值，差异处标红（改版前后/粗略布局对比）。"""
    from PIL import Image, ImageChops, ImageOps
    a = img1.convert("RGB")
    b = img2.convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
    ga = ImageOps.grayscale(a)
    gb = ImageOps.grayscale(b)
    diff = ImageChops.difference(ga, gb)
    mask = diff.point(lambda p: 255 if p > threshold else 0)
    red = Image.new("RGB", a.size, (255, 60, 60))
    return Image.composite(red, a, mask)
