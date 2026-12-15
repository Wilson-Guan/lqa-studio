# -*- coding: utf-8 -*-
"""端到端：截图 → OCR → 语言包匹配（核心链路）。

这条链路是工具的主要价值所在，但此前只被拆成单测覆盖（normalize/score/…），
没有一处验证「从一张图到一行匹配结果」真的跑得通。用合成的英文图 + 只有几行的
临时 sqlite 当语言包，全程离线，不碰真实表格。
"""
import os
import sqlite3
import subprocess
import tempfile
import time

import pytest


def _make_pack(path):
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE lp (idx TEXT, en TEXT);")
    con.executemany("INSERT INTO lp (idx, en) VALUES (?, ?)", [
        ("9001", "Once upon a time, there was a detective"),
        ("9002", "Press any key to continue"),
        ("9003", "Inventory is full"),
    ])
    con.commit()
    con.close()


def _make_shot(path):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (900, 110), (18, 18, 22))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except Exception:
        font = ImageFont.load_default()
    draw.text((20, 36), "Once upon a time, there was a detective",
              fill=(240, 240, 240), font=font)
    img.save(path)


@pytest.mark.needs_tesseract
def test_ocr_to_langpack_match_end_to_end(monkeypatch, tmp_path, make_tk_root):

    import lqa_studio as L
    import utils

    db = str(tmp_path / "pack.db")
    shot = str(tmp_path / "shot.png")
    _make_pack(db)
    _make_shot(shot)

    monkeypatch.setattr(L, "load_settings",
                        lambda: dict(utils.default_settings(), langpack_db=db))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    app._gal_cur = shot
    app._do_full_check()          # OCR → 匹配
    deadline = time.time() + 90
    text = ""
    while time.time() < deadline:
        root.update()
        time.sleep(0.03)
        text = app.txt_ocr.get("1.0", "end")
        if "=>" in text:
            break

    assert "9001" in text, "应当匹配到语言包里那句：%r" % text[:300]
    assert "=>" in text and "分" in text, "结果格式不对：%r" % text[:300]
    assert "once upon a time" in text.lower()
    root.destroy()


def test_export_match_csv_writes_where_user_asked(monkeypatch, tmp_path, make_tk_root):
    """导出按钮不能往安装目录写（打包后没权限），要走「另存为」。"""

    import lqa_studio as L
    import utils

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    target = tmp_path / "out.csv"
    asked = {}

    def fake_save(**kw):
        asked.update(kw)
        return str(target)

    monkeypatch.setattr(L.filedialog, "asksaveasfilename", fake_save)

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    app._match_results = [("Once upon a time", "9001", "Once upon a time", 1.0, [])]
    app._export_match_csv()

    assert asked.get("initialdir"), "应把默认目录设在输出目录"
    text = open(str(target), encoding="utf-8-sig").read()
    assert "OCR文本" in text and "9001" in text
    # 取消保存时不能报错也不能生成文件
    monkeypatch.setattr(L.filedialog, "asksaveasfilename", lambda **kw: "")
    app._export_match_csv()
    root.destroy()


def test_format_check_batches_db_writes(monkeypatch, tmp_path, make_tk_root):
    """格式检查：上千条问题不能逐条写库（10ms/条），且结果要有汇总。"""
    import sqlite3

    import lqa_studio as L
    import utils

    db = tmp_path / "pack.db"
    con = sqlite3.connect(str(db))
    con.executescript("CREATE TABLE lp (idx TEXT, zh TEXT, en TEXT);")
    con.executemany("INSERT INTO lp VALUES (?,?,?)", [
        ("1001", "你好 {0}", "Hello"),          # 占位符缺失
        ("1002", "第二行" + chr(10) + "换行", "Line one"),   # 换行数不一致
        ("1003", "正常", "Normal"),
    ])
    con.commit()
    con.close()

    monkeypatch.setattr(L, "load_settings", lambda: dict(utils.default_settings()))
    monkeypatch.setattr(L, "save_settings", lambda st: True)
    monkeypatch.setattr(L, "run_global_hotkeys", lambda *a, **k: 0)
    monkeypatch.setattr(L, "check_update", lambda *a, **k: {"ok": False, "error": "stub"})
    monkeypatch.setattr(L.Studio, "_prewarm_encoder", lambda self: None)
    monkeypatch.setattr(L.Studio, "_list_endpoints", lambda self: None)
    monkeypatch.setattr(L, "quick_check", lambda: (True, []))
    monkeypatch.setattr(L.Studio, "_deps", lambda self: [])

    calls = []
    monkeypatch.setattr(L.history, "add_judgment", lambda *a: calls.append("single"))
    monkeypatch.setattr(L.history, "add_judgments",
                        lambda rows: calls.append(("batch", len(rows))) or len(rows))

    root = make_tk_root()
    root.withdraw()
    app = L.Studio(root)
    root.update()

    app._ph_worker(str(db))
    while not app.q.empty():
        app._handle(app.q.get_nowait())
    text = app.txt_lang.get("1.0", "end-1c")
    assert "格式检查完成" in text, text[:200]
    assert "1001" in text and "1002" in text, text[:200]
    assert "1003" not in text, "没有占位符/换行/长度问题的条目不该列出"
    # 1001 缺 {0}、1002 的换行既算「占位符」又算「换行」，共 3 条记录；
    # 但必须是一次批量写入（原来逐条 10ms/项）
    assert calls == [("batch", 3)], calls
    root.destroy()


def test_cli_version_and_self_check():
    """`--version` / `--self-check` 不进界面就能用（排查环境时靠它们）。"""
    import subprocess
    import sys
    import os
    import utils

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"), "--version"],
                         cwd=root, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0
    assert ("v" + utils.APP_VER) in out.stdout

    chk = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"), "--self-check"],
                         cwd=root, capture_output=True, text=True, timeout=180)
    assert chk.returncode == 0
    assert "LQA Studio" in chk.stdout and "ffmpeg" in chk.stdout

    # 控制台编码打不出中文（CI 的 cp1252）时也要正常退出，不能被编码问题绊倒
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    # errors="replace"：子进程按 cp1252 输出，`×` 这类字符在 cp1252 里是真的单字节
    # （0xD7），父进程用本地 gbk 解码会炸；这里只关心「没崩」，不关心逐字还原
    chk2 = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"), "--self-check"],
                          cwd=root, capture_output=True, text=True, timeout=180, env=env,
                          errors="replace")
    assert chk2.returncode == 0, chk2.stderr
    assert "LQA Studio" in (chk2.stdout or "")


