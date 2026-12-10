# -*- coding: utf-8 -*-
"""自动更新替换脚本 apply_update 的隔离测试（临时目录，不碰真实安装）。"""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
import zipfile

import utils


def _make_zip(path, name):
    with zipfile.ZipFile(path, "w") as package:
        package.writestr(f"{name}/{name}.exe", b"fake-exe")
        package.writestr(f"{name}/_internal/data.txt", b"data")
    return path


@pytest.fixture
def stub_release_metadata(monkeypatch):
    import io
    import json
    import urllib.request

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=""))

    def serve(payload):
        def fetch(request, timeout):
            assert request.full_url == (
                "https://api.github.com/repos/tester/synthetic-releases/releases/latest")
            return io.BytesIO(json.dumps(payload).encode("utf-8"))

        monkeypatch.setattr(urllib.request, "urlopen", fetch)

    return serve


@pytest.mark.parametrize("payload", [
    {}, {"tag_name": None}, {"tag_name": ""}, {"tag_name": "stable"},
    {"tag_name": 123}, {"tag_name": "v1.8.x"}, [],
], ids=["missing", "null", "empty", "label", "numeric-json", "malformed", "not-object"])
def test_check_update_reports_invalid_release_version(stub_release_metadata, payload):
    stub_release_metadata(payload)

    result = utils.check_update("1.8.408", "tester/synthetic-releases")

    assert result == {"ok": False, "latest": "", "url": "", "newer": False,
                      "error": "invalid_release_version"}


@pytest.mark.parametrize(("tag", "newer"), [
    ("1.8.407", False), ("v1.8.408", False), ("V1.8.409", True), ("v1.10.0", True),
])
def test_check_update_compares_valid_release_versions(stub_release_metadata, tag, newer):
    release_url = "https://example.invalid/release"
    stub_release_metadata({"tag_name": tag, "html_url": release_url})

    assert utils.check_update("1.8.408", "tester/synthetic-releases") == {
        "ok": True, "latest": tag, "url": release_url, "newer": newer, "error": "",
    }


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
@pytest.mark.parametrize("lite", [False, True], ids=["pro", "lite"])
def test_worker_reports_invalid_release_version_without_downloading(
        stub_release_metadata, monkeypatch, language, lite):
    import queue
    from unittest.mock import Mock

    import i18n
    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st = {"update_repo": "tester/synthetic-releases"}
    studio.q = queue.Queue()
    studio.is_lite = lite
    studio._update_busy = True
    stub_release_metadata({})
    download = Mock()
    monkeypatch.setattr(studio_module, "download_release", download)
    previous = i18n.get_lang()
    try:
        i18n.set_lang(language)
        studio._update_worker()

        event, (message, severity) = studio.q.get_nowait()
        assert (event, severity) == ("toast", "err")
        expected = i18n.STRINGS[language]["msg_update_invalid_version"]
        assert message == expected
        assert studio.q.get_nowait() == ("status", i18n.t("msg_update_fail"))
        # 失败原因也要留在关于页那一行上（toast 会消失，那一行不会）
        assert studio.q.get_nowait() == ("update_state", (message, "err"))
        assert studio.q.empty()
        assert not studio._update_busy
        download.assert_not_called()
    finally:
        i18n.set_lang(previous)


@pytest.mark.skipif(sys.platform != "win32", reason="update.bat only runs on Windows")
@pytest.mark.parametrize("lite,name", [(False, "LQA Studio"), (True, "LQA Studio Lite")],
                         ids=["pro", "lite"])
