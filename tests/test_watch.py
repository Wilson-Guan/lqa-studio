# -*- coding: utf-8 -*-
"""监听目录（utils.watch_directory）：只处理已经写完的文件。

真实场景：把 200MB 的录屏拖进监听目录。发现即处理时拿到的是半个文件——
OCR 出乱码、转写直接失败，用户以为「自动处理坏了」。
"""
import os
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from utils import watch_directory


def _wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture()
def watcher(tmp_path):
    calls = []
    stops = []
    written = []

    def make(**kw):
        path = tmp_path / "watch"
        path.mkdir(exist_ok=True)
        stop = watch_directory(str(path), lambda p: calls.append((p, os.path.getsize(p))),
                               **kw)
        stops.append(stop)
        written.append(path)
        return path

    yield make, calls
    for stop in stops:
        stop.set()


def test_existing_files_are_ignored(watcher, tmp_path):
    """启动前就在目录里的文件不算「新文件」（否则每次开软件都重跑一遍）。"""
    make, calls = watcher
    folder = tmp_path / "watch"
    folder.mkdir()
    (folder / "old.png").write_bytes(b"x" * 100)
    make(interval=0.03, settle=0.0)
    time.sleep(0.3)
    assert calls == []


def test_finished_file_is_picked_up_once(watcher, tmp_path):
    """写完的文件只回调一次，字节数是完整大小。"""
    make, calls = watcher
    folder = make(interval=0.03, settle=0.0)
    (folder / "a.png").write_bytes(b"x" * 500)
    assert _wait(lambda: calls), "写完的文件没被处理"
    assert calls[0][1] == 500
    time.sleep(0.3)
    assert len(calls) == 1, "同一个文件被重复处理：%r" % (calls,)


@pytest.mark.parametrize("has_history", [False, True], ids=["new", "existing"])
@pytest.mark.parametrize("stderr", ["synthetic engine error", ""], ids=["stderr", "exit-code"])
def test_watch_ocr_does_not_index_output_from_failed_process(
        tmp_path, monkeypatch, has_history, stderr):
    from PIL import Image

    import lqa_studio as studio_module

    source = tmp_path / "synthetic.png"
    Image.new("RGB", (24, 16), "white").save(source)
    original = source.read_bytes()
    path = str(source)
    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st = {}
    studio.q = queue.Queue()
    engine = Mock(return_value=SimpleNamespace(returncode=2, stdout="incomplete OCR", stderr=stderr))
    failure_log = Mock()
    monkeypatch.setattr(studio_module, "run_hidden", engine)
    monkeypatch.setattr(studio_module, "append_failure_log", failure_log)

    history = studio_module.history
    if has_history:
        assert history.add("shot", path, "previous valid OCR")
    previous = history.search("", kind="shot")
    studio._watch_ocr(path)

    assert history.search("", kind="shot") == previous
    assert not history.search("incomplete OCR", kind="shot")
    assert source.read_bytes() == original
    detail = stderr or "tesseract (2)"
    failure_log.assert_called_once()
    assert failure_log.call_args.args[1:] == ("ocr", detail)
    assert studio.q.get_nowait() == (
        "log_lang", studio_module.tr("OCR 失败 %s：%s") % (source.name, detail))
    # 失败也要在界面上说一句：光写日志，人在别的页面根本不知道这张图没处理成
    assert studio.q.get_nowait() == (
        "toast", (studio_module.t("msg_watch_ocr_fail") % (source.name, detail[:60]), "err"))
    assert studio.q.empty()

    engine.return_value = SimpleNamespace(returncode=0, stdout="  合成 OCR 正文\n", stderr="notice")
    studio._watch_ocr(path)
    engine.assert_called_with(
        ["tesseract", path, "stdout", "-l", "eng+chi_sim"],
        capture_output=True, text=True, encoding="utf-8", timeout=180)
    row, = history.search("合成 OCR 正文", kind="shot")
    assert row[1] == path and row[4] == "合成 OCR 正文"
    assert source.read_bytes() == original


