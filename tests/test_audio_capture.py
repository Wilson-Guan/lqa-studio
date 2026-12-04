# -*- coding: utf-8 -*-
"""录音采集（audio.AudioCapture）：边录边写盘 + 磁盘余量收手。

背景：原来把每个分片攒进 list，停止时才一次性写 wav。2 小时 48kHz 立体声
约 2.7GB，加上 concatenate 的副本与 int16 转换会撞在 3–4GB 上——表现为
录到后半程 MemoryError / 系统卡死，而录音文件还没有任何内容。
"""
import os
import sys
import threading  # noqa: F401  (供调试/扩展)
import time
import types
import wave

import numpy as np
import pytest

import audio


class _FakeRecorder:
    def __init__(self, chunk, delay=0.005):
        self.chunk = chunk
        self.delay = delay

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def record(self, numframes):
        time.sleep(self.delay)
        return np.full((numframes, 2), self.chunk, dtype="float32")


class _FakeMic:
    def __init__(self, chunk):
        self.chunk = chunk

    def recorder(self, samplerate=None, channels=None):
        return _FakeRecorder(self.chunk)


@pytest.fixture()
def fake_soundcard(monkeypatch):
    """假装有一块声卡：Windows 分支走 all_speakers/get_microphone。"""
    speaker = types.SimpleNamespace(name="Fake Speaker", id="spk-1")

    class _SC:
        @staticmethod
        def all_speakers():
            return [speaker]

        @staticmethod
        def default_speaker():
            return speaker

        @staticmethod
        def get_microphone(id=None, include_loopback=False):
            return _FakeMic(0.25)

        @staticmethod
        def all_microphones(include_loopback=True):
            return [types.SimpleNamespace(name="Fake Mic")]

        @staticmethod
        def default_microphone():
            return types.SimpleNamespace(name="Fake Mic")

    monkeypatch.setitem(sys.modules, "soundcard", _SC)
    monkeypatch.setattr(audio, "IS_MAC", False)
    return _SC


def os_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _wait(predicate, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_capture_streams_to_disk(fake_soundcard, tmp_path):
    """录音过程中就要有内容落盘，不能等停止才一次性写。"""
    path = str(tmp_path / "long.wav")
    levels = []
    errors = []
    cap = audio.AudioCapture(levels.append, lambda t: None, errors.append)
    assert cap.start(path, speaker_name="Fake Speaker") == "Fake Speaker"
    try:
        assert _wait(lambda: cap.frames > 0 and os_size(path) > 44), \
            "录音开始后文件应随即增长（大小 %d）" % os_size(path)
        # 内存里不能攒音频：旧实现走的是 chunks 列表
        assert not hasattr(cap, "chunks")
        grown = os_size(path)
        assert _wait(lambda: os_size(path) > grown, timeout=3), "边录边写没继续增长"
    finally:
        cap.stop()
    assert not cap.capturing
    assert not errors, errors
    with wave.open(path) as w:
        assert w.getframerate() == audio.SR
        assert w.getnchannels() == 2
        assert w.getnframes() == cap.frames, (w.getnframes(), cap.frames)
        assert w.getnframes() > 0
    assert levels, "电平回调应该被调用"


def test_capture_stops_when_disk_runs_low(fake_soundcard, tmp_path, monkeypatch):
    """磁盘剩不到余量线就自己收手：已录部分要是一个能打开的完整 wav。"""
    monkeypatch.setattr(audio, "disk_free", lambda p: 10 * 1024 * 1024)
    path = str(tmp_path / "low.wav")
    errors = []
    cap = audio.AudioCapture(lambda v: None, lambda t: None, errors.append,
                             min_free_bytes=200 * 1024 * 1024, disk_check_every=0)
    cap.start(path, speaker_name="Fake Speaker")
    try:
        assert _wait(lambda: not cap.capturing, timeout=5), "磁盘不足时没有自动停止"
    finally:
        cap.stop()
    assert cap.error == audio.DISK_FULL
    assert cap.error_kind == "disk"
    assert errors and errors[0] == audio.DISK_FULL
    with wave.open(path) as w:
        assert w.getnframes() > 0, "已录部分不该丢"


def test_capture_device_error_keeps_recorded_part(fake_soundcard, tmp_path, monkeypatch):
    """设备中途被拔：已录内容落盘 + 报错，而不是抛异常或丢文件。"""
    path = str(tmp_path / "gone.wav")
    errors = []
    cap = audio.AudioCapture(lambda v: None, lambda t: None, errors.append)

    class Boom(_FakeMic):
        def recorder(self, samplerate=None, channels=None):
            class Rec(_FakeRecorder):
                calls = 0

                def record(self, numframes):
                    Rec.calls += 1
                    if Rec.calls > 3:
                        raise RuntimeError("device unplugged")
                    return super().record(numframes)

            return Rec(self.chunk)

    fake_soundcard.get_microphone = lambda id=None, include_loopback=False: Boom(0.3)
    cap.start(path, speaker_name="Fake Speaker")
    assert _wait(lambda: not cap.capturing, timeout=5)
    cap.stop()
    assert "device unplugged" in cap.error
    assert cap.error_kind == "device"
    assert errors, "界面要收到一条错误"
    with wave.open(path) as w:
        assert w.getnframes() > 0
