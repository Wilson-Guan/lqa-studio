import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
from zipfile import ZipFile


EDITIONS = {"LQA Studio": "LQA-Studio", "LQA Studio Lite": "LQA-Studio-Lite"}
ASSET_NAMES = tuple(stem + suffix for stem in EDITIONS.values()
                    for suffix in ("-Setup.exe", ".zip"))
PROGRAMS = Path("Microsoft", "Windows", "Start Menu", "Programs")
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


def run(command, *, timeout, capture=False, env=None):
    print(f"> {subprocess.list2cmdline(command)}", flush=True)
    try:
        return subprocess.run(command, timeout=timeout, check=True, text=True,
                              encoding="utf-8", errors="replace", capture_output=capture,
                              env=env)
    except subprocess.CalledProcessError as error:
        if error.stderr:
            print(error.stderr, file=sys.stderr, end="")
        raise


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def read_release(repo):
    result = run(["gh", "api", f"repos/{repo}/releases/latest"], timeout=60, capture=True)
    release = json.loads(result.stdout)
    tag = release.get("tag_name")
    if (not tag or not re.fullmatch(r"v\d+\.\d+\.\d+", tag)
            or release.get("draft") or release.get("prerelease")):
        raise RuntimeError(f"Not a stable LQA Studio release: {tag!r}")
    assets = {}
    for name in ASSET_NAMES:
        matches = [asset for asset in release["assets"] if asset["name"] == name]
        if len(matches) != 1 or matches[0]["state"] != "uploaded" or matches[0]["size"] <= 0:
            raise RuntimeError(f"{tag}: expected one non-empty uploaded asset named {name}")
        assets[name] = matches[0]
    return tag, assets


def download_release(repo, directory):
    tag, assets = read_release(repo)
    directory.mkdir()
    patterns = [argument for name in ASSET_NAMES for argument in ("--pattern", name)]
    run(["gh", "release", "download", tag, "--repo", repo, "--dir", str(directory),
         *patterns], timeout=360)
    for name, asset in assets.items():
        path = directory / name
        if not path.is_file() or path.stat().st_size != asset["size"]:
            raise RuntimeError(f"{tag}: missing or truncated download: {name}")
        if (digest := asset.get("digest")) and digest != file_digest(path):
            raise RuntimeError(f"{tag}: SHA-256 mismatch: {name}")
        print(f"{tag}: verified {name} ({asset['size']} bytes)", flush=True)
    for edition, stem in EDITIONS.items():
        path = directory / (stem + ".zip")
        with ZipFile(path) as archive:
            executables = [item for item in archive.infolist()
                           if item.filename.replace("\\", "/") == f"{edition}/{edition}.exe"]
            if len(executables) != 1 or executables[0].file_size <= 0:
                raise RuntimeError(f"{path.name}: missing {edition}.exe")
            if bad_file := archive.testzip():
                raise RuntimeError(f"{path.name}: corrupt member {bad_file}")
    return tag


def registry_value(registry, key, name):
    try:
        return str(registry.QueryValueEx(key, name)[0]).strip().strip('"')
    except FileNotFoundError:
        return ""


