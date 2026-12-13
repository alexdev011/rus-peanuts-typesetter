"""Обновление программы: проверка версии, загрузка, замена .exe, строка обновления, сборка релиза."""
import hashlib
import http.server
import json
import subprocess
import sys
import threading
import time

import pytest

from conftest import ROOT
from rus_peanuts import update
from rus_peanuts.update import Build, Update, UpdateError

EXE = b"MZ new version" * 10_000
BUILD = Build("win10", "libs-1")


def manifest(**changes):
    data = {"version": "1.2", "notes": "- Новое", "builds": {
        "win10": {"exe": "app 1.2.exe", "sha256": hashlib.sha256(EXE).hexdigest(), "libs": "libs-1"}}}
    return {**data, **changes}


@pytest.fixture
def releases(tmp_path, monkeypatch):
    """Свой «GitHub Releases» на локальном сервере. Вызов — выложить update.json."""
    root = tmp_path / "site"
    (root / "latest/download").mkdir(parents=True)
    (root / "download/v1.2").mkdir(parents=True)
    (root / "download/v1.2/app 1.2.exe").write_bytes(EXE)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=str(root))

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(update.RELEASES_ENV, f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    def publish(data):
        text = data if isinstance(data, str) else json.dumps(data)
        (root / "latest/download/update.json").write_text(text, "utf-8")
    yield publish
    server.shutdown()
    server.server_close()


@pytest.fixture
def exe(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    (folder / "app.exe").write_bytes(b"old")
    return folder / "app.exe"


# -------------------------------------------------------------- проверка

def test_versions_compare_as_numbers():
    key = update.version_key
    assert key("1.10") > key("1.9.5") and key("1.1") == key("1.1.0") and key("2") > key("1.99")
    for bad in ("", "v1.2", "1..2", "1.2-beta", "../1", None):
        with pytest.raises(UpdateError):
            key(bad)


def test_newer_release_with_same_libraries_is_one_exe(releases, exe):
    releases(manifest())
    found = update.check(BUILD, "1.1.0")
    assert (found.version, found.notes) == ("1.2", "- Новое")
    percents = []
    file = update.download(found, exe, percents.append)
    assert file.read_bytes() == EXE and percents[-1] == 100
    assert exe.read_bytes() == b"old"           # пока только скачано


@pytest.mark.parametrize("current", ["1.2", "1.2.0", "1.3"])
def test_nothing_to_update(releases, current):
    releases(manifest())
    assert update.check(BUILD, current) is None


@pytest.mark.parametrize("build", [Build("win10", "libs-2"), Build("win81", "libs-1"), None])
def test_changed_libraries_or_unknown_build_need_the_whole_archive(releases, build):
    releases(manifest())
    assert update.check(build, "1.1").url is None


def test_release_without_manifest_is_not_an_update(releases):
    assert update.check(BUILD, "1.1") is None


@pytest.mark.parametrize("data", ["<html>", "[]", {"version": "1.2"}, manifest(version="../../x"), manifest(builds=[])])
def test_broken_manifest_is_reported(releases, data):
    releases(data)
    with pytest.raises(UpdateError):
        update.check(BUILD, "1.1")


def test_no_connection(monkeypatch):
    monkeypatch.setenv(update.RELEASES_ENV, "http://127.0.0.1:9")
    with pytest.raises(UpdateError, match="нет связи"):
        update.check(BUILD, "1.1")


def test_damaged_download_is_thrown_away(releases, exe):
    releases(manifest())
    found = update.check(BUILD, "1.1")
    with pytest.raises(UpdateError):
        update.download(Update(found.version, "", found.url, "0" * 64), exe)
    assert [p.name for p in exe.parent.iterdir()] == ["app.exe"]


# -------------------------------------------------------------- установка

def test_install_replaces_exe_and_keeps_the_old_one(exe, monkeypatch):
    started = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, env: started.append((cmd, env)))
    for content in (b"new", b"newer"):          # второй раз прежняя копия заменяется
        new = exe.with_name("app.new")
        new.write_bytes(content)
        update.install_and_start(new, exe)
    assert exe.read_bytes() == b"newer"
    assert (exe.parent / "app (старая версия).exe").read_bytes() == b"new"
    assert len(list(exe.parent.iterdir())) == 2
    assert started[0][0] == [str(exe)] and started[0][1]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_failed_start_brings_the_old_version_back(exe, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("антивирус")
    monkeypatch.setattr(update.subprocess, "Popen", refuse)
    new = exe.with_name("app.new")
    new.write_bytes(b"new")
    with pytest.raises(UpdateError):
        update.install_and_start(new, exe)
    assert exe.read_bytes() == b"old"


@pytest.mark.skipif(sys.platform != "win32", reason="замена запущенного .exe — особенность Windows")
def test_running_exe_can_be_replaced(tmp_path, monkeypatch):
    import os
    import shutil
    exe = tmp_path / "app.exe"
    shutil.copyfile(os.path.join(os.environ["SystemRoot"], "System32", "ping.exe"), exe)
    real_popen = subprocess.Popen
    process = real_popen([str(exe), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        monkeypatch.setattr(update.subprocess, "Popen", lambda *a, **k: None)
        new = tmp_path / "app.new"
        new.write_bytes(b"new")
        update.install_and_start(new, exe)
        assert exe.read_bytes() == b"new" and process.poll() is None
    finally:
        process.kill()
        process.wait()


# ------------------------------------------------------ строка обновления

def wait(qt_app, condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "не дождались"
        qt_app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def frozen(typesetter, exe, monkeypatch):
    """Окно, запущенное будто бы из .exe версии 1.1."""
    from rus_peanuts.ui import update_bar
    monkeypatch.setattr(update, "is_frozen", lambda: True)
    monkeypatch.setattr(update, "current_build", lambda: BUILD)
    monkeypatch.setattr(update_bar.sys, "executable", str(exe))
    return typesetter.win


def test_update_from_found_to_restart(frozen, releases, exe, qt_app, monkeypatch):
    from rus_peanuts.ui import main_window
    releases(manifest())
    bar = frozen.updates
    bar.check(quiet=True)
    wait(qt_app, lambda: not bar.busy)
    assert not bar.isHidden() and "1.2" in bar.label.text() and bar.btn_action.text() == "Обновить"
    bar.btn_action.click()
    wait(qt_app, lambda: not bar.busy)
    assert bar.btn_action.text() == "Перезапустить"

    started = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda cmd, env: started.append(cmd))
    monkeypatch.setattr(frozen, "_confirm_unsaved", lambda: False)
    bar.btn_action.click()                      # передумал: есть несохранённое
    assert not started and exe.read_bytes() == b"old"
    asked = []
    monkeypatch.setattr(frozen, "_confirm_unsaved", lambda: asked.append(1) or True)
    frozen.show()
    bar.btn_action.click()
    assert started == [[str(exe)]] and exe.read_bytes() == EXE
    assert len(asked) == 1 and not frozen.isVisible()
    assert main_window.sys.executable == str(exe)


def test_quiet_check_says_nothing_without_news_or_connection(frozen, releases, qt_app, monkeypatch):
    bar = frozen.updates
    bar.check(quiet=True)                       # релиз без update.json
    wait(qt_app, lambda: not bar.busy)
    assert bar.isHidden()
    monkeypatch.setenv(update.RELEASES_ENV, "http://127.0.0.1:9")
    bar.check(quiet=True)
    wait(qt_app, lambda: not bar.busy)
    assert bar.isHidden()
    bar.check()                                 # из меню — ответ есть всегда
    wait(qt_app, lambda: not bar.busy)
    assert not bar.isHidden() and "нет связи" in bar.label.text()


def test_full_archive_opens_the_page(frozen, releases, qt_app, monkeypatch):
    from rus_peanuts.ui import update_bar
    releases(manifest(builds={}))
    opened = []
    monkeypatch.setattr(update_bar.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    bar = frozen.updates
    bar.check()
    wait(qt_app, lambda: not bar.busy)
    bar.btn_action.click()
    assert opened[0].endswith("/latest")


def test_from_sources_nothing_is_checked(typesetter):
    bar = typesetter.win.updates
    bar.check(quiet=True)
    assert bar.isHidden() and not bar.busy
    bar.check()
    assert "исходников" in bar.label.text()


# ---------------------------------------------------------- сборка релиза

@pytest.fixture
def release(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    import release
    return release


def test_changelog_has_notes_for_the_current_version(release):
    from rus_peanuts import __version__
    assert release.notes(__version__, (ROOT / "CHANGELOG.md").read_text("utf-8")).startswith("- ")
    assert release.notes("1.1", "## 1.1\n- а\n\n## 1.0\n- б\n") == "- а"
    with pytest.raises(SystemExit):
        release.notes("1.2", "## 1.1\n- а\n")


def test_fingerprint_notices_any_change(release, tmp_path):
    (tmp_path / "a.dll").write_bytes(b"1")
    first = release.fingerprint(tmp_path)
    (tmp_path / update.BUILD_FILE).write_text("{}")
    assert release.fingerprint(tmp_path) == first
    (tmp_path / "a.dll").rename(tmp_path / "b.dll")
    assert release.fingerprint(tmp_path) != first
