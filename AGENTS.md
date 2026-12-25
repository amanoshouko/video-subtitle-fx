# AGENTS.md · 视频字幕工具协作规范（多 Agent 通用）

> 更新于 2026-12-24。初稿写于 2026-12-13。作者是 Cherry Agent 里的 PC。
> 目标读者：任何接手开发这个项目的 Agent（Codex / Claude / Gemini / …）。
> **改代码前先读完本文件**：铁律、硬性约定、代码地图、已知坑都在这里，看完就能直接改，不用猜。

---

## 0. 三十秒认识它

一个 **Windows 本地工具**，把一句歌词变成一帧帧**带 alpha 通道**的图，编码成透明字幕层，交给剪辑软件叠在视频上。

**它不做的事**：不把字幕烧死在成片里。默认只交付透明层（ProRes 4444 或 PNG 序列），这是产品的核心设定，不是遗漏。

**谁在用**：用户 max33，做日摇 Cover 视频（ヨルシカ / RADWIMPS / ツユ），把原曲电吉他去掉、自己重录再混音，需要歌词字幕层。

**两种入口，共用同一套渲染核心**：

| 入口 | 面向 | 说明 |
|---|---|---|
| `gui.py` | 用户自己双击用 | tkinter 图形界面 |
| `scripts/render.py` + `build.py` | Agent / CLI 批量 | 读 `subs.json` 渲染 |

---

## 1. 五分钟上手

```powershell
cd F:\字幕工具

# 开界面（自己看效果用）
.\python\python.exe gui.py

# 改完代码必跑：359 项验收
.\python\python.exe selftest.py

# 只测能不能建窗口（几秒）
.\python\python.exe gui.py --smoke

# 跑一次完整出片管线
.\python\python.exe gui.py --selftest
```

**只能用项目自带的 Python**（`F:\字幕工具\python\python.exe`，3.11.5 embeddable）。系统里的 Python 没装 tkinter 补丁和依赖，跑不起来。

**只能项目自带的 ffmpeg**（`F:\字幕工具\ffmpeg.exe`，自带 **libx264**）。系统里另有一份 `E:\voice\RVC0813Nvidia\ffmpeg.exe`，**没有 libx264**，拿它编码 H.264 会直接报 Unknown encoder。

---

## 2. 代码地图

```
F:\字幕工具\
├─ gui.py    图形界面（App 类，tk.Tk 子类）
├─ studio.py    StudioMixin，逐句列表、监视器、样式、独立导出窗口
├─ gallery.py     风格库、悬停动画和临时示例
├─ style_bank.py  风格定义、参数转换和旧工程默认值
├─ timeline.py    TimelineMixin，波形、时间轴、分割与改时
├─ editor.py                  工程、撤销重做、预设、本行编辑、字体缩略图、帮助
├─ theme.py    深色主题配色、ttk 样式
├─ selftest.py    359 项验收，改完必跑
├─ scripts\
│  ├─ render.py    A/B/C/D/M 核心渲染 + Ctx + 折行算法
│  ├─ composition.py    换行、斜排、错落布局、动效、颗粒和光尘
│  ├─ stroke.py    逐笔书写（KanjiVG 笔顺 + 字体轮廓）
│  ├─ build.py    出片：预览 mp4 + 透明层 mov
│  ├─ check.py    自检：出画 / 空帧 / 安全边距
│  ├─ kana_fallback.py    字体缺汉字时按读音转假名
│  └─ trace.py    手写照片 → 透明 PNG
├─ assets\fonts\                 20 款中日文字体（含思源宋体）
├─ assets\kanjivg.json.gz        6697 个汉字的真实笔顺数据
├─ assets\KanjiVG-LICENSE.md     KanjiVG 数据的 CC BY-SA 3.0 说明
├─ LICENSE                      代码 MIT（字体各自授权）
├─ .github\workflows\selftest.yml  GitHub Actions 自动跑 selftest
├─ python\                       内置 Python 3.11.5（不要动）
├─ ffmpeg.exe                    66 MB，带 libx264
├─ SKILL.md                      完整技术文档（**先读这个**）
└─ 字幕工具.bat                  用户双击的启动器
```

