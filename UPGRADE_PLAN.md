# LQA Studio 升级蓝图

基线 v1.0.0（1319 行单文件四页）→ 现 v1.8.0（七页 + 判读自动化 + 飞书回填 + 多屏/按窗口录屏 + 四语言 + 浅色主题 + 本地历史索引 + 截图标注 + 术语全量扫描，86 个 commit）。每个主题独立 commit、每步 py_compile 验证、不碰系统环境、不删用户文件（只清刚生成的中间产物）。

## 最近一轮（2026-11-23 夜，自主循环）
- 术语表全量扫描：语言包 en 列整体跑术语比对，词级重叠判定（多词/介词短语整体匹配），出全量候选 + 导出 CSV
- 单元测试：pytest 10 项（word_diff/score_quotes/segment_quotes/check_terms/scan_all_terms/human_size/apply_update 替换脚本）
- 截图标注自动化三层：底部元数据水印（开关+模块名）、判读圈注（OCR 术语比对标可疑行画红框）、手动画框（标注模式拖拽圈问题点）
- 全局异常捕获 + 崩溃日志（logs/error.log + 弹窗提示）
- 录音历史列表（最近 10 条，重放/重新转写）
- 历史页统计面板（数量 + 占用空间）
- 环境体检结论行（关于页顶部「环境就绪/缺依赖」）
- i18n 补全 ja/ko 157 个缺失 key
- 自动更新替换脚本端到端测试（隔离目录验证 bat 替换）
- README 更新 + v1.8.0 release（zip 113MB）
- CI/CD：GitHub Actions workflow 已写（push tag 自动打包发 release），但本机 gh token 缺 workflow scope 推不上去，待 `gh auth refresh -h github.com -s workflow` 授权
- 追加（后半段）：OCR 匹配导出 CSV、设置导入导出（脱敏）、录音切段灵敏度设置、README/蓝图完善、v1.8.1 release（zip 113MB，python zipfile 打包）
- 再追加（判读深化）：格式校验（占位符+换行+首尾空格）、一键判读（OCR→匹配→术语一条龙）、延时截图秒数可选、录屏定时停止、OCR 语言切换、画廊右键菜单、v1.8.2 release
- 继续：术语本地覆盖（local_terms.json，本地加术语不写飞书共享表）
- 再继续：历史清理失效+类型筛选、画廊/录音右键删除、飞书 token 密码显示、下载进度、截图连拍、语录体检语种、转写匹配语言包、录屏自定义分辨率/帧率、录音信息显示、GitHub 链接、v1.8.3/1.8.4/1.8.5/1.8.6 release
- 继续：截图预览双击放大、语言包搜索历史、恢复默认确认、术语本地管理（数量+清空）、历史复制内容、v1.8.7/1.8.8/1.8.9 release
- 继续：录屏点击时间戳+完成 toast、OCR 语言记忆、设置页检查更新、v1.8.10 release
- 继续：批量转写汇总、录音定时停止、区域截图 Shift 正方形、历史/转写导出 CSV、v1.8.11/1.8.12/1.8.13 release
- 继续：历史截图预览、电平峰值保持、录屏文件名带分辨率、v1.8.14 release
- 继续：转写剩余时间估算、截图 PNG/JPG 可选、录屏点击高亮叠加、自检最新版本检查、v1.8.15/1.8.16 release
- 继续：区域截图尺寸实时显示、批量转写跳过 txt、录音自动复制、预览滚轮缩放、录音时长、转写字数统计、v1.8.17/1.8.18/1.8.19 release
- 继续：格式校验长度异常、自定义分辨率持久化、v1.8.20 release
- Mac 三块（2026-11-24）：全局热键 pynput（注册 5/5 验证）、录音 loopback（soundcard 不支持 Mac loopback，改 BlackHole 当输入设备录，麦克风录音验证通过）、打包 build_mac.py（LQA Studio.app 142MB 生成）；Mac 环境装齐 numpy/soundcard/pynput/faster-whisper/pyinstaller；CI/CD 打通（workflow scope 授权 + build.py print 编码修复，v1.8.22 全绿自动发版）
- 全量升级（2026-11-24）：CI 加 pytest job、单测 11→16、转写导出 idx+建议 CSV、术语导出飞书格式、四档评分（0-100 致命/需修/可接受/可入库）、Mac 自动更新 update.sh、截图差异对比、说话人分离框架（pyannote，需 HF token）；B4 Mac 签名公证需 Apple 开发者账号未做
- 进化批（2026-11-25）：LLM 辅助判读（本地 ollama qwen3.5:4b，语义判读）、监听目录自动化（图片→OCR/音频→转写）、判读统计台账（judgments 表+高频问题统计）、Windows 安装器（Inno Setup，CI 自动编译 Setup.exe 挂 release）；v1.8.24 双资产（Setup.exe 76MB + zip 115MB）
- 打磨批（2026-11-25）：按钮硬编码中文补 i18n（4 处）、删死代码 META、清理未使用 import（pyflakes 清零）、高频 toast 走 i18n（22 处）、关于页功能清单更新
- 持续批（2026-11-26 凌晨）：LLM 双后端（ollama+OpenAI 兼容网关）、判读 top-3 候选、连拍间隔可调、历史日期范围筛选、自检 LLM 检测、录音实时波形、OCR 存 txt、历史双击预览、点击高亮时长可调；调度改每 10 分钟推进到早 8 点
- 继续批（2026-11-26）：飞书登录态检测、点击高亮颜色可调、判读词级 diff、历史清空全部、录音转写状态标记、语言包搜索高亮、画廊文件信息/加载更多、批量转写已完成数、录音自动打开 txt、语录体检导出 CSV、分辨率多档保存、历史按大小排序
- 自动推进批（2026-11-26 凌晨）：设置页快捷键卡片、术语扫描进度条、历史文本预览、UI 250%、术语导出 CSV、录音电平数值、历史今日计数、输出目录大小、点击高亮存设置、录音自动打开 txt、录屏自动复制路径、录音右键重新转写

## 已完成（34 个功能/界面主题 + 2 个 bug 修复）

**录屏**
- 编码自动回退（NVENC→CPU 软编，启动失败自动重试）
- 合流后清理中间文件（可配置保留）
- 编码器状态 + 文件大小 + 录制中实时大小
- 质量档位（高/中/低）
- 按屏幕选抓取区域（主屏/副屏/全部屏幕，带 gdigrab 偏移，多屏环境可录副屏）
- 按窗口录制（gdigrab title= 窗口标题）
- 磁盘空间保护：开录前不足 3GB 拒录、不足 8GB 提醒；录制中跌破 1.5GB 自动收尾保留已录部分

**截图**
- 历史画廊（8 张缩略图 + 大预览）
- 全屏 / 区域 / 延时 / 按窗口（枚举可见窗口下拉）
- OCR 判读 + OCR 文本自动匹配语言包
- 飞书单张/批量插图 + 复制路径

**录音**
- 端点选择（loopback 枚举）
- 停止自动切段转写 + 复制/导出 CSV/打开 txt

**转写**
- 实时进度 + 逐段输出 + 统一存 txt
- 导出 CSV + 批量转写（模型缓存）+ 语种快速切换
- beam/VAD 可调 + 文件大小/时长显示
- 可中途停止（单文件与批量都行，解码阶段真杀 ffmpeg）
- 结果可编辑纠错；点 `[xx.xx-xx.xx]` 用 ffplay 跳到该时间点边听边改

**历史（新页）**
- `index.py` SQLite 索引截图/录音/视频/转写产物，OCR 与转写文本一起入库
- 关键词搜索、双击/回车打开文件、打开所在目录、复制路径；失效条目直接标注

**语言包（新页）**
- langpack.db 中英搜索 + 语录体检（录音→切段→转写→匹配）

**全局**
- 全局热键 + 窗口尺寸/页面记忆 + 恢复默认设置
- 关于页功能清单 + 依赖检查 + 快捷入口
- 关闭窗口自动停止录屏/录音
- 剪贴板读写带退避重试（Excel / 微信 / 远程桌面占着剪贴板时不再直接报「复制失败」，最多 4 次 / 0.8 秒）
- 中英双语（i18n.py，设置页切换，四波铺完全部界面/日志/toast）+ ja/ko 四语言（缺词回退英文）
- 深色/浅色两套配色（T.apply + 设置页切换，改完即时重建界面生效）+ hover/press 按主题算色
- 卡片圆角 + 按钮 hover 渐变与 accent 边框 + 导航选中圆角竖条 + Win11 窗口圆角 + 标题栏版本号
- 目录语义：screenshots / audio / videos 三分
- 开源基础：README + requirements + MIT License + build.py 一键打包

**工程质量**
- 模块化：lqa_studio.py(约1640行) + theme.py + utils.py + widgets.py + audio.py
- 打包 exe：281MB，产物落 exe 旁，frozen 时 HERE 用 sys.executable
- 实测：录屏 gdigrab+nvenc、录音 loopback、OCR、语言包匹配、飞书 dry-run、exe 启动全过

**bug 修复**
- Progress 控件 self._w 覆盖 tkinter 内部路径名导致启动崩溃
- path[:-4] 对 .m4a/.flac 截错扩展名
- 界面队列泵被进度项（三元组）撑死：`kind, val = get_nowait()` 抛 ValueError 后不再 reschedule，转写一开始整个界面就再也不刷新（进度条不走、实时日志停、热键失效）
- 录音与录屏共用 `self.cap`：同时跑会互相覆盖，停错对象 / 合错音轨，视频静默丢声音
- 产物文件名只到秒：同一秒内连拍/连录互相覆盖，历史索引还会留下两条指向同一文件的记录
- 设置页内容超出窗口且不能滚：卡片被 pack 挤到 24px，「保存设置」「恢复默认」等底部控件鼠标根本点不到；同时 Card 一直被 Canvas 默认的 7cm（265px）撑着，每张卡白胖一倍

## 待做
- 分块转写的最坏停止延迟受单块解码时间限制（本机 medium 单块 20–32s 音频约 10–20s），要再短可调小 `utils.plan_windows` 的 target/min_len。
- 其余等实际使用反馈真实痛点

## 最近一次升级（2026-11-28 03:20）
- 主题：画廊刷新提速 37%（1500 张截图：0.32s → 0.20s）。每存一张截图都会刷一次画廊，原来用 `os.listdir` + 对每个文件 `os.path.getmtime`——在 Windows 上每个 `getmtime` 都要单独开一次文件句柄（杀软还会插一脚），1500 张光取时间就要 **0.19s**。改成 `os.scandir()` + `entry.stat().st_mtime`（FindFirstFile 已经把时间带回来了），同一批文件只要 **0.011s**；缩略图缓存也复用扫到的时间，不再多 stat 一遍。
- 验证：同一份 1500 张的测试目录，`_load_gallery` 0.322/0.324/0.311s → **0.204/0.197/0.196s**，排序与首项不变；新增 1 个测试（把 `os.path.getmtime` 换成会抛异常的桩，画廊照常加载 3 张——钉住「不再逐个 stat」）；**105 passed**（169.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.74。

## 上一批升级（2026-11-28 03:10）
- 主题：两个导出按钮不再往安装目录写。`_export_match_csv` / `_export_lang_update_csv` 原来直接写 `HERE/match_*.csv`、`HERE/lang_update_*.csv`——打包版装在 `Program Files` 下没有写权限，点导出只会弹一句「导出失败」，用户拿不到任何文件；同一秒点两次还会互相覆盖。现在都走「另存为」，默认文件名带时间戳、默认目录是输出根目录（`_set_out_dirs()` 顺手记下 `self.out_root`），取消保存就安静返回。
- 验证：新增 1 个测试（`asksaveasfilename` 被调用时带 `initialdir`、写出的 CSV 含表头与 idx `9001`、取消保存不报错）；导出链路其余部分沿用上轮的端到端夹具。**104 passed**（163.0s，中途两次 skip 是本机 `tk.Tk()` 偶发 TclError，`-rs` 重跑即全绿）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.73。