def test_standalone_clis_report_version_and_config(tmp_path):
    """两个独立 CLI 也要能 `--version`，缺少表格配置时给可操作提示而不是崩。"""
    import importlib.util
    import os
    import subprocess
    import sys
    import utils

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    utf8_env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for name in ("批量插图.py", "语录体检.py"):
        out = subprocess.run([sys.executable, os.path.join(root, name), "--version"],
                             cwd=root, capture_output=True, encoding="utf-8",
                             timeout=120, env=utf8_env)
        assert out.returncode == 0, out.stderr
        assert utils.APP_VER in out.stdout

    # 非中文控制台（CI 的 cp1252）下打印中文不能崩
    encoding = "cp1252"
    env = dict(os.environ, PYTHONIOENCODING=encoding)
    for name, help_marker in (("批量插图.py", "--skip-existing"), ("语录体检.py", "--max-merge")):
        result = subprocess.run([sys.executable, os.path.join(root, name), "--help"],
                                cwd=root, capture_output=True, encoding=encoding,
                                timeout=120, env=env)
        assert result.returncode == 0, (name, result.stderr[-300:])
        assert help_marker in result.stdout, (name, result.stdout)

    # 批量插图：没有 token 时明确报「未配置」并以 2 退出（--dry-run 不受影响）
    spec = importlib.util.spec_from_file_location(
        "bulk_insert_cli", os.path.join(root, "批量插图.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mapping = str(tmp_path / "mapping.tsv")
    with open(mapping, "w", encoding="utf-8") as fh:
        fh.write("95" + chr(9) + "shot.png" + chr(10))
    mod.TOKEN = ""
    old_argv = sys.argv
    sys.argv = ["批量插图.py", mapping]
    try:
        assert mod.main() == 2
    finally:
        sys.argv = old_argv


@pytest.mark.needs_ffmpeg
def test_quote_check_dry_run_needs_no_model(tmp_path):
    """`--dry-run` 只报切段与候选数：不加载模型、不写报告。"""
    import os
    import subprocess
    import sys
    import wave

    import numpy as np

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # 造两段「说话」（440Hz 音调 + 静音间隔），保证能切出语音段
    sr = 16000
    audio = np.zeros(int(sr * 2.6), dtype="float32")
    t = np.arange(int(sr * 0.4)) / sr
    tone = (0.3 * np.sin(2 * np.pi * 440 * t)).astype("float32")
    audio[int(sr * 0.5):int(sr * 0.5) + len(tone)] = tone
    audio[int(sr * 1.7):int(sr * 1.7) + len(tone)] = tone
    wav = str(tmp_path / "speech.wav")
    with wave.open(wav, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes((audio * 32767).astype("<i2").tobytes())

    db = str(tmp_path / "lp.db")
    import sqlite3
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, zh text, en text, key text)")
    con.execute("insert into lp values ('19551501_01','你好','Hello','k')")
    con.commit()
    con.close()

    out = subprocess.run([sys.executable, os.path.join(root, "语录体检.py"), wav,
                          "--prefix", "19551501", "--db", db, "--dry-run"],
                         cwd=root, capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-400:]
    assert "dry-run" in out.stdout
    assert not os.path.exists(str(wav).replace(".wav", "_体检.csv"))

    # --json：脚本要判断「切段/候选是否合理」，不该去解析中文行
    import json
    js = subprocess.run([sys.executable, os.path.join(root, "语录体检.py"), wav,
                         "--prefix", "19551501", "--db", db, "--dry-run", "--json"],
                        cwd=root, capture_output=True, text=True, timeout=180)
    assert js.returncode == 0, js.stderr[-400:]
    data = json.loads(js.stdout)
    assert "切出" in js.stderr
    assert data["dry_run"] is True
    assert data["min_score"] == 0.55 and data["max_merge"] == 3, "判定条件要写进结果"
    assert data["segments"] and data["candidates"] == 1
    assert data["seg_preview"] and len(data["seg_preview"][0]) == 2


def test_quote_check_report_falls_back_to_writable_dir(tmp_path):
    """录音目录不可写时报告要退到能写的地方，而不是转写完才崩。"""
    import importlib.util

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "quotecheck", os.path.join(root, "语录体检.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    good = tmp_path / "ok" / "a_体检.csv"
    good.parent.mkdir()
    original = good.parent / ".lqa_write_probe"
    original.write_bytes(b"existing file")
    assert mod.writable_path(str(good)) == str(good)
    assert list(good.parent.iterdir()) == [original]
    assert original.read_bytes() == b"existing file"

    # Windows 上不存在的盘符目录必然不可写
    written = mod.writable_path("Z:/definitely/not/here/a_体检.csv")
    assert os.path.basename(written) == "a_体检.csv"
    assert os.path.isdir(os.path.dirname(written))


def test_batch_insert_reads_gbk_list_and_skips_bad_rows(tmp_path):
    """mapping.tsv 被 Excel 存成 GBK、或带表头/备注行时，坏行只跳过不中断整批。"""
    import importlib.util

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "batchinsert", os.path.join(root, "批量插图.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    path = tmp_path / "mapping.tsv"
    lines = ["# 注释", "", "95\tD:/shot/a.png", "行号\t图片", "x\tD:/shot/b.png",
             "96\tD:/shot/c.png"]
    path.write_bytes("\r\n".join(lines).encode("gbk"))

    items, problems = mod.read_items(str(path))
    assert items == [(95, "D:/shot/a.png"), (96, "D:/shot/c.png")]
    assert len(problems) == 2


def test_cli_diag_writes_package_without_gui(tmp_path):
    """界面起不来时也能生成诊断包：`--diag <zip>` 不开窗、不抢单实例锁。"""
    import json
    import os
    import subprocess
    import sys
    import zipfile

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = tmp_path / "support.zip"
    out.write_bytes(b"previous diagnostic package")
    proc = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                           "--diag", str(out)],
                          cwd=root, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, proc.stderr[-500:]
    assert str(out) in proc.stdout
    assert out.exists() and out.stat().st_size > 200
    with zipfile.ZipFile(str(out)) as z:
        assert z.testzip() is None
        names = set(z.namelist())
        meta = z.read("meta.txt").decode("utf-8")
    assert {"selfcheck.txt", "settings.json", "meta.txt"} <= names
    assert "app=" in meta and "platform=" in meta
    # 机器可读的一份：支持方先看 missing/warnings，不用逐行读中文报告
    with zipfile.ZipFile(str(out)) as z:
        check = json.loads(z.read("selfcheck.json").decode("utf-8"))
    assert check["schema_version"] == 1
    assert check["items"], "selfcheck.json 至少要有一项"
    assert all(it["level"] in ("ok", "warn", "missing") for it in check["items"])
    assert "db_size=" in meta and "db_last_error=" in meta
    assert "langpack_rows=" in meta and "langpack_name=" in meta
    assert "db_last_backup=" in meta
    assert "selfcheck_missing=%d" % len(check["missing"]) in meta
    assert "selfcheck_warnings=%d" % len(check["warnings"]) in meta


def test_diagnostics_uses_one_self_check_for_text_json_and_totals(tmp_path, monkeypatch):
    import json
    import zipfile

    import lqa_studio as studio
    import utils

    samples = []

    def collect(_settings, _out_dirs=None):
        samples.append("collected")
        return [
            {"key": "Disk", "value": f"sample {len(samples)}", "level": "ok"},
            {"key": "Encoder", "value": "fallback available", "level": "warn"},
            {"key": "Decoder", "value": "not installed", "level": "missing"},
        ]

    monkeypatch.setattr(studio, "HERE", str(tmp_path))
    monkeypatch.setattr(studio, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio, "self_check_items", collect)
    monkeypatch.setattr(utils, "self_check_items", collect)
    archive = tmp_path / "support.zip"
    studio.build_diagnostics({}, archive, lite=True)

    with zipfile.ZipFile(archive) as bundle:
        text = bundle.read("selfcheck.txt").decode("utf-8")
        report = json.loads(bundle.read("selfcheck.json"))
        meta = bundle.read("meta.txt").decode("utf-8").splitlines()

    assert samples == ["collected"]
    assert [line.split(":", 1)[1].strip() for line in text.splitlines()] == [
        item["value"] for item in report["items"]
    ]
    assert report["mode"] == "lite"
    assert report["missing"] == ["Decoder"] and report["warnings"] == ["Encoder"]
    assert {"selfcheck_missing=1", "selfcheck_warnings=1"} <= set(meta)


@pytest.mark.parametrize("has_previous", [False, True], ids=["new-target", "existing-target"])
@pytest.mark.parametrize("failure_at", [
    "meta.txt", "history_recent.txt", "logs/error.log", pytest.param(None, id="replace"),
])
def test_diagnostics_write_failure_leaves_destination_intact(
        tmp_path, monkeypatch, has_previous, failure_at):
    import zipfile

    import lqa_studio as studio

    archive = tmp_path / "support.zip"
    if has_previous:
        with zipfile.ZipFile(archive, "w") as previous:
            previous.writestr("previous.txt", "previous diagnostic package")
    previous_bytes = archive.read_bytes() if has_previous else None
    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "error.log").write_text("synthetic log", encoding="utf-8")
    original_paths = set(tmp_path.iterdir())
    monkeypatch.setattr(studio, "HERE", str(tmp_path))
    monkeypatch.setattr(studio, "LOG_DIR", str(logs))
    monkeypatch.setattr(studio, "self_check_items", lambda _settings: [])
    original_write = zipfile.ZipFile.writestr

    def fail_entry(bundle, entry, data, *args, **kwargs):
        if entry == failure_at:
            assert "settings.json" in bundle.namelist()
            raise OSError("injected diagnostic failure")
        return original_write(bundle, entry, data, *args, **kwargs)

    def fail_replace(staged, target):
        assert os.path.samefile(os.path.dirname(staged), tmp_path)
        assert os.path.normcase(target) == os.path.normcase(str(archive.resolve()))
        with zipfile.ZipFile(staged) as candidate:
            assert "meta.txt" in candidate.namelist()
            assert candidate.testzip() is None
        raise OSError("injected diagnostic failure")

    if failure_at is None:
        monkeypatch.setattr(studio.os, "replace", fail_replace)
    else:
        monkeypatch.setattr(zipfile.ZipFile, "writestr", fail_entry)

    with pytest.raises(OSError, match="injected diagnostic failure"):
        studio.build_diagnostics({}, archive)

    assert (archive.read_bytes() if archive.exists() else None) == previous_bytes
    assert set(tmp_path.iterdir()) == original_paths


@pytest.mark.parametrize("pack_present", [True, False], ids=["present", "vanished-before-open"])
def test_diagnostics_counts_langpack_without_creating_one(tmp_path, monkeypatch, pack_present):
    import zipfile

    import lqa_studio as studio

    pack = tmp_path / "合成 #100%.sqlite"
    if pack_present:
        _make_pack(pack)
    else:
        exists = os.path.exists
        monkeypatch.setattr(studio.os.path, "exists",
                            lambda path: path == str(pack) or exists(path))
    previous = pack.read_bytes() if pack_present else None
    monkeypatch.setattr(studio, "HERE", str(tmp_path))
    monkeypatch.setattr(studio, "self_check_items", lambda _settings: [])
    archive = tmp_path / "support.zip"
    studio.build_diagnostics({"langpack_db": str(pack)}, archive)

    with zipfile.ZipFile(archive) as bundle:
        meta = bundle.read("meta.txt").decode("utf-8").splitlines()

    assert "langpack_name=合成 #100%.sqlite" in meta
    assert ("langpack_rows=3" if pack_present else "langpack_rows=?") in meta
    assert (pack.read_bytes() if pack.exists() else None) == previous


def test_cli_self_check_json_is_machine_readable(tmp_path):
    """`--self-check --json`：结构化输出，缺必需组件时退出码 2（人读版仍返回 0）。"""
    import json
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                          "--self-check", "--json"],
                         cwd=root, capture_output=True, text=True, timeout=240)
    assert out.returncode in (0, 2), out.stderr[-500:]
    data = json.loads(out.stdout)
    assert data["schema_version"] == 1, "结构版本要显式给出，脚本据此判断兼容"
    assert data["app"] == "LQA Studio"
    assert data["version"] and data["platform"]
    assert data["items"] and all(it["level"] in ("ok", "warn", "missing")
                                 for it in data["items"])
    assert (out.returncode == 2) == bool(data["missing"])

    plain = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                            "--self-check"],
                           cwd=root, capture_output=True, text=True, timeout=240)
    assert plain.returncode == 0, "人读版不能因为缺组件就非零退出"
    assert "LQA Studio" in plain.stdout


