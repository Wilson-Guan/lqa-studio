#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键打包 LQA Studio 为 Windows exe（可重复构建）。

用法: python build.py
产物: dist/LQA Studio/LQA Studio.exe（约 280MB）
"""
import os
import shutil
import subprocess
import sys


def run_tests():
    """打包前先跑单测：失败就别产出 exe，省得把坏版本发出去。"""
    print("== 运行单元测试 ==")
    return subprocess.run([sys.executable, "-m", "pytest", "-q"]).returncode


def main(skip_tests=False, lite=False):
    if not skip_tests:
        if run_tests() != 0:
            print("测试未通过，已中止打包（确认无误可加 --skip-tests）")
            return 1
    for d in ("build",):
        shutil.rmtree(d, ignore_errors=True)
    name = "LQA Studio Lite" if lite else "LQA Studio"
    shutil.rmtree(os.path.join("dist", name), ignore_errors=True)
    for f in ("LQA Studio.spec", "LQA Studio Lite.spec"):
        if os.path.exists(f):
            os.remove(f)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--windowed",
        "--name", name, "--log-level", "WARN",
        "--collect-all", "ctranslate2",
        "--collect-data", "faster_whisper",
        "--collect-submodules", "faster_whisper",
        "--collect-all", "tokenizers",
        "--hidden-import", "cffi", "--hidden-import", "_cffi_backend",
        "--exclude-module", "jedi", "--exclude-module", "parso",
        "--exclude-module", "IPython", "--exclude-module", "pandas",
        "--exclude-module", "matplotlib", "--exclude-module", "pygame",
    ]
    if lite:
        # Lite 裁剪：术语判读（terminology）+ 说话人分离（torch/pyannote）；
        # annotate 保留（截图水印/标注是 Lite 功能）
        cmd += ["--exclude-module", "terminology",
                "--exclude-module", "torch",
                "--exclude-module", "torchaudio",
                "--exclude-module", "pyannote"]
    cmd.append("lqa_studio.py")
    r = subprocess.run(cmd)
    if r.returncode == 0:
        exe = os.path.join("dist", name, name + ".exe")
        if os.path.exists(exe):
            print("Build OK: %s" % os.path.abspath(exe))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main("--skip-tests" in sys.argv[1:], "--lite" in sys.argv[1:]))
