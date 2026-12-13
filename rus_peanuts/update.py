"""Обновление программы с GitHub Releases. Здесь нет Qt: окно — в ui/update_bar.py.

Код программы лежит внутри .exe (около 5 МБ), а библиотеки — рядом, в `_internal` (сотни МБ).
Поэтому, пока библиотеки те же, обновление — это замена одного .exe. Те же ли они,
видно по отпечатку: его считает tools/release.py и кладёт и в сборку (build.json), и в релиз
(update.json). Если отпечаток другой, нужен полный архив — его человек качает сам.

Папки `result` и `fonts` рядом с программой обновление не трогает.
"""
import hashlib
import http.client
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from . import __version__

RELEASES = "https://github.com/alexdev011/rus-peanuts-typesetter/releases"
RELEASES_ENV = "RUS_PEANUTS_RELEASES"   # другой адрес релизов — проверить выпуск до публикации
MANIFEST = "update.json"                # описание последней версии, лежит в релизе
BUILD_FILE = "build.json"               # что это за сборка, лежит в _internal
OLD_SUFFIX = " (старая версия)"         # прежний .exe остаётся рядом: его можно просто запустить
TIMEOUT = 20
CHUNK = 64 * 1024


class UpdateError(Exception):
    """Обновиться не вышло; текст можно показать пользователю."""


@dataclass(frozen=True)
class Build:
    """Сборка, из которой запущена программа."""
    name: str       # win10 или win81
    libs: str       # отпечаток библиотек


@dataclass(frozen=True)
class Update:
    version: str
    notes: str
    url: str | None = None      # новый .exe; None — изменились библиотеки, нужен полный архив
    sha256: str = ""


def releases_url() -> str:
    return os.environ.get(RELEASES_ENV, RELEASES).rstrip("/")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_build() -> Build | None:
    """None — собрано не через tools/release.py: чем обновлять такой .exe, неизвестно."""
    try:
        data = json.loads((Path(getattr(sys, "_MEIPASS", "")) / BUILD_FILE).read_text("utf-8"))
        return Build(data["name"], data["libs"])
    except (OSError, ValueError, KeyError):
        return None


def version_key(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(r"\d+(\.\d+)*", version):
        raise UpdateError(f"непонятный номер версии: {version!r}")
    parts = [int(p) for p in version.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _open(url: str):
    context = ssl.create_default_context()
    try:
        # На Windows 8.1 системные сертификаты бывают устаревшими — добавляем свои
        import certifi
        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    request = urllib.request.Request(url, headers={"User-Agent": "updater", "Cache-Control": "no-cache"})
    return urllib.request.urlopen(request, timeout=TIMEOUT, context=context)


def check(build: Build | None, current: str = __version__) -> Update | None:
    """Последний релиз, если он новее `current`. None — обновлять нечего."""
    base = releases_url()
    try:
        with _open(f"{base}/latest/download/{MANIFEST}") as response:
            data = json.loads(response.read().decode("utf-8"))
        version, notes = data["version"], str(data.get("notes", ""))
        if version_key(version) <= version_key(current):
            return None
        files = data["builds"].get(build.name) if build else None
        if not files or files["libs"] != build.libs:
            return Update(version, notes)
        return Update(version, notes, f"{base}/download/v{version}/{quote(files['exe'], safe='')}", files["sha256"])
    except urllib.error.HTTPError as e:
        if e.code == 404:       # в релизе нет update.json: выпущен до появления обновлений
            return None
        raise UpdateError(f"сервер ответил ошибкой {e.code}") from e
    except (OSError, http.client.HTTPException) as e:
        raise UpdateError("нет связи с GitHub") from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise UpdateError("описание новой версии повреждено") from e


def download(update: Update, exe: Path, progress=lambda percent: None) -> Path:
    """Качает новый .exe рядом со старым и сверяет контрольную сумму."""
    target = exe.with_name(exe.stem + ".new")
    digest, done = hashlib.sha256(), 0
    try:
        with _open(update.url) as response, open(target, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            while chunk := response.read(CHUNK):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if total:
                    progress(min(100, done * 100 // total))
        if digest.hexdigest() != update.sha256:
            raise UpdateError("файл скачался с ошибкой, попробуй ещё раз")
    except PermissionError as e:
        raise UpdateError("нет прав на запись в папку программы") from e
    except (OSError, http.client.HTTPException, UpdateError) as e:
        target.unlink(missing_ok=True)
        if isinstance(e, UpdateError):
            raise
        raise UpdateError("загрузка прервалась") from e
    return target


def backup_path(exe: Path) -> Path:
    stem = exe.stem if exe.stem.endswith(OLD_SUFFIX) else exe.stem + OLD_SUFFIX
    return exe.with_name(stem + exe.suffix) if stem != exe.stem else exe.with_name(stem + " 2" + exe.suffix)


def install_and_start(new: Path, exe: Path) -> None:
    """Ставит новый .exe на место старого и запускает его. Не вышло — всё как было.

    Windows не даёт удалить запущенный .exe, но даёт его переименовать. После вызова
    программу надо сразу закрыть: она больше не найдёт внутри .exe свой код.
    """
    backup = backup_path(exe)
    try:
        backup.unlink(missing_ok=True)
        os.replace(exe, backup)
    except OSError as e:
        raise UpdateError("не удалось заменить файл программы. Закрой другие её окна и попробуй ещё раз") from e
    try:
        os.replace(new, exe)
        # без этого PyInstaller примет новый процесс за часть старого
        subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError as e:
        os.replace(backup, exe)
        raise UpdateError("новая версия не запустилась — возможно, её не пустил антивирус") from e