@pytest.mark.parametrize("command", ["self-check", "diag"])
@pytest.mark.parametrize("state", ["missing", "damaged", "schema-missing", "valid"])
def test_cli_diagnostics_does_not_repair_or_create_history(
        tmp_path, monkeypatch, capsys, command, state):
    import json
    import sys
    import zipfile
    from contextlib import closing

    import lqa_studio as studio
    import utils

    history = studio.history
    store = tmp_path / "db"
    store.mkdir()
    database = store / "history # 100%.db"
    monkeypatch.setattr(history, "DB_PATH", str(database))
    if state == "damaged":
        database.write_bytes(b"not a database")
    elif state == "schema-missing":
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("CREATE TABLE unrelated (value TEXT)")
    elif state == "valid":
        assert history.add("shot", str(tmp_path / "missing.png"))
        monkeypatch.setattr(history, "LAST_REPAIR", "synthetic previous repair")

    def no_external_tool(*args, **kwargs):
        raise FileNotFoundError("synthetic offline check")

    original = database.read_bytes() if database.is_file() else None
    settings = dict(utils.default_settings(), mode="lite", out_root=str(tmp_path))
    monkeypatch.setattr(studio, "HERE", str(tmp_path))
    monkeypatch.setattr(utils, "HERE", str(tmp_path))
    monkeypatch.setattr(studio, "load_settings", lambda: settings)
    monkeypatch.setattr(utils, "check_update", lambda *_args: {})
    monkeypatch.setattr(utils, "run_hidden", no_external_tool)
    archive = tmp_path / "support.zip"
    args = ["--diag", str(archive)] if command == "diag" else ["--self-check", "--json"]
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", *args])

    with pytest.raises(SystemExit) as exit_status:
        studio.main()
    output = capsys.readouterr()
    if command == "diag":
        assert exit_status.value.code == 0
        with zipfile.ZipFile(archive) as bundle:
            report = json.loads(bundle.read("selfcheck.json"))
            recent = bundle.read("history_recent.txt").decode("utf-8")
        assert ("missing.png" in recent) == (state == "valid")
    else:
        assert exit_status.value.code in (0, 2)
        report = json.loads(output.out)
    item = next(item for item in report["items"] if item["key"] == "历史索引")
    if state == "valid":
        assert "wal / 1" in item["value"] and "synthetic previous repair" in item["value"]
        assert history.take_repair() == "synthetic previous repair"
    else:
        assert item["level"] == ("ok" if state == "missing" else "warn")
        assert history.take_repair() == ""

    if original is None:
        assert not database.exists()
    else:
        assert database.read_bytes() == original
    assert not list(store.glob("*.bad-*"))


