# -*- coding: utf-8 -*-
"""界面文案 i18n 收口检查。

历史代码里有一批直接写死中文的提示（toast / 状态栏），英文界面下会露中文。
现在统一走 `i18n.tr("中文原文")`（以中文原文为 key，见 `i18n.EN_BY_ZH`）。
本文件盯三件事：

1. `toast.show(` / `status(` 的实参里不许再出现裸中文字面量（必须经 tr/t）；
2. 代码里用到的每个 `tr("…")` 源串都必须在 `EN_BY_ZH` 里有译文；
3. 译文里不能夹中文。
"""
import re
from pathlib import Path

import i18n

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "lqa_studio.py"
CJK = re.compile(r"[\u4e00-\u9fff]")
# 直接以中文字面量开头 => 没走 tr/t
RAW_CALL = re.compile(r'(?:toast\.show|self\.status)\(\s*"([^"]*)"')
TR_CALL = re.compile(r'\btr\(\s*"([^"]+)"')


def _src():
    return TARGET.read_text(encoding="utf-8")


def _runtime_sources(root):
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(root.glob("*.py"))
                     if path.is_file() and path.name != "i18n.py")


def test_no_raw_chinese_in_toast_or_status():
    bad = []
    for lineno, line in enumerate(_src().splitlines(), 1):
        for m in RAW_CALL.finditer(line):
            if CJK.search(m.group(1)):
                bad.append((lineno, m.group(1)))
    assert not bad, "这些提示没走 i18n：%r" % bad[:5]


def test_no_raw_chinese_in_widget_text():
    """Label/Button 的 text= 与输入框占位符也不许裸中文。"""
    bad = []
    for lineno, line in enumerate(_src().splitlines(), 1):
        for m in re.finditer(r'text="([^"]*)"', line):
            if CJK.search(m.group(1)):
                bad.append((lineno, m.group(1)))
        for m in re.finditer(r'_placeholder\([^,]+,\s*"([^"]*)"', line):
            if CJK.search(m.group(1)):
                bad.append((lineno, m.group(1)))
    assert not bad, "这些界面文案没走 i18n：%r" % bad[:5]


def test_no_raw_chinese_as_button_label():
    """Button(父, "中文", …) 这种位置参数写法之前漏掉了。

    截图页的「导出匹配 CSV」就是这种写法：中文界面看不出问题，
    英文/日文界面下会突然冒出一串中文。
    """
    bad = []
    for lineno, line in enumerate(_src().splitlines(), 1):
        for m in re.finditer(r'Button\(\s*[^,\n]+,\s*"([^"]*)"', line):
            if CJK.search(m.group(1)):
                bad.append((lineno, m.group(1)))
    assert not bad, "按钮文案没走 i18n：%r" % bad[:5]


def test_every_tr_source_has_translation():
    missing = sorted({m for m in TR_CALL.findall(_src()) if m not in i18n.EN_BY_ZH})
    assert not missing, "缺少英文译文（英文界面会露中文）：%r" % missing[:5]


def test_translations_are_not_chinese():
    # 语言名列表本身就该带 中文/日本語/한국어，属于正常内容
    def ok(zh, en):
        return "English" in zh and "English" in en

    bad = [zh for zh, en in i18n.EN_BY_ZH.items() if CJK.search(en) and not ok(zh, en)]
    assert not bad, "译文里还有中文：%r" % bad[:5]


def test_tr_behaviour():
    i18n.set_lang("zh")
    assert i18n.tr("已取消") == "已取消"
    i18n.set_lang("en")
    assert i18n.tr("已取消") == "Cancelled"
    assert i18n.tr("没有这句") == "没有这句"      # 未收录时原样返回
    i18n.set_lang("ja")
    assert i18n.tr("已取消") == i18n.JA_BY_ZH["已取消"]
    assert i18n.tr("没有这句") == "没有这句"      # 未收录时原样返回，不露别的语言
    i18n.set_lang("ko")
    assert i18n.tr("已取消") == i18n.KO_BY_ZH["已取消"]
    i18n.set_lang("zh")