def test_apply_update_replaces_and_restarts_requested_edition(tmp_path, lite, name):
    app_dir = tmp_path / "installed app"
    internal = app_dir / "_internal"
    internal.mkdir(parents=True)
    (internal / "old.txt").write_bytes(b"x")
    exe = app_dir / f"{name}.exe"
    exe.write_bytes(b"old-exe")
    other = app_dir / ("LQA Studio.exe" if lite else "LQA Studio Lite.exe")
    other.write_bytes(b"not part of this update")
    package = _make_zip(tmp_path / "upd.zip", name)

    ok, result = utils.apply_update(package, app_dir, lite=lite)
    assert ok
    helper = Path(result)
    lines = helper.read_text(encoding="utf-8").splitlines()
    restart = f'start "" "{exe}"'
    assert [line for line in lines if line.startswith("start ")] == [restart]
    assert f'del /q "{exe}" 2>nul' in lines
    source = tmp_path / "_update_tmp" / name
    assert f'xcopy /e /y /q "{source}\\*" "{app_dir}\\" >nul' in lines
    lines[lines.index(restart)] = "rem synthetic executable"
    helper.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(["cmd", "/c", str(helper)], timeout=60)

    assert exe.read_bytes() == b"fake-exe"
    assert other.read_bytes() == b"not part of this update"
    assert (internal / "data.txt").read_bytes() == b"data"
    assert not (internal / "old.txt").exists()
    assert not (app_dir / name).exists()


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_apply_update_does_not_generate_helper_without_app(tmp_path, monkeypatch, platform):
    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform=platform))
    package = tmp_path / "upd.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("notes.txt", b"no app bundle")
    assert utils.apply_update(package, tmp_path / "installed app") == (False, "missing_app")
    assert not list((tmp_path / "_update_tmp").glob("_update.*"))


@pytest.mark.parametrize("member_name", [
    "../escape.txt",
    "nested/../../escape.txt",
    r"..\escape.txt",
    "/absolute.txt",
    "C:/absolute.txt",
])
def test_apply_update_rejects_unsafe_zip_paths(tmp_path, member_name):
    package = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr(member_name, b"must not escape")

    assert utils.apply_update(package, tmp_path / "installed app") == (
        False, "unsafe_archive")
    assert not (tmp_path / "_update_tmp").exists()
    assert not (tmp_path.parent / "escape.txt").exists()


@pytest.mark.parametrize("members", [
    [
        ("release/LQA Studio.exe", b"first"),
        ("release/./LQA Studio.exe", b"alias"),
    ],
    [
        ("release/LQA Studio.exe", b"file"),
        ("release/LQA Studio.exe/extra.txt", b"child"),
    ],
    [
        ("release/LQA Studio.exe/extra.txt", b"child"),
        ("release/LQA Studio.exe", b"file"),
    ],
    [
        ("release/conflict", b"file"),
        ("release/conflict/", b"directory"),
    ],
], ids=["normalized-duplicate", "file-before-child", "child-before-file",
        "file-directory-collision"])
def test_apply_update_rejects_ambiguous_zip_members(tmp_path, members):
    """重复目标或文件/目录冲突不能靠 extractall 的顺序决定最终内容。"""
    package = tmp_path / "ambiguous.zip"
    with zipfile.ZipFile(package, "w") as archive:
        for name, content in members:
            archive.writestr(name, content)

    assert utils.apply_update(package, tmp_path / "installed app") == (
        False, "unsafe_archive")
    assert not (tmp_path / "_update_tmp").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows extraction paths")
@pytest.mark.parametrize("alternate_name", ["Notes.txt", "notes.txt "])
def test_apply_update_rejects_windows_path_aliases_without_touching_stage(
        tmp_path, alternate_name):
    previous_stage = tmp_path / "_update_tmp"
    previous_stage.mkdir()
    original = previous_stage / "notes.txt"
    original.write_bytes(b"previous staging")
    package = tmp_path / "alias.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("release/notes.txt", b"first")
        archive.writestr(f"release/{alternate_name}", b"second")

    assert utils.apply_update(package, tmp_path / "installed app") == (
        False, "unsafe_archive")
    assert list(previous_stage.iterdir()) == [original]
    assert original.read_bytes() == b"previous staging"