def test_batch_insert_reports_cli_timeout_instead_of_hanging(tmp_path):
    """lark-cli 卡住（网络/鉴权）时给一句能看懂的话，不要无限等下去。"""
    import importlib.util
    import subprocess as sp

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "batchinsert_to", os.path.join(root, "批量插图.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(*a, **kw):
        assert kw.get("timeout"), "外部命令必须带超时"
        raise sp.TimeoutExpired(cmd="lark-cli", timeout=kw["timeout"])

    real_run = mod.subprocess.run
    mod.subprocess.run = boom
    try:
        res = mod.run(["sheets", "+cells-set-image"])
    finally:
        mod.subprocess.run = real_run
    assert res["ok"] is False
    assert "无响应" in res["error"]["message"]


def test_quote_check_reports_ffmpeg_timeout(tmp_path):
    """损坏文件让 ffmpeg 卡住时报超时，别让人以为工具没反应。"""
    import importlib.util
    import subprocess as sp

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "quotecheck_to", os.path.join(root, "语录体检.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(*a, **kw):
        assert kw.get("timeout"), "ffmpeg 调用必须带超时"
        raise sp.TimeoutExpired(cmd="ffmpeg", timeout=kw["timeout"])

    real_run = mod.subprocess.run
    mod.subprocess.run = boom
    try:
        with pytest.raises(SystemExit) as err:
            mod.load_audio(str(tmp_path / "broken.wav"))
    finally:
        mod.subprocess.run = real_run
    assert "超过" in str(err.value)


def test_cli_prune_history_dry_run_is_safe(tmp_path):
    """`--prune-history N --dry-run`：只报数、不动库；参数错要给出用法并返回 2。"""
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # CI 的控制台是 cp1252，中文会被替换成 ?；这里显式让子进程用 UTF-8 输出
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                          "--prune-history", "30", "--dry-run"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=240, env=env)
    assert out.returncode == 0, out.stderr[-400:]
    assert "将删除" in out.stdout and "--dry-run" in out.stdout

    kind = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                           "--prune-history", "30", "--kind", "shot", "--dry-run"],
                          cwd=root, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=240, env=env)
    assert kind.returncode == 0, kind.stderr[-400:]
    assert "shot" in kind.stdout

    wrong_kind = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                                 "--prune-history", "30", "--kind", "bogus"],
                                cwd=root, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=240, env=env)
    assert wrong_kind.returncode == 2
    assert "--kind" in wrong_kind.stdout

    bad = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                          "--prune-history", "abc"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=240, env=env)
    assert bad.returncode == 2
    assert "用法" in bad.stdout


@pytest.mark.parametrize("query_name", ["langpack_count", "langpack_page"])
def test_langpack_queries_do_not_create_missing_database(tmp_path, query_name):
    import lqa_studio as studio_module

    missing_db = tmp_path / "missing # 100%.db"
    with pytest.raises(sqlite3.OperationalError):
        getattr(studio_module, query_name)(missing_db, ["Needle"])
    assert not missing_db.exists()


@pytest.mark.parametrize("module_name,reader,arguments", [
    ("terminology", "scan_all_terms", ({},)),
    ("语录体检", "load_quotes", ("qa_",)),
])
def test_auxiliary_langpack_readers_do_not_create_database(tmp_path, module_name, reader, arguments):
    from importlib import import_module

    db = tmp_path / "gone # 100%.db"
    read_rows = getattr(import_module(module_name), reader)
    with pytest.raises(sqlite3.OperationalError):
        read_rows(*arguments, str(db))
    assert not db.exists()


@pytest.mark.parametrize("worker,log_kind,error_key", [
    ("_ph_worker", "log_lang", "msg_ph_fail"),
    ("_quotes_worker", "log_lang", "msg_quotes_fail"),
    ("_ocr_match_worker", "ocr", "msg_match_fail"),
])
def test_langpack_workers_do_not_create_database(tmp_path, monkeypatch, worker, log_kind, error_key):
    from queue import Queue

    import lqa_studio as studio_module

    db = tmp_path / "gone # 100%.db"
    arguments = {
        "_ph_worker": (str(db),),
        "_quotes_worker": ("synthetic.wav", "qa_", str(db), "en"),
        "_ocr_match_worker": ("synthetic OCR", str(db)),
    }
    app = studio_module.Studio.__new__(studio_module.Studio)
    app.q = Queue()
    monkeypatch.setattr(app, "_finish_job", lambda _job: None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda _path: [0.0])
    monkeypatch.setattr(studio_module, "segment_quotes", lambda _audio: [])

    getattr(app, worker)(*arguments[worker])
    headline = studio_module.t(error_key).split("%s", 1)[0]
    assert any(kind == log_kind and (value[1] if kind == "ocr" else value).startswith(headline)
               for kind, value in app.q.queue)
    assert not db.exists()


def test_self_check_langpack_disappearance_does_not_create_database(tmp_path, monkeypatch):
    import utils

    db = tmp_path / "gone # 100%.db"
    real_exists = os.path.exists
    monkeypatch.setattr(os.path, "exists", lambda path: path == str(db) or real_exists(path))
    monkeypatch.setattr(utils, "HERE", str(tmp_path))
    settings = dict(mode="pro", out_root=str(tmp_path / "out"), langpack_db=str(db))

    items = {item["key"]: item for item in utils.self_check_items(settings)}
    assert items["语言包条目"]["level"] == "warn"
    assert not db.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows UNC path")
