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
APP_ID = "Amanoshouko.SubtitleStudio"


def register_shortcut(path):
    """给 .lnk 和运行窗口设置相同的任务栏身份，并只刷新这个快捷方式。"""
    import ctypes as c
    from uuid import UUID

    ole = c.OleDLL("ole32")
    shell = c.OleDLL("shell32")
    ole.CoInitialize(None)
    store = c.c_void_p()
    try:
        # IPropertyStore，GPS_READWRITE。属性键为 PKEY_AppUserModel_ID。
        iid = UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le
        shell.SHGetPropertyStoreFromParsingName(path, None, 2, iid, c.byref(store))
        key = UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le + (5).to_bytes(4,"little")
        # VT_LPWSTR 的字符串在 SetValue 期间由 Python 持有。
        class StringVariant(c.Structure):
            _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort*3),
                        ("text", c.c_wchar_p), ("padding", c.c_void_p)]
        value = StringVariant(vt=31, text=APP_ID)
        set_value = c.WINFUNCTYPE(c.HRESULT,c.c_void_p,c.c_void_p)(6,"SetValue")
        commit = c.WINFUNCTYPE(c.HRESULT)(7,"Commit")
        set_value(store,key,c.byref(value))
        commit(store)
    finally:
        if store:
            c.WINFUNCTYPE(c.c_ulong)(2,"Release")(store)
        ole.CoUninitialize()
    c.windll.shell32.SHChangeNotify(0x2000,0x1005,path,None)  # UPDATEITEM, PATHW | FLUSH


def main():
    if not os.path.exists(PYW):
        print("找不到 python\\pythonw.exe，压缩包可能没解压完整。")
        return 1
    if not os.path.exists(GUI):
        print("找不到 gui.py，同上。")
        return 1

    ps = (
        "$ErrorActionPreference='Stop';"
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$ws = New-Object -ComObject WScript.Shell;"
        "$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) '字幕工具.lnk';"
        "$s = $ws.CreateShortcut($lnk);"
        "$s.TargetPath = $env:SUBTITLE_EXE;"
        "$s.Arguments = '\"' + $env:SUBTITLE_GUI + '\"';"
        "$s.WorkingDirectory = $env:SUBTITLE_DIR;"
        + ("$s.IconLocation = $env:SUBTITLE_ICON + ',0';" if os.path.exists(ICO) else "")
        + "$s.Description = '视频歌词字幕层工具';"
        "$s.Save();"
        "Write-Output $lnk"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, encoding="utf-8-sig", errors="replace",
                       env=dict(os.environ,SUBTITLE_EXE=PYW,SUBTITLE_GUI=GUI,
                                SUBTITLE_DIR=HERE,SUBTITLE_ICON=ICO))
    out = (r.stdout or "").strip()
    if r.returncode == 0 and out:
        register_shortcut(out)
        print("桌面快捷方式已创建：")
        print("   ", out)
        return 0
    print("创建失败：", (r.stderr or out or "PowerShell 没返回结果")[-400:])
    return 1


if __name__ == "__main__":
    sys.exit(main())