@pytest.mark.parametrize("directory_first", [True, False], ids=["dir-first", "file-first"])
def test_apply_update_accepts_one_explicit_directory(tmp_path, monkeypatch, directory_first):
    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform="win32"))
    package = tmp_path / "ordered.zip"
    members = [("release/", b""), ("release/LQA Studio.exe", b"synthetic exe")]
    with zipfile.ZipFile(package, "w") as archive:
        for name, content in (members if directory_first else reversed(members)):
            archive.writestr(name, content)

    ok, helper = utils.apply_update(package, tmp_path / "installed app")
    assert ok and Path(helper).is_file()
    assert (tmp_path / "_update_tmp" / "release" / "LQA Studio.exe").read_bytes() == (
        b"synthetic exe")


def test_apply_update_keeps_macos_bundle_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform="darwin"))
    package = tmp_path / "upd.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("release/LQA Studio.app/Contents/Info.plist", b"synthetic bundle")
    app_dir = tmp_path / "installed app"
    ok, result = utils.apply_update(package, app_dir)
    assert ok
    bundle = tmp_path / "_update_tmp" / "release" / "LQA Studio.app"
    lines = Path(result).read_text(encoding="utf-8").replace("\\", "/").splitlines()
    assert f'cp -R "{bundle.as_posix()}" "{app_dir.as_posix()}/"' in lines
    assert f'open "{app_dir.as_posix()}/LQA Studio.app"' in lines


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
    assert utils.pick_release_asset([]) is None


@pytest.mark.parametrize(("lite", "own_zip", "other_zip"), [
    (False, "LQA-Studio.zip", "LQA-Studio-Lite.zip"),
    (True, "LQA-Studio-Lite.zip", "LQA-Studio.zip"),
], ids=["pro", "lite"])
def test_pick_release_asset_requires_same_edition(lite, own_zip, other_zip):
    matching = {"name": own_zip, "url": "own"}
    opposite = {"name": other_zip, "url": "other"}
    assert utils.pick_release_asset([matching], lite=lite) is matching
    assert utils.pick_release_asset([opposite], lite=lite) is None


@pytest.mark.parametrize("lite", [False, True], ids=["pro", "lite"])
def test_download_release_does_not_request_opposite_edition(tmp_path, monkeypatch, lite):
    import io
    import json
    import urllib.request
    from unittest.mock import Mock

    name = "LQA-Studio.zip" if lite else "LQA-Studio-Lite.zip"
    assets = [{"name": name, "url": "data:,unused"}]
    fetch = Mock(return_value=io.BytesIO(json.dumps({"assets": assets}).encode("utf-8")))
    monkeypatch.setattr(urllib.request, "urlopen", fetch)
    monkeypatch.setattr(utils, "_gh_token", lambda: "")
    target = tmp_path / "_update.zip"
    target.write_bytes(b"existing package")

    assert utils.download_release("v9.9.9", str(target), lite=lite) == (False, ("no_asset", ""))
    fetch.assert_called_once()
    assert target.read_bytes() == b"existing package"
    assert list(tmp_path.iterdir()) == [target]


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
    monkeypatch.setattr(utils, "_gh_token", lambda: "")
    dest = str(tmp_path / "u.zip")
    ok, res = utils.download_release("v9.9.9", dest, repo="someone/lqa")
    assert ok is False
    assert res == ("incomplete", "10/1000 bytes")
    assert not os.path.exists(dest), "残缺的包不该留在盘上"


