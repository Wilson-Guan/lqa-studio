import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from zipfile import ZipFile

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/smoke_release_install.py"
SPEC = importlib.util.spec_from_file_location("smoke_release_install", SCRIPT)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)
REPO = "Wilson-Guan/lqa-studio"
TAG = "v1.8.378"


@pytest.fixture
def release(monkeypatch):
    payload = {
        "tag_name": TAG,
        "draft": False,
        "prerelease": False,
        "assets": [{"name": name, "size": 10, "state": "uploaded"} for name in smoke.ASSET_NAMES],
    }

    def latest(command, *, timeout, capture):
        assert command == ["gh", "api", f"repos/{REPO}/releases/latest"]
        assert timeout > 0 and capture
        return SimpleNamespace(stdout=json.dumps(payload))

    monkeypatch.setattr(smoke, "run", latest)
    return payload


def test_requires_both_publish_formats_for_each_edition(release):
    tag, assets = smoke.read_release(REPO)
    assert tag == TAG
    assert set(assets) == {"LQA-Studio-Setup.exe", "LQA-Studio.zip",
                           "LQA-Studio-Lite-Setup.exe", "LQA-Studio-Lite.zip"}


@pytest.mark.parametrize("fault", ["missing", "empty", "incomplete", "duplicate"])
def test_rejects_incomplete_release(release, fault):
    assets = release["assets"]
    if fault == "missing":
        assets.pop()
    elif fault == "empty":
        assets[-1]["size"] = 0
    elif fault == "incomplete":
        assets[-1]["state"] = "new"
    else:
        assets.append(assets[-1].copy())
    with pytest.raises(RuntimeError, match="one non-empty uploaded asset"):
        smoke.read_release(REPO)


@pytest.mark.parametrize(("field", "value"),
                         [("draft", True), ("prerelease", True), ("tag_name", "v1.0.0-beta")])
def test_rejects_unstable_release(release, field, value):
    release[field] = value
    with pytest.raises(RuntimeError, match="Not a stable"):
        smoke.read_release(REPO)


