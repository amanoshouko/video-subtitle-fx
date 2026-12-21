# 在 Codex Cloud 上跑这个项目

本仓库（公开）可以直接接 **Codex Cloud**：给它一个任务，它在云端沙箱里改代码、跑测试、开 PR。
下面是把云端环境配到「能跑 selftest」的步骤。

## 1. 权限

仓库已公开。去 Codex 的云端设置（Connections / Repositories）里：
给 OpenAI 的 GitHub App 授权访问 `amanoshouko/video-subtitle-fx`。

## 2. 环境 Setup 脚本

在 Codex Cloud 的 Environment 设置里，把 `cloud_setup.sh` 的内容贴成 setup script：

```bash
sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg python3-tk xvfb
pip install -q -r requirements.txt
curl -fsSL -o /tmp/fonts.zip https://github.com/amanoshouko/video-subtitle-fx/releases/download/v0.1.0/fonts.zip
python3 -c "import zipfile; zipfile.ZipFile('/tmp/fonts.zip').extractall('.')"
```

（系统依赖是 ffmpeg / tkinter / xvfb；Python 依赖见 `requirements.txt`。
字体包 `fonts.zip`（67MB，22 个 ttf）是 v0.1.0 Release 的附件，setup 时下载并解压到 `assets/fonts/`。）

## 3. 验证命令（在云端跑）

```bash
# 完整验收（无头，需要 xvfb）
xvfb-run -a python selftest.py

# 只跑渲染核心 / 命令行工作流（不需要图形）
python scripts/render.py --config subs.json --out frames
python scripts/build.py --png frames --video input.mp4 --out out --name demo
```

## 4. 云端与 Windows 的差异

- **ffmpeg**：Windows 用随包 `ffmpeg.exe`；Linux 上 `find_tool()` 会退回 `FFMPEG` 环境变量或
  PATH 里的 `ffmpeg`（apt 装的那个带 libx264 就行）。
- **GUI**：云端没有显示器，`gui.py` 的窗口要靠 `xvfb-run` 才起得来；
  点拍器的 `winmm` 是 Windows 专属，Linux 上自动禁用，不影响其它功能。
- **路径**：代码里没有写死的 `F:\` 路径，都是相对项目根目录；
  `scripts/build.py` 里的 Windows 候选 ffmpeg 路径只是 fallback，Linux 上用不到。
