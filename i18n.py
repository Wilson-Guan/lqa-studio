# -*- coding: utf-8 -*-
"""i18n 语言资源：简体中文与英文，支持运行时切换。

用法：`from i18n import t, set_lang`；UI 文本写 `t("nav_shot")`。
新增字符串时在 zh / en 两套里各加一条，保持 key 一致。
"""

_LANG = "zh"

STRINGS = {
    "zh": {
        "app_subtitle": "Capture · Record · Transcribe",
        # 导航
        "nav_shot": "截图",
        "nav_audio": "录音",
        "nav_screen": "录屏",
        "nav_text": "转写",
        "nav_lang": "语言包",
        "nav_settings": "设置",
        "nav_about": "关于",
        # 页面标题 / 副标题
        "title_shot": "截图",
        "sub_shot": "全屏 / 区域 / 延时，存 PNG 并复制到剪贴板",
        "title_audio": "录音",
        "sub_audio": "抓系统声音，停止后自动切段并转写",
        "title_screen": "录屏",
        "sub_screen": "录桌面画面，可同时抓声音并合流",
        "title_text": "转写",
        "sub_text": "对已有音频/视频做离线转写",
        "title_lang": "语言包",
        "sub_lang": "按 key / 中文 / English 搜语言包，辅助判定文本",
        "title_settings": "设置",
        "sub_settings": "模型、语种与输出位置",
        "title_about": "关于",
        "sub_about": "版本信息与快捷键",
        # 主要按钮
        "btn_shot_full": "全屏截图",
        "btn_shot_region": "区域截图",
        "btn_shot_delay": "3 秒延时",
        "btn_ocr": "OCR 判读",
        "btn_match_lang": "匹配语言包",
        "btn_copy_path": "复制路径",
        "btn_push_feishu": "插到飞书",
        "btn_batch_push": "批量插图",
        "btn_open_dir": "打开目录",
        "btn_rec": "开始 / 停止录音",
        "btn_vid_start": "开始录屏",
        "btn_vid_stop": "停止录屏",
        "btn_transcribe": "转写",
        "btn_browse": "浏览…",
        "btn_batch_transcribe": "批量…",
        "btn_copy_all": "复制全文",
        "btn_export_csv": "导出 CSV",
        "btn_open_txt": "打开 txt",
        "btn_save": "保存设置",
        "btn_reset": "恢复默认",
        "btn_open_settings": "打开设置文件",
        "btn_search": "搜索",
        "btn_quotes_check": "开始体检",
        "btn_pick_root": "更改目录",
        "btn_pick_langdb": "选择…",
        # 状态
        "status_ready": "就绪",
        "status_recording": "录音中",
        "status_screen_rec": "录屏中",
        "status_stopped": "已停止",
    },
    "en": {
        "app_subtitle": "Capture · Record · Transcribe",
        "nav_shot": "Screenshot",
        "nav_audio": "Audio",
        "nav_screen": "Recorder",
        "nav_text": "Transcribe",
        "nav_lang": "Lang Pack",
        "nav_settings": "Settings",
        "nav_about": "About",
        "title_shot": "Screenshot",
        "sub_shot": "Full screen / region / delay, save PNG and copy",
        "title_audio": "Audio",
        "sub_audio": "Capture system audio, auto-segment and transcribe",
        "title_screen": "Recorder",
        "sub_screen": "Record desktop, optionally capture audio and mux",
        "title_text": "Transcribe",
        "sub_text": "Offline transcription of existing audio / video",
        "title_lang": "Lang Pack",
        "sub_lang": "Search by key / Chinese / English",
        "title_settings": "Settings",
        "sub_settings": "Model, language and output location",
        "title_about": "About",
        "sub_about": "Version and shortcuts",
        "btn_shot_full": "Full Screen",
        "btn_shot_region": "Region",
        "btn_shot_delay": "3s Delay",
        "btn_ocr": "OCR",
        "btn_match_lang": "Match Lang",
        "btn_copy_path": "Copy Path",
        "btn_push_feishu": "To Feishu",
        "btn_batch_push": "Batch",
        "btn_open_dir": "Open Folder",
        "btn_rec": "Start / Stop",
        "btn_vid_start": "Start",
        "btn_vid_stop": "Stop",
        "btn_transcribe": "Transcribe",
        "btn_browse": "Browse…",
        "btn_batch_transcribe": "Batch…",
        "btn_copy_all": "Copy All",
        "btn_export_csv": "Export CSV",
        "btn_open_txt": "Open txt",
        "btn_save": "Save",
        "btn_reset": "Reset",
        "btn_open_settings": "Open Settings",
        "btn_search": "Search",
        "btn_quotes_check": "Check",
        "btn_pick_root": "Change",
        "btn_pick_langdb": "Select…",
        "status_ready": "Ready",
        "status_recording": "Recording",
        "status_screen_rec": "Recording",
        "status_stopped": "Stopped",
    },
}


def set_lang(lang):
    global _LANG
    _LANG = lang if lang in STRINGS else "zh"


def get_lang():
    return _LANG


def t(key):
    return STRINGS.get(_LANG, STRINGS["zh"]).get(key, STRINGS["zh"].get(key, key))
