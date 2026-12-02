"""Approvals (steed:tasks): what each chat or task is, when, how it ended,
and its activity, in words and times a person reads."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import application, keep_directory
from test_task_replay import local_zone

from browser.browser_window import BrowserWindow
from ui.task_dialog import TaskDialog


class ApprovalsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.service = self.window.profile_manager.registry.tasks

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def dialog(self):
        dialog = TaskDialog(self.service)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

    def test_activity_times_are_on_this_computers_clock(self):
        # Round 10 (ai): the steps said 04:27 while the chat said 23:24.
        task = self.service._create("Find boots")
        self.service.store.record_event(task.task_id, "grant.requested", {})
        (event,) = self.service.store.recent_events(
            task.task_id, kinds=("grant.requested",)
        )
        written = datetime.fromisoformat(event.created_at)
        toronto = written.astimezone(ZoneInfo("America/Toronto"))
        with local_zone("America/Toronto"):
            dialog = self.dialog()
            dialog.refresh_activity()
            shown = dialog.activity.toPlainText()
        self.assertIn(toronto.strftime("%H:%M:%S") + "  Grant requested", shown)
        self.assertNotIn(written.strftime("%H:%M:%S"), shown)  # Not UTC.


if __name__ == "__main__":
    unittest.main()
