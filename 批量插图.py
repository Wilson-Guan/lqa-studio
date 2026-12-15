#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批量把本地图片嵌进飞书表格单元格（Buglist 的 I 列 / 截图列）。

为什么不用插件：xd-feishu 插件只有「读浮动图」两个只读接口，没有单元格插图；
本机 lark-cli 的 `sheets +cells-set-image` 才有。lark-cli 已以「管威」user 身份授权，
能直接读写该表格（token 从设置读取）。

用法:
    python 批量插图.py mapping.tsv                # 每行: 行号<TAB>图片绝对路径
    python 批量插图.py mapping.tsv --dry-run      # 只打印将要做什么
    python 批量插图.py mapping.tsv --verify       # 写完整格回读确认 embed-image
    python 批量插图.py mapping.tsv --skip-existing # 已有图的格子跳过（中断后重跑）

mapping.tsv 例:
    95	D:\\shot\\a.png
    96	D:\\shot\\b.png

实测（2026-11-19）:
- 单格插图 ~0.7-1.5 s，插图后单元格里是 embed-image，宽度高度按原图记（不再缩放）。
- 清除用  lark-cli sheets +cells-clear --scope content --yes --range I95:I97
  （+cells-set 写空字符串会留一个空串，不是真清空）。
- 行高是 auto（1:360），插大图不会把行撑高，和主人原有 80-84 行的图表现一致。
"""
import subprocess
import sys
import json
import os

def _settings():
    try:
        from utils import load_settings
        return load_settings()
    except Exception:
        return {}


def column_from(cfg):
    """截图列也从设置读（和界面同一项）；非法值返回空串，调用方据此拒绝写入。

    以前写死 "I"：设置里改成别的列之后，界面按新列写、这个脚本还往 I 写，
    两边的图就分家了。列写错时往真实表格里写图很难擦，所以非干跑一律不写。
    """
    raw = str((cfg or {}).get("feishu_col") or "I").strip().upper()
    return raw if raw.isalpha() and len(raw) <= 2 else ""


# 表格 token / 页签 / 截图列从设置读，不写死在源码里（仓库是公开的）
_CFG = _settings()
TOKEN = str(_CFG.get("feishu_token") or "")
SHEET = str(_CFG.get("feishu_sheet") or "")
COL = column_from(_CFG) or "I"
COL_VALID = bool(column_from(_CFG))
CLI_TIMEOUT = 120      # 秒：单格插图超过这个时间基本就是卡住，不无限等


def run(args):
    # Windows 下 lark-cli 只有 .cmd 垫片，subprocess 直接找 exe 会 WinError 2，走 shell
    cmd = "lark-cli " + " ".join('"%s"' % a if (" " in a or "\\" in a) else a for a in args)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           shell=True, timeout=CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        # 网络/鉴权卡住时以前会无限等，一整批插图就挂在那里、屏幕上什么都没有
        return {"ok": False, "error": {"message": "lark-cli 超过 %d 秒无响应（网络或鉴权卡住）"
                                               % CLI_TIMEOUT}}
    try:
        return json.loads(p.stdout)
    except Exception:
        return {"ok": False, "raw": (p.stdout or "") + (p.stderr or "")}


def set_image(row, path):
    # lark-cli 只收「当前目录内的相对路径」，绝对路径会被拒（--file must be a relative path）
    rel = os.path.relpath(path, os.getcwd()).replace("\\", "/")
    if rel.startswith(".."):
        return {"ok": False, "error": {"message": "图片不在当前工作目录内，lark-cli 会拒：%s" % path}}
    return run([
        "sheets", "+cells-set-image", "--as", "user",
        "--spreadsheet-token", TOKEN, "--sheet-id", SHEET,
        "--range", "%s%d" % (COL, row), "--image", rel,
    ])


def verify(row):
    r = run([
        "sheets", "+cells-get", "--as", "user",
        "--spreadsheet-token", TOKEN, "--sheet-id", SHEET,
        "--range", "%s%d:%s%d" % (COL, row, COL, row),
    ])
    try:
        cell = r["data"]["ranges"][0]["cells"][0][0]
        rt = cell.get("rich_text") or []
        return any(seg.get("type") == "embed-image" for seg in rt)
    except Exception:
        return False


def read_items(path):
    """读 mapping.tsv，返回 (items, problems)。

    两个坑都在真实文件里出现过：
    - 用记事本/Excel 存成 GBK 时，只按 utf-8 读会直接 UnicodeDecodeError，一行都没插就退；
    - 表头或备注行没有行号时 `int()` 抛异常，同样整批中断。
    所以编码走 utils.read_text（UTF-8/BOM/GBK/UTF-16 都认），坏行只跳过不中断。
    """
    try:
        from utils import read_text
        text = read_text(path)
    except Exception:
        with open(path, encoding="utf-8-sig") as fh:
            text = fh.read()

    items, problems = [], []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            problems.append("第 %d 行（缺图片路径）：%r" % (n, line[:60]))
            continue
        try:
            row = int(parts[0].strip())
        except ValueError:
            problems.append("第 %d 行（行号不是数字）：%r" % (n, line[:60]))
            continue
        if row <= 0:
            problems.append("第 %d 行（行号必须为正）：%r" % (n, line[:60]))
            continue
        items.append((row, parts[1].strip()))
    return items, problems


def check_items(items):
    """写入前的自检：返回 (致命问题, 提醒)。

    这个脚本是往**真实表格**里写图，写错行很难擦。所以有问题就不动手：
    - 致命：图片不存在、行号重复（后者会把同一格写两次，最终留下哪张说不准）
    - 提醒：行号不是递增（不影响正确性，但多半是 mapping 生成错了）
    """
    fatal, notes = [], []
    seen = {}
    for row, img in items:
        if row in seen:
            fatal.append("行号重复：第 %d 行出现多次（%s / %s）"
                         % (row, seen[row], img))
        else:
            seen[row] = img
        if not os.path.exists(img):
            fatal.append("图片不存在：%s" % img)
    rows = [r for r, _ in items]
    if rows != sorted(rows):
        notes.append("行号不是递增顺序，前几个是 %s" % rows[:8])
    return fatal, notes


def _app_version():
    try:
        from utils import APP_VER
        return APP_VER
    except Exception:
        return "?"


def _tolerant_console():
    """控制台编码打不出中文时用 ? 代替，别让脚本因打印失败崩掉。"""
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass


KNOWN_FLAGS = ("--dry-run", "--verify", "--skip-existing")


def parse_args(argv):
    """拆出 mapping.tsv 路径与不认识的开关。

    写错的开关不能静默忽略：`--dryrun` 少个横线以前会被当没发生，真的往表格里写图。
    开关放在路径前面也认（`批量插图.py --dry-run m.tsv`）。
    """
    unknown, positional = [], []
    for raw in argv[1:]:
        if raw in ("-h", "--help") or raw in KNOWN_FLAGS:
            continue
        if raw.startswith("-"):
            unknown.append(raw)
        else:
            positional.append(raw)
    return positional, unknown


def main():
    _tolerant_console()
    if "--version" in sys.argv:
        print("LQA Studio batch-insert v%s" % _app_version())
        return 0
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    positional, unknown = parse_args(sys.argv)
    if unknown:
        print("不认识的参数：%s（支持 --dry-run / --verify / --skip-existing / --help / --version）"
              % unknown[0], file=sys.stderr)
        return 2
    if not positional:
        print(__doc__)
        return 1
    if len(positional) > 1:
        print("只能给一个 mapping.tsv，多给了：%s" % " ".join(positional[1:]), file=sys.stderr)
        return 2
    path = positional[0]
    dry = "--dry-run" in sys.argv
    do_verify = "--verify" in sys.argv
    skip_existing = "--skip-existing" in sys.argv
    if not dry and (not TOKEN or not SHEET):
        print("未配置飞书表格 token/页签：请在 LQA Studio 设置页填写后重试"
              "（--dry-run 不需要配置）")
        return 2
    if not dry and not COL_VALID:
        print("设置里的截图列不对（应为 I、J 这种 1-2 个字母），未写入任何单元格")
        return 2

    items, problems = read_items(path)
    for p in problems:
        print("跳过 %s" % p)
    if not items:
        print("没有可用行：每行应为「行号<TAB>图片路径」，空行和 # 开头的行会忽略")
        return 2

    print("共 %d 格" % len(items))
    fatal, notes = check_items(items)
    for n in notes:
        print("提醒：%s" % n)
    if fatal:
        print("发现 %d 个问题，未写入任何单元格：" % len(fatal))
        for f in fatal[:20]:
            print("  - %s" % f)
        return 3

    ok_rows, bad_rows, skipped = [], [], []
    for row, img in items:
        if dry:
            print("[dry] %s%d <- %s" % (COL, row, img))
            continue
        if skip_existing and verify(row):
            # 中断后重跑：已经插好的格子不再传一遍（每格 ~1 秒，几十格就是几分钟）
            skipped.append(row)
            print("SKIP %s%d 已有图" % (COL, row))
            continue
        r = set_image(row, img)
        if r.get("ok"):
            ok_rows.append(row)
            print("OK   %s%d <- %s (%s)" % (COL, row, img.split("\\")[-1], r["data"].get("file_token", "")))
        else:
            bad_rows.append((row, r))
            print("FAIL %s%d <- %s :: %s" % (COL, row, img, json.dumps(r.get("error", r), ensure_ascii=False)[:200]))

    if dry:
        return 0

    miss = []
    if do_verify:
        miss = [row for row in ok_rows if not verify(row)]
        print("回读: %d/%d 格确认有图" % (len(ok_rows) - len(miss), len(ok_rows)))
        if miss:
            print("回读不到图的行: %s" % miss)

    print("成功 %d，失败 %d%s%s" % (
        len(ok_rows), len(bad_rows),
        ("，跳过 %d（已有图）" % len(skipped)) if skipped else "",
        ("，回读不到 %d" % len(miss)) if miss else ""))
    # 回读不到 = 表格那边实际没有图：接口说 OK 也不能算成功，
    # 否则脚本/caller 会把「写了但没落地」当成跑完了
    return 0 if not bad_rows and not miss else 2


if __name__ == "__main__":
    sys.exit(main())