def _ph(text):
    return sorted(re.findall(r"%[-+ .0-9]*[sdfr%]", text))


def test_ja_ko_tr_tables_are_well_formed():
    """日/韩补充表：键必须在英文表里、两张表键集一致、占位符与中文原文一致。"""
    ja, ko, en = i18n.JA_BY_ZH, i18n.KO_BY_ZH, i18n.EN_BY_ZH
    assert set(ja) == set(ko), "日/韩补充表键集不一致：%r" % (
        sorted(set(ja) ^ set(ko))[:6],)
    missing = sorted(k for k in ja if k not in en)
    assert not missing, "补充表里这些键在英文表里不存在（拼写错？）：%r" % missing[:5]
    bad = [(k, ja[k]) for k in ja if _ph(k) != _ph(ja[k])]
    bad += [(k, ko[k]) for k in ko if _ph(k) != _ph(ko[k])]
    assert not bad, "占位符对不上（格式化会抛 TypeError）：%r" % bad[:4]


def test_ja_ko_cover_the_visible_page_copy():
    """页面上看得见的标签/状态必须有日韩译文：日文界面里露英文像没翻译完。"""
    required = [
        "待机", "秒（0=不限）", "选窗口则优先录窗口，不选则按上方区域",
        "录音中", "录屏中", "处理中…", "计算中…", "主题", "界面缩放",
        "设置已保存", "已复制路径", "没有历史记录", "模型加载中…",
    ]
    for lang, table in (("ja", i18n.JA_BY_ZH), ("ko", i18n.KO_BY_ZH)):
        missing = [k for k in required if k not in table]
        assert not missing, "%s 缺这些页面文案：%r" % (lang, missing)


def test_ja_ko_translations_are_not_just_copied():
    """补的表不能直接抄中文原文（标题/专名除外），韩文里也不该出现汉字。

    日文本来就用汉字，不能用「有没有中文」来判；这里改判「有没有真译」。
    """
    allow = ("中文 / English / 日本語 / 한국어（立即生效）",)

    def readable_same(text):
        # 日语里「今日」这类汉字词本来就该一样：去掉占位符后只剩汉字/标点才算
        bare = re.sub(r"%[-+ .0-9]*[sdfr%]", "", text)
        return len(bare) <= 6 and not re.search(r"[a-zA-Z]", bare)

    for name, table in (("ja", i18n.JA_BY_ZH), ("ko", i18n.KO_BY_ZH)):
        copied = [k for k, v in table.items()
                  if k not in allow and v == k and not readable_same(k)]
        assert not copied, "%s 这些条目直接抄了中文：%r" % (name, copied[:5])
    han = [k for k, v in i18n.KO_BY_ZH.items() if k not in allow and CJK.search(v)]
    assert not han, "韩文译文里夹着汉字：%r" % han[:5]


def test_placeholder_keys_are_always_formatted():
    """带 %s 的文案必须真的格式化：漏掉 `% e` 时界面会直接显示「失败：%s」。"""
    import re as _re
    zh = i18n.STRINGS["zh"]
    src = _src()
    used = {}
    for m in _re.finditer(r't\("([a-zA-Z0-9_]+)"\)(\s*%)?', src):
        used.setdefault(m.group(1), set()).add(bool(m.group(2)))
    bad = [k for k, flags in used.items()
           if "%" in zh.get(k, "") and False in flags]
    assert not bad, "这些文案带占位符却没传参：%r" % bad


def test_no_raw_chinese_in_queue_messages():
    """后台线程往界面推的日志/toast 也要走 i18n。

    这些消息直接出现在转写/录屏日志框里；此前 46 条都是裸中文，英文界面
    跑一次转写会看到整屏中文。检查范围与 toast/status 相同，只多认 q.put。
    """
    bad = []
    lit = re.compile(r'"([^"\n]*)"')
    for lineno, line in enumerate(_src().splitlines(), 1):
        if "q.put(" not in line or not CJK.search(line):
            continue
        for m in lit.finditer(line):
            if not CJK.search(m.group(1)):
                continue
            if line[:m.start()].rstrip().endswith(("tr(", "t(")):
                continue
            bad.append((lineno, m.group(1)))
    assert not bad, "这些队列消息没走 i18n：%r" % bad[:5]


