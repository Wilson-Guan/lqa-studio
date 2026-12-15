#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""语录体检 —— 把一段"点着听语录"的录音，自动切成一条条、逐条转写、
再和包内该角色的所有语录做模糊匹配，输出「这条音频到底念的是哪一句」。

用法:
    python 语录体检.py 录音.wav --prefix 19551501 [--model medium] [--out 报告.csv]
    python 语录体检.py 录音.wav --prefix 19551501 --dry-run --json   # 脚本先探路

原理与边界:
- 切段靠静音间隔（阈值随噪声底自适应），不需要知道点击节奏。
- 每条语音转写后，和该角色语段里**所有** EN 台词做模糊匹配（difflib + 词重叠），
  所以不依赖列表顺序，也不怕你跳着点。
- 三类结果：
    一致   —— 相似度高，基本就是这条；
    存疑   —— 有文本但对不上任何一条，或相似度低（多为短句、语气词、BGM 干扰）；
    无匹配 —— 有声但转写为空 / 整段静音里没有语音。
- 已知盲区：BGM 没关时信噪比低，短句容易被听成别的词；"某个条目完全没声"仅靠音频
  无法定位到具体条目，需要在报告里按"没匹配上的条目"反推再人工确认。
- 报告写在录音旁边；那个目录不可写（只读共享盘/权限）时依次退到设置里的输出目录、
  用户目录，并打印真正写入的位置——不能转写十几分钟后在最后一步崩掉。