@pytest.mark.parametrize(("saved", "expected"), [
    pytest.param({}, "eng+chi_sim", id="legacy-default"),
    pytest.param({"ocr_lang": "eng"}, "eng", id="english-only"),
    pytest.param({"ocr_lang": "chi_sim"}, "chi_sim", id="chinese-only"),
    pytest.param({"ocr_lang": "jpn"}, "jpn", id="japanese"),
    pytest.param({"ocr_lang": "kor"}, "kor", id="korean"),
    pytest.param({"ocr_lang": "jpn+eng"}, "jpn+eng", id="custom-combination"),
    pytest.param({"ocr_lang": None}, "eng+chi_sim", id="invalid"),
])
def test_watch_ocr_uses_saved_language(tmp_path, monkeypatch, saved, expected):
    from PIL import Image

    import lqa_studio as studio_module
    import utils

    source = tmp_path / "watched.png"
    Image.new("RGB", (24, 16), "white").save(source)
    path = str(source)
    assert utils.save_settings(saved)
    studio = studio_module.Studio.__new__(studio_module.Studio)
    studio.st = utils.load_settings()
    studio.q = queue.Queue()
    engine = Mock(return_value=SimpleNamespace(returncode=0, stdout="合成 OCR 正文"))
    monkeypatch.setattr(studio_module, "run_hidden", engine)

    studio._watch_ocr(path)

    engine.assert_called_once_with(
        ["tesseract", path, "stdout", "-l", expected],
        capture_output=True, text=True, encoding="utf-8", timeout=180)
    row, = studio_module.history.search("合成 OCR 正文", kind="shot")
    assert row[1] == path and row[4] == "合成 OCR 正文"


@pytest.mark.parametrize("existing_at_start", [False, True])
def test_same_name_replacement_with_same_size_and_mtime(tmp_path, existing_at_start):
    folder = tmp_path / "watch"
    folder.mkdir()
    target = folder / "sample.wav"
    if existing_at_start:
        target.write_bytes(b"aaaa")
    arrivals = queue.Queue()
    stop = watch_directory(str(folder), lambda path: arrivals.put(
        (Path(path).name, Path(path).read_bytes())), interval=0.03, settle=0.0)
    try:
        if existing_at_start:
            (folder / "probe.wav").write_bytes(b"probe")
            assert arrivals.get(timeout=3) == ("probe.wav", b"probe")
        else:
            target.write_bytes(b"aaaa")
            assert arrivals.get(timeout=3) == (target.name, b"aaaa")

        original = target.stat()
        staging = tmp_path / "replacement.wav"
        staging.write_bytes(b"bbbb")
        os.utime(staging, ns=(original.st_atime_ns, original.st_mtime_ns))
        staging.replace(target)
        replaced = target.stat()
        assert (replaced.st_size, replaced.st_mtime_ns) == (original.st_size, original.st_mtime_ns)
        assert not os.path.samestat(original, replaced)
        assert arrivals.get(timeout=2) == (target.name, b"bbbb")
        with pytest.raises(queue.Empty):
            arrivals.get(timeout=0.15)
    finally:
        stop.set()


def test_in_place_update_waits_until_new_generation_is_stable(tmp_path):
    folder = tmp_path / "watch"
    folder.mkdir()
    target = folder / "sample.wav"
    target.write_bytes(b"aaaa")
    old = time.time() - 30
    os.utime(target, (old, old))
    arrivals = queue.Queue()
    settle = 0.3
    stop = watch_directory(str(folder), lambda path: arrivals.put(
        (Path(path).read_bytes(), time.monotonic())), interval=0.03, settle=settle)
    try:
        updated = time.monotonic()
        target.write_bytes(b"bbbb")
        os.utime(target, (old + 1, old + 1))
        content, accepted = arrivals.get(timeout=3)
        assert content == b"bbbb"
        assert accepted - updated >= settle - 0.025
        with pytest.raises(queue.Empty):
            arrivals.get(timeout=0.15)
    finally:
        stop.set()


