import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QProcess,
    QSettings,
    QSize,
    Qt,
    QTemporaryDir,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QDesktopServices,
    QIcon,
    QPalette,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import store
from .appearance import THEME_SCHEMES, toolbar_icon
from .catalog import WOOCOMMERCE_SECTION
from .dialogs import AddListing, WatchlistDialogs, process
from .settings import SettingsPanel
from .watchlist import (
    CATALOG_FILTERS,
    CATALOG_LABELS,
    WatchlistTable,
    status_group,
)


class Window(SettingsPanel, WatchlistDialogs, QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WP Catch")
        self.resize(1200, 680)
        self.job = None
        self.snapshot = None
        self.active_download = None
        self.transfer_dir = None
        self.quitting = False
        self.settings = QSettings("WP Catch", "WP Catch")
        self.toolbar_buttons = {}
        self.system_style = QApplication.style().name()
        theme = self.settings.value("theme", "System", type=str)
        self.theme = theme if theme in THEME_SCHEMES else "System"
        if self.theme != "System":
            self.apply_theme(self.theme)
        geometry = self.settings.value("window-geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        self.watchlist = WatchlistTable(self.settings, "watchlist-header")
        self.watchlist.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.watchlist.customContextMenuRequested.connect(self.listing_menu)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(0)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.actions = []
        for label, icon, callback in (
            ("Check all", "check", lambda: self.launch("--check", "Checking GPLDL…")),
            ("Download pending", "download", lambda: self.launch("--download", "Checking and downloading…")),
            ("Add…", "add", self.add),
            ("Import…", "import", self.import_list),
            ("History…", "history", lambda: self.show_history()),
            ("Settings…", "settings", self.open_settings),
        ):
            if icon == "history":
                controls.addStretch()
            button = QPushButton(label)
            self.toolbar_buttons[button] = icon
            if icon == "download":
                self.download_button = button
                button.setToolTip("Check and download pending ZIPs across all catalogs")
            button.setIconSize(QSize(18, 18))
            button.setMinimumHeight(32)
            button.clicked.connect(callback)
            controls.addWidget(button)
            if icon in {"check", "download", "add", "import"}:
                self.actions.append(button)
        about = QPushButton()
        self.toolbar_buttons[about] = "info"
        about.setIconSize(QSize(18, 18))
        about.setFixedSize(32, 32)
        about.setAccessibleName("About WP Catch")
        about.setToolTip(about.accessibleName())
        about.clicked.connect(self.show_about)
        controls.addWidget(about)
        self.update_toolbar_icons()
        layout.addLayout(controls)
        layout.addSpacing(12)
        filter_controls = QHBoxLayout()
        filter_controls.setSpacing(8)
        catalog_label = QLabel("Catalog")
        self.catalog_filter = QComboBox()
        for label, section in CATALOG_FILTERS.items():
            self.catalog_filter.addItem(label, section)
        catalog_label.setBuddy(self.catalog_filter)
        filter_controls.addWidget(catalog_label)
        filter_controls.addWidget(self.catalog_filter)
        filter_controls.addSpacing(10)
        self.status_filter = QComboBox()
        self.status_filter.addItems(["All statuses", "Pending", "Downloaded", "Premium", "Errors"])
        filter_controls.addWidget(QLabel("Status"))
        filter_controls.addWidget(self.status_filter)
        filter_controls.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name…")
        self.search.setAccessibleName("Search by name")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(310)
        filter_controls.addWidget(self.search, 1)
        for field in (self.catalog_filter, self.status_filter, self.search):
            field.setMinimumHeight(30)
        layout.addLayout(filter_controls)
        layout.addSpacing(10)
        layout.addWidget(self.watchlist, 1)
        layout.addSpacing(12)

        self.transfer = QWidget()
        progress_layout = QHBoxLayout(self.transfer)
        progress_layout.setContentsMargins(0, 0, 0, 12)
        progress_layout.setSpacing(12)
        self.transfer_label = QLabel()
        self.transfer_label.setTextFormat(Qt.TextFormat.PlainText)
        self.transfer_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.transfer_label.setMaximumWidth(410)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(12)
        self.percent = QLabel()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_download)
        progress_layout.addWidget(self.transfer_label)
        progress_layout.addWidget(self.progress, 1)
        progress_layout.addWidget(self.percent)
        progress_layout.addWidget(self.cancel_button)
        self.transfer.hide()
        layout.addWidget(self.transfer)

        folder_controls = QHBoxLayout()
        folder_controls.setSpacing(8)
        self.summary = QLabel()
        self.folder_buttons = {}
        folder_controls.addWidget(self.summary)
        folder_controls.addStretch()
        for section, label in CATALOG_LABELS.items():
            name = label if section == WOOCOMMERCE_SECTION else label.lower()
            button = QPushButton(f"Open {name} folder")
            button.clicked.connect(lambda checked=False, section=section: self.open_folder(section))
            self.folder_buttons[section] = button
            folder_controls.addWidget(button)
        layout.addLayout(folder_controls)

        self.scheduler = shutil.which("powershell.exe" if sys.platform == "win32" else "systemctl")
        self.timer_query = QProcess(self)
        self.timer_query.finished.connect(self.timer_status_received)
        self.timer_query.errorOccurred.connect(self.timer_status_error)
        self.timer_poller = QTimer(self)
        self.timer_poller.timeout.connect(self.refresh_timer_status)
        self.settings_dialog = self.build_settings()
        self.catalog_filter.currentIndexChanged.connect(self.update_watchlist)
        self.status_filter.currentIndexChanged.connect(self.update_watchlist)
        self.search.textChanged.connect(self.update_watchlist)
        self.account_query = process(self, "--account-status")
        self.account_query.finished.connect(self.account_status_received)
        self.account_query.errorOccurred.connect(self.account_status_error)
        if self.scheduler:
            self.timer_poller.start(15_000)
            self.refresh_timer_status()
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setContentsMargins(0, 6, 0, 0)
        self.message.hide()
        layout.addWidget(self.message)
        self.poller = QTimer(self)
        self.last_state_stamp = None
        self.last_archive_scan = 0.0
        self.poller.timeout.connect(self.poll_changes)
        self.poller.start(2500)

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("WP Catch")
        self.tray_menu = QMenu(self)
        self.tray_menu.addAction("Open WP Catch", self.restore_from_tray)
        self.tray_menu.addAction("Quit", self.quit_from_tray)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self.tray_activated)
        self.refresh()

    def show_message(self, message=""):
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def update_toolbar_icons(self):
        palette = self.palette()
        for button, symbol in self.toolbar_buttons.items():
            role = QPalette.ColorRole.Highlight if symbol == "check" else QPalette.ColorRole.ButtonText
            button.setIcon(toolbar_icon(symbol, palette.color(role)))

    def changeEvent(self, event):
        if event.type() == QEvent.Type.PaletteChange:
            self.update_toolbar_icons()
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self, self.minimize_to_tray)

    def minimize_to_tray(self):
        if (
            self.minimize_option.isChecked()
            and self.isMinimized()
            and self.isVisible()
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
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

    def poll_changes(self):
        try:
            info = store.STATE.stat()
            stamp = (info.st_mtime_ns, info.st_size, info.st_ino)
        except OSError:
            stamp = None
        if stamp != self.last_state_stamp or time.monotonic() - self.last_archive_scan >= 15:
            self.last_state_stamp = stamp
            self.refresh()

    def refresh(self):
        self.last_archive_scan = time.monotonic()
        try:
            state = store.load()
            for row in state["plugins"]:
                store.reconcile_download(state, row)
        except (ValueError, OSError) as exc:
            self.show_message(f"Could not load watchlist · {exc}")
            return
        if state == self.snapshot:
            return
        self.snapshot = state
        self.update_watchlist()
        for section, label in self.folder_paths.items():
            label.setText(str(store.download_root(state, section)))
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
            if checked_at
            else "No checks yet"
        )

    def apply(self, edit):
        try:
            with store.lock():
                state = store.load()
                edit(state)
                store.save(state)
        except (RuntimeError, ValueError, OSError) as exc:
            self.snapshot = None
            self.show_message(str(exc))
        else:
            self.show_message()
            self.refresh()
            return True
        self.refresh()
        return False

    def add(self):
        self.edit_listing()

    def selected_listing(self):
        key = self.watchlist.selected_key()
        if key and self.snapshot:
            for row in self.snapshot["plugins"]:
                if store.listing_key(row) == key:
                    return row
        self.show_message("Select a listing first.")
        return None

    def edit_listing(self, previous=None):
        section = self.catalog_filter.currentData() or store.PLUGIN_SECTION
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

    def listing_menu(self, point):
        table = self.watchlist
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

    def show_downloaded_zip(self, entry):
        path = store.downloaded_archive(self.snapshot, entry)
        if path is None:
            self.refresh()
            self.show_message("The ZIP is no longer on disk.")
            return
        if sys.platform == "win32":
            started, _ = QProcess.startDetached("explorer.exe", [f"/select,{path}"])
            if started:
                return
        elif sys.platform.startswith("linux") and shutil.which("gdbus"):
            try:
                result = subprocess.run(
                    [
                        "gdbus",
                        "call",
                        "--session",
                        "--timeout",
                        "2",
                        "--dest",
                        "org.freedesktop.FileManager1",
                        "--object-path",
                        "/org/freedesktop/FileManager1",
                        "--method",
                        "org.freedesktop.FileManager1.ShowItems",
                        f"['{path.absolute().as_uri()}']",
                        "",
                    ],
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
                if result.returncode == 0:
                    return
            except (OSError, subprocess.TimeoutExpired):
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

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

    def update_watchlist(self):
        if not self.snapshot:
            return
        section = self.catalog_filter.currentData()
        all_rows = self.snapshot["plugins"]
        query = self.search.text().strip().casefold()
        group = self.status_filter.currentText()
        rows = []
        pending = 0
        for row in all_rows:
            if store.listing_key(row) == self.active_download:
                row = dict(row, status="Downloading…")
            category = status_group(row["status"])
            if category == "Pending":
                pending += 1
            if section and row["section"] != section:
                continue
            if self.status_filter.currentIndex() and category != group:
                continue
            if query in row["name"].casefold():
                rows.append(row)
        self.download_button.setText(f"Download pending ({pending})")
        self.watchlist.populate(rows, filtered=bool(all_rows))
        for catalog, button in self.folder_buttons.items():
            root = store.download_root(self.snapshot, catalog)
            button.setToolTip(str(root))
            button.setVisible(section is None or section == catalog)

    def choose_folder(self, section):
        if self.snapshot is None:
            return
        root = store.download_root(self.snapshot, section)
        label = CATALOG_LABELS[section]
        folder = QFileDialog.getExistingDirectory(self, f"Choose {label} download folder", str(root))
        if folder:
            self.apply(lambda state: store.set_download_root(state, section, folder))

    def open_folder(self, section):
        if self.snapshot:
            try:
                folder = store.download_root(self.snapshot, section)
                folder.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            except OSError as exc:
                self.show_message(str(exc))

    def save_option(self, key, value):
        self.apply(lambda state: state.update({key: value}))

    def cancel_download(self):
        if self.transfer_dir:
            try:
                Path(self.transfer_dir.filePath("cancel")).touch()
            except OSError as exc:
                self.show_message(str(exc))
                return
            self.cancel_button.setEnabled(False)
            self.transfer_label.setText("Cancelling…")

    def read_progress(self):
        job = self.sender()
        while job is self.job and job.canReadLine():
            key, version, index, count, percent = json.loads(bytes(job.readLine()))
            if tuple(key) != self.active_download:
                self.active_download = tuple(key)
                self.refresh()
                self.update_watchlist()
                title = f"{index} of {count}  ·  {key[1]} {version}"
                self.transfer_label.setToolTip(title)
                if self.cancel_button.isEnabled():
                    self.transfer_label.setText(
                        self.transfer_label.fontMetrics().elidedText(
                            title, Qt.TextElideMode.ElideMiddle, self.transfer_label.maximumWidth()
                        )
                    )
                self.show_message()
                self.transfer.show()
            self.progress.setRange(0, 0 if percent is None else 100)
            self.progress.setValue(percent or 0)
            self.percent.setText("" if percent is None else f"{percent}%")

    def launch(self, arg, label, payload=None, callback=None, *, arguments=()):
        if self.job:
            return
        self.show_message(label)
        if arg == "--download":
            self.transfer_dir = QTemporaryDir()
            if not self.transfer_dir.isValid():
                self.show_message(self.transfer_dir.errorString())
                self.transfer_dir = None
                return
            arguments = (*arguments, "--progress", self.transfer_dir.filePath("cancel"))
            self.cancel_button.setEnabled(True)
        job = self.job = process(self, arg, *arguments)
        if self.transfer_dir:
            job.readyReadStandardOutput.connect(self.read_progress)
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
            self.show_message(detail)

    def finished(self, code, callback=None):
        job, self.job = self.job, None
        error = bytes(job.readAllStandardError()).decode(errors="replace").strip()
        output = bytes(job.readAllStandardOutput()).decode(errors="replace").strip()
        if self.transfer_dir:
            self.transfer.hide()
            self.active_download = None
            self.transfer_dir = None
            self.update_watchlist()
            output = error or ("Command failed." if code else "Done.")
        if code or callback is None:
            self.show_message((error or output or "Command failed.") if code else output or "Done.")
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
        if not self.quitting and self.close_option.isChecked() and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            self.hide()
            event.ignore()
            return
        if self.job:
            QMessageBox.information(self, "WP Catch", "Finish the current action before closing WP Catch.")
            event.ignore()
        else:
            self.settings.setValue("window-geometry", self.saveGeometry())
            self.watchlist.save_layout()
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