### v0.7 Spectrum 工作台

- 新前端入口是 frontend/启动字幕工作台.bat；旧 gui.py / 字幕工具.bat 保留。仅绑定 127.0.0.1，所有 HTML/JS/CSS、字体样张和媒体都使用本机服务，不依赖 CDN，也不上传用户素材。浏览器不支持的素材由现有 FFmpeg 生成私人临时预览代理，出片始终使用原始已授权素材；失败不能替换现有可用素材。
- frontend/compat.py 复用原工程 JSON、parse_lyrics、style_bank、验证与真实渲染；src/model.ts 负责纯时间轴运算。不得另写与稳定引擎不同的字幕动画；全局、逐句和共享参数保持正确继承。风格库保留悬停真实动画、离开停止、点击明确确认。
- 发布前：旧 selftest.py 359 项必须通过；前端 npm test、npm run build、npm run test:ui 与 frontend/smoke_test.py 必须通过。真实浏览器回归隔离预设、恢复、视频、结果，不访问用户个人工程；默认 ProRes 4444 真 alpha、取消与覆盖安全、异常暂存清理仍为硬要求。
- 开发构建使用锁定 npm 依赖；正式运行不需 Node/npm。frontend/generate_notices.py 生成完整运行依赖许可；frontend/build_release.py 打包 frontend/dist 为独立离线 frontend-dist.zip。正式 Release 仍保留字体包与原许可附件。不要提交 node_modules、dist、临时视频、恢复文件或私有预设。
- 迁移目标是有用功能完整、体验更好，不盲目守旧。状态与真实回归说明见 frontend/README.md。

### v0.7.1 前端统一

- 参数折叠与下拉使用 Spectrum 真实控件，统一工作台及弹窗；不得把风格库真实悬停渲染换成静态缩略图。
- 导出标题、默认勾选和提示明确区分透明字幕层与带底片输出，默认 ProRes 4444；进度和状态始终可见。
- PID 恢复与临时目录清理覆盖 POSIX 溢出、Windows 进程及权限边界，CI 必须运行 test_recovery_pid。

### v0.7.2 键盘下拉稳定性

- Spectrum 浮层会在祖先滚动时自动关闭。键盘打开前等待聚焦滚动完成（两个动画帧），仅接管未打开的参数下拉触发键；鼠标、菜单选择及 Escape/Tab 保持原交互。实际 Edge 回归须覆盖四倍 CPU 降速下的 Enter、Space、方向键、Tab 导航及焦点返回。

### v0.7.4 保存与导出取消边界

- 保存使用编辑版本号与工程身份校验；旧快照完成不得清除新编辑的未保存状态和恢复快照。导出请求预先分配任务 ID，启动前取消及请求交错由前后端共同处理；TXT 导入维持第一句和选中集合一致。真实浏览器回归覆盖交错请求，不得以虚假成功代替实际取消或保存。
- 本机发布只保留最新正式版和一个正式桌面快捷方式；新版本验收、发布和启动目标验证后，清理已确认的旧发布构建及快捷方式。历史版本由 GitHub Release/Git 保留，不删除用户工程、素材及源码。

### v0.7.3 媒体初始解码检测

- 3.5 秒解码检测仅作用于尚未成功解码的原生素材。已正常解码后的 seek 可短暂降为 HAVE_METADATA，不得暂停播放或误生成 FFmpeg 代理；真实 video.error 和未解码素材仍触发兼容路径。实际回归须在正常 seek 时触发原检测截止，确认不产生代理请求，另验证 ProRes 兼容代理。

### 2026-12-16 风格库与同字体排版

用户以日系手写为主，也需要适配其他视频的排印效果。Ctrl+G 风格库提供日记、夏日、情绪三种手写和电影、极简、设计排版、动态文字、氛围、常规字幕六种排印。新工程默认 D，96px 行书、自然运笔、清墨、1.8 秒入场。保留 A/B/C 渲染函数和旧工程兼容，主界面不再提供风格下拉。旧标记仍优先于全局设定。不要自动重写原始工程。

