"""Оновлення yt-dlp у переносному exe (там немає pip).

Свіжі wheel-файли з PyPI лежать у VideoDownloader_data/lib. activate() до першого
`import yt_dlp` ставить імпорт так, щоб новіша версія з wheel мала перевагу над вшитою в exe.
check() раз на добу шукає нову версію і качає її — вона діє з наступного запуску.
"""

import hashlib
import importlib.machinery
import importlib.metadata
import json
import re
import sys
import time
import urllib.request

from paths import DATA_DIR, FROZEN

LIB = DATA_DIR / "lib"
STAMP = LIB / "last_check"
PACKAGES = {"yt-dlp": "yt_dlp", "yt-dlp-ejs": "yt_dlp_ejs"}  # назва на PyPI → модуль
CHECK_EVERY = 20 * 3600
CURRENT = {}  # модуль → версія, яка буде використана


def _ver(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or ""))


def _wheel_version(path):
    return path.name.split("-")[1]


class _WheelFinder:
    """Шукає вказані пакети (і їхні підмодулі) лише у своїх wheel-файлах."""

    def __init__(self, wheels):
        self.wheels = wheels  # модуль → шлях до wheel

    def find_spec(self, name, path=None, target=None):
        top = name.partition(".")[0]
        if top not in self.wheels:
            return None
        search = [str(self.wheels[top])] if name == top else path
        return importlib.machinery.PathFinder.find_spec(name, search)


def activate():
    if not FROZEN:
        return  # звичайний запуск оновлюється через pip (run.bat)
    wheels = {}
    for dist, module in PACKAGES.items():
        try:
            bundled = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            bundled = ""
        CURRENT[module] = bundled
        found = sorted(LIB.glob(f"{module}-*.whl"), key=lambda p: _ver(_wheel_version(p)))
        newest = found[-1] if found else None
        for old in found[:-1]:
            old.unlink(missing_ok=True)
        if newest and _ver(_wheel_version(newest)) > _ver(bundled):
            wheels[module] = newest
            CURRENT[module] = _wheel_version(newest)
        elif newest:
            newest.unlink(missing_ok=True)  # exe новіший за збережене оновлення
    if wheels:
        sys.meta_path.insert(0, _WheelFinder(wheels))


def check(ssl_ctx):
    """Качає нові версії, якщо вони є. Повертає список оновлених пакетів (для повідомлення)."""
    if not FROZEN:
        return []
    try:
        if time.time() - STAMP.stat().st_mtime < CHECK_EVERY:
            return []
    except OSError:
        pass
    LIB.mkdir(parents=True, exist_ok=True)
    updated = []
    for dist, module in PACKAGES.items():
        with urllib.request.urlopen(f"https://pypi.org/pypi/{dist}/json", context=ssl_ctx, timeout=20) as r:
            data = json.load(r)
        version = data["info"]["version"]
        if _ver(version) <= _ver(CURRENT.get(module)):
            continue
        wheel = next((u for u in data["urls"] if u["filename"].endswith("-py3-none-any.whl")), None)
        if not wheel:
            continue
        with urllib.request.urlopen(wheel["url"], context=ssl_ctx, timeout=60) as r:
            blob = r.read()
        if hashlib.sha256(blob).hexdigest() != wheel["digests"]["sha256"]:
            continue
        part = LIB / (wheel["filename"] + ".part")
        part.write_bytes(blob)
        part.replace(LIB / f"{module}-{version}-py3-none-any.whl")
        updated.append(f"{dist} {version}")
    STAMP.touch()
    return updated
