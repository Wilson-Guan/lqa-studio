# -*- coding: utf-8 -*-
"""核心纯函数单元测试。"""
import numpy as np

from utils import human_size, normalize_quotes, word_diff, score_quotes, segment_quotes, check_placeholders


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"


def test_normalize_quotes():
    assert normalize_quotes("Hello, World!") == "hello world"
    assert normalize_quotes("<b>Bold</b> text") == "bold text"
    assert normalize_quotes("  Mixed   CASE  ") == "mixed case"


def test_word_diff():
    assert word_diff("new moon strike", "new moon strikes") == "~[strike→strikes]"
    assert word_diff("the quick fox", "the quick brown fox") == "+[brown]"
    assert word_diff("hello world here", "hello world") == "-[here]"
    assert word_diff("hello world", "hello world") == ""


def test_score_quotes():
    assert score_quotes("magic tricks", "magic tricks") == 1.0
    assert score_quotes("magic tricks", "completely different") < 0.3
    assert score_quotes("", "anything") == 0.0


def test_segment_quotes():
    sr = 16000
    audio = np.zeros(sr * 4, dtype="float32")
    t = np.arange(sr * 4) / sr
    audio += 0.3 * np.sin(2 * np.pi * 440 * t) * ((t > 0.5) & (t < 1.0))
    audio += 0.3 * np.sin(2 * np.pi * 440 * t) * ((t > 2.0) & (t < 2.6))
    segs = segment_quotes(audio)
    assert len(segs) == 2
    # 全静音应切 0 段
    assert segment_quotes(np.zeros(sr * 2, dtype="float32")) == []


def test_check_placeholders():
    assert check_placeholders("你好%s", "Hello %s") == ([], [])
    assert check_placeholders("第{0}章", "Chapter {1}") == (['{0}'], ['{1}'])
    assert check_placeholders("<color=red>红", "Red") == (['<color=red>'], [])
    assert check_placeholders("欢迎", "Welcome @Player") == ([], ['@Player'])
