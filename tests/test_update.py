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


def test_clean_update_leftovers_removes_zip_and_old_tmp(tmp_path):
    """更新残留（100MB 级整包 + 解压目录）要在启动时清掉，但不碰刚解压的目录。"""
    app = tmp_path / "app"
    (app / "_update_tmp").mkdir(parents=True)
    (app / "_update_tmp" / "LQA Studio.exe").write_bytes(b"x")
    (app / "_update.zip").write_bytes(b"zip")

    # 目录是刚建的（可能还在被替换脚本使用）：只清 zip，不动目录
    removed = utils.clean_update_leftovers(str(app), tmp_age_hours=1)
    assert removed == ["_update.zip"]
    assert (app / "_update_tmp").is_dir()

    # 放旧之后（tmp_age_hours=0）连目录一起清
    removed = utils.clean_update_leftovers(str(app), tmp_age_hours=0)
    assert "_update_tmp" in removed
    assert not (app / "_update_tmp").exists()
    # 没什么可清的时候也不能报错
    assert utils.clean_update_leftovers(str(app)) == []


@pytest.mark.parametrize("entry", ["lang-search", "self-check", "duplicate", "startup"])
def test_only_primary_startup_cleans_update_leftovers(tmp_path, monkeypatch, entry):
    import sqlite3
    from contextlib import closing

    import lqa_studio as studio

    package = tmp_path / "_update.zip"
    package.write_bytes(b"synthetic update")
    extracted = tmp_path / "_update_tmp"
    extracted.mkdir()
    previous = 1_000_000
    os.utime(extracted, (previous, previous))
    db = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("create table lp (idx text, key text, zh text, en text)")
        connection.execute("insert into lp values ('01', 'continue', '继续', 'Continue')")
    options = {
        "lang-search": ["--lang-search", "Continue", "--count", "--db", str(db)],
        "self-check": ["--self-check"],
        "duplicate": [],
        "startup": [],
    }
    monkeypatch.setattr(sys, "argv", ["lqa_studio.py", *options[entry]])
    monkeypatch.setattr(studio, "HERE", str(tmp_path))
    monkeypatch.setattr(studio, "load_settings", lambda: {})
    monkeypatch.setattr(studio, "self_check_report", lambda _settings: ["synthetic check"])
    monkeypatch.setattr(studio, "set_lang", lambda _language: None)
    monkeypatch.setattr(studio, "activate_window", lambda _name: True)

    def claim(_name):
        assert entry in ("duplicate", "startup")
        if entry == "startup":
            assert package.is_file()
            assert extracted.is_dir()
        return entry == "startup"

    class ReadyToBuildGui(Exception):
        pass

    def build_gui():
        assert entry == "startup"
        raise ReadyToBuildGui

    monkeypatch.setattr(studio, "claim_single_instance", claim)
    monkeypatch.setattr(studio.tk, "Tk", build_gui)

    if entry == "lang-search":
        with pytest.raises(SystemExit) as exit_status:
            studio.main()
        assert exit_status.value.code == 0
    elif entry == "startup":
        with pytest.raises(ReadyToBuildGui):
            studio.main()
    else:
        studio.main()

    if entry == "startup":
        assert not package.exists()
        assert not extracted.exists()
    else:
        assert package.read_bytes() == b"synthetic update"
        assert extracted.is_dir()