## 上一批升级（2026-11-28 03:00）
- 主题：给核心链路补一条端到端测试 + 修一个 i18n 漏网按钮。
  - 新增 `tests/test_end_to_end.py`：合成一张英文截图（arial 34pt）+ 只有 3 行的临时 sqlite 当语言包，走真实的 `_do_full_check()`（OCR → 匹配），断言输出里出现正确 idx 与分数。此前这条链路只有零件级单测（normalize/score/plan_windows…），没有一处验证「一张图进去、一行匹配出来」。实测 **2.7s** 出结果（本机真实语言包 56k 行时同样是这个量级），测试本身 6.3s 跑完，没 tesseract 时自动 skip。
  - 修：截图页「导出匹配 CSV」按钮写死了中文（`Button(self.ocr_bar, "导出匹配 CSV", …)`），英文/日文界面下会突然冒出中文；改用已有的 `t("btn_export_match")`。
  - 补静态检查：`test_i18n_source` 新增一例，扫 `Button(父, "中文", …)` 这种位置参数写法——原来的检查只看 `text=` 和占位符，正好漏掉这一类。用旧源码回放验证：准确命中 `L368 '导出匹配 CSV'`。
- 验证：**103 passed**（157.9s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.72。

## 上一批升级（2026-11-28 02:50）
- 主题：修「判读圈注」在后台线程碰控件。`_annotate_worker` 跑在线程里，却在结尾直接调 `self._load_gallery()` / `self._show_gal(out_path)` —— 这两个方法内部操作画廊控件，于是每次圈注都会抛 `main thread is not in main loop`：图确实存出来了，界面却不刷新、也不切到结果图，用户看到的是「圈注失败」或毫无反应。改为投递 `("gallery_reload")` / `("show_gal", path)` 交给主线程的 `_handle` 执行。
- 顺带补强静态测试：`test_thread_safety` 原来只查线程里直接调 `self.<控件>.<方法>`，看不到「调了一个内部会碰控件的方法」这一层。新增 `test_thread_targets_do_not_call_widget_touching_helpers`：先算出所有「体内直接碰控件」的方法集合，再看线程目标有没有调用它们。用旧版本源码回放验证过——它准确命中了 `_annotate_worker` 的 `L2937 self._load_gallery()` / `L2938 self._show_gal()`。
- 验证：新增 1 个 GUI 测试（线程跑完后队列里有 `gallery_reload` 与 `show_gal`、`_load_gallery` 未被直接调用、结果图已落盘）；**101 passed**（152.0s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.71。
- 备注（未改动）：`_save_annotation`（鼠标框选后保存）也在主线程做 `Image.open/save`，2K 图约 0.1–0.3s，可接受；真要挪线程得把 `_gal_cur` 等状态一起带过去，暂不动。

## 上一批升级（2026-11-28 02:40）
- 主题：界面队列里处理失败的消息不再无声消失。`_pump()` 里 `self._handle(item)` 的异常一直是 `except: pass`——泵不会死（好），但那条消息彻底没了：比如 `txt_path` 处理出错，界面上就没有「结果保存在…」，用户以为没保存。现在改为 `_log_ui_error(kind, exc)`：写 `logs/error.log` 并标注 `ui:<消息类型>`，同类最多记 20 条，第一次同时弹一条红条提示「界面处理「x」时出错，已记日志」。
- 顺带：`_crash_log_write()` 现在自己 `makedirs(logs)`——原来依赖启动时建目录，运行中目录被删（或测试环境没建过）就静默写不进去。
- 验证：往队列塞一条必然抛异常的消息 → 日志含 `ui:boom` 与 `handler broke`、后面的消息照常处理、同类第二次仍记录但不重复提示；新增 1 个测试；**99 passed**（146.4s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.70。

## 上一批升级（2026-11-28 02:30）
- 主题：转写结果不再被同名文件悄悄覆盖。设了「转写输出目录」后，落盘只按 basename：`a/audio_1.wav` 与 `b/audio_1.wav` 都会写 `输出目录/audio_1.txt`，后一个把前一个盖掉——而界面上照样说「已保存」。新增 `utils.text_out_path()`：目标已存在且内容确实不同才另存 `audio_1-1.txt`，内容相同（同一份媒体重跑）仍写原路径，不会堆一堆副本。顺带把写 txt 的 `except Exception: pass` 改成落日志 + 红条（`结果没能写入 xxx：原因`）——原来写失败时框里有结果、也提示「已保存」，磁盘上其实什么都没有。
- 验证：同名不同内容 → `audio_1-1.txt`；同名同内容 → 仍是 `audio_1.txt`；未设输出目录 → 落在媒体旁边；新增 1 个单测；**98 passed**（150.9s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.69。
- 试过但放弃的优化：`_rebuild_ui()` 现在 2.3–2.9s，其中 **1.87s 花在销毁 613 个控件**上。实测「销毁父容器」与「逐个销毁」耗时一样（本机 Tk 每个控件约 4.5ms，与是否 pack/bind 无关），所以没有便宜的改法；真要提速得让主题可热切换（不重建控件），那是另一个量级的重构。

## 上一批升级（2026-11-28 02:20）
- 主题：OCR 全局串行 + 同图去重。转写早就有全局锁，**OCR 一直没有**：`_do_ocr`（手动点 + 存完自动 OCR）和监听目录的 `_watch_ocr` 各自起线程直接调 tesseract。连拍三张就是三个 tesseract 同时啃 CPU/内存（每个几百 MB），机器变慢、单张反而更久；同一张图连点按钮也会重复识别。现在加 `_ocr_lock` 串行，并用 `_ocr_inflight` 集合去重：同一张图正在识别时再请求直接返回（提示「这张图正在识别，稍等」），结束后在 `finally` 里释放。
- 验证：桩一个每次睡 0.25s 的 tesseract，三张图并发请求 → **峰值并发 1**（串行）；同一路径连续 `_ocr_claim` 第二次为 False，`release` 后可再次领取；新增 1 个测试；**96 passed / 1 skipped**（144.8s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.68。

## 上一批升级（2026-11-28 02:10）
- 主题：点「停止录音」不再假死，且只处理一次。① `stop_audio()` 在主线程里调 `cap.stop()`，而 `AudioCapture.stop()` 会 `join` 录音线程（`timeout=15`）——设备卡住时窗口最长冻结 15 秒，Windows 直接标「未响应」，用户会再点几下。② 没有防重入：`self.cap` 停止后不为 None，连点两次会把同一段 wav 往 `_audio_pipeline` 里送两遍（转写两遍、历史两条）。现在先判 `cap.capturing`、再上 `_audio_stopping` 标志，然后把「停采 → 处理」整体挪进后台线程 `_audio_finish`；开关值仍在主线程读取（否则 `sw_xxx.get()` 会抛 `main thread is not in main loop`）。
- 验证：桩一个 `stop()` 睡 0.4s 的录音设备 → `stop_audio()` 返回耗时 **< 0.15s**（原先必然 ≥0.4s）；连点两下只跑 1 次 pipeline、设备只 stop 1 次；新增 1 个测试；**96 passed**（137.8s，中途两次 skip 是本机 `tk.Tk()` 偶发 TclError，重跑即过）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.67。

## 上一批升级（2026-11-28 02:00）
- 主题：录屏停止做成幂等 + 空文件不再谎报「已保存」。① `stop_video()` 原先没有入口守卫，双击停止按钮、或「自动停」与手停撞在一起时会进来两次：第二次没有 `video` 可停，却继续往下走——再提示一次「已保存」、再登记一次历史、再起一个合流线程（同一个 wav 被合两次）。② 编码器没起来或秒停时 mp4 只有 0 字节，代码照样 `history.add` 并提示「已保存」，用户点开才发现是个空文件。现在入口 `if not self.video: return`；停止后按大小判空（<1KB），空的不登记、不复制路径、不合流，只提示 `录屏没有内容，未登记：xxx.mp4（编码器可能没启动）`，同时仍把抓声停掉（否则 wav 会一直写）。
- 验证：同一路径连调两次 `stop_video` → 历史只登记 1 次、只弹 1 条 ok；空 mp4 → 历史为空、提示为 warn；新增 2 个测试；**95 passed**（144.4s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.66。

## 上一批升级（2026-11-28 01:50）
- 主题：批量插图（写真实飞书表格）加防重入 + 失败明细。两个真问题：① 按钮**没有防重入**，连点两次会开两个线程拿同一列从同一行往下写，图片直接错位——这是往真实表格写数据里最难擦的一种错；② 每张的失败被 `except: pass` 吞掉，结尾只说「完成 3/10」，不知道哪 7 张没上去、为什么。
- 改法：`_push_busy` 守卫（在跑时再点直接提示「上一批还在插图」）；每张失败弹一条带原因的提示（`b.png 上传失败：invalid token`），原因优先取 stderr（stdout 往往只是 `{"ok": false}` 的 JSON），并追加到 `logs/push.log`；状态行逐张显示文件名 + 成功/失败数；结尾说清失败文件名。
- 验证：两个文件、第二个失败 → 提示含 `b.png` 与原因、结尾「成功 1/2 · 失败：b.png」、日志只有失败那条且带行号 `I6`；`_push_busy` 在跑时再点被挡住且不新开线程；跑完解锁；新增 1 个测试；**93 passed**（131.5s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.65。

## 上一批升级（2026-11-28 01:40）
- 主题：批量转写不再「一个坏文件毁掉整批」。原逻辑里 `_transcribe` 返回 False 就 `break`——无论这是**用户点停止**还是**某个文件损坏/没音轨**，后面排队的文件全都不转，而且统一提示「批量转写已取消 d/total」，看着像是用户自己取消的。现在区分三种结果：`True` 完成 / `False` 出错 / `None` 取消（`None` 仍是假值，老的 `if not self._transcribe(...)` 调用不受影响）。坏文件跳过继续，日志里留 `!! x.mp4 转写失败，已跳过`，结尾报「完成 d 个，失败 f 个（文件名…）」；只有真取消才 warn。
- 顺带：批量里不再每转完一个就弹一条 toast（十个文件十条提示），改由末尾一次总结；状态行加「失败 n」。
- 验证：三个文件中间那个返回 False → 仍然跑完 3 个、最后 toast 为 err 且含文件名；中间返回 None → 只跑 2 个、toast 为 warn；新增 2 个测试；**92 passed**（126.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.64。

## 上一批升级（2026-11-28 01:30）
- 主题：关于页加「打开日志目录」。所有崩溃提示都写着「日志已存到 logs/…」，但界面里**从来没有一处能打开它**——用户要么自己去翻安装目录，要么根本不知道 logs 在哪（而且没崩过时这个目录还不存在）。现在自检卡片一排三个按钮：运行自检 / 复制报告 / 打开日志目录；点了先 `makedirs`，有 `error.log` 就在资源管理器里直接选中它，没有就打开目录并提示「还没有崩溃日志」。
- 验证：无日志时新建 `logs/` 并 `open_path`；写入 `error.log` 后改为 `reveal_in_folder(err)`（选中文件）；新增 1 个 GUI 测试；**90 passed**（130.4s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.63。
- 踩到的小坑：i18n 新文案第一次插到了 `STRINGS["zh"]` 里，而历史硬编码文案走的是 `EN_BY_ZH`，`test_i18n_source` 立刻报「缺英文译文」——这条静态测试确实拦住了。

## 上一批升级（2026-11-28 01:20）
- 主题：后台线程崩了要留证据。原先只挂了 `sys.excepthook` 和 `root.report_callback_exception`，**线程里的未捕获异常只打到 stderr**——打包成 `--windowed` 后 stderr 不存在，用户看到的现象是「转写一直转圈 / 录屏没反应 / 监听没动静」，日志里一个字都没有。现在加 `threading.excepthook`：写 `logs/error.log` 并带 `thread: <线程名>`，弹一次提示（同一线程同一类异常只弹一次，避免连炸刷屏）；`MainThread` 交给原有钩子，不重复。
- 顺带把写日志的片段抽成 `_crash_log_write(log_dir, …)`，可单测。
- 验证：`_crash_log_write` 落盘含 `thread: transcribe-worker` 与 `ValueError: boom`；装钩子后模拟 `ocr-worker` 抛两次 `RuntimeError` → 只弹 1 次、日志含线程名、`MainThread` 未混入；新增 2 个测试；**88 passed / 1 skipped**（119.0s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.62。

