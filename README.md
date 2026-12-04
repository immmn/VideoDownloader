# Video Downloader

Програма для Windows, яка завантажує відео і звук з YouTube, TikTok, Instagram та інших сайтів у максимальній якості.

## Можливості

- Відео або тільки звук, вибір роздільності та аудіоформату.
- Черга завантажень, кілька файлів одночасно, плейлисти, субтитри.
- Вхід в акаунт прямо у вікні програми, щоб качати закриті відео.
- Історія завантажень, світла і темна теми.
- Сама оновлює yt-dlp і за потреби докачує FFmpeg.
- Збирається в переносний exe або в інсталятор.

## Технології

- **Python**: логіка, фонові потоки, черга завантажень.
- **yt-dlp** і **FFmpeg**: завантаження та обробка відео.
- **pywebview** (Edge WebView2) + **HTML/CSS/JavaScript**: інтерфейс.
- **PyInstaller**: збірка в exe.

## Запуск

Потрібен Python 3.10 або новіший з [python.org](https://www.python.org/).

```
run.bat
```

Скрипт створить середовище `venv`, встановить залежності з PyPI і запустить програму.

Вручну:

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python app.py
```

## Збірка

- `build_portable.bat` — один переносний `dist\Video Downloader.exe`.
- `build_installer.bat` — інсталятор `dist\Video Downloader Setup.exe`.

## Структура

| Файл | Що робить |
| --- | --- |
| `app.py` | Вікно програми і зв'язок інтерфейсу з рушієм |
| `downloader.py` | Рушій завантаження на основі yt-dlp |
| `cookies.py` | Вхід в акаунти для yt-dlp |
| `updater.py` | Оновлення yt-dlp |
| `ui/` | Інтерфейс: HTML, CSS, JavaScript |
| `setup.py`, `install.py` | Інсталятор |