@pytest.mark.parametrize("case,existing", [
    ("interrupted", False), ("interrupted", True),
    ("header-truncated", True), ("metadata-truncated", True), ("size-disagreement", True),
    ("invalid-zip", True), ("empty-zip", True), ("missing-size-truncated", False),
    ("locked", True), ("ok", True), ("ok-no-header", False), ("ok-no-sizes", False),
])
def test_download_release_publishes_only_complete_package(tmp_path, monkeypatch, case, existing):
    import io
    import json
    import urllib.request

    source = _make_zip(tmp_path / "upd.zip", "LQA Studio").read_bytes()
    dest = tmp_path / "_update.zip"
    previous = b"previous package" if existing else None
    if previous is not None:
        dest.write_bytes(previous)
    incomplete = case in {"header-truncated", "metadata-truncated", "size-disagreement"}
    payload = source[:-12] if incomplete else source
    if case == "invalid-zip":
        payload = b"x" * len(source)
    elif case == "empty-zip":
        empty = io.BytesIO()
        with zipfile.ZipFile(empty, "w"):
            pass
        payload = empty.getvalue()
    elif case == "missing-size-truncated":
        payload = source[:-12]
    reported_size = len(payload) if case in {"size-disagreement", "empty-zip"} else len(source)
    no_sizes = case in {"missing-size-truncated", "ok-no-sizes"}
    before_each_read = []
    progress = []
    attempts = []
    real_replace = os.replace

    class AssetStream(io.BytesIO):
        headers = ({} if no_sizes or case in {"metadata-truncated", "ok-no-header"}
                   else {"Content-Length": str(reported_size)})

        def read(self, size=-1):
            before_each_read.append(dest.read_bytes() if dest.exists() else None)
            if case == "interrupted" and self.tell():
                raise TimeoutError("synthetic stream interruption")
            return super().read(min(size, 48))

    def fetch(request, timeout):
        if request.full_url.endswith("/releases/tags/v9.9.9"):
            asset = {"name": "LQA-Studio.zip", "url": "https://example.invalid/asset"}
            if not no_sizes:
                asset["size"] = len(payload) if case == "empty-zip" else len(source)
            return io.BytesIO(json.dumps({"assets": [asset]}).encode("utf-8"))
        assert request.full_url == "https://example.invalid/asset"
        return AssetStream(payload)

    def replace(staged, destination):
        if Path(destination) == dest:
            staged = Path(staged)
            assert staged.parent == dest.parent and staged != dest
            assert staged.read_bytes() == source
            assert (dest.read_bytes() if dest.exists() else None) == previous
            attempts.append(staged)
            if case == "locked":
                raise PermissionError("synthetic locked destination")
        return real_replace(staged, destination)

    monkeypatch.setattr(urllib.request, "urlopen", fetch)
    monkeypatch.setattr(utils, "_gh_token", lambda: "")
    monkeypatch.setattr(utils.os, "replace", replace)
    ok, result = utils.download_release("v9.9.9", str(dest), repo="someone/lqa",
                                        progress=lambda done, total: progress.append((done, total)))

    if case.startswith("ok"):
        assert (ok, result) == (True, str(dest))
        assert dest.read_bytes() == source
        assert progress == [] if no_sizes else progress[-1] == (len(source), len(source))
        assert len(attempts) == 1
    else:
        assert not ok
        code, detail = result
        expected = "incomplete" if incomplete else (
            "invalid_zip" if case in {"invalid-zip", "empty-zip", "missing-size-truncated"} else "failed")
        assert code == expected and detail
        assert (dest.read_bytes() if dest.exists() else None) == previous
        assert len(attempts) == int(case == "locked")
    assert before_each_read and set(before_each_read) == {previous}
    assert {path.name for path in tmp_path.iterdir()} == (
        {"upd.zip", dest.name} if dest.exists() else {"upd.zip"})


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
@pytest.mark.parametrize(("code", "reason"), [
    ("no_asset", "msg_download_no_asset"),
    ("incomplete", "msg_download_incomplete"),
    ("invalid_zip", "msg_download_invalid_zip"),
    ("failed", "msg_download_retry"),
])
def test_failed_update_download_does_not_start_installation(tmp_path, monkeypatch, language, code, reason):
    import queue
    from unittest.mock import Mock

    import i18n
    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st, studio.q = {}, queue.Queue()
    studio.is_lite = False
    detail = "" if code == "no_asset" else "synthetic diagnostic"
    download = Mock(return_value=(False, (code, detail)))
    apply, log = Mock(), Mock()
    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio_module, "check_update",
                        lambda *_: {"ok": True, "newer": True, "latest": "v9.9.9"})
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "download_release", download)
    monkeypatch.setattr(studio_module, "apply_update", apply)
    monkeypatch.setattr(studio_module, "append_failure_log", log)
    previous = i18n.get_lang()
    try:
        i18n.set_lang(language)
        studio._update_busy = True
        studio._update_worker()
        assert not studio._update_busy
        assert studio.q.get_nowait() == ("status", i18n.t("msg_downloading") % "v9.9.9")
        assert studio.q.get_nowait() == ("toast", (i18n.t("msg_download_fail") % i18n.t(reason), "err"))
        assert studio.q.get_nowait() == ("status", i18n.t("msg_ready"))
        assert studio.q.empty()
    finally:
        i18n.set_lang(previous)
    apply.assert_not_called()
    if detail:
        log.assert_called_once_with(str(tmp_path / "logs"), "update", detail)
    else:
        log.assert_not_called()


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
@pytest.mark.parametrize("lite", [False, True], ids=["pro", "lite"])
def test_update_helper_launch_failure_returns_to_ready_and_can_retry(tmp_path, monkeypatch, language, lite):
    import queue
    from unittest.mock import Mock, call

    import i18n
    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st, studio.q, studio.is_lite = {}, queue.Queue(), lite
    studio.status, studio.toast, studio.root = Mock(), Mock(), Mock()
    package = tmp_path / "_update.zip"
    package.write_bytes(b"synthetic package")
    script = str(tmp_path / "helper")
    error = "synthetic updater launch error"
    launch = Mock(side_effect=[OSError(error), None])
    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "check_update",
                        lambda *_: {"ok": True, "newer": True, "latest": "v9.9.9"})
    monkeypatch.setattr(studio_module, "download_release", lambda *args, **kwargs: (True, str(package)))
    prepare = Mock(return_value=(True, script))
    monkeypatch.setattr(studio_module, "apply_update", prepare)
    monkeypatch.setattr(studio_module, "subprocess", SimpleNamespace(Popen=launch))

    def handle_events():
        while not studio.q.empty():
            studio._handle(studio.q.get_nowait())

    previous = i18n.get_lang()
    try:
        i18n.set_lang(language)
        studio._update_busy = True
        studio._update_worker()
        assert studio._update_busy
        prepare.assert_called_once_with(str(package), str(tmp_path), lite=lite)
        launch.assert_not_called()
        handle_events()
        assert not studio._update_busy
        reason = i18n.STRINGS[language]["msg_apply_launch_fail"]
        studio.toast.show.assert_called_once_with(i18n.t("msg_apply_fail") % reason, "err")
        assert studio.status.call_args_list == [
            call(i18n.t("msg_downloading") % "v9.9.9"),
            call(i18n.t("msg_applying")),
            call(i18n.t("msg_ready")),
        ]
        assert utils.read_failure_log(tmp_path / "logs")[0][1:] == ("update", error)
        assert package.read_bytes() == b"synthetic package"
        launch.assert_called_once()
        studio.root.destroy.assert_not_called()

        studio._update_busy = True
        studio._update_worker()
        assert studio._update_busy
        handle_events()
        assert not studio._update_busy
        assert launch.call_count == 2
        studio.root.destroy.assert_called_once()
    finally:
        i18n.set_lang(previous)


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
@pytest.mark.parametrize("lite", [False, True], ids=["pro", "lite"])
def test_update_rejects_package_with_wrong_edition(tmp_path, monkeypatch, language, lite):
    import queue
    from unittest.mock import Mock

    import i18n
    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st, studio.q, studio.is_lite = {}, queue.Queue(), not lite
    studio._update_busy = True
    opposite = "LQA Studio" if lite else "LQA Studio Lite"
    installed_name = "LQA Studio Lite.EXE" if lite else "LQA Studio.EXE"
    package = _make_zip(tmp_path / "_update.zip", opposite)
    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(studio_module, "sys", SimpleNamespace(
        platform="win32", frozen=True, executable=str(tmp_path / installed_name)))
    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "check_update",
                        lambda *_: {"ok": True, "newer": True, "latest": "v9.9.9"})
    download = Mock(return_value=(True, str(package)))
    monkeypatch.setattr(studio_module, "download_release", download)
    previous = i18n.get_lang()
    try:
        i18n.set_lang(language)
        studio._update_worker()
        assert download.call_args.kwargs["lite"] is lite
        reason = i18n.STRINGS[language]["msg_apply_missing_app"]
        assert list(studio.q.queue) == [
            ("status", i18n.t("msg_downloading") % "v9.9.9"),
            ("status", i18n.t("msg_applying")),
            ("toast", (i18n.t("msg_apply_fail") % reason, "err")),
            ("status", i18n.t("msg_ready")),
        ]
        assert not studio._update_busy
    finally:
        i18n.set_lang(previous)
    assert not list((tmp_path / "_update_tmp").glob("_update.*"))