## 上一批升级（2026-11-28 01:10）
- 主题：设置保存失败不再静默。`save_settings()` 原来 `except: pass`——磁盘满、`settings.json` 被占用（杀软/同步盘）时，用户点了「保存设置」，界面照常显示「已保存」，实际什么都没写。现在它返回布尔值，`save_st` 在**明确失败**（`ok_saved is False`）时弹红条 + 状态栏：`设置没能写入：<路径>（磁盘满或被占用？）`，并且不再继续重建界面。
- 顺带：测试里桩 `save_settings` 一律返回 `True`（原来返回 `None`，会被新守卫当成失败而提前 return，导致主题切换用例挂掉——这正好验证了守卫是生效的）。
- 验证：路径设成目录 → `save_settings` 返回 `False`；GUI 测里桩成 `False` → 弹出 `err` 提示且含「设置」；新增 2 个测试；**87 passed**（116.5s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.61。

## 上一批升级（2026-11-28 01:00）
- 主题：自检报告带上「关键设置」。行为不对时最费时间的一环是让用户复述配置；现在「关于页 → 运行自检」的报告里多一段：模型/语种、主题/语言/缩放、录屏参数（区域、帧率、质量、抓声）、自动项（自动 OCR、存后复制、监听目录）、LLM（后端/模型/判读开关/key 打码）、密钥（飞书/HF 打码）。凭证只露前 4 位。
- 顺带修一个测试里的时序坑：`_warn_out_root` 原来在提示后把 `_out_root_error` 清空，而它的 `after(900)` 可能在建完界面第一次 `update()` 时就到期（构造慢时），导致「回落到默认目录」这个状态被抹掉、测试随机失败。现在只标记 `_out_root_warned`，错误状态保留（后面自检报告也能用）。
- 验证：报告含「关键设置」段（示例 `模型 medium / 语种 en`、`自动 OCR 开 / 监听目录 D:/watch`、`LLM ollama … key sk-1***`）；三个真实凭证串（`sk-super-secret-value`/`hf_abcdefghijkl`/`FeishuToken123456`）**均未出现在报告里**；新增 1 个单测；**84 passed / 1 skipped**（111.9s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.60。

## 上一批升级（2026-11-28 00:50）
- 主题：**修我自己引入的回归**——设置项重启后丢失。07:20 那次加 `sanitize_settings()` 时，它只按 `default_settings()` 的键重建字典，于是**任何没在 defaults 里声明的键都会被丢掉**。实测有 13 个键中招：`auto_ocr`、`watch_enabled`、`watch_dir`、`txt_out_dir`、`q_prefix`、`seg_sens`、`diarize`、`hf_token`、`llm_judge`、`llm_model`、`custom_res`、`custom_res_list`、`lang_search_history` —— 也就是说这几小时里，自动 OCR、监听目录、语料前缀、LLM 判读等在重启后都会悄悄失效。修法：把这些键补进 `default_settings()`（含列表类型）、`sanitize_settings` 支持列表并**原样保留未知键**；顺带补上被漏掉的 `llm_backend/llm_endpoint/llm_api_key` 三项——它们此前既没进 defaults 也没写回 save_st，等于设置页的 LLM 配置区是装饰品。
- 验证：写入 22 个自定义键（含未知键 `my_custom_key`）→ 读回 **零丢失**，二次保存再读仍一致；`llm_backend/seg_sens/click_hl_color` 非法值回落默认、`custom_res_list` 类型错误回落空列表；GUI 测 `save_st` 真的写入 `llm_backend=openai / endpoint / api key`；新增 3 个测试；**84 个 pytest 全绿**（103.6s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.59。
- 教训：给设置层加校验时，默认键表就是「合法键全集」——扩展校验必须同时扩展键表，否则等价于静默删配置。以后改 `default_settings()`/`sanitize_settings()` 必须成对检查（测试 `test_all_saved_settings_survive_roundtrip` 已钉住）。

## 上一批升级（2026-11-28 00:40）
- 主题：修好「存完自动复制」这个死开关，并把截图再提速。截图页那个开关原先**根本没被读取**（`sw_after` 只被创建、没有读取点，也不持久化）——关掉照样复制。现在读开关、切换即写设置（`shot_copy_after`），并把写剪贴板（约 0.13s）挪到 `after(80)`；「已复制」提示通过 `_shot_copied_path` 记住，画廊刷新后再接上（否则 150ms 后的刷新会把它抹掉）。顺带修画廊排序：同一秒连拍（`a.png` 与 `a-1.png` mtime 相同）时原先按文件名倒序把**旧的那张**排第一，现在按 `(mtime, 基名, 后缀序号)` 排，最新的在前。
- 验证：开关关 → `copy_image` 调用 0 次、标签无「已复制」；开关开 → 调用 1 次且画廊刷新后仍显示「已复制」；单张截图动作 **0.41s → 0.059s**；同秒两张时画廊首项为 `shot_…-1.png`；新增 2 个 GUI 测试；**81 个 pytest 全绿**（106.7s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.58。
- 被否掉的思路：想过把 OCR 图缩小再识别以提速（2K 全图 14.2s）。实测缩小到 0.75× 文本从 3510 字降到 1573 字、0.5× 只剩 288 字——小字号 UI 文本直接丢失，**不可接受**，维持原尺寸。

## 上一批升级（2026-11-28 00:30）
- 主题：截图动作不再等画廊重建。上一轮把缩略图缓存做好后，`_save_shot` 里剩下的 0.2s 主要花在同步 `_load_gallery()`（重建缩略图控件）；现在改成 `after(150)` 推迟，同时**先**把 `_gal_cur` 指向新图——否则「存完自动 OCR」（`after(60)`）会跑去读上一张。
- 验证：连续三张 2K 截图耗时 **0.400/0.416/0.411s → 0.214/0.164/0.178s**；`_gal_cur` 存完即指向新文件；真实 OCR 端到端——开自动 OCR 存一张带 `AUTO OCR TARGET` 的图，文本框读出该文本、OCR 目标正是新图、150ms 后画廊照常加载 12 张；新增 GUI 测试 `test_save_shot_defers_gallery_but_points_at_new_shot`；**79 个 pytest 全绿**（103.0s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.57。

## 上一批升级（2026-11-28 00:20）
- 主题：截图后的画廊刷新不再重解所有缩略图。`_load_gallery()` 每张 2K 截图都要解码一次做 72×40 缩略图，12 张≈1.6s；而 `_save_shot` 每次都同步调用它——**每截一张图就卡 1.6 秒**，连拍体验很差。现在按 `(路径, mtime)` 缓存 `PhotoImage`，只解码新出现的图。
- 验证：同进程实测——无缓存 1.61s / 1.73s，有缓存 **0.29s / 0.30s**（5–6 倍）；新增一张图后再加载仍 0.24s（只解码新图）；新增 GUI 测试 `test_gallery_thumbnails_are_cached`（两次加载复用同一批 PhotoImage、新增图后旧对象仍复用）；**78 个 pytest 全绿**（97.5s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.56。

## 上一批升级（2026-11-28 00:10）
- 主题：点击高亮的坐标换算。鼠标钩子 `run_click_recorder` 给的是**屏幕**坐标，而 `overlay_clicks` 画在**录制帧**上——按副屏或按窗口录制时两者差一个原点，标记要么画错位置、要么落到画外（等于没高亮）。现在 `start_video` 记住录制区域（区域模式 `(ox,oy,w,h)`、窗口模式用窗口矩形），新增 `utils.map_clicks_to_frame()` 在叠加前换算并丢弃区域外的点击，日志会说明跳过了几次。
- 验证：副屏 `(2560,0,2560,1440)` 下三个点击 → 只剩副屏内两次且坐标变成 `(40,100)/(140,200)`；全屏 `(0,0,5120,1440)` 保留三次（`(3000,1500)` 超出 1440 高被丢）；窗口 `(100,50,800,600)` 下 `(150,80)→(50,30)`、`(950,700)` 被丢；无区域信息时原样返回；新增 1 个单测；**77 个 pytest 全绿**（103.6s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.55。

## 上一批升级（2026-11-28 00:00）
- 主题：标注不再覆盖原图。`_save_annotation` / 判读圈注都用 `path.replace(".png", "_annotated.png")` 造输出名——截图可以存成 **jpg**（设置里有格式选项），那时替换不生效、`out_path` 等于原路径，`out.save()` 直接把用户原图写掉，不可恢复。新增 `utils.sibling_with_suffix(path, suffix)`（保留原扩展名）替换两处，并补导入。
- 验证：真机分别对 jpg/png 调 `_save_annotation` —— 原图 md5 未变、生成 `shot_x_annotated.jpg|png`、toast「已标注」；修复前 jpg 会写回自身（`replace` 结果等于原路径已实测）。新增 2 个单测（派生名保留扩展名、highlight_boxes 不改尺寸且真的画上颜色）；**76 个 pytest 全绿**（95.8s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.54。

## 上一批升级（2026-11-27 23:50）
- 主题：修「判读圈注」其实什么都没圈。`annotate.ocr_lines` 只取 `level==4` 且 `text` 非空的行，但本机 tesseract（5.4.0）**level=4 的 `text` 全是空的，文字挂在 level=5（词）上** —— 实测一张 2K 截图 1511 行 TSV、215 个 line 行全部空文本 → 函数返回 0 行，圈注、可疑行统计于是永远为 0。现在按 `block/par/line` 把 level=5 的词拼回行（行框优先用 level=4 坐标，缺行时用词的包围盒合成），并改用 `run_hidden` 避免打包版闪黑框。
- 验证：同一张截图——修复前 **0 行**，修复后 **170 行**（示例 `Museum of Finance`/`Gold` 正确还原）；`annotate_suspicious` 从「0 可疑」变成真实输出（该截图是浏览器桌面，报出 4 行，属预期噪声）；OCR 耗时 12.7s（全屏 2K，符合预期）；新增 `tests/test_annotate.py` 4 个用例（拼行、无行行时合成、脏数据不崩、空输出）；**74 个 pytest 全绿**（101.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.53。

## 上一批升级（2026-11-27 23:40）
- 主题：打包前先跑单测。`build.py` / `build_mac.py` 原来一上来就 `rmtree(build/dist)` 然后直接 PyInstaller —— 单测挂了照样能打出 exe 发出去。现在 `main()` 先跑 `python -m pytest -q`，不通过就打印「测试未通过，已中止打包（确认无误可加 --skip-tests）」并返回 1，**连 build/dist 都不动**；确实要跳过时用 `--skip-tests`。
- 验证：桩测三条路径——测试失败 → 返回 1、`rmtree` 调用为 0、只跑过 pytest；`--skip-tests` → 不跑 pytest、第一条命令就是 PyInstaller；测试通过 → pytest 后接 PyInstaller。新增 `tests/test_build.py`（3 个）；**70 个 pytest 全绿**（92.6s）；深浅两套冒烟 `SMOKE_OK`；现有 `dist/LQA Studio` 与 spec 文件未被改动；版本 1.8.52。

## 上一批升级（2026-11-27 23:30）
- 主题：术语比对降噪（原来一半命中是假阳性）。三处：① 判定条件从「共享 ≥2 词」改成「共享 ≥2 词 + 短语不比术语长 2 词以上 + 术语至少一半词在场」——原来 `Royal Families and United Mining Industry` 会被配成术语 `United Mining Industry`（两个不同实体，正常行文）；② `TERM_RE` 不再用 and/or 连接大写词，`Royal Families and UMI` 现在正确拆成 `Royal Families`（一致）+ `UMI`；③ 单词语分支从子串匹配改成按词边界（`damage` 不再命中 `critical damage`），并把 though/yet/but/so/well/um 等句首虚词加进停用词。
- 验证：真机语言包 2000 行子集——可疑条目 **62 → 53**，假阳性样例消失（`Royal Families and UMI` 现为「一致」），剩余命中均为可人工复核的合理候选（如 `Her Majesty's` 对比标准译法 `Her Majesty's Protégé`）；`scan_all_terms` 耗时 0.5s/2000 行（全量 57k 约 15s）；新增 2 个单测（and/or 不粘连、overlap 判定）；**67 个 pytest 全绿**（93.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.51。
- 过程记录：中途用脚本改这段时误把函数插到了文件开头（出现两份定义、编码声明被挤到第二行），已清理并把 `# -*- coding: utf-8 -*-` 复位；教训是这类结构性改动要用精确文本替换，别用 `index()` 切片。

