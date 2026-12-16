# -*- coding: utf-8 -*-
"""在桌面生成「字幕工具」快捷方式，指向项目自带的 Python。

换机器 / 解压到别的位置后，双击同目录的「创建快捷方式.bat」跑一次就行。
用 Python 拼路径再交给 PowerShell，避免 bat 里那堆引号转义出错。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PYW = os.path.join(HERE, "python", "pythonw.exe")
GUI = os.path.join(HERE, "gui.py")
ICO = os.path.join(HERE, "icon.ico")


def main():
    if not os.path.exists(PYW):
        print("找不到 python\\pythonw.exe，压缩包可能没解压完整。")
        return 1
    if not os.path.exists(GUI):
        print("找不到 gui.py，同上。")
        return 1

    ps = (
        "$ws = New-Object -ComObject WScript.Shell;"
        "$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) '字幕工具.lnk';"
        "$s = $ws.CreateShortcut($lnk);"
        f"$s.TargetPath = '{PYW}';"
        f"$s.Arguments = '\"{GUI}\"';"
        f"$s.WorkingDirectory = '{HERE}';"
        + (f"$s.IconLocation = '{ICO},0';" if os.path.exists(ICO) else "")
        + "$s.Description = '视频歌词字幕层工具';"
        "$s.Save();"
        "Write-Output $lnk"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, errors="replace")
    out = (r.stdout or "").strip()
    if r.returncode == 0 and out:
        print("桌面快捷方式已创建：")
        print("   ", out)
        return 0
    print("创建失败：", (r.stderr or out or "PowerShell 没返回结果")[-400:])
    return 1


if __name__ == "__main__":
    sys.exit(main())
