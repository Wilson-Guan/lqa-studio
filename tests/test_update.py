# -*- coding: utf-8 -*-
"""自动更新替换脚本 apply_update 的隔离测试（临时目录，不碰真实安装）。"""
import os
import subprocess
import sys

import pytest
import zipfile

import utils


def _make_zip(tmp_path):
    zip_path = str(tmp_path / "upd.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("LQA Studio/LQA Studio.exe", b"fake-exe")
        z.writestr("LQA Studio/_internal/data.txt", b"data")
    return zip_path


def _make_app(tmp_path):
    app_dir = str(tmp_path / "app")
    os.makedirs(os.path.join(app_dir, "_internal"))
    with open(os.path.join(app_dir, "LQA Studio.exe"), "wb") as fh:
        fh.write(b"old-exe")
    with open(os.path.join(app_dir, "_internal", "old.txt"), "wb") as fh:
        fh.write(b"x")
    return app_dir


def test_apply_update_generates_bat(tmp_path):
    if sys.platform != "win32":
        pytest.skip("update.bat 只在 Windows 生成；macOS 走 update.sh")
    app_dir = _make_app(tmp_path)
    ok, bat = utils.apply_update(_make_zip(tmp_path), app_dir)
    assert ok
    assert os.path.exists(bat)
    content = open(bat, encoding="utf-8").read()
    assert "LQA Studio.exe" in content
    assert app_dir in content


def test_apply_update_replaces(tmp_path):
    if sys.platform != "win32":
        return  # bat 只在 Windows 有意义
    app_dir = _make_app(tmp_path)
    ok, bat = utils.apply_update(_make_zip(tmp_path), app_dir)
    assert ok
    subprocess.run(["cmd", "/c", bat], timeout=60)
    assert open(os.path.join(app_dir, "LQA Studio.exe"), "rb").read() == b"fake-exe"
    assert os.path.exists(os.path.join(app_dir, "_internal", "data.txt"))
    assert not os.path.exists(os.path.join(app_dir, "_internal", "old.txt"))