## 上一批升级（2026-11-27 23:20）
- 主题：占位符检查补上真实写法（漏报会放过真问题）。`extract_placeholders` 原来只认 `%s/%d/%f/%c`、`{数字}`、标签、`@名字`、换行。游戏文本里常见的 **`%1$s`（位置参数）、`{name}`/`{playerName}`（具名）、`{0:F1}`（带格式）** 全都识别不到——`check_placeholders` 于是把这些占位符的丢失当成"没问题"，属于 QA 检查的假阴性。现在按「C 风格（含位置/标志/宽度/精度）+ 花括号（含具名与格式说明，内部空白归一）」两套正则识别，`%%` 与裸 `%`（如 15%）仍不算占位符。
- 验证：`%1$s`、`%-5.2f`、`%02d`、`{0}`、`{name}`、`{0:F1}`、`{ name }` 均能识别且 `{ name }` 归一为 `{name}`；`伤害提升 15%`、`%%`、空串返回空集；`check_placeholders("你好{playerName}，造成 %1$s 点", "Deals %1$s damage")` → **zh 独有 `{playerName}`**（修复前是空，等于放过）；新增 2 个单测；**65 个 pytest 全绿**（97.4s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.50。

## 上一批升级（2026-11-27 23:10）
- 主题：转写结果「看得见、点得开」。转写页原来只有「打开 txt」，结果落在哪（尤其设置了独立输出目录时）只能从日志里翻那一行「已存 xxx.txt」。现在结果卡片里直接显示「结果保存在：<路径>」，并新增「打开所在目录」按钮（在资源管理器里定位该 txt；文件被删了就退回打开所在目录；没有结果时提示）。
- 验证：无结果 → 提示「还没有转写结果 txt」；有结果 → `reveal_in_folder` 收到该 txt 路径；`txt_path` 消息到达后标签显示「结果保存在：…」；文件被删 → 退回 `open_path(目录)`；新增 GUI 测试 `test_open_txt_dir_actions`；**63 个 pytest 全绿**（88.5s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.49。
- 测试教训：队列消息要等 80ms 的泵转一圈，`root.update()` 一次不够（第一版测试因此误判失败）。

## 上一批升级（2026-11-27 23:00）
- 主题：子进程不再闪黑框。打包版是 `--windowed`（无控制台），而代码里所有 ffmpeg / tesseract / lark-cli 调用都没带 `CREATE_NO_WINDOW` —— 在 exe 里每截一次图（OCR）、每解码一次、每合流一次，都会**闪过一个黑色控制台窗口**。新增 `osutil.run_hidden()` / `popen_hidden()`（Windows 注入 `CREATE_NO_WINDOW`，其它平台原样），`utils.py` 全部子进程调用与 `lqa_studio.py` 的 OCR、录屏 gdigrab、合流、编码器探测、ffplay、飞书 lark-cli 都改走它们；更新脚本那两处 `cmd /c update.bat` 故意保留可见。
- 验证：`NO_WINDOW = 134217728`，桩测确认 `creationflags` 被注入且不覆盖调用方自带值；真实回归——`tool_version('ffmpeg -version')` 正常返回、1 秒音频解码仍得 16000 采样；新增 2 个单测；**62 个 pytest 全绿**（89.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.48。

## 上一批升级（2026-11-27 22:40）
- 主题：录音列表右键补齐「打开目录 / 复制路径」。原来只有「打开文件 / 重新转写 / 删除」，而历史页早就有定位与复制路径——回填 bug 单时要拿录音路径得先去资源管理器翻。现在菜单项抽成 `_audio_menu_items(path)`（便于测试），四项对齐历史页。
- 验证：菜单标签实测为「打开文件 / 打开目录 / 复制路径 / 重新转写 / ─ / 删除」，前三项触发后分别调用 `open_path`、`reveal_in_folder`、`copy_text` 且传的就是该录音路径；新增 GUI 测试 `test_audio_context_menu_items`；**60 个 pytest 全绿**（86.0s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.47。
- 测试注意：不能顺手点「删除」——会弹确认框把自动化挂住。

## 上一批升级（2026-11-27 22:30）
- 主题：解码与合流加超时。① `utils.decode_16k` 的两条路径（`subprocess.run` 与可取消的 `Popen`）都没超时——损坏或异常大的媒体会让 ffmpeg 一直挂着，而它运行在**全局转写锁**里，等于整个转写功能卡死。现在统一 `DECODE_TIMEOUT = 600s`，超时返回空数组由上层按"解码失败"处理。② `_mux` 的 ffmpeg 合流也没超时，卡住就永远是「合流中…」；加 900s 超时，超时提示「合流超时（15 分钟），已保留原始视频与音频」。
- 验证：正常解码 1s 音频得 16000 采样；桩成 `TimeoutExpired` 时 0.00s 返回空数组、不抛异常；桩测合流超时 → toast「合流超时」且视频文件保留；新增 2 个单测（超时返回空、正常解码）；**59 个 pytest 全绿**（90.5s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.46。

## 上一批升级（2026-11-27 22:20）
- 主题：点击高亮支持长录像。`overlay_clicks` 把每个点击拼成一条 `-vf`，全部塞进单条 ffmpeg 命令。实测 **600 次点击**时滤镜串约 48KB，超过 Windows 命令行 32767 字符上限，整条命令失败 → 函数静默返回原视频（功能白跑，还没有任何提示）。现在按 12KB 字符预算分批，多次 pass 串联，中间产物用 `_ovl_*` 临时文件并在 finally 里清理。
- 验证：真机 ffmpeg 实测 3 / 300 / **600** 次点击分别产出 11698 / 20140 / 25085 字节（源视频 11509），600 次修复前是**失败返回原视频**，修复后 6.3s 完成；临时文件无残留；新增两个单测（无点击返回原路径、400 次点击分批且单批 < 20000 字符、中间产物清理）；**57 个 pytest 全绿**（88.0s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.45。

## 上一批升级（2026-11-27 22:10）
- 主题：录屏时端点静音不再报「合流失败」。开着「同时抓声音」但端点没声音时，`AudioCapture` 采到 0 帧、wav 只有文件头，`_mux` 硬跑 ffmpeg 必然失败，用户看到的是「合流失败」这种让人以为录屏坏了的提示。现在 `_mux` 先看 `cap.frames == 0`：直接写日志「录屏期间没有采集到声音（端点静音），已保留无声视频」、提示「录屏已保存（无声）」、删掉空 wav、保留视频并保持 `video_path` 指向它。
- 验证：桩掉 ffmpeg，`frames=0` → **没有调用 ffmpeg**、空 wav 被删、视频保留、`video_path` 正确、提示文案正确；`frames=48000` → 仍正常走合流；新增 GUI 测试 `test_mux_skipped_when_no_audio`；**55 个 pytest 全绿**（91.9s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.44。

## 上一批升级（2026-11-27 22:00）
- 主题：截图报告带上「窗口」。新增 `osutil.foreground_window_title()`（Windows 走 `GetForegroundWindow` + `GetWindowText`，Mac 用 osascript 取前台应用名）；`_save_shot` 存盘时记下当时的前台窗口，`_copy_shot_report` 多输出一行「窗口：xxx」。写 bug 单时不用再自己回忆"在哪一屏/哪个窗口出的问题"。
- 验证：本机 `foreground_window_title()` 返回 `JianyingPro`（真实前台窗口）；桩掉窗口标题与剪贴板后，存一张图 → `_last_shot_win` 为 `Silver City - Battle`，复制的报告里含「窗口：Silver City - Battle」；新增 GUI 测试 `test_bug_report_includes_window_title`；**54 个 pytest 全绿**（80.2s）；深浅两套冒烟 `SMOKE_OK`；zh/en 键集合一致；版本 1.8.43。

## 上一批升级（2026-11-27 21:50）
- 主题：语录体检复用模型并纳入转写锁。`_quotes_worker` 原先自己 `WhisperModel(...)` 新建一份模型：medium 约 1.5GB，与转写同时跑就是两份（8G 机器的现实风险），还要多等一次加载。现在抽出 `_get_model(name)` 统一缓存/复用（转写与体检共用），体检整段跑在 `_trans_lock` 里。
- 验证：`_get_model()` 同名字返回同一实例（构造计数 1）、换名字才新建；桩测 `_quotes_worker` —— `quotes_done` 正常产出、模型构造计数仍为 1（复用缓存）、`transcribe` 期间锁处于持有状态、结束后锁已释放；新增 GUI 测试 `test_quotes_check_reuses_model_and_lock`；**53 个 pytest 全绿**（79.1s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.42。

## 上一批升级（2026-11-27 21:40）
- 主题：转写全局串行化。转写页、批量转写、监听目录、录音流水线共用同一个 `WhisperModel`，而它不保证线程安全——上一轮只把监听目录内部串起来了，跨入口仍可能并发（例如手动转写时又拖文件进监听目录）。现在 `_transcribe` 全程持 `self._trans_lock`，`finally` 释放。
- 验证：三个线程同时调 `_transcribe`（桩掉解码与模型）→ 峰值并发 **1**、全部完成、锁已释放；**真实转写**（SAPI 合成语音 + medium 模型）仍正常：ok=True、1 段、30.8s、锁释放；新增 GUI 测试 `test_transcription_is_serialised`；**52 个 pytest 全绿**（77.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.41。

## 上一批升级（2026-11-27 21:30）
- 主题：监听目录的两个坑。① **并发转写**：多文件同时落进监听目录时，`_on_watch_file` 给每个文件起一个线程直接调 `_transcribe`，多个线程抢同一个 `WhisperModel`（它不保证线程安全）。现在改成队列 + 单工作线程串行处理。② **开关不即时生效**：`watch_enabled` / `watch_dir` 改完要重启才起作用，`pick_watch` 换目录也不生效；现在 `_apply_watch_setting()` 按设置即时启停（换目录会先停旧的再起新的），`save_st` 与选目录都调用它。
- 验证：桩掉 `_transcribe` 同时投 3 个文件 → 峰值并发 **1**、3 个全部处理完；开关打开 → 监听线程启动，关掉 → stop event 置位且句柄清空；新增 GUI 测试 `test_watch_serialises_transcription_and_toggles`；**51 个 pytest 全绿**（76.2s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.40。

## 上一批升级（2026-11-27 21:20）
- 主题：录音健壮性两处——COM 初始化 + 空录提醒。① `AudioCapture.run()` 里现在先 `pythoncom.CoInitialize()`：之前在本线程偶发 `录音中断：Error 0x800401f0 (CO_E_NOTINITIALIZED)`，录出来的 wav 只有 44 字节（只剩头）。② `AudioCapture` 记录已采帧数 `frames`，开录 3 秒后仍为 0 就提示「还没采集到音频：确认游戏/播放器正在出声，或换一个端点」，状态栏「已开始，但还没收到声音」——WASAPI loopback 在端点没声音时会一直阻塞，否则用户只会看到「录音中」却在存空文件。
- 验证：直接调用 `AudioCapture` 连跑 3 次（每次 1.2s）均拿到 52800/57600 帧、无 error；桩掉 `cap.frames=0` 触发提示、`frames=48000` 不再提示、`cap=None` 不崩（新增 GUI 测试 `test_audio_flow_hint_when_no_frames`）；**50 个 pytest 全绿**（67.2s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.39。

## 上一批升级（2026-11-27 21:10）
- 主题：界面静态文案英文化收口。上一轮收的是 toast/状态栏，这轮把 **Label / Button / 输入框占位符**里的 25 处硬编码中文也改成 `tr(...)`，补 22 条译文（窗口选择提示、粘贴路径说明、录音「待机/处理中…」、设置页各项说明、历史统计里的「今日 %d」等）。
- 验证：英文模式下逐页遍历所有 Label——截图/录音/录屏页 **0 处中文**；设置页仅剩语言名列表（`中文 / English / 日本語 / 한국어`，本就该保留）；全应用非语言名的中文标签 **从 25 处降到 0**；`tests/test_i18n_source.py` 增加「Label/占位符不许裸中文」一项；**49 个 pytest 全绿**（61.4s）；深浅两套冒烟 `SMOKE_OK`；版本 1.8.38。

