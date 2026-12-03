# -*- coding: utf-8 -*-
"""LQA Studio 主题配色（深色/浅色）与 MDL2 图标码位。"""

DARK = {
    "bg": "#0B0E13", "surface": "#131720", "surface2": "#1A212C",
    "surface3": "#232D3A", "border": "#1F2836", "text": "#E7ECF4",
    "dim": "#8C97A9", "dim2": "#5D6878", "accent": "#5B9BFF",
    "accent_soft": "#17233A", "green": "#3BD599", "red": "#FF6B75", "amber": "#F7B32B",
    "shadow": "#05070B",
}

LIGHT = {
    "bg": "#F4F6FA", "surface": "#FFFFFF", "surface2": "#EDF0F5",
    "surface3": "#E2E7EF", "border": "#D8DEE8", "text": "#1A2230",
    "dim": "#5A6578", "dim2": "#8A94A6", "accent": "#3B82F6",
    "accent_soft": "#E3EDFC", "green": "#16A36A", "red": "#E5484D", "amber": "#D97706",
    "shadow": "#CCD3DE",
}


class T:
    # 界面缩放倍数：tk scaling 只管字号，而按钮/卡片/开关这些尺寸是写死的
    # 像素。150% 时字放大了、按钮没放大，文字就会顶出圆角背景、导航图标与
    # 文字叠在一起。窗口自身按这个倍数放大，控件尺寸也乘上它。
    scale = 1.0

    # Shared interface type scale: display, section, body, label, caption, micro.
    fs_display = 22
    fs_heading = 13
    fs_body = 11
    fs_label = 10
    fs_caption = 9
    fs_micro = 7

    f_ui = "Microsoft YaHei UI"
    f_num = "Cascadia Code"
    f_icon = "Segoe MDL2 Assets"

    bg = DARK["bg"]
    surface = DARK["surface"]
    surface2 = DARK["surface2"]
    surface3 = DARK["surface3"]
    border = DARK["border"]
    text = DARK["text"]
    dim = DARK["dim"]
    dim2 = DARK["dim2"]
    accent = DARK["accent"]
    accent_soft = DARK["accent_soft"]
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
