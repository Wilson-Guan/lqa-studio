# -*- coding: utf-8 -*-
"""loopback 音频采集（录音后端）：Windows 用 WASAPI loopback，Mac 用 BlackHole 等虚拟声卡。"""
import os
import sys
import threading
import time
import wave

import numpy as np

from utils import SR, disk_free

IS_MAC = sys.platform == "darwin"

# 采集时磁盘剩余低于这个值就收手（每分钟约 11MB，留够收尾与转写产物的余量）
DISK_FLOOR_BYTES = 200 * 1024 * 1024
# 磁盘剩余不足时发给界面的标记：文案由界面按当前语言渲染
DISK_FULL = "disk_full"


class AudioCapture:
    def __init__(self, on_level, on_tick, on_error=None,
                 min_free_bytes=DISK_FLOOR_BYTES, disk_check_every=5.0):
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
        self._wav = None
        self._wav_lock = threading.Lock()

    def _write(self, payload):
        """边录边写盘：长录音不能全塞内存。

        以前把所有分片攒进 list、停止时再一次性写 wav：2 小时 48kHz 立体声
        就是约 2.7GB，加上 concatenate 的副本与 int16 转换会撞上 3–4GB
        内存，表现为录到后半程直接 MemoryError / 系统卡死，录音还没了。
        """
        with self._wav_lock:
            if self._wav is None:
                return
            self._wav.writeframes(payload)

    def _open_wav(self):
        with self._wav_lock:
            self._wav = wave.open(self.path, "wb")
            self._wav.setnchannels(2)
            self._wav.setsampwidth(2)
            self._wav.setframerate(SR)

    def _close_wav(self):
        # 与 _write 互斥：停止时的 join 超时后线程可能还在写
        with self._wav_lock:
            w, self._wav = self._wav, None
        if w is not None:
            try:
                w.close()
            except Exception:
                pass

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
            if err or close_err:
                self.error_kind = "disk" if err == DISK_FULL else "device"
                self._fail(err or close_err)
            else:
                self.capturing = False

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self.device_name

    def stop(self, timeout=15):
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=timeout)
        # join 超时（端点卡在 record 里）也别把未关闭的文件留在盘上：
        # _write 会看到 _wav 为 None 而跳过，收尾照常
        self._close_wav()