## 上一批升级（2026-11-27 21:00）
- 主题：提示文案英文化收口。界面里还有 55 条 toast / 状态栏文案是**直接写死中文**（术语比对、判读统计、录音列表、语言包导出等较新功能），切英文后照样露中文。新增 `i18n.tr("中文原文")`：以中文原文为 key 查 `EN_BY_ZH`（中文界面原样返回，日韩回退英文），把 61 处调用全部改成 `tr(...)`，补 55 条英文译文。
- 新增 `tests/test_i18n_source.py`：① `toast.show(`/`status(` 实参里不许再出现裸中文字面量；② 代码里每个 `tr("…")` 源串都必须在 `EN_BY_ZH` 里有译文；③ 译文里不能夹中文；④ `tr()` 在 zh/en/ja 下的行为。
- 验证：英文界面实测——没有 txt 时提示 `No transcript txt yet`、状态栏 `Stopped`、未填行号提示 `Enter a Buglist row number first`；**48 个 pytest 全绿**（63.6s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.37。
- 遗留：Label/占位符里仍有约 30 处硬编码中文（不是 toast/状态栏），下轮可继续收。

## 上一批升级（2026-11-27 20:50）
- 主题：「恢复默认」真的把界面恢复默认。`reset_settings()` 原来只手写回填 12 项控件，主题/界面语言/缩放/飞书 token·sheet·列/自动 OCR/切段灵敏度/说话人分离/LLM 判读/监听目录等**全都留在旧值**，与刚写回的 settings.json 对不上（下次启动又是另一副样子）。现在重置后直接 `_rebuild_ui()`，一切以 `default_settings()` 重建。顺带补两个 GUI 测试：`test_settings_roundtrip`（改 14 项保存→用保存值重启→控件逐项对上，防字段名写错静默丢配置）与 `test_reset_settings_resets_every_control`。
- 验证：改主题 light / 界面语言 en / 缩放 150% / 自动 OCR 开 / 填 feishu token 后点「恢复默认」→ 控件与 `app.st` 都回到 dark / zh / auto / False / 空，写回的 dict 也是默认值；**44 个 pytest 全绿**（64.3s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.36。

## 上一批升级（2026-11-27 20:40）
- 主题：历史索引加固 + 补单测。`index.add()` 原来纯 INSERT，同一个文件被登记两次就出现**两条同名历史记录**（旧的那条文本还是过期的）——实测 `add()` 两次得到 2 行；现在先按路径删旧行再插入，一个文件只留一条。另新增 `tests/test_index.py`（9 个用例）钉住数据层行为：按名称/文本搜索、类型过滤、LIMIT 与总数、日期区间（含「结束日算整天、当天中午的记录不能漏」）、按大小排序、stats/today_count、delete_by_path/delete_missing、judgment_stats 排序、坏库文件返回空结果不抛异常。
- 验证：同一路径 add 两次 → 1 条记录且文本为最新；**42 个 pytest 全绿**（39.5s）；真实 `history.db`（33 条）无重复路径，未被改动；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.35。

## 上一批升级（2026-11-27 20:30）
- 主题：输出目录不可用时回落到默认目录。实测把 `out_root` 指成一个**已存在的文件**或**不存在的盘符**（U 盘拔了、网络盘掉线、手改设置），`_dirs()` 里 `os.makedirs` 直接抛 `FileNotFoundError`，**程序启动即崩**、双击没反应。现在 `_dirs()` 包一层：建目录失败就记下原因、把 `out_root` 换回 `workspace/captures` 并写回设置，`after(900)` 弹出「输出目录不可用（原因），已改用 …」；两个启动提示函数加了窗口存活判断，避免关窗瞬间的 after 回调报错。
- 验证：路径是文件 / 盘符不存在 两种情形都能正常启动，`out_shot` 落到 `workspace/captures/screenshots`，toast 文案正确，settings.json 被改成可用路径；新增 GUI 测试 `test_unusable_out_root_falls_back` 固定该行为；33 个 pytest 全绿（40.2s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.34。

## 上一批升级（2026-11-27 20:20）
- 主题：设置文件被改坏也不崩。`load_settings()` 原来直接 `s.update(json.load(...))`，settings.json 是人可编辑的（关于页就有「打开设置文件」入口），一旦写成 `"out_root": 42`、`"fps": "abc"`，启动直接 `TypeError: expected str, bytes or os.PathLike object, not int` 崩掉。现在新增 `sanitize_settings()`：逐字段做类型/取值校验（布尔接受 true/1/yes；整数带上下限，如 fps 1–120、beam 1–20、窗口 600–8000；主题/语种/画质/缩放/截图格式限定枚举），坏值回落默认并记入 `LAST_REPAIRS`；`load_settings()` 顺手把纠正后的值写回文件（自愈，不每次启动都纠），首帧后 toast 提示「设置里有 N 项不合法，已重置为默认：…」。
- 验证：`{"out_root": 42, "fps": "abc", "theme": "rainbow", "win_w": "wide"}` → 界面正常启动、`out_root` 变回字符串、fps 30、theme dark、窗口 1000×680、文件被写回合法值、toast 提示 5 项；**默认值与合法自定义值（fps 60 / 窗口 1400×900 / light）零修正**；新增 3 个单测（坏值修复、合法值不动、自愈写回）；32 个 pytest 全绿；深浅两套冒烟 `SMOKE_OK`；版本 1.8.33。
- 修正过程：第一版把窗口下限写成 700，导致默认 680 被"纠正"，实测发现后改为 600。

## 上一批升级（2026-11-27 20:10）
- 主题：清掉后台线程里的 Tk 调用（和上一轮 OCR 是同一类病）。用 AST 扫所有 `Thread(target=self.xxx)` 目标函数，发现两处残留：`_audio_pipeline` 在线程里读 `sw_auto_copy.get()` / `sw_auto_open.get()`（录音收尾的自动复制/自动打开因此静默失效），`_update_worker` 在线程里直接 `self.root.destroy()`（自动更新应用后会抛 Tcl 错）。修法：开关值在 `stop_audio`（主线程）读出后传参；更新收尾改为投递 `("quit_app", None)`，由 `_handle` 在主线程销毁窗口。
- 新增 `tests/test_thread_safety.py`：AST 静态断言「线程目标函数体内不得出现 Tk 控件方法调用」（`self.st` / `self.q` 等安全接收者除外），扫出问题直接失败并给出文件行号。
- 验证：`_audio_pipeline(p, True, False)` → 队列里出现 `auto_copy_a` 而**没有** `auto_open_txt`（说明传参生效）；自动更新走完 → 队列出现 `quit_app`（不再在线程里 destroy）；重扫全仓「剩余可疑线程内 Tk 调用：无」；29 个 pytest 全绿（32.9s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.32。

## 上一批升级（2026-11-27 20:00）
- 主题：修「OCR 必失败」+ 新增「存完自动 OCR」开关。`_ocr_worker` 在后台线程里读 `cb_ocr_lang.get()`（Tk 控件），从非主线程调用必抛 `RuntimeError: main thread is not in main loop`，于是每次 OCR 都直接失败、文本区只显示这句英文报错。现在语言在主线程读好再传进线程。顺带在截图页加「存完自动 OCR」开关（持久化到 `auto_ocr`，切换即保存），截完图自动跑一次 OCR 并写同名 txt。
- 验证：桩掉 `_do_ocr` 可见开关关时 0 次调用、开时 1 次；真实 OCR 端到端——存一张带 “HELLO LQA 123” 的白底图，自动 OCR 后文本框读出 `HELLO LQA 123` 并生成同名 `.txt`；另在后台线程读控件复现出 `RuntimeError: main thread is not in main loop`，证明修复前该路径 100% 失败；28 个 pytest 全绿；深浅两套冒烟 `SMOKE_OK`；版本 1.8.31。

## 上一批升级（2026-11-27 19:50）
- 主题：切主题/语言/缩放不再被画廊与标题栏拖住。`_rebuild_ui()` 末尾原先是同步 `_load_gallery()`（要解码 2K 截图做缩略图，约 1.5s）和 `dark_titlebar()`（内部 `update_idletasks` 触发一次全量布局，约 0.95s），profile 显示重建共 5.1s。现在两件事都改到新界面出来后再做（`after(300)` / `after(60)`），`_load_gallery` 增加存活判断，界面已销毁时不报错。
- 验证：同机实测 `_rebuild_ui()` 5.08s → **3.03s / 2.49s**（连续两次），推迟 2 秒后画廊仍正常加载、标题栏仍按主题设置；28 个 pytest 全绿（36.7s）；深浅两套 `main()` 冒烟 `SMOKE_OK`；版本 1.8.30。
- 遗留：重建本身仍要销毁并重建约 600 个控件（destroy 1.7s + 新建 1.7s），要再快只能改成「只改颜色不重建」，属更大的改造。

## 上一批升级（2026-11-27 19:40）
- 主题：启动不再卡在关于页体检。关于页原先在 `_build()` 里同步跑 `quick_check()`（ffmpeg/tesseract 子进程，本机 ffmpeg -version 就要 3.5s）再 `_deps()`（还会 import faster-whisper 1.3s），**启动路径被拖到 20s**。现在：页面先放「环境体检中…」占位，`root.after(120)` 起后台线程算结果，算完经队列回填标签与依赖清单（结果缓存进 `_about_env`，主题重建时直接复用）；`utils.tool_version()` 缓存 `-version` 输出、`utils.module_present()` 用 `find_spec` 查装没装（不 import）；画廊缩略图（8 张 2K 截图约 1.8s 解码）推迟到 900ms 后再加载；`_pump` 在窗口销毁后不再排下一轮（消除测试里的 TclError 噪声）。
- 验证：同机实测 `Studio()` 构造 20.0s → **1.1s**，窗口在 **2.2s** 内可见；后台 6.2s 填好「环境就绪」+ 6 行依赖清单；`quick_check()` 首次 2.84s、第二次 0.003s（缓存生效）；新增 `tests/test_gui_smoke.py`（构造→逐页切换→重建→主题切换→后台回填）与 `tool_version` 缓存 / `module_present` 单测，**28 个 pytest 全绿**（耗时 61s → 39s）；zh/en 键集合一致；版本 1.8.29。

## 上一批升级（2026-11-27 19:30）
- 主题：修「启动即崩」 + 主题属性静态检查。录音页与截图页新写的控件用了 `fg=T.fg`，而主题里只有 `text`，导致 `Studio.__init__` 直接抛 AttributeError —— **程序根本起不来**；此前 pytest 全绿是因为没有测试构造界面。修复把两处改成 `T.text`，并新增 `tests/test_theme_attrs.py`：正则扫全仓 `T.xxx` 用法，断言每个属性都在 `theme.T` 上真实存在，另测两套配色的键集合一致。这个守卫以后能挡住同类拼写错误。
- 同批（被并发 run 一并提交进 3ea2a91）：录音列表右键「删除」加确认框（写明会连带删除同名转写 txt / 切段 wav，不可恢复），确认后按清单逐个删并同步删索引记录；文件不存在时不弹框、只提示。
- 验证：故意写入 `fg=T.fg` 的临时文件 → 新测试立即失败并指出 `_tmp_regress.py:2`；删除流程实测——取消时三个文件全在、对话框文案正确；确认后 wav/txt/seg 一起消失、同目录兄弟文件保留、toast「已删除 3 个文件（含转写/切段）」；只有 wav 时提示 0 个派生文件；文件已不存在时不弹框、提示「删除失败：文件已不存在」；20 个 pytest 全绿；深浅两套 `main()` 冒烟 `SMOKE_OK`。版本 1.8.28。

## 上一批升级（2026-11-23 08:00）
- 主题：更新检查分辨「查不到」和「已是最新」。`utils.check_update()` 改为返回字典 `{ok, latest, url, newer, error}`：`ok=False` 表示网络不通/仓库 404/没有 release，界面报「检查更新失败：<原因>（检查设置里 update_repo 是否指向真实仓库）」；`ok=True 且 newer=False` 才是「已是最新版本」。原来两者都收敛成 `None`，404 会被当成「已是最新」，等于骗人。仓库同时支持 `update_repo` 配置。
- 验证：真实调用本机返回 `ok=True, latest=v1.7.0, newer=False`（仓库已存在，release 停在 v1.7.0，本地代码 1.7.18 更新）；桩测三条路径——查不到 → 失败原因+状态「检查更新失败」；已最新 → 「已是最新版本」；有新版本但下载失败 → 「下载失败：网络超时」。zh/en 键集合一致。

