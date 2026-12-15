# LQA Studio

面向本地化 LQA（Localization Quality Assurance）的桌面工具箱。深/浅双主题、单窗口八页，覆盖「截图 / 录音 / 录屏 / 离线转写 / 语言包判读 / 历史索引」完整闭环，产物可直接回填飞书 Buglist。界面中英日韩四语可切，全局热键在窗口失焦时也能用。

纯本地运行，音频转写用 faster-whisper（CPU int8），不上传任何数据。

## 功能

| 页 | 能力 |
| --- | --- |
| 截图 | 全屏 / 区域 / 延时 / 连拍 / 按窗口（抓取前按标题重新取窗口位置，窗口关了会提示重选），历史画廊（缩放、右键菜单、←/→ 翻图，目录有变化时切回本页自动重扫），OCR 四档判读 + LLM 复核 + 匹配语言包（词级 diff、top-3 备选），结果双击 / Ctrl+Enter 放大，自动水印（时间戳·模块名），判读圈注 + 手动画框（可连续画、Ctrl+Z 撤销，只留一份标注图），截图差异对比，飞书单张/批量插图，导出匹配/更新建议 CSV |
| 录音 | WASAPI loopback 端点选择，电平条 + 实时波形，停止自动切段转写（灵敏度可调），定时停止，最近录音列表（重放/重新转写/Delete 删除/右键菜单，目录有变化时切回本页自动重扫），端点与定时停止记住上次选择，复制 / 导出 CSV / 导出 SRT |
| 录屏 | gdigrab + NVENC（自动回退 CPU），多屏/按窗口抓取，同步抓声合流（静音时保留无声视频，分片 MP4 写入：崩溃/断电后已录部分仍可播），质量档位（即时落盘），点击时间戳 + 高亮叠加，定时停止，磁盘不足自动收尾，「最近录像」指向成片 |
| 转写 | 粘贴 / 批量转写（已有 txt 会先问跳过还是全部重跑、失败不中断、末尾汇总），实时进度 + 逐段输出，可编辑纠错 + 点时间戳播放，可中途停止（分块秒数可调：越小响应越快），另存为 / 导出 CSV / 导出 SRT 字幕 |
| 语言包 | langpack.db 搜索（多关键词空格分隔 AND、按命中列过滤、一页 200 条可继续加载、结果双击/Ctrl+Enter 放大），术语比对 + 全量扫描（批量写台账、结果只列前 300 条），格式检查（占位符/换行/首尾空格/长度比），本地术语覆盖（可逐条管理），语录体检（录音→切段→转写→匹配），判读台账（统计 / 导出 CSV / 清空） |
| 历史 | 产物索引搜索（可搜内容），统计面板（数量 + 占用空间 + 今日），按类型/日期筛选与按时间/大小/名称排序（「已筛选」标记、一键清除），加载更多，单条移除（只删索引不动文件），Delete 删除选中文件（连同派生物），右键菜单，导出当前筛选结果（落输出目录、同名自动加序号），「只看失效」与按筛选清理（拔掉的盘/断开的共享盘不算失效），按天清理旧记录（先预览条数），清理/清空都可撤销（执行前自动整库备份，「恢复上次清理」一键换回），库文件损坏时自动备份重建 |
| 设置 / 关于 | 主题、语种、缩放（超出屏幕自动压档）、目录（改完立即生效）、飞书配置、分块秒数；设置原子写入、每次保存自动留上一版并可一键回退（读坏的原文件另存 `.bad-*` 并提示）、即时保存失败会提示、崩溃日志超 1MB 自动轮转；缺依赖/监听目录失效启动即提示；环境体检结论 + 依赖自检 + 运行自检（含关键设置、配置备份、术语表条数与缓存天数、最近失败步骤，凭证打码，结果可放大）+ 打开日志目录 + 检查更新 |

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

命令行开关：

- `--lite` —— 本次运行用 Lite 模式（不写设置、不影响下次启动）：判读面板、语言包页等 Pro 功能隐藏
- `--shot-once` —— 截一张全屏图、把路径打到 stdout 后退出（脚本/快捷键外部调用）
- `--version` —— 打印版本号后退出（不开窗口、不抢单实例锁）
- `--help`（`-h`）—— 打印上面的开关清单后退出：不开窗口、不读写设置、不抢单实例锁（和 `批量插图.py` / `语录体检.py` 的 `--help` 一样）
- `--self-check`（别名 `--print-check`）—— 无界面跑一遍环境自检并打印（缺依赖排查时直接复制发给同事）；加 `--json` 输出结构化结果（带 `schema_version`；`items[].level` 为 ok/warn/missing），缺必需组件时退出码 2，脚本可直接判断
- `--lang-search [关键词] [--col all|key|zh|en] [--idx-prefix 19551501] [--limit N] [--count] [--only-empty] [--json] [--db 语言包.sqlite]` —— 不开窗口查语言包（`--only-empty` 只列 en 还没填的条目，对应界面上的「只看缺译」；配 `--only-empty` 时关键词可省，直接列出全部缺译条目；`--json` 输出 JSON 数组 `[{idx,key,zh,en}]`，配 `--count` 时输出 `{"count": N}`）；stdout 输出 TSV 行或 `--count` 的总数，未匹配时列表为空。关键词里的 `%`、`_` 按字面匹配。无匹配、查库失败和默认库路径提示走 stderr；写成不认识的开关（如 `--colr`）直接报错、退出码 2，不会被静默忽略。
  - TSV 不带表头，按 `idx/key/zh/en` 顺序输出；字段可能带双引号和换行，请用保留换行的 TSV 解析器（如 Python 的 `csv.reader(..., dialect="excel-tab")`，打开文件时设置 `newline=""`），不要逐行按制表符拆分。