@pytest.mark.parametrize("fault", [None, "truncated", "digest", "zip_content"])
def test_download_verifies_bytes_and_zip_contents(tmp_path, monkeypatch, fault):
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    metadata = {}
    for edition, stem in smoke.EDITIONS.items():
        package = fixtures / (stem + ".zip")
        with ZipFile(package, mode="w") as archive:
            member = "wrong.txt" if fault == "zip_content" else f"{edition}/{edition}.exe"
            archive.writestr(member, "synthetic executable")
        (fixtures / (stem + "-Setup.exe")).write_bytes(b"synthetic installer")
    for path in fixtures.iterdir():
        metadata[path.name] = {"size": path.stat().st_size,
                               "digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}
    if fault == "truncated":
        metadata["LQA-Studio-Setup.exe"]["size"] += 1
    if fault == "digest":
        metadata["LQA-Studio-Setup.exe"]["digest"] = "sha256:" + "0" * 64
    monkeypatch.setattr(smoke, "read_release", lambda repo: (TAG, metadata))

    def download(command, *, timeout):
        assert command[:7] == ["gh", "release", "download", TAG, "--repo", REPO, "--dir"]
        assert set(command[9::2]) == set(metadata)
        destination = Path(command[7])
        for path in fixtures.iterdir():
            (destination / path.name).write_bytes(path.read_bytes())

    monkeypatch.setattr(smoke, "run", download)
    if fault:
        message = {"truncated": "truncated download", "digest": "SHA-256 mismatch",
                   "zip_content": "missing LQA Studio.exe"}[fault]
        with pytest.raises(RuntimeError, match=message):
            smoke.download_release(REPO, tmp_path / "assets")
    else:
        assert smoke.download_release(REPO, tmp_path / "assets") == TAG


@pytest.mark.parametrize("app_fails", [False, True])
def test_silent_lifecycle_uninstalls_even_on_version_failure(tmp_path, monkeypatch, app_fails):
    edition, stem = "LQA Studio Lite", "LQA-Studio-Lite"
    for name in ("LOCALAPPDATA", "APPDATA", "PROGRAMDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    monkeypatch.setenv("GH_TOKEN", "not-a-real-token")
    home = tmp_path / "LOCALAPPDATA" / "Programs" / edition
    menu = tmp_path / "APPDATA" / smoke.PROGRAMS / edition
    registered = []
    cmds = []
    monkeypatch.setattr(smoke, "uninstall_entries", lambda *args: list(registered))

    def process(command, *, timeout, env, capture=False):
        assert "GH_TOKEN" not in env and timeout > 0
        filename = Path(command[0]).name
        cmds.append(filename)
        if filename.endswith("-Setup.exe"):
            assert "/VERYSILENT" in command and "/NORESTART" in command
            home.mkdir(parents=True)
            (home / (edition + ".exe")).touch()
            (home / "unins000.exe").touch()
            menu.mkdir(parents=True)
            (menu / (edition + ".lnk")).touch()
            registered.append("sample unregister key")
        elif filename == edition + ".exe":
            assert command[1:] == ["--version"]
            if app_fails:
                raise subprocess.CalledProcessError(1, command)
            assert capture, "要读 --version 的输出"
            return SimpleNamespace(stdout=f"LQA Studio v{TAG.lstrip('v')}\n")
        elif filename == "unins000.exe":
            assert "/VERYSILENT" in command and "/NORESTART" in command
            home.rename(tmp_path / "old-install")
            menu.rename(tmp_path / "old-group")
            registered.clear()

    monkeypatch.setattr(smoke, "run", process)
    monkeypatch.setattr(smoke, "installed_versions", lambda *args: ["1.8.378"])
    if app_fails:
        with pytest.raises(subprocess.CalledProcessError):
            smoke.smoke_install(edition, stem, tmp_path, tmp_path)
    else:
        smoke.smoke_install(edition, stem, tmp_path, tmp_path)
    assert cmds == [stem + "-Setup.exe", edition + ".exe", "unins000.exe"]
    assert not home.exists() and not menu.exists() and not registered


@pytest.mark.parametrize(("found", "ok"), [(["1.8.378"], True),
                                           (["1.8.23"], False),
                                           ([], False)])
def test_install_smoke_checks_displayed_version(tmp_path, monkeypatch, found, ok):
    """装完要核对「应用和功能」里的版本号：写死安装包版本时这里才会红。"""
    edition, stem = "LQA Studio", "LQA-Studio"
    for name in ("LOCALAPPDATA", "APPDATA", "PROGRAMDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    home = tmp_path / "LOCALAPPDATA" / "Programs" / edition
    menu = tmp_path / "APPDATA" / smoke.PROGRAMS / edition
    registered = []          # 安装前必须干净，装完才有卸载登记
    monkeypatch.setattr(smoke, "uninstall_entries", lambda *a: list(registered))
    monkeypatch.setattr(smoke, "installed_versions", lambda *a: list(found))

    def process(command, *, timeout, env, capture=False):
        filename = Path(command[0]).name
        if filename == edition + ".exe":
            assert capture
            return SimpleNamespace(stdout="LQA Studio v1.8.378\n")
        if filename.endswith("-Setup.exe"):
            registered.append("key")
            home.mkdir(parents=True)
            (home / (edition + ".exe")).touch()
            (home / "unins000.exe").touch()
            menu.mkdir(parents=True)
            (menu / (edition + ".lnk")).touch()
        elif filename == "unins000.exe":
            home.rename(tmp_path / "old-install")
            menu.rename(tmp_path / "old-group")
            registered.clear()

    monkeypatch.setattr(smoke, "run", process)
    if ok:
        smoke.smoke_install(edition, stem, tmp_path, tmp_path, expected_version="1.8.378")
    else:
        with pytest.raises(RuntimeError, match="does not match release 1.8.378"):
            smoke.smoke_install(edition, stem, tmp_path, tmp_path, expected_version="1.8.378")


def test_residual_install_state_fails_the_gate(monkeypatch, tmp_path):
    residue = ["Start menu group", "HKCU uninstall record"]
    monkeypatch.setattr(smoke, "installer_state", lambda *args: residue)
    with pytest.raises(RuntimeError, match="uninstall left files or registry entries"):
        smoke.wait_clean("LQA Studio", tmp_path, (), timeout=0)


def test_refuses_to_run_outside_github_hosted_windows(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(RuntimeError, match="GitHub-hosted Windows runner"):
        smoke.main()


def test_install_smoke_checks_app_version_output(tmp_path, monkeypatch):
    """app 自己报的版本也要跟发布版本一致：打标签时忘改 APP_VER 就会在这里红。"""
    edition, stem = "LQA Studio", "LQA-Studio"
    for name in ("LOCALAPPDATA", "APPDATA", "PROGRAMDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    home = tmp_path / "LOCALAPPDATA" / "Programs" / edition
    menu = tmp_path / "APPDATA" / smoke.PROGRAMS / edition
    registered = []
    monkeypatch.setattr(smoke, "uninstall_entries", lambda *a: list(registered))
    monkeypatch.setattr(smoke, "installed_versions", lambda *a: ["1.8.378"])

    def process(command, *, timeout, env, capture=False):
        filename = Path(command[0]).name
        if filename.endswith("-Setup.exe"):
            registered.append("key")
            home.mkdir(parents=True)
            (home / (edition + ".exe")).touch()
            (home / "unins000.exe").touch()
            menu.mkdir(parents=True)
            (menu / (edition + ".lnk")).touch()
        elif filename == edition + ".exe":
            return SimpleNamespace(stdout="LQA Studio v1.8.377\n")   # 程序版本落后一格
        elif filename == "unins000.exe":
            home.rename(tmp_path / "old-install")
            menu.rename(tmp_path / "old-group")
            registered.clear()

    monkeypatch.setattr(smoke, "run", process)
    with pytest.raises(RuntimeError, match="but the release is 1.8.378"):
        smoke.smoke_install(edition, stem, tmp_path, tmp_path, expected_version="1.8.378")
