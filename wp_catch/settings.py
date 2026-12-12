import sys
from pathlib import Path

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from . import maintenance, store
from .appearance import THEME_SCHEMES, theme_palette
from .watchlist import CATALOG_LABELS


class SettingsPanel:
    def build_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("WP Catch Settings")
        dialog.resize(680, 430)
        layout = QVBoxLayout(dialog)
        appearance = QGroupBox("Appearance")
        appearance_layout = QFormLayout(appearance)
        appearance_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        theme_picker = QComboBox(appearance)
        theme_picker.addItems(THEME_SCHEMES)
        theme_picker.setCurrentText(self.theme)
        theme_picker.setMinimumWidth(144)
        theme_picker.currentTextChanged.connect(self.apply_theme)
        appearance_layout.addRow("Theme", theme_picker)
        layout.addWidget(appearance)

        downloads = QGroupBox("Downloads")
        folders = QFormLayout(downloads)
        self.folder_paths = {}
        for section, label in CATALOG_LABELS.items():
            row = QHBoxLayout()
            path = QLabel()
            path.setTextFormat(Qt.TextFormat.PlainText)
            path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.folder_paths[section] = path
            row.addWidget(path, 1)
            choose = QPushButton("Choose folder…")
            choose.clicked.connect(lambda checked=False, section=section: self.choose_folder(section))
            self.actions.append(choose)
            row.addWidget(choose)
            folders.addRow(f"{label} folder", row)
        sign_in = QPushButton("Sign in to GPLDL")
        sign_in.clicked.connect(self.sign_in)
        self.actions.append(sign_in)
        account = QVBoxLayout()
        buttons = QHBoxLayout()
        buttons.addWidget(sign_in)
        sign_out = QPushButton("Sign out")
        sign_out.clicked.connect(self.sign_out)
        buttons.addWidget(sign_out)
        self.actions.append(sign_out)
        buttons.addStretch()
        account.addLayout(buttons)
        self.settings_account_status = QLabel("Checking…")
        account.addWidget(self.settings_account_status)
        folders.addRow("GPLDL account", account)
        tools = QHBoxLayout()
        for label, fn in (
            ("Export list…", self.export_list),
            ("Import list…", self.import_backup),
            ("Clean old ZIPs…", self.clean_zips),
        ):
            button = QPushButton(label)
            button.clicked.connect(fn)
            tools.addWidget(button)
            self.actions.append(button)
        tools.addStretch()
        folders.addRow("Watchlist", tools)
        layout.addWidget(downloads)

        schedule = QGroupBox("Scheduled checks")
        schedule_layout = QFormLayout(schedule)
        self.timer_status = QLabel("Checking…" if self.scheduler else "Scheduler unavailable")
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
        if self.scheduler:
            schedule_layout.addRow("Interval", self.interval)
            schedule_layout.addRow(self.automatic)
            self.actions.extend((self.interval, self.automatic))
            controls = QHBoxLayout()
            for label, arg in (
                ("Enable / apply schedule", "--enable-timer"),
                ("Disable schedule", "--disable-timer"),
            ):
                button = QPushButton(label)
                button.clicked.connect(
                    lambda checked=False, flag=arg: self.launch(flag, "Updating scheduled checks…")
                )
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
        if self.scheduler:
            self.refresh_timer_status()
            self.timer_poller.start(30_000)

    def apply_theme(self, theme):
        self.theme = theme
        self.settings.setValue("theme", theme)
        app = QApplication.instance()
        app.styleHints().setColorScheme(THEME_SCHEMES[theme])
        style = self.system_style if theme == "System" else "Fusion"
        if app.style().name().casefold() != style.casefold():
            app.setStyle(style)
        if theme == "System":
            palette = QPalette()
            palette.setResolveMask(0)
        else:
            palette = theme_palette(dark=theme == "Dark")
        app.setPalette(palette)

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

    def refresh_timer_status(self):
        if (
            self.settings_dialog.isVisible()
            and self.scheduler
            and self.timer_query.state() == QProcess.ProcessState.NotRunning
        ):
            if sys.platform == "win32":
                self.timer_query.start(sys.executable, ["-m", "wp_catch", "--timer-status"])
                return
            self.timer_query.start(
                self.scheduler,
                [
                    "--user",
                    "show",
                    "wp-catch.timer",
                    "--property=LoadState",
                    "--property=UnitFileState",
                    "--property=ActiveState",
                ],
            )

    def timer_status_received(self, code):
        output = bytes(self.timer_query.readAllStandardOutput()).decode(errors="replace")
        error = bytes(self.timer_query.readAllStandardError()).decode(errors="replace").strip()
        values = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        load = values.get("LoadState")
        if sys.platform == "win32" and not code and output.strip() in {"Enabled", "Disabled"}:
            status = output.strip()
        elif load == "not-found":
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

    def sign_out(self):
        if self.account_query.state() != QProcess.ProcessState.NotRunning:
            self.account_query.kill()
            self.account_query.waitForFinished(1000)
        self.launch("--sign-out", "Signing out…")

    def export_list(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export watchlist", "wp-catch.json", "JSON (*.json)")
        if path:
            try:
                store.atomic_write(Path(path), maintenance.export_list(store.load()))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    def import_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import watchlist", "", "JSON (*.json)")
        if not path:
            return
        try:
            choice = QMessageBox.StandardButton
            use_paths = QMessageBox.question(
                self,
                "Download destinations",
                "Restore absolute paths and replace catalog folders? Only choose Yes for a trusted export. "
                "No keeps your catalog folders and imports relative subfolders.",
                choice.Yes | choice.No | choice.Cancel,
                choice.No,
            )
            if use_paths == choice.Cancel:
                return
            roots, rows = maintenance.parse_list(Path(path).read_text(encoding="utf-8"), use_paths == choice.Yes)
            existing = {store.listing_key(r) for r in store.load()["plugins"]}
            new = [r for r in rows if store.listing_key(r) not in existing]
            prompt = QMessageBox(self)
            prompt.setWindowTitle("Import watchlist")
            prompt.setText(
                f"Add {len(new)} listings and skip {len(rows) - len(new)} existing entries?"
                + (" Catalog folders will change." if roots else "")
            )
            prompt.setDetailedText(
                "\n".join(
                    [f"{k}: {v}" for k, v in roots.items()]
                    + [f"{r['name']}  {r['download_folder']}  {r['subfolder']}" for r in new]
                )
            )
            prompt.setStandardButtons(choice.Yes | choice.No)
            prompt.setDefaultButton(choice.No)
            if prompt.exec() == choice.Yes and not self.apply(lambda state: maintenance.merge(state, roots, rows)):
                QMessageBox.warning(self, "Import failed", "Check the main window for details.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc))

    def clean_zips(self):
        try:
            files = maintenance.cleanup_candidates(store.load())
            if not files:
                QMessageBox.information(self, "Clean old ZIPs", "No tracked older ZIPs eligible for removal.")
                return
            prompt = QMessageBox(self)
            prompt.setWindowTitle("Clean old ZIPs")
            prompt.setText(f"Permanently delete {len(files)} older ZIPs? See details for the full list.")
            prompt.setDetailedText("\n".join(map(str, files)))
            prompt.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            prompt.setDefaultButton(QMessageBox.StandardButton.No)
            if prompt.exec() == QMessageBox.StandardButton.Yes:
                deleted = 0
                with store.lock():
                    eligible = maintenance.cleanup_candidates(store.load())
                    for path, identity in files.items():
                        if eligible.get(path) == identity and maintenance.fingerprint(path) == identity:
                            path.unlink()
                            deleted += 1
                QMessageBox.information(self, "Clean old ZIPs", f"Deleted {deleted} older ZIPs.")
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Cleanup failed", str(exc))
