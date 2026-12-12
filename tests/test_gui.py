import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from wp_catch import catalog, gui, store


class GuiTests(unittest.TestCase):
    def test_watchlist_and_import_actions(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = QSettings(str(root / "settings.ini"), QSettings.Format.IniFormat)
            with (
                patch.object(gui, "QSettings", return_value=settings),
                patch.object(gui.shutil, "which", return_value=None),
                patch.object(store, "STATE", root / "watchlist.json"),
                patch.object(gui.Window, "import_list") as plain,
                patch.object(gui.Window, "import_backup") as backup,
            ):
                win = gui.Window()
                try:
                    win.show()
                    app.processEvents()
                    next(b for b, icon in win.toolbar_buttons.items() if icon == "import").click()
                    plain.assert_called_once()
                    backup.assert_not_called()
                    win.snapshot["plugins"] = [
                        dict(store.plugin("Bricks", section=catalog.THEME_SECTION), status=store.PREMIUM_REQUIRED),
                        dict(store.plugin("JetEngine"), status="Download pending"),
                    ]
                    win.update_watchlist()
                    self.assertTrue(win.download_button.text().endswith("(1)"))
                    for theme in ("Light", "Dark"):
                        win.apply_theme(theme)
                        win.status_filter.setCurrentText("Premium")
                        self.assertEqual(win.watchlist.rowCount(), 1)
                        win.search.setText("jet")
                        self.assertEqual(win.watchlist.rowCount(), 0)
                        win.status_filter.setCurrentText("Pending")
                        self.assertEqual(win.watchlist.rowCount(), 1)
                        win.search.clear()
                finally:
                    win.quitting = True
                    win.close()
                    app.processEvents()
