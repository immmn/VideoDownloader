"""Встановлювач Video Downloader: вікно в стилі програми — папка, ярлики, «Встановити».

Збирається в "Video Downloader Setup.exe" (build_installer.bat); exe самої програми
лежить усередині встановлювача.
"""

import json
import os
import subprocess
from pathlib import Path

import webview

import install
from paths import FROZEN, RES_DIR, VERSION
from winchrome import Chrome

# exe програми: у зібраному встановлювачі — вшитий, при запуску з коду — з dist
PAYLOAD = (RES_DIR / "payload" if FROZEN else Path(__file__).resolve().parent / "dist") / install.EXE
ICON = RES_DIR / "icon.ico"


class SetupApi:
    def __init__(self):
        self._window = None
        self._chrome = Chrome((520, 540))
        self._update = install.installed_dir()
        self._dir = self._update or install.DEFAULT_DIR
        self._exe = None

    def init(self):
        return {"dir": str(self._dir), "update": bool(self._update), "version": VERSION}

    def choose_dir(self):
        start = self._dir if self._dir.exists() else self._dir.parent
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(start))
        if res:
            self._dir = install.target_dir(res[0])
        return str(self._dir)

    def install(self, desktop, start_menu):
        error = install.check_dir(self._dir)
        if error:
            return {"error": error}
        try:
            self._exe = install.install(PAYLOAD, self._dir, desktop, start_menu, self._progress)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e) or e.__class__.__name__}
        return {"dir": str(self._dir), "update": bool(self._update)}

    def _progress(self, value, text):
        self._window.evaluate_js(f"progress({json.dumps(value)}, {json.dumps(text)})")

    def launch(self):
        # Обидва exe зібрані PyInstaller; без цього змінні середовища встановлювача
        # заважали б програмі розпакуватися
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen([self._exe], cwd=str(Path(self._exe).parent), env=env,
                         creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
        self._window.destroy()

    def win_minimize(self):
        self._window.minimize()

    def win_drag(self):
        self._chrome.drag()

    def win_close(self):
        self._window.destroy()


def main():
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VideoDownloader.Setup")
    page = (RES_DIR / "installer" / "setup.html").read_text(encoding="utf-8")
    style = (RES_DIR / "ui" / "style.css").read_text(encoding="utf-8")
    api = SetupApi()
    window = webview.create_window(
        "Встановлення Video Downloader", html=page.replace("/*STYLE*/", style), js_api=api,
        width=560, height=600, resizable=False, frameless=True, easy_drag=False,
        background_color="#e8dfd3", text_select=False,
    )
    api._window = window
    window.events.shown += lambda: api._chrome.attach(window.native.Handle.ToInt64())
    webview.start(icon=str(ICON) if ICON.exists() else None)


if __name__ == "__main__":
    main()
