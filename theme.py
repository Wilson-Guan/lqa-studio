# -*- coding: utf-8 -*-
"""LQA Studio 主题配色（深色/浅色）与 MDL2 图标码位。"""

DARK = {
    "bg": "#151B20", "rail": "#10171B", "surface": "#1D252B",
    "surface2": "#141C21", "surface3": "#2A363C", "border": "#334046",
    "text": "#EEF5F2", "dim": "#B1C2BE", "dim2": "#92A5A2",
    "accent": "#73E0C4", "accent_soft": "#243E3B", "on_accent": "#102820",
    "green": "#77D5A1", "red": "#FF7A83", "amber": "#F6C36B",
    "shadow": "#0B1013",
}

LIGHT = {
    "bg": "#F1F5F3", "rail": "#E5EEEB", "surface": "#FFFFFF",
    "surface2": "#F0F5F3", "surface3": "#E0EAE6", "border": "#C9D8D3",
    "text": "#182A29", "dim": "#4B6561", "dim2": "#566F6B",
    "accent": "#096B5B", "accent_soft": "#D6ECE5", "on_accent": "#FFFFFF",
    "green": "#116A45", "red": "#B43B46", "amber": "#90530B",
    "shadow": "#D0DCD8",
}


class T:
    # 界面缩放倍数：tk scaling 只管字号，而按钮/卡片/开关这些尺寸是写死的
    # 像素。150% 时字放大了、按钮没放大，文字就会顶出圆角背景、导航图标与
    # 文字叠在一起。窗口自身按这个倍数放大，控件尺寸也乘上它。
    scale = 1.0

    # Shared interface type scale: display, section, body, label, caption, micro.
    fs_display = 24
    fs_heading = 13
    fs_body = 11
    fs_label = 10
    fs_caption = 9
    fs_micro = 7

    f_ui = "Microsoft YaHei UI"
    f_num = "Cascadia Code"
    f_icon = "Segoe MDL2 Assets"

    bg = DARK["bg"]
    rail = DARK["rail"]
    surface = DARK["surface"]
    surface2 = DARK["surface2"]
    surface3 = DARK["surface3"]
    border = DARK["border"]
    text = DARK["text"]
    dim = DARK["dim"]
    dim2 = DARK["dim2"]
    accent = DARK["accent"]
    accent_soft = DARK["accent_soft"]
    on_accent = DARK["on_accent"]
    green = DARK["green"]
    red = DARK["red"]
    amber = DARK["amber"]
    shadow = DARK["shadow"]

    @classmethod
    def set_scale(cls, factor):
        try:
            f = float(factor)
        except Exception:
            f = 1.0
        cls.scale = max(0.75, min(3.0, f))
        return cls.scale

    @classmethod
    def apply(cls, theme):
        colors = LIGHT if theme == "light" else DARK
        for k, v in colors.items():
            setattr(cls, k, v)


# MDL2 图标码位
I_SHOT = "\uE722"
I_MIC = "\uE720"
I_VIDEO = "\uE714"
I_DOC = "\uE8A5"
I_GEAR = "\uE713"
I_INFO = "\uE946"
I_COPY = "\uE8C8"
I_FOLDER = "\uE838"
I_PLAY = "\uE768"
I_STOP = "\uE71A"
I_SEARCH = "\uE721"
I_HISTORY = "\uE81C"
