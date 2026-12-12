# -*- coding: utf-8 -*-
"""loopback 音频采集（录音后端）：Windows 用 WASAPI loopback，Mac 用 BlackHole 等虚拟声卡。"""
import os
import struct
import sys
import threading
import time

import numpy as np

from utils import SR, disk_free

IS_MAC = sys.platform == "darwin"

# 采集时磁盘剩余低于这个值就收手（每分钟约 11MB，留够收尾与转写产物的余量）
DISK_FLOOR_BYTES = 200 * 1024 * 1024
# 磁盘剩余不足时发给界面的标记：文案由界面按当前语言渲染
DISK_FULL = "disk_full"
# WAV（RIFF）头里长度字段是 32 位：数据超过这个数就写不回去了
RIFF_MAX_BYTES = 0xFFFFFFFF
# 录音文件写满 RIFF 上限时发给界面的标记
SIZE_FULL = "size_full"


class WavSink:
    """自己写 WAV 头，好在录到一半时回写长度。

    `wave.Wave_write` 只在 `close()` 里补 RIFF/data 长度：进程被强杀、蓝屏、
    或系统直接回收内存之后，文件里躺着一整场会议的数据、头上却写着 0 帧，
    播放器和我们自己的 `wave.open()` 都会把它当空文件——录音等于没有。
    这里每 `patch_every` 秒回写一次长度，崩了最多丢最后十几秒。
    """

    HEADER_BYTES = 44

    def __init__(self, path, rate=SR, channels=2, sampwidth=2, patch_every=15.0,
                 max_data_bytes=None):
        self.path = path
        self.rate = int(rate)
        self.channels = int(channels)
        self.sampwidth = int(sampwidth)
        self.patch_every = float(patch_every)
        self.frames = 0
        self.closed = False
        # 留 128 字节余量：RIFF 头里还要放 fmt/data 块本身
        self.max_data_bytes = int(max_data_bytes if max_data_bytes is not None
                                  else RIFF_MAX_BYTES - 128)
        self.full = False          # 到了 RIFF 上限：不再写入，头部保持有效
        self._last_patch = 0.0
        self._fh = open(path, "wb")
        try:
            self._write_header(0)
            self._fh.flush()
            self._last_patch = time.time()
        except Exception:
            try:
                self._fh.close()
            finally:
                self._fh = None
            raise

    # ---- 内部：44 字节标准 PCM 头 ----
    def _header(self, frames):
        block_align = self.channels * self.sampwidth
        data_bytes = int(frames) * block_align
        fmt = struct.pack("<HHIIHH", 1, self.channels, self.rate,
                          self.rate * block_align, block_align, 8 * self.sampwidth)
        return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVE"
                + b"fmt " + struct.pack("<I", 16) + fmt
                + b"data" + struct.pack("<I", data_bytes))

    def _write_header(self, frames):
        self._fh.seek(0)
        self._fh.write(self._header(frames))
        self._fh.seek(0, os.SEEK_END)

    def write(self, payload):
        """追加 PCM 数据；到时间就把长度回写一次（崩溃时文件仍是可播的）。

        返回 False 表示这次没写进去（已到 RIFF 上限）。48kHz 立体声 16bit
        每秒 192KB，这个上限约在 6 小时后到；超过后头部写不回去，文件会变成
        「有数据但长度错」的半坏档，所以宁可停下并明确告诉用户。
        """
        if self.closed or self._fh is None:
            return None
        block = self.channels * self.sampwidth
        if self.frames * block + len(payload) > self.max_data_bytes:
            # 先把已有部分的长度最后写一次（保证已录的可播），再标记写满
            try:
                self._write_header(self.frames)
                self._fh.flush()
            except Exception:
                pass
            self.full = True
            return False
        self._fh.write(payload)
        self.frames += len(payload) // block
        if time.time() - self._last_patch >= self.patch_every:
            self.patch()
        return True

    def patch(self):
        """把当前长度写回头里（不关闭文件）。"""
        if self.closed or self._fh is None:
            return
        if self.frames * self.channels * self.sampwidth > self.max_data_bytes:
            self.full = True
            return
        self._write_header(self.frames)
        self._fh.flush()
        self._last_patch = time.time()

    def close(self):
        if self.closed:
            return
        try:
            self.patch()
        finally:
            self.closed = True
            fh, self._fh = self._fh, None
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass


class AudioCapture:
    def __init__(self, on_level, on_tick, on_error=None,
                 min_free_bytes=DISK_FLOOR_BYTES, disk_check_every=5.0,
                 patch_every=15.0):
        self.on_level, self.on_tick = on_level, on_tick
        self.on_error = on_error
        self.stop_evt = threading.Event()
        self.thread = None
        self.path = None
        self.capturing = False
        self.device_name = ""
        self.error = ""
        self.frames = 0        # 已采集的帧数；长时间为 0 说明端点没出声
        self.min_free_bytes = min_free_bytes
        self.disk_check_every = disk_check_every
        self.error_kind = ""   # 中途停下来的原因（disk / 设备异常）
        self.patch_every = patch_every
        self._sink = None
        self._wav_lock = threading.Lock()
        self._size_full = False     # WAV 到了 RIFF 上限（约 6 小时 48kHz 立体声）

    def _write(self, payload):
        """边录边写盘：长录音不能全塞内存。

        以前把所有分片攒进 list、停止时再一次性写 wav：2 小时 48kHz 立体声
        就是约 2.7GB，加上 concatenate 的副本与 int16 转换会撞上 3–4GB
        内存，表现为录到后半程直接 MemoryError / 系统卡死，录音还没了。
        """
        with self._wav_lock:
            if self._sink is None:
                return
            ok = self._sink.write(payload)
            if ok is False:
                # 头部已经写不回去了：到此为止，已录部分是完整可播的
                self._size_full = True
                self.stop_evt.set()

    def _open_wav(self):
        with self._wav_lock:
            self._sink = WavSink(self.path, rate=SR, channels=2,
                                 patch_every=self.patch_every)

    def _close_wav(self):
        # 与 _write 互斥：停止时的 join 超时后线程可能还在写
        with self._wav_lock:
            sink, self._sink = self._sink, None
        if sink is not None:
            sink.close()

    def _fail(self, msg, notify=True):
        self.error = msg
        self.capturing = False
        if notify and self.on_error:
            try:
                self.on_error(msg)
            except Exception:
                pass

    def start(self, path, speaker_name=None):
        """开始采集。设备找不到/被占用时返回 None，而不是把异常抛进界面。"""
        self.path = path
        self.error = ""
        try:
            import soundcard as sc
            spk = None
            if IS_MAC:
                # Mac：loopback 用 BlackHole 等虚拟声卡（输入设备/麦克风）
                if speaker_name:
                    for s in sc.all_microphones(include_loopback=True):
                        if s.name == speaker_name:
                            spk = s
                            break
                if spk is None:
                    spk = sc.default_microphone()
                if spk is None:
                    self._fail("no default microphone", notify=False)
                    return None
                self.device_name = spk.name
                mic = spk
            else:
                # Windows：WASAPI loopback，从输出端点找
                if speaker_name:
                    try:
                        for s in sc.all_speakers():
                            if s.name == speaker_name:
                                spk = s
                                break
                    except Exception:
                        spk = None
                if spk is None:
                    spk = sc.default_speaker()
                if spk is None:
                    self._fail("no default speaker", notify=False)
                    return None
                self.device_name = spk.name
                mic = sc.get_microphone(id=str(spk.id), include_loopback=True)
        except Exception as e:
            self._fail(str(e) or e.__class__.__name__, notify=False)
            return None

        self.error_kind = ""
        self._size_full = False
        try:
            self._open_wav()
        except Exception as e:
            self._fail(str(e) or e.__class__.__name__, notify=False)
            self.capturing = False
            return None
        self.stop_evt.clear()
        self.capturing = True

        def run():
            t0 = time.time()
            err = ""
            # WASAPI 在本线程里需要 COM：不初始化会偶发
            # "Error 0x800401f0 (CO_E_NOTINITIALIZED)"
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            last_disk = t0
            try:
                with mic.recorder(samplerate=SR, channels=2) as rec:
                    while not self.stop_evt.is_set():
                        d = rec.record(numframes=4800)
                        if d is None or len(d) == 0:
                            continue
                        pcm = (np.clip(d, -1, 1) * 32767).astype("<i2")
                        self._write(pcm.tobytes())
                        self.frames += len(d)
                        self.on_level(float(np.abs(d).max()))
                        self.on_tick(time.time() - t0)
                        now = time.time()
                        if now - last_disk >= self.disk_check_every:
                            # 录音是一直往盘上写的：写满之前收手，已录部分才是完整的
                            last_disk = now
                            free = disk_free(os.path.dirname(self.path) or ".")
                            if free is not None and free < self.min_free_bytes:
                                err = DISK_FULL
                                self.stop_evt.set()
            except Exception as e:
                # 设备被拔掉/被独占时会走到这里：已录到的已经在盘上，再告诉界面
                err = str(e) or e.__class__.__name__
            finally:
                close_err = ""
                try:
                    self._close_wav()
                except Exception as e:
                    close_err = str(e) or e.__class__.__name__
            if self._size_full and not err:
                err = SIZE_FULL
            if err or close_err:
                if err == DISK_FULL:
                    self.error_kind = "disk"
                elif err == SIZE_FULL:
                    self.error_kind = "size"
                else:
                    self.error_kind = "device"
                self._fail(err or close_err)
            else:
                self.capturing = False

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self.device_name

    def stop(self, timeout=15):
        """停止采集。返回 True 表示线程已退出，False 表示加入超时（端点卡在 record 里）。

        超时不是正常情况：文件能收尾，但尾部可能缺一点，调用方该告诉用户。
        """
        self.stop_evt.set()
        finished = True
        if self.thread:
            self.thread.join(timeout=timeout)
            finished = not self.thread.is_alive()
        # join 超时（端点卡在 record 里）也别把未关闭的文件留在盘上：
        # _write 会看到 _wav 为 None 而跳过，收尾照常
        self._close_wav()
        return finished