## 收尾（2026-11-23 周一 08:00，调度窗口结束）
- 现状：v1.7.18，模块 12 个（lqa_studio / osutil / utils / i18n / theme / widgets / audio / index / terminology / build + 两个独立小工具），自动化调度期间共 66 个 commit。
- 全局自检（`关于页 → 运行自检`）在本机全绿：ffmpeg 8.1.1 + h264_nvenc/libx264、tesseract 5.4.0 + eng/chi_sim、模型 small/medium/large-v3 已下载、输出可写、磁盘 120GB、语言包 57559 条、飞书配置与 lark-cli 就绪；`--smoke-video` 录 4.8s 出文件、深/浅主题 `main()` 冒烟均正常。
- 已知问题（按优先级）：
  1. 转写停止的最坏延迟仍受单块解码时长限制（本机 medium 单块 20–32s 音频约 10–20s），要更短可调小 `utils.plan_windows()` 的 target/min_len。
  2. GitHub release 只到 v1.7.0，而代码已 1.7.18 —— 更新通道能用但推不出新版本，需要按节奏发布 release。
  3. Mac 分支（截图/录屏/窗口枚举/剪贴板）代码已写但只在 Windows 上验过，需要在真机复核。
  4. 自动化期间出现过同一调度双实例并发，导致多次「我的改动被另一 commit 一并提交」；已写入 `.cindy/memory/feedback_concurrent-writes.md`，若再出现需在调度侧确认是否重复实例。

## 上一批升级（2026-11-23 06:00）
- 主题：历史页显示真实匹配数。`index.count_matches(query)` 单独数总数，`_do_history_search` 用 `search(q, 200)` 并区分「全都在」与「被截断」：全在时显示「N 条匹配」，超过 200 时显示「共 250 条匹配，只显示最近 200 条」。原来标签写的是「%d 条匹配（最多显示 200）」而 SQL 实际 `LIMIT 100`，两边对不上——看着像只有 100 条结果其实是被截断。
- 顺手：`.gitignore` 补 `terminology_cache.json`（术语比对的运行时缓存，一直以未跟踪文件的形式挂在 `git status` 里）。
- 验证：临时库灌 250 条（249 条命中 `shot`）——列表 200 行、标签「共 249 条匹配，只显示最近 200 条」；查 `ui text 1` 命中 111 条全部显示、标签「111 条匹配」；查不存在的词 → 0 行、标签「0 条匹配」；zh/en 键集合一致。

## 上一批升级（2026-11-23 04:00）
- 主题：录音端点可刷新。录音页端点下拉旁加「刷新」按钮，插拔耳机后不用重启程序重新枚举输出端点；重新扫描时**按名字保留用户已选的端点**，选中的设备被拔掉则回落到「自动（默认端点）」；枚举失败只留「自动」不报错。原来端点只在启动时扫一次，中途插耳机就选不到。
- 验证：桩掉 `soundcard.all_speakers` —— 新增一个设备后刷新，下拉从 2 项变 3 项、状态栏显示「重新扫描输出设备…」；选中「耳机 (USB Audio)」再刷新，选择仍在；把该设备移除后刷新，回落到「自动（默认端点）」；枚举抛异常时下拉只剩「自动」且不崩；界面确认录音页确实有「刷新」按钮；zh/en 键集合一致。

## 上一批升级（2026-11-23 02:00）
- 主题：截图一键整理成 bug 报告。截图页新增「复制报告」：把当前截图的**完整路径、时间、尺寸、OCR 文本**拼成一段 Markdown（OCR 放在代码块里），直接贴进飞书 bug 单就是规范格式；未做过 OCR 时注明「（尚未做 OCR）」。原来测试员要手工复制路径、再贴 OCR 结果，格式还各人各样。
- 验证：未选截图 → toast「先点一张截图」；选中一张带 OCR 的图 → 剪贴板得到「截图：<路径> / 时间：2026-11-23 02:00:38 / 尺寸：2026x1080 / OCR 文本：```…```」共 151 字，toast「已复制 151 字」；OCR 框还是占位符时输出「（尚未做 OCR）」；英文界面下四条标签为 `Screenshot/Time/Size/OCR text`。

## 上一批升级（2026-11-23 00:00）
- 主题：批量插图先确认范围。`_batch_push_feishu` 现在会先用确认框说明「将把 N 张截图插入 I 列第 12–14 行（表格 dRvwfm），确认写入？」，取消就什么都不做；同时校验列号必须是字母（写错成 `1` 直接拒），并把目标范围写进状态栏。原来点一下就往真实表格里连写多张，起止行填错只能手工擦。
- 验证：桩掉 `messagebox.askyesno` —— 取消时对话框问 1 次、worker 未启动、toast「已取消」，对话框文案含正确范围；确认时 worker 收到 `start=12` 与「最旧→最新」顺序、状态栏显示 `I 列第 12–14 行…`；列号 `1` → 不问不写、toast「列号不对」；画廊为空 → 不问不写。zh/en 键集合一致。

## 上一批升级（2026-11-22 22:00）
- 主题：录音失败/中断要有交代。`AudioCapture` 增加 `on_error` 与 `start()` 的失败返回：设备找不到或被独占时 `start()` 返回 `None`、`error` 里带原因（不再把异常抛进 tkinter 回调）；录制中途出错（拔耳机、端点被独占）时先把已采集的音频写成 wav，再回调通知界面。界面侧：启动失败 → toast「找不到可录音的输出设备…」+ 状态栏「录音失败」+ 把原因写进转写框；中途出错 → toast「录音中断：<原因>」、按钮复位、且**只有文件里真有内容**才交给切段转写流水线。
- 原因：以前 `sc.get_microphone()` 抛异常会直接冲进 Tk 回调（控制台一行堆栈，界面毫无反应，按钮状态还停在「录音中」）；中途设备消失则线程静默结束，用户以为还在录。
- 验证：桩掉 `get_microphone` 抛错 → 不崩、cap 清空、toast/状态/原因文本正确、未生成 wav；假 recorder 录 3 块后抛错 → 回调收到原因、`capturing=False`、**部分 wav 落盘 14400 帧/48k/2ch**；界面收到 `audio_err` → 提示正确；恢复真实设备后仍能正常录音并走完流水线。

## 上一批升级（2026-11-22 20:00）
- 主题：全局热键注册结果可见。`osutil.run_global_hotkeys(on_hotkey, on_ready=None)` 注册完回报 `(成功数, 总数)`；界面对应在关于页快捷键卡底部显示「全局热键：4/5 已注册」，不足时另外 toast 提示「其余被其它程序占用」。原来注册失败是**完全静默**的（`RegisterHotKey` 返回 FALSE 就跳过了），用户只会发现「Ctrl+Alt+S 突然不管用，重启也没用」。
- 验证：干净环境子进程测得 `(5, 5)`；先用 `RegisterHotKey` 占住 Ctrl+Alt+S 再跑，测得 `(4, 5)`；界面侧推入 3/5 后标签变「3/5 已注册」并弹出占用提示、5/5 时无提示；切换主题重建界面后标签仍正确；zh/en 键集合一致。

## 上一批升级（2026-11-22 18:00）
- 主题：产物文件名不再撞车。`utils.unique_path()`：同名文件已存在就依次加 `-1`/`-2`…；截图（含区域 tag）、录音、录屏三个入口都改走它。原来文件名只到秒，同一秒内连按两次 F7 / 快捷键连拍会**直接覆盖前一张**，而且历史索引里会留下两条指向同一个文件的记录。
- 验证：修复前实测同秒两次 `_save_shot` 只落 1 个文件（另一张静默丢失）、索引里两条同名记录；修复后同秒三次得到 `…180041.png`、`…180041-1.png`、`…180042.png` 三个文件；带 tag 的区域截图同样不撞；`unique_path` 单测对已存在文件正确返回 `-1`；测试产生的 png 与索引记录（含修复前那次留下的 4 条失效记录）已清理，`history.db` 回到 18 条。

## 上一批升级（2026-11-22 16:00）
- 主题：关于页信息与实现同步（并进 i18n）。功能清单从 5 条旧文案（「历史画廊 + OCR + 飞书插图」那种笼统说法）重写为 7 条：截图/录音/录屏/转写/语言包/历史 + 一行全局能力（热键、缩放、深浅主题、四语言、单实例、自检）；快捷键表补上漏掉的 **F8 设置 / F9 关于**，并把 `Studio.SHORTCUT_ROWS` 抽成唯一数据源，表与 `_bind_keys` 同处；版本行与依赖缺失提示（`dep_missing`）也改成 `t()`。
- 验证：脚本读取关于页实际控件——功能 7 行、快捷键 12 行；`_bind_keys` 绑定的 F1–F10 与 `osutil.HOTKEY_BINDINGS` 的 5 个 Ctrl+Alt 组合**全部在表里**、Esc 有说明；切英文后功能卡显示 `Screenshot / Full screen…`、快捷键卡显示 `Switch Screenshot / Audio…`、版本行显示 `runs locally`；zh/en 键集合一致；深浅两套 `SMOKE_OK`。

## 上一批升级（2026-11-22 14:00）
- 主题：环境自检。关于页新增「环境自检」卡片：「运行自检」在后台线程拉一份清单（版本/运行环境、ffmpeg 版本与 `h264_nvenc`/`libx264`、tesseract 版本与 `eng`/`chi_sim` 语言包、faster-whisper 版本与已下载模型、输出目录是否可写与磁盘剩余、语言包库条目数、飞书 token/sheet/列与 lark-cli、soundcard/Pillow/numpy/pywin32），「复制报告」直接把全文丢剪贴板，方便分发到新机器先看一遍。
- 实现：`utils.self_check_report(st)`（只读，单项失败不影响其它项；中文按双宽对齐）；输出目录不存在时尝试创建并注明「已创建/无法创建」，再写探针文件验证可写后删掉。顺手清掉 i18n 里 `btn_copy_path` 的重复键。
- 验证：本机报告 17 行 / 4.25s（含 faster-whisper 导入）——ffmpeg 8.1.1、编码器 h264_nvenc+libx264、tesseract 5.4.0 带 eng+chi_sim、模型 small/medium/large-v3、输出可写、磁盘 120.0GB、语言包 57559 条、飞书已填且 lark-cli 已装；探针文件已删；GUI 跑完自检文本框含 ffmpeg/飞书、占位符消失、复制报告剪贴板以「版本」开头；zh/en 键集合一致。

## 上一批升级（2026-11-22 12:00）
- 主题：单实例保护。`osutil.claim_single_instance()` 用命名互斥体（`Local\LQAStudio`，会话内唯一）标记已在运行；`main()` 开头先试拿，拿不到就 `activate_window(APP_NAME)` 把已有窗口提到前面（`FindWindowW` + `ShowWindow` + `SetForegroundWindow`），找不到才弹原生 `MessageBoxW` 提示后退出。开两个实例会：热键只有先来的能注册、后关的 settings.json 覆盖先关的、两路录制抢 CPU。
- 附带：`--shot-once`（脚本/自动化调用）遇到已在运行时**不弹模态框**，直接退出。
- 验证：子进程占住互斥体 → 另一进程 `claim` 返回 False；子进程退出后 → True；占住时跑 `main()` 0.00s 返回、未建任何窗口，先试 activate、失败才弹框；新进程正常启动（深/浅两套 `SMOKE_OK`）；同进程连调两次 `main()` 只建 1 个窗口；`--shot-once` + 已在运行 → 弹框 0 次、交互模式 → 1 次。

## 上一批升级（2026-11-22 10:00）
- 主题：历史页可操作。选中条目后可「打开文件 / 打开所在目录 / 复制路径」（回车也能打开），列表下方一行显示选中条目的完整路径；文件已不存在的条目在列表里直接标注「（文件已不存在）」，点打开只提示而不启动外部程序。`osutil.reveal_in_folder()`：Windows 用 `explorer /select,`、Mac 用 `open -R`、其他平台退到打开目录。
- 验证：用临时 DB 造 3 条（2 真 1 失效）——失效条目带标注且点打开被拦（toast「录音不存在」）；未选中时点复制提示「先在列表里选一条」；选中后标签显示完整路径、剪贴板内容 == 路径、toast「已复制路径」；`reveal_in_folder` 收到正确路径（已桩掉真实调用）；回车能打开文件。临时 DB/文件已删，真实 `history.db` 未动。

