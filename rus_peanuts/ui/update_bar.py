"""Строка обновления над вкладками: видна, только когда есть что сказать."""
import sys
import threading
from pathlib import Path

from qtpy.QtCore import QObject, Qt, QUrl, Signal
from qtpy.QtGui import QDesktopServices
from qtpy.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton

from rus_peanuts import __version__, update


class _Job(QObject):
    """Работа с сетью в фоновом потоке; сигналы приходят в поток окна."""
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int)

    def start(self, work) -> None:
        threading.Thread(target=self._run, args=(work,), daemon=True).start()

    def _run(self, work) -> None:
        try:
            try:
                result = work(self.progress.emit)
            except update.UpdateError as e:
                self.failed.emit(str(e))
            else:
                self.done.emit(result)
        except RuntimeError:
            pass        # окно уже закрыли


class UpdateBar(QFrame):
    """`restart(file)` — окно спрашивает про несохранённое, ставит скачанный файл и закрывается."""

    def __init__(self, restart):
        super().__init__()
        self.restart = restart
        self.update_info: update.Update | None = None
        self._job: _Job | None = None
        self._quiet = False
        self._action = None
        self.setObjectName("updateBar")
        self.setStyleSheet(
            "#updateBar { background: #4cc2ff; border-radius: 4px; } #updateBar QLabel { color: #111; }"
            "#updateBar QPushButton { background: white; color: #111; border: none; border-radius: 4px; padding: 5px 14px; }"
            "#updateBar QPushButton:hover { background: #e3f5ff; } #updateBar QPushButton:pressed { background: #c2e8fc; }")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 10, 4)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.btn_notes = QPushButton("Что нового")
        self.btn_notes.clicked.connect(self.show_notes)
        self.btn_action = QPushButton()
        self.btn_action.clicked.connect(lambda: self._action())
        self.btn_later = QPushButton("Позже")
        self.btn_later.clicked.connect(self.hide)
        row.addWidget(self.label, stretch=1)
        for b in (self.btn_notes, self.btn_action, self.btn_later):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(b)
        self.hide()

    def _show(self, text, action=None, slot=None, later="Позже") -> None:
        self.label.setText(text)
        self._action = slot
        self.btn_action.setText(action or "")
        self.btn_action.setVisible(slot is not None)
        self.btn_notes.setVisible(bool(self.update_info and self.update_info.notes))
        self.btn_later.setText(later)
        self.show()

    def _start(self, work, done, failed, progress=None) -> None:
        self._job = _Job(self)
        self._job.done.connect(done)
        self._job.failed.connect(failed)
        if progress:
            self._job.progress.connect(progress)
        self._job.start(work)

    @property
    def busy(self) -> bool:
        return self._job is not None

    # ------------------------------------------------------------- проверка

    def check(self, quiet: bool = False) -> None:
        """`quiet` — проверка при запуске: без новой версии и без интернета ничего не показывает."""
        if self.update_info is not None:        # уже нашли (а может, и качаем) — показать снова
            self.show()
            return
        if self.busy:                           # ещё идёт проверка при запуске — ответим и на эту просьбу
            self._quiet = quiet
            return
        if not update.is_frozen():
            if not quiet:
                self._show("Программа запущена из исходников — обновляй её через git pull.", later="Закрыть")
            return
        self._quiet = quiet
        if not quiet:
            self._show("Проверяю обновления…", later="Закрыть")
        build = update.current_build()
        self._start(lambda progress: update.check(build), self._checked, self._check_failed)

    def _checked(self, found) -> None:
        self._job = None
        self.update_info = found
        if found is None:
            if not self._quiet:
                self._show(f"У тебя последняя версия — {__version__}.", later="Закрыть")
        else:
            self._offer()

    def _offer(self) -> None:
        text = f"Вышла версия {self.update_info.version} (у тебя {__version__})."
        if self.update_info.url:
            self._show(text, "Обновить", self.download)
        else:
            self._show(text + " Её надо скачать архивом целиком.", "Открыть страницу", self.open_page)

    def _check_failed(self, message) -> None:
        self._job = None
        if not self._quiet:
            self._show(f"Не удалось проверить обновления: {message}.", "Открыть страницу", self.open_page, "Закрыть")

    # ------------------------------------------------------------ установка

    def download(self) -> None:
        if self.busy:
            return
        info, exe = self.update_info, Path(sys.executable)
        self._progress(0)
        self._start(lambda progress: update.download(info, exe, progress),
                    self._downloaded, self._download_failed, self._progress)

    def _progress(self, percent) -> None:
        text = f"Качаю версию {self.update_info.version}: {percent}%. Можно работать дальше."
        if percent:
            self.label.setText(text)
        else:
            self._show(text, later="Скрыть")

    def _downloaded(self, file) -> None:
        self._job = None
        self._show(f"Версия {self.update_info.version} скачана. Осталось перезапустить программу.",
                   "Перезапустить", lambda: self.restart(file))

    def _download_failed(self, message) -> None:
        self._job = None
        self._show(f"Не удалось обновиться: {message}.", "Ещё раз", self.download)

    def show_notes(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(f"Что нового в {self.update_info.version}")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(self.update_info.notes)
        box.exec()

    def open_page(self) -> None:
        QDesktopServices.openUrl(QUrl(update.releases_url() + "/latest"))
