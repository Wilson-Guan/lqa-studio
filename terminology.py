# -*- coding: utf-8 -*-
"""术语表一致性比对：飞书 TB（中文→标准英文）检查译文用词是否偏离标准译法。"""
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import closing
from uuid import uuid4

from osutil import publish_new_file
from utils import HERE, open_langpack_readonly

CACHE_PATH = os.path.join(HERE, "terminology_cache.json")
LOCAL_TERMS_PATH = os.path.join(HERE, "local_terms.json")
FEISHU_SHEET_DEFAULT = "ew8iRO"   # 公司术语表 TB 页签；可用环境变量/设置覆盖


def feishu_token():
    """表格 token 从设置/环境读，不再写死在源码里（仓库是公开的）。

    `--spreadsheet-token` 需要的是表格 id（不是登录凭证），但公开仓库里放内部
    文档 id 也不合适；优先环境变量，便于 CI/临时切换。
    """
    tok = os.environ.get("LQA_TERMS_TOKEN", "").strip()
    if tok:
        return tok
    try:
        from utils import load_settings
        return str(load_settings().get("feishu_token") or "").strip()
    except Exception:
        return ""
# 整列拉取：原来写死 D2:E2700，表长过 2700 行之后新术语会被悄悄漏掉
TERMS_RANGE = "D:E"
LAST_FETCH_ERROR = ""     # 上次拉取术语表失败的原因（中文，给日志和命令行看）
LAST_FETCH_ERROR_CODE = ""  # 同一失败的机器可读代码：need_token / fetch_failed / empty