- `--prune-history <天数> [--kind shot|audio|screen|video] [--missing] [--dry-run]` —— 无界面清理旧索引（只删历史记录，不动产物文件；`--missing` 顺带清掉指向已删文件的记录）。只处理已有索引；备份、预览或删除失败时退出 1，不报清理成功。`--dry-run` 不建库、不修库、不写设置。
- `--diag [zip路径]` —— 无界面生成诊断包（自检 + 脱敏设置 + 日志尾部 + 历史摘要）；界面起不来时用它，不给路径就落在系统临时目录并打印完整路径。包里的 `selfcheck.json` 是机器可读版（每项带 ok/warn/missing），`meta.txt` 末尾有 missing/warnings 计数，另有历史库大小与上一次写入失败原因（`db_size` / `db_last_error`）、最近失败的功能步骤（`last_failures` / `last_failure`，明细在包内 `logs/failures.log`）、语言包文件名与条目数（`langpack_name` / `langpack_rows`）
- `--smoke-shot` / `--smoke-win-shot` / `--smoke-video` —— 自检用：跑一次对应动作并打印结果后退出

独立的 `语录体检.py` 遇到已有的分段 CSV、条目 CSV 或 JSON 汇总时会加序号另存，不覆盖旧报告；汇总记录本次实际生成的两个 CSV 路径。

## 快捷键

| 键 | 作用 |
| --- | --- |
| F1–F4 | 切换 截图 / 录音 / 录屏 / 转写 |
| F5 | 开始 / 停止录音 |
| F6 | 开始 / 停止录屏 |
| F7 | 全屏截图 |
| F10 | 切换语言包页 |
| Ctrl+Alt+S/A/T/R/V | 全局热键（窗口失焦也可用）：全屏/区域/延时截图、录音、录屏 |
| ← / → | 截图页切换画廊图片（焦点在输入框时不响应） |
| Ctrl+Enter | 放大当前文字结果（OCR / 语言包 / 自检，与双击等效） |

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
terminology.py  术语表比对（飞书 TB 拉取缓存 + 全量扫描 + 本地术语）
build.py        一键打包脚本（先跑 pytest，不过不产出）
build_mac.py    macOS 打包
批量插图.py      独立 CLI：按 mapping.tsv 把图片批量嵌进飞书单元格（写前自检）
语录体检.py      独立 CLI：录音 → 切段 → 转写 → 与角色语录逐条匹配
tests/          pytest 单元测试（conftest 会隔离 history.db 与术语缓存）
captures/
  screenshots/  截图
  videos/       录屏
  audio/        录音
```

## 开发

```bash
python -m pytest tests/ -q   # 单元 + GUI 冒烟 + 静态检查（约 2 分钟，189 项）
python -m py_compile lqa_studio.py  # 快速语法校验
```

测试覆盖：纯函数单测、真实 Tk 冒烟的界面对话（构造/切页/重建/主题）、
静态检查（`T.*` 属性拼写、线程里碰控件、i18n 漏译与占位符未传参）、
端到端（合成截图 → OCR → 语言包匹配）。测试不会写仓库里的 `history.db`
或术语缓存（`tests/conftest.py` 统一重定向到临时目录）。

自动更新：程序启动后台检查 GitHub Release（公开仓库匿名可查；本机有 `gh` 登录时自动带上 token 以避开限速），关于页「检查更新」下载 zip 并生成替换脚本重启，也可直接打开 Release 页手动下载。发版：打 `v*` tag 推送即触发 GitHub Actions 自动打包 + 发 Release。

## 配置

`settings.json` 持久化：模型、语种、输出目录、分辨率/帧率/质量、语言包数据库路径、飞书 Buglist token/sheet/列、UI 语言（中英日韩）、主题（深/浅）等。设置页可改，或直接编辑文件。

飞书回填定位「工具供测试员调用」：填行号 + 点插图，不自动抢写表格行。

表格 token / 页签一律从 `settings.json`（或 gitignored 的 `secrets.json`）读取，源码里不写死；
术语表拉取也可用环境变量 `LQA_TERMS_TOKEN` / `LQA_TERMS_SHEET`（页签）临时覆盖。