- gallery.sample 只渲染示例。EditorMixin.apply_collection 按 style_bank.patch 整组应用，可撤销，不覆盖打点、位置、字号和日文转假名开关。旧参数由 validate_settings 补齐。D 与 M 共用 _composed_line，M 走 _type_mask。保留 A 到 D 的签名，新参数经 P 传递。
- 新增霞鹜文楷、Noto Sans SC 和 WDXL Lubrifont SC，保留 assets/fonts 内三份 OFL。20 款字体按实际轮廓测覆盖。不得添加逐字换字体逻辑。gui._font_text 对 D/M 按最终字体缓存读音与缺字，prepare_segment 供预览和导出共用。新工程 kana 默认开启，旧工程保留保存值。CLI 用 kana_fallback 显式开启。
- pykakasi 直接处理表情、换行可能重复或丢词。仅对日文字段分词，并验证分词拼回原文。无法转换的字在静帧和导出前提示。已保存歌词不改。中文项目用覆盖足的整句字体，建议关日文读音。字体菜单按本句检查实际覆盖。
- 样片见 验收样张/风格库七款_layer_4444.mov，界面见 界面设计/风格库实机.png 和 界面设计/组合工作台.png。
- `gui.PENS` 定义日记、夏日、情绪。日记使用 `月光` 幅度档（细长、疏朗，6.5% 字距、7% 倾斜）作为 2022《月光》live 方向的高质量默认档。卡片通过 `EditorMixin.apply_pen` 恢复整组笔迹，和用户自存预设共用一步撤销。所有持久化字段加入 `editor.STYLE_KEYS`，旧数据用 `OLD_PEN` 补齐，保留旧版匀速和柔光。
- `render._pen_schedule` 先固定跨字牵丝窗口，再按笔程给其余字分配时间。普通字有非线性进度，不能改变连笔的前后落笔顺序。竖排和缩放播放保留源字号计算。
- `stroke.dry_ink` 取完整字形的局部切向和笔压计算细纹，固定随机种子，实际字形小于 52px 跳过。先算成字再按进度显示，避免闪纹。更换材质时要区分 `_D_DONE` 缓存。柔影与描边在 `draw_segment` 合成后统一淡出。
- `loop_bounds` 与 `_preview_tick` 实现本句循环。播放中保留本行，不能被时间轴自动切走。预览状态不写入工程。
- 自检新增默认值、三款出帧差异、撤销、旧版兼容、墨量保护、干笔稳定、自然运笔时序、边缘透明、保存重开和真实静音循环。Windows 沙箱系统临时目录可能拒绝 os.replace，工程测试使用工具目录下的临时子目录。

### 2026-12-24 导出安全、局部特效与静帧预览

- GUI `render_job()` 所有产物在同卷 `.subfx-*` 暂存目录写完后统一发布；失败或取消恢复旧成果。PNG 覆盖仅替换严格编号帧，保留其他文件。进程、日志、管道和暂存目录统一收尾，若系统拒绝回滚则保留唯一恢复副本并报错，不得强删。
- D/M 柔影、描边、颗粒、光尘及旋转使用全画幅坐标确定局部合成区域，保持安全边距、随机相位和 alpha。A/B/C 的静态缓存以内容和参数为键。切勿为了提速改变原有字形或效果。
- 暂停预览复用 `R.Ctx` 和已准备字幕；底图由 FFmpeg 管道在后台抽取，只接收最新请求，取消过期任务。视频切换清空相关缓存，后台线程不得调用 Tk。无临时 PNG 写盘。新增导出/像素/预览回归，318 项验收通过。

### 2026-12-24 第二轮边界修复（340 项验收）