## 上一批升级（2026-11-22 08:00，第二个主题）
- 主题：设置/关于页可滚动。新增 `widgets.ScrollArea`（Canvas + 内部 Frame + `ThinScroll` + 滚轮，指针不在本区域时不动），设置页与关于页的内容改放进 `sc.inner`。同时修 Card：`_sync_inner` 以前只增不减，卡片永远不小于 Canvas 默认的 7cm（265px），现在按内容定高。
- 原因：设置页 6 张卡请求 1670px，窗口只有 680px，pack 把卡片压成 265/265/24px——「保存设置」所在卡片只剩 24px，鼠标根本点不到；关于页同理（1110px）。
- 验证：1000x680 下设置页内容 966px、视口 550px、滚动条出现；滚轮 0.30→0.41；滚到底后「保存」卡片完整落在视口内（y=441 h=105）；卡片高度变为按内容（156/156/170/127/168/105）；关于页 975px 可滚；最小窗口 900x620 仍可滚；切换主题重建后滚动区仍工作；shot/audio/text/lang/history 各页扩张控件高度未受影响（411/404/404/326）。

## 上一批升级（2026-11-22 08:00）
- 主题：界面缩放。设置页新增「界面缩放」（自动 / 100% / 125% / 150%），存 `ui_scale`。`utils.system_dpi()` 取系统 DPI（`GetDpiForSystem`，退化到 `GetDeviceCaps(LOGPIXELSX)`，拿不到按 96），`utils.ui_scale_factor()` 把档位换成倍数（auto = dpi/96，限 0.75–2.5），`apply_ui_scale(root)` 按 `TK_SCALING_BASE * factor` 调 tk scaling；`main()` 在建控件前调，`_rebuild_ui()` 在重建前调，`save_st` 检测到 ui_scale 变化也走即时重建。
- 验证：本机 `system_dpi()`=96，auto → 倍率 1.0（仍是原来的 1.2）；切 150% → tk scaling 1.199→1.799、标题行高 26→39px；切回 auto → 1.199；`_trans_busy` 时不重建、只提示；设置里存回 `auto`。

## 上一批升级（2026-11-22 06:00）
- 主题：转写分块，停止不再等整段。`utils.plan_windows()` 按 20s 目标把长音频切成 8–32s 的窗口，切点取目标区间里最平静的 20ms 帧（不切断词）；`_transcribe` 改成逐窗口调用模型、时间戳加上窗口偏移，每块前后都查取消标志。此前 `transcribe()` 是整个文件一个生成器，按停止要等下一段吐出来，实测 64s 语音等了 52.7s。
- 顺手修一个单位 bug：`decode_16k` 产出的是 16k 样本，但新代码用 `SR=48000` 算时长与偏移，时间戳/进度会错 3 倍；新增 `utils.SR16 = 16000` 用于 16k 音频换算（录音仍用 `SR`）。
- 验证（真 medium 模型）：`plan_windows` 在 19–20s 处有静声谷的 40s 音频上切在 19.72s，90s 音频得到 4 块且首尾相接、完整覆盖；35.9s 语音分块转写与整段转写文本**完全一致**（8 段、词级 ratio 1.000，分块 23.5s vs 整段 65.4s）；时间戳单调且第二块从 17.70s 开始（修正 SR16 前错为 6.21s）；107.8s 语音在第 6s 按停止 → 1.7s 停下、未写 txt、进度归零；完整跑一遍进度到 100%。

## 最近一次升级（2026-11-22 04:00）
- 主题：主题/语言即时生效。新增 `_rebuild_ui()`：先把窗口尺寸、转写路径、Buglist 行号收好，撤掉旧 toast 定时器，清空 root 子控件后 `T.apply(theme)` + `apply_ttk_style()` + 重跑 `_build()`，再定位回原页面、恢复尺寸与输入，最后按新主题重设标题栏。`save_st` 检测到 `theme` 或 `ui_lang` 变了就调它，并提示「界面已切换」；若正在录屏/录音/转写（`_task_busy()`）则退回「切换下次启动生效」，因为重建会弄丢进行中的按钮状态。设置页两个标签的「重启后生效」改为「立即生效」。
- 验证：设置页切 light → 窗口 bg `#0B0E13`→`#F4F6FA`、TCombobox `#EDF0F5`，页面仍在 settings、窗口仍 1180x760、路径与行号保留；切 en → 导航变 Screenshot/Audio/…、标题 Settings；再切回 zh+dark 正常；`_trans_busy=True` 时只提示不重建；重建后队列泵仍活（status、log_t 均能显示）、F2/F8 热键仍绑定、各页可切换。

## 最近一次升级（2026-11-22 02:00）
- 主题：录音/录屏互斥。两路录制共用 `self.cap` / `self.cap_path`，同时开会互相覆盖：停止时停错对象、合流时合错音轨，最终视频静默丢声音。新增 `_capture_conflict(want)`：录屏中按录音（含 Ctrl+Alt+R）直接拒（toast「录屏进行中…」+ 状态栏），录音中开录屏同理拒；`start_audio` 额外挡住重复开录，`stop_audio` 在 `cap` 为空时不再抛 AttributeError。
- 原因：全局热键很容易误触，旧代码直接覆盖 `self.cap`，录屏声音只会在事后发现没了。
- 验证：录屏（带声音）中按录音热键 → 拒且 `self.cap`/`cap_path` 未变、toast/状态栏文案正确；录音中开录屏 → 拒且录音仍继续；停后先后录屏、录音都正常、无残留进程；`stop_audio` 在 `cap=None` 时不崩；本次测试的视频/音频已删。

## 上一批升级（2026-11-22 00:00）
- 主题：浅色主题真的可用。ttk 样式收进 `apply_ttk_style(root)`（TCombobox、下拉浮层 Listbox、滚动条），`main()` 改为**先**读设置 `T.apply(theme)` **再**配样式（原来是先按 DARK 配样式、Studio 里才换浅色）；`dark_titlebar(root, dark=...)` 不再写死深色；`save_st` 检测到主题变了就明确提示「主题已保存，重启后生效」（原来只存不应用、一声不响）。
- 原因：上一轮蓝图自己记下的待修项——`T.apply('light')` 后 `style.lookup('TCombobox','fieldbackground')` 仍是 `#1A212C`，浅色界面里所有下拉框、展开后的白底列表、滚动条都是深色。
- 验证：`apply_ttk_style` 在 light/dark 下 `TCombobox` fieldbackground = `#EDF0F5`/`#1A212C`，下拉浮层 Listbox 背景同步（`ttk::combobox::PopdownWindow` 实测 `#EDF0F5`/`#1A212C`，选中色也跟随 accent）；打桩 `load_settings` 返回 theme=light 跑完 `main()`，窗口 bg `#F4F6FA`、合成器样式浅色、`dark_titlebar` 收到 dark=False；设置页改成 light 保存 → toast「主题已保存，重启后生效」，不改直接保存仍是「设置已保存」；全程未写 `settings.json`。

## 上一批升级（2026-11-21 18:00）
- 主题：转写可中途停止。转写页加「停止」按钮，`_transcribe` 收 `cancel` 事件：解码阶段用临时文件 + Popen 可被杀，识别循环逐段检查；批量转写在文件之间也检查；`_trans_busy` 防重复开跑（正在转写时再点会提示先停）。
- 顺带修掉前置 bug：`_pump` 拆成 `_handle(item)` + 每条消息 try/except + `finally` 重排 `after`，进度三元组不再把泵弄死（否则「已取消」和进度归零根本显示不出来）。
- 验证：py_compile 全模块；假模型脚本测单文件/批量取消（3 段后停、无 txt、busy 归零、可重新开跑）；畸形队列消息后泵仍存活且进度显示 42%；真实 medium 模型 64s 语音取消后不写 txt、进度归零；中英键集合无差异。

## 上一批升级（2026-11-21 22:00）
- 主题：录屏磁盘空间保护。`utils.disk_free(path)`（目录不存在就向上找已存在的祖先）＋ 三个阈值：开录前 < 3GB 直接拒（状态栏「磁盘空间不足，未开录」）、< 8GB 只 toast 提醒、正常时报一行剩余空间；录制中 `_vtick` 每约 3.2 秒查一次盘，跌破 1.5GB 推 `("video_stop", free)` 给界面线程，`_auto_stop_video` 写日志 + toast 后调 `stop_video()`，保住已录部分而不是留个写满的碎文件。
- 原因：1440p 录屏体积大，一盘写满时 ffmpeg 只会在 stderr 静默报错，最后得到一个打不开的文件；录制前也没有任何剩余空间提示。
- 验证：`disk_free` 对 `C:/` 返回 125.3GB、对不存在的 `C:/nope/nothere` 正确向上兜底；打桩把 `disk_free` 改小——1GB 时拒录且无 ffmpeg 进程、5GB 时照常录并 toast 提醒、录制中从 5GB 掉到 1GB 时 3.2s 后自动停止，日志/ toast 文案正确，ffprobe 读出 3.8s 可播时长；临时测试视频已删。
- 注：代码被并发 run 以 5f8a610 提交（标题相近），本次 commit 只剩蓝图记录。

## 上一批升级（2026-11-21 22:00–11-22 00:00，并发 run）
- 自动更新（启动后台查 GitHub release，带 gh token）、平台抽象层 osutil.py（Windows/Mac 分叉）、Mac 截图链路（screencapture / osascript）、requirements 加平台标记。

## 上一批升级（2026-11-21 20:00）
- 主题：剪贴板健壮性。`utils._with_clipboard(fn)` 统一了打开→操作→关闭，OpenClipboard 被占或写入中途被人抢回都退避重试（4 次，总共 0.8 秒）；`copy_text` / `copy_image` / 新增 `get_clipboard_text` 都走它，转写页粘贴路径改用 `get_clipboard_text`（原来那套手写 OpenClipboard 失败就只报「剪贴板里没有可用的文本」）。
- 原因：Windows 上 Excel、微信、远程桌面经常占着剪贴板，旧代码一次 `OpenClipboard` 失败就当「复制失败」，截图存完自动复制、复制全文、粘贴路径都会偶发失效。
- 验证：py_compile；单测打桩——前 3 次 OpenClipboard 拒绝后第 4 次成功（4 次调用拿到）、写入被抢回一次后重试成功且内容正确、持续被占时 4 次重试共 0.80s 后返回 False；GUI 冒烟：带引号路径粘贴正确去引号、复制全文进剪贴板、剪贴板里只有图片时提示且不改动输入框。
- 注：其中 utils/lqa_studio 的主体被并发 run 的 eff7b47（判读自动化）一并提交，本 commit 只剩 tries 4 次与蓝图。

## 上一批升级（2026-11-21 20:05–22:00，并发 run）
- 按窗口截图（枚举可见窗口下拉，选窗口而非全屏）、按窗口录屏（gdigrab title=）、
  浅色主题（T.apply 动态切换 + hover/press 按主题算色）、本地历史索引（index.py SQLite + 历史页搜索 + 双击打开）、
  转写结果可编辑 + 点时间戳 ffplay 跳转、OCR/转写文本入库可搜、ja/ko 四语言、版本 1.7.0 与 README 补全。

## 上一批升级（2026-11-21 18:00–20:05）
- 多屏录屏文案进 i18n、卡片圆角自绘、videos 目录改名、README/requirements/MIT/build.py、标题栏版本号、按钮与圆钮 hover 动效（含 60fps 渐变）、i18n 四波铺满。
- 上一轮教训：两个 run 同时在同一个 workspace 动手，导致主题混进别人 commit。并发时先看 `git status`/`git log`，只提交自己那几个文件。
- 这条教训 20:00 又中一次：本轮的剪贴板改动被 eff7b47 卷走。当另一个 run 正在同一秒写文件时，改完先 `git show --stat HEAD` 确认自己的行还在不在，再决定 commit。
- 22:00 第三次：磁盘保护整份代码被 5f8a610 卷走。「只暂存自己的文件」拦不住对方 `git add` 整个工作区——真正管用的是**改完立刻 commit**，别把改动摞在自己手里。

## 产品设计备忘
- LQA 闭环：截图/录音/录屏 → 离线转写 → 回填飞书，减少手工拷贝。
- 边界：飞书写入定位「工具供测试员调用」，不与白银之城 LQA 助手抢同一张表。

