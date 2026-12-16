# 视频特效歌词字幕工具 · video-subtitle-fx

把歌词做成**带 alpha 通道的透明字幕层**（ProRes 4444 / PNG 序列 / WebM），
拖进 Premiere / 达芬奇 / 剪映叠在视频上就行。

**不烧片** —— 默认只交付透明层，字幕的时机、字号、颜色都还能在剪辑里调。

![工作台](界面设计/组合工作台.png)

![风格库](界面设计/风格库实机.png)

## 功能

- **5 种动效风格**：`A` 横排淡入 · `B` 斜排滑入 · `C` 粒子聚字 · `D` 手写体（逐笔书写）· `M` 现代排版
- **手写体**：用 KanjiVG 真笔顺（6697 字）逐笔「写」出来，跨字连笔、笔压、干笔/清墨、柔光
- **风格库**（Ctrl+G）：9 张卡片 / 7 类风格，悬停看动画，单击套用，Ctrl+Z 整组撤销
- **手写工作台**：日记 / 夏日 / 情绪 三种笔迹，字重、幅度、字距、倾斜、不透明度可调
- **时间轴**：点拍器打点（带提前量）、整体时间偏移、每句 `@x= @y= @size=` 单独排版
- **逐句**：`@A`~`@D` 换风格；行尾标记；竖排（縦書き）
- **缺字处理**：字体没某个汉字 → 按读音转同字体平假名（不混用第二种字体），可关
- **实时预览**：边播边看 25fps 渲染结果
- **工程与预设**：Ctrl+S 存工程（JSON），Ctrl+O 打开，Ctrl+Z / Ctrl+Y 撤销重做；可保存样式预设
- **自检**：`selftest.py` 验收脚本，出片前还能跑 `scripts/check.py` 查出画/空帧/贴边
- **导出格式**：ProRes 4444（默认，真 alpha）· PNG 序列 · WebM · H.264 预览（烧好用来看效果）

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
python selftest.py          # 验收（当前 100+ 项），改完代码必跑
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
assets/
  kanjivg.json.gz 6697 字笔顺数据
  fonts/          字体（不进仓库）
SKILL.md          完整技术文档（44KB，参数 / 坑 / 实测数据）
HANDOVER_给Codex.md  交接文档（代码地图 / 约定）
```

## 字体

`assets/fonts/` 里的字体多数来自公开来源（しょかき、衡山毛筆、Yomogi、Klee One、Noto、
霞鹜文楷、WDXL Lubrifont 等），随字体附有 `*-OFL.txt` 授权文本时请一并保留。
字体在仓库里打包为 `assets/fonts.zip`；`cloud_setup.sh` 会解压到 `assets/fonts/`。

云端跑法见 [CLOUD.md](CLOUD.md)。

## 文档

- `SKILL.md` —— 完整技术文档（风格、参数、字体覆盖率、踩过的坑）
- `HANDOVER_给Codex.md` —— 给接手开发者的交接文档
- `使用说明.txt` —— 给最终用户的操作说明