- 输入视频禁止与任何输出文件/编号帧同址或同一硬链接。导出确认时记录目标身份及内容变动指标（PNG 只记录严格编号帧），编码开始和发布前后均校验；发现外部新建、更改、删除即停止，不静默覆盖外部结果。Windows 发布/恢复使用不覆盖的重命名，回滚受阻时保留唯一本地恢复副本。
- MP4 预览统一 AAC，PCM 等不兼容源音轨不再直接复制。奇数宽高的 H.264 和 ProRes 422 成片只在右/下补偶数边，ProRes 4444、PNG 保持原尺寸和透明通道。
- 视频探测须有正尺寸、帧率、时长且至少能真实解码一帧；失败不替换已加载素材。离线或损坏素材的工程仍保存原路径，待用户重新链接；活跃素材为空，不得假装已加载。
- 分割总是写入左右显式时长，保持原始起点和终点，不引入额外重叠；毫秒偏移、拍点、旧 ID 与新 ID、撤销重做都须通过实测。新增 22 项真实与模拟边界回归。

### 2026-12-24 第三轮媒体时间轴修复（359 项验收）

- `probe_video()` 以 FFmpeg 第一帧真实旋转后的 SAR 和尺寸作为显示画幅；归一为方像素。帧率从精确分数读取，后续 FFmpeg 参数同样使用分数，不把 23.976 截成 23.98。视频轨道时长优先采用可信的流时基，否则只扫描压缩视频包（长素材先读尾部，必要时顺序扫描），不以音频更长时的容器总时长代替视频时长。未获得可靠数据不得编造。
- 暂停底图、实时监视器和烧录成片按真实显示画幅；透明层也采用对应方像素画幅（普通方像素源维持原尺寸），奇数宽高的烧录成片仍仅补偶数边。切勿用完整解码扫描长片来获取时长。
- 音轨提取保留媒体起始时间，用独占临时目录和每实例 MCI 别名。切换视频、离线工程和正常关闭均释放该实例缓存；禁止写全局固定 WAV 路径。播放以 MCI 时钟为主，音轨结束、跳转超出音轨或时钟故障时从实际媒体位置连续使用单调时钟，不回退、不冻结。新增 19 项回归；短音轨 EOF、暂停恢复、跨音轨循环以及两个真实独立进程正常关闭均专项通过。

### 2026-12-21 偏移预览、许可与自动验收

- `scripts/build.py` 的 `--offset` 现在同时作用于 MP4 预览：正偏移用 `-ss <offset>` 裁素材再叠层（音频改 `-c:a aac`，不带 seek 前的音频包），负偏移仍走 `-itsoffset`。透明层不变，仍从第 1 帧开始。`selftest.py` 新增「CLI 偏移预览」两项（素材 2 秒处变蓝，验证背景与字幕都在）。
- 许可：代码 MIT（`LICENSE`）；`assets/kanjivg.json.gz` 来自 KanjiVG（Ulrich Apel），CC BY-SA 3.0，见 `assets/KanjiVG-LICENSE.md`；字体各自授权。`fonts.zip` 不再进 git 历史，改为 v0.1.0 Release 附件（`cloud_setup.sh` curl 下载），Release 另有 `LICENSES.zip`。
- `.github/workflows/selftest.yml`：push / PR / 手动，windows-2025 runner，Python 3.11 + choco ffmpeg + 下载 Release fonts.zip → `python selftest.py`。
- runner 屏幕只有 1024×768，Tk 默认把窗口最大尺寸卡在屏幕内，自检 1240×980 的窗口被压成 1060×768（`数值输入框可见`、`日志区` 挂）。`verify_widgets` 先 `app.maxsize(max(1240, 屏宽), max(980, 屏高))` 再 `geometry(...)`；本地用 `maxsize(1024,768)` 复现并验证。
- README 两张截图（界面设计/组合工作台.png、界面设计/风格库实机.png）按当前 12 卡片重截。

### 工作台维护要点（2026-12-15）

