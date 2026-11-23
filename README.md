# LQA Studio

面向本地化 LQA（Localization Quality Assurance）的桌面工具箱。深/浅双主题、单窗口六页，覆盖「截图 / 录音 / 录屏 / 离线转写 / 语言包判读 / 历史索引」完整闭环，产物可直接回填飞书 Buglist。界面中英日韩四语可切。

纯本地运行，音频转写用 faster-whisper（CPU int8），不上传任何数据。

## 功能

| 页 | 能力 |
| --- | --- |
| 截图 | 全屏 / 区域 / 3 秒延时，历史画廊，OCR 判读，OCR 匹配语言包 + 词级 diff，自动水印（时间戳·模块名），判读圈注 + 手动画框，飞书单张/批量插图 |
| 录音 | WASAPI loopback 端点选择，电平条，停止自动切段转写，最近录音列表（重放/重新转写），复制 / 导出 CSV |
| 录屏 | gdigrab + NVENC（自动回退 CPU），多屏抓取区域，同步抓声合流，质量档位 |
| 转写 | 粘贴 / 批量转写，实时进度 + 逐段输出，可编辑纠错 + 播放，可中途停止 |
| 语言包 | langpack.db 中英搜索，语录体检（录音→切段→转写→匹配），术语比对 + 全量扫描（导出 CSV） |
| 历史 | 产物索引搜索（可搜内容），统计面板（数量 + 占用空间），双击打开文件 |
| 设置 / 关于 | 主题、语种、目录、飞书配置；环境体检结论 + 依赖自检 + 检查更新 |

## 依赖

Python 3.10+（本机 3.13），安装：

```bash
pip install -r requirements.txt
```

外部程序（需在 PATH 中）：

- **ffmpeg** — 音频解码、录屏、合流（[gyan.dev 构建](https://www.gyan.dev/ffmpeg/builds/)）
- **tesseract** — 截图 OCR（可选，不装则 OCR 功能不可用）

首次转写会自动下载模型（走 hf-mirror）：small ≈460MB / medium ≈1.5GB / large-v3 ≈3GB。

## 运行

```bash
python lqa_studio.py
```

或打包后直接运行 exe（见下）。

## 快捷键

| 键 | 作用 |
| --- | --- |
| F1–F4 | 切换 截图 / 录音 / 录屏 / 转写 |
| F5 | 开始 / 停止录音 |
| F6 | 开始 / 停止录屏 |
| F7 | 全屏截图 |
| F10 | 切换语言包页 |
| Ctrl+Alt+S/A/T/R/V | 全局热键（窗口失焦也可用）：全屏/区域/延时截图、录音、录屏 |

## 打包 exe

```bash
python -m PyInstaller --noconfirm --windowed --name "LQA Studio" --log-level WARN \
  --collect-all ctranslate2 --collect-data faster_whisper \
  --collect-submodules faster_whisper --collect-all tokenizers \
  --hidden-import cffi --hidden-import _cffi_backend \
  --exclude-module jedi --exclude-module parso --exclude-module IPython \
  --exclude-module pandas --exclude-module matplotlib --exclude-module pygame \
  lqa_studio.py
```

产物在 `dist/LQA Studio/`，约 280MB。产物与设置落在 exe 旁。

## 目录结构

```
lqa_studio.py   主应用（Studio 类 + main）
theme.py        配色与图标（深/浅双主题）
utils.py        常量 / 设置 / 工具函数 / 自检 / 更新 / 全局热键
widgets.py      自绘控件（按钮/导航/电平条/开关/滚动条/进度条/卡片/提示）
audio.py        WASAPI loopback 录音后端
osutil.py       平台抽象层（Windows 原生 / macOS Quartz+avfoundation）
i18n.py         中英日韩四语资源与切换
index.py        产物历史索引（SQLite，含统计）
annotate.py     截图标注（自动水印 / 判读圈注 / 手动画框）
terminology.py  术语表比对（飞书 TB 拉取缓存 + 全量扫描）
build.py        一键打包脚本
tests/          pytest 单元测试
captures/
  screenshots/  截图
  videos/       录屏
  audio/        录音
```

## 开发

```bash
python -m pytest tests/ -q   # 核心纯函数单元测试
python -m py_compile lqa_studio.py  # 快速语法校验
```

自动更新：程序启动后台检查 GitHub Release（私有仓库用 gh token），关于页「检查更新」下载 zip 并生成替换脚本重启。发版：打 `v*` tag 推送即触发 GitHub Actions 自动打包 + 发 Release。

## 配置

`settings.json` 持久化：模型、语种、输出目录、分辨率/帧率/质量、语言包数据库路径、飞书 Buglist token/sheet/列、UI 语言（中英日韩）、主题（深/浅）等。设置页可改，或直接编辑文件。

飞书回填定位「工具供测试员调用」：填行号 + 点插图，不自动抢写表格行。
