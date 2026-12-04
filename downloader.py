"""Рушій завантаження: паралельна черга, yt-dlp, вибір формату, субтитри, H.264, ffmpeg."""

import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import urllib.request
import zipfile
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import certifi
import yt_dlp
from yt_dlp.utils import DownloadCancelled

from paths import DATA_DIR

FFMPEG_DIR = DATA_DIR / "ffmpeg"
DENO_DIR = DATA_DIR / "deno"
# Додаткові програми, які докачуються при першому запуску: назва → (адреса zip, потрібні файли, папка)
TOOLS = {
    "ffmpeg": ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
               "ffmpeg-master-latest-win64-gpl.zip", ("ffmpeg.exe", "ffprobe.exe"), FFMPEG_DIR),
    "deno": ("https://github.com/denoland/deno/releases/latest/download/"
             "deno-x86_64-pc-windows-msvc.zip", ("deno.exe",), DENO_DIR),
}
DEFAULT_OUT = Path.home() / "Downloads"
MODES = ("Відео", "Тільки звук")
AUTH = ("none", "account", "file")  # без входу / вікно входу в програмі / файл cookies.txt
MAX_RES = {"Максимальна": None, "2160p (4K)": 2160, "1440p": 1440, "1080p": 1080, "720p": 720}
# Назва в списку → (кодек для ffmpeg, якість). "best" копіює доріжку без перекодування.
AUDIO_FORMATS = {
    "Оригінал (найкраща якість)": ("best", None),
    "MP3 320 кбіт/с": ("mp3", "320"),
    "FLAC (для монтажу)": ("flac", None),
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
# Сертифікати з certifi: Python з MSYS2 не бачить системних сертифікатів Windows
SSL_CTX = ssl.create_default_context(cafile=certifi.where())
NO_DRC = "[format_id!$=-drc]"  # YouTube: не брати версію зі стиснутим динамічним діапазоном
SUB_EXTS = {".vtt", ".srt", ".ass", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}


class Cancelled(Exception):
    """Користувач скасував операцію."""


# ---------- helpers ----------
def find_ffmpeg():
    """Шукає ffmpeg: локальна папка програми → PATH → MSYS2."""
    local = FFMPEG_DIR / "ffmpeg.exe"
    if local.exists():
        return str(local)
    found = shutil.which("ffmpeg")
    if found:
        return found
    msys = Path(r"C:\msys64\ucrt64\bin\ffmpeg.exe")
    if msys.exists():
        return str(msys)
    return None


def find_js_runtimes():
    """YouTube потребує JS-рушій для розшифрування підписів."""
    runtimes = {}
    local = DENO_DIR / "deno.exe"
    if local.exists():
        runtimes["deno"] = {"path": str(local)}
    for name in ("deno", "node", "bun"):
        if name in runtimes:
            continue
        path = shutil.which(name)
        if path:
            runtimes[name] = {"path": path}
    return runtimes


def human_size(n):
    if not n:
        return "?"
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"


def human_duration(sec):
    if not sec:
        return ""
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def clean_error(e):
    return ANSI_RE.sub("", str(e)).replace("ERROR: ", "").strip()


LOGIN_ERRORS = ("sign in", "log in", "login", "cookies", "private video", "members-only",
                "age-restricted", "inappropriate", "authentication", "not a bot")


def explain_error(msg, auth):
    """Якщо сайт просить вхід — додає до помилки yt-dlp підказку, що робити."""
    low = msg.lower()
    if not any(k in low for k in LOGIN_ERRORS):
        return msg
    if auth == "none":
        hint = "Сайт вимагає входу в акаунт. Відкрийте налаштування (☰) → «Вхід у акаунт»."
    elif auth == "account":
        hint = "Сайт не прийняв вхід. Увійдіть знову: налаштування (☰) → «Вхід у акаунт»."
    else:
        hint = "Cookies у файлі застаріли або не від цього сайту. Експортуйте свіжий cookies.txt."
    return f"{msg}\n\n{hint}"


def _codec(name):
    return (name or "").split(".")[0] or "?"


def list_formats(info, audio, has_ffmpeg):
    """Варіанти для ручного вибору якості: [{"id", "label", "detail"}], найкращі зверху.

    "id" — рядок формату для yt-dlp (None = автоматично).
    """
    fmts = [f for f in info.get("formats") or [] if f.get("protocol") != "mhtml"]
    duration = info.get("duration")

    def size(f):
        n = f.get("filesize") or f.get("filesize_approx")
        if not n and f.get("tbr") and duration:
            n = f["tbr"] * 125 * duration  # кбіт/с → байти
        return n or 0

    has_v = lambda f: f.get("vcodec") != "none" and (f.get("height") or f.get("width"))  # noqa: E731
    has_a = lambda f: f.get("acodec") != "none"  # noqa: E731
    audios = [f for f in fmts if has_a(f) and f.get("vcodec") == "none"
              and (f.get("acodec") or f.get("abr"))  # невідомі потоки без жодних даних
              and not f.get("format_id", "").endswith("-drc")]
    best_audio = max(audios, key=lambda f: f.get("abr") or f.get("tbr") or 0, default=None)
    options = [{"id": None, "label": "Автоматично", "detail": "найкраща якість"}]

    if audio:
        # TikTok та подібні не мають окремого звуку — тоді звук береться з відеофайлу
        pool = audios or [f for f in fmts if has_a(f) and has_v(f)]
        pool.sort(key=lambda f: f.get("abr") or f.get("tbr") or 0, reverse=True)
        seen = set()
        for f in pool:
            abr = round(f.get("abr") or f.get("tbr") or 0)
            key = (_codec(f.get("acodec")), abr, f.get("language"))
            if key in seen:
                continue
            seen.add(key)
            label = _codec(f.get("acodec"))
            if abr:
                label += f" · {abr} кбіт/с"
            detail = [f.get("language") or "", f.get("ext") or "", human_size(size(f))]
            options.append({"id": f["format_id"], "label": label,
                            "detail": " · ".join(d for d in detail if d and d != "?")})
        return options

    videos = [f for f in fmts if has_v(f) and (has_ffmpeg or has_a(f))]
    groups = {}
    for f in videos:
        hdr = (f.get("dynamic_range") or "SDR") != "SDR"
        fps = round(f.get("fps") or 0)
        key = (f.get("height") or 0, fps if fps > 30 else 0, hdr)
        cur = groups.get(key)
        # у межах однієї якості: H.264 (відкривається будь-де), потім вищий бітрейт
        rank = (_codec(f.get("vcodec")) in ("avc1", "h264"), f.get("tbr") or 0)
        if not cur or rank > cur[0]:
            groups[key] = (rank, f)
    for (height, fps, hdr), (_, f) in sorted(groups.items(), reverse=True):
        label = f"{height}p" if height else f"{f.get('width')}w"
        if fps > 30:
            label += f"{fps}"
        if hdr:
            label += " HDR"
        total = size(f)
        if has_a(f):
            spec = f["format_id"]
        else:
            spec = f"{f['format_id']}+ba{NO_DRC}/{f['format_id']}+ba"
            total += size(best_audio) if best_audio else 0
        detail = [_codec(f.get("vcodec")), human_size(total) if total else ""]
        options.append({"id": spec, "label": label, "detail": " · ".join(d for d in detail if d)})
    return options


# ---------- jobs ----------
@dataclass
class Job:
    id: int
    url: str
    settings: dict
    state: str = "waiting"  # waiting / probing / choose / running / done / error / cancelled
    cancel: threading.Event = field(default_factory=threading.Event)
    proc: subprocess.Popen | None = None
    path: str | None = None
    error: str | None = None
    title: str = ""
    meta: str = ""
    thumb: str = ""
    # файли, які ця задача почала качати — їх прибираємо при скасуванні
    partial_files: set = field(default_factory=set)
    parts_total: int = 1
    info: dict | None = None  # відповідь сайту з етапу вибору якості
    part_names: list = field(default_factory=list)

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def request_cancel(self):
        self.cancel.set()
        proc = self.proc
        if proc and proc.poll() is None:
            proc.kill()


class Downloader:
    """Виконує до `limit` задач одночасно; події для UI кладе в events (queue)."""

    def __init__(self, events, limit=2, cookies=None):
        self.events = events
        self.cookies = cookies  # cookies(auth) → текст cookies.txt або None
        self.ffmpeg = find_ffmpeg()
        self.nvenc = None  # перевіряється при першому перекодуванні
        self.limit = limit
        self.pending = deque()
        self.active = 0
        self.lock = threading.Lock()
        # одночасних запитів списку форматів — інакше 30 посилань дають 30 запитів і YouTube відповідає 429
        self.probe_slots = threading.Semaphore(3)

    # ---------- scheduling ----------
    def submit(self, job):
        with self.lock:
            self.pending.append(job)
            self._schedule()

    def set_limit(self, n):
        with self.lock:
            self.limit = max(1, int(n))
            self._schedule()

    def _schedule(self):
        """Запускає задачі з черги, поки є вільні місця. Викликати під self.lock."""
        while self.active < self.limit and self.pending:
            job = self.pending.popleft()
            if job.cancel.is_set():
                continue
            self.active += 1
            threading.Thread(target=self._worker, args=(job,), daemon=True).start()

    def _worker(self, job):
        try:
            self._run(job)
        finally:
            with self.lock:
                self.active -= 1
                self._schedule()

    def emit(self, job, kind, **data):
        self.events.put((kind, job.id, data))

    # ---------- probing (ручний вибір якості) ----------
    def probe(self, job):
        """Отримує список форматів, не займаючи місце в черзі завантажень."""
        threading.Thread(target=self._probe, args=(job,), daemon=True).start()

    def _probe(self, job):
        with self.probe_slots:
            if not job.cancel.is_set():
                self._probe_one(job)

    def _probe_one(self, job):
        job.state = "probing"
        self.emit(job, "state", state="probing", text="Отримання списку форматів…")
        try:
            info = self._with_fallbacks(job, lambda s: self._extract(job, s))
            job.check()
            if info.get("_type") in ("playlist", "multi_video"):
                self._expand_playlist(job, info)
                return
            self._announce(job, info)
            job.info = info  # завантаження почнеться без повторного запиту до сайту
            options = list_formats(info, bool(job.settings["audio_fmt"]), bool(self.ffmpeg))
            job.state = "choose"
            self.emit(job, "formats", options=options)
            self.emit(job, "state", state="choose", text="Виберіть якість")
        except (Cancelled, DownloadCancelled):
            job.state = "cancelled"
            self.emit(job, "state", state="cancelled", text="Скасовано")
        except Exception as e:  # noqa: BLE001
            self._fail(job, e)

    def choose(self, job, fmt):
        job.settings["format"] = fmt
        job.state = "waiting"
        self.emit(job, "state", state="waiting", text="У черзі")
        self.submit(job)

    # ---------- one job ----------
    def _run(self, job):
        job.state = "running"
        self.emit(job, "state", state="running", text="Отримання інформації…")
        self.emit(job, "progress", value=None)
        try:
            info = self._with_fallbacks(job, lambda s: self._process(job, s))
            if info is None:  # це був плейлист — його відео додано в чергу
                return
            summary = self._finish(job, info)
            job.state = "done"
            self.emit(job, "progress", value=1)
            self.emit(job, "state", state="done", text=summary, path=job.path)
        except (Cancelled, DownloadCancelled) as e:
            if job.path and Path(job.path).exists():
                # файл уже завантажено, скасовано лише перекодування — оригінал лишається
                text = str(e) or "Скасовано"
            else:
                self._cleanup(job)
                text = "Скасовано"
            job.state = "cancelled"
            self.emit(job, "state", state="cancelled", text=text, path=job.path)
        except Exception as e:  # noqa: BLE001
            if isinstance(e, yt_dlp.utils.DownloadError):
                self._cleanup(job)
            self._fail(job, e)
        finally:
            job.proc = None

    def _fail(self, job, e):
        if isinstance(e, yt_dlp.utils.DownloadError):
            job.error = explain_error(clean_error(e), job.settings["auth"])
        else:
            job.error = str(e) or e.__class__.__name__
        job.state = "error"
        self.emit(job, "state", state="error", text=job.error)

    def _with_fallbacks(self, job, action):
        """Виконує action(settings); при відомих збоях повторює з простішими налаштуваннями."""
        s = job.settings
        while True:
            try:
                return action(s)
            except yt_dlp.utils.DownloadError as e:
                if job.cancel.is_set():
                    raise
                low = str(e).lower()
                if s.get("subs") and "subtitles" in low:
                    # YouTube часто відповідає 429 на запит субтитрів — відео важливіше
                    text = "Субтитри недоступні — завантажую без них…"
                    s = {**s, "subs": False}
                elif s["auth"] != "none" and "403" in low:
                    # Захист TikTok інколи відкидає запити з cookies — пробуємо без них
                    text = "Сайт відхилив запит з cookies (403) — пробую без них…"
                    s = {**s, "auth": "none"}
                else:
                    raise
                job.settings = s
                self.emit(job, "state", state=job.state, text=text)

    @contextmanager
    def _ydl(self, job, s):
        opts = self._build_opts(job, s)
        tmp_cookie = None
        # Сайт бачить вас як користувача, що увійшов. yt-dlp перезаписує файл cookies
        # після роботи, тому завжди даємо йому тимчасову копію.
        text = self.cookies(s["auth"]) if self.cookies and s["auth"] != "none" else None
        if text:
            fd, tmp_cookie = tempfile.mkstemp(suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            opts["cookiefile"] = tmp_cookie
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                yield ydl
        finally:
            if tmp_cookie:
                Path(tmp_cookie).unlink(missing_ok=True)

    def _extract(self, job, s):
        with self._ydl(job, s) as ydl:
            return ydl.extract_info(job.url, download=False)

    def _process(self, job, s):
        with self._ydl(job, s) as ydl:
            # після ручного вибору якості відповідь сайту вже є; повтор (fallback) запитує заново
            info, job.info = job.info, None
            if info is None:
                info = ydl.extract_info(job.url, download=False)
            job.check()
            if info.get("_type") in ("playlist", "multi_video"):
                self._expand_playlist(job, info)
                return None
            self._announce(job, info)
            job.parts_total = len(info.get("requested_formats") or [None])
            self.emit(job, "state", state="running", text="Завантаження…")
            return ydl.process_ie_result(info, download=True)

    def _expand_playlist(self, job, info):
        urls = []
        for e in info.get("entries") or []:
            if e and (e.get("url") or e.get("webpage_url")):
                urls.append(e.get("webpage_url") or e["url"])
        job.title = f"Плейлист: {info.get('title') or 'без назви'}"
        job.meta = f"{len(urls)} відео"
        settings = {**job.settings, "playlist": False, "manual": False, "format": None}
        self.events.put(("enqueue", job.id, {"urls": urls, "settings": settings}))
        job.state = "done"
        self.emit(job, "info", title=job.title, meta=job.meta, thumb="")
        self.emit(job, "progress", value=1)
        self.emit(job, "state", state="done", text=f"Додано {len(urls)} відео до черги")

    def _announce(self, job, info):
        """Показує в картці назву, автора, тривалість і обкладинку ще до завантаження."""
        meta = [info.get("uploader") or info.get("channel") or "",
                human_duration(info.get("duration"))]
        if job.settings["audio_fmt"]:
            if info.get("abr"):
                meta.append(f"{_codec(info.get('acodec'))} {info['abr']:.0f} кбіт/с")
        elif info.get("width") and info.get("height"):
            q = f"{info['width']}×{info['height']}"
            if info.get("fps"):
                q += f" · {info['fps']:g} fps"
            meta.append(q)
        job.title = info.get("title") or job.url
        job.meta = "  ·  ".join(m for m in meta if m)
        job.thumb = info.get("thumbnail") or ""
        self.emit(job, "info", title=job.title, meta=job.meta, thumb=job.thumb)

    def _finish(self, job, info):
        """Після завантаження: перекодування (за потреби) і підсумковий рядок."""
        downloads = info.get("requested_downloads") or [{}]
        job.path = downloads[0].get("filepath") or info.get("filepath")
        s = job.settings
        if s["audio_fmt"]:
            codec = AUDIO_FORMATS[s["audio_fmt"]][0]
            parts = [_codec(info.get("acodec")) if info.get("acodec") else "аудіо"]
            if info.get("abr"):
                parts[0] += f" {info['abr']:.0f} кбіт/с"
            if codec != "best" and self.ffmpeg:
                parts.append(f"→ {codec}")
        else:
            vcodec = (info.get("vcodec") or "").lower()
            parts = []
            if info.get("width") and info.get("height"):
                parts.append(f"{info['width']}×{info['height']}")
            if info.get("fps"):
                parts.append(f"{info['fps']:g} fps")
            parts.append(_codec(vcodec))
            is_h264 = vcodec.startswith(("avc", "h264"))
            if s["to_h264"] and self.ffmpeg and job.path and vcodec and not is_h264:
                encoder = self._convert_to_h264(job, info)
                parts[-1] += f" → h264 ({encoder})"
            if s.get("subs") and info.get("requested_subtitles"):
                parts.append("субтитри: " + ", ".join(info["requested_subtitles"]))
        if job.path and Path(job.path).exists():
            parts.append(human_size(Path(job.path).stat().st_size))
        return "Готово  ·  " + "  ·  ".join(parts)

    # ---------- yt-dlp options ----------
    def _build_opts(self, job, s):
        out_dir = Path(s["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        opts = {
            "outtmpl": str(out_dir / "%(title).150B [%(id)s].%(ext)s"),
            "noplaylist": not s["playlist"],
            "extract_flat": "in_playlist",
            "windowsfilenames": True,
            "progress_hooks": [lambda d: self._progress_hook(job, d)],
            "postprocessor_hooks": [lambda d: self._pp_hook(job, d)],
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "color": {"stdout": "no_color", "stderr": "no_color"},
            # стійкість до збоїв мережі і швидше завантаження фрагментованих потоків (HLS/DASH)
            "retries": 10,
            "fragment_retries": 10,
            "concurrent_fragment_downloads": 4,
        }
        js = find_js_runtimes()
        if js:
            opts["js_runtimes"] = js
        if self.ffmpeg:
            opts["ffmpeg_location"] = self.ffmpeg
        max_res = MAX_RES.get(s["res"])
        res = f"res:{max_res}" if max_res else "res"
        chosen = s.get("format")  # формат, вибраний вручну

        if s["audio_fmt"]:
            if chosen:
                opts["format"] = chosen
            elif "tiktok.com" in job.url:
                # Окремий "audio" у TikTok — це трек зі сторінки звуку, а не доріжка
                # з відео; беремо відео-файл і дістаємо звук із нього
                opts["format"] = "b"
            else:
                opts["format"] = f"ba{NO_DRC}/ba/b"
            codec, quality = AUDIO_FORMATS[s["audio_fmt"]]
            if self.ffmpeg:
                extract = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
                if quality:
                    extract["preferredquality"] = quality
                # обкладинка й теги (назва, автор) всередині аудіофайлу
                opts["writethumbnail"] = True
                opts["postprocessors"] = [extract, {"key": "FFmpegMetadata"},
                                          {"key": "EmbedThumbnail"}]
            return opts

        if chosen:
            opts["format"] = chosen
            # інакше інша якість того ж відео вважалась би вже завантаженою
            opts["outtmpl"] = str(out_dir / "%(title).150B [%(id)s] %(height)sp.%(ext)s")
        elif self.ffmpeg:
            # Найкраще відео + найкраще аудіо, пріоритет — роздільна здатність, потім fps;
            # при однаковій якості — H.264, бо його відкриває будь-який плеєр
            if s["to_h264"]:
                # HDR при перекодуванні в H.264 втратить кольори — беремо SDR-версію
                opts["format"] = f"bv*[dynamic_range=?SDR]+ba{NO_DRC}/bv*+ba/b"
                opts["format_sort"] = [res, "fps", "vcodec:h264", "vbr", "abr"]
            else:
                opts["format"] = f"bv*+ba{NO_DRC}/bv*+ba/b"
                opts["format_sort"] = [res, "fps", "hdr:12", "vcodec:h264", "vbr", "abr"]
        else:
            # Без ffmpeg можна брати лише готові файли з відео і звуком разом
            opts["format"] = "b"
            opts["format_sort"] = [res, "fps", "vcodec:h264"]
        if self.ffmpeg:
            opts["merge_output_format"] = "mp4"
            if s.get("subs"):
                langs = [x.strip() for x in re.split(r"[,\s]+", s.get("subs_langs") or "") if x.strip()]
                # звичайні субтитри мають перевагу; якщо їх немає — автоматичні
                opts.update(writesubtitles=True, writeautomaticsub=True,
                            subtitleslangs=langs or ["uk", "en"])
                opts["postprocessors"] = [{"key": "FFmpegEmbedSubtitle"}]
        return opts

    def _progress_hook(self, job, d):
        if job.cancel.is_set():
            raise DownloadCancelled()
        if d["status"] != "downloading":
            return
        for key in ("tmpfilename", "filename"):
            if d.get(key):
                job.partial_files.add(d[key])
        name = d.get("filename")
        if name and Path(name).suffix in SUB_EXTS:
            return  # субтитри качаються за мить — не плутаємо лічильник частин
        if name and name not in job.part_names:
            job.part_names.append(name)
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes") or 0
        if total:
            frac = done / total
        elif d.get("fragment_count"):
            frac = (d.get("fragment_index") or 0) / d["fragment_count"]
        else:
            frac = None
        text = f"{human_size(done)} з {human_size(total)}"
        if d.get("speed"):
            text += f"  ·  {human_size(d['speed'])}/с"
        if d.get("eta") is not None:
            text += f"  ·  ще {human_duration(d['eta']) or '0:00'}"
        if job.parts_total > 1:
            idx = job.part_names.index(name) + 1 if name in job.part_names else 1
            kind = "відео" if idx == 1 else "звук"
            text = f"{kind} {min(idx, job.parts_total)}/{job.parts_total}  ·  " + text
        self.emit(job, "progress", value=frac, text=text)

    def _pp_hook(self, job, d):
        if job.cancel.is_set():
            raise DownloadCancelled()
        if d["status"] == "started":
            text = {
                "Merger": "Склеювання відео і звуку…",
                "ExtractAudio": "Обробка звуку…",
                "FFmpegMetadata": "Запис тегів…",
                "EmbedThumbnail": "Додавання обкладинки…",
                "EmbedSubtitle": "Вшивання субтитрів…",
            }.get(d.get("postprocessor"), "Обробка…")
            self.emit(job, "progress", value=None, text=text)

    def _cleanup(self, job):
        """Прибирає недокачані файли задачі (.part, фрагменти, проміжні доріжки)."""
        for f in job.partial_files:
            p = Path(f)
            for cand in (p, Path(f + ".part"), Path(f + ".ytdl")):
                try:
                    cand.unlink(missing_ok=True)
                except OSError:
                    pass
            for frag in p.parent.glob(p.name + ".part-Frag*"):
                try:
                    frag.unlink()
                except OSError:
                    pass

    # ---------- H.264 conversion ----------
    def _has_nvenc(self):
        """Чи є апаратний кодер NVIDIA (у 10–50 разів швидше за процесор)."""
        if self.nvenc is None:
            try:
                r = subprocess.run(
                    [self.ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1",
                     "-c:v", "h264_nvenc", "-f", "null", "-"],
                    capture_output=True, timeout=30, creationflags=NO_WINDOW,
                )
                self.nvenc = r.returncode == 0
            except Exception:  # noqa: BLE001
                self.nvenc = False
        return self.nvenc

    def _convert_to_h264(self, job, info):
        """Перекодовує відео в H.264 з високою якістю; повертає назву кодера."""
        src = Path(job.path)
        tmp = src.with_name(src.stem + ".converting.mp4")
        duration = info.get("duration")
        if (info.get("acodec") or "").startswith(("mp4a", "aac")):
            audio = ["-c:a", "copy"]
        else:
            audio = ["-c:a", "aac", "-b:a", "256k"]
        # H.264 потрібно ~2× бітрейту HEVC/VP9/AV1 для тієї ж якості; більше — лише
        # роздуває файл, бо деталей, втрачених у оригіналі, не додасться
        src_kbps = info.get("vbr") or info.get("tbr")
        if src_kbps:
            kbps = int(src_kbps * 2)
            cap = ["-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 3}k"]
            nv_rate = ["-b:v", f"{kbps}k", *cap]
        else:
            cap, nv_rate = [], ["-b:v", "0"]
        encoders = []
        if self._has_nvenc():
            encoders.append(("NVENC", ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
                                       "-cq", "20", *nv_rate]))
        encoders.append(("процесор", ["-c:v", "libx264", "-preset", "medium", "-crf", "18", *cap]))

        last_err = ""
        for name, enc in encoders:
            job.check()
            cmd = [
                self.ffmpeg, "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
                "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-map", "0:s?",
                # H.264 з yuv420p вимагає парних розмірів кадру
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-pix_fmt", "yuv420p",
                *enc, *audio, "-c:s", "copy", "-movflags", "+faststart", str(tmp),
            ]
            self.emit(job, "progress", value=0 if duration else None,
                      text=f"Перекодування в H.264 ({name})…")
            job.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
            for line in job.proc.stdout:
                if line.startswith("out_time_us=") and duration:
                    try:
                        frac = min(1.0, int(line.split("=", 1)[1]) / 1e6 / duration)
                    except ValueError:
                        continue
                    self.emit(job, "progress", value=frac,
                              text=f"Перекодування в H.264 ({name})  ·  {frac:.0%}")
            last_err = job.proc.stderr.read()
            job.proc.wait()
            ok = job.proc.returncode == 0
            job.proc = None
            if job.cancel.is_set():
                tmp.unlink(missing_ok=True)
                raise Cancelled("Перекодування скасовано — збережено оригінал")
            if ok:
                os.replace(tmp, src)
                return name
            tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg не зміг перекодувати відео:\n{last_err.strip()[-500:]}")


# ---------- докачування ffmpeg і Deno ----------
def install_tool(name, cancel, progress):
    """Качає zip з TOOLS[name] і розпаковує потрібні файли. progress(frac, text); cancel — Event."""
    url, files, folder = TOOLS[name]
    folder.mkdir(parents=True, exist_ok=True)
    zip_path = folder / f"{name}.zip.part"
    try:
        with urllib.request.urlopen(url, context=SSL_CTX, timeout=30) as resp, \
                open(zip_path, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while chunk := resp.read(1024 * 256):
                if cancel.is_set():
                    raise Cancelled()
                out.write(chunk)
                done += len(chunk)
                progress(done / total if total else None,
                         f"{name}: {human_size(done)} з {human_size(total)}")
        progress(None, f"Розпакування {name}…")
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                base = Path(member).name
                if base in files:
                    # спершу в тимчасовий файл — щоб недописаний exe ніколи не лишився
                    tmp = folder / (base + ".part")
                    with zf.open(member) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    os.replace(tmp, folder / base)
    finally:
        zip_path.unlink(missing_ok=True)
