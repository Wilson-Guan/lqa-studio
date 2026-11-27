# -*- coding: utf-8 -*-
"""打包脚本的质量闸门：单测不过就不产出 exe。

之前 build.py 直接删掉 build/dist 再打包，坏版本照样能发出去。
"""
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
