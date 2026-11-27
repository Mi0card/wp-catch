import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import store
from .catalog import CATALOGS, THEME_SECTION
from .download import SLUG


def process(parent, *args):
    job = QProcess(parent)
    job.setProgram(sys.executable)
    job.setArguments(["-m", "wp_catch", *args])
    return job


class AddListing(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Add plugin or theme")
        self.resize(640, 160)
        self.source = QComboBox()
        self.source.addItems(CATALOGS)
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.name.lineEdit().setPlaceholderText("Type or select a GPLDL listing name")
        self.slug = QLineEdit()
        self.slug_label = QLabel()
        self.slug_label.setBuddy(self.slug)
        self.status = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QFormLayout(self)
        layout.addRow("Catalog", self.source)
        layout.addRow("Listing", self.name)
        layout.addRow(self.slug_label, self.slug)
        layout.addRow(self.status)
        layout.addRow(buttons)
        self.job = None
        self.source.currentTextChanged.connect(self.load_catalog)
        self.load_catalog(self.source.currentText())

    def load_catalog(self, section):
        theme = section == THEME_SECTION
        self.slug_label.setText("Theme folder" if theme else "Plugin folder")
        self.slug.setPlaceholderText("e.g. bricks" if theme else "e.g. jet-engine")
        if self.job:
            self.job.kill()
        self.name.clear()
        self.status.setText("Loading listings…")
        self.job = process(self, "--catalog", section)
        self.job.finished.connect(self.catalog_loaded)
        self.job.finished.connect(self.job.deleteLater)
        self.job.start()

    def catalog_loaded(self, code):
        job = self.sender()
        if job != self.job:
            return
        self.job = None
        if code:
            self.status.setText("Catalog unavailable. You can enter the exact listing name.")
        else:
            value = self.name.currentText()
            self.name.addItems(json.loads(bytes(job.readAllStandardOutput())))
            self.name.setEditText(value)
            self.status.clear()

    def done(self, result):
        if self.job:
            job, self.job = self.job, None
            job.kill()
            job.waitForFinished(1000)
        super().done(result)

    def accept(self):
        name = self.name.currentText().strip()
        slug = self.slug.text().strip()
        if not name or not SLUG.fullmatch(slug):
            self.status.setText("Enter a listing name and a valid WordPress folder name.")
            return
        self.listing = store.plugin(name, slug, self.source.currentText())
        super().accept()


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WP Catch")
        self.resize(1040, 440)
        self.job = None
        self.snapshot = None
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "GPLDL version", "Downloaded", "Status"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for column in (0, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.actions = []
        for label, callback in (
            ("Check now", lambda: self.launch("--check", "Checking GPLDL…")),
            ("Download pending", lambda: self.launch("--download", "Checking and downloading…")),
            ("Sign in to GPLDL", self.sign_in),
            ("Add plugin or theme", self.add),
            ("Remove selected", self.remove),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)
            self.actions.append(button)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.table)

        folder_controls = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setTextFormat(Qt.TextFormat.PlainText)
        choose = QPushButton("Choose folder…")
        choose.clicked.connect(self.choose_folder)
        self.actions.append(choose)
        open_folder = QPushButton("Open folder")
        open_folder.clicked.connect(self.open_folder)
        folder_controls.addWidget(self.folder_label, 1)
        folder_controls.addWidget(choose)
        folder_controls.addWidget(open_folder)
        layout.addLayout(folder_controls)

        background = QHBoxLayout()
        self.automatic = QCheckBox("Download automatically during scheduled checks")
        self.automatic.toggled.connect(self.set_automatic)
        self.actions.append(self.automatic)
        background.addWidget(self.automatic)
        background.addStretch()
        for label, arg in (("Enable 6-hour checks", "--enable-timer"), ("Disable checks", "--disable-timer")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, flag=arg: self.launch(flag, "Updating background checks…"))
            background.addWidget(button)
            self.actions.append(button)
        layout.addLayout(background)
        self.summary = QLabel()
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        layout.addWidget(self.message)
        self.refresh()
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.refresh)
        self.poller.start(2500)

    def refresh(self):
        try:
            state = store.load()
        except (ValueError, OSError) as exc:
            self.message.setText(f"Could not load watchlist · {exc}")
            return
        if state == self.snapshot:
            return
        self.snapshot = state
        selected = self.table.currentRow()
        self.table.setRowCount(len(state["plugins"]))
        for row, plugin in enumerate(state["plugins"]):
            for column, key in enumerate(("name", "latest", "downloaded", "status")):
                item = QTableWidgetItem(plugin[key] or "—")
                item.setToolTip(plugin[key])
                self.table.setItem(row, column, item)
        if 0 <= selected < self.table.rowCount():
            self.table.selectRow(selected)
        self.folder_label.setText(state["folder"])
        self.automatic.blockSignals(True)
        self.automatic.setChecked(state["auto_download"])
        self.automatic.blockSignals(False)
        checked_at = state["last_check"]
        self.summary.setText(
            f"Last checked {datetime.fromisoformat(checked_at).astimezone():%d %b %Y, %H:%M}"
            if checked_at else "No checks yet"
        )

    def apply(self, edit):
        try:
            with store.lock():
                state = store.load()
                edit(state)
                store.save(state)
        except (RuntimeError, ValueError, OSError) as exc:
            self.snapshot = None
            self.message.setText(str(exc))
        else:
            self.message.clear()
        self.refresh()

    def add(self):
        dialog = AddListing(self)
        if not dialog.exec():
            return

        def insert(state):
            if any(row["slug"] == dialog.listing["slug"] for row in state["plugins"]):
                raise ValueError("That WordPress folder name is already on the watchlist.")
            state["plugins"].append(dialog.listing)

        self.apply(insert)

    def remove(self):
        index = self.table.currentRow()
        if index < 0:
            self.message.setText("Select a listing to remove it.")
            return
        slug = self.snapshot["plugins"][index]["slug"]

        def remove_plugin(state):
            state["plugins"] = [row for row in state["plugins"] if row["slug"] != slug]

        self.apply(remove_plugin)

    def choose_folder(self):
        if self.snapshot is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.snapshot["folder"])
        if folder and folder != self.snapshot["folder"]:
            def change_folder(state):
                state["folder"] = folder
                for row in state["plugins"]:
                    row["downloaded"] = ""
                    row["status"] = "Waiting for check"

            self.apply(change_folder)

    def open_folder(self):
        if self.snapshot:
            try:
                folder = Path(self.snapshot["folder"]).expanduser()
                folder.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            except OSError as exc:
                self.message.setText(str(exc))

    def set_automatic(self, enabled):
        self.apply(lambda state: state.update(auto_download=enabled))

    def sign_in(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Sign in to GPLDL")
        layout = QFormLayout(dialog)
        username = QLineEdit(dialog)
        password = QLineEdit(dialog)
        password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addRow("Username or email", username)
        layout.addRow("Password", password)
        layout.addRow(QLabel("WP Catch saves the GPLDL session on this computer."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        submit = buttons.button(QDialogButtonBox.StandardButton.Ok)
        submit.setEnabled(False)

        def update_submit():
            submit.setEnabled(bool(username.text().strip() and password.text()))

        username.textChanged.connect(update_submit)
        password.textChanged.connect(update_submit)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec():
            payload = json.dumps([username.text(), password.text()]).encode("utf-8")
            password.clear()
            self.launch("--sign-in", "Signing in to GPLDL…", payload)
        dialog.deleteLater()

    def launch(self, arg, label, payload=None):
        if self.job:
            return
        self.message.setText(label)
        job = self.job = process(self, arg)
        job.finished.connect(self.finished)
        if payload is not None:
            def send_credentials():
                nonlocal payload
                job.write(payload)
                job.closeWriteChannel()
                payload = None

            job.started.connect(send_credentials)
        for action in self.actions:
            action.setEnabled(False)
        job.start()

    def finished(self, code):
        job, self.job = self.job, None
        error = bytes(job.readAllStandardError()).decode(errors="replace").strip()
        output = bytes(job.readAllStandardOutput()).decode(errors="replace").strip()
        self.message.setText((error or output or "Command failed.") if code else output or "Done.")
        job.deleteLater()
        for action in self.actions:
            action.setEnabled(True)
        self.refresh()

    def closeEvent(self, event):
        if self.job:
            QMessageBox.information(self, "WP Catch", "Finish the current action before closing WP Catch.")
            event.ignore()
        else:
            super().closeEvent(event)


def run():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("WP Catch")
    window = Window()
    window.show()
    return app.exec()
