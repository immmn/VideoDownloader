"""Де лежать файли програми.

Звичайний запуск (python app.py): усе в папці з кодом, як і раніше.
Переносний exe (PyInstaller): налаштування, історія, ffmpeg, Deno й оновлення yt-dlp —
у папці VideoDownloader_data поруч з exe, тож exe можна носити між комп'ютерами.
"""

import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "VideoDownloader_data" if FROZEN else APP_DIR
# файли, вшиті в exe (інтерфейс, іконка); PyInstaller розпаковує їх у тимчасову папку
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
VERSION = "2.0.0"
