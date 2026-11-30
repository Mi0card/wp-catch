import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from packaging.version import Version
from PySide6.QtCore import QByteArray, QEvent, QProcess, QSettings, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QGroupBox, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QSystemTrayIcon, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import store
from .catalog import CATALOGS, THEME_SECTION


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
        self.download_folder.setPlaceholderText("Optional, uses the tab folder when blank")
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
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder override", self.download_folder.text())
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
                name, section=self.source.currentText(), subfolder=self.subfolder.text(),
                download_folder=self.download_folder.text(),
            )
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        super().accept()


class VersionItem(QTableWidgetItem):
    def __init__(self, value):
        super().__init__(value or "—")
        self.order = (bool(value), Version(value or "0"))

    def __lt__(self, other):
        return self.order < other.order


class WatchlistTable(QTableWidget):
    FIELDS = ("name", "latest", "downloaded", "status", "subfolder", "download_folder")

    def __init__(self, settings, settings_key):
        super().__init__(0, len(self.FIELDS))
        self.settings = settings
        self.settings_key = settings_key
        self.setHorizontalHeaderLabels(["Name", "GPLDL version", "Downloaded", "Status", "Subfolder", "Folder override"])
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().hide()
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((350, 110, 105, 220, 125, 80)):
            self.setColumnWidth(column, width)
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        state = settings.value(settings_key)
        if isinstance(state, QByteArray):
            header.restoreState(state)
        if not settings.contains(f"{settings_key}-indicator"):
            self.setColumnWidth(5, 80)
        self.setSortingEnabled(True)

    def selected_key(self):
        item = self.item(self.currentRow(), 0)
        if item is None:
            return None
        return tuple(item.data(Qt.ItemDataRole.UserRole))

    def populate(self, rows):
        selected = self.selected_key()
        self.setSortingEnabled(False)
        self.clearContents()
        self.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, key in enumerate(self.FIELDS):
                value = row.get(key, "")
                if key == "download_folder":
                    item = QTableWidgetItem("●" if value else "")
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                else:
                    item = VersionItem(value) if column in (1, 2) else QTableWidgetItem(value or "—")
                item.setToolTip(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, store.listing_key(row))
                self.setItem(index, column, item)
        self.setSortingEnabled(True)
        if selected:
            for index in range(self.rowCount()):
                if tuple(self.item(index, 0).data(Qt.ItemDataRole.UserRole)) == selected:
                    self.selectRow(index)
                    return
        self.setCurrentCell(-1, -1)

    def save_layout(self):
        self.settings.setValue(self.settings_key, self.horizontalHeader().saveState())
        self.settings.setValue(f"{self.settings_key}-indicator", True)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WP Catch")
        self.resize(1200, 680)
        self.job = None
        self.snapshot = None
        self.quitting = False
        self.settings = QSettings("WP Catch", "WP Catch")
        geometry = self.settings.value("window-geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        self.tabs = QTabWidget()
        self.plugins_table = WatchlistTable(self.settings, "plugins-header")
        self.themes_table = WatchlistTable(self.settings, "themes-header")
        self.tabs.addTab(self.plugins_table, "Plugins")
        self.tabs.addTab(self.themes_table, "Themes")
        for table in (self.plugins_table, self.themes_table):
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(lambda point, table=table: self.listing_menu(table, point))

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.actions = []
        for label, callback in (
            ("Check now", lambda: self.launch("--check", "Checking GPLDL…")),
            ("Download pending", lambda: self.launch("--download", "Checking and downloading…")),
            ("Add plugin or theme", self.add),
            ("Import list…", self.import_list),
            ("Edit selected", self.edit),
            ("Remove selected", self.remove),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)
            self.actions.append(button)
        controls.addStretch()
        history = QPushButton("History…")
        history.clicked.connect(lambda: self.show_history())
        controls.addWidget(history)
        settings = QPushButton("Settings…")
        settings.clicked.connect(self.open_settings)
        controls.addWidget(settings)
        layout.addLayout(controls)
        layout.addWidget(self.tabs)

        folder_controls = QHBoxLayout()
        self.folder_label = QLabel()
        self.folder_label.setTextFormat(Qt.TextFormat.PlainText)
        open_folder = QPushButton("Open folder")
        open_folder.clicked.connect(self.open_folder)
        folder_controls.addWidget(self.folder_label, 1)
        folder_controls.addWidget(open_folder)
        layout.addLayout(folder_controls)

        self.systemctl = shutil.which("systemctl") if sys.platform.startswith("linux") else None
        self.timer_query = QProcess(self)
        self.timer_query.finished.connect(self.timer_status_received)
        self.timer_query.errorOccurred.connect(self.timer_status_error)
        self.timer_poller = QTimer(self)
        self.timer_poller.timeout.connect(self.refresh_timer_status)
        self.settings_dialog = self.build_settings()
        self.tabs.currentChanged.connect(self.update_folder_label)
        self.account_query = process(self, "--account-status")
        self.account_query.finished.connect(self.account_status_received)
        self.account_query.errorOccurred.connect(self.account_status_error)
        if self.systemctl:
            self.timer_poller.start(15_000)
            self.refresh_timer_status()
        self.summary = QLabel()
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        layout.addWidget(self.message)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.refresh)
        self.poller.start(2500)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("WP Catch")
        self.tray_menu = QMenu(self)
        self.tray_menu.addAction("Open WP Catch", self.restore_from_tray)
        self.tray_menu.addAction("Quit", self.quit_from_tray)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self.tray_activated)
        self.refresh()

    def build_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("WP Catch Settings")
        dialog.resize(680, 430)
        layout = QVBoxLayout(dialog)
        downloads = QGroupBox("Downloads")
        folders = QFormLayout(downloads)
        self.folder_paths = {}
        for theme, label in ((False, "Plugins folder"), (True, "Themes folder")):
            row = QHBoxLayout()
            path = QLabel()
            path.setTextFormat(Qt.TextFormat.PlainText)
            path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.folder_paths[theme] = path
            row.addWidget(path, 1)
            choose = QPushButton("Choose folder…")
            choose.clicked.connect(lambda checked=False, theme=theme: self.choose_folder(theme))
            self.actions.append(choose)
            row.addWidget(choose)
            folders.addRow(label, row)
        sign_in = QPushButton("Sign in to GPLDL")
        sign_in.clicked.connect(self.sign_in)
        self.actions.append(sign_in)
        account = QVBoxLayout()
        account.addWidget(sign_in, alignment=Qt.AlignmentFlag.AlignLeft)
        self.settings_account_status = QLabel("Checking…")
        account.addWidget(self.settings_account_status)
        folders.addRow("GPLDL account", account)
        layout.addWidget(downloads)

        schedule = QGroupBox("Scheduled checks")
        schedule_layout = QFormLayout(schedule)
        self.timer_status = QLabel("Checking…" if self.systemctl else "Requires Linux with systemd")
        self.timer_status.setTextFormat(Qt.TextFormat.PlainText)
        schedule_layout.addRow("Status", self.timer_status)
        self.interval = QComboBox(schedule)
        for hours in store.SCHEDULE_INTERVALS:
            self.interval.addItem("Every hour" if hours == 1 else f"Every {hours} hours", hours)
        self.interval.currentIndexChanged.connect(
            lambda index: self.save_option("schedule_hours", self.interval.itemData(index))
        )
        self.automatic = QCheckBox("Download new ZIPs after a scheduled check", schedule)
        self.automatic.toggled.connect(lambda enabled: self.save_option("auto_download", enabled))
        if self.systemctl:
            schedule_layout.addRow("Interval", self.interval)
            schedule_layout.addRow(self.automatic)
            self.actions.extend((self.interval, self.automatic))
            controls = QHBoxLayout()
            for label, arg in (("Enable / apply schedule", "--enable-timer"), ("Disable schedule", "--disable-timer")):
                button = QPushButton(label)
                button.clicked.connect(lambda checked=False, flag=arg: self.launch(flag, "Updating scheduled checks…"))
                self.actions.append(button)
                controls.addWidget(button)
            controls.addStretch()
            schedule_layout.addRow(controls)
        else:
            self.interval.hide()
            self.automatic.hide()
        layout.addWidget(schedule)

        tray = QGroupBox("System tray")
        tray_layout = QVBoxLayout(tray)
        self.minimize_option = QCheckBox("Minimize to tray")
        self.minimize_option.toggled.connect(lambda enabled: self.save_option("minimize_to_tray", enabled))
        self.close_option = QCheckBox("Close to tray")
        self.close_option.toggled.connect(lambda enabled: self.save_option("close_to_tray", enabled))
        tray_layout.addWidget(self.minimize_option)
        tray_layout.addWidget(self.close_option)
        layout.addWidget(tray)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addStretch()
        layout.addWidget(buttons)
        return dialog

    def open_settings(self):
        self.refresh_account_status()
        self.settings_dialog.open()

    def refresh_account_status(self):
        if self.account_query.state() == QProcess.ProcessState.NotRunning:
            self.set_account_status("Checking…")
            self.account_query.start()

    def set_account_status(self, status, detail=""):
        self.settings_account_status.setText(status)
        self.settings_account_status.setToolTip(detail)

    def account_status_received(self, code):
        status = bytes(self.account_query.readAllStandardOutput()).decode(errors="replace").strip()
        error = bytes(self.account_query.readAllStandardError()).decode(errors="replace").strip()
        if code or status not in {"Signed in", "Signed out"}:
            self.set_account_status("Could not verify", error)
        else:
            self.set_account_status(status)

    def account_status_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_account_status("Could not verify", self.account_query.errorString())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self, self.minimize_to_tray)

    def minimize_to_tray(self):
        if (self.minimize_option.isChecked() and self.isMinimized() and self.isVisible()
                and QSystemTrayIcon.isSystemTrayAvailable()):
            self.tray.show()
            self.hide()

    def restore_from_tray(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_from_tray()

    def quit_from_tray(self):
        if self.job:
            self.restore_from_tray()
        QTimer.singleShot(0, self, self.exit_app)

    def exit_app(self):
        self.quitting = True
        if not self.close():
            self.quitting = False

    def refresh_timer_status(self):
        if self.systemctl and self.timer_query.state() == QProcess.ProcessState.NotRunning:
            self.timer_query.start(self.systemctl, [
                "--user", "show", "wp-catch.timer",
                "--property=LoadState", "--property=UnitFileState", "--property=ActiveState",
            ])

    def timer_status_received(self, code):
        output = bytes(self.timer_query.readAllStandardOutput()).decode(errors="replace")
        error = bytes(self.timer_query.readAllStandardError()).decode(errors="replace").strip()
        values = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        load = values.get("LoadState")
        if load == "not-found":
            status = "Disabled"
        elif code or not load:
            status = "Unavailable"
        else:
            enabled = values.get("UnitFileState") in {"enabled", "enabled-runtime"}
            active = values.get("ActiveState") == "active"
            if enabled:
                status = "Enabled" if active else "Enabled, timer stopped"
            else:
                status = "Running for this session" if active else "Disabled"
        self.timer_status.setText(status)
        self.timer_status.setToolTip(error if status == "Unavailable" else "")

    def timer_status_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timer_status.setText("Unavailable")
            self.timer_status.setToolTip(self.timer_query.errorString())

    def refresh(self):
        try:
            state = store.load()
            for row in state["plugins"]:
                store.reconcile_download(state, row)
        except (ValueError, OSError) as exc:
            self.message.setText(f"Could not load watchlist · {exc}")
            return
        if state == self.snapshot:
            return
        self.snapshot = state
        plugins, themes = [], []
        for row in state["plugins"]:
            (themes if row["section"] == THEME_SECTION else plugins).append(row)
        self.plugins_table.populate(plugins)
        self.themes_table.populate(themes)
        self.update_folder_label()
        for theme, label in self.folder_paths.items():
            label.setText(str(store.download_root(state, theme=theme)))
        for checkbox, checked in (
            (self.automatic, state["auto_download"]),
            (self.minimize_option, state.get("minimize_to_tray", True)),
            (self.close_option, state.get("close_to_tray", False)),
        ):
            checkbox.blockSignals(True)
            checkbox.setChecked(checked)
            checkbox.blockSignals(False)
        self.interval.blockSignals(True)
        self.interval.setCurrentIndex(self.interval.findData(store.schedule_hours(state)))
        self.interval.blockSignals(False)
        tray_enabled = self.minimize_option.isChecked() or self.close_option.isChecked()
        self.tray.setVisible(tray_enabled and QSystemTrayIcon.isSystemTrayAvailable())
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
            return True
        self.refresh()
        return False

    def add(self):
        self.edit_listing()

    def selected_listing(self):
        key = self.tabs.currentWidget().selected_key()
        if key and self.snapshot:
            for row in self.snapshot["plugins"]:
                if store.listing_key(row) == key:
                    return row
        self.message.setText("Select a listing first.")
        return None

    def edit(self):
        entry = self.selected_listing()
        if entry:
            self.edit_listing(entry)

    def edit_listing(self, previous=None):
        section = THEME_SECTION if self.on_themes_tab() else store.PLUGIN_SECTION
        dialog = AddListing(self, previous, section)
        if not dialog.exec():
            return
        new = dialog.listing
        old_key = store.listing_key(previous) if previous else None
        new_key = store.listing_key(new)

        def update(state):
            rows = state["plugins"]
            indexes = {store.listing_key(row): index for index, row in enumerate(rows)}
            if new_key != old_key and new_key in indexes:
                raise ValueError("This listing is already on the watchlist.")
            if old_key is None:
                rows.append(new)
                return
            if old_key not in indexes:
                raise ValueError("This listing is no longer on the watchlist.")
            index = indexes[old_key]
            if new_key == old_key:
                row = rows[index]
                if row["downloaded"]:
                    row.setdefault("downloaded_root", str(store.listing_root(state, row, previous=True)))
                    row.setdefault("downloaded_subfolder", row.get("subfolder", ""))
                row["subfolder"] = new["subfolder"]
                row["download_folder"] = new["download_folder"]
            else:
                rows[index] = new

        self.apply(update)

    def listing_menu(self, table, point):
        item = table.itemAt(point)
        if self.job or item is None:
            return
        table.selectRow(item.row())
        entry = self.selected_listing()
        if not entry:
            return
        menu = QMenu(self)
        check = menu.addAction("Check now")
        download = menu.addAction("Download latest ZIP")
        show_zip = menu.addAction("Show ZIP in folder")
        show_zip.setEnabled(store.downloaded_archive(self.snapshot, entry) is not None)
        history = menu.addAction("Update history…")
        edit = menu.addAction("Edit…")
        menu.addSeparator()
        remove = menu.addAction("Remove from watchlist…")
        action = menu.exec(table.viewport().mapToGlobal(point))
        menu.deleteLater()

        key = store.listing_key(entry)
        if action is check:
            self.launch("--check", f"Checking {entry['name']}…", arguments=("--listing", *key))
        elif action is download:
            self.launch("--download", f"Checking and downloading {entry['name']}…", arguments=("--listing", *key))
        elif action is show_zip:
            self.show_downloaded_zip(entry)
        elif action is history:
            self.show_history(entry)
        elif action is edit:
            self.edit_listing(entry)
        elif action is remove:
            self.remove_listing(entry)

    def show_history(self, entry=None):
        try:
            events = store.load().get("history", [])
        except (OSError, ValueError) as exc:
            self.message.setText(f"Could not load update history · {exc}")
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
            layout.addWidget(QLabel("No update history yet. New version detections and ZIP downloads will appear here."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def show_downloaded_zip(self, entry):
        path = store.downloaded_archive(self.snapshot, entry)
        if path is None:
            self.refresh()
            self.message.setText("The ZIP is no longer on disk.")
            return
        if sys.platform == "win32":
            started, _ = QProcess.startDetached("explorer.exe", [f"/select,{path}"])
            if started:
                return
        elif sys.platform.startswith("linux") and shutil.which("gdbus"):
            try:
                result = subprocess.run([
                    "gdbus", "call", "--session", "--timeout", "2",
                    "--dest", "org.freedesktop.FileManager1",
                    "--object-path", "/org/freedesktop/FileManager1",
                    "--method", "org.freedesktop.FileManager1.ShowItems",
                    f"['{path.absolute().as_uri()}']", "",
                ], capture_output=True, timeout=3, check=False)
                if result.returncode == 0:
                    return
            except (OSError, subprocess.TimeoutExpired):
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def remove(self):
        entry = self.selected_listing()
        if entry:
            self.remove_listing(entry)

    def remove_listing(self, entry):
        confirm = QMessageBox(self)
        confirm.setWindowTitle("Remove listing")
        confirm.setTextFormat(Qt.TextFormat.PlainText)
        confirm.setText(f"Remove {entry['name']} from the watchlist?")
        confirm.setInformativeText("Downloaded ZIPs will stay on disk.")
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirm.setDefaultButton(QMessageBox.StandardButton.Cancel)
        confirmed = confirm.exec() == QMessageBox.StandardButton.Yes
        confirm.deleteLater()
        if confirmed:
            key = store.listing_key(entry)

            def remove(state):
                state["plugins"] = [row for row in state["plugins"] if store.listing_key(row) != key]

            self.apply(remove)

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
            path, _ = QFileDialog.getOpenFileName(dialog, "Load watchlist names", "", "Text files (*.txt);;All files (*)")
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
            self.launch("--match-import", "Matching against GPLDL catalogs…",
                        names.toPlainText().encode("utf-8"), self.preview_import)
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
        lines.extend(f"{row['name']}  [{row['section']}]"
                     + (f" → {row['subfolder']}" if row["subfolder"] else "") for row in additions)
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
                self.message.setText(f"Added {count} entries.")
        else:
            self.message.clear()
        dialog.deleteLater()

    def on_themes_tab(self):
        return self.tabs.currentWidget() is self.themes_table

    def update_folder_label(self):
        if self.snapshot:
            theme = self.on_themes_tab()
            root = store.download_root(self.snapshot, theme=theme)
            self.folder_label.setText(f"{'Themes' if theme else 'Plugins'} folder · {root}")

    def choose_folder(self, theme):
        if self.snapshot is None:
            return
        root = store.download_root(self.snapshot, theme=theme)
        label = "themes" if theme else "plugins"
        folder = QFileDialog.getExistingDirectory(self, f"Choose {label} download folder", str(root))
        if not folder or Path(folder) == root:
            return

        def change_folder(state):
            for row in state["plugins"]:
                if row["downloaded"]:
                    row.setdefault("downloaded_root", str(store.listing_root(state, row, previous=True)))
            if theme:
                state["theme_folder"] = folder
            else:
                state.setdefault("theme_folder", str(store.download_root(state, theme=True)))
                state["folder"] = folder

        self.apply(change_folder)

    def open_folder(self):
        if self.snapshot:
            try:
                folder = store.download_root(self.snapshot, theme=self.on_themes_tab())
                folder.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            except OSError as exc:
                self.message.setText(str(exc))

    def save_option(self, key, value):
        self.apply(lambda state: state.update({key: value}))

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

    def launch(self, arg, label, payload=None, callback=None, *, arguments=()):
        if self.job:
            return
        self.message.setText(label)
        job = self.job = process(self, arg, *arguments)
        job.finished.connect(lambda code: self.finished(code, callback))
        job.errorOccurred.connect(self.job_error)
        if payload is not None:
            def send_input():
                nonlocal payload
                job.write(payload)
                job.closeWriteChannel()
                payload = None

            job.started.connect(send_input)
        for action in self.actions:
            action.setEnabled(False)
        job.start()

    def job_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            detail = self.job.errorString()
            self.finished(1)
            self.message.setText(detail)

    def finished(self, code, callback=None):
        job, self.job = self.job, None
        error = bytes(job.readAllStandardError()).decode(errors="replace").strip()
        output = bytes(job.readAllStandardOutput()).decode(errors="replace").strip()
        if code or callback is None:
            self.message.setText((error or output or "Command failed.") if code else output or "Done.")
        job.deleteLater()
        for action in self.actions:
            action.setEnabled(True)
        self.refresh()
        self.refresh_timer_status()
        if self.settings_dialog.isVisible():
            self.refresh_account_status()
        if not code and callback:
            callback(output)

    def closeEvent(self, event):
        if (not self.quitting and self.close_option.isChecked()
                and QSystemTrayIcon.isSystemTrayAvailable()):
            self.tray.show()
            self.hide()
            event.ignore()
            return
        if self.job:
            QMessageBox.information(self, "WP Catch", "Finish the current action before closing WP Catch.")
            event.ignore()
        else:
            self.settings.setValue("window-geometry", self.saveGeometry())
            self.plugins_table.save_layout()
            self.themes_table.save_layout()
            self.settings.sync()
            self.poller.stop()
            self.timer_poller.stop()
            for query in (self.timer_query, self.account_query):
                if query.state() != QProcess.ProcessState.NotRunning:
                    query.kill()
                    query.waitForFinished(1000)
            self.tray.setContextMenu(None)
            self.tray.hide()
            super().closeEvent(event)


def run():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("WP Catch")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.png"))))
    app.setQuitOnLastWindowClosed(False)
    window = Window()
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    window.destroyed.connect(app.quit)
    window.show()
    return app.exec()
