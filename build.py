#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键打包 LQA Studio 为 Windows exe（可重复构建）。

用法: python build.py [--lite] [--skip-tests] [--installers]
产物: dist/LQA Studio/LQA Studio.exe（约 280MB）
      --installers 时再用 Inno Setup 打 installer/…-Setup.exe（版本号取自 APP_VER）
"""
import os
import shutil
import subprocess
import sys


ISCC_PATHS = (r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
              r"C:\Program Files\Inno Setup 6\ISCC.exe")


def app_version(path=None):
    """从 utils.py 读出 APP_VER（不 import 模块：打包机上没必要为一行版本号拉起依赖）。"""
    import re
    target = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "utils.py")
    try:
        with open(target, encoding="utf-8") as fh:
            m = re.search(r'^APP_VER = "([\d.]+)"', fh.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def installer_command(lite=False, iscc=None):
    """拼出 ISCC 命令：版本号必须显式传进去，否则安装包会显示 0.0.0。"""
    script = "installer_lite.iss" if lite else "installer.iss"
    exe = iscc or next((p for p in ISCC_PATHS if os.path.exists(p)), "ISCC.exe")
    return [exe, "/DAppVer=%s" % (app_version() or "0.0.0"), script]


def installer_output(lite=False):
    """安装包应有的落点（与 .iss 里的 OutputDir / OutputBaseFilename 保持一致）。"""
    name = "LQA-Studio-Lite-Setup.exe" if lite else "LQA-Studio-Setup.exe"
    return os.path.join("installer", name)


def build_installer(lite=False):
    """用 Inno Setup 打安装包。返回退出码（找不到 ISCC 返回 2；没产物返回 3）。"""
    cmd = installer_command(lite)
    if not os.path.exists(cmd[0]) and cmd[0] == "ISCC.exe":
        print("找不到 Inno Setup（ISCC.exe）：请装 Inno Setup 6，或手动执行：")
        print("  " + " ".join('"%s"' % c if " " in c else c for c in cmd))
        return 2
    rc = subprocess.run(cmd).returncode
    if rc != 0:
        return rc
    # ISCC 返回 0 不代表文件在本地：OutputDir 被改过、或脚本里换了文件名时，
    # build.py 会说「Installer OK」而安装包根本不存在
    out = installer_output(lite)
    if not os.path.exists(out):
        print("ISCC 报告成功，但没找到安装包：%s（检查 .iss 的 OutputDir/OutputBaseFilename）"
              % os.path.abspath(out))
        return 3
    return 0


def run_tests():
    """打包前先跑单测：失败就别产出 exe，省得把坏版本发出去。"""
    print("== 运行单元测试 ==")
    return subprocess.run([sys.executable, "-m", "pytest", "-q"]).returncode


def main(skip_tests=False, lite=False, installers=False):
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
    if r.returncode == 0 and installers:
        rc = build_installer(lite=lite)
        if rc != 0:
            print("安装包构建失败（%s）" % rc)
            return rc
        print("Installer OK: %s" % os.path.abspath(installer_output(lite)))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main("--skip-tests" in sys.argv[1:], "--lite" in sys.argv[1:],
                  "--installers" in sys.argv[1:]))