@pytest.mark.parametrize("language", ["zh", "en", "ja", "ko"])
def test_update_does_not_reuse_locked_staging_files(tmp_path, monkeypatch, language):
    import queue
    import shutil

    import i18n
    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st, studio.q, studio.is_lite = {}, queue.Queue(), True
    stage_dir = tmp_path / "_update_tmp"
    retained = stage_dir / "previous" / "LQA Studio Lite.exe"
    retained.parent.mkdir(parents=True)
    retained.write_bytes(b"stale synthetic executable")
    package = tmp_path / "_update.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("release/notes.txt", b"no app in this update")

    def locked_cleanup(directory, **options):
        assert Path(directory) == stage_dir
        if not options.get("ignore_errors"):
            raise PermissionError("synthetic staging cleanup failure")

    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "check_update",
                        lambda *_: {"ok": True, "newer": True, "latest": "v9.9.9"})
    monkeypatch.setattr(studio_module, "download_release", lambda *_, **__: (True, str(package)))
    previous = i18n.get_lang()
    try:
        i18n.set_lang(language)
        with monkeypatch.context() as filesystem:
            filesystem.setattr(shutil, "rmtree", locked_cleanup)
            studio._update_busy = True
            studio._update_worker()
        assert not studio._update_busy
        reason = i18n.STRINGS[language]["msg_apply_stage_busy"]
        assert list(studio.q.queue)[-2:] == [
            ("toast", (i18n.t("msg_apply_fail") % reason, "err")),
            ("status", i18n.t("msg_ready")),
        ]
        assert retained.read_bytes() == b"stale synthetic executable"
        assert not list(stage_dir.glob("_update.*"))
        assert not (stage_dir / "release").exists()
        assert utils.read_failure_log(tmp_path / "logs")[0][1:] == (
            "update", "synthetic staging cleanup failure",
        )

        _make_zip(package, "LQA Studio Lite")
        studio._update_busy = True
        studio._update_worker()
        assert studio._update_busy and list(studio.q.queue)[-1][0] == "install_update"
        assert not retained.exists()
    finally:
        i18n.set_lang(previous)


