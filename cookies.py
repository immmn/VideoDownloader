"""Вхід у акаунт для yt-dlp: cookies з вбудованого вікна входу або з файлу cookies.txt.

Браузери Chrome / Edge / Brave / Opera шифрують свої cookies від інших програм, тому
читати їх напряму ненадійно. Натомість:
  • «Акаунт» — людина входить на сайт у вікні самої програми (WebView2), а перед кожним
    завантаженням програма бере звідти свіжі cookies;
  • «Файл» — cookies.txt, експортований розширенням браузера; програма зберігає його копію
    у своїй папці даних.
"""

import shutil
import threading
import time
from pathlib import Path

from paths import APP_DIR, DATA_DIR

COOKIE_FILE = DATA_DIR / "cookies.txt"
# Сайти, на які можна увійти з програми: ключ → (назва, сторінка входу, домен, cookie сесії)
SITES = {
    "youtube": ("YouTube", "https://accounts.google.com/ServiceLogin?service=youtube"
                "&continue=https%3A%2F%2Fwww.youtube.com%2F", "youtube.com", ("SID", "__Secure-3PSID")),
    "tiktok": ("TikTok", "https://www.tiktok.com/login", "tiktok.com", ("sessionid",)),
    "instagram": ("Instagram", "https://www.instagram.com/accounts/login/", "instagram.com", ("sessionid",)),
    "facebook": ("Facebook", "https://www.facebook.com/login", "facebook.com", ("c_user",)),
    "x": ("X (Twitter)", "https://x.com/i/flow/login", "x.com", ("auth_token",)),
}
HEADER = "# Netscape HTTP Cookie File\n"


# ---------- формат cookies.txt ----------
def parse(text):
    """Записи cookies.txt як (домен, назва); рядки іншого вигляду пропускаються."""
    out = []
    for line in text.splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) == 7:
            out.append((parts[0].lstrip(".").lower(), parts[5]))
    return out


def to_text(cookies):
    """Список словників cookie → текст cookies.txt."""
    lines = [HEADER]
    for c in cookies:
        domain = c["domain"]
        lines.append("\t".join((
            domain, "TRUE" if domain.startswith(".") else "FALSE", c["path"] or "/",
            "TRUE" if c["secure"] else "FALSE", str(c["expires"]), c["name"], c["value"],
        )) + "\n")
    return "".join(lines)


def logged_in(entries):
    """На які з SITES є cookie сесії."""
    return {key: any((d == dom or d.endswith("." + dom)) and n in names for d, n in entries)
            for key, (_, _, dom, names) in SITES.items()}


# ---------- файл cookies.txt ----------
def file_status():
    if not COOKIE_FILE.exists():
        return None
    try:
        entries = parse(COOKIE_FILE.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    sites = [SITES[k][0] for k, ok in logged_in(entries).items() if ok]
    domains = {d.removeprefix("www.") for d, _ in entries}
    return {
        "count": len(entries), "sites": sites, "domains": len(domains),
        "date": time.strftime("%d.%m.%Y", time.localtime(COOKIE_FILE.stat().st_mtime)),
    }


def import_text(text):
    """Зберігає cookies.txt у папку даних. Повертає стан файлу або {"error": ...}."""
    if not parse(text):
        return {"error": "Це не схоже на cookies.txt. Потрібен файл у форматі Netscape — "
                         "саме такий зберігає розширення «Get cookies.txt LOCALLY»."}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = COOKIE_FILE.with_suffix(".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(COOKIE_FILE)
    return file_status()


def import_file(path):
    try:
        return import_text(Path(path).read_text(encoding="utf-8", errors="replace"))
    except OSError as e:
        return {"error": f"Не вдалося прочитати файл: {e}"}


def auto_import():
    """cookies.txt, покладений поруч із програмою, копіюється в папку даних. True — якщо новий."""
    src = APP_DIR / "cookies.txt"
    if src == COOKIE_FILE or not src.exists():
        return False
    if COOKIE_FILE.exists() and COOKIE_FILE.stat().st_mtime >= src.stat().st_mtime:
        return False
    try:
        if not parse(src.read_text(encoding="utf-8", errors="replace")):
            return False
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, COOKIE_FILE)
        return True
    except OSError:
        return False


def remove_file():
    """У Кошик, а не назавжди: у режимі скрипта це може бути ваш оригінальний файл."""
    if COOKIE_FILE.exists():
        from send2trash import send2trash
        send2trash(str(COOKIE_FILE))


# ---------- cookies вбудованого браузера (WebView2) ----------
def export_webview(window, timeout=10):
    """Усі cookies профілю WebView2 як список словників.

    Профіль спільний для всіх вікон програми, тож вистачає головного вікна. Викликати
    не з потоку інтерфейсу (методи js_api pywebview і так працюють в окремих потоках).
    """
    from System import Action, DateTime, DateTimeKind
    from System.Collections.Generic import List
    from System.Threading.Tasks import Task, TaskScheduler
    from Microsoft.Web.WebView2.Core import CoreWebView2Cookie

    form = window.native
    epoch = DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc)
    done, out, errors = threading.Event(), [], []

    def collect(task):
        # властивості cookie можна читати лише в потоці інтерфейсу — ContinueWith туди й повертає
        try:
            for c in task.Result:
                expires = 0 if c.IsSession else int((c.Expires.ToUniversalTime() - epoch).TotalSeconds)
                out.append({"domain": c.Domain, "path": c.Path, "secure": c.IsSecure,
                            "expires": max(expires, 0), "name": c.Name, "value": c.Value})
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            done.set()

    def start():
        manager = form.browser.webview.CoreWebView2.CookieManager
        manager.GetCookiesAsync("").ContinueWith(
            Action[Task[List[CoreWebView2Cookie]]](collect), TaskScheduler.FromCurrentSynchronizationContext())

    form.Invoke(Action(start))
    if not done.wait(timeout):
        raise TimeoutError("вбудований браузер не відповів")
    if errors:
        raise errors[0]
    return out
