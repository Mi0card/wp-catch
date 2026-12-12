import json
import sys
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from PySide6.QtCore import (
    QProcess,
    Qt,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from . import store
from .catalog import CATALOGS
from .watchlist import (
    VersionItem,
)


def process(parent, *args):
    job = QProcess(parent)
    job.setProgram(sys.executable)
    job.setArguments(["-m", "wp_catch", *args])
    return job


class AddListing(QDialog):
    def __init__(self, parent, entry=None, initial_section=store.PLUGIN_SECTION):
        super().__init__(parent)
        self.setWindowTitle("Edit listing" if entry else "Add plugin or theme")
        self.resize(640, 160)
        self.source = QComboBox()
        self.source.addItems(CATALOGS)
        self.source.setCurrentText(initial_section)
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.name.lineEdit().setPlaceholderText("Type or select a GPLDL listing name")
        self.subfolder = QLineEdit()
        self.subfolder.setPlaceholderText("Optional, e.g. Crocoblock")
        self.download_folder = QLineEdit()
        self.download_folder.setPlaceholderText("Optional, uses the catalog folder when blank")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.choose_download_folder)
        destination = QHBoxLayout()
        destination.addWidget(self.download_folder, 1)
        destination.addWidget(browse)
        self.status = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QFormLayout(self)
        layout.addRow("Catalog", self.source)
        layout.addRow("Listing", self.name)
        layout.addRow("Download folder override", destination)
        layout.addRow("Download subfolder", self.subfolder)
        layout.addRow(self.status)
        layout.addRow(buttons)
        self.job = None
        if entry:
            self.source.setCurrentText(entry["section"])
            self.subfolder.setText(entry.get("subfolder", ""))
            self.download_folder.setText(entry.get("download_folder", ""))
        self.source.currentTextChanged.connect(self.load_catalog)
        self.load_catalog(self.source.currentText())
        if entry:
            self.name.setEditText(entry["name"])

    def choose_download_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose download folder override", self.download_folder.text()
        )
        if folder:
            self.download_folder.setText(folder)

    def load_catalog(self, section):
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
        if not name:
            self.status.setText("Choose a listing or enter its exact GPLDL name.")
            return
        try:
            self.listing = store.plugin(
                name,
                section=self.source.currentText(),
                subfolder=self.subfolder.text(),
                download_folder=self.download_folder.text(),
            )
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        super().accept()


class WatchlistDialogs:
    def show_about(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About WP Catch")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(dialog)
        try:
            version_text = f"Version {version('wp-catch')}"
        except PackageNotFoundError:
            version_text = "Development build"
        layout.addWidget(QLabel(f"WP Catch · {version_text}"))
        layout.addWidget(
            QLabel(
                "Watch WordPress plugins, themes, and WooCommerce\n"
                "extensions on GPLDL and download their ZIP archives."
            )
        )
        repository = QLabel(
            '<a href="https://github.com/Mi0card/wp-catch">WP Catch on GitHub</a> · <a href="https://github.com/Mi0card/wp-catch/releases">Releases</a>'
        )
        repository.setTextFormat(Qt.TextFormat.RichText)
        repository.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        repository.setOpenExternalLinks(True)
        layout.addWidget(repository)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()

    def show_history(self, entry=None):
        try:
            events = store.load().get("history", [])
        except (OSError, ValueError) as exc:
            self.show_message(f"Could not load update history · {exc}")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Update history · {entry['name']}" if entry else "Update history")
        dialog.resize(920, 460)
        layout = QVBoxLayout(dialog)
        if entry:
            key = store.listing_key(entry)
            events = [event for event in events if store.listing_key(event) == key]
        if events:
            table = QTableWidget(len(events), 5)
            table.setHorizontalHeaderLabels(["Date", "Name", "Catalog", "Version", "Event"])
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setAlternatingRowColors(True)
            table.verticalHeader().hide()
            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for index, event in enumerate(reversed(events)):
                date = datetime.fromisoformat(event["date"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                columns = (date, event["name"], event["section"], event["version"], event["action"])
                for column, value in enumerate(columns):
                    item = VersionItem(value) if column == 3 else QTableWidgetItem(value)
                    item.setToolTip(value)
                    table.setItem(index, column, item)
            table.setSortingEnabled(True)
            table.sortItems(0, Qt.SortOrder.DescendingOrder)
            layout.addWidget(table)
        else:
            layout.addWidget(
                QLabel("No update history yet. New version detections and ZIP downloads will appear here.")
            )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def import_list(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Import watchlist")
        dialog.resize(600, 370)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Paste one GPLDL product name per line. Use Name | Subfolder to group downloads."))
        names = QPlainTextEdit()
        names.setPlaceholderText("JetEngine | Crocoblock\nBricks - Bricks WordPress Theme")
        layout.addWidget(names)
        load = QPushButton("Load text file…")
        layout.addWidget(load)

        def load_text():
            path, _ = QFileDialog.getOpenFileName(
                dialog, "Load watchlist names", "", "Text files (*.txt);;All files (*)"
            )
            if path:
                try:
                    names.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(dialog, "Could not read the list", str(exc))

        load.clicked.connect(load_text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Find matches")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() and names.toPlainText().strip():
            self.launch(
                "--match-import",
                "Matching against GPLDL catalogs…",
                names.toPlainText().encode("utf-8"),
                self.preview_import,
            )
        dialog.deleteLater()

    def preview_import(self, output):
        result = json.loads(output)
        existing = {store.listing_key(row) for row in store.load()["plugins"]}
        additions, skipped = [], result["skipped"]
        for entry in result["matches"]:
            key = store.listing_key(entry)
            if key in existing:
                skipped.append(f"{entry['name']} · Already listed")
                continue
            existing.add(key)
            additions.append(store.plugin(entry["name"], section=entry["section"], subfolder=entry["subfolder"]))
        dialog = QDialog(self)
        dialog.setWindowTitle("Review watchlist import")
        dialog.resize(720, 450)
        layout = QVBoxLayout(dialog)
        summary = QPlainTextEdit()
        summary.setReadOnly(True)
        lines = [f"Ready to add: {len(additions)}"]
        lines.extend(
            f"{row['name']}  [{row['section']}]" + (f" → {row['subfolder']}" if row["subfolder"] else "")
            for row in additions
        )
        if skipped:
            lines.extend(["", "Skipped", *skipped])
        if result["errors"]:
            lines.extend(["", "Catalog errors", *result["errors"]])
        summary.setPlainText("\n".join(lines))
        layout.addWidget(summary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        submit = buttons.button(QDialogButtonBox.StandardButton.Ok)
        submit.setText("Add matched entries")
        submit.setEnabled(bool(additions))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            count = 0

            def insert(state):
                nonlocal count
                known = {store.listing_key(row) for row in state["plugins"]}
                rows = [row for row in additions if store.listing_key(row) not in known]
                state["plugins"].extend(rows)
                count = len(rows)

            if self.apply(insert):
                self.show_message(f"Added {count} entries.")
        else:
            self.show_message()
        dialog.deleteLater()

    def sign_in(self):
        dialog = QDialog(self.settings_dialog)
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