- `App(StudioMixin, EditorMixin, tk.Tk)` 把入口模块传给 `build_studio`。直接运行 gui.py 时要避免再次 import gui。StudioMixin 继承 TimelineMixin。保留内置 Tk、Pillow 和 NumPy，不引入第三方 UI 框架。
- 「逐句」和「原文」共用 `lyric.text`，行号用 `scan_lyric_lines` 的 line 和 `segs` 的 _line 对应。拖动和分割前后各调用 `commit_edit()`，再执行 `redraw_editor()`。写回扣除全局偏移，保留注释、未定时行和后缀。编辑原文时禁止播放自动选中下一整行。
- 播放头使用工程秒数。暂停或定位时 `_pv_paused_at` 指定静帧时刻，切换句子后重置。静帧和播放共用 `display_frame`，网格仅用于预览。拖动坐标按实际图像宽高换算，黑边不计入。
- 后台解码波形，每秒 100 个峰值。工作线程只投递队列，不调 Tk。切换素材和销毁窗口会取消旧任务。自动对齐是局部音量突增检测，没有语音识别。进度、取消和默认透明层设置在独立导出窗口，收起时保留控件。
- 工作台测试只在屏幕外的实例中调用方法。不要模拟用户键鼠。测试截图放在 `界面设计` 目录，检查小窗口、专注视图恢复、滚动和导出窗口。样例工程只读打开，试导出应使用临时目录。

### 关键接口（改代码前先认这些）

**`scripts/render.py`**

```python
class Ctx:
    # 管画布、安全边距、字体。所有贴图必须走 ctx.paste()，
    # 它内部做边距钳制；绕过它直接 alpha_composite 会导致出画。

def style_A(canvas, t, t0, dur, text, P, ctx)  # 横排
def style_B(canvas, t, t0, dur, text, P, ctx)  # 斜排
def style_C(canvas, t, t0, dur, text, P, ctx)  # 粒子聚合
def style_D(canvas, t, t0, dur, text, P, ctx)  # 手写逐笔
```

`t` 当前时间、`t0` 该句起点、`dur` 持续时长、`P` 参数字典、`ctx` 上下文。
每个风格函数只管画一帧，**不要在里面读时间**，时间由调用方给。

**`scripts/stroke.py`**

```python
def progress_map(font_path, ch, size, weight=600, bold=0, join=True)  # mask, 进度 0~250, 灰度, 真笔顺标记
def glyph_layer(font_path, ch, size, p, weight=600, bold=0, join=True) # -> 写到 p 比例时的字形图层
def kv_strokes(ch)                      # 从 KanjiVG 取真实笔顺
def has_outline(font_path, ch)          # 字体里有没有这个字的轮廓
```

**`scripts/render.py` 的命令行**

```powershell
.\python\python.exe scripts\render.py --config subs.json --out frames
```

读 `subs.json`，逐帧渲染成 `frames\sub_0001.png`（带 alpha）。
参数：`--start` / `--end` 覆盖时间段、`--width/--height/--fps`、`--font`、`--seed`。
**它会先删掉 out 目录里严格命名为 `sub_\d{4}.png` 的旧帧**，其他文件不动。

**`scripts/build.py` 的命令行**

```powershell
.\python\python.exe scripts\build.py --png frames --video <素材> --out out --name subs
```

吃 PNG 帧序列（**不读 subs.json**），编码成 `_preview.mp4` + `_layer_4444.mov`。
参数：`--offset` 帧序列对应视频的第几秒、`--fps`、`--crf`（默认 18）、`--webm`、`--zip`。
省略 `--video` 就只出透明层，不出预览。

**所以 CLI 是两段式的**：`render.py` 出帧 → `build.py` 编码。
GUI 不走这条路（它直接 rawvideo 管道进 ffmpeg，不落 PNG）。

> 上面这两条命令写本文时实测过：50 帧 → 5.1 MB 的 `_layer_4444.mov`，能正常打开。

---

## 3. 三条铁律（原文保留）

1. **默认交付透明层，不烧片。** 用户要的是能在 PR / 达芬奇 / 剪映里自己调时机、改字号的东西。只有他明确说「直接给我成片」时，才额外给一个烧好的预览版。
2. **先跑 `check.py` 再交付。** 字幕贴边被裁、粒子飞出画面、空帧过多——这三类错误肉眼看三秒钟就过去了，但用户在成片里会第一眼看到。自检通过再说话。
3. **不接管他的鼠标键盘。** 需要他在软件里操作时，写清点哪里，让他自己点。

---

## 4. 改代码的硬性约定

