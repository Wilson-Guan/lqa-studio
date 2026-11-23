# -*- coding: utf-8 -*-
"""术语表一致性比对：飞书 TB（中文→标准英文）检查译文用词是否偏离标准译法。"""
import io
import json
import os
import re
import subprocess

from utils import HERE

CACHE_PATH = os.path.join(HERE, "terminology_cache.json")
FEISHU_TOKEN = "Txj2sKJY3hnzExtP0HTcpei9npd"
FEISHU_SHEET = "ew8iRO"


def fetch_terms():
    """从飞书术语表 TB 拉全量中文→英文，返回 dict。"""
    import csv as _csv
    cmd = ('lark-cli sheets +csv-get --as user --spreadsheet-token %s '
           '--sheet-id %s --range D2:E2700' % (FEISHU_TOKEN, FEISHU_SHEET))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                       timeout=120, shell=True)
    d = json.loads(r.stdout)
    csv_text = d.get('data', {}).get('annotated_csv', '')
    terms = {}
    for line in csv_text.split('\n'):
        line = line.strip()
        if not line or '[row=' not in line:
            continue
        content = line.split(']', 1)[1].lstrip('= ').strip()
        if not content:
            continue
        try:
            for row in _csv.reader(io.StringIO(content)):
                if len(row) >= 2:
                    zh = row[0].strip()
                    en = row[1].strip()
                    if zh and en:
                        terms[zh] = en
        except Exception:
            pass
    return terms


def load_terms(force_refresh=False):
    """读本地缓存；无缓存或强制刷新时从飞书拉并写缓存。"""
    if not force_refresh and os.path.exists(CACHE_PATH):
        try:
            with io.open(CACHE_PATH, encoding='utf-8') as fh:
                return json.load(fh)
        except Exception:
            pass
    terms = fetch_terms()
    if terms:
        try:
            with io.open(CACHE_PATH, 'w', encoding='utf-8') as fh:
                json.dump(terms, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass
    return terms


STOPWORDS = {"the", "of", "to", "in", "and", "is", "are", "a", "an", "on",
            "at", "for", "with", "by", "or", "it", "be", "as", "this", "that",
            "visit", "enter", "talk", "go", "use", "get", "let", "new", "meet"}


def check_terms(text, terms=None):
    """比对译文里的疑似术语。返回 [(词, 状态, 对应中文)]，状态=一致/可疑/非术语。"""
    if terms is None:
        terms = load_terms()
    en_zh = {}
    for zh, en in terms.items():
        en_zh[en.lower()] = zh
    words = re.findall(r"\b[A-Z][A-Za-z0-9']*(?:[- ][A-Z][A-Za-z0-9']*)*\b", text)
    out = []
    seen = set()
    for w in words:
        low = w.lower()
        if low in seen or low in STOPWORDS or len(low) < 3:
            continue
        seen.add(low)
        if low in en_zh:
            out.append((w, "一致", en_zh[low]))
            continue
        zh = ""
        if len(low) >= 4:
            for e, z in en_zh.items():
                if low in e or e in low:
                    zh = z
                    break
        out.append((w, "可疑" if zh else "非术语", zh))
    return out


def _words(s):
    return frozenset(w for w in s.lower().split() if w not in STOPWORDS and len(w) >= 3)


def scan_all_terms(terms=None, db_path=None, progress=None):
    """全量扫描语言包 en 列，返回可疑术语条目 [(idx, en, [(词, 对应中文)])]。
    可疑 = 大写短语与某标准译法词级重叠 ≥2 但不完全相同。progress 可选回调。"""
    import sqlite3
    from utils import HERE
    if terms is None:
        terms = load_terms()
    en_std = {}
    en_words = {}
    for zh, en in terms.items():
        low = en.lower()
        en_std[low] = zh
        ws = _words(low)
        if len(ws) >= 2:
            en_words[low] = (zh, ws)
    db = db_path or os.path.join(HERE, "langpack.db")
    con = sqlite3.connect(db)
    rows = con.execute("select idx, en from lp where en is not null and en != ''").fetchall()
    con.close()
    results = []
    total = len(rows)
    for i, (idx, en) in enumerate(rows):
        words = re.findall(r"\b[A-Z][A-Za-z0-9']*(?:[- ][A-Z][A-Za-z0-9']*)*\b", en)
        suspicious = []
        seen = set()
        for w in words:
            low = w.lower()
            if low in seen or low in STOPWORDS or len(low) < 4:
                continue
            seen.add(low)
            if low in en_std:
                continue
            ws = _words(low)
            if len(ws) < 2:
                continue
            zh = ""
            for e, (z, ew) in en_words.items():
                if ws != ew and len(ws & ew) >= 2:
                    zh = z
                    break
            if zh:
                suspicious.append((w, zh))
        if suspicious:
            results.append((idx, en, suspicious))
        if progress and (i + 1) % 2000 == 0:
            progress(i + 1, total)
    return results