@pytest.mark.parametrize("configured_repo", [None, "", "tester/alternate-releases"])
@pytest.mark.parametrize("lite", [False, True], ids=["pro", "lite"])
def test_update_download_uses_checked_repository(tmp_path, monkeypatch, configured_repo, lite):
    import queue
    from unittest.mock import Mock

    import lqa_studio as studio_module

    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st = {} if configured_repo is None else {"update_repo": configured_repo}
    studio.q, studio.is_lite = queue.Queue(), lite
    check = Mock(return_value={"ok": True, "newer": True, "latest": "v9.9.9"})
    observed = []

    def download(tag, dest, repo=None, progress=None, lite=False):
        observed.append((tag, dest, repo, lite))
        return False, ("no_asset", "")

    monkeypatch.setattr(studio_module, "HERE", str(tmp_path))
    monkeypatch.setattr(studio_module, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(studio_module, "can_write_dir", lambda _: True)
    monkeypatch.setattr(studio_module, "check_update", check)
    monkeypatch.setattr(studio_module, "download_release", download)

    studio._update_worker_inner()

    repo = configured_repo or None
    check.assert_called_once_with(studio_module.APP_VER, repo)
    assert observed == [("v9.9.9", str(tmp_path / "_update.zip"), repo, lite)]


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
    monkeypatch.setattr(studio, "LOG_DIR", str(tmp_path / "logs"))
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
