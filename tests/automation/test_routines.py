"""Routines: your agent on a schedule, with pages read first (a local site
here); each run is a new conversation; missed runs catch up within a day."""

import tempfile
import threading
import time
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.automation import routines
from browser.automation.routines import check, describe, last_due
from browser.automation.routines_dialog import RoutineEditor
from browser.desktop.desktop_notify import DesktopNotifier
from browser.window.browser_window import BrowserWindow


class Inbox(BaseHTTPRequestHandler):
    orders_seen = 0
    news = 0

    def do_GET(self):
        body = b"<title>Inbox</title><p>3 unread: rent due Friday</p>"
        if self.path == "/start":
            body = (
                b"<title>Shop</title><label>Search <input id=q></label>"
                b"<a href='/orders'>Open orders</a>"
            )
        if self.path == "/orders":
            body = b"<title>Orders</title><p>Order 42 shipped</p>"
            Inbox.orders_seen += 1
        if self.path == "/news":
            Inbox.news += 1
            body = f"<title>News</title><p>Story {Inbox.news}</p>".encode()
        if self.path == "/mail":
            body = (
                b"<title>Mail</title><p>Secret mail list</p>"
                b"<form>Password <input type=password></form>"
            )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ScheduleTests(unittest.TestCase):
    def test_checking_and_when(self):
        daily = check(
            {
                "name": " Morning ",
                "ask": "Brief me",
                "at": "8:05",
                "days": [0, 1, 2, 3, 4],
            }
        )
        self.assertEqual((daily["name"], daily["at"]), ("Morning", "08:05"))
        self.assertEqual(describe(daily), "Weekdays at 08:05")
        for bad in (
            {"name": "", "ask": "x"},
            {"name": "a", "ask": "x", "at": "25:00"},
            {"name": "a", "ask": "x", "days": []},
            {"name": "a", "ask": "x", "kind": "hours", "every": 5},
            {"name": "a", "ask": "x", "pages": ["file:///etc/passwd"]},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(bad)
        # Thursday 2026-11-12 10:00: the last weekday 08:05 was that morning.
        thursday = datetime(2026, 11, 12, 10, 0)
        self.assertEqual(last_due(daily, thursday), datetime(2026, 11, 12, 8, 5))
        # Sunday: Friday's run.
        sunday = datetime(2026, 11, 15, 9, 0)
        self.assertEqual(last_due(daily, sunday), datetime(2026, 11, 13, 8, 5))
        hourly = {
            **check({"name": "a", "ask": "x", "kind": "hours", "every": 2}),
            "created": thursday.timestamp(),
        }
        self.assertIsNone(last_due(hourly, datetime(2026, 11, 12, 11, 0)))
        self.assertEqual(
            last_due(hourly, datetime(2026, 11, 12, 15, 30)),
            datetime(2026, 11, 12, 14, 0),
        )


class RoutineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Inbox)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/inbox"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.settle = patch.object(routines, "SETTLE_MS", 50)
        self.settle.start()
        self.window = BrowserWindow()
        self.window.show()
        self.service = self.window.profile_manager.registry.routines

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.settle.stop()
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def test_a_run_reads_its_pages_and_starts_a_new_conversation(self):
        self.window._watch_alerts()  # Connects automations' delivery too.
        routine = self.service.add(
            {"name": "Morning", "ask": "What matters today?", "pages": [self.url]}
        )
        automations = self.window.profile_manager.registry.automations
        with (
            patch.object(
                BrowserWindow, "agent_message", return_value="task"
            ) as message,
            patch.object(DesktopNotifier, "notify") as notify,
        ):
            automations.run(routine["id"])
            self.wait(lambda: message.called)
        text = message.call_args.args[0]
        self.assertTrue(text.startswith("Automation “Morning”: What matters today?"))
        self.assertIn("rent due Friday", text)
        # Started out of your way (round 22): nothing opens or comes forward.
        self.assertEqual(
            message.call_args.kwargs, {"send": True, "new_chat": True, "quiet": True}
        )
        self.assertIn("started a chat", notify.call_args.args[0])
        # A routine is kept as the automation it is: on its schedule, reading
        # its pages, then a chat with the ask.
        (kept,) = [a for a in automations.list() if a["name"] == "Morning"]
        self.assertEqual(kept["trigger"]["kind"], "schedule")
        self.assertEqual([s["do"] for s in kept["steps"]], ["gather", "chat"])
        self.assertEqual(kept["steps"][0]["value"], [self.url])
        # Paused agents (Agents → Pause All Agents) show beside the menu
        # button, with Resume; Run now waits until you resume.
        self.window.pause_agents_action.setChecked(True)
        self.assertTrue(self.window.profile_manager.registry.tasks.agents_paused)
        self.assertTrue(self.window.address_bar.paused_btn.isVisibleTo(self.window))
        self.assertEqual(
            self.window.address_bar.paused_btn.text(), "⏸ Agents paused · Resume"
        )
        self.assertFalse(automations.run(routine["id"]))
        self.window.pause_agents_action.setChecked(False)
        self.assertFalse(self.window.address_bar.paused_btn.isVisibleTo(self.window))
        automations.pause(routine["id"])
        self.assertTrue(automations.get(routine["id"])["paused"])

    def test_a_page_that_asks_you_to_sign_in_comes_to_you(self):
        # A routine runs as the automation it is: the agent is told Steed
        # told you (SIGNED_OUT), so Steed does (only routines' old runner
        # did, and it never ran any more).
        self.window._watch_alerts()
        mail = self.url.replace("/inbox", "/mail")
        routine = self.service.add(
            {"name": "Mail", "ask": "Anything new?", "pages": [mail, self.url]}
        )
        automations = self.window.profile_manager.registry.automations
        with (
            patch.object(
                BrowserWindow, "agent_message", return_value="task"
            ) as message,
            patch.object(DesktopNotifier, "notify") as notify,
        ):
            automations.run(routine["id"])
            self.wait(lambda: message.called)
        text = message.call_args.args[0]
        self.assertIn(routines.SIGNED_OUT, text)
        self.assertNotIn("Secret mail list", text)
        self.assertIn("rent due Friday", text)
        said = {call.args[0]: call for call in notify.call_args_list}
        self.assertIn("Automation “Mail” needs you to sign in", said)
        note = said["Automation “Mail” needs you to sign in"]
        self.assertIn("127.0.0.1 asks you to sign in", note.args[1])
        # Clicking it opens the page that asked.
        opened = len(self.window.tabs)
        note.kwargs["on_click"]()
        self.assertEqual(len(self.window.tabs), opened + 1)
        self.assertEqual(self.window.tabs[-1].url().toString(), mail)

    def run_and_wait(self, routine):
        """Run a routine as the automation it is, until it is done."""
        automations = self.window.profile_manager.registry.automations
        outcomes = []
        automations.finished.connect(lambda _a, outcome: outcomes.append(outcome))
        with (
            patch.object(
                BrowserWindow, "agent_message", return_value="task"
            ) as message,
            patch.object(DesktopNotifier, "notify") as notify,
        ):
            self.assertTrue(automations.run(routine["id"]))
            self.wait(lambda: outcomes)
        return message, notify

    def test_saved_steps_run_without_a_model_and_hand_over_when_they_break(self):
        self.window._watch_alerts()
        start = self.url.replace("/inbox", "/start")
        routine = self.service.add(
            {
                "name": "Orders",
                "ask": "Anything shipped?",
                "steps": [
                    {"open": start},
                    {"type": "Search", "text": "kettle"},
                    {"click": "Open orders"},
                    {"wait": "shipped"},
                    {"read": True},
                ],
            }
        )
        message, _ = self.run_and_wait(routine)
        text = message.call_args.args[0]
        self.assertIn("Order 42 shipped", text)
        self.assertNotIn("stopped", text)
        broken = self.service.add(
            {
                "name": "Broken",
                "ask": "Anything shipped?",
                "steps": [{"open": start}, {"click": "No such link"}, {"read": True}],
            }
        )
        message, _ = self.run_and_wait(broken)
        text = message.call_args.args[0]
        self.assertIn("stopped at step 2, “Click “No such link””", text)
        self.assertIn("could not find it on the page", text)
        self.assertIn("Do this part yourself", text)

    def test_tell_me_of_changes_needs_no_assistant(self):
        self.window._watch_alerts()
        news = self.url.replace("/inbox", "/news")
        routine = self.service.add({"name": "News", "pages": [news], "tell": "changes"})
        automations = self.window.profile_manager.registry.automations
        notes, outcomes = [], []
        automations.notify.connect(lambda title, text: notes.append(title))
        automations.finished.connect(lambda a, outcome: outcomes.append(outcome))
        with patch.object(BrowserWindow, "agent_message") as message:
            automations.run(routine["id"])
            self.wait(lambda: outcomes)
            self.assertEqual(notes, [])  # First run: only remembered.
            automations.run(routine["id"])
            self.wait(lambda: len(outcomes) == 2)
        message.assert_not_called()  # No assistant at all.
        self.assertEqual(notes, ["News"])
        with self.assertRaises(ValueError):
            self.service.add({"name": "Nothing", "tell": "changes"})

    def test_a_morning_brief_adds_what_steed_noticed(self):
        from browser.automation.routines import BRIEF_ASK

        self.window._watch_alerts()
        routine = self.service.add(
            {
                "name": "Morning brief",
                "ask": BRIEF_ASK,
                "kind": "daily",
                "at": "08:00",
                "days": [0, 1, 2, 3, 4],
                "pages": [self.url],
                "brief": True,
            }
        )
        watches = self.window.profile_manager.registry.watches
        with patch.object(
            type(watches),
            "list",
            return_value=[
                {
                    "title": "Rent portal",
                    "url": "https://rent.example/",
                    "last_change": time.time(),
                    "last_summary": "Payment due moved to Friday",
                },
                {
                    "title": "Old",
                    "url": "https://old.example/",
                    "last_change": 1,
                    "last_summary": "ancient",
                },
            ],
        ):
            message, _ = self.run_and_wait(routine)
        text = message.call_args.args[0]
        self.assertIn("rent due Friday", text)
        self.assertIn("Rent portal (https://rent.example/): Payment due moved", text)
        self.assertNotIn("ancient", text)

    def test_without_an_agent_you_are_told(self):
        # As the automation it is: its chat can't start without an agent.
        self.window._watch_alerts()
        routine = self.service.add({"name": "Brief", "ask": "Hi"})
        automations = self.window.profile_manager.registry.automations
        with (
            patch.object(BrowserWindow, "agent_message", return_value=None),
            patch.object(DesktopNotifier, "notify") as notify,
        ):
            automations.run(routine["id"])
            self.wait(lambda: notify.called)
        self.assertEqual(
            notify.call_args.args[0], "Automation “Brief” could not start a chat"
        )
        self.assertIn("Add an assistant", notify.call_args.args[1])

    def test_routines_are_kept_only_as_automations(self):
        # Phase 3 removed the conversion of routines.json into automations,
        # which left routines' old runner (list, run, pause, the timer…)
        # over a list that always started empty, still writing that file. A
        # routine is added as the automation it is and runs as one; nothing
        # writes routines.json.
        for gone in (
            "list",
            "update",
            "remove",
            "pause",
            "due",
            "tick",
            "run",
            "add_routine",
        ):
            self.assertFalse(hasattr(self.service, gone), gone)
        routine = self.service.add(
            {"name": "Morning", "ask": "Hi", "pages": [self.url]}
        )
        automations = self.window.profile_manager.registry.automations
        with (
            patch.object(
                BrowserWindow, "agent_message", return_value="task"
            ) as message,
            patch.object(DesktopNotifier, "notify"),
        ):
            self.assertTrue(automations.run(routine["id"]))
            self.wait(lambda: message.called)
        folder = self.window.config.config_dir
        self.assertTrue((folder / "automations.json").exists())
        self.assertFalse((folder / "routines.json").exists())

    def test_the_editor_saves_and_explains_mistakes(self):
        editor = RoutineEditor(self.service, "global", parent=self.window)
        try:
            editor.name.setText("Evening")
            editor.save()
            self.assertIn("say what to ask", editor.status.text())
            editor.ask.setPlainText("Summarize my day")
            editor.kind.setCurrentIndex(1)
            editor.save()
            automations = self.window.profile_manager.registry.automations
            (saved,) = automations.list()
            self.assertEqual((saved["name"], saved["trigger"]["every"]), ("Evening", 4))
        finally:
            editor.deleteLater()
        with self.assertRaises(ValueError):
            self.service.add({"name": "x", "ask": "y"}, profile="search")


if __name__ == "__main__":
    unittest.main()
