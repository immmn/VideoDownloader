"""Створює ярлик «Video Downloader» у меню «Пуск» (і, з --desktop, на робочому столі).

Запускайте заново, якщо перенесли папку програми:
    venv\\Scripts\\python.exe create_shortcut.py [--desktop]
"""

import os
import sys
from pathlib import Path

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon

APP_DIR = Path(__file__).resolve().parent
NAME = "Video Downloader"
APP_ID = "VideoDownloader.App"  # той самий, що в app.py — щоб вікно групувалося з ярликом


def create(folder):
    lnk = Path(folder) / f"{NAME}.lnk"
    exe = APP_DIR / f"{NAME}.exe"  # запускач, збирається build_exe.bat
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                      shell.IID_IShellLink)
    # Ярлик має вести на .exe: ярлики на .bat Windows не показує в «Пуску»
    if exe.exists():
        link.SetPath(str(exe))
    else:
        link.SetPath(str(APP_DIR / "venv" / "Scripts" / "pythonw.exe"))
        link.SetArguments('"app.py" --update-on-exit')
    link.SetWorkingDirectory(str(APP_DIR))
    link.SetIconLocation(str(APP_DIR / "icon.ico"), 0)
    link.SetDescription("Завантаження відео та звуку з YouTube, TikTok та інших сайтів")
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
    store.Commit()
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(lnk), 0)
    return lnk


if __name__ == "__main__":
    print("Створено:", create(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, None, 0)))
    if "--desktop" in sys.argv:
        print("Створено:", create(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, None, 0)))
