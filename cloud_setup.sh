#!/usr/bin/env bash
# Codex Cloud（Linux 容器）环境 setup 脚本。
# 在 Codex 云端设置 → Environment → Setup script 里贴这个文件的全部内容即可。
set -euo pipefail

# 系统依赖：ffmpeg（渲染/合成/探测）、tkinter（GUI 自检需要）、xvfb（无头跑窗口测试）
if command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq ffmpeg python3-tk xvfb
fi

# Python 依赖
pip install -q -r requirements.txt

# 字体：Release 附件 fonts.zip -> assets/fonts/（22 个字体 + OFL 授权文本）
curl -fsSL -o /tmp/fonts.zip https://github.com/amanoshouko/video-subtitle-fx/releases/download/v0.1.0/fonts.zip
python3 -c "import zipfile; zipfile.ZipFile('/tmp/fonts.zip').extractall('.')"