class TermsError(RuntimeError):
    """带错误码的术语表错误：界面按 code 翻成当前语言，不再把中文原文塞给英日韩界面。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def feishu_sheet():
    """术语表页签：环境变量 LQA_TERMS_SHEET > 设置 terms_sheet > 内置默认。"""
    sheet = os.environ.get("LQA_TERMS_SHEET", "").strip()
    if sheet:
        return sheet
    try:
        from utils import load_settings
        sheet = str(load_settings().get("terms_sheet") or "").strip()
    except Exception:
        sheet = ""
    return sheet or FEISHU_SHEET_DEFAULT


def fetch_terms():
    """从飞书术语表 TB 拉全量中文→英文，返回 dict。"""
    import csv as _csv
    token = feishu_token()
    if not token:
        raise TermsError("need_token",
                         "未配置飞书表格 token（设置页填写，或设置环境变量 LQA_TERMS_TOKEN）")
    cmd = ('lark-cli sheets +csv-get --as user --spreadsheet-token %s '
           '--sheet-id %s --range %s' % (token, feishu_sheet(), TERMS_RANGE))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                           timeout=120, shell=True)
    except subprocess.TimeoutExpired:
        raise TermsError("fetch_failed", "lark-cli 120 秒无响应")
    out = (r.stdout or "").strip()
    if not out:
        # 命令根本没跑起来（没装 lark-cli、登录态失效）时 stdout 是空的：
        # 以前这里直接 json.loads("")，界面只看到「Expecting value: line 1 column 1」
        detail = " ".join((r.stderr or "").split())[:160]
        raise TermsError("fetch_failed", "lark-cli 没有输出（退出码 %d）%s" % (
            r.returncode, ("：" + detail) if detail else ""))
    try:
        d = json.loads(out)
    except ValueError:
        raise TermsError("fetch_failed", "lark-cli 返回的不是 JSON（退出码 %d）：%s" % (
            r.returncode, out[:120]))
    if isinstance(d, dict) and d.get("ok") is False:
        error = d.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        raise TermsError("fetch_failed", "lark-cli 返回失败：%s" % (str(message or "?")[:160]))
    csv_text = d.get('data', {}).get('annotated_csv', '')
    terms = {}
    for line in csv_text.split('\n'):
        line = line.strip()
        if not line or '[row=' not in line:
            continue
        if line.startswith('[row=1]'):      # 表头：Chinese_PRC,English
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


LAST_LOAD_ERROR = ""      # 上次读本地术语失败的原因（界面据此提示一次）


def _read_terms_json(path):
    with io.open(path, encoding="utf-8") as fh:
        terms = json.load(fh)
    if not isinstance(terms, dict) or any(not isinstance(value, str) for value in terms.values()):
        raise ValueError("内容不是键值表")
    return terms


def _backup_bad_local_terms(path):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = f"{path}.bad-{stamp}-{uuid4().hex[:8]}"
    staged = None
    try:
        with open(path, "rb") as source, tempfile.NamedTemporaryFile(
                mode="wb", dir=os.path.dirname(os.path.abspath(path)), delete=False,
                prefix=".lqa-terms-", suffix=".tmp") as target:
            staged = target.name
            shutil.copyfileobj(source, target)
        publish_new_file(staged, backup)
        return backup
    finally:
        if staged is not None:
            try:
                os.remove(staged)
            except OSError:
                pass


def load_local_terms():
    """读本地自定义术语（不写飞书，只本地生效）。

    解析失败时先备份坏文件并记下原因，返回 {}。**不能**悄悄当成「没有术语」：
    紧接着如果再保存一次，用户手工积累的术语就被抹掉了。
    """
    global LAST_LOAD_ERROR
    LAST_LOAD_ERROR = ""
    if not os.path.exists(LOCAL_TERMS_PATH):
        return {}
    try:
        return _read_terms_json(LOCAL_TERMS_PATH)
    except Exception as e:
        try:
            bak = _backup_bad_local_terms(LOCAL_TERMS_PATH)
        except Exception:
            bak = ""
        LAST_LOAD_ERROR = "本地术语文件无法解析（%s）%s" % (
            e, ("，已备份为 %s" % os.path.basename(bak)) if bak else "")
        return {}


def _write_json_atomic(path, data):
    """在目标目录独占暂存文件，完整关闭后再替换；交错写入不会共享暂存路径。"""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", delete=False,
                dir=os.path.dirname(os.path.abspath(path)), prefix=".lqa-terms-", suffix=".tmp") as fh:
            tmp = fh.name
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except Exception:
                pass
        os.replace(tmp, path)
    except Exception:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


def add_local_term(zh, en):
    """新增/覆盖一条本地术语。返回本地术语总数。"""
    local = load_local_terms()
    if LAST_LOAD_ERROR:
        # 读不出来就写回 = 把旧术语清空，宁可让调用方看到失败
        raise RuntimeError(LAST_LOAD_ERROR + "；请修好或删掉该文件后再添加")
    local[zh] = en
    _write_json_atomic(LOCAL_TERMS_PATH, local)
    return len(local)


def remove_local_term(zh):
    """删除一条本地术语，返回剩余条数。

    读不出文件时抛异常：静默按空表写回会把用户攒的术语全抹掉。
    """
    local = load_local_terms()
    if LAST_LOAD_ERROR:
        raise RuntimeError(LAST_LOAD_ERROR + "；请修好或删掉该文件后再操作")
    local.pop(zh, None)
    _write_json_atomic(LOCAL_TERMS_PATH, local)
    return len(local)


def clear_local_terms():
    """清空本地术语。返回是否成功。"""
    try:
        _write_json_atomic(LOCAL_TERMS_PATH, {})
        return True
    except Exception:
        return False


def load_terms(force_refresh=False):
    """优先用有效缓存，刷新未取到术语时沿用缓存，再合并本地自定义术语。"""
    global LAST_FETCH_ERROR, LAST_FETCH_ERROR_CODE
    error = error_code = ""
    terms = {}
    try:
        terms = _read_terms_json(CACHE_PATH)
    except Exception:
        pass
    if force_refresh or not terms:
        try:
            fresh = fetch_terms()
        except Exception as exc:
            error = "拉取术语表失败：%s" % str(exc)[:160]
            error_code = getattr(exc, "code", "") or "fetch_failed"
        else:
            if fresh:
                terms = fresh
                try:
                    _write_json_atomic(CACHE_PATH, terms)
                except Exception:
                    pass
            elif force_refresh:
                error = "拉取术语表未返回有效条目"
                error_code = "fetch_failed"
    local = load_local_terms()
    if local:
        terms.update(local)
    if not terms and not error:
        error = "术语表为空（缓存与飞书都没读到），术语检查不会发现问题"
        error_code = "empty"
    LAST_FETCH_ERROR, LAST_FETCH_ERROR_CODE = error, error_code
    return terms


STOPWORDS = {"the", "of", "to", "in", "and", "is", "are", "a", "an", "on",
            "at", "for", "with", "by", "or", "it", "be", "as", "this", "that",
            "visit", "enter", "talk", "go", "use", "get", "let", "new", "meet",
            # 句子开头常见的虚词/语气词，否则会被拼进术语短语里
            "though", "although", "yet", "but", "so", "then", "well", "oh",
            "ah", "um", "hmm", "however", "indeed", "still"}

# 大写开头的词序列，支持空格/连字符直接连，或经短介词/连词连（如 Museum of Finance）
TERM_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9']*"
    r"(?:(?:[- ]| (?:of|the|to|in|for|on|at|with|by|a|an) )[A-Z][A-Za-z0-9']*)*\b")


def check_terms(text, terms=None):
    """比对译文里的疑似术语。返回 [(词, 状态, 对应中文)]，状态=一致/可疑/非术语。"""
    if terms is None:
        terms = load_terms()
    en_zh = {}
    for zh, en in terms.items():
        en_zh[en.lower()] = zh
    words = TERM_RE.findall(text)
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
        seq = _seq(low)
        if len(seq) >= 2:
            for e, z in en_zh.items():
                e_seq = _seq(e)
                if seq != e_seq and _close_enough(seq, e_seq):
                    zh = z
                    break
        elif len(low) >= 4:
            # 单词：按词边界比，别用子串（damage ∈ critical damage 会误报）
            for e, z in en_zh.items():
                e_seq = _seq(e)
                if e_seq and frozenset([low]) <= frozenset(e_seq):
                    zh = z
                    break
        out.append((w, "可疑" if zh else "非术语", zh))
    return out


def _seq(s):
    return tuple(w for w in s.lower().split() if w not in STOPWORDS and len(w) >= 3)


def _close_enough(seq, e_seq):
    """短语与标准译法是否「像但不一样」。

    只按「共享 ≥2 词」会把 "Royal Families and United Mining Industry" 配到
    "United Mining Industry"（那是两个不同实体，正常行文）——宁可不报，也别报错。
    规则：共享 ≥2 词、短语不比标准译法多出 2 个词以上、标准译法至少一半的词在场。
    代价：两词术语里的单个词替换（Critical Hits vs Critical Damage）不报。
    """
    return _close_sets(frozenset(seq), frozenset(e_seq))


def _close_sets(a, b):
    """_close_enough 的集合版：批量扫描时集合已经算好，别再每条重建一遍。"""
    shared = len(a & b)
    if shared < 2:
        return False
    if len(a) > len(b) + 1:
        return False
    return shared / float(len(b)) >= 0.5


def _words(s):
    return frozenset(_seq(s))


def scan_all_terms(terms=None, db_path=None, progress=None):
    """全量扫描语言包 en 列，返回可疑术语条目 [(idx, en, [(词, 对应中文)])]。
    可疑 = 大写短语与某标准译法词级重叠 ≥2 但不完全相同。progress 可选回调。"""
    if terms is None:
        terms = load_terms()
    en_std = {}
    en_words = {}
    # 词 → 含该词的标准译法；`_close_enough` 要求「共享 ≥2 词」，一条候选短语只需和
    # 「至少共享 2 个词」的标准译法比对。以前是每条短语都遍历全部术语：几千条术语 ×
    # 几万个条目 = 上亿次 frozenset 比较，界面看起来像卡死。
    by_word = {}
    for zh, en in terms.items():
        low = en.lower()
        en_std[low] = zh
        seq = _seq(low)
        if len(seq) >= 2:
            # 同一条标准译法登记两次时后者覆盖 zh，但位置仍是第一次（与旧实现一致）
            fresh = low not in en_words
            en_words[low] = (zh, seq, frozenset(seq))
            if fresh:
                for w in set(seq):
                    by_word.setdefault(w, []).append(low)
    term_order = {low: i for i, low in enumerate(en_words)}
    db = db_path or os.path.join(HERE, "langpack.db")
    with closing(open_langpack_readonly(db)) as con:
        rows = con.execute("select idx, en from lp where en is not null and en != ''").fetchall()
    results = []
    total = len(rows)
    memo = {}          # 同一个短语在成百上千条里重复出现，查一次就够
    for i, (idx, en) in enumerate(rows):
        words = TERM_RE.findall(en)
        suspicious = []
        seen = set()
        for w in words:
            low = w.lower()
            if low in seen or low in STOPWORDS or len(low) < 4:
                continue
            seen.add(low)
            if low in en_std:
                continue
            if low in memo:
                zh = memo[low]
            else:
                zh = ""
                seq = _seq(low)
                if len(seq) >= 2:
                    # 只比「共享至少 2 个词」的候选：按各词倒排表累计命中次数，
                    # 次数 <2 的不可能通过 _close_enough，直接跳过多余的比较。
                    pset = frozenset(seq)
                    shared = {}
                    for word in pset:
                        for cand_low in by_word.get(word, ()):
                            shared[cand_low] = shared.get(cand_low, 0) + 1
                    for cand_low in sorted(shared, key=term_order.get):
                        if shared[cand_low] < 2:
                            continue
                        cand_zh, cand_seq, cand_set = en_words[cand_low]
                        if seq != cand_seq and _close_sets(pset, cand_set):
                            zh = cand_zh
                            break
                memo[low] = zh
            if zh:
                suspicious.append((w, zh))
        if suspicious:
            results.append((idx, en, suspicious))
        if progress and (i + 1) % 2000 == 0:
            progress(i + 1, total)
    return results