## 上一批升级（2026-11-22 10:00）
- 主题：设置/关于页可滚动。新增 `widgets.ScrollArea`（Canvas + 内部 Frame + `ThinScroll` + 滚轮，指针不在本区域时不动），设置页与关于页的内容改放进 `sc.inner`。同时修 Card：`_sync_inner` 以前只增不减，卡片永远不小于 Canvas 默认的 7cm（265px），现在按内容定高。
- 原因：设置页 6 张卡请求 1670px，窗口只有 680px，pack 把卡片压成 265/265/24px——「保存设置」所在卡片只剩 24px，鼠标根本点不到；关于页同理（1110px）。
- 验证：1000x680 下设置页内容 966px、视口 550px、滚动条出现；滚轮 0.30→0.41；滚到底后「保存」卡片完整落在视口内（y=441 h=105）；卡片高度变为按内容（156/156/170/127/168/105）；关于页 975px 可滚；最小窗口 900x620 仍可滚；切换主题重建后滚动区仍工作；shot/audio/text/lang/history 各页扩张控件高度未受影响（411/404/404/326）。

## 上一批升级（2026-11-22 08:00）
- 主题：界面缩放。设置页新增「界面缩放」（自动 / 100% / 125% / 150%），存 `ui_scale`。`utils.system_dpi()` 取系统 DPI（`GetDpiForSystem`，退化到 `GetDeviceCaps(LOGPIXELSX)`，拿不到按 96），`utils.ui_scale_factor()` 把档位换成倍数（auto = dpi/96，限 0.75–2.5），`apply_ui_scale(root)` 按 `TK_SCALING_BASE * factor` 调 tk scaling；`main()` 在建控件前调，`_rebuild_ui()` 在重建前调，`save_st` 检测到 ui_scale 变化也走即时重建。
- 验证：本机 `system_dpi()`=96，auto → 倍率 1.0（仍是原来的 1.2）；切 150% → tk scaling 1.199→1.799、标题行高 26→39px；切回 auto → 1.199；`_trans_busy` 时不重建、只提示；设置里存回 `auto`。

## 上一批升级（2026-11-22 06:00）
- 主题：转写分块，停止不再等整段。`utils.plan_windows()` 按 20s 目标把长音频切成 8–32s 的窗口，切点取目标区间里最平静的 20ms 帧（不切断词）；`_transcribe` 改成逐窗口调用模型、时间戳加上窗口偏移，每块前后都查取消标志。此前 `transcribe()` 是整个文件一个生成器，按停止要等下一段吐出来，实测 64s 语音等了 52.7s。
- 顺手修一个单位 bug：`decode_16k` 产出的是 16k 样本，但新代码用 `SR=48000` 算时长与偏移，时间戳/进度会错 3 倍；新增 `utils.SR16 = 16000` 用于 16k 音频换算（录音仍用 `SR`）。
- 验证（真 medium 模型）：`plan_windows` 在 19–20s 处有静声谷的 40s 音频上切在 19.72s，90s 音频得到 4 块且首尾相接、完整覆盖；35.9s 语音分块转写与整段转写文本**完全一致**（8 段、词级 ratio 1.000，分块 23.5s vs 整段 65.4s）；时间戳单调且第二块从 17.70s 开始（修正 SR16 前错为 6.21s）；107.8s 语音在第 6s 按停止 → 1.7s 停下、未写 txt、进度归零；完整跑一遍进度到 100%。

## 最近一次升级（2026-11-22 04:00）
- 主题：主题/语言即时生效。新增 `_rebuild_ui()`：先把窗口尺寸、转写路径、Buglist 行号收好，撤掉旧 toast 定时器，清空 root 子控件后 `T.apply(theme)` + `apply_ttk_style()` + 重跑 `_build()`，再定位回原页面、恢复尺寸与输入，最后按新主题重设标题栏。`save_st` 检测到 `theme` 或 `ui_lang` 变了就调它，并提示「界面已切换」；若正在录屏/录音/转写（`_task_busy()`）则退回「切换下次启动生效」，因为重建会弄丢进行中的按钮状态。设置页两个标签的「重启后生效」改为「立即生效」。
- 验证：设置页切 light → 窗口 bg `#0B0E13`→`#F4F6FA`、TCombobox `#EDF0F5`，页面仍在 settings、窗口仍 1180x760、路径与行号保留；切 en → 导航变 Screenshot/Audio/…、标题 Settings；再切回 zh+dark 正常；`_trans_busy=True` 时只提示不重建；重建后队列泵仍活（status、log_t 均能显示）、F2/F8 热键仍绑定、各页可切换。

## 最近一次升级（2026-11-22 02:00）
- 主题：录音/录屏互斥。两路录制共用 `self.cap` / `self.cap_path`，同时开会互相覆盖：停止时停错对象、合流时合错音轨，最终视频静默丢声音。新增 `_capture_conflict(want)`：录屏中按录音（含 Ctrl+Alt+R）直接拒（toast「录屏进行中…」+ 状态栏），录音中开录屏同理拒；`start_audio` 额外挡住重复开录，`stop_audio` 在 `cap` 为空时不再抛 AttributeError。
- 原因：全局热键很容易误触，旧代码直接覆盖 `self.cap`，录屏声音只会在事后发现没了。
- 验证：录屏（带声音）中按录音热键 → 拒且 `self.cap`/`cap_path` 未变、toast/状态栏文案正确；录音中开录屏 → 拒且录音仍继续；停后先后录屏、录音都正常、无残留进程；`stop_audio` 在 `cap=None` 时不崩；本次测试的视频/音频已删。

## 上一批升级（2026-11-22 00:00）
- 主题：浅色主题真的可用。ttk 样式收进 `apply_ttk_style(root)`（TCombobox、下拉浮层 Listbox、滚动条），`main()` 改为**先**读设置 `T.apply(theme)` **再**配样式（原来是先按 DARK 配样式、Studio 里才换浅色）；`dark_titlebar(root, dark=...)` 不再写死深色；`save_st` 检测到主题变了就明确提示「主题已保存，重启后生效」（原来只存不应用、一声不响）。
- 原因：上一轮蓝图自己记下的待修项——`T.apply('light')` 后 `style.lookup('TCombobox','fieldbackground')` 仍是 `#1A212C`，浅色界面里所有下拉框、展开后的白底列表、滚动条都是深色。
- 验证：`apply_ttk_style` 在 light/dark 下 `TCombobox` fieldbackground = `#EDF0F5`/`#1A212C`，下拉浮层 Listbox 背景同步（`ttk::combobox::PopdownWindow` 实测 `#EDF0F5`/`#1A212C`，选中色也跟随 accent）；打桩 `load_settings` 返回 theme=light 跑完 `main()`，窗口 bg `#F4F6FA`、合成器样式浅色、`dark_titlebar` 收到 dark=False；设置页改成 light 保存 → toast「主题已保存，重启后生效」，不改直接保存仍是「设置已保存」；全程未写 `settings.json`。

## 上一批升级（2026-11-21 18:00）
- 主题：转写可中途停止。转写页加「停止」按钮，`_transcribe` 收 `cancel` 事件：解码阶段用临时文件 + Popen 可被杀，识别循环逐段检查；批量转写在文件之间也检查；`_trans_busy` 防重复开跑（正在转写时再点会提示先停）。
- 顺带修掉前置 bug：`_pump` 拆成 `_handle(item)` + 每条消息 try/except + `finally` 重排 `after`，进度三元组不再把泵弄死（否则「已取消」和进度归零根本显示不出来）。
- 验证：py_compile 全模块；假模型脚本测单文件/批量取消（3 段后停、无 txt、busy 归零、可重新开跑）；畸形队列消息后泵仍存活且进度显示 42%；真实 medium 模型 64s 语音取消后不写 txt、进度归零；中英键集合无差异。

## 上一批升级（2026-11-21 22:00）
- 主题：录屏磁盘空间保护。`utils.disk_free(path)`（目录不存在就向上找已存在的祖先）＋ 三个阈值：开录前 < 3GB 直接拒（状态栏「磁盘空间不足，未开录」）、< 8GB 只 toast 提醒、正常时报一行剩余空间；录制中 `_vtick` 每约 3.2 秒查一次盘，跌破 1.5GB 推 `("video_stop", free)` 给界面线程，`_auto_stop_video` 写日志 + toast 后调 `stop_video()`，保住已录部分而不是留个写满的碎文件。
- 原因：1440p 录屏体积大，一盘写满时 ffmpeg 只会在 stderr 静默报错，最后得到一个打不开的文件；录制前也没有任何剩余空间提示。
- 验证：`disk_free` 对 `C:/` 返回 125.3GB、对不存在的 `C:/nope/nothere` 正确向上兜底；打桩把 `disk_free` 改小——1GB 时拒录且无 ffmpeg 进程、5GB 时照常录并 toast 提醒、录制中从 5GB 掉到 1GB 时 3.2s 后自动停止，日志/ toast 文案正确，ffprobe 读出 3.8s 可播时长；临时测试视频已删。
- 注：代码被并发 run 以 5f8a610 提交（标题相近），本次 commit 只剩蓝图记录。

## 上一批升级（2026-11-21 22:00–11-22 00:00，并发 run）
- 自动更新（启动后台查 GitHub release，带 gh token）、平台抽象层 osutil.py（Windows/Mac 分叉）、Mac 截图链路（screencapture / osascript）、requirements 加平台标记。

## 上一批升级（2026-11-21 20:00）
- 主题：剪贴板健壮性。`utils._with_clipboard(fn)` 统一了打开→操作→关闭，OpenClipboard 被占或写入中途被人抢回都退避重试（4 次，总共 0.8 秒）；`copy_text` / `copy_image` / 新增 `get_clipboard_text` 都走它，转写页粘贴路径改用 `get_clipboard_text`（原来那套手写 OpenClipboard 失败就只报「剪贴板里没有可用的文本」）。
- 原因：Windows 上 Excel、微信、远程桌面经常占着剪贴板，旧代码一次 `OpenClipboard` 失败就当「复制失败」，截图存完自动复制、复制全文、粘贴路径都会偶发失效。
- 验证：py_compile；单测打桩——前 3 次 OpenClipboard 拒绝后第 4 次成功（4 次调用拿到）、写入被抢回一次后重试成功且内容正确、持续被占时 4 次重试共 0.80s 后返回 False；GUI 冒烟：带引号路径粘贴正确去引号、复制全文进剪贴板、剪贴板里只有图片时提示且不改动输入框。
- 注：其中 utils/lqa_studio 的主体被并发 run 的 eff7b47（判读自动化）一并提交，本 commit 只剩 tries 4 次与蓝图。

## 上一批升级（2026-11-21 20:05–22:00，并发 run）
- 按窗口截图（枚举可见窗口下拉，选窗口而非全屏）、按窗口录屏（gdigrab title=）、
  浅色主题（T.apply 动态切换 + hover/press 按主题算色）、本地历史索引（index.py SQLite + 历史页搜索 + 双击打开）、
  转写结果可编辑 + 点时间戳 ffplay 跳转、OCR/转写文本入库可搜、ja/ko 四语言、版本 1.7.0 与 README 补全。

## 上一批升级（2026-11-21 18:00–20:05）
- 多屏录屏文案进 i18n、卡片圆角自绘、videos 目录改名、README/requirements/MIT/build.py、标题栏版本号、按钮与圆钮 hover 动效（含 60fps 渐变）、i18n 四波铺满。
- 上一轮教训：两个 run 同时在同一个 workspace 动手，导致主题混进别人 commit。并发时先看 `git status`/`git log`，只提交自己那几个文件。
- 这条教训 20:00 又中一次：本轮的剪贴板改动被 eff7b47 卷走。当另一个 run 正在同一秒写文件时，改完先 `git show --stat HEAD` 确认自己的行还在不在，再决定 commit。
- 22:00 第三次：磁盘保护整份代码被 5f8a610 卷走。「只暂存自己的文件」拦不住对方 `git add` 整个工作区——真正管用的是**改完立刻 commit**，别把改动摞在自己手里。

## 产品设计备忘
- LQA 闭环：截图/录音/录屏 → 离线转写 → 回填飞书，减少手工拷贝。
- 边界：飞书写入定位「工具供测试员调用」，不与白银之城 LQA 助手抢同一张表。
