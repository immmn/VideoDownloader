"""Video Downloader — відео та звук з YouTube, TikTok та інших сайтів у максимальній якості.

Вікно — pywebview (Edge WebView2), інтерфейс — ui/index.html. Цей файл — міст між
інтерфейсом і рушієм завантаження (downloader.py).
"""

import itertools
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import webview
from send2trash import send2trash

import cookies
import updater
from paths import DATA_DIR, FROZEN, RES_DIR
from winchrome import Chrome, tint_caption

updater.activate()  # до першого import yt_dlp: новіша завантажена версія має перевагу

from downloader import (  # noqa: E402
    AUDIO_FORMATS, AUTH, DEFAULT_OUT, MAX_RES, MODES, SSL_CTX,
    Cancelled, Downloader, Job, find_ffmpeg, find_js_runtimes, install_tool,
)

SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "history.json"
HISTORY_LIMIT = 1000
ICON = RES_DIR / "icon.ico"
UI = RES_DIR / "ui" / "index.html"
APP_ID = "VideoDownloader.App"  # щоб Windows показувала на панелі завдань нашу іконку, а не Python
URL_RE = re.compile(r"https?://[^\s\"'<>]+")
THEMES = ("Системна", "Світла", "Темна")
ACTIVE = ("waiting", "probing", "choose", "running")
MIN_SIZE = (940, 640)


def load_settings():
    defaults = {
        "out_dir": str(DEFAULT_OUT), "mode": MODES[0], "res": next(iter(MAX_RES)),
        "to_h264": True, "audio_fmt": next(iter(AUDIO_FORMATS)), "auth": "none",
        "playlist": False, "theme": "Системна",
        "parallel": 2, "subs": False, "subs_langs": "uk, en", "manual": False,
    }
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        defaults.update({k: v for k, v in saved.items() if k in defaults})
    except (OSError, ValueError):
        saved = {}
    # старі версії пам'ятали шлях до cookies.txt — переносимо файл у папку даних
    old = saved.get("cookie_file")
    if "auth" not in saved and old and Path(old).exists() and not cookies.COOKIE_FILE.exists():
        if "error" not in cookies.import_file(old):
            defaults["auth"] = "file"
    # значення, яких уже немає в списках, повертаємо до стандартних
    if defaults["mode"] not in MODES:
        defaults["mode"] = MODES[0]
    if defaults["res"] not in MAX_RES:
        defaults["res"] = next(iter(MAX_RES))
    if defaults["audio_fmt"] not in AUDIO_FORMATS:
        defaults["audio_fmt"] = next(iter(AUDIO_FORMATS))
    if defaults["theme"] not in THEMES:
        defaults["theme"] = "Системна"
    if not isinstance(defaults["parallel"], int) or not 1 <= defaults["parallel"] <= 4:
        defaults["parallel"] = 2
    # cookies.txt, покладений поруч із програмою, підхоплюється автоматично
    if cookies.auto_import() and defaults["auth"] == "none":
        defaults["auth"] = "file"
    if defaults["auth"] not in AUTH or (defaults["auth"] == "file" and not cookies.COOKIE_FILE.exists()):
        defaults["auth"] = "none"
    return defaults


def read_clipboard():
    """Текст із буфера обміну Windows (без Tk і pywin32)."""
    if os.name != "nt":
        return ""
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(ptr) if ptr else ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def ask_yes_no(title, text):
    """Системне вікно «Так / Ні» — працює навіть під час закриття програми."""
    import ctypes

    MB_YESNO, MB_ICONQUESTION, MB_TOPMOST, IDYES = 0x4, 0x20, 0x40000, 6
    return ctypes.windll.user32.MessageBoxW(None, text, title, MB_YESNO | MB_ICONQUESTION | MB_TOPMOST) == IDYES


