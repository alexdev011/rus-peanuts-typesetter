"""Собирает релиз: обе сборки (Windows 10/11 и 8.1) и update.json, по которому программа обновляется.

    python tools/release.py

Номер версии берётся из rus_peanuts/__init__.py, описание — из раздела этой версии в CHANGELOG.md.
Файлы для GitHub Releases появляются в dist/release/<версия>/. Сам скрипт ничего не публикует.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rus_peanuts import __version__  # noqa: E402
from rus_peanuts.update import BUILD_FILE, MANIFEST  # noqa: E402

# сборка: (окружение, имя программы, имя файлов в релизе)
BUILDS = {
    "win10": ("venv", "comic_typesetter", "RUS_PEANUTS_win10-11"),
    "win81": ("venv-legacy", "comic_typesetter_win81", "RUS_PEANUTS_win81"),
}


def notes(version: str, changelog: str) -> str:
    """Раздел версии из CHANGELOG.md."""
    found = re.search(rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    if not found or not found.group(1).strip():
        raise SystemExit(f"В CHANGELOG.md нет раздела «## {version}» — напиши, что нового.")
    return found.group(1).strip()


def fingerprint(folder: Path) -> str:
    """Отпечаток библиотек: меняется, если изменился, добавился или пропал любой файл."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.name != BUILD_FILE):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def tracked_fonts(work: Path) -> Path:
    """Только шрифты из git: у добавленных вручную другие лицензии, раздавать их нельзя."""
    names = subprocess.run(["git", "ls-files", "-z", "fonts"], cwd=ROOT, check=True, capture_output=True).stdout
    folder = work / "fonts"
    folder.mkdir(parents=True)
    for name in filter(None, names.decode("utf-8").split("\0")):
        shutil.copyfile(ROOT / name, folder / Path(name).name)
    return folder


def build(name: str, work: Path, out: Path, fonts: Path, test: bool) -> dict:
    venv, program, release_name = BUILDS[name]
    python = ROOT / venv / "Scripts" / "python.exe"
    if test:
        print(f"[{name}] тесты…", flush=True)
        subprocess.run([python, "-m", "pytest", "-q"], cwd=ROOT, check=True)
    print(f"[{name}] сборка…", flush=True)
    subprocess.run([
        python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed", "--log-level", "WARN",
        "--name", program, "--add-data", f"{fonts};fonts", "--icon", ROOT / "assets" / "app_icon.ico",
        "--workpath", work / name, "--distpath", work / "dist", "--specpath", work, ROOT / "comic_typesetter.py",
    ], cwd=ROOT, check=True, env={**os.environ, "PYTHONHASHSEED": "1"})
    folder = work / "dist" / program
    libs = fingerprint(folder / "_internal")
    (folder / "_internal" / BUILD_FILE).write_text(json.dumps({"name": name, "libs": libs}), "utf-8")

    exe = out / f"{release_name}_{__version__}.exe"
    shutil.copyfile(folder / f"{program}.exe", exe)
    with zipfile.ZipFile(out / f"{release_name}_{__version__}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            z.write(path, path.relative_to(folder.parent))
    return {"exe": exe.name, "sha256": hashlib.sha256(exe.read_bytes()).hexdigest(), "libs": libs}


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать релиз")
    parser.add_argument("--skip-tests", action="store_true", help="не гонять тесты перед сборкой")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "release", help="куда класть релизы")
    args = parser.parse_args()

    text = notes(__version__, (ROOT / "CHANGELOG.md").read_text("utf-8"))
    out, work = args.out.resolve() / __version__, ROOT / "build" / "release"
    for folder in (out, work):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
    fonts = tracked_fonts(work)
    builds = {name: build(name, work, out, fonts, not args.skip_tests) for name in BUILDS}
    (out / MANIFEST).write_text(
        json.dumps({"version": __version__, "notes": text, "builds": builds}, ensure_ascii=False, indent=1), "utf-8")
    print(f"\nГотово: {out}\nСоздай на GitHub релиз с тегом v{__version__} и приложи все файлы из этой папки.")


if __name__ == "__main__":
    main()
