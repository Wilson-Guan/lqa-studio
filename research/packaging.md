# LQA Studio 打包 exe 调研结论（存档）

调研时间：2026-11-20（子任务只读调研，未安装、未生成 exe、未改代码）

## 环境
- Python 3.13：`C:\Users\XINDONG\AppData\Local\Programs\Python\Python313`
- PyInstaller 6.14.1 已安装，可直接用（无需 pip install）
- 关键依赖：faster_whisper 1.2.1 / ctranslate2 4.9.0 / soundcard 0.4.6 / Pillow 12.0.0 / numpy 2.3.1 / av 19.0.2 / onnxruntime 1.29.0

## ffmpeg 实际位置（已验证）
`C:\Users\XINDONG\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1.1-full_build\bin\ffmpeg.exe`

（WinGet 安装，在 PATH 中。调研子任务未搜 WinGet 目录所以误报「未找到」。）

## 关键坑
1. ctranslate2 无 PyInstaller hook，DLL 在包根目录（ctranslate2.dll / cudnn64_9.dll / libiomp5md.dll / _ext.cp313-win_amd64.pyd），必须 `--collect-all ctranslate2`。
2. ~~体积炸弹：`cudnn64_9.dll`~~ **已修正（2026-11-21 实测）**：本机 wheel 的 cudnn64_9.dll 仅 0.3 MB（不是完整 cuDNN），ctranslate2 全部 DLL 合计 61 MB（其中 ctranslate2.dll 58.5 MB）。打包体积预估不是 500MB~1GB+，实际 one-dir 大约 200~400 MB。
3. faster_whisper 需 `--collect-data`（拿 `assets/silero_vad_v6.onnx`，否则 `vad_filter=True` 运行时报错）+ `--collect-submodules`。
4. soundcard 自带 hook 开箱即用；保险加 `--hidden-import cffi --hidden-import _cffi_backend`。
5. 模型文件不打进包：保持「首次联网下载」（`HF_ENDPOINT` 已设 hf-mirror）。

## 推荐命令骨架（one-dir）
```
pyinstaller --noconfirm --windowed --name "LQA Studio" \
  --collect-all ctranslate2 \
  --collect-data faster_whisper \
  --collect-submodules faster_whisper \
  --collect-all tokenizers \
  --hidden-import cffi --hidden-import _cffi_backend \
  --add-binary "C:\...\ffmpeg.exe;." \
  lqa_studio.py
```

## 建议
- 用 one-dir 而非 one-file（DLL 太重，one-file 启动慢 + 杀软误报）。
- 体积若不可接受，研究换 ctranslate2 CPU-only wheel 或裁剪 cudnn（未验）。

## 实际打包结果（2026-11-21 实测）
- 产物：`dist/LQA Studio/LQA Studio.exe`（26MB）+ `_internal/`（255MB），合计 281MB。
- 成功启动（18 秒无崩溃），`--shot-once` 截图正确落在 exe 旁 `captures/screens/`。
- 修复：`HERE` 加 `sys.frozen` 判断，frozen 时取 `sys.executable` 目录，产物/设置落在 exe 旁而非 `_internal`。
- 体积优化：`--exclude-module jedi parso IPython pandas matplotlib pygame`，省约 74MB。
- 实际命令（最终版）：
```
python -m PyInstaller --noconfirm --windowed --name "LQA Studio" --log-level WARN \
  --collect-all ctranslate2 --collect-data faster_whisper \
  --collect-submodules faster_whisper --collect-all tokenizers \
  --hidden-import cffi --hidden-import _cffi_backend \
  --exclude-module jedi --exclude-module parso --exclude-module IPython \
  --exclude-module pandas --exclude-module matplotlib --exclude-module pygame \
  lqa_studio.py
```