class History:
    """Список завершених завантажень, що зберігається між запусками."""

    def __init__(self):
        self._lock = threading.Lock()
        try:
            self.items = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []

    def _save(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            HISTORY_FILE.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def add(self, job, summary):
        item = {
            "id": f"{time.time_ns()}", "url": job.url, "title": job.title or job.url,
            "meta": job.meta, "thumb": job.thumb, "path": job.path, "summary": summary,
            "audio": bool(job.settings.get("audio_fmt")), "date": time.strftime("%Y-%m-%d %H:%M"),
        }
        with self._lock:
            self.items.insert(0, item)
            del self.items[HISTORY_LIMIT:]
            self._save()
        return item

    def remove(self, item_id):
        with self._lock:
            self.items = [i for i in self.items if i["id"] != item_id]
            self._save()

    def clear(self):
        with self._lock:
            self.items = []
            self._save()

    def snapshot(self):
        with self._lock:
            return [{**i, "exists": bool(i.get("path")) and Path(i["path"]).exists()} for i in self.items]


class Api:
    """Методи, які викликає інтерфейс через window.pywebview.api.*"""

    def __init__(self):
        self._settings = load_settings()
        self._events = queue.Queue()
        self._downloader = Downloader(self._events, self._settings["parallel"], self._cookies_text)
        self._history = History()
        self._jobs = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._tools_cancel = None
        self._window = None
        self._last_clip = None
        self._chrome = Chrome(MIN_SIZE)

    # ---------- setup ----------
    def init(self):
        return {
            "settings": self._settings,
            "choices": {
                "modes": list(MODES), "res": list(MAX_RES), "audio": list(AUDIO_FORMATS),
                "themes": list(THEMES),
                "sites": {k: v[0] for k, v in cookies.SITES.items()},
            },
            "tools": self._tools_status(),
            "ytdlp": self._ytdlp_version(),  # версія, яка реально завантажена
            "history": self._history.snapshot(),
            "cookie_file": cookies.file_status(),
        }

    def _tools_status(self):
        return {"ffmpeg": bool(self._downloader.ffmpeg), "deno": bool(find_js_runtimes())}

    @staticmethod
    def _ytdlp_version():
        import yt_dlp.version
        return yt_dlp.version.__version__

    def save_settings(self, changes):
        changes = {k: v for k, v in (changes or {}).items() if k in self._settings}
        self._settings.update(changes)
        if "parallel" in changes:
            self._downloader.set_limit(self._settings["parallel"])
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(json.dumps(self._settings, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        return self._settings

    # ---------- events ----------
    def poll(self):
        """Події від рушія з часу останнього виклику; прогрес — лише останній на задачу."""
        out, progress = [], {}
        try:
            while True:
                kind, job_id, data = self._events.get_nowait()
                if kind == "progress":
                    progress[job_id] = data
                    continue
                if kind == "enqueue":
                    if data["urls"]:
                        self._add(data["urls"], data["settings"], out)
                    continue
                job = self._jobs.get(job_id)
                if kind == "state" and job:
                    if job.state == "cancelled" and data["state"] != "cancelled":
                        continue  # скасовано з інтерфейсу, поки подія була в черзі
                    if data["state"] == "done" and job.path:
                        data["history"] = self._history.add(job, data["text"])
                    if data["state"] != "running":
                        progress.pop(job_id, None)
                out.append({"kind": kind, "id": job_id, **data})
        except queue.Empty:
            pass
        out += [{"kind": "progress", "id": i, **d} for i, d in progress.items() if i in self._jobs]
        return out

    # ---------- queue ----------
    def add(self, text):
        urls = list(dict.fromkeys(URL_RE.findall(text or "")))
        if not urls:
            return {"error": "Не знайдено жодного посилання (має починатися з http:// або https://)."}
        s = dict(self._settings)
        s["audio_fmt"] = s["audio_fmt"] if s["mode"] == MODES[1] else None
        s["format"] = None
        self._add(urls, s, None)
        return {"added": len(urls)}

    def _add(self, urls, settings, out):
        """Створює задачі; out — список подій для poll (або None — тоді через чергу)."""
        batch = []
        with self._lock:
            for url in urls:
                job = Job(next(self._ids), url, dict(settings))
                self._jobs[job.id] = job
                batch.append(job)
        event = {"kind": "added", "jobs": [{"id": j.id, "url": j.url,
                                             "audio": bool(j.settings["audio_fmt"])} for j in batch]}
        if out is None:
            self._events.put(("added", None, {"jobs": event["jobs"]}))
        else:
            out.append(event)
        for job in batch:
            # ручний вибір якості — лише для окремих відео (не для плейлистів)
            if job.settings.get("manual") and not job.settings.get("playlist"):
                self._downloader.probe(job)
            else:
                self._downloader.submit(job)

    def choose(self, job_id, fmt):
        job = self._jobs.get(job_id)
        if job and job.state == "choose":
            self._downloader.choose(job, fmt)

    def cancel(self, job_id):
        job = self._jobs.get(job_id)
        if not job:
            return
        if job.state in ("waiting", "probing", "choose"):
            job.cancel.set()
            job.state = "cancelled"
            self._events.put(("state", job.id, {"state": "cancelled", "text": "Скасовано"}))
        elif job.state == "running":
            job.request_cancel()
            self._events.put(("progress", job.id, {"value": None, "text": "Скасування…"}))

    def cancel_all(self):
        for job in list(self._jobs.values()):
            if job.state in ACTIVE:
                self.cancel(job.id)

    def retry(self, job_id):
        job = self._jobs.pop(job_id, None)
        if job:
            self._add([job.url], {**job.settings, "format": None}, None)

    def remove(self, job_id):
        job = self._jobs.get(job_id)
        if job and job.state not in ACTIVE:
            self._jobs.pop(job_id, None)

    def clear_finished(self):
        for job_id, job in list(self._jobs.items()):
            if job.state not in ACTIVE:
                self._jobs.pop(job_id, None)

    # ---------- files ----------
    def open_path(self, path):
        if path and Path(path).exists():
            os.startfile(path)
            return True
        return False

    def reveal(self, path):
        if path and Path(path).exists():
            subprocess.Popen(["explorer", "/select,", str(Path(path))])
            return True
        return False

    def trash(self, path):
        """Переміщує файл у Кошик (можна відновити)."""
        try:
            if path and Path(path).exists():
                send2trash(str(Path(path)))
            return {"ok": True}
        except OSError as e:
            return {"error": str(e)}

    def open_dir(self):
        Path(self._settings["out_dir"]).mkdir(parents=True, exist_ok=True)
        os.startfile(self._settings["out_dir"])

    def choose_dir(self):
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=self._settings["out_dir"])
        if res:
            self.save_settings({"out_dir": str(Path(res[0]))})
        return self._settings["out_dir"]

    def open_url(self, url):
        if str(url).startswith("https://"):
            os.startfile(url)

    # ---------- вхід у акаунт ----------
    def _cookies_text(self, auth):
        """Текст cookies.txt для yt-dlp (викликає рушій перед кожним завантаженням)."""
        try:
            if auth == "file":
                return cookies.COOKIE_FILE.read_text(encoding="utf-8", errors="replace")
            if auth == "account":
                return cookies.to_text(cookies.export_webview(self._window))
        except Exception:  # noqa: BLE001 — без cookies сайт усе одно може віддати відео
            return None
        return None

    def account_status(self):
        """На які сайти виконано вхід у вбудованому вікні."""
        try:
            found = cookies.export_webview(self._window)
        except Exception:  # noqa: BLE001
            return {}
        return cookies.logged_in([(c["domain"].lstrip(".").lower(), c["name"]) for c in found])

    def account_login(self, site, dark=False):
        """Відкриває сторінку входу в окремому вікні; після закриття — подія "account"."""
        name, url, _, _ = cookies.SITES[site]
        bg, fg = ("#1c1815", "#f3ece4") if dark else ("#e8dfd3", "#1b1714")
        win = webview.create_window(f"Вхід — {name}", url, width=1000, height=760, background_color=bg)
        win.events.shown += lambda: tint_caption(win.native.Handle.ToInt64(), bg, fg)

        def closed():
            threading.Thread(
                target=lambda: self._events.put(("account", None, {"status": self.account_status()})),
                daemon=True).start()

        win.events.closed += closed

    def account_logout(self):
        self._window.clear_cookies()
        return self.account_status()

    def cookies_status(self):
        return cookies.file_status()

    def cookies_pick(self):
        res = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("cookies.txt (*.txt)", "Усі файли (*.*)"))
        if not res:
            return None
        return self._cookies_imported(cookies.import_file(res[0]))

    def cookies_import_text(self, text):
        return self._cookies_imported(cookies.import_text(text or ""))

    def _cookies_imported(self, status):
        if "error" not in status:
            self.save_settings({"auth": "file"})
        return status

    def cookies_remove(self):
        cookies.remove_file()
        if self._settings["auth"] == "file":
            self.save_settings({"auth": "none"})
        return self._settings

    def clipboard_urls(self):
        """Посилання з буфера обміну, якщо їх скопіювали після останньої перевірки."""
        try:
            clip = read_clipboard()
        except OSError:
            return ""
        if clip == self._last_clip:
            return ""
        self._last_clip = clip
        return " ".join(dict.fromkeys(URL_RE.findall(clip)))

    def paste(self):
        clip = read_clipboard()
        self._last_clip = clip
        return " ".join(dict.fromkeys(URL_RE.findall(clip))) or clip.strip()

    # ---------- history ----------
    def history_list(self):
        return self._history.snapshot()

    def history_remove(self, item_id):
        self._history.remove(item_id)

    def history_clear(self):
        self._history.clear()

    # ---------- ffmpeg і Deno ----------
    def tools_install(self):
        """Докачує відсутні ffmpeg і JS-рушій (Deno) у фоні; прогрес — подіями "tools"."""
        if self._tools_cancel:
            return
        missing = [name for name, ok in self._tools_status().items() if not ok]
        if not missing:
            return
        self._tools_cancel = cancel = threading.Event()

        def report(value, text):
            self._events.put(("tools", None, {"value": value, "text": text}))

        def work():
            try:
                for name in missing:
                    install_tool(name, cancel, report)
                    self._downloader.ffmpeg = find_ffmpeg()
                self._events.put(("tools", None, {"done": self._tools_status()}))
            except Cancelled:
                self._events.put(("tools", None, {"error": "Завантаження компонентів скасовано",
                                                  "status": self._tools_status()}))
            except Exception as e:  # noqa: BLE001
                self._events.put(("tools", None, {"error": f"Не вдалося завантажити компоненти: {e}",
                                                  "status": self._tools_status()}))
            finally:
                self._tools_cancel = None

        threading.Thread(target=work, daemon=True).start()

    def tools_stop(self):
        if self._tools_cancel:
            self._tools_cancel.set()

    def check_updates(self):
        """Переносний exe: раз на добу качає свіжий yt-dlp (діє після перезапуску)."""
        def work():
            try:
                updated = updater.check(SSL_CTX)
            except Exception:  # noqa: BLE001 — немає інтернету тощо: спробуємо наступного разу
                return
            if updated:
                self._events.put(("update", None, {"text": "Завантажено оновлення: " + ", ".join(updated)
                                                   + ". Діятиме після перезапуску програми."}))

        threading.Thread(target=work, daemon=True).start()

    # ---------- власний заголовок вікна ----------
    def win_minimize(self):
        self._window.minimize()

    def win_toggle_maximize(self):
        return self._chrome.toggle_maximize()

    def win_drag(self):
        return self._chrome.drag()

    def win_resize(self, edge):
        self._chrome.resize(edge)

    def win_close(self):
        self._window.destroy()

    # ---------- closing ----------
    def on_closing(self):
        active = [j for j in self._jobs.values() if j.state in ACTIVE]
        if active and not ask_yes_no(
            "Video Downloader", f"Ще не завершено завантажень: {len(active)}.\nСкасувати їх і вийти?"
        ):
            return False
        for job in active:
            job.request_cancel()
        if self._tools_cancel:
            self._tools_cancel.set()
        return True


def hide_console():
    """Ховає консольне вікно, з якого запущено програму (run.bat передає --hide-console)."""
    if os.name != "nt":
        return
    import ctypes

    hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 0)


