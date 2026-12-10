# -*- coding: utf-8 -*-
"""打包脚本的质量闸门：单测不过就不产出 exe。

之前 build.py 直接删掉 build/dist 再打包，坏版本照样能发出去。
"""
import os

import pytest

import build


class _R:
    def __init__(self, rc=0):
        self.returncode = rc


def test_failed_tests_abort_before_touching_dist(monkeypatch):
    calls = []
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), _R(1))[1])
    removed = []
    monkeypatch.setattr(build.shutil, "rmtree", lambda d, **k: removed.append(d))

    rc = build.main()
    assert rc == 1
    assert removed == [], "测试没过就不该清 build/dist"
    assert len(calls) == 1 and "pytest" in calls[0]


def test_skip_tests_goes_straight_to_pyinstaller(monkeypatch):
    calls = []
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), _R(0))[1])
    monkeypatch.setattr(build.shutil, "rmtree", lambda d, **k: None)
    monkeypatch.setattr(build.os.path, "exists", lambda p: False)   # 不删 spec，也不要求产物

    rc = build.main(skip_tests=True)
    assert rc == 0
    assert calls and "PyInstaller" in calls[0]
    assert not any("pytest" in c for c in calls)


def test_passing_tests_then_build(monkeypatch):
    calls = []
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), _R(0))[1])
    monkeypatch.setattr(build.shutil, "rmtree", lambda d, **k: None)
    monkeypatch.setattr(build.os.path, "exists", lambda p: False)

    assert build.main() == 0
    assert "pytest" in calls[0]
    assert "PyInstaller" in calls[1]


def test_installer_version_tracks_app_ver(tmp_path):
    """安装包版本号必须跟着 APP_VER 走，不能留硬写的旧版本。"""
    import re

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("installer.iss", "installer_lite.iss"):
        text = open(os.path.join(root, name), encoding="utf-8").read()
        assert "AppVersion={#AppVer}" in text, "%s 又写死了版本号" % name
        assert "#ifndef AppVer" in text, "%s 缺少 AppVer 的默认值兜底" % name
        # 不应再出现形如 AppVersion=1.8.x 的字面量
        assert not re.search(r"^AppVersion=\d", text, re.M), name

    workflow = open(os.path.join(root, ".github", "workflows", "build.yml"),
                    encoding="utf-8").read()
    assert "/DAppVer=" in workflow, "CI 构建安装包时要传入 APP_VER"
    assert "APP_VER" in workflow


def test_installer_command_passes_app_ver(monkeypatch):
    """本地打安装包也要把 APP_VER 传进去，否则「应用和功能」显示 0.0.0。"""
    monkeypatch.setattr(build, "app_version", lambda: "9.9.9")
    main_cmd = build.installer_command()
    assert "/DAppVer=9.9.9" in main_cmd and main_cmd[-1] == "installer.iss"
    lite_cmd = build.installer_command(lite=True)
    assert "/DAppVer=9.9.9" in lite_cmd and lite_cmd[-1] == "installer_lite.iss"


def test_installers_step_runs_after_build(monkeypatch):
    """--installers 时先打包、成功后再打安装包；PyInstaller 失败就不碰安装包。"""
    calls = []
    monkeypatch.setattr(build.subprocess, "run",
                        lambda cmd, **kw: (calls.append(cmd), _R(0))[1])
    monkeypatch.setattr(build.shutil, "rmtree", lambda d, **k: None)
    monkeypatch.setattr(build.os.path, "exists", lambda p: False)
    made = []
    monkeypatch.setattr(build, "build_installer",
                        lambda lite=False: (made.append(lite), 0)[1])

    assert build.main(skip_tests=True, installers=True) == 0
    assert "PyInstaller" in calls[0]
    assert made == [False], "打包成功后要接着打安装包"

    calls.clear()
    made.clear()
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), _R(1))[1])
    assert build.main(skip_tests=True, installers=True) == 1
    assert made == [], "PyInstaller 失败就不该继续打安装包"


def test_missing_iscc_explains_and_fails(monkeypatch):
    """没装 Inno Setup 时给一句人话 + 可复制的命令，并返回非零。"""
    monkeypatch.setattr(build, "installer_command",
                        lambda lite=False: ["ISCC.exe", "/DAppVer=1.2.3", "installer.iss"])
    monkeypatch.setattr(build.os.path, "exists", lambda p: False)
    assert build.build_installer() == 2


def test_installer_missing_output_is_reported(monkeypatch, capsys):
    """ISCC 说成功但没产物：不能报「Installer OK」——那会把空壳当成品发出去。"""
    monkeypatch.setattr(build, "installer_command",
                        lambda lite=False: ["ISCC.exe", "/DAppVer=1.2.3", "installer.iss"])
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: _R(0))
    real_exists = os.path.exists
    monkeypatch.setattr(build.os.path, "exists", lambda p: True if p == "ISCC.exe" else False)

    assert build.build_installer() == 3
    out = capsys.readouterr().out
    assert "没找到安装包" in out and "OutputDir" in out


def test_installer_reports_output_path_when_present(monkeypatch, tmp_path):
    monkeypatch.setattr(build, "installer_command",
                        lambda lite=False: ["ISCC.exe", "/DAppVer=1.2.3", "installer.iss"])
    monkeypatch.setattr(build.subprocess, "run", lambda cmd, **kw: _R(0))
    real_exists = os.path.exists
    expected = build.installer_output(True)

    def exists(path):
        if path in ("ISCC.exe", expected):
            return True
        return real_exists(path)

    monkeypatch.setattr(build.os.path, "exists", exists)
    assert build.build_installer(lite=True) == 0
    assert build.installer_output(True).endswith("LQA-Studio-Lite-Setup.exe")