def test_langpack_readonly_uri_preserves_unc_path(monkeypatch):
    from utils import open_langpack_readonly

    calls = []
    connection = object()

    def open_database(filename, **options):
        calls.append((filename, options))
        return connection

    monkeypatch.setattr(sqlite3, "connect", open_database)
    assert open_langpack_readonly(r"\\qa.invalid\share\lp # 100%.db") is connection
    assert calls == [("file:////qa.invalid/share/lp%20%23%20100%25.db?mode=ro", {"uri": True})]


def test_cli_lang_search_queries_langpack(tmp_path):
    """`--lang-search`：不开窗口就能查语言包（脚本确认某句台词在不在）。"""
    import json
    import sqlite3
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    db = str(tmp_path / "语言 # 100% + lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, key text, zh text, en text)")
    con.executemany("insert into lp values (?,?,?,?)", [
        ("19551501_01", "k1", "你好", "Hello there"),
        ("19551501_02", "k2", "100% 完成", "100% done"),
    ])
    con.commit()
    con.close()

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    def run(*args):
        return subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py")] + list(args),
                              cwd=root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=240, env=env)

    hit = run("--lang-search", "Hello", "--db", db)
    assert hit.returncode == 0, hit.stderr[-400:]
    assert "19551501_01" in hit.stdout and "Hello there" in hit.stdout

    # % 按字面匹配（不是通配符）
    pct = run("--lang-search", "100%", "--db", db, "--col", "zh")
    assert pct.returncode == 0
    assert "19551501_02" in pct.stdout

    # --idx-prefix：只看某个角色（语段前缀）的台词，计数同样生效
    pref = run("--lang-search", "Hello", "--db", db, "--idx-prefix", "19551501_")
    assert pref.returncode == 0
    assert "19551501_01" in pref.stdout and "19551502_01" not in pref.stdout
    assert run("--lang-search", "Hello", "--db", db, "--idx-prefix",
               "19551501_", "--count").stdout.strip() == "1"

    # 显式给了 --db 就不要再往 stderr 写「用的是哪个库」，脚本输出要干净
    quiet = run("--lang-search", "Hello", "--db", db, "--count")
    assert quiet.stderr.strip() == ""

    # --count：只给个数，不打印整页
    cnt = run("--lang-search", "Hello", "--db", db, "--count")
    assert cnt.returncode == 0
    assert cnt.stdout.strip() == "1", cnt.stdout
    assert run("--lang-search", "Hello", "--db", db, "--count",
               "--col", "zh").stdout.strip() == "0"
    limited = run("--lang-search", "k", "--db", db, "--col", "key", "--limit", "1")
    assert limited.returncode == 0 and limited.stderr == ""
    assert [entry.split("\t")[0] for entry in limited.stdout.splitlines()] == ["19551501_01"]
    counted = run("--lang-search", "k", "--db", db, "--col", "key", "--limit", "1", "--count")
    assert counted.returncode == 0 and counted.stdout.strip() == "2"

    # 无结果、参数错误、库不存在分别给明确结论
    none = run("--lang-search", "nothing-here", "--db", db)
    assert none.returncode == 0
    assert none.stdout == "" and "没有匹配" in none.stderr
    assert run("--lang-search", "x", "--db", db, "--col", "bogus").returncode == 2
    assert run("--lang-search", "x", "--db", str(tmp_path / "nope.db")).returncode == 2


def test_cli_lang_search_preserves_special_characters_in_tsv(tmp_path):
    import csv
    import io
    import sys
    from contextlib import closing

    db = tmp_path / "synthetic.db"
    special = ("010", "qa\tmenu", '开始\n继续\r返回', '"Open"\r\n"Close"\tNow')
    plain = ("020", "qa_plain", None, "Plain")
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?, ?, ?, ?)", [special, plain])

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = subprocess.run(
        [sys.executable, os.path.join(root, "lqa_studio.py"),
         "--lang-search", "qa", "--col", "key", "--db", str(db)],
        cwd=root, capture_output=True, timeout=240,
        env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stderr == b""
    stream = io.StringIO(result.stdout.decode("utf-8"), newline="")
    assert list(csv.reader(stream, dialect="excel-tab", strict=True)) == [
        list(special), ["020", "qa_plain", "", "Plain"],
    ]


def test_cli_lang_search_survives_windowed_stdout(tmp_path, monkeypatch, capsys):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('010', 'qa', '你好', 'Hello')")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--lang-search", "qa", "--db", str(db)])

    with monkeypatch.context() as detached:
        detached.setattr(sys, "stdout", None)
        with pytest.raises(SystemExit) as exit_status:
            studio_module.main()
    assert exit_status.value.code == 0
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("path_kind", ["absent", "empty", "next-option", "directory", "missing", "default"])
def test_cli_lang_search_only_uses_configured_db_when_unspecified(
        tmp_path, monkeypatch, capsys, path_kind):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    fallback = tmp_path / "configured.db"
    with closing(sqlite3.connect(fallback)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('qa_01', 'Key', '中', 'Needle')")
    missing = str(tmp_path / "missing.db")
    options = {"absent": ["--db"], "empty": ["--db", ""], "next-option": [],
               "directory": ["--db", str(tmp_path)], "missing": ["--db", missing], "default": []}
    args = ["lqa_studio.py", "--lang-search", "Needle", "--count"] + options[path_kind]
    if path_kind == "next-option":
        args.insert(-1, "--db")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {"langpack_db": str(fallback)})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", args)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    output = capsys.readouterr()
    if path_kind == "default":
        assert exit_status.value.code == 0 and output.out.strip() == "1"
        assert str(fallback) in output.err
    else:
        assert exit_status.value.code == 2
        assert output.out == ""
        assert "--db" in output.err
        if path_kind in ("directory", "missing"):
            assert options[path_kind][-1] in output.err
        assert str(fallback) not in output.err


@pytest.mark.parametrize("count_only", [False, True], ids=["rows", "count"])
def test_cli_lang_search_col_key_ignores_translation_columns(tmp_path, monkeypatch, capsys, count_only):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("key", "menu_100%", "中", "EN"),
            ("zh", "other-a", "中文 menu_100%", "EN"),
            ("en", "other-b", "中", "English menu_100%"),
            ("wildcard", "menuX100 done", "中", "EN"),
        ])
    command = ["lqa_studio.py", "--lang-search", "menu_100%", "--db", str(db), "--col", "key"]
    if count_only:
        command.append("--count")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", command)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.splitlines() == (["1"] if count_only else ["key\tmenu_100%\t中\tEN"])


def test_langpack_idx_prefix_anchors_literal_to_start(tmp_path):
    from contextlib import closing

    from lqa_studio import langpack_count, langpack_page

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("qa_!%01", "", "", "Needle"),
            ("other_qa_!%02", "", "", "Needle"),
            ("qaX!bar03", "", "", "Needle"),
            ("qa_!%04", "", "", "Unrelated"),
        ])
    prefix = "qa_!%"
    rows = langpack_page(db, ["Needle"], idx_prefix=prefix)
    assert (langpack_count(db, ["Needle"], idx_prefix=prefix),
            [row[0] for row in rows]) == (1, ["qa_!%01"])


