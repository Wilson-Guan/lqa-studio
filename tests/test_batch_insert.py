# -*- coding: utf-8 -*-
"""`批量插图.py` 的写入前自检（往真实表格写图，写错行很难擦）。"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    path = os.path.join(ROOT, "批量插图.py")
    spec = importlib.util.spec_from_file_location("batch_insert", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_missing_file_blocks_writes(tmp_path):
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    fatal, notes = mod.check_items([(95, str(img)), (96, str(tmp_path / "nope.png"))])
    assert any("图片不存在" in f for f in fatal)
    assert not notes


def test_duplicate_row_blocks_writes(tmp_path):
    """同一格写两次，最后留下哪张说不准，必须拦下。"""
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    fatal, _ = mod.check_items([(95, str(img)), (95, str(img))])
    assert any("行号重复" in f for f in fatal)


def test_unsorted_rows_only_warn(tmp_path):
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    fatal, notes = mod.check_items([(96, str(img)), (95, str(img))])
    assert fatal == []
    assert notes and "递增" in notes[0]


def test_verify_miss_is_a_failure_exit_code(tmp_path, monkeypatch, capsys):
    """回读不到图（表格里其实没有）= 失败：退出码不能是 0。"""
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    tsv = tmp_path / "m.tsv"
    tsv.write_text("95\t%s\n" % img, encoding="utf-8")

    monkeypatch.setattr(mod, "TOKEN", "tok")
    monkeypatch.setattr(mod, "SHEET", "sheet")
    monkeypatch.setattr(mod, "set_image", lambda row, path: {"ok": True, "data": {"file_token": "ft"}})
    monkeypatch.setattr(mod, "verify", lambda row: False)
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv), "--verify"])

    assert mod.main() == 2
    out = capsys.readouterr().out
    assert "回读不到" in out

    # 回读正常时仍然是 0
    monkeypatch.setattr(mod, "verify", lambda row: True)
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv), "--verify"])
    assert mod.main() == 0


def test_skip_existing_avoids_reupload(tmp_path, monkeypatch, capsys):
    """中断后重跑：已有图的格子不再传一遍，也不算失败。"""
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    tsv = tmp_path / "m.tsv"
    tsv.write_text("95\t%s\n96\t%s\n" % (img, img), encoding="utf-8")

    monkeypatch.setattr(mod, "TOKEN", "tok")
    monkeypatch.setattr(mod, "SHEET", "sheet")
    monkeypatch.setattr(mod, "verify", lambda row: row == 95)      # 95 已有图
    written = []
    monkeypatch.setattr(mod, "set_image",
                        lambda row, path: (written.append(row) or
                                           {"ok": True, "data": {"file_token": "ft"}}))
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv), "--skip-existing"])

    assert mod.main() == 0
    assert written == [96], "已有图的格子不该重传"
    out = capsys.readouterr().out
    assert "SKIP" in out and "跳过 1" in out


def test_without_skip_existing_still_writes_everything(tmp_path, monkeypatch):
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    tsv = tmp_path / "m.tsv"
    tsv.write_text("95\t%s\n" % img, encoding="utf-8")

    monkeypatch.setattr(mod, "TOKEN", "tok")
    monkeypatch.setattr(mod, "SHEET", "sheet")
    monkeypatch.setattr(mod, "verify", lambda row: True)
    written = []
    monkeypatch.setattr(mod, "set_image",
                        lambda row, path: (written.append(row) or
                                           {"ok": True, "data": {"file_token": "ft"}}))
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv)])
    assert mod.main() == 0
    assert written == [95]


def test_column_comes_from_settings():
    """截图列跟设置走（以前写死 I）：改成 J 的机器会被脚本写到 I。"""
    mod = _load()
    assert mod.column_from({"feishu_col": "J"}) == "J"
    assert mod.column_from({"feishu_col": " ab "}) == "AB"
    assert mod.column_from({}) == "I"
    assert mod.column_from({"feishu_col": "i"}) == "I"
    # 非法列：返回空串，main() 在真写时拒跑
    assert mod.column_from({"feishu_col": "I; rm -rf"}) == ""
    assert mod.column_from({"feishu_col": "ABC"}) == ""


def test_invalid_column_refuses_to_write(tmp_path, monkeypatch, capsys):
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    tsv = tmp_path / "m.tsv"
    tsv.write_text("95\t%s\n" % img, encoding="utf-8")
    monkeypatch.setattr(mod, "TOKEN", "tok")
    monkeypatch.setattr(mod, "SHEET", "sheet")
    monkeypatch.setattr(mod, "COL_VALID", False)
    monkeypatch.setattr(mod, "COL", "I")
    monkeypatch.setattr(sys, "argv", ["批量插图.py", str(tsv)])
    written = []
    monkeypatch.setattr(mod, "set_image", lambda row, path: written.append(row) or {"ok": True})

    assert mod.main() == 2
    assert written == [], "列不合法时不该写任何一格"
    assert "截图列不对" in capsys.readouterr().out


def test_unknown_flag_blocks_batch_write(tmp_path, monkeypatch, capsys):
    """写错的开关不能被静默忽略：`--dryrun` 拼错绝不能变成真写表格。"""
    mod = _load()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    tsv = tmp_path / "m.tsv"
    tsv.write_text("95\t%s\n" % img, encoding="utf-8")
    written = []
    monkeypatch.setattr(mod, "set_image",
                        lambda row, path: (written.append(row) or
                                           {"ok": True, "data": {"file_token": "ft"}}))
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv), "--dryrun"])
    assert mod.main() == 2
    out = capsys.readouterr()
    assert written == [] and out.out == ""
    assert "--dryrun" in out.err and "--dry-run" in out.err

    # 开关写在路径前面也认（以前把 "--dry-run" 当成路径去读）
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", "--dry-run", str(tsv)])
    assert mod.main() == 0
    assert written == []
    assert "[dry]" in capsys.readouterr().out

    # 多给一个路径：宁可不写，也别猜用哪个
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py", str(tsv), str(tsv)])
    assert mod.main() == 2
    out = capsys.readouterr()
    assert written == [] and "只能给一个" in out.err

    # 没给路径时仍打印用法、退出码 1
    monkeypatch.setattr(mod.sys, "argv", ["批量插图.py"])
    assert mod.main() == 1
    assert "用法" in capsys.readouterr().out