"""
import argparse
import csv
import difflib
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import wave

import numpy as np

from osutil import publish_new_file

HERE = os.path.dirname(os.path.abspath(__file__))
# 语言包不在脚本目录下时（本机实测就在别的工程里），依次回退到设置里登记的路径
DB = os.path.join(HERE, "langpack", "langpack.db")


def resolve_db(explicit=None):
    """找出可用的语言包数据库：--db > 设置里登记的 > 脚本目录。找不到返回空串。"""
    if explicit is not None:
        return explicit if os.path.isfile(explicit) else ""
    try:
        sys.path.insert(0, HERE)
        import utils
        cand = utils.load_settings(persist_repairs=False).get("langpack_db", "")
        if cand and os.path.isfile(cand):
            return cand
    except Exception:
        pass
    return DB if os.path.isfile(DB) else ""
SR = 16000
FFMPEG = "ffmpeg"
AUDIO_DECODE_TIMEOUT = 900        # 秒：长录音解码也要给足，但不能无限等
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


def load_audio(path):
    try:
        completed = subprocess.run(
            [FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
            capture_output=True, timeout=AUDIO_DECODE_TIMEOUT)
    except FileNotFoundError:
        # 没装 ffmpeg 时给一句人话，而不是抛一屏 traceback
        raise SystemExit("找不到 ffmpeg：请先安装并加入 PATH（解码音频需要）")
    except subprocess.TimeoutExpired:
        # 损坏的容器/网络盘上的文件会让 ffmpeg 一直读下去：宁可报超时，别什么都不说就卡住
        raise SystemExit("ffmpeg 解码超过 %d 秒：%s（文件可能损坏，或所在磁盘响应慢）"
                         % (AUDIO_DECODE_TIMEOUT, path))
    except Exception as e:
        raise SystemExit("ffmpeg 解码失败：%s（%s）" % (path, e))
    if completed.returncode != 0 or not completed.stdout:
        raise SystemExit("ffmpeg 解码失败：%s" % path)
    return np.frombuffer(completed.stdout, dtype="float32")


def normalize(s):
    s = (s or "").lower()
    s = re.sub(r"<[^>]+>", " ", s)          # 富文本标签
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def segment(audio, sr=SR, min_seg=0.28, min_gap=0.60, pad=0.10):
    """按能量切段：返回 [(start, end)] 秒。"""
    frame = int(sr * 0.02)
    n = len(audio) // frame
    if n == 0:
        return []
    rms = np.array([float(np.sqrt((audio[i * frame:(i + 1) * frame] ** 2).mean())) for i in range(n)])
    floor = float(np.percentile(rms, 20))
    thr = max(floor * 2.2, 0.006)
    voiced = rms > thr
    segs, i = [], 0
    while i < n:
        if voiced[i]:
            j = i
            gap = 0
            while j < n:
                if voiced[j]:
                    gap = 0
                else:
                    gap += 1
                    if gap * 0.02 >= min_gap:
                        break
                j += 1
            end = j - gap
            if (end - i) * 0.02 >= min_seg:
                segs.append((max(0.0, i * 0.02 - pad), min(len(audio) / sr, end * 0.02 + pad)))
            i = j
        else:
            i += 1
    return segs


def writable_path(path):
    """找一个真能写的位置：原目录 > 设置里的输出目录 > 用户目录 > 临时目录。

    转写十几分钟才写报告，最后一步因为目录只读（共享盘/权限/U 盘拔出）失败
    等于白跑，所以这里退让而不是抛异常。
    """
    import utils

    def usable(candidate):
        return utils.can_write_dir(os.path.dirname(os.path.abspath(candidate)))

    if usable(path):
        return path
    base = os.path.basename(path)
    cands = []
    try:
        root = utils.load_settings().get("out_root") or ""
        if root:
            cands.append(os.path.join(root, base))
    except Exception:
        pass
    cands.append(os.path.join(os.path.expanduser("~"), base))
    cands.append(os.path.join(__import__("tempfile").gettempdir(), base))
    for c in cands:
        if usable(c):
            return c
    return path          # 都写不了就照原路径试，让异常按原样报出来


def verdict_for(score, min_score=0.55, has_text=True):
    """段/条目判定：「一致」用可调阈值，向下依次是「部分」「存疑」「无匹配」。"""
    if score >= min_score:
        return "一致"
    if score >= max(0.3, min_score * 0.58):
        return "部分"
    return "存疑" if has_text else "无匹配"


def item_verdict(item, min_score=0.55):
    """条目级判定：拼起来的文本也是空的就报「无匹配」，别因为「有段」说成存疑。"""
    return verdict_for(item.get("score", 0.0), min_score,
                       bool((item.get("asr") or "").strip()))


def merge_segments(rows, best_match, max_merge=3):
    """把相邻的语音段拼成「一条语录」，返回条目列表。

    一条长台词常被切成 2–3 段，所以每步都试着拼 1..max_merge 段，取分数最高的。
    长句被切成 4 段以上时，默认的上限就够不着了——用 --max-merge 放宽。
    """
    max_merge = max(1, int(max_merge or 1))
    items, i = [], 0
    while i < len(rows):
        cand = None
        for k in range(1, max_merge + 1):
            if i + k > len(rows):
                break
            text = " ".join(r["asr"] for r in rows[i:i + k])
            sc, idx, en = best_match(text)
            if cand is None or sc > cand[0] + 0.02:
                cand = (sc, idx, en, k, text)
        sc, idx, en, k, text = cand
        items.append(dict(idx=idx, score=round(sc, 3), k=k, asr=text.strip(),
                          start=rows[i]["start"], end=rows[i + k - 1]["end"]))
        i += k
    return items


def _write_new_report(path, write, *, encoding, newline=None):
    """完整关闭暂存报告后再发布，同名时保留旧报告。"""
    folder = os.path.dirname(os.path.abspath(path))
    staged = tempfile.NamedTemporaryFile(
        mode="w", dir=folder, prefix=".lqa-quote-", suffix=".tmp",
        delete=False, encoding=encoding, newline=newline,
    )
    try:
        with staged:
            write(staged)
        base, ext = os.path.splitext(path)
        for sequence in range(1, 20):
            target = path if sequence == 1 else f"{base}_{sequence}{ext}"
            try:
                publish_new_file(staged.name, target)
            except (FileExistsError, IsADirectoryError, PermissionError):
                if sequence == 19:
                    raise
            else:
                return target
    finally:
        try:
            os.unlink(staged.name)
        except OSError:
            pass


def write_csv(path, fieldnames, rows):
    """写 CSV，不覆盖已有报告，返回实际写入的路径。"""
    def write(handle):
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return _write_new_report(path, write, encoding="utf-8-sig", newline="")


def load_quotes(prefix, db=None):
    from utils import load_langpack_quotes

    return load_langpack_quotes(db or DB, prefix)


def score(asr_norm, en_norm):
    """词级匹配：按词序列算 F1 + 序列相似度。

    字符级"包含度"会在短句上严重误报（"New moon strike" 曾经被算成 0.92 命中
    一条完全无关的台词），所以只用词。
    """
    aw, ew = asr_norm.split(), en_norm.split()
    if not aw or not ew:
        return 0.0
    sm = difflib.SequenceMatcher(None, aw, ew)
    common = sum(b.size for b in sm.get_matching_blocks())
    prec = common / float(len(aw))     # 听到的词有多少能在候选里找到
    rec = common / float(len(ew))      # 候选句被覆盖了多少
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return round(0.65 * f1 + 0.35 * sm.ratio(), 3)


def main():
    # 必须在 argparse 之前：--help 的中文说明本身就可能打不出来
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("--prefix", required=True, help="语段前缀，如 19551501（Ashley）")
    ap.add_argument("--model", default="medium")
    ap.add_argument("--min-gap", type=float, default=0.60)
    ap.add_argument("--out", default=None)
    ap.add_argument("--db", default=None, help="语言包 SQLite 文件；仅未指定时才查找默认库")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印会切出多少段/有多少候选台词，不加载模型、不写报告")
    ap.add_argument("--min-score", type=float, default=0.55,
                    help="判定「一致」的相似度阈值（0.3–1.0，默认 0.55；BGM 干净的项目可调高）")
    ap.add_argument("--max-merge", type=int, default=3,
                    help="一条语录最多拼接几段（长句被切成 4 段以上时调大，默认 3）")
    ap.add_argument("--json", action="store_true",
                    help="额外输出机器可读的汇总（报告旁 <名>_summary.json；"
                         "配合 --dry-run 时 stdout 只输出 JSON，提示发往 stderr）")
    try:
        from utils import APP_VER as _ver
    except Exception:
        _ver = "?"
    ap.add_argument("--version", action="version",
                    version="LQA Studio quote-check v%s" % _ver)
    args = ap.parse_args()
    preview_messages = sys.stderr if args.dry_run and args.json else sys.stdout

    if not 0.3 <= args.min_score <= 1.0:
        print("--min-score 需要在 0.3 到 1.0 之间（默认 0.55）", file=preview_messages)
        return 2
    # 0/负数/nan 会让每帧都满足「间隔够了」，把整段录音切碎或整段吞掉
    if not math.isfinite(args.min_gap) or args.min_gap <= 0:
        print("--min-gap 需要大于 0 的秒数（默认 0.60）", file=preview_messages)
        return 2

    db = resolve_db(args.db)
    if not db:
        if args.db is None:
            print("找不到语言包数据库：请用 --db 指定（或先在 LQA Studio 设置里选好）",
                  file=preview_messages)
        else:
            print("指定的语言包数据库不是文件：%s" % (args.db or "（空路径）"),
                  file=preview_messages)
        return 2

    try:
        quotes = load_quotes(args.prefix, db)
    except sqlite3.Error as exc:
        print("无法读取语言包数据库 %s：%s" % (db, exc), file=sys.stderr)
        return 2
    if not quotes:
        # 前缀错了就别再花几分钟加载模型转写：一条候选都没有，结果必然全空
        print("前缀 %r 在 %s 里没有匹配到台词，检查前缀是否正确" % (args.prefix, db),
              file=preview_messages)
        return 2

    audio = load_audio(args.wav)
    segs = segment(audio, min_gap=args.min_gap)
    print("音频 %.1fs，切出 %d 段；候选台词 %d 条（%s）；判定阈值 %.2f、最多拼 %d 段" %
          (len(audio) / SR, len(segs), len(quotes), args.prefix,
           args.min_score, args.max_merge), file=preview_messages)
    if not segs:
        print("没切出任何语音段：确认录音不是全程静音（或调大 --min-gap 之前的阈值）",
              file=preview_messages)
        return 2

    if args.dry_run:
        # 先看切段/候选是否合理，避免跑了十分钟模型才发现 --min-gap 切错
        if args.json:
            print(json.dumps({
                "prefix": args.prefix,
                # 判定条件也带上：同一段录音换阈值跑两次，结果要能对照
                "min_score": args.min_score,
                "max_merge": args.max_merge,
                "audio_seconds": round(len(audio) / SR, 2),
                "segments": len(segs),
                "candidates": len(quotes),
                "seg_preview": [[round(a, 2), round(b, 2)] for a, b in segs[:20]],
                "dry_run": True,
            }, ensure_ascii=False, indent=2))
            return 0
        print("切段预览（前 20 段）：")
        for k, (s0, e0) in enumerate(segs[:20], 1):
            print("  [%2d] %6.2f-%6.2f  %.2fs" % (k, s0, e0, e0 - s0))
        if len(segs) > 20:
            print("  …… 其余 %d 段省略" % (len(segs) - 20))
        print("dry-run：未加载模型、未写报告")
        return 0

    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device="cpu", compute_type="int8")

    rows = []
    for k, (s, e) in enumerate(segs, 1):
        clip = audio[int(s * SR):int(e * SR)]
        if len(clip) < int(0.2 * SR):
            continue
        peak = float(np.abs(clip).max())
        clip = clip / max(peak, 1e-6) * 0.9           # 归一化，避免小声听不见
        out, _ = model.transcribe(clip, language="en", beam_size=8, vad_filter=False,
                                  condition_on_previous_text=False, temperature=0.0)
        text = " ".join(x.text.strip() for x in out).strip()
        n = normalize(text)
        ranked = sorted(((score(n, normalize(en)), idx, en) for idx, _zh, en in quotes),
                        reverse=True)[:3]
        best = ranked[0] if ranked else (0.0, "", "")
        verdict = verdict_for(best[0], args.min_score, bool(text))
        rows.append(dict(seg=k, start=round(s, 2), end=round(e, 2), asr=text,
                         best_score=best[0], best_idx=best[1], best_en=best[2],
                         alt1=(ranked[1][1] if len(ranked) > 1 else ""),
                         alt2=(ranked[2][1] if len(ranked) > 2 else ""),
                         verdict=verdict))
        print("[%2d] %5.2f-%5.2f  %-6s %.2f %s | ASR: %s" %
              (k, s, e, verdict, best[0], best[1] or "-", text[:90]))

    # ---- 条目级合并：一条语录常被切成 2-3 段，允许把相邻几段拼起来再匹配 ----
    def best_match(text):
        n = normalize(text)
        ranked = sorted(((score(n, normalize(en)), idx, en) for idx, _zh, en in quotes), reverse=True)
        return (ranked[0][0], ranked[0][1], ranked[0][2]) if ranked else (0.0, "", "")

    items = merge_segments(rows, best_match, args.max_merge)

    print(""); print("===== 条目级 =====")
    for it in items:
        tag = item_verdict(it, args.min_score)
        print("%-12s %-4s %.2f (%d段) | %s" % (it["idx"] or "-", tag, it["score"], it["k"], it["asr"][:76]))
    hit2 = {it["idx"] for it in items if it["score"] >= 0.32}
    print(""); print("覆盖 %d 条；未覆盖：" % len(hit2))
    for idx, zh, en in quotes:
        if idx not in hit2:
            print("   ", idx, "|", (zh or "")[:20], "|", (en or "")[:52])

    out_path = writable_path(args.out or (os.path.splitext(args.wav)[0] + "_体检.csv"))
    if os.path.abspath(out_path) != os.path.abspath(args.out or
                                                   (os.path.splitext(args.wav)[0] + "_体检.csv")):
        print("录音所在目录不可写，报告改写到：%s" % out_path)
    out_path = write_csv(out_path, ["seg", "start", "end", "asr", "best_score",
                                    "best_idx", "best_en", "alt1", "alt2", "verdict"], rows)
    report_stem = os.path.splitext(out_path)[0]
    item_path = write_csv(report_stem + "_条目.csv",
                          ["start", "end", "k", "idx", "score", "asr"], items)
    print("条目级报告：%s" % item_path)
    hit = {r["best_idx"] for r in rows if r["verdict"] == "一致"}
    missing = [q for q in quotes if q[0] not in hit]
    print("\n匹配到 %d / %d 条候选；报告：%s" % (len(hit), len(quotes), out_path))
    if missing:
        print("候选里没被匹配上的（可能是没点、没声、或没听准）：")
        for idx, zh, en in missing[:20]:
            print("   ", idx, "|", zh[:24], "|", en[:60])

    if args.json:
        summary = {
            "prefix": args.prefix,
            "min_score": args.min_score,
            "max_merge": args.max_merge,
            "audio": os.path.abspath(args.wav),
            "audio_seconds": round(len(audio) / SR, 2),
            "segments": len(rows),
            "candidates": len(quotes),
            "items": len(items),
            "covered": len(hit2),
            "uncovered": [idx for idx, _zh, _en in quotes if idx not in hit2],
            "consistent": len(hit),
            "reports": {"segments": os.path.abspath(out_path),
                        "items": os.path.abspath(item_path)},
        }
        summary_path = _write_new_report(
            report_stem + "_summary.json",
            lambda handle: json.dump(summary, handle, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("汇总 JSON：%s" % summary_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