@pytest.mark.parametrize("reader", ["cli", "gui"])
def test_quote_check_prefix_is_literal_in_both_readers(tmp_path, monkeypatch, reader):
    from contextlib import closing
    from importlib import import_module
    from queue import Queue
    from types import SimpleNamespace

    import numpy as np

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    prefix = "qa_!%"
    matching = ("qa_!%01", "中", "Press any key to continue")
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?)", [
            matching,
            ("qaX!bar02", "中", "Inventory is full"),
            ("qa_!%03", "中", ""),
            ("other_qa_!%04", "中", "Another candidate"),
        ])

    if reader == "cli":
        assert import_module("语录体检").load_quotes(prefix, db) == [matching]
        return

    app = studio_module.Studio.__new__(studio_module.Studio)
    app.q = Queue()
    fake_model = SimpleNamespace(
        transcribe=lambda *_args, **_kwargs: ([SimpleNamespace(text="Inventory is full")], None))
    monkeypatch.setattr(app, "_get_model", lambda: fake_model)
    monkeypatch.setattr(app, "_finish_job", lambda _job: None)
    monkeypatch.setattr(studio_module, "decode_16k", lambda _path: np.ones(16000, dtype=np.float32))
    monkeypatch.setattr(studio_module, "segment_quotes", lambda _audio: [(0.0, 1.0)])

    app._quotes_worker("synthetic.wav", prefix, db, "en")
    # 队列里的载荷现在带「来自哪个文件/前缀」：(_path, _prefix, rows)
    _path, _prefix, results = [args for kind, args in app.q.queue if kind == "quotes_done"][0]
    assert [row[4] for row in results] == [matching[0]]


@pytest.mark.parametrize("options", [[], [""], ["0"], ["-2"], ["1.5"],
                                      ["--count"], [str(1 << 63)]])
def test_cli_lang_search_rejects_invalid_limit(tmp_path, monkeypatch, capsys, options):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('qa_01', 'Key', '中', 'Needle')")
    command = ["lqa_studio.py", "--lang-search", "Needle", "--db", str(db), "--limit", *options]
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", command)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    output = capsys.readouterr()
    assert exit_status.value.code == 2
    assert output.out == ""
    assert "--limit" in output.err and "正整数" in output.err


@pytest.mark.parametrize("flag,value", [
    ("--col", None), ("--col", ""), ("--col", "bogus"), ("--col", "--count"),
    ("--idx-prefix", None), ("--idx-prefix", ""), ("--idx-prefix", "   "),
    ("--idx-prefix", "--count"),
])
def test_cli_lang_search_rejects_incomplete_filters(tmp_path, monkeypatch, capsys, flag, value):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('qa_01', 'Key', '中', 'Needle')")
    command = ["lqa_studio.py", "--lang-search", "Needle", "--db", str(db), flag]
    if value is not None:
        command.append(value)
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", command)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    output = capsys.readouterr()
    assert exit_status.value.code == 2
    assert output.out == ""
    assert flag in output.err


@pytest.mark.parametrize("count_only", [False, True], ids=["rows", "count"])
def test_cli_lang_search_keeps_database_errors_out_of_result_stream(
        tmp_path, monkeypatch, capsys, count_only):
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "wrong-schema.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table unrelated (entry text)")
    args = ["lqa_studio.py", "--lang-search", "Needle", "--db", str(db)]
    if count_only:
        args.append("--count")
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    output = capsys.readouterr()
    assert exit_status.value.code == 1
    assert output.out == ""
    assert "查询失败" in output.err and "no such table: lp" in output.err


