# -*- coding: utf-8 -*-
"""主题属性静态检查：代码里用到的 T.xxx 必须在 theme.T 上真实存在。

起因：某次改动在截图页和录音页写了 `fg=T.fg`，但主题里只有 `text`，
结果**整个程序启动即崩**（pytest 当时没覆盖 GUI 构造，所以没发现）。
这类拼错的代价极大、检查成本极低，用正则扫一遍即可。
"""
import io
import os
import re

import pytest

import theme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERN = re.compile(r"\bT\.([a-z][a-z0-9_]*)\b")
# 这些不是颜色/字体属性，是 T 上的方法或无关标识
IGNORE = {"apply"}


def _scan():
    used = {}
    for name in os.listdir(ROOT):
        if not name.endswith(".py") or name in ("theme.py",):
            continue
        path = os.path.join(ROOT, name)
        with io.open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                for attr in PATTERN.findall(line):
                    used.setdefault(attr, []).append("%s:%d" % (name, lineno))
    return used


def test_theme_attrs_exist():
    missing = {}
    for attr, where in _scan().items():
        if attr in IGNORE:
            continue
        if not hasattr(theme.T, attr):
            missing[attr] = where[:3]
    assert not missing, "theme.T 缺少这些属性: %r" % missing


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_both_themes_define_same_attrs(theme_name):
    import theme as th
    th.T.apply(theme_name)
    colors = th.DARK if theme_name == "dark" else th.LIGHT
    for key in colors:
        assert getattr(th.T, key) == colors[key]
    th.T.apply("dark")


def test_theme_attr_set_matches_palette():
    """两套配色必须定义同一组键，否则切主题会留旧颜色。"""
    assert set(theme.DARK) == set(theme.LIGHT)
