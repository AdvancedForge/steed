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

from agents.tasks.task_replay_support import local_zone
from browser.agents.approvals.task_dialog import TaskDialog
from browser.window.browser_window import BrowserWindow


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
        self.opened = []  # Closed before the window (and its service) goes.

    def tearDown(self):
        for widget in reversed(self.opened):
            widget.close()
            widget.deleteLater()
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def dialog(self):
        dialog = TaskDialog(self.service)
        self.opened.append(dialog)
        return dialog

    def test_a_newer_agent_history_is_said_plainly_when_agents_open(self):
        from unittest.mock import PropertyMock

        from browser.agents.tasks.task_store import TaskDatabaseError

        registry = self.window.profile_manager.registry
        if self.window.agent_sidebar is not None:
            self.window.agent_sidebar.close()
            self.window.agent_sidebar = None
        refused = TaskDatabaseError("Your agent history was saved by a newer Steed.")
        with (
            patch.object(
                type(registry), "tasks", new_callable=PropertyMock, side_effect=refused
            ),
            patch("browser.window.agent_chat_part.QMessageBox.warning") as warned,
        ):
            self.window._toggle_agent_sidebar(True)
            self.window._set_agent_access(True)
        self.assertEqual(
            [call.args[2] for call in warned.call_args_list],
            ["Your agent history was saved by a newer Steed."] * 2,
        )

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

    def test_permissions_and_activity_tabs_show_their_text_in_the_page(self):
        # Round 10 (ai): Approvals' Activity tab showed only the page
        # address list and Revoke/Cancel: a tab that is one text box was
        # drawn empty in Steed's page.
        from browser.surfaces.html_dialog import HtmlDialog

        task = self.service._create("Find boots")
        self.service.store.record_event(task.task_id, "grant.requested", {})
        dialog = self.dialog()
        host = HtmlDialog(dialog, self.window, embedded=True)
        self.opened.append(host)

        def shown_tab():
            tabs = next(
                node
                for node in host.children(dialog.layout())
                if node.get("kind") == "tabs"
            )
            return tabs["children"]

        dialog.show_panel("Activity")
        dialog.refresh_activity()
        (box,) = shown_tab()
        self.assertEqual(box["kind"], "text")
        self.assertIn("Grant requested", box["value"])
        # Nothing asked yet: said in plain words, not in a monospace box
        # ("Task permission requests from internal clients appear here.":
        # design, round 18).
        dialog.show_panel("Permissions")
        dialog.refresh_activity()
        (note,) = shown_tab()
        self.assertEqual(note["kind"], "label")
        self.assertEqual(
            note["text"],
            "This chat hasn't asked to use any website or app. When it asks, "
            "what it asked for shows here, to approve or deny.",
        )

    def test_chats_are_named_by_what_they_were_about_with_a_date(self):
        # Round 10 (ai): three rows read "Claude Code conversation" and one
        # "Codex conversation", with no title or date.
        asked = self.service._create("Claude Code conversation")
        self.service.messages.post_user(asked.task_id, "How long do horses live?")
        silent = self.service._create("Codex conversation")
        other = self.service._create("Tidy my settings")
        with local_zone("America/Toronto"):
            dialog = self.dialog()
            names = {
                task.task_id: dialog.table.item(row, 0).text()
                for row, (task, _) in enumerate(dialog._rows)
            }
            started = datetime.fromisoformat(asked.created_at).astimezone()
        when = f"{started.day} {started:%b %H:%M}"
        self.assertEqual(
            names[asked.task_id], f"How long do horses live? · Claude Code · {when}"
        )
        self.assertTrue(names[silent.task_id].startswith("New chat · Codex · "))
        self.assertTrue(names[other.task_id].startswith("Tidy my settings · "))

    def test_a_chat_cut_off_says_why_truly(self):
        # Round 10 (ai): two chats said "Stopped when Steed closed" though
        # Steed never closed: each was closed for a new chat.
        reasons = {
            "room": "Closed for a new chat",
            "closed": "Stopped when Steed closed",
            "restart": "Stopped when Steed closed",
            "": "Cut off mid-reply",
        }
        tasks = {}
        for reason in reasons:
            task = self.service._create("Claude Code conversation")
            self.service.store.transition(task.task_id, "interrupted", reason=reason)
            tasks[task.task_id] = reason
        dialog = self.dialog()
        for row, (task, _) in enumerate(dialog._rows):
            with self.subTest(reason=tasks[task.task_id]):
                self.assertEqual(
                    dialog.table.item(row, 1).text(), reasons[tasks[task.task_id]]
                )


if __name__ == "__main__":
    unittest.main()
