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


def test_wav_sink_patches_header_while_recording(tmp_path):
    """录到一半也要是一个「能读、长度对」的 wav：崩溃后录音不至于全丢。

    旧实现（wave.Wave_write）只在 close() 补长度：进程被强杀后文件里全是
    数据、头上写着 0 帧，播放器和 wave.open 都当它空文件。
    """
    path = str(tmp_path / "live.wav")
    sink = _capture_sink(path)
    payload = np.full((4800, 2), 0.25, dtype="float32")
    pcm = (np.clip(payload, -1, 1) * 32767).astype("<i2").tobytes()
    try:
        for _ in range(5):
            sink.write(pcm)
            time.sleep(0.06)          # patch_every=0.02 → 每次写都会回写长度
        # 不 close，直接按「崩溃后」的样子去读
        with wave.open(path) as w:
            assert w.getnchannels() == 2
            assert w.getframerate() == audio.SR
            assert w.getnframes() == sink.frames == 5 * 4800, (
                "录制中文件头没更新，崩溃后这 1 秒录音就读不出来了")
            data = w.readframes(w.getnframes())
            assert len(data) == 5 * 4800 * 2 * 2
    finally:
        sink.close()
    with wave.open(path) as w:
        assert w.getnframes() == 5 * 4800, "close 之后长度要收尾一致"


def _capture_sink(path):
    return audio.WavSink(path, rate=audio.SR, channels=2, patch_every=0.02)


def test_capture_partial_file_readable_after_hard_stop(fake_soundcard, tmp_path):
    """模拟进程被强杀：不调用 stop()，文件也必须已经能读。"""
    path = str(tmp_path / "crash.wav")
    cap = audio.AudioCapture(lambda v: None, lambda t: None, None, patch_every=0.02)
    cap.start(path, speaker_name="Fake Speaker")
    try:
        assert _wait(lambda: cap.frames >= 4800 * 2, timeout=5)

        def readable_frames():
            try:
                with wave.open(path) as w:
                    return w.getnframes()
            except Exception:
                return 0

        # 回写按 patch_every 计（真实 15 秒一次），这里 0.02 秒一次
        assert _wait(lambda: readable_frames() > 0, timeout=3),             "录制中的文件头没写长度，崩溃后读不出帧数"
        assert readable_frames() <= cap.frames
    finally:
        cap.stop()      # 测试收尾，别留线程


def test_wav_sink_stops_at_riff_limit_and_keeps_file_valid(tmp_path):
    """WAV 头上限（32 位）到了要停下：已录部分仍是可播的完整文件。"""
    path = str(tmp_path / "long.wav")
    block = 2 * 2                        # 双声道 16bit
    sink = audio.WavSink(path, rate=48000, channels=2, sampwidth=2,
                         max_data_bytes=block * 10)
    chunk = b"\x01\x00\x02\x00" * 4      # 每块 4 帧
    assert sink.write(chunk) is True     # 4 帧
    assert sink.write(chunk) is True     # 8 帧
    assert sink.write(chunk) is False    # 12 帧 > 10 帧上限
    assert sink.full is True
    assert sink.frames == 8, "超限那次不能写进去"
    # 之后继续写也一律拒绝，头部不再变得不可读
    assert sink.write(chunk) is False
    sink.close()

    with wave.open(path) as fh:
        assert fh.getnframes() == 8, "头部长度必须等于真正写入的帧数"
        assert fh.getframerate() == 48000
        assert fh.readframes(8)


def test_audio_capture_reports_size_full(tmp_path):
    """采集中撞到 WAV 上限：收手并标记 size（界面按这个换文案）。"""
    errors = []
    cap = audio.AudioCapture(on_level=lambda v: None, on_tick=lambda t: None,
                             on_error=lambda m: errors.append(m),
                             min_free_bytes=0)
    # 直接验证写满分支：把 sink 上限压到极小，再走一次写入
    cap.path = str(tmp_path / "cap.wav")
    cap._open_wav()
    cap._sink.max_data_bytes = 4 * 2 * 2      # 只放得下 4 帧
    cap._write(b"\x00\x00\x00\x00" * 8)        # 8 帧 → 触发已满
    assert cap._size_full is True
    assert cap.stop_evt.is_set(), "满了要主动收手"
    cap._close_wav()
    with wave.open(cap.path) as fh:
        assert fh.getnframes() == 0