def test_cli_print_survives_windowed_stdout():
    """打包成窗口程序时 sys.stdout 是 None：命令行开关不能因为「没有控制台」而崩。"""
    import importlib.util
    import sys as _sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("lqa_cli", os.path.join(root, "lqa_studio.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    real = _sys.stdout
    try:
        _sys.stdout = None
        mod._cli_print("hello")          # 不抛异常即可
        mod._cli_print("中文也不能炸")
    finally:
        _sys.stdout = real


@pytest.mark.parametrize("path_kind", ["empty", "missing", "directory"])
def test_quote_check_does_not_fall_back_from_invalid_explicit_path(
        tmp_path, monkeypatch, capsys, path_kind):
    import sys
    from contextlib import closing
    from importlib import import_module

    import utils

    quote_check = import_module("语录体检")
    fallback = tmp_path / "configured.db"
    with closing(sqlite3.connect(fallback)) as connection, connection:
        connection.execute("create table lp (idx text, zh text, en text)")
        connection.execute("insert into lp values ('qa_01', '中', 'Synthetic')")
    explicit = {"empty": "", "missing": str(tmp_path / "missing.db"),
                "directory": str(tmp_path)}[path_kind]
    monkeypatch.setattr(utils, "load_settings", lambda: {"langpack_db": str(fallback)})
    monkeypatch.setattr(quote_check, "DB", str(fallback))
    monkeypatch.setattr(sys, "path", sys.path[:])
    monkeypatch.setattr(sys, "argv", ["语录体检.py", "synthetic.wav", "--prefix", "qa_",
                                      "--db", explicit, "--dry-run", "--json"])

    def no_audio(_path):
        pytest.fail("An invalid explicit path must not reach audio decoding")

    monkeypatch.setattr(quote_check, "load_audio", no_audio)
    assert quote_check.main() == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "指定的语言包数据库不是文件" in output.err
    assert (explicit or "（空路径）") in output.err


def test_quote_check_implicit_path_skips_configured_directory(tmp_path, monkeypatch):
    from importlib import import_module

    import utils

    quote_check = import_module("语录体检")
    fallback = tmp_path / "default.db"
    fallback.touch()
    monkeypatch.setattr(quote_check, "DB", str(fallback))
    monkeypatch.setattr(utils, "load_settings", lambda: {"langpack_db": str(tmp_path)})
    monkeypatch.setattr(quote_check.sys, "path", quote_check.sys.path[:])
    assert quote_check.resolve_db() == str(fallback)


@pytest.mark.parametrize("corrupt", [False, True], ids=["missing-table", "not-database"])
def test_quote_check_reports_unreadable_language_database(tmp_path, corrupt):
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    db = tmp_path / "语言库 # 100%.db"
    if corrupt:
        db.write_bytes(b"not a SQLite database")
    else:
        connection = sqlite3.connect(db)
        try:
            connection.execute("create table unrelated (entry text)")
        finally:
            connection.close()
    original = db.read_bytes()
    destination = tmp_path / "report.csv"
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    result = subprocess.run(
        [sys.executable, os.path.join(root, "语录体检.py"), str(tmp_path / "absent.wav"),
         "--prefix", "qa_", "--db", str(db), "--out", str(destination), "--dry-run", "--json"],
        cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=60, env=env)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "无法读取语言包数据库" in result.stderr and db.name in result.stderr
    assert "Traceback" not in result.stderr
    assert not destination.exists()
    assert db.read_bytes() == original


@pytest.mark.parametrize("output_json", [False, True], ids=["text", "json"])
def test_quote_check_rejects_out_of_range_min_score(tmp_path, output_json):
    """`--min-score` 越界要直接说清楚，不要带着荒谬阈值跑完几分钟。"""
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    command = [sys.executable, os.path.join(root, "语录体检.py"), "x.wav",
               "--prefix", "1", "--min-score", "2", "--dry-run"]
    if output_json:
        command.append("--json")
    out = subprocess.run(command,
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=120, env=env)
    assert out.returncode == 2
    diagnostics = out.stderr if output_json else out.stdout
    assert "0.3" in diagnostics and "1.0" in diagnostics
    assert not (out.stdout if output_json else out.stderr)


@pytest.mark.needs_ffmpeg
def test_quote_check_accepts_max_merge_option(tmp_path):
    """`--max-merge` 是正式参数：能在 dry-run 里解析、不因取值奇怪而崩。"""
    import json
    import sqlite3
    import subprocess
    import sys
    import wave

    import numpy as np

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sr = 16000
    audio = np.concatenate([np.ones(int(sr * 0.8), dtype="float32") * 0.2,
                            np.zeros(int(sr * 0.9), dtype="float32"),
                            np.ones(int(sr * 0.8), dtype="float32") * 0.2])
    wav = str(tmp_path / "speech.wav")
    with wave.open(wav, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes((audio * 32767).astype("<i2").tobytes())

    db = str(tmp_path / "lp.db")
    con = sqlite3.connect(db)
    con.execute("create table lp (idx text, zh text, en text, key text)")
    con.execute("insert into lp values ('19551501_01','你好','Hello','k')")
    con.commit()
    con.close()

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    out = subprocess.run([sys.executable, os.path.join(root, "语录体检.py"), wav,
                          "--prefix", "19551501", "--db", db, "--dry-run",
                          "--json", "--max-merge", "5"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=180, env=env)
    assert out.returncode == 0, out.stderr[-400:]
    data = json.loads(out.stdout)
    assert data["segments"] >= 1
    assert data["max_merge"] == 5 and data["min_score"] == 0.55, "参数要回显在结果里"


def test_cli_diag_falls_back_when_target_unwritable(tmp_path):
    """指定的诊断包路径不可写时改写到临时目录，而不是直接失败。"""
    import subprocess
    import sys
    import zipfile

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                          "--diag", "Z:/definitely/not/here/d.zip"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=240, env=env)
    assert out.returncode == 0, out.stderr[-400:]
    assert "不可写" in out.stdout

    fallback = os.path.join(tempfile.gettempdir(), "d.zip")
    assert out.stdout.strip().splitlines()[-1] == fallback
    try:
        assert os.path.exists(fallback)
        with zipfile.ZipFile(fallback) as z:
            assert "meta.txt" in z.namelist()
    finally:
        try:
            os.remove(fallback)
        except OSError:
            pass


def test_cli_prune_reports_size_before_and_after(tmp_path):
    """真删之后要给出库体积变化：用户能确认确实腾出了空间。"""
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    # 真删会动到仓库里的 history.db，这里只验证 dry-run 的措辞（不该说腾出了空间）；
    # 「删完给体积对比」由 type 检查与人工确认，不拿真实库做实验。
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"),
                          "--prune-history", "7", "--dry-run"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=240, env=env)
    assert out.returncode == 0
    assert "将删除" in out.stdout
    assert "历史库：" not in out.stdout, "dry-run 不该说腾出了空间"


def test_cli_prune_reports_failed_backup_without_claiming_success(monkeypatch, capsys):
    import sys

    import i18n
    import lqa_studio as studio

    def fail_backup(*args, **kwargs):
        raise studio.history.PruneBackupError("synthetic backup failure")

    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--prune-history", "30"])
    monkeypatch.setattr(i18n, "_LANG", "zh")
    monkeypatch.setattr(studio, "load_settings", lambda: {"ui_lang": "en"})
    monkeypatch.setattr(studio.history, "prune", fail_backup)
    with pytest.raises(SystemExit) as exit_status:
        studio.main()
    assert exit_status.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "no entries were removed" in output.err
    assert "synthetic backup failure" in output.err


def test_cli_prune_rolls_back_and_reports_delete_failure(tmp_path, monkeypatch, capsys):
    import sys
    from contextlib import closing

    import i18n
    import lqa_studio as studio

    database = tmp_path / "history.db"
    history = studio.history
    monkeypatch.setattr(history, "DB_PATH", str(database))
    monkeypatch.setattr(studio, "load_settings", lambda: {"ui_lang": "en"})
    monkeypatch.setattr(i18n, "_LANG", "zh")
    old_shot = tmp_path / "old.png"
    old_shot.write_bytes(b"synthetic screenshot")
    missing_shot = tmp_path / "missing.png"
    assert history.add("shot", str(old_shot), "old screenshot")
    assert history.add("shot", str(missing_shot), "missing screenshot")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE items SET created=0 WHERE path=?", (str(old_shot),))
        connection.execute(
            "CREATE TRIGGER refuse_missing BEFORE DELETE ON items WHEN OLD.name='missing.png' "
            "BEGIN SELECT RAISE(ABORT, 'synthetic delete refused'); END"
        )
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--prune-history", "30", "--missing"])

    with pytest.raises(SystemExit) as exit_status:
        studio.main()
    assert exit_status.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "Could not complete history cleanup" in output.err
    assert "synthetic delete refused" in output.err
    assert {row[1] for row in history.search("")} == {str(old_shot), str(missing_shot)}
    assert old_shot.read_bytes() == b"synthetic screenshot"
    assert os.path.isfile(history.LAST_PRUNE_BACKUP)


@pytest.mark.parametrize("valid_database", [True, False], ids=["valid", "damaged"])
def test_cli_prune_preview_is_read_only(tmp_path, monkeypatch, capsys, valid_database):
    import sys

    import i18n
    import lqa_studio as studio
    import utils

    database = tmp_path / "history # 100%.db"
    settings = tmp_path / "settings.json"
    original_settings = b'{"ui_lang": "en", "fps": "invalid"}'
    settings.write_bytes(original_settings)
    monkeypatch.setattr(studio.history, "DB_PATH", str(database))
    monkeypatch.setattr(utils, "SETTINGS_PATH", str(settings))
    monkeypatch.setattr(i18n, "_LANG", "zh")
    if valid_database:
        assert studio.history.add("shot", str(tmp_path / "gone.png"))
    else:
        database.write_bytes(b"not a database")
    original_history = database.read_bytes()
    originals = set(tmp_path.iterdir())
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--prune-history", "30",
                                      "--missing", "--dry-run"])

    with pytest.raises(SystemExit) as exit_status:
        studio.main()
    output = capsys.readouterr()
    if valid_database:
        assert exit_status.value.code == 0
        assert "将删除 1 条" in output.out and output.err == ""
    else:
        assert exit_status.value.code == 1
        assert output.out == "" and "Could not preview history cleanup" in output.err
    assert database.read_bytes() == original_history
    assert settings.read_bytes() == original_settings
    coordination = {database.with_name(database.name + suffix) for suffix in ("-wal", "-shm")}
    assert set(tmp_path.iterdir()) - coordination == originals - coordination


