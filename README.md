# 视频特效歌词字幕工具 · video-subtitle-fx

把歌词做成**带 alpha 通道的透明字幕层**（ProRes 4444 / PNG 序列 / WebM），
拖进 Premiere / 达芬奇 / 剪映叠在视频上就行。

**不烧片** —— 默认只交付透明层，字幕的时机、字号、颜色都还能在剪辑里调。

![工作台](界面设计/组合工作台.png)

![风格库](界面设计/风格库实机.png)

## 功能

- **5 种动效风格**：`A` 横排淡入 · `B` 斜排滑入 · `C` 粒子聚字 · `D` 手写体（逐笔书写）· `M` 现代排版
- **手写体**：用 KanjiVG 真笔顺（6697 字）逐笔「写」出来，跨字连笔、笔压、干笔/清墨、柔光
- **风格库**（Ctrl+G）有 12 张卡片、10 类风格。悬停看动画，单击套用，Ctrl+Z 整组撤销
- **手写工作台**：日记 / 夏日 / 情绪 三种笔迹，字重、幅度、字距、倾斜、不透明度可调
- **时间轴**：拖字幕块两端改起止时间，拖中间平移。可在播放头添加字幕，删除后保留时间空档。支持 Ctrl 增减选区、Shift 连选和框选。
- **逐句和批量编辑**：点选字幕后，右侧「本句」使用完整风格库和单句参数。「工程样式」管理整首歌默认值，旧工程的行尾标记仍可用。
- **缺字处理**：字体没某个汉字 → 按读音转同字体平假名（不混用第二种字体），可关
- **实时预览**：边播边看 25fps 渲染结果
- **工程与预设**：Ctrl+S 存工程（JSON），Ctrl+O 打开，Ctrl+Z / Ctrl+Y 撤销重做；可保存样式预设
- **自检**：`selftest.py` 验收脚本，出片前还能跑 `scripts/check.py` 查出画/空帧/贴边
- **导出格式**：ProRes 4444（默认，真 alpha）· PNG 序列 · WebM · H.264 预览（烧好用来看效果）

## 盗作 Live

在时间轴选中字幕后，可在「本句」选择主歌或副歌并调整这句的参数。需要同时更新引用同一套样式的其他句子时，点击「编辑共享主歌样式」或「编辑共享副歌样式」。点击「设为独立」可将当前生效的视觉参数保存到本句。数值输入按 Enter 或离开输入框生效，右键参数可恢复该项的样式值。

按 Ctrl+G 套用任一张「盗作 Live」卡片。右侧的「主歌」「副歌」按钮切换全局风格，各自记住字体、字号、颜色、位置和动效。没有标记的行跟随全局风格。在「本句」里指定风格或在行尾写 `@主歌`、`@副歌`，这句就始终使用对应面板的设置。单句的 `@x`、`@y` 和 `@size` 优先。

切换时自动记住两套参数。Ctrl+S 将它们一起保存进工程，使用「存为预设」可在其他工程复用。旧工程没有保存的参数会使用默认值。

```text
[00:00.00] 夜が明ける\n窓の向こう
[00:03.20] まだ夢の中
[00:06.00] 光影 @副歌 @拍=0.32
[00:07.00] 音 @副歌
[00:07.45] 空 @副歌
```

- 主歌可调打字和退格时长、整句最短停留时间、光标粗细及闪烁频率。粗细设为 0 隐藏光标，频率设为 0 常亮。短句会按比例缩短打字和退格时间。用 `\n` 保留前几行。
- 副歌每次显示一个大字，字号按画面短边计算，默认 72%。可选硬切、闪现、淡入、冲击放大。选「柔光」可调发光强度和范围。
- **整句均分**按句长切字，空格和换行不占拍。**固定间隔**可设为 0.05～2 秒，短句自动加快，末字保留到句尾。
- **逐字打点**需要带音轨的视频。选中副歌行，点「点拍本句」，随音乐按空格，Backspace 撤回一字，Esc 结束。首字使用行首时间，后续字按相对秒数记录。上例中「光」在 6 秒出现，「影」在 6.32 秒出现。可以手填 `@拍=0.25,0.61`，移动整句后字间节奏不变。未打点的部分均分剩余时间。

## 运行

Windows 10/11 64 位。这个仓库里只有**代码和文档**，下面这些大件不打进 git：

