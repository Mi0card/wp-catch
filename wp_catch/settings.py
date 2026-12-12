
from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from . import store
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

