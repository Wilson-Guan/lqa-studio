

def test_stop_reports_join_timeout(tmp_path, monkeypatch):
    """采集线程卡在 record 里时，stop() 要能告诉调用方「超时了」，界面才好解释。"""
    import threading
    import time

    import audio

    cap = audio.AudioCapture(on_level=lambda v: None, on_tick=lambda t: None)
    # 一个不理会停止信号、一直在跑的线程，模拟端点卡死
    hang = threading.Thread(target=lambda: time.sleep(5), daemon=True)
    hang.start()
    cap.thread = hang
    cap.path = str(tmp_path / "a.wav")
    started = time.monotonic()
    finished = cap.stop(timeout=0.1)
    assert finished is False
    assert time.monotonic() - started < 2, "超时后不该继续等下去"

    done = threading.Thread(target=lambda: None)
    done.start()
    done.join()
    cap.thread = done
    assert cap.stop(timeout=1) is True