| 需要的东西 | 放哪 | 说明 |
|---|---|---|
| 内置 Python 3.11.5（embeddable + tkinter + Pillow/numpy/pykakasi/fontTools） | `python\` | 便携运行用，约 135 MB |
| `ffmpeg.exe`（带 libx264） | 根目录 | 约 66 MB |
| 字体（23 个 ttf，含 OFL 授权文本） | `assets\fonts\` | 约 120 MB |

如果你拿到的是**完整便携包**（含上面三样）：解压后双击 `字幕工具.bat` 就能用，不用装任何东西。

如果只 clone 了这个仓库：用系统装好的 Python 3.11 + `pip install Pillow numpy pykakasi fonttools`，
配好 `ffmpeg.exe` 和 `assets/fonts/`，然后 `python gui.py` 即可。

## 命令行用法（批量渲染）

```bash
# 1) 渲染 PNG 帧序列
python scripts/render.py --config subs.json --out frames

# 2) 把帧序列和视频合成输出（透明层 + 预览）
python scripts/build.py --png frames --video input.mp4 --out out --name mysong
```

渲染片段的 `start` 大于 0 时，给第二条命令传入 `--offset`（与 `start` 相同）。MP4 预览会从素材的该位置起剪，透明层从渲染片段的第 1 帧开始。

`subs.json` 示例（CLI 用；GUI 用的是另一套更宽松的歌词文本）：

```json
{
  "fps": 25,
  "start": 0.0,
  "end": 30.0,
  "segments": [
    {"t0": 1.05, "dur": 1.7, "text": "不论如何思考都不会明白", "style": "D"}
  ]
}
```

## 自检

```bash
python selftest.py          # 验收（Windows 当前 239 项），改完代码必跑
python gui.py --smoke       # 只测能不能建窗口
python gui.py --selftest    # 跑一遍完整出片管线
```

## 目录结构

```
gui.py            图形界面（tkinter，三栏深色主题）
studio.py         工作台（风格库 / 手写工作台）
editor.py         歌词编辑器
timeline.py       时间轴
gallery.py        风格卡片
style_bank.py     风格库定义
theme.py          深色主题
selftest.py       验收脚本
scripts/
  render.py       渲染核心：style_A/B/C/D/M
  stroke.py       逐笔书写（KanjiVG 笔顺 + 字体轮廓）
  build.py        帧序列 + 视频 → ProRes 4444 / 预览
  check.py        出画 / 空帧 / 安全边距检查
  kana_fallback.py 字体缺汉字 → 按读音转假名
  trace.py        手写照片 → 透明 PNG
  composition.py  合成工具
  moonlight.py    月光 Live 手写字库
assets/
  kanjivg.json.gz 6697 字笔顺数据
  moonlight.npz   月光 Live 字形数据
  fonts/          字体（不进仓库）
SKILL.md          完整技术文档（44KB，参数 / 坑 / 实测数据）
AGENTS.md         多 Agent 协作规范（铁律 / 代码地图 / 约定 / 已知坑）
```

## 字体

`assets/fonts/` 里的字体多数来自公开来源（しょかき、衡山毛筆、Yomogi、Klee One、Noto、
霞鹜文楷、WDXL Lubrifont 等），随字体附有 `*-OFL.txt` 授权文本时请一并保留。
字体包 `fonts.zip` 作为 [v0.1.0 Release 附件](https://github.com/amanoshouko/video-subtitle-fx/releases/download/v0.1.0/fonts.zip) 提供，
解压到 `assets/fonts/` 即可；`cloud_setup.sh` 会自动下载并解压。

云端跑法见 [CLOUD.md](CLOUD.md)。

## 文档

- `SKILL.md` —— 完整技术文档（风格、参数、字体覆盖率、踩过的坑）
- `AGENTS.md` —— 多 Agent 协作规范（接手改代码前先读：铁律 / 约定 / 代码地图 / 已知坑）
- `使用说明.txt` —— 给最终用户的操作说明

## 许可

项目代码以 [MIT License](LICENSE) 发布。`assets/kanjivg.json.gz` 是 KanjiVG 的笔顺数据，
遵循 CC BY-SA 3.0，详见[数据出处与许可](assets/KanjiVG-LICENSE.md)。
`assets/fonts/` 中的字体各自遵循其附带授权（多数为 SIL OFL），分发时请一并保留授权文本。
