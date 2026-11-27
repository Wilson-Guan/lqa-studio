# -*- coding: utf-8 -*-
"""`批量插图.py` 的写入前自检（往真实表格写图，写错行很难擦）。"""
import importlib.util
import os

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
