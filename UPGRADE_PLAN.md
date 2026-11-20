# LQA Studio 升级蓝图（进行中）

基线 v1.0.0 已迁入本仓库（commit 488d10b）。持续自主推进，每个主题独立 commit、每步 py_compile 验证、不碰系统环境、不删用户文件（只清刚生成的中间产物）。

## 已完成
- [x] 录屏编码回退：探测 h264_nvenc，无则 libx264；启动失败自动重试（967edaa）
- [x] 合流后清理双文件：_mux 成功后删无声音原始 mp4 + 临时 wav，只留 _av.mp4
- [x] 全局热键：Ctrl+Alt+S/A/T/R/V 失焦也能触发
- [x] 转写进度显示：faster-whisper 逐段实时输出 + 自绘进度条 + 百分比
- [x] 录屏页显示编码器状态（NVENC/CPU 软编）与文件大小
- [x] 截图历史画廊：大预览 + 最近 8 张缩略图条，点击切换
- [x] 转写结果统一存同名 .txt（修复 path[:-4] 对 .m4a/.flac 截错）

## 待做（按优先级）
- [ ] 飞书 Buglist / langpack.db 打通（转写结果直接回填）
- [ ] 打包 exe（PyInstaller，已调研：ctranslate2 DLL + cudnn 体积炸弹，见 research/packaging.md）
- [ ] 1319 行单文件模块化拆分

## 产品设计备忘
- LQA 闭环：截图/录音/录屏 → 离线转写 → 回填飞书，减少手工拷贝。
- 界面原则：深色一致、空状态有引导、长任务有进度反馈。
