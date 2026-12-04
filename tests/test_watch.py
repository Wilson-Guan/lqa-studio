# -*- coding: utf-8 -*-
"""监听目录（utils.watch_directory）：只处理已经写完的文件。

真实场景：把 200MB 的录屏拖进监听目录。发现即处理时拿到的是半个文件——
OCR 出乱码、转写直接失败，用户以为「自动处理坏了」。
"""
import os
import threading
import time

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


def test_file_still_being_copied_is_not_read_halfway(watcher, tmp_path):
    """边拷边变大时不能处理：回调看到的大小必须是最终大小。"""
    make, calls = watcher
    folder = make(interval=0.05, settle=5.0)      # settle 很长，只能靠「大小不变」判断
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
