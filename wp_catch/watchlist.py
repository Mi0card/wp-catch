from packaging.version import Version
from PySide6.QtCore import QByteArray, QEvent, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from . import store
from .appearance import toolbar_icon
from .catalog import THEME_SECTION, WOOCOMMERCE_SECTION


class VersionItem(QTableWidgetItem):
    def __init__(self, value):
        super().__init__(value or "—")
        self.order = (bool(value), Version(value or "0"))

    def __lt__(self, other):
        return self.order < other.order


CATALOG_FILTERS = {
    "All": None,
    "Plugins": store.PLUGIN_SECTION,
    "Themes": THEME_SECTION,
    "WooCommerce": WOOCOMMERCE_SECTION,
}
CATALOG_LABELS = {section: name for name, section in CATALOG_FILTERS.items() if section}


class WatchlistHeader(QHeaderView):
    def __init__(self, folder_column, parent):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.folder_column = folder_column
        self.update_folder_icon()

    def update_folder_icon(self):
        self.folder_icon = toolbar_icon("folder-override", self.palette().color(QPalette.ColorRole.ButtonText))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self.update_folder_icon()
            self.viewport().update()

    def paintSection(self, painter, rect, logical_index):
        super().paintSection(painter, rect, logical_index)
        if logical_index == self.folder_column:
            icon_rect = QRect(rect)
            icon_rect.setSize(QSize(18, 18).boundedTo(rect.size()))
            icon_rect.moveCenter(rect.center())
            self.folder_icon.paint(painter, icon_rect)


def status_group(status):
    if status == "Download pending":
        return "Pending"
    if status in {"Downloaded", "Local version is newer"}:
        return "Downloaded"
    if status == store.PREMIUM_REQUIRED:
        return "Premium"
    if status in {"Waiting for check", "Downloading…"}:
        return ""
    return "Errors"


class WatchlistTable(QTableWidget):
    FIELDS = ("name", "latest", "downloaded", "status", "subfolder", "download_folder", "section")

    def __init__(self, settings, settings_key):
        super().__init__(0, len(self.FIELDS))
        self.settings = settings
        self.settings_key = settings_key
        header = WatchlistHeader(self.FIELDS.index("download_folder"), self)
        self.setHorizontalHeader(header)
        self.setHorizontalHeaderLabels(
            ["Name", "GPLDL version", "Downloaded", "Status", "Subfolder", "", "Catalog"]
        )
        folder_header = self.horizontalHeaderItem(header.folder_column)
        folder_header.setData(Qt.ItemDataRole.AccessibleTextRole, "Download folder override")
        folder_header.setToolTip(
            "A dot means this entry uses a custom download folder instead of its catalog folder."
        )
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().hide()
        self.empty_hint = QLabel(self.viewport())
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(self.viewport())
        empty_layout.addWidget(self.empty_hint)
        header.setSectionsClickable(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((310, 110, 105, 230, 120, 48, 105)):
            self.setColumnWidth(column, width)
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        state = settings.value(settings_key)
        if isinstance(state, QByteArray):
            header.restoreState(state)
        else:
            legacy_state = settings.value("plugins-header")
            if isinstance(legacy_state, QByteArray):
                # A saved header layout belongs to its original number of columns.
                legacy_table = QTableWidget(0, header.folder_column + 1)
                legacy_header = legacy_table.horizontalHeader()
                if legacy_header.restoreState(legacy_state):
                    for column in range(header.folder_column):
                        self.setColumnWidth(column, legacy_table.columnWidth(column))
                    header.setSortIndicator(
                        legacy_header.sortIndicatorSection(), legacy_header.sortIndicatorOrder()
                    )
        self.setSortingEnabled(True)

    def selected_key(self):
        item = self.item(self.currentRow(), 0)
        if item is None:
            return None
        return tuple(item.data(Qt.ItemDataRole.UserRole))

    def pending_background(self):
        base = self.palette().color(QPalette.ColorRole.Base)
        amber = QColor("#ffab00")
        return QColor(
            *(
                round(base_channel * 0.81 + amber_channel * 0.19)
                for base_channel, amber_channel in zip(base.getRgb()[:3], amber.getRgb()[:3], strict=False)
            )
        )

    def update_colors(self):
        dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
        pending = self.pending_background()
        active = QColor("#213e55" if dark else "#dceeff")
        premium = QColor("#d7aafa" if dark else "#8041a5")
        error = QColor("#ff9999" if dark else "#ad2121")
        for row in range(self.rowCount()):
            status = self.item(row, self.FIELDS.index("status"))
            if status is None:
                continue
            group = status_group(status.toolTip())
            if group == "Pending" or status.text() == "Downloading…":
                background = pending if group == "Pending" else active
                for column in range(self.columnCount()):
                    self.item(row, column).setBackground(background)
            elif group in {"Premium", "Errors"}:
                status.setForeground(premium if group == "Premium" else error)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self.update_colors()

    def populate(self, rows, *, filtered=False):
        selected = self.selected_key()
        self.setSortingEnabled(False)
        self.clearContents()
        self.setRowCount(len(rows))
        self.empty_hint.setText(
            "No entries match these filters." if filtered else "Add a plugin or theme, or import a list."
        )
        self.empty_hint.setVisible(not rows)
        for index, row in enumerate(rows):
            for column, key in enumerate(self.FIELDS):
                value = row.get(key, "")
                if key == "section":
                    item = QTableWidgetItem(CATALOG_LABELS.get(value, value))
                elif key == "download_folder":
                    item = QTableWidgetItem("●" if value else "")
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                else:
                    item = VersionItem(value) if column in (1, 2) else QTableWidgetItem(value or "—")
                item.setToolTip(value)
                if key == "status" and value == store.PREMIUM_REQUIRED:
                    item.setText("Premium required")
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, store.listing_key(row))
                self.setItem(index, column, item)
        self.update_colors()
        self.setSortingEnabled(True)
        if selected:
            for index in range(self.rowCount()):
                if tuple(self.item(index, 0).data(Qt.ItemDataRole.UserRole)) == selected:
                    self.selectRow(index)
                    return
        self.setCurrentCell(-1, -1)

    def save_layout(self):
        self.settings.setValue(self.settings_key, self.horizontalHeader().saveState())
