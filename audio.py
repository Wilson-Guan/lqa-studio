# -*- coding: utf-8 -*-
"""WASAPI loopback 音频采集（录音后端）。"""
import threading
import time
import wave

import numpy as np

from utils import SR


class AudioCapture:
    def __init__(self, on_level, on_tick):
        self.on_level, self.on_tick = on_level, on_tick
        self.stop_evt = threading.Event()
        self.thread = None
        self.path = None
        self.capturing = False
        self.device_name = ""

    def start(self, path, speaker_name=None):
        import soundcard as sc
        self.path = path
        self.stop_evt.clear()
        self.capturing = True
        spk = None
        if speaker_name:
            for s in sc.all_speakers():
                if s.name == speaker_name:
                    spk = s
                    break
        if spk is None:
            spk = sc.default_speaker()
        self.device_name = spk.name
        mic = sc.get_microphone(id=str(spk.id), include_loopback=True)

        def run():
            chunks, t0 = [], time.time()
            with mic.recorder(samplerate=SR, channels=2) as rec:
                while not self.stop_evt.is_set():
                    d = rec.record(numframes=4800)
                    chunks.append(d)
                    self.on_level(float(np.abs(d).max()))
                    self.on_tick(time.time() - t0)
            data = np.concatenate(chunks) if chunks else np.zeros((0, 2), "float32")
            pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
            with wave.open(self.path, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes(pcm.tobytes())
            self.capturing = False

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self.device_name

    def stop(self, timeout=15):
        self.stop_evt.set()
        if self.thread:
            self.thread.join(timeout=timeout)
