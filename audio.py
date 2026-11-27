# -*- coding: utf-8 -*-
"""loopback 音频采集（录音后端）：Windows 用 WASAPI loopback，Mac 用 BlackHole 等虚拟声卡。"""
import sys
import threading
import time
import wave

import numpy as np

from utils import SR

IS_MAC = sys.platform == "darwin"


class AudioCapture:
    def __init__(self, on_level, on_tick, on_error=None):
        self.on_level, self.on_tick = on_level, on_tick
        self.on_error = on_error
        self.stop_evt = threading.Event()
        self.thread = None
        self.path = None
        self.capturing = False
        self.device_name = ""
        self.error = ""
        self.frames = 0        # 已采集的帧数；长时间为 0 说明端点没出声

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

        self.stop_evt.clear()
        self.capturing = True

        def run():
            chunks, t0 = [], time.time()
            err = ""
            # WASAPI 在本线程里需要 COM：不初始化会偶发
            # "Error 0x800401f0 (CO_E_NOTINITIALIZED)"
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            try:
                with mic.recorder(samplerate=SR, channels=2) as rec:
                    while not self.stop_evt.is_set():
                        d = rec.record(numframes=4800)
                        chunks.append(d)
                        self.frames += len(d)
                        self.on_level(float(np.abs(d).max()))
                        self.on_tick(time.time() - t0)
            except Exception as e:
                # 设备被拔掉/被独占时会走到这里：已录到的先落盘，再告诉界面
                err = str(e) or e.__class__.__name__
            data = np.concatenate(chunks) if chunks else np.zeros((0, 2), "float32")
            pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
            try:
                with wave.open(self.path, "wb") as w:
                    w.setnchannels(2)
                    w.setsampwidth(2)
                    w.setframerate(SR)
                    w.writeframes(pcm.tobytes())
            except Exception as e:
                err = err or str(e)
            if err:
                self._fail(err)
            else:
                self.capturing = False

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self.device_name

    def stop(self, timeout=15):
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=timeout)
