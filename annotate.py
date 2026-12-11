# -*- coding: utf-8 -*-
"""截图标注：自动元数据水印 + 问题框圈注。"""
import time

from PIL import ImageDraw, ImageFont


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


def _text_w(draw, text, font):
    """文字宽度；旧版 Pillow 没有 textlength 就退回 textbbox。"""
    try:
        return draw.textlength(text, font=font)
    except Exception:
        try:
            box = draw.textbbox((0, 0), text, font=font)
            return box[2] - box[0]
        except Exception:
            return len(text) * 6


def _fit_font(draw, text, size, max_w, min_size=8):
    """把字号缩到能放进 max_w；最小字号仍放不下就截断加省略号。

    截图常被裁成窄条（对话框、道具提示），信息条原来固定按屏高定字号，
    窄图上后半段「· 模块 · 尺寸」直接被画出边界，等于水印缺一半信息。
    """
    size = max(int(min_size), int(size))
    while size > min_size:
        font = _font(size)
        if _text_w(draw, text, font) <= max_w:
            return font, text
        size -= 1
    font = _font(min_size)
    if _text_w(draw, text, font) <= max_w:
        return font, text
    trimmed = text
    while trimmed and _text_w(draw, trimmed + "…", font) > max_w:
        trimmed = trimmed[:-1]
    return font, (trimmed + "…") if trimmed else text[:1]


def watermark(img, module=""):
    """在截图底部加信息条：时间戳 + 模块名 + 尺寸。返回新图。

    窄图上自动缩字号、必要时截断，保证「时间戳」这段一定看得见。
    """
    img = img.convert("RGB")
    w, h = img.size
    bar_h = max(22, int(h * 0.028))
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    text = stamp
    if module:
        text += " · " + module
    text += " · %dx%d" % (w, h)
    draw = ImageDraw.Draw(img, "RGB")
    pad = 4
    font, text = _fit_font(draw, text, bar_h - 8, max(8, w - pad * 2))
    draw.rectangle([0, h - bar_h, w, h], fill=(22, 22, 26))
    try:
        box = draw.textbbox((0, 0), text, font=font)
        text_h = box[3] - box[1]
    except Exception:
        text_h = getattr(font, "size", bar_h - 8)
    draw.text((pad, h - bar_h + (bar_h - text_h) // 2), text,
              fill=(238, 238, 240), font=font)
    return img


def highlight_boxes(img, boxes, color=(235, 72, 72), width=3):
    """在图上画矩形框。boxes=[(x, y, w, h)]（像素坐标）。返回新图。"""
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    for x, y, bw, bh in boxes:
        draw.rectangle([x, y, x + bw, y + bh], outline=color, width=width)
    return img


def apply_marks(img, marks, color=(235, 72, 72), width=3, mask_color=(14, 14, 16)):
    """按标注列表画图：`box` 描红框，`mask` 整块涂黑（盖住客户名/ID 这类不能外传的字）。

    marks 里每一项是 (x, y, w, h) 或 (x, y, w, h, kind)；不写 kind 的按 `box` 处理，
    早期会话存下来的四元组照样能画。
    """
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    for mark in marks:
        if len(mark) >= 5:
            x, y, bw, bh, kind = mark[:5]
        else:
            x, y, bw, bh = mark[:4]
            kind = "box"
        if str(kind).lower() == "mask":
            # 不留边：留边正好把字露出来，等于没盖
            draw.rectangle([x, y, x + bw, y + bh], fill=mask_color)
        else:
            draw.rectangle([x, y, x + bw, y + bh], outline=color, width=width)
    return img


def ocr_lines(path, langs="eng+chi_sim"):
    """tesseract TSV 提取文本行（含坐标）。返回 [(x, y, w, h, text)]。

    注意：很多 tesseract 构建的 level=4（行）行里 `text` 是空的，文字在
    level=5（词）行上。原来只取 level=4 且 text 非空 → 永远返回 0 行，
    「判读圈注」等于完全没生效。这里按 block/par/line 把词拼回行。
    """
    import csv
    import io as _io
    from osutil import run_hidden
    r = run_hidden(["tesseract", path, "stdout", "-l", langs, "tsv"],
                   capture_output=True, text=True, encoding="utf-8", timeout=180)
    rows = list(csv.DictReader(_io.StringIO(r.stdout or ""), delimiter="	"))
    order, groups = [], {}
    for row in rows:
        try:
            level = int(row.get("level") or 0)
        except Exception:
            continue
        if level not in (4, 5):
            continue
        key = (row.get("block_num"), row.get("par_num"), row.get("line_num"))
        try:
            bx, by = int(row["left"]), int(row["top"])
            bw, bh = int(row["width"]), int(row["height"])
        except Exception:
            continue
        g = groups.get(key)
        if g is None:
            g = [bx, by, bw, bh, []]
            groups[key] = g
            order.append(key)
        elif level == 4:          # 行框优先用 line 级的整体坐标
            g[0], g[1], g[2], g[3] = bx, by, bw, bh
        txt = (row.get("text") or "").strip()
        if level == 5 and txt:
            g[4].append(txt)
            x1 = max(g[0] + g[2], bx + bw)
            y1 = max(g[1] + g[3], by + bh)
            g[0], g[1] = min(g[0], bx), min(g[1], by)
            g[2], g[3] = x1 - g[0], y1 - g[1]
    out = []
    for key in order:
        x, y, w, h, words = groups[key]
        text = " ".join(words).strip()
        if text:
            out.append((x, y, w, h, text))
    return out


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


def fit_into(img, size, bg=(24, 24, 28)):
    """把图等比缩到 size 之内并居中贴到 size 的画布上（不变形、不裁切）。

    两图分辨率不同（1080p 与 1440p 各抓一张是常见情况）时，直接 `resize` 会
    把长宽比一起拉弯：同一块 UI 在两图里对不上位置，差异图看起来「全变了」。
    """
    from PIL import Image
    img = img.convert("RGB")
    bw, bh = img.size
    tw, th = size
    if bw <= 0 or bh <= 0 or tw <= 0 or th <= 0:
        return Image.new("RGB", size, bg)
    scale = min(float(tw) / bw, float(th) / bh)
    nw, nh = max(1, int(round(bw * scale))), max(1, int(round(bh * scale)))
    canvas = Image.new("RGB", size, bg)
    canvas.paste(img.resize((nw, nh), Image.LANCZOS), ((tw - nw) // 2, (th - nh) // 2))
    return canvas


def diff_images(img1, img2, threshold=30):
    """两张截图差异高亮：灰度差分 + 阈值，差异处标红（改版前后/粗略布局对比）。"""
    from PIL import Image, ImageChops, ImageOps
    a = img1.convert("RGB")
    b = img2.convert("RGB")
    if a.size != b.size:
        # 留边用原图左上角的底色：底色统一时边缘不会凭空多出一圈「差异」
        b = fit_into(b, a.size, bg=a.getpixel((0, 0)))
    ga = ImageOps.grayscale(a)
    gb = ImageOps.grayscale(b)
    diff = ImageChops.difference(ga, gb)
    mask = diff.point(lambda p: 255 if p > threshold else 0)
    red = Image.new("RGB", a.size, (255, 60, 60))
    return Image.composite(red, a, mask)