def test_translation_reference_scope_excludes_other_copies_and_test_files(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    app = 't("runtime_label")\ntr("runtime message")\n'
    (root / "lqa_studio.py").write_text(app, encoding="utf-8")
    excluded = (
        root / "i18n.py",
        root / "tests" / "test_ui.py",
        root / "tmp" / "verification" / "snapshot.py",
        tmp_path / "other-checkout" / "lqa_studio.py",
    )
    for path in excluded:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('t("unused_label")\ntr("unused message")\n', encoding="utf-8")

    assert _runtime_sources(root) == app


def test_no_unused_i18n_keys():
    """i18n 键不许留死键：删掉不再使用的文案，四语言一起删。

    只用直接引用的键会被统计到；`title_<page>` / `sub_<page>` 是唯一允许的
    动态拼接（select() 里按页面 key 拼出来），显式放行。
    """
    blob = _runtime_sources(ROOT)
    pages = ("shot", "audio", "screen", "text", "lang", "history", "settings", "about")
    allowed = {"%s_%s" % (pre, p) for pre in ("title", "sub") for p in pages}
    dead = []
    for key in i18n.STRINGS["zh"]:
        if key in allowed:
            continue
        if ('"%s"' % key) in blob or ("'%s'" % key) in blob:
            continue
        dead.append(key)
    assert not dead, "这些 i18n 键已无人使用：%r" % dead[:8]


def test_no_unused_tr_translations():
    """`EN_BY_ZH`（tr 的历史中文文案表）也不许留死条目。"""
    blob = _runtime_sources(ROOT)
    dead = [zh for zh in i18n.EN_BY_ZH
            if ('"%s"' % zh) not in blob and ("'%s'" % zh) not in blob]
    assert not dead, "这些 tr 译文已无人使用：%r" % dead[:5]


def test_every_language_has_the_same_keys():
    """四语键集必须一致：缺键时会静默回落到英文/中文，用户看到的语言会混。"""
    import i18n

    zh = set(i18n.STRINGS["zh"])
    for lang in ("en", "ja", "ko"):
        assert set(i18n.STRINGS[lang]) == zh, (
            "语言 %s 的键与中文不一致：缺 %s，多 %s" % (
                lang, sorted(zh - set(i18n.STRINGS[lang])),
                sorted(set(i18n.STRINGS[lang]) - zh)))


def test_placeholder_signature_matches_across_languages():
    """占位符必须逐语言一致（顺序与类型）。

    ja/ko 曾经有 62 条把占位符整段丢掉（「スクリーンショット」没有 %s），
    代码里 `t("rep_shot") % path` 会抛 TypeError，日文/韩文界面一点就弹错误框。
    反过来多出 %s（如 msg_push_failed）同样会「not enough arguments」。
    """
    import re

    import i18n

    ph = re.compile(r"%(?:\((\w+)\))?[-+ 0#]?\d*(?:\.\d+)?[sdifxXr%]")

    def sig(text):
        return [m.group(0) for m in ph.finditer(text) if m.group(0) != "%%"]

    problems = []
    for key, zh in i18n.STRINGS["zh"].items():
        base = sig(zh)
        for lang in ("en", "ja", "ko"):
            other = sig(i18n.STRINGS[lang].get(key, ""))
            if other != base:
                problems.append("%s [%s] 中文 %s / 该语言 %s" % (key, lang, base, other))
    assert not problems, "占位符不一致：\n" + "\n".join(problems[:12])


def test_placeholder_strings_can_be_formatted_in_every_language():
    """按占位符类型灌假值真的格式化一遍：类型写错（%d 配字符串）也会被抓住。"""
    import re

    import i18n

    ph = re.compile(r"%(?:\((\w+)\))?[-+ 0#]?\d*(?:\.\d+)?([sdifxXr%])")
    filler = {"d": 1, "i": 2, "s": "x", "f": 1.5, "r": "r", "x": 255, "X": 255}
    bad = []
    for key, text in i18n.STRINGS["zh"].items():
        for lang in i18n.STRINGS:
            s = i18n.STRINGS[lang][key]
            args = [filler[m.group(2)] for m in ph.finditer(s) if m.group(0) != "%%"]
            if not args:
                continue
            try:
                s % tuple(args)
            except Exception as e:
                bad.append("%s [%s]: %s" % (key, lang, e))
    assert not bad, "格式化失败：\n" + "\n".join(bad[:12])


def test_feature_list_is_not_a_one_liner_in_ja_ko():
    """关于页的功能清单不能缩成一句话：日/韩曾只写「録画＋音声合成」这种短语。

    这条用长度比例挡住「先占个位、以后再说」的写法：功能描述至少是中文版
    六成长度（日韩行文一般更长，60% 已经很宽松）。
    """
    zh = i18n.STRINGS["zh"]
    for lang in ("ja", "ko"):
        table = i18n.STRINGS[lang]
        thin = []
        for key, text in ((k, v) for k, v in zh.items() if k.startswith("feat_")):
            have = table.get(key, "")
            if len(have) < max(20, int(len(text) * 0.6)):
                thin.append((key, len(have), len(text)))
        assert not thin, "%s 的功能介绍太短（key, 译文长度, 中文长度）：%r" % (lang, thin)


DIALOG_LITERAL = re.compile(r'(?:title|filename|initialfile)\s*=\s*"([^"]*[\u4e00-\u9fff][^"]*)"')
FILETYPE_LABEL = re.compile(r'\(\s*"([^"]*[\u4e00-\u9fff][^"]*)"\s*,\s*"\*')


def test_no_raw_chinese_in_file_dialogs():
    """文件选择/另存对话框的标题与筛选名也不许写死中文。

    英文/日文/韩文界面下这些是操作系统级别的窗口，最容易漏：
    「选择音频或视频」曾经在英文界面里照样弹中文标题。
    """
    bad = []
    for lineno, line in enumerate(_src().splitlines(), 1):
        for m in DIALOG_LITERAL.finditer(line):
            bad.append((lineno, "title", m.group(1)))
        for m in FILETYPE_LABEL.finditer(line):
            bad.append((lineno, "filetype", m.group(1)))
    assert not bad, "这些对话框文案没走 i18n：%r" % bad[:5]


DIALOG_PROMPT = re.compile(r'(?:askinteger|askstring|askfloat|messagebox\s*\.\s*ask\w+)\(')


def test_no_raw_chinese_in_dialog_prompts():
    """确认框/输入框的标题与正文也不许写死中文。

    连拍弹框曾经就是「连拍」「拍几张？」写死中文，英日韩界面照样弹中文；
    文件对话框那条门禁管不到 `simpledialog` / `messagebox`。
    """
    bad = []
    lines = _src().splitlines()
    for lineno, line in enumerate(lines, 1):
        if not DIALOG_PROMPT.search(line):
            continue
        # 同一个调用可能跨行：把后面几行拼上再看中文
        chunk = " ".join(l.strip() for l in lines[lineno - 1:lineno + 2])
        for literal in re.findall(r'"([^"]*)"', chunk):
            if CJK.search(literal) and not _is_translated_call(chunk, literal):
                bad.append((lineno, literal))
    assert not bad, "这些对话框文案没走 i18n：%r" % bad[:5]


def _is_translated_call(chunk, literal):
    """这条字面量是不是 t("…")/tr("…") 的参数（那就是走 i18n 的）。"""
    for prefix in ('t("', 'tr("'):
        if prefix + literal + '"' in chunk:
            return True
    return False