def test_same_name_can_return_after_an_observed_absence(tmp_path):
    folder = tmp_path / "watch"
    folder.mkdir()
    target = folder / "sample.wav"
    target.write_bytes(b"same bytes, same file identity")
    arrivals = queue.Queue()
    stop = watch_directory(str(folder), lambda path: arrivals.put(Path(path).name),
                           interval=0.03, settle=0.0)
    try:
        parked = tmp_path / target.name
        target.rename(parked)
        (folder / "probe.wav").write_bytes(b"probe")
        assert arrivals.get(timeout=3) == "probe.wav"
        parked.rename(target)
        assert arrivals.get(timeout=2) == target.name
    finally:
        stop.set()


def test_unavailable_directory_does_not_replay_unchanged_files(tmp_path):
    folder = tmp_path / "watch"
    folder.mkdir()
    (folder / "old.wav").write_bytes(b"already present")
    arrivals = queue.Queue()
    stop = watch_directory(str(folder), lambda path: arrivals.put(Path(path).name),
                           interval=0.03, settle=0.0)
    try:
        parked = tmp_path / "offline"
        folder.rename(parked)
        time.sleep(0.12)
        parked.rename(folder)
        (folder / "probe.wav").write_bytes(b"probe")
        assert arrivals.get(timeout=3) == "probe.wav"
        with pytest.raises(queue.Empty):
            arrivals.get(timeout=0.15)
    finally:
        stop.set()


def test_file_still_being_copied_is_not_read_halfway(watcher, tmp_path):
    """边拷边变大时不能处理：回调看到的大小必须是最终大小。"""
    make, calls = watcher
    folder = make(interval=0.05, settle=0.3)      # 写一轮就 0.06s，稳定窗口必须跨过它
    target = folder / "big.wav"
    with open(target, "wb") as fh:
        for _ in range(4):
            fh.write(b"a" * 2000)
            fh.flush()
            time.sleep(0.06)                      # 跨过好几轮轮询
            assert not calls, "文件还在写就被处理了：%r" % (calls,)
    assert _wait(lambda: calls), "文件写完后再也没被处理"
    assert calls[0][1] == 8000, "处理时拿到的不是完整文件：%r" % (calls,)


def test_old_mtime_fires_without_waiting(watcher, tmp_path):
    """发现时文件本来就已经很老（从别处拖过来的完整文件）：当场处理。"""
    make, calls = watcher
    folder = make(interval=0.05, settle=0.3)
    target = folder / "done.png"
    target.write_bytes(b"y" * 300)
    old = time.time() - 30
    os.utime(target, (old, old))
    assert _wait(lambda: calls, timeout=2.0), "完整文件也要等 settle 才处理，太慢"
    assert calls[0][1] == 300


def test_handler_error_does_not_kill_the_watcher(tmp_path):
    """某个文件处理失败不能让整个监听线程停掉。"""
    folder = tmp_path / "watch"
    folder.mkdir()
    calls = []

    def boom(path):
        calls.append(os.path.basename(path))
        raise RuntimeError("handler failed")

    stop = watch_directory(str(folder), boom, interval=0.03, settle=0.0)
    try:
        (folder / "first.png").write_bytes(b"1")
        assert _wait(lambda: "first.png" in calls)
        (folder / "second.png").write_bytes(b"2")
        assert _wait(lambda: "second.png" in calls), "第一个文件抛错后监听不再工作"
    finally:
        stop.set()


def test_watcher_survives_missing_directory(tmp_path):
    """目录暂时不在（U 盘拔出）时线程不退出，回来以后继续处理新文件。"""
    folder = tmp_path / "watch"
    folder.mkdir()
    calls = []
    stop = watch_directory(str(folder), lambda p: calls.append(os.path.basename(p)),
                           interval=0.03, settle=0.0)
    try:
        import shutil
        shutil.rmtree(folder)
        time.sleep(0.2)
        folder.mkdir()
        (folder / "back.png").write_bytes(b"z")
        assert _wait(lambda: "back.png" in calls), "目录回来后监听没恢复"
    finally:
        stop.set()
