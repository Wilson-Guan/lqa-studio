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


def test_pick_release_asset_matches_edition():
    """一个 release 里有 Pro 和 Lite 两个 zip：按版本挑，不能靠上传顺序赌。"""
    assets = [
        {"name": "LQA-Studio-Lite-Setup.exe", "url": "u0"},
        {"name": "LQA-Studio-Lite.zip", "url": "u1"},
        {"name": "LQA-Studio-Setup.exe", "url": "u2"},
        {"name": "LQA-Studio.zip", "url": "u3"},
    ]
    assert utils.pick_release_asset(assets)["url"] == "u3"
    assert utils.pick_release_asset(assets, lite=True)["url"] == "u1"
    # 顺序反过来也要挑对
    assert utils.pick_release_asset(list(reversed(assets)))["url"] == "u3"
    assert utils.pick_release_asset(list(reversed(assets)), lite=True)["url"] == "u1"
    # 只有 Lite 的异常 release：Pro 也只能拿到它，但不能崩
    only_lite = [a for a in assets if "lite" in a["name"].lower()]
    assert utils.pick_release_asset(only_lite)["url"] == "u1"
    assert utils.pick_release_asset([]) is None


def test_download_release_rejects_truncated_zip(tmp_path, monkeypatch):
    """断网时下载会「正常结束」但文件是残的：要当场说清楚，而不是解压时才炸。"""
    import io as _io
    import json
    import urllib.request as _url

    class _Resp:
        def __init__(self, body, headers=None):
            self._body = _io.BytesIO(body)
            self.headers = headers or {}

        def read(self, n=-1):
            return self._body.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            body = json.dumps({"assets": [{"name": "LQA-Studio.zip",
                                           "url": "https://example.invalid/asset"}]}).encode()
            return _Resp(body)
        # 声称 1000 字节，实际只给 10 字节 → 截断
        return _Resp(b"0123456789", {"Content-Length": "1000"})

    monkeypatch.setattr(_url, "urlopen", fake_urlopen)
    dest = str(tmp_path / "u.zip")
    ok, res = utils.download_release("v9.9.9", dest, repo="someone/lqa")
    assert ok is False
    assert "不完整" in res
    assert not os.path.exists(dest), "残缺的包不该留在盘上"
