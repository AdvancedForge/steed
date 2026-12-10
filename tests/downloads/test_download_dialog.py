"""Download filtering keeps controls and copied paths bound to stable records."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton
from qt_test_support import application

from browser.downloads.download_dialog import DownloadDialog
from browser.downloads.download_manager import DownloadManager, DownloadRecord


class DownloadDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.manager = DownloadManager(SimpleNamespace(config_dir=self.root))
        self.manager.records = {
            "budget": DownloadRecord(
                "budget",
                "Budget %.pdf",
                str(self.root / "Exports" / "Budget %.pdf"),
                "work",
            ),
            "notes": DownloadRecord(
                "notes", "Notes.txt", str(self.root / "Notes.txt"), "global"
            ),
        }
        self.dialog = DownloadDialog(self.manager)

    def tearDown(self):
        self.dialog.accept()
        self.dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.directory.cleanup()

    def select(self, key):
        for row in range(self.dialog.table.rowCount()):
            self.dialog.table.setCurrentCell(row, 0)
            if self.dialog.selected_key() == key:
                return
        self.fail("Expected download is missing")

    def test_literal_search_matches_filename_profile_and_destination(self):
        for query in ("BUDGET", "work", "/exports/", "%"):
            with self.subTest(query=query):
                self.dialog.search.setText(query)
                self.assertEqual(self.dialog.table.rowCount(), 1)
                self.dialog.table.setCurrentCell(0, 0)
                self.assertEqual(self.dialog.selected_key(), "budget")
        self.dialog.search.setText("not present")
        self.assertEqual(self.dialog.table.rowCount(), 0)
        self.dialog.search.clear()
        self.assertEqual(self.dialog.table.rowCount(), 2)

    def test_progress_and_new_rows_preserve_identity_but_filtering_clears_it(self):
        self.select("budget")
        self.manager.records["budget"].received = 20
        self.manager.changed.emit()
        self.assertEqual(self.dialog.selected_key(), "budget")
        self.manager.records["new"] = DownloadRecord(
            "new", "New.txt", str(self.root / "New.txt"), "global"
        )
        self.manager.changed.emit()
        self.assertEqual(self.dialog.selected_key(), "budget")
        # Filtered out, it is no longer the one acted on: the download left
        # in sight is chosen instead.
        self.dialog.search.setText("notes")
        self.assertEqual(self.dialog.selected_key(), "notes")
        with patch.object(self.manager, "control") as control:
            self.dialog.perform("pause")
            control.assert_called_once_with("notes", "pause")
        self.dialog.search.setText("not present")
        self.assertIsNone(self.dialog.selected_key())
        with patch.object(self.manager, "control") as control:
            self.dialog.perform("cancel")
            control.assert_not_called()

    def test_enter_in_search_does_not_pause_or_close_the_selected_download(self):
        self.dialog.show()
        self.dialog.search.setText("budget")
        self.select("budget")
        self.dialog.search.setFocus()
        self.app.processEvents()
        with patch.object(self.manager, "control") as control:
            QTest.keyClick(self.dialog.search, Qt.Key.Key_Return)
            control.assert_not_called()
            self.assertTrue(self.dialog.isVisible())
            self.assertEqual(self.dialog.selected_key(), "budget")

    def test_copy_path_button_uses_full_selected_destination_without_opening_it(self):
        self.dialog.search.setText("budget")
        self.select("budget")
        button = next(
            b for b in self.dialog.findChildren(QPushButton) if b.text() == "Copy path"
        )
        with (
            patch(
                "browser.downloads.download_dialog.QApplication.clipboard"
            ) as clipboard,
            patch(
                "browser.downloads.download_dialog.QDesktopServices.openUrl"
            ) as open_url,
            patch.object(self.manager, "control") as control,
        ):
            button.click()
            clipboard.return_value.setText.assert_called_once_with(
                self.manager.records["budget"].path
            )
            open_url.assert_not_called()
            control.assert_not_called()

    def test_copy_without_selection_or_after_record_removal_leaves_clipboard_alone(
        self,
    ):
        with patch(
            "browser.downloads.download_dialog.QApplication.clipboard"
        ) as clipboard:
            self.dialog.search.setText("not present")  # Nothing chosen.
            self.dialog.perform("copy_path")
            self.dialog.search.clear()
            self.select("notes")
            del self.manager.records["notes"]
            self.dialog.perform("copy_path")
            clipboard.assert_not_called()

    def test_completed_download_is_copied_into_a_chosen_library_folder(self):
        from browser.agents.tasks.file_library import FileLibrary

        library = FileLibrary(self.root / "library.sqlite")
        self.addCleanup(library.close)
        folder = library.create_folder("Inbox")
        library.import_files(folder, [("Notes.txt", b"older")])
        (self.root / "Notes.txt").write_bytes(b"downloaded notes")
        self.manager.records["notes"].state = "DownloadCompleted"
        tasks = SimpleNamespace(library=library)
        dialog = DownloadDialog(self.manager, tasks=lambda: tasks)
        self.addCleanup(dialog.deleteLater)
        labels = [b.text() for b in dialog.findChildren(QPushButton) if b.text()]
        self.assertIn("Add to library…", labels)
        with (
            patch(
                "browser.downloads.download_dialog.QInputDialog.getItem",
                return_value=("Inbox (agent access off)", True),
            ),
            patch("browser.downloads.download_dialog.QMessageBox.information") as told,
        ):
            dialog.add_to_library(self.manager.records["notes"])
        self.assertIn("Notes (2).txt", told.call_args.args[2])
        self.assertIn("access is turned on", told.call_args.args[2])
        entries = {e["path"]: e for e in library.list(folder)["entries"]}
        self.assertEqual(set(entries), {"Notes.txt", "Notes (2).txt"})
        self.assertEqual(
            entries["Notes (2).txt"]["byte_count"], len(b"downloaded notes")
        )

    def test_incognito_downloads_are_never_added_to_the_library(self):
        (self.root / "Notes.txt").write_bytes(b"private")
        record = self.manager.records["notes"]
        record.state = "DownloadCompleted"
        dialog = DownloadDialog(self.manager, tasks=lambda: self.fail("not needed"))
        self.addCleanup(dialog.deleteLater)
        for profile, private in (("search", set()), ("work", {"notes"})):
            record.profile = profile
            self.manager.private = private
            with patch(
                "browser.downloads.download_dialog.QMessageBox.warning"
            ) as warned:
                dialog.add_to_library(record)
            self.assertIn("incognito", warned.call_args.args[2])

    def test_unfinished_download_is_not_added_and_button_needs_a_library(self):
        labels = [b.text() for b in self.dialog.findChildren(QPushButton)]
        self.assertNotIn("Add to library…", labels)
        dialog = DownloadDialog(self.manager, tasks=lambda: self.fail("not needed"))
        self.addCleanup(dialog.deleteLater)
        with patch("browser.downloads.download_dialog.QMessageBox.warning") as warned:
            dialog.add_to_library(self.manager.records["budget"])
        warned.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class DownloadButtonsTests(unittest.TestCase):
    setUpClass = classmethod(DownloadDialogTests.setUpClass.__func__)
    setUp = DownloadDialogTests.setUp
    tearDown = DownloadDialogTests.tearDown
    select = DownloadDialogTests.select

    def shown(self):
        return {
            action
            for action, button in self.dialog.action_buttons.items()
            if not button.isHidden()
        }

    def test_each_download_shows_only_what_it_can_do(self):
        records = self.manager.records
        records["notes"].state = "DownloadInProgress"
        self.dialog.refresh()
        self.select("notes")
        self.assertEqual(self.shown(), {"pause", "cancel", "copy_path"})
        records["notes"].paused = True
        self.dialog.refresh()
        self.assertEqual(self.shown(), {"resume", "cancel", "copy_path"})
        records["notes"].paused = False
        records["notes"].state = "DownloadCompleted"
        records["notes"].received = records["notes"].total = 45
        self.dialog.refresh()
        self.assertEqual(self.shown(), {"open", "reveal", "copy_path"})
        row = next(
            r
            for r in range(self.dialog.table.rowCount())
            if self.dialog.table.item(r, 0).text().startswith("Notes.txt")
        )
        self.assertEqual(self.dialog.table.item(row, 0).text(), "Notes.txt")
        self.assertEqual(self.dialog.table.item(row, 1).text(), "Global")
        self.assertEqual(self.dialog.table.item(row, 2).text(), "45 bytes")
        records["notes"].state = "DownloadInterrupted"
        self.dialog.refresh()
        self.assertEqual(self.shown(), {"retry", "copy_path"})

    def test_the_newest_download_shows_its_icon_and_what_it_can_do(self):
        records = self.manager.records
        (self.root / "Notes.txt").write_text("notes")
        records["notes"].state = "DownloadCompleted"
        self.dialog.refresh()
        # Chosen without a click (the newest, at the top), so Open and Show
        # in folder are there at once.
        self.assertEqual(self.dialog.table.currentRow(), 0)
        self.assertEqual(self.dialog.selected_key(), "notes")
        self.assertEqual(self.shown(), {"open", "reveal", "copy_path"})
        self.assertEqual(self.dialog.action_buttons["reveal"].text(), "Show in folder")
        # Each file shows the icon of its kind.
        self.assertTrue(self.dialog.table.property("row_icons"))
        self.assertFalse(self.dialog.table.item(0, 0).icon().isNull())
        # Nothing failed: no empty Problem column.
        problem = self.dialog.table.horizontalHeaderItem(5).text()
        self.assertEqual(problem, "Problem")
        self.assertTrue(self.dialog.table.isColumnHidden(5))
        records["budget"].state = "DownloadInterrupted"
        records["budget"].error = "Network error"
        self.dialog.refresh()
        self.assertFalse(self.dialog.table.isColumnHidden(5))
        # Double-click opens a finished file; right-click offers the same.
        with patch(
            "browser.downloads.download_dialog.QDesktopServices.openUrl"
        ) as open_url:
            self.dialog.table.itemDoubleClicked.emit(self.dialog.table.item(0, 0))
        open_url.assert_called_once()
        with patch("PyQt6.QtWidgets.QMenu.popup"):
            self.dialog.row_menu()
        self.assertEqual(
            [a.text() for a in self.dialog.menu.actions()],
            ["Open", "Show in folder", "Copy path"],
        )
        # A failed download opens nothing on a double-click.
        self.select("budget")
        with patch(
            "browser.downloads.download_dialog.QDesktopServices.openUrl"
        ) as open_url:
            self.dialog.table.itemDoubleClicked.emit(self.dialog.table.item(1, 0))
        open_url.assert_not_called()

    def test_the_profile_column_shows_only_when_there_is_more_than_one(self):
        table = self.dialog.table
        self.assertEqual(table.horizontalHeaderItem(1).text(), "Profile")
        # Downloads from Work and Global: which is which matters.
        self.assertFalse(table.isColumnHidden(1))
        del self.manager.records["budget"]
        self.manager.changed.emit()
        self.assertTrue(table.isColumnHidden(1))  # One profile: nothing to tell.
        dialog = DownloadDialog(self.manager, profiles=lambda: ["global", "work"])
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.table.isColumnHidden(1))

    def test_sizes_read_like_sizes(self):
        from browser.downloads.download_dialog import size

        self.assertEqual(
            [size(n) for n in (1, 45, 2048, 5 * 1024 * 1024 + 300_000, 3 << 30)],
            ["1 byte", "45 bytes", "2.0 KB", "5.3 MB", "3.0 GB"],
        )
