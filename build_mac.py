#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Mac 打包：PyInstaller 生成 LQA Studio.app。

用法: python build_mac.py
产物: dist/LQA Studio.app
依赖: pip install pyinstaller（见 requirements.txt 的 pynput）
"""
import os
import shutil
import subprocess
import sys


def run_tests():
    """打包前先跑单测：失败就别产出 exe，省得把坏版本发出去。"""
    print("== 运行单元测试 ==")
    return subprocess.run([sys.executable, "-m", "pytest", "-q"]).returncode


def main(skip_tests=False):
    if not skip_tests:
        if run_tests() != 0:
            print("测试未通过，已中止打包（确认无误可加 --skip-tests）")
            return 1
    for d in ("build", "dist"):
        shutil.rmtree(d, ignore_errors=True)
    for f in ("LQA Studio.spec",):
        if os.path.exists(f):
            os.remove(f)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--windowed",
        "--name", "LQA Studio", "--log-level", "WARN",
        "--collect-all", "ctranslate2",
        "--collect-data", "faster_whisper",
        "--collect-submodules", "faster_whisper",
        "--collect-all", "tokenizers",
        "--hidden-import", "cffi", "--hidden-import", "_cffi_backend",
        "--exclude-module", "jedi", "--exclude-module", "parso",
        "--exclude-module", "IPython", "--exclude-module", "pandas",
        "--exclude-module", "matplotlib", "--exclude-module", "pygame",
        "lqa_studio.py",
    ]
    r = subprocess.run(cmd)
    if r.returncode == 0:
        app = os.path.join("dist", "LQA Studio.app")
        if os.path.exists(app):
            print("Build OK: %s" % os.path.abspath(app))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main("--skip-tests" in sys.argv[1:]))