def uninstall_entries(edition, install_dir):
    import winreg

    results = []
    for hive, label in ((winreg.HKEY_CURRENT_USER, "HKCU"),
                        (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            access = winreg.KEY_READ | view
            try:
                parent = winreg.OpenKey(hive, UNINSTALL_KEY, 0, access)
            except FileNotFoundError:
                continue
            with parent:
                for position in range(winreg.QueryInfoKey(parent)[0]):
                    name = winreg.EnumKey(parent, position)
                    try:
                        key = winreg.OpenKey(parent, name, 0, access)
                    except FileNotFoundError:
                        continue
                    with key:
                        display = registry_value(winreg, key, "DisplayName")
                        path = registry_value(winreg, key, "InstallLocation")
                    display_edition = next((product for product in reversed(EDITIONS)
                                            if display == product or display.startswith(product + " ")), None)
                    if (name.casefold() == (edition + "_is1").casefold()
                            or display_edition == edition
                            or (path and Path(path) == install_dir)):
                        results.append(f"{label}\\{UNINSTALL_KEY}\\{name} (view {view:#x})")
    return results


def installed_versions(edition, install_dir):
    """读「应用和功能」里这一版的 DisplayVersion。

    安装包版本号曾经写死在 installer.iss 里（1.8.23），装完显示的是几个月前的
    版本；只在注册表里看「有没有装」查不出来，这里直接读版本值。
    """
    import winreg

    versions = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            access = winreg.KEY_READ | view
            try:
                parent = winreg.OpenKey(hive, UNINSTALL_KEY, 0, access)
            except FileNotFoundError:
                continue
            with parent:
                for position in range(winreg.QueryInfoKey(parent)[0]):
                    name = winreg.EnumKey(parent, position)
                    try:
                        key = winreg.OpenKey(parent, name, 0, access)
                    except FileNotFoundError:
                        continue
                    with key:
                        display = registry_value(winreg, key, "DisplayName")
                        path = registry_value(winreg, key, "InstallLocation")
                        version = registry_value(winreg, key, "DisplayVersion")
                    owned = (name.casefold() == (edition + "_is1").casefold()
                             or display == edition or display.startswith(edition + " ")
                             or (path and Path(path) == install_dir))
                    if owned and version:
                        versions.append(version)
    return versions


def installer_state(edition, install_dir, groups):
    leftovers = [str(path) for path in (install_dir, *groups) if path.exists()]
    return leftovers + uninstall_entries(edition, install_dir)


def wait_clean(edition, install_dir, groups, timeout=20):
    deadline = time.monotonic() + timeout
    while remaining := installer_state(edition, install_dir, groups):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{edition}: uninstall left files or registry entries: {remaining}")
        time.sleep(0.25)


def smoke_install(edition, stem, directory, logs, expected_version=""):
    install_dir = Path(os.environ["LOCALAPPDATA"], "Programs", edition)
    groups = tuple(Path(os.environ[root], PROGRAMS, edition) for root in ("APPDATA", "PROGRAMDATA"))
    if existing := installer_state(edition, install_dir, groups):
        raise RuntimeError(f"{edition}: runner is not clean: {existing}")

    installer = directory / (stem + "-Setup.exe")
    executable = install_dir / (edition + ".exe")
    uninstaller = install_dir / "unins000.exe"
    flags = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    environment = {name: value for name, value in os.environ.items()
                   if name.upper() not in {"GH_TOKEN", "GITHUB_TOKEN"}}
    try:
        run([str(installer), *flags, "/SP-", "/NOCLOSEAPPLICATIONS", "/MERGETASKS=!desktopicon",
             f"/LOG={logs / (stem + '-install.log')}"], timeout=180, env=environment)
        if not executable.is_file() or not uninstaller.is_file():
            raise RuntimeError(f"{edition}: installer did not create the app and uninstaller at {install_dir}")
        if not any((group / (edition + ".lnk")).is_file() for group in groups):
            raise RuntimeError(f"{edition}: installer did not create a Start menu shortcut")
        if not uninstall_entries(edition, install_dir):
            raise RuntimeError(f"{edition}: installer did not register the uninstaller")
        if expected_version:
            found = installed_versions(edition, install_dir)
            print(f"{edition}: installed version {', '.join(found) or 'missing'}", flush=True)
            if expected_version not in found:
                raise RuntimeError(f"{edition}: installed version {found or 'missing'} "
                                   f"does not match release {expected_version}")
        version = run([str(executable), "--version"], timeout=30, env=environment,
                      capture=True).stdout.strip()
        print(f"{edition}: --version said {version!r}", flush=True)
        if expected_version and expected_version not in version:
            # 打标签时忘了改 APP_VER，装出来的程序版本就会跟发布版本对不上
            raise RuntimeError(f"{edition}: app reports {version!r}, "
                               f"but the release is {expected_version}")
    finally:
        if uninstaller.is_file():
            run([str(uninstaller), *flags, f"/LOG={logs / (stem + '-uninstall.log')}"],
                timeout=180, env=environment)
            wait_clean(edition, install_dir, groups)
    print(f"{edition}: install, --version and clean uninstall passed", flush=True)


def main():
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise RuntimeError("Install smoke requires a GitHub-hosted Windows runner")
    work = Path(os.environ["RUNNER_TEMP"], "lqa-install-smoke")
    assets, logs = work / "assets", work / "logs"
    logs.mkdir(parents=True, exist_ok=False)
    tag = download_release(os.environ["GITHUB_REPOSITORY"], assets)
    failures = []
    for edition, stem in EDITIONS.items():
        try:
            smoke_install(edition, stem, assets, logs,
                          expected_version=tag.lstrip("vV"))
        except (RuntimeError, OSError, subprocess.SubprocessError):
            print(f"{edition}: installer smoke failed", file=sys.stderr, flush=True)
            traceback.print_exc()
            failures.append(edition)
    if failures:
        raise RuntimeError(f"{tag}: installer smoke failed for {', '.join(failures)}")
    print(f"{tag}: all four assets and both installers passed", flush=True)


if __name__ == "__main__":
    main()