def is_dark(theme):
    """Чи буде тема темною; для «Системна» — як у налаштуваннях Windows."""
    if theme != "Системна":
        return theme == "Темна"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def free_port():
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    if "--uninstall" in sys.argv and FROZEN:
        # кнопка «Видалити» в «Параметри → Програми» (запис створює встановлювач)
        import install

        install.uninstall(lambda text: ask_yes_no("Видалення Video Downloader", text))
        return
    if os.name == "nt":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    api = Api()
    dark = is_dark(api._settings["theme"])
    # тема — у #фрагменті адреси: сторінка знає її ще до першого кадру (без світлого спалаху)
    window = webview.create_window(
        "Video Downloader", str(UI) + ("#dark" if dark else ""), js_api=api,
        width=1180, height=800, min_size=MIN_SIZE,
        background_color="#1c1815" if dark else "#e8dfd3", text_select=False,
        frameless=True, easy_drag=False,  # заголовок і кнопки вікна малює інтерфейс
    )
    api._window = window
    window.events.closing += api.on_closing
    window.events.shown += lambda: api._chrome.attach(window.native.Handle.ToInt64())
    on_start = hide_console if "--hide-console" in sys.argv else None
    # Не приватний режим: вхід у вікні «Вхід у акаунт» зберігається між запусками.
    # Порт — випадковий вільний: стандартний фіксований заважав би двом копіям програми.
    webview.start(on_start, icon=str(ICON) if ICON.exists() else None, debug="--debug" in sys.argv,
                  private_mode=False, storage_path=str(DATA_DIR / "browser"), http_port=free_port())
    if "--update-on-exit" in sys.argv and not FROZEN:
        # Запуск з ярлика «Пуску»: оновлюємо yt-dlp тихо після закриття вікна
        # (не під час роботи — підміна файлів yt-dlp на ходу може його зламати)
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp[default,curl-cffi]"],
            capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


if __name__ == "__main__":
    main()
