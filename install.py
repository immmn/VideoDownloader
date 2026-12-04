"""Встановлення і видалення Video Downloader (для setup.py і для app.py --uninstall).

Встановлення — лише для поточного користувача, без прав адміністратора: програма
тримає налаштування в папці поруч із собою, тож папка має бути доступна для запису.
"""

import base64
import os
import subprocess
import sys
import winreg
from pathlib import Path

from paths import VERSION

NAME = "Video Downloader"
EXE = NAME + ".exe"
DATA = "VideoDownloader_data"
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoDownloader"
DEFAULT_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / NAME
START_MENU = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs" / (NAME + ".lnk")
NO_WINDOW = subprocess.CREATE_NO_WINDOW


def _desktop():
    """Справжня папка робочого стола (може бути перенесена в OneDrive)."""
    import ctypes

    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)  # CSIDL_DESKTOPDIRECTORY
    return Path(buf.value) / (NAME + ".lnk")


def _powershell(script, wait=True):
    """PowerShell з -EncodedCommand: шляхи з кирилицею і пробілами доходять без спотворень."""
    cmd = ["powershell", "-NoProfile", "-NonInteractive",
           "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()]
    if wait:
        subprocess.run(cmd, creationflags=NO_WINDOW, timeout=60, check=True, capture_output=True)
    else:
        # прихована консоль; з DETACHED_PROCESS PowerShell не запускається
        subprocess.Popen(cmd, creationflags=NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)


def _ps(s):
    return "'" + str(s).replace("'", "''") + "'"


def make_shortcut(lnk, target):
    _powershell(
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({_ps(lnk)});"
        f"$s.TargetPath = {_ps(target)}; $s.WorkingDirectory = {_ps(Path(target).parent)};"
        f"$s.IconLocation = {_ps(str(target) + ',0')}; $s.Description = 'Завантаження відео та звуку';"
        "$s.Save()")


def installed_dir():
    """Папка вже встановленої програми або None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as key:
            folder = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
        return folder if (folder / EXE).exists() else None
    except OSError:
        return None


def target_dir(chosen):
    """Програма завжди отримує власну папку: «D:/Programs» → «D:/Programs/Video Downloader»."""
    chosen = Path(chosen)
    return chosen if chosen.name.lower() == NAME.lower() else chosen / NAME


def check_dir(folder):
    """Текст помилки, якщо в папку не можна встановити, інакше None."""
    folder = Path(folder)
    probe = folder
    while not probe.exists():
        probe = probe.parent
    try:
        test = probe / ".vd_write_test"
        test.write_bytes(b"")
        test.unlink()
    except OSError:
        return ("У цю папку не можна записувати без прав адміністратора (наприклад, Program Files). "
                "Виберіть папку у своєму профілі або на іншому диску.")
    return None


def install(payload, chosen, desktop, start_menu, progress):
    """Копіює exe, створює ярлики і запис у «Програми». progress(частка 0..1, текст)."""
    folder = target_dir(chosen)
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / EXE
    tmp = folder / (EXE + ".part")
    total = Path(payload).stat().st_size
    done = 0
    progress(0, "Копіювання файлів…")
    with open(payload, "rb") as src, open(tmp, "wb") as dst:
        while chunk := src.read(1 << 20):
            dst.write(chunk)
            done += len(chunk)
            progress(0.85 * done / total, "Копіювання файлів…")
    try:
        os.replace(tmp, exe)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Video Downloader зараз відкрито. Закрийте програму і спробуйте ще раз.") from None

    progress(0.9, "Створення ярликів…")
    for lnk, wanted in ((START_MENU, start_menu), (_desktop(), desktop)):
        if wanted:
            make_shortcut(lnk, exe)
        else:
            lnk.unlink(missing_ok=True)

    progress(0.97, "Реєстрація в «Програмах»…")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as key:
        for name, value in {
            "DisplayName": NAME, "DisplayVersion": VERSION, "Publisher": NAME,
            "DisplayIcon": f"{exe},0", "InstallLocation": str(folder),
            "UninstallString": f'"{exe}" --uninstall', "QuietUninstallString": f'"{exe}" --uninstall',
        }.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, total // 1024)
        for flag in ("NoModify", "NoRepair"):
            winreg.SetValueEx(key, flag, 0, winreg.REG_DWORD, 1)
    progress(1, "Готово")
    return str(exe)


def other_instances_running():
    """Чи запущена ще одна копія програми (крім цього процесу і його запускача)."""
    exe = Path(sys.executable).name
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh", "/fi", f"imagename eq {exe}"],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    # exe з PyInstaller — це два процеси: запускач і сама програма
    return out.lower().count(exe.lower()) > 2


def uninstall(ask):
    """Видаляє встановлену програму. ask(текст) → True/False (вікно «Так / Ні»)."""
    folder = Path(sys.executable).resolve().parent
    if not ask(f"Видалити {NAME} з цього комп'ютера?"):
        return
    while other_instances_running():
        if not ask(f"{NAME} зараз відкрито. Закрийте програму і натисніть «Так», щоб продовжити."):
            return
    keep_data = not ask("Видалити також налаштування, історію завантажень і вхід в акаунти?\n\n"
                        "Самі завантажені відео залишаться на місці.")
    for lnk in (START_MENU, _desktop()):
        lnk.unlink(missing_ok=True)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REG_KEY)
    except OSError:
        pass
    # exe не може видалити сам себе, поки працює, — це робить окремий процес після виходу.
    # Видаляємо лише свої файли, а папку — тільки якщо вона порожня.
    data = "" if keep_data else (
        f"Remove-Item -LiteralPath {_ps(folder / DATA)} -Recurse -Force -ErrorAction SilentlyContinue;")
    _powershell(
        f"$exe = {_ps(folder / EXE)};"
        "for ($i = 0; $i -lt 30; $i++) { Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue;"
        " if (-not (Test-Path -LiteralPath $exe)) { break }; Start-Sleep -Seconds 1 };"
        f"{data}"
        f"$dir = {_ps(folder)};"
        "if (-not (Get-ChildItem -LiteralPath $dir -Force)) { Remove-Item -LiteralPath $dir }",
        wait=False)
