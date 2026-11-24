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


def main():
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
    sys.exit(main())