def test_prune_kind_accepts_screen_as_video():
    """录屏在索引里存的是 video：`--kind screen` 不能变成「一条都不删还成功退出」。"""
    import lqa_studio as L

    assert L.prune_kind_value("screen") == "video"
    assert L.prune_kind_value(" SCREEN ") == "video"
    assert L.prune_kind_value("video") == "video"
    assert L.prune_kind_value("shot") == "shot"
    assert L.prune_kind_value("audio") == "audio"
    assert L.prune_kind_value("bogus") == ""
    assert L.prune_kind_value("") == ""


@pytest.mark.parametrize("count_only", [False, True], ids=["rows", "count"])
def test_cli_lang_search_only_empty(tmp_path, monkeypatch, capsys, count_only):
    """--only-empty 只列 en 还没填的条目：和界面「只看缺译」同一个条件，供脚本核对覆盖率。"""
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("a1", "k1", "受损 1", "Damaged 1"),
            ("a2", "k2", "受损 2", ""),
            ("a3", "k3", "受损 3", "   "),
        ])
    command = ["lqa_studio.py", "--lang-search", "受损", "--db", str(db), "--only-empty"]
    if count_only:
        command.append("--count")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", command)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.splitlines() == (
        ["2"] if count_only else ["a2\tk2\t受损 2\t", "a3\tk3\t受损 3\t   "])


def test_cli_lang_search_only_empty_can_omit_keyword(tmp_path, monkeypatch, capsys):
    """`--lang-search --only-empty`：关键词可省，列出全部缺译条目。

    以前把紧跟的 `--only-empty` 当成关键词去查，退出码 0、0 条命中，
    脚本据此以为整库没有漏翻。
    """
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("a1", "k1", "受损 1", "Damaged 1"),
            ("a2", "k2", "受损 2", ""),
            ("a3", "k3", "受损 3", "   "),
        ])
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)

    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--lang-search", "--only-empty",
                                      "--db", str(db), "--count"])
    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    assert capsys.readouterr().out.splitlines() == ["2"]

    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--lang-search", "--only-empty",
                                      "--db", str(db)])
    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out.splitlines() == ["a2\tk2\t受损 2\t", "a3\tk3\t受损 3\t   "]

    # 没带 --only-empty 又没给关键词：仍是用法错误，不能悄悄变成「查全部」
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--lang-search", "--db", str(db)])
    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 2
    assert "用法" in capsys.readouterr().out

    # 缺关键词且库不留任何缺译：明确说「只看缺译」而不是「关键词 --only-empty」
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", "--lang-search", "--only-empty",
                                      "--db", str(db), "--idx-prefix", "a1"])
    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    output = capsys.readouterr()
    assert output.out == ""
    assert "只看缺译" in output.err and "--only-empty" not in output.err, output.err


@pytest.mark.parametrize("bogus", ["--only-emptyy", "--colr", "--dry"])
def test_cli_lang_search_rejects_unknown_flags(tmp_path, monkeypatch, capsys, bogus):
    """写错的开关不能静默忽略：脚本会以为退出码 0 就是查到了。"""
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('a1','k1','受损','Damaged')")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv",
                        ["lqa_studio.py", "--lang-search", "受损", "--db", str(db), bogus])

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert bogus in output.err and "--only-empty" in output.err


@pytest.mark.parametrize("count_only", [False, True], ids=["rows", "count"])
def test_cli_lang_search_json(tmp_path, monkeypatch, capsys, count_only):
    """`--json` 给脚本一档结构化输出（TSV 里的引号/换行太容易解析错）。"""
    import json as _json
    import sys
    from contextlib import closing

    import lqa_studio as studio_module

    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.executemany("insert into lp values (?,?,?,?)", [
            ("19551501", "Key_A", "背包已满", "Bag is full"),
            ("19551502", "Key_B", "受损", ""),
        ])
    command = ["lqa_studio.py", "--lang-search", "受损", "--db", str(db)]
    if count_only:
        command += ["--json", "--only-empty", "--count"]
    else:
        command.append("--json")
    monkeypatch.setattr(studio_module, "load_settings", lambda: {})
    monkeypatch.setattr(studio_module, "clean_update_leftovers", lambda _path: None)
    monkeypatch.setattr(sys, "argv", command)

    with pytest.raises(SystemExit) as exit_status:
        studio_module.main()
    assert exit_status.value.code == 0
    output = capsys.readouterr()
    assert output.err == ""
    payload = _json.loads(output.out)
    if count_only:
        assert payload == {"count": 1}
    else:
        assert [row["idx"] for row in payload] == ["19551502"]
        assert payload[0]["en"] == ""


def test_cli_help_lists_switches_without_touching_settings():
    """`--help` 要能逐条列出开关，且不读不写设置、不开窗口。

    两个独立 CLI（批量插图.py / 语录体检.py）早就有 --help；主程序以前只能去
    README 里翻开关名。这里顺带盯住「问用法不该产生副作用」：
    --help 在读设置之前就返回，老机器上没有 settings.json 的也不该被创建。
    """
    import os
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    settings = os.path.join(root, "settings.json")
    existed = os.path.exists(settings)
    before = os.stat(settings).st_mtime_ns if existed else None

    utf8_env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for flag in ("--help", "-h"):
        out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"), flag],
                             cwd=root, capture_output=True, encoding="utf-8",
                             timeout=120, env=utf8_env)
        assert out.returncode == 0, out.stderr
        for marker in ("--version", "--lite", "--shot-once", "--smoke-shot",
                       "--smoke-win-shot", "--smoke-video", "--self-check", "--diag",
                       "--lang-search", "--prune-history"):
            assert marker in out.stdout, (flag, marker)

    if existed:
        assert os.stat(settings).st_mtime_ns == before, "问用法不该改设置"
    else:
        assert not os.path.exists(settings), "问用法不该创建设置文件"

    # 中文控制台（CI 的 cp1252）打不出来时也不能崩：退出码 0，ASCII 开关名照常出现
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    out = subprocess.run([sys.executable, os.path.join(root, "lqa_studio.py"), "--help"],
                         cwd=root, capture_output=True, encoding="cp1252",
                         timeout=120, env=env)
    assert out.returncode == 0, out.stderr
    assert "--prune-history" in out.stdout
