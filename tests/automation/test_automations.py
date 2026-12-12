"""Automations: a trigger and steps, with or without AI."""

import json
import threading
import time
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from page_tools.writing_help_support import FakeOnce, WritingHelpFixture
from PyQt6.QtCore import QObject, QTimer, QUrl

from browser.automation.automations import (
    check,
    describe_step,
    describe_trigger,
    parse_written,
)


class Stock(BaseHTTPRequestHandler):
    level = "in stock"

    def do_GET(self):
        body = f"<title>Kettle</title><p>Steel kettle: {Stock.level}</p>".encode()
        if self.path == "/feed.json":
            body = json.dumps({"price": 40}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class CheckTests(unittest.TestCase):
    def test_triggers_and_steps_are_checked_and_described(self):
        automation = check(
            {
                "name": "  Morning   rates ",
                "trigger": {"kind": "schedule", "at": "07:30", "days": [0, 1, 2, 3, 4]},
                "steps": [
                    {"do": "read", "value": "https://bank.example/rates"},
                    {"do": "changed"},
                    {"do": "notify", "value": "{last}"},
                ],
            }
        )
        self.assertEqual(automation["name"], "Morning rates")
        self.assertEqual(describe_trigger(automation["trigger"]), "Weekdays at 07:30")
        self.assertEqual(automation["steps"][2]["title"], "Morning rates")
        self.assertEqual(
            [describe_step(s) for s in automation["steps"]],
            [
                "Read https://bank.example/rates",
                "Go on only if it changed since the last run",
                "Notify: {last}",
            ],
        )
        hourly = check(
            {
                "name": "x",
                "trigger": {"kind": "schedule", "every": 4},
                "steps": [{"do": "changed"}],
            }
        )
        self.assertEqual(describe_trigger(hourly["trigger"]), "Every 4 hours")
        for bad in (
            {"name": "", "steps": [{"do": "changed"}]},
            {"name": "x", "steps": []},
            {"name": "x", "steps": [{"do": "shell", "value": "rm -rf ~"}]},
            {"name": "x", "steps": [{"do": "read", "value": "file:///etc/passwd"}]},
            {"name": "x", "steps": [{"do": "ask"}]},
            {"name": "x", "trigger": {"kind": "watch"}, "steps": [{"do": "changed"}]},
            {"name": "x", "trigger": {"kind": "hourly"}, "steps": [{"do": "changed"}]},
        ):
            with self.assertRaises(ValueError, msg=bad):
                check(bad)

    def test_what_an_assistant_writes_is_checked_like_anything_else(self):
        written = parse_written(
            'Here you go:\n{"name": "Prices", "trigger": {"kind": "manual"}, '
            '"steps": [{"do": "fetch", "value": "https://shop.example/p.json"}, '
            '{"do": "notify", "value": "{last}"}]}'
        )
        self.assertEqual(written["steps"][0]["do"], "fetch")
        for bad in ("no json", '{"name": "x", "steps": [{"do": "shell"}]}'):
            with self.assertRaises(ValueError):
                parse_written(bad)


class RunTests(unittest.TestCase):
    setUpClass = classmethod(WritingHelpFixture.setUpClass.__func__)
    setUp = WritingHelpFixture.setUp
    tearDown = WritingHelpFixture.tearDown
    wait = WritingHelpFixture.wait

    def serve(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Stock)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def automations(self):
        service = self.window.profile_manager.registry.automations
        self.outcomes, self.notes, self.chats = [], [], []
        service.finished.connect(lambda a, outcome: self.outcomes.append(outcome))
        service.notify.connect(lambda title, text: self.notes.append((title, text)))
        service.chat.connect(lambda a, text: self.chats.append(text))
        return service

    def test_read_a_page_go_on_only_when_it_changed_and_notify(self):
        site = self.serve()
        service = self.automations()
        item = service.add(
            {
                "name": "Kettle",
                "steps": [
                    {"do": "read", "value": site + "/kettle"},
                    {"do": "contains", "value": "kettle"},
                    {"do": "changed"},
                    {"do": "notify", "value": "Now: {last}", "title": "Kettle changed"},
                ],
            }
        )
        Stock.level = "in stock"
        service.run(item["id"])
        self.wait(lambda: self.outcomes)
        self.assertEqual(self.outcomes[-1], "Stopped at step 3: first run, remembered.")
        Stock.level = "sold out"
        service.run(item["id"])
        self.wait(lambda: len(self.outcomes) == 2)
        self.assertEqual(self.outcomes[-1], "Done (4 steps).")
        self.assertEqual(
            self.notes, [("Kettle changed", "Now: Steel kettle: sold out")]
        )
        self.assertTrue(service.get(item["id"])["last_run"])

    def test_a_runs_ask_steps_keep_what_the_agent_used(self):
        # Round 13: an automation's ask steps used tokens nothing showed; its
        # run keeps what the agent reported, and Agent activity's row says it.
        from datetime import date

        from browser.agents.providers import agent_activity

        class Used(FakeOnce):
            def __init__(self, command, prompt, parent=None, **_):
                QObject.__init__(self, parent)

                def answer():
                    self.used.emit(
                        {
                            "agent": "Codex",
                            "input_tokens": 14000,
                            "output_tokens": 9,
                            "billing": "chatgpt_plan",
                            "plan": "Plus",
                        }
                    )
                    self.answered.emit("Forty.")

                QTimer.singleShot(0, answer)

        service = self.automations()
        item = service.add(
            {
                "name": "Price",
                "steps": [
                    {"do": "ask", "value": "What is the price?"},
                    {"do": "ask", "value": "Is that cheap? {last}"},
                ],
            }
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Used),
        ):
            service.run(item["id"], start="Kettle")
            self.wait(lambda: self.outcomes)
        (run,) = service.history(item["id"])
        self.assertEqual(len(run["usage"]), 2)
        (row,) = agent_activity.background(service, None, date.today())
        self.assertEqual(row["usage"], "28k tokens on your ChatGPT Plus plan")

    def test_fetch_ask_your_assistant_then_hand_it_to_an_agent(self):
        site = self.serve()
        service = self.automations()
        item = service.add(
            {
                "name": "Price",
                "steps": [
                    {"do": "fetch", "value": site + "/feed.json"},
                    {"do": "ask", "value": "What is the price?"},
                    {"do": "chat", "value": "Buy it if {last}"},
                ],
            }
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeOnce),
        ):
            service.run(item["id"])
            self.wait(lambda: self.outcomes)
        self.assertIn('{"price": 40}', FakeOnce.asked[-1])
        self.assertEqual(
            self.chats,
            ["Automation “Price”: Buy it if Hello world, see you tomorrow."],
        )
        # Paused agents (a kill switch): Run now doesn't run, and says why.
        from browser.automation.automations import PAUSED_OUTCOME

        tasks = self.window.profile_manager.registry.tasks
        tasks.set_agents_paused(True)
        asked = len(FakeOnce.asked)
        self.assertFalse(service.run(item["id"]))
        self.wait(lambda: len(self.outcomes) == 2)
        self.assertEqual(self.outcomes[-1], PAUSED_OUTCOME)
        self.assertIn("Resume", PAUSED_OUTCOME)
        self.assertEqual(len(FakeOnce.asked), asked)
        self.assertEqual(service.get(item["id"])["last_outcome"], PAUSED_OUTCOME)
        # A run that had started stops at the first step that needs an agent.
        tasks.set_agents_paused(False)
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeOnce),
        ):
            service.run(item["id"])
            tasks.set_agents_paused(True)
            self.wait(lambda: len(self.outcomes) == 3)
        tasks.set_agents_paused(False)
        self.assertEqual(self.outcomes[-1], "Stopped at step 2: agents are paused.")

    def test_schedules_watches_and_startup_start_them(self):
        service = self.automations()
        daily = service.add(
            {
                "name": "Daily",
                "trigger": {"kind": "schedule", "at": "00:00"},
                "steps": [{"do": "notify", "value": "hi"}],
            }
        )
        watched = service.add(
            {
                "name": "On change",
                "trigger": {"kind": "watch", "watch": "w1"},
                "steps": [{"do": "notify", "value": "{last}"}],
            }
        )
        # From its next time (tomorrow's midnight), not at once.
        due = service.due(
            datetime.now().replace(hour=23, minute=59) + timedelta(days=1)
        )
        self.assertIn(daily["id"], [a["id"] for a in due])
        self.assertNotIn(watched["id"], [a["id"] for a in due])
        service.watch_changed({"id": "w1", "title": "Rent"}, "due Friday")
        self.wait(lambda: self.notes)
        self.assertEqual(self.notes[-1], ("On change", "Rent: due Friday"))
        service.watch_changed({"id": "other", "title": "x"}, "y")
        time.sleep(0.2)
        self.app.processEvents()
        self.assertEqual(len(self.notes), 1)

    def test_a_new_scheduled_automation_waits_for_its_next_time(self):
        # One added (yours, a routine, an agent's you accepted) ran within
        # the next tick: never run, its last time today (or yesterday's,
        # within a day) counted as missed. It starts from its next time, as
        # routines did, and says "Not yet" until it has run.
        from browser.automation.automations_dialog import AutomationsDialog

        service = self.automations()
        now = datetime.now()
        earlier = (now - timedelta(minutes=1)).strftime("%H:%M")
        daily = service.add(
            {
                "name": "Daily",
                "trigger": {"kind": "schedule", "at": earlier},
                "steps": [{"do": "notify", "value": "hi"}],
            }
        )
        hourly = service.add(
            {
                "name": "Hourly",
                "trigger": {"kind": "schedule", "every": 2},
                "steps": [{"do": "notify", "value": "hi"}],
            }
        )
        routine = self.window.profile_manager.registry.routines.add(
            {
                "name": "Mail",
                "ask": "Anything new?",
                "kind": "daily",
                "at": earlier,
                "days": list(range(7)),
            }
        )
        self.assertEqual(service.due(), [])
        self.assertEqual(service.due(now + timedelta(minutes=5)), [])
        service.tick()
        time.sleep(0.2)
        self.app.processEvents()
        self.assertEqual((self.notes, self.outcomes), ([], []))
        for item in (daily, hourly, routine):
            self.assertEqual(service.get(item["id"])["last_run"], 0)
        dialog = AutomationsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(
            [dialog.table.item(row, 2).text() for row in range(3)], ["Not yet"] * 3
        )
        # Their next times: tomorrow's, and two hours after it was added.
        tomorrow = [a["id"] for a in service.due(now + timedelta(days=1))]
        self.assertIn(daily["id"], tomorrow)
        self.assertIn(routine["id"], tomorrow)
        later = [a["id"] for a in service.due(now + timedelta(hours=2, minutes=1))]
        self.assertEqual(later, [hourly["id"]])
        # Once it has run, from its last run as before.
        service.run(daily["id"])
        self.wait(lambda: self.outcomes)
        ran = service.get(daily["id"])["last_run"]
        self.assertGreater(ran, 0)
        self.assertNotIn(daily["id"], [a["id"] for a in service.due()])
        self.assertNotEqual(dialog.table.item(0, 2).text(), "Not yet")

    def test_a_routine_is_kept_as_the_automation_it_is(self):
        from browser.automation.automations import from_routine

        mail = from_routine(
            {
                "name": "Mail",
                "ask": "Anything new?",
                "kind": "daily",
                "at": "07:00",
                "days": [0, 1, 2],
                "pages": ["https://mail.example/"],
                "signin": True,
                "brief": True,
            }
        )
        self.assertEqual(describe_trigger(mail["trigger"]), "Mon, Tue, Wed at 07:00")
        self.assertEqual(
            [s["do"] for s in mail["steps"]], ["gather", "noticed", "chat"]
        )
        self.assertTrue(mail["steps"][0]["signin"])
        news = from_routine(
            {
                "name": "News",
                "ask": "x",
                "kind": "hours",
                "every": 6,
                "pages": ["https://news.example/"],
                "tell": "changes",
            }
        )
        self.assertEqual(describe_trigger(news["trigger"]), "Every 6 hours")
        self.assertEqual(
            [s["do"] for s in news["steps"]], ["gather", "changed", "notify"]
        )

    def test_the_editor_builds_steps_and_saves(self):
        from browser.automation.automations_dialog import (
            AutomationEditor,
            AutomationsDialog,
        )

        editor = AutomationEditor(self.window)
        editor.name.setText("Look")
        editor.step_kind.setCurrentIndex(editor.step_kind.findData("open"))
        editor.step_value.setText("not a url")
        editor.add_step()
        self.assertIn("http", editor.status.text())
        editor.step_value.setText("https://example.com/")
        editor.add_step()
        editor.step_kind.setCurrentIndex(editor.step_kind.findData("changed"))
        editor.add_step()
        editor.list.setCurrentRow(1)
        editor.move_step(-1)
        self.assertEqual([s["do"] for s in editor.steps], ["changed", "open"])
        editor.save()
        service = self.window.profile_manager.registry.automations
        self.assertEqual(service.list()[0]["name"], "Look")
        dialog = AutomationsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 1).text(), "When you run it")
        self.window._fill_automations_menu()
        labels = [a.text() for a in self.window.automations_menu.actions()]
        self.assertIn("Run automation: Look", labels)

    def test_new_triggers_start_them_with_what_happened(self):
        from types import SimpleNamespace

        service = self.automations()
        profile = self.window.profile_manager.current_profile_name
        service.add(
            {
                "name": "PDFs",
                "trigger": {"kind": "download", "match": ".pdf"},
                "steps": [{"do": "notify", "value": "{last}"}],
            },
            profile,
        )
        service.add(
            {
                "name": "Shop",
                "trigger": {"kind": "visit", "site": "https://www.Shop.example/x"},
                "steps": [{"do": "notify", "value": "{last}"}],
            },
            profile,
        )
        record = SimpleNamespace(
            name="bill.pdf",
            path="/d/bill.pdf",
            url="https://a.example/",
            profile=profile,
        )
        service.download_finished(SimpleNamespace(**{**vars(record), "name": "a.zip"}))
        service.download_finished(
            SimpleNamespace(**{**vars(record), "profile": "search"})
        )
        service.download_finished(record)
        self.wait(lambda: self.notes)
        self.assertEqual(
            self.notes, [("PDFs", "bill.pdf\n/d/bill.pdf\nfrom https://a.example/")]
        )
        service.visited(profile, "https://news.example/", "News")
        service.visited("search", "https://www.shop.example/", "Shop")
        service.visited(profile, "https://cart.www.shop.example/basket", "Basket")
        service.visited(profile, "https://www.shop.example/again", "Again")  # Too soon.
        self.wait(lambda: len(self.notes) == 2)
        time.sleep(0.1)
        self.app.processEvents()
        self.assertEqual(
            self.notes[1],
            ("Shop", "### Basket\nhttps://cart.www.shop.example/basket"),
        )
        self.assertEqual(len(self.notes), 2)

    def test_shortcut_and_page_menu_triggers(self):
        from PyQt6.QtWidgets import QMenu

        service = self.automations()
        profile = self.window.profile_manager.current_profile_name
        keyed = service.add(
            {
                "name": "Keyed",
                "trigger": {"kind": "shortcut", "keys": "ctrl+alt+k"},
                "steps": [{"do": "notify", "value": "pressed"}],
            },
            profile,
        )
        self.assertEqual(keyed["trigger"]["keys"], "Ctrl+Alt+K")
        for bad in ("k", "", "Ctrl+K, Ctrl+L"):
            with self.assertRaises(ValueError, msg=bad):
                check(
                    {
                        "name": "x",
                        "trigger": {"kind": "shortcut", "keys": bad},
                        "steps": [{"do": "changed"}],
                    }
                )
        self.window._fill_automations_menu()
        (action,) = [
            a
            for a in self.window.automations_menu.actions()
            if a.text().endswith("Keyed")
        ]
        self.assertEqual(action.shortcut().toString(), "Ctrl+Alt+K")
        self.assertIn(action, self.window.actions())
        service.add(
            {
                "name": "Summarize here",
                "trigger": {"kind": "page"},
                "steps": [{"do": "notify", "value": "{last}"}],
            },
            profile,
        )
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setHtml(
            "<title>Deal</title><p>Half price kettles</p>",
            QUrl("https://deal.example/"),
        )
        self.wait(
            lambda: (
                tab.title() == "Deal"
                and tab.url().toString() == "https://deal.example/"
                and not tab.page().isLoading()
            )
        )
        menu = QMenu()
        self.window._add_ask_agent_item(menu, tab, None)
        # Under the page menu's Ask Agent ▸.
        (agent,) = [a.menu() for a in menu.actions() if a.text() == "Ask agent"]
        (runs,) = [
            a.menu()
            for a in agent.actions()
            if a.menu() and a.text() == "Run automation"
        ]
        self.assertEqual(runs.title(), "Run automation")
        runs.actions()[0].trigger()
        self.wait(lambda: self.notes)
        self.assertEqual(self.notes[0][0], "Summarize here")
        self.assertIn("https://deal.example/", self.notes[0][1])
        self.assertIn("Half price kettles", self.notes[0][1])

    def test_decide_save_and_wait_steps(self):
        service = self.automations()
        registry = self.window.profile_manager.registry
        item = service.add(
            {
                "name": "Deal",
                "steps": [
                    {"do": "decide", "value": "Is this cheap? {last}"},
                    {"do": "save", "value": "deal {date}.md"},
                    {"do": "wait", "value": "1"},
                    {"do": "notify", "value": "{last}"},
                ],
            }
        )
        for bad in (
            {"do": "wait", "value": "0"},
            {"do": "wait", "value": "x"},
            {"do": "save", "value": "../escape"},
            {"do": "save", "value": ""},
        ):
            with self.assertRaises(ValueError, msg=bad):
                check({"name": "x", "steps": [bad]})

        class Says(FakeOnce):
            answer = "No."

            def __init__(self, command, prompt, parent=None, **_):
                QObject.__init__(self, parent)
                FakeOnce.asked.append(prompt)
                QTimer.singleShot(0, lambda: self.answered.emit(Says.answer))

        timers = []
        real_start = QTimer.start

        def quick(timer, ms=None):
            if ms == 60_000:
                timers.append(ms)
                ms = 10
            return real_start(timer) if ms is None else real_start(timer, ms)

        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Says),
            patch.object(QTimer, "start", quick),
        ):
            service.run(item["id"], start="Kettle, 12 pounds")
            self.wait(lambda: self.outcomes)
            self.assertEqual(
                self.outcomes[-1], "Stopped at step 1: your assistant said no."
            )
            self.assertIn(
                "Answer only yes or no. Is this cheap? Kettle",
                FakeOnce.asked[-1],
            )
            Says.answer = "Yes, it is."
            service.run(item["id"], start="Kettle, 12 pounds")
            self.wait(lambda: len(self.outcomes) == 2)
        self.assertEqual(self.outcomes[-1], "Done (4 steps).")
        self.assertEqual(timers, [60_000])
        self.assertEqual(self.notes, [("Deal", "Kettle, 12 pounds")])
        library = registry.tasks.library
        (folder,) = [f for f in library.folders() if f["name"] == "Automations"]
        self.assertFalse(folder["enabled"])  # Not shared with agents by itself.
        (entry,) = library.list(folder["id"])["entries"]
        self.assertTrue(entry["path"].startswith("deal 20"))

    def test_the_editor_sets_the_new_triggers(self):
        from browser.automation.automations_dialog import AutomationEditor

        editor = AutomationEditor(self.window)
        self.addCleanup(editor.deleteLater)
        editor.name.setText("Visit")
        editor.trigger.setCurrentIndex(editor.trigger.findData("visit"))
        self.assertFalse(editor.trigger_value.isHidden())
        editor.trigger_value.setText("shop.example")
        editor.step_kind.setCurrentIndex(editor.step_kind.findData("wait"))
        editor.step_value.setText("5")
        editor.add_step()
        self.assertEqual(
            editor.values()["trigger"], {"kind": "visit", "site": "shop.example"}
        )
        self.assertEqual(editor.steps, [{"do": "wait", "value": "5"}])
        editor.load(
            check(
                {
                    "name": "K",
                    "trigger": {"kind": "shortcut", "keys": "Alt+J"},
                    "steps": [{"do": "changed"}],
                }
            )
        )
        self.assertEqual(editor.trigger_value.text(), "Alt+J")
        editor.trigger.setCurrentIndex(editor.trigger.findData("page"))
        self.assertTrue(editor.trigger_value.isHidden())

    def test_each_run_keeps_what_every_step_had_and_gave(self):
        from browser.automation.automations import RUNS_KEPT
        from browser.automation.automations_dialog import (
            AutomationsDialog,
            describe_run,
        )

        site = self.serve()
        service = self.automations()
        item = service.add(
            {
                "name": "Kettle",
                "steps": [
                    {"do": "read", "value": site + "/kettle"},
                    {"do": "contains", "value": "sold out"},
                    {"do": "notify", "value": "{last}"},
                ],
            }
        )
        Stock.level = "in stock"
        service.run(item["id"], start="pressed Run now")
        self.wait(lambda: self.outcomes)
        Stock.level = "sold out"
        service.run(item["id"])
        self.wait(lambda: len(self.outcomes) == 2)
        latest, first = service.history(item["id"])
        self.assertEqual(latest["outcome"], "Done (3 steps).")
        self.assertEqual([s["n"] for s in latest["steps"]], [1, 2, 3])
        self.assertIn("sold out", latest["steps"][0]["gave"])
        self.assertEqual(first["start"], "pressed Run now")
        stopped = first["steps"][-1]
        self.assertEqual(stopped["n"], 2)
        self.assertTrue(stopped["stopped"])
        self.assertNotIn("gave", stopped)
        text = describe_run(first)
        self.assertIn("2. Go on only if it contains “sold out”", text)
        self.assertIn("stopped here", text)
        # Shown from Automations → History…, newest first.
        dialog = AutomationsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.table.setCurrentCell(0, 0)
        history = dialog.history()
        self.assertEqual(history.runs.count(), 2)
        self.assertIn("Done (3 steps).", history.runs.item(0).text())
        self.assertIn("1. Read", history.detail.text())
        # Only the last RUNS_KEPT; kept on disk; cleared on request or removal.
        service.runs[item["id"]] = [dict(first, outcome=str(n)) for n in range(40)]
        service._keep_run(
            service.get(item["id"]), {"started": 1, "start": "", "log": []}, "new"
        )
        self.assertEqual(len(service.history(item["id"])), RUNS_KEPT)
        self.assertEqual(service.history(item["id"])[0]["outcome"], "new")
        self.assertTrue(service.runs_path.exists())
        history.clear()
        self.assertEqual(service.history(item["id"]), [])
        self.assertEqual(history.runs.count(), 0)
        service.run(item["id"])
        self.wait(lambda: len(self.outcomes) == 3)
        service.remove(item["id"])
        self.assertNotIn(item["id"], service.runs)

    def test_examples_open_in_the_editor_and_keep_their_days(self):
        from browser.automation.automations import starters
        from browser.automation.automations_dialog import AutomationsDialog

        self.assertGreaterEqual(len(starters()), 5)
        for title, what, automation, hint in starters():
            check(automation)  # Every example is a valid automation.
            self.assertTrue(what and hint, title)
        service = self.automations()
        dialog = AutomationsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        examples = dialog.examples()
        self.assertEqual(examples.list.count(), len(starters()))
        examples.list.setCurrentRow(0)
        editor = examples.use()
        self.assertEqual(editor.name.text(), "Morning brief")
        self.assertIn("calendar", editor.status.text())
        self.assertEqual(editor.timing.currentText(), "Weekdays at")
        editor.save()
        (saved,) = service.list()
        self.assertEqual(saved["trigger"]["days"], [0, 1, 2, 3, 4])  # Not every day.
        # An unusual set of days is kept, and can be changed.
        from browser.automation.automations_dialog import AutomationEditor

        editor = AutomationEditor(
            self.window, dict(saved, trigger=dict(saved["trigger"], days=[1, 3]))
        )
        self.addCleanup(editor.deleteLater)
        self.assertEqual(editor.timing.currentText(), "Tue, Thu at")
        editor.timing.setCurrentIndex(editor.timing.findText("Weekends at"))
        self.assertEqual(editor.values()["trigger"]["days"], [5, 6])

    def test_a_long_result_notifies_its_start_and_a_click_shows_it_all(self):
        from browser.automation.automations import notification_body
        from browser.automation.automations_dialog import RunHistoryDialog
        from browser.desktop.notifications import notifications_for

        self.assertEqual(notification_body("Kettle is $44."), "Kettle is $44.")
        headlines = (
            "1. Spain's right wing heads for power as Sánchez resigns as Socialist"
            " Party leader\n2. Spain's conservatives celebrate win\n3. Three"
            " questions facing Nvidia's Jensen Huang"
        )
        service = self.automations()
        registry = self.window.profile_manager.registry
        sent = []
        with patch.object(
            notifications_for(registry),
            "notify",
            side_effect=lambda summary, body="", on_click=None, **_: sent.append(
                (summary, body, on_click)
            ),
        ):
            item = service.add(
                {
                    "name": "Headlines",
                    "trigger": {"kind": "manual"},
                    "steps": [{"do": "notify", "value": headlines}],
                },
                self.window.profile_manager.current_profile_name,
            )
            service.run(item["id"])
            self.wait(lambda: sent)
        summary, body, on_click = sent[0]
        # The first headline, and that two more are a click away.
        self.assertEqual(summary, "Headlines")
        self.assertEqual(
            body,
            "1. Spain's right wing heads for power as Sánchez resigns as Socialist"
            " Party leader\n…and 2 more lines. Click to see it all (also in"
            " Automations → History).",
        )
        on_click()
        (shown,) = [
            host.source
            for host in self.window._html_dialogs
            if isinstance(host.source, RunHistoryDialog)
        ]
        self.assertEqual(shown.automation["id"], item["id"])
        shown.reject()

    def test_history_shows_what_a_run_gave_to_read(self):
        from browser.automation.automations_dialog import AutomationsDialog

        service = self.automations()
        headlines = "1. First headline\n2. Second headline\n3. Third headline"
        item = service.add(
            {
                "name": "Headlines",
                "trigger": {"kind": "manual"},
                "steps": [{"do": "contains", "value": "headline"}],
            },
            self.window.profile_manager.current_profile_name,
        )
        service.run(item["id"], start=headlines)
        self.wait(lambda: self.outcomes)
        # Kept as written, its lines and all (the steps keep a short part).
        (run,) = service.history(item["id"])
        self.assertEqual(run["result"], headlines)
        dialog = AutomationsDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.table.setCurrentCell(0, 0)
        history = dialog.history()
        # Shown to read (ordinary text, not a box of log lines), then each step.
        self.assertEqual(history.gave.title(), "What it gave")
        self.assertEqual(history.outcome.text(), headlines)
        self.assertEqual(history.outcome.property("role"), "result")
        self.assertIn("1. Go on only if it contains", history.detail.text())
        history.reject()

    def test_the_editors_save_comes_after_the_steps_not_over_them(self):
        from PyQt6 import sip

        from browser.automation.automations_dialog import AutomationEditor

        self.automations()
        editor = AutomationEditor(self.window)
        editor.load(
            {
                "name": "Headlines",
                "trigger": {"kind": "manual"},
                "steps": [
                    {"do": "read", "value": "https://news.example/"},
                    {"do": "ask", "value": "The top 3 headlines, one per line."},
                    {"do": "notify", "value": "{last}"},
                ],
            }
        )
        host = self.window._present_dialog(editor, modal=False)
        self.addCleanup(lambda: sip.isdeleted(editor) or editor.reject())
        found = []

        def check():
            found.clear()
            host.surface.page.runJavaScript(
                "(() => { const save = [...document.querySelectorAll('button')]"
                ".find(b => b.textContent.trim() === 'Save');"
                " const steps = [...document.querySelectorAll('td, li')]"
                ".find(c => c.textContent.startsWith('3. Notify'));"
                " return save && steps ? [!!save.closest('[data-footer=true]'),"
                " !!(steps.compareDocumentPosition(save)"
                " & Node.DOCUMENT_POSITION_FOLLOWING)] : null; })()",
                found.append,
            )
            self.wait(lambda: found)
            return found[0]

        self.wait(lambda: host.surface.ready and check() is not None)
        # Save is not in a bar floating over the form, and comes after step 3.
        self.assertEqual(check(), [False, True])

    def test_adding_a_step_is_its_own_box_folded_once_there_are_steps(self):
        # Round 13 (ai): after Write it for me filled step 1, an empty "Read a
        # page (with your sign-ins)" list and https:// box under it looked
        # like a second step, or a template. Adding is a titled box, open for
        # the first step, folded behind "+ Add a step" once there are steps.
        from browser.automation.automations_dialog import AutomationEditor

        self.automations()
        editor = AutomationEditor(self.window)
        self.addCleanup(editor.deleteLater)
        self.assertFalse(editor.adder.isHidden())
        self.assertEqual(editor.adder.title(), "First step")
        self.assertTrue(editor.add_more.isHidden())
        self.assertTrue(all(b.isHidden() for b in editor.moves))
        editor.load(
            {
                "name": "Support Wikipedia",
                "trigger": {"kind": "visit", "site": "en.wikipedia.org"},
                "steps": [{"do": "notify", "value": "Consider donating later."}],
            }
        )
        self.assertTrue(editor.adder.isHidden())
        self.assertFalse(editor.add_more.isHidden())
        self.assertEqual(editor.add_more.text(), "+ Add a step")
        self.assertFalse(any(b.isHidden() for b in editor.moves))
        # Opened, it says what it is, and adds after the steps there are.
        editor.add_more.click()
        self.assertFalse(editor.adder.isHidden())
        self.assertEqual(editor.adder.title(), "Add a step")
        self.assertTrue(editor.add_more.isHidden())
        editor.step_kind.setCurrentIndex(editor.step_kind.findData("open"))
        editor.step_value.setText("https://donate.example/")
        editor.add_step()
        self.assertEqual([s["do"] for s in editor.steps], ["notify", "open"])
        self.assertFalse(editor.adder.isHidden())  # Open for the next one.
        editor.hide_adder.click()
        self.assertTrue(editor.adder.isHidden())
        self.assertEqual(
            editor.values()["steps"],
            [
                {"do": "notify", "value": "Consider donating later."},
                {"do": "open", "value": "https://donate.example/"},
            ],
        )

    def test_a_schedule_says_when_once(self):
        from browser.automation.automations_dialog import AutomationEditor

        self.automations()
        editor = AutomationEditor(self.window)
        self.addCleanup(editor.deleteLater)
        editor.trigger.setCurrentIndex(editor.trigger.findData("schedule"))
        # One list says when ("Every day at" 08:00), not "Every day at /
        # 08:00 / Every day".
        labels = [editor.timing.itemText(i) for i in range(editor.timing.count())]
        self.assertEqual(
            labels[:4], ["Every day at", "Weekdays at", "Weekends at", "Every 1 hour"]
        )
        self.assertFalse(hasattr(editor, "days"))
        self.assertFalse(editor.at.isHidden())
        editor.at.setText("07:30")
        self.assertEqual(
            editor.values()["trigger"],
            {"kind": "schedule", "at": "07:30", "days": [0, 1, 2, 3, 4, 5, 6]},
        )
        editor.timing.setCurrentIndex(editor.timing.findText("Every 2 hours"))
        self.assertTrue(editor.at.isHidden())
        self.assertEqual(editor.values()["trigger"], {"kind": "schedule", "every": 2})


if __name__ == "__main__":
    unittest.main()