### 4.1 改完必须跑 selftest

```powershell
.\python\python.exe selftest.py
```

必须是 **359 项全绿**（后续新增检查也必须全绿）。用户明确说过「不要每次更新都搞出一堆 bug」——这些检查就是防这个的，**不要跳过，也不要因为改测试让它变绿**。

（v0.1.0 发布时 219 项，2026-12-21 加到 221 项。）新增测试包括逐笔和整字五档的实际墨量、笔锋与牵丝、40/92px 细线、竖排分列、工程重开、撤销重做、预设、字体菜单、PNG 连续性和 ProRes 解码后的 alpha。工程临时文件放在工具目录的临时子目录，以验证同目录替换。

selftest 覆盖：界面控件存在性、参数链路、歌词解析、越界检测、出片管线、极端参数。

### 4.2 改 GUI 的 bug，不要动 render.py 的接口

`render.py` 的风格函数签名被命令行工作流依赖着。要加参数就走 `P` 字典，不要改函数签名。

### 4.3 只有一份实体

```
F:\字幕工具\                              ← 唯一实体，改这里
D:\cherry\Data\Skills\video-subtitle-fx   ← 目录 junction，指回 F 盘
```

**不要在 D 盘另建副本**。之前做过「发送版」，两份代码必然分叉，已经删了。
要给别人的话，直接压缩 `F:\字幕工具\` 整个目录（约 110 MB），对方解压双击 `字幕工具.bat` 就能用。

### 4.4 环境隔离测试

内置 Python 的前提是「换台新电脑也能跑」。验证时要把环境剥干净：

```powershell
$env:PYTHONPATH=""
$env:PYTHONHOME=""
$env:PATH="C:\Windows\System32;C:\Windows"
.\python\python.exe gui.py --smoke
.\python\python.exe gui.py --selftest
```

只测 `import` 不算数，要真的出一次 mov。

### 4.5 推送后看 GitHub Actions

`.github/workflows/selftest.yml` 在 push / PR 上自动跑同一套 selftest（windows-2025 runner）。
CI 屏幕只有 1024×768，GUI 自检依赖 `verify_widgets` 里的 `app.maxsize(...)` 放开窗口上限；
删了它 `数值输入框可见`、`日志区` 会再挂。本地改完以实际全部验收通过为准（2026-12-24 第三轮媒体回归后为 359 项）。

---

## 5. 已知坑（都是踩过的，别再踩）

| 坑 | 现象 | 现状 |
|---|---|---|
| **粒子重影** | 粒子收拢后不退场，和实体字叠成脏字 | `style_C` 用 `1 - ease_out(tp)` 让粒子层整体淡出，**别删这行** |
| **出画** | 字幕贴边被裁 | 所有贴图走 `ctx.paste()`，它内部 clamp。绕过它就得自己 clamp |
| **孤字换行** | 贪心折行导致末行只剩一个字 | `Ctx._balance()` 把字数均分 |
| **切词** | 日文没空格，均分把「音楽」劈成「音／楽」 | 断点吸附到助词/标点（は が を に で と も へ の、。），±3 字内找不到才均分 |
| **帧率不一致** | 素材 30fps 但按 25fps 渲染 → 音画字幕三错位 | 必须先 ffprobe 拿真实帧率 |
| **可变字重** | `set_variation_by_axes` 对静态字体抛异常 | A/B/C 静态字按覆盖率补偿，D 直接使用笔压场 |
| **Image.frombuffer** | 用错会得到全黑帧（成片没字幕） | 用 `Image.frombuffer("RGB", size, buf, "raw", "RGB", 0, 1)` |
| **DarkText 缺方法** | ttk 子类没转发 configure/cget 会崩 | `DarkText` 已实现 `__getattr__` 转发 |
| **pythonw 无控制台** | 子进程 tqdm 进度拿不到 | 子进程必须用 `python.exe -u`，不是 pythonw |
| **heredoc 吞反斜杠** | 用 bash heredoc 写含 `\r\n` 的 Python 会被转义吃掉 | 写补丁脚本用文件方式，别用 heredoc |
| **CI 小屏压窗** | GitHub runner 屏幕 1024×768，Tk 默认把窗口最大尺寸卡在屏内 → 自检 1240×980 被压成 1060×768，`数值输入框可见`/`日志区` 挂 | `verify_widgets` 先 `app.maxsize(max(1240,屏宽), max(980,屏高))` 再 `geometry` |

---

## 6. 旧版性能参考（1080p 25fps 实测，i5-13500H）

| 风格 | 每帧耗时 | 四分钟视频约 |
|---|---|---|
| A 横排 | 50~62 ms | 6~8 分钟 |
| B 斜排 | 50~62 ms | 6~8 分钟 |
| C 粒子 | 67 ms | 约 8 分钟 |
| D 手写 | 77 ms | 约 9 分钟 |

GUI 渲染走 **rawvideo 管道直接进 ffmpeg**，不落中间 PNG。

GPU 加速实测收益很小（逐帧 PIL 绘制是 CPU 瓶颈，且数据传输开销抵消），**不用往 GPU 方向优化**。

---

## 7. 可以优化的方向（按价值排序）

### 7.1 D 手写与排版（2026-12-15 已落地）

- `stroke._base` 用超采样和真实墨迹边界对齐 KanjiVG。注意 SVG 的 y 向下，字体轮廓才翻转。沿路径按弧长生成进度与压力，局部改变笔画宽度。纸纹固定，墨晕很轻。不要把 MinFilter 用在字形 alpha 上，40px、92px 会断笔。
- `stroke._links` 只给相邻近笔做字内牵丝，每字最多两处，`P["join"]=False` 可关闭。字间连接由独立参数 `P["cross_join"]` 控制。轮廓回退时笔顺为近似，复杂字的交点可能稍早显现。
- 跨字连笔默认开启，旧 GUI 工程和预设通过 `editor.validate_settings` 补为关闭，以保留字距。旧 CLI 配置需要原效果时手动指定 `cross_join: false`。只在含假名、笔势和距离合适的相邻字间择优，不跨空格、换行、标点和列，不连接纯汉字对。
- `stroke.pen_ends` 取真实墨迹的起收点与方向。`render._cross_plan` 缓存整句的选字、局部收紧量和曲线，`stroke.hairline` 按弧长显现牵丝。不要用整字包围盒的两个最近点代替起收笔。逐笔的两个字共享原有时间窗，前字、牵丝、后字按 43/14/43 分配。`_HandPreview` 按原尺寸选字，贴图时才缩小。
- 对照 `验收样张/跨字.png` 和 `牵丝过程.png`。透明样片 `跨字连笔_layer_4444.mov` 为 1920×1080、25fps、4 秒。旧 `手写96_layer_4444.mov` 可作关闭连笔的对照。
- D 的随机性固定到原句，整体偏移不改变字形。逐笔和整字淡入共用最终墨迹。手写字形缓存必须区分 weight、bold、颜色、shear、glow 等参数。使用 ShokakiSarari 96px，入场 3.1 秒、句长 4 秒可复看验收样片。
- `render._columns` 以安全区和原画布为准，从右往左分列。五种渲染模式都支持 `P["vertical"]`、`x`、`y`、`size`。没有完整的日文纵中横或 OpenType 竖排特性。
- `验收样张` 里有透明 PNG、五档对比、笔顺过程、竖排和透明 MOV。默认只交付透明字幕层，PNG 记得为间奏和偏移留下连续的空帧。

### 7.2 字体覆盖率

20 款字体，原 17 款的实测（2026-12）覆盖率差异很大：

- **汉字 158/158 全有**：`ShokakiSarari`（首选）、`Kouzan_Gyousho`、`Kouzan_Sousho`、`Yomogi`、`ZenKurenaido`、`KleeOne`、`KaiseiDecol`、`YuseiMagic`、`HachiMaruPop`、`NotoSerifSC-VF`
- **95%**：`Yosugara`（缺 僕戻影憶恋涙汗怖寂昇沈寝壊）
- **44%（汉字 0）**：`AoharuMarkerMini`、`SlacksideOne`——纯假名字体

缺字时走 `kana_fallback.py` 按读音转假名。用户的规矩是：**字体缺汉字一律转假名，不许混用第二种字体**。

**缺字检测不能只看有没有墨迹**（缺字会画豆腐方框），**也不能只信 cmap**（しょかき免费版有码位但轮廓为空，会静默吞字）。正确做法：渲染一个不存在的码位取豆腐指纹，逐字比位图。

### 7.3 出片速度

用户已接受 4 分钟视频约 8 分钟出片，**不是优先项**。如果真要优化，方向是分段并行（多进程各渲一段再拼接），不是 GPU。

### 7.4 点拍器

GUI 内用 `winmm` mci 播 wav（零依赖），提前量默认 0.15 秒。用的是用户的真实听感打点，比自动对齐歌词更准。

---

## 8. 用户偏好（影响设计决策）

- **质量优先**：宁可慢，要干净的结果。Overlap 8 这种设置他会主动选。
- **不要小作坊感**：界面要「专业大公司软件」的样子。已做深色主题 + 三栏布局，别退回默认 ttk 灰色。
- **会质疑和纠错**：说明他清楚自己要什么，纠正后按新目标重排即可，不用辩解。
- **自己动手点界面**：明确说过不希望 AI 接管他的鼠标键盘。

---

## 9. 文件格式速查

### GUI 歌词格式（宽松）

```
どうして君は笑わないで
雨の下、星を隠した @B @x=0.35 @y=0.65 @size=88
全て忘れていた、僕らしく振る舞う為に
```

一行一句，行尾可加 `@A`~`@D` 单独指定风格。前面写时间或用点拍器。左右与上下位置 0~1，字号 8~400。在左栏选中行，到右栏「本句」填写后点「应用到本句」，留空即恢复全局。整体偏移独立保存，正数推迟、负数提前，不改原打点。

### GUI 工程与预设

- `gui.App` 通过 `editor.EditorMixin` 提供 Ctrl+Z/Y、Ctrl+S/O、Ctrl+Shift+S、F1、F5、Alt+↑/↓。撤销管理歌词、样式和时间参数，360ms 合并，最多 80 步。键盘绑定要用 `self.lyric.text`，外层 DarkText 是 Frame。
- 工程为 `subtitle-studio/1` JSON，含 lyrics、params、video 和 output。视频只存路径，素材移走后需重选。打开新工程和关闭窗口检查未保存修改。预设保存在工具根目录 `presets.json`，只套用样式，保留歌词、偏移、点拍提前量和输出。
- `split_suffix` 同时供点拍和本行编辑使用。`parse_lyrics(..., offset=...)` 给每句附带 params，先合并单句再缩放。静帧、播放和导出都走 `prepare_segment` 及 `R.draw_segment`。即便全局风格为 A，@D 也要保留完整手写参数。
- GUI 工程文件用顶栏打开，下面的 CLI 配置给 render.py 用，不要混用。

### subs.json（CLI 用）

```json
{
  "fps": 25,
  "start": 0.0,
  "end": 30.0,
  "segments": [
    {"t0": 1.18, "dur": 3.0, "text": "どうして君は笑わないで", "style": "A"}
  ]
}
```

字段名是 `segments` + `t0` / `dur`，不是 `lines` + `t`。

### 输出

```
<名字>_preview.mp4       验收用，字幕烧好的（仅供看效果，不是交付物）
<名字>_layer_4444.mov    ProRes 4444，真 alpha 通道，这才是交付物
```

可选 PNG 序列、webm。

---

## 10. 先读什么

1. **`SKILL.md`** —— 完整技术文档，风格表、参数表、所有细节都在里面。这份协作规范只是索引。
2. `scripts/render.py` 的 `Ctx` 类和 `style_A` —— 看懂一个风格就懂全部。
3. `selftest.py` —— 看它测什么，就知道哪些行为是契约。

---

## 11. 一句话总结

**改 gui.py 大胆改，改 render.py 小心接口，改完必须跑 selftest，359 项及后续新增检查全部全绿。交付永远是透明层。**
