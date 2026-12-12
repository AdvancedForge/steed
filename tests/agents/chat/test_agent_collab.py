"""Working with your agent on more than one page: watches that act when they
fire, Organize Tabs and Compare Tabs (stand-in agents here)."""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import repo
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from agents.chat.ask_agent_support import FakeSidebar
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.agents.providers import agent_once
from browser.desktop.desktop_notify import DesktopNotifier
from browser.tabs.compare_tabs import COMPARE, CompareDialog
from browser.tabs.tab_organizer import OrganizeDialog
from browser.tabs.tab_plan import organize_prompt, parse_plan
from browser.watches.watches import then_prompt
from browser.window.browser_window import BrowserWindow

ORGANIZER = [
    sys.executable,
    str(repo.FIXTURES / "fake_organizer_agent.py"),
]


class PartsTests(unittest.TestCase):
    def test_a_plan_keeps_only_tabs_that_exist_once_each(self):
        reply = (
            "Sure.\n"
            '{"groups": [{"name": " Trip  planning ", "tabs": [1, 2, 9, "3"]},'
            ' {"name": "Again", "tabs": [2]}, {"name": "", "tabs": [3]}],'
            ' "duplicates": [3, 3, 0]}'
        )
        self.assertEqual(
            parse_plan(reply, 3),
            {"groups": [("Trip planning", [0, 1])], "duplicates": [2]},
        )
        for unusable in ("No idea.", "{not json}", "[1, 2]", '{"groups": []}'):
            self.assertIsNone(parse_plan(unusable, 3), unusable)

    def test_prompts_carry_only_what_is_needed(self):
        prompt = organize_prompt([("Flights\nto Oslo", "https://a.test/f")])
        self.assertIn("1. Flights to Oslo — https://a.test/f", prompt)
        watch = {"title": "Kettle", "url": "https://shop.test/k", "then": "buy it"}
        self.assertIn("I asked you to: buy it", then_prompt(watch, "It is $44."))


class CollabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.registry = self.window.profile_manager.registry
        self.service = self.registry.tasks
        self.sidebar = FakeSidebar()
        self.toggle = patch.object(
            self.window, "_toggle_agent_sidebar", side_effect=self.show_sidebar
        )
        self.toggle.start()

    def show_sidebar(self, visible):
        self.window.agent_sidebar = self.sidebar

    def tearDown(self):
        self.toggle.stop()
        self.window.agent_sidebar = None
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def pages(self, *pages):
        """Web pages in tabs, without the network: (title, url, text)."""
        tabs = [self.window.tabs[self.window.current_tab_index]]
        while len(tabs) < len(pages):
            tabs.append(self.window._new_tab(url="about:blank", return_tab=True))
        for tab, (title, url, text) in zip(tabs, pages, strict=True):
            tab.setHtml(f"<title>{title}</title><p>{text}</p>", QUrl(url))
        self.wait(
            lambda: all(
                tab.title() == title and tab.url().toString() == url
                for tab, (title, url, _) in zip(tabs, pages, strict=True)
            )
        )
        return tabs

    def test_a_connecting_chats_message_box_shows_your_words_not_the_pages(self):
        # Round 11 (power): an "@" question in a chat still connecting put
        # the page's raw text in the message box; Summarise did the same.
        from browser.reading.page_text import attached_pages

        message = attached_pages(
            "How long does it boil?",
            [("Kettle A", "https://shop.test/a", "The steel kettle boils fast.")],
        )
        with patch.object(self.service, "send_message") as send:
            task = self.window.agent_message(message, send=True)
            self.assertEqual(self.sidebar.drafts, ["How long does it boil?"])
            send.assert_not_called()
            self.service.external_tasks.add(task)
            try:
                self.wait(lambda: send.called)
            finally:
                self.service.external_tasks.discard(task)
        # The page goes with it once connected, and the box empties.
        send.assert_called_once_with(task, message)
        self.assertIn("The steel kettle boils fast.", message)
        self.assertEqual(self.sidebar.drafts[-1], "")

    def test_a_new_chat_gets_the_message_once_it_is_connected(self):
        with patch.object(self.service, "send_message") as send:
            task = self.window.agent_message("Check the kettle.", send=True)
            self.assertEqual(task, "new-task")
            self.assertEqual(self.sidebar.drafts, ["Check the kettle."])
            send.assert_not_called()  # Still starting: it waits as a draft.
            self.service.external_tasks.add("new-task")
            try:
                self.wait(lambda: send.called)
            finally:
                self.service.external_tasks.discard("new-task")
        send.assert_called_once_with("new-task", "Check the kettle.")
        self.assertEqual(self.sidebar.drafts[-1], "")
        # One you change while the chat starts is yours to send: it doesn't
        # go as it was (and again as you send yours).
        with patch.object(self.service, "send_message") as send:
            self.window.agent_message("Check the kettle.", send=True)
            self.sidebar.set_draft("Check the kettle and the toaster.")
            self.service.external_tasks.add("new-task")
            try:
                started = time.monotonic()
                self.wait(lambda: time.monotonic() - started > 0.6)
            finally:
                self.service.external_tasks.discard("new-task")
        send.assert_not_called()
        self.assertEqual(self.sidebar.drafts[-1], "Check the kettle and the toaster.")
        self.sidebar.drafts.clear()
        # What you had typed in the empty chat it replaced is yours again
        # once the message has gone.
        self.sidebar._task_id = None
        self.sidebar.draft = "Half a thought"
        with patch.object(self.service, "send_message") as send:
            self.window.agent_message("Check the kettle.", send=True)
            self.assertEqual(self.sidebar.drafts[-1], "Check the kettle.")
            self.service.external_tasks.add("new-task")
            try:
                self.wait(lambda: send.called)
            finally:
                self.service.external_tasks.discard("new-task")
        self.assertEqual(self.sidebar.drafts[-1], "Half a thought")
        del self.sidebar.draft
        # A routine's run: a new conversation, even with one open.
        self.service.external_tasks.add("open-task")
        self.sidebar._task_id = "open-task"
        self.sidebar.start_chat = lambda: "fresh"  # The chat it started.
        with patch.object(self.window, "_send_when_ready") as later:
            self.assertEqual(
                self.window.agent_message("Brief", send=True, new_chat=True), "fresh"
            )
        later.assert_called_once_with("fresh", "Brief", keep="", shown="Brief")
        # No agent could start one: nothing is sent to the open conversation.
        self.sidebar._task_id = "open-task"
        self.sidebar.start_chat = lambda: None
        self.assertIsNone(self.window.agent_message("Brief", send=True, new_chat=True))
        self.service.external_tasks.discard("open-task")
        del self.sidebar.start_chat  # Back to the stand-in's own.
        # Without send, it is only a draft.
        self.sidebar._task_id = None
        self.window.agent_message("Compare these.")
        self.assertEqual(self.sidebar.drafts[-1], "Compare these.")

    def test_a_watch_that_fires_can_start_its_then_action(self):
        self.window._watch_alerts()
        watch = {
            "id": "w",
            "title": "Kettle",
            "url": "https://shop.test/k",
            "then": "add it to my cart",
            "then_mode": "ask",
        }
        with (
            patch.object(DesktopNotifier, "notify") as notify,
            patch.object(BrowserWindow, "agent_message") as message,
        ):
            # Ask first: the notification says what will happen; a click starts it.
            self.registry.watches.fired.emit(watch, "It is $44.")
            (title, body), options = notify.call_args
            self.assertEqual(title, "Kettle")
            self.assertIn("add it to my cart", body)
            message.assert_not_called()
            options["on_click"]()
            text = message.call_args.args[0]
            self.assertIn("It is $44.", text)
            self.assertIn("I asked you to: add it to my cart", text)
            self.assertTrue(message.call_args.kwargs["send"])
            # At once: started straight away, and you are told.
            message.reset_mock()
            self.registry.watches.fired.emit({**watch, "then_mode": "now"}, "$44.")
            message.assert_called_once()
            self.assertIn("on it", notify.call_args.args[1])
            # No then: just the news, and a click opens the page.
            message.reset_mock()
            self.registry.watches.fired.emit({**watch, "then": ""}, "$44.")
            self.assertEqual(notify.call_args.args[1], "$44.")
            message.assert_not_called()
            # Signed out: one notice that opens the page to sign in.
            with patch.object(BrowserWindow, "_new_tab") as opened:
                self.registry.watches.signed_out.emit(watch)
                self.assertEqual(
                    notify.call_args.args[0], "Sign in again to keep watching Kettle"
                )
                notify.call_args.kwargs["on_click"]()
                opened.assert_called_once_with(url="https://shop.test/k")
        with self.assertRaises(ValueError):
            self.registry.watches.add(
                "https://shop.test/k", "global", "K", then="x", then_mode="later"
            )

    def test_organize_tabs_applies_the_agents_plan_when_you_choose(self):
        tabs = self.pages(
            ("Flights to Oslo", "https://air.test/oslo", "Fares"),
            ("Recipes for soup", "https://food.test/soup", "Leeks"),
            ("Flights home", "https://air.test/home", "Fares"),
            ("Recipes again", "https://food.test/soup", "Leeks"),
        )
        with patch.object(
            agent_once, "agent_commands", return_value={"fake": ORGANIZER}
        ):
            dialog = OrganizeDialog(self.window, tabs)
        self.wait(lambda: dialog.apply_button.isEnabled())
        # Every tab, with where it goes: the duplicate too.
        self.assertEqual(dialog.table.rowCount(), 4)
        self.assertEqual(dialog.table.item(3, 0).text(), "Duplicate: closes")
        self.assertEqual(dialog.close_duplicates.text(), "Close 1 duplicate tab")
        self.assertIsNone(tabs[0].group)  # Nothing changes before Apply.
        dialog.apply()
        self.assertEqual(
            [tab.group for tab in tabs[:3]], ["Flights", "Recipes", "Flights"]
        )
        self.assertNotIn(tabs[3], self.window.tabs)
        # Each group's tabs are moved together, so the strip shows one
        # "Flights" group, not two.
        order = [tab.group for tab in self.window.tabs if tab.group]
        self.assertEqual(order, ["Flights", "Flights", "Recipes"])
        strip = [
            record["group"] for record in self.window.tab_bar.records if record["group"]
        ]
        self.assertEqual(strip, order)

    def test_organize_tabs_says_what_its_agent_used(self):
        # Round 13: a quick job says what its agent reported using, and what
        # that comes out of ("not reported" when the agent doesn't say).
        tabs = self.pages(
            ("Flights to Oslo", "https://air.test/oslo", "Fares"),
            ("Flights home", "https://air.test/home", "Fares"),
        )
        plan = '{"groups": [{"name": "Flights", "tabs": [1, 2]}], "duplicates": []}'
        fake = [
            sys.executable,
            str(repo.FIXTURES / "fake_json_agent.py"),
            "codex",
            plan,
        ]
        with patch.object(agent_once, "agent_commands", return_value={"fake": fake}):
            dialog = OrganizeDialog(self.window, tabs)
        self.wait(lambda: dialog.apply_button.isEnabled())
        self.assertFalse(dialog.used.isHidden())
        self.assertEqual(
            dialog.used.text(), "Your agent used 14k tokens (plan not reported)."
        )
        dialog.reject()

    def test_organize_tabs_says_what_it_left_out_and_lets_you_change_it(self):
        tabs = self.pages(
            ("Flights to Oslo", "https://air.test/oslo", "Fares"),
            ("Recipes for soup", "https://food.test/soup", "Leeks"),
            ("Wikipedia", "https://wiki.test/", "Horses"),
            ("Flights home", "https://air.test/home", "Fares"),
        )
        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = OrganizeDialog(self.window, tabs)
        dialog.show_plan(
            '{"groups": [{"name": "Trips", "tabs": [1, 4]},'
            ' {"name": "Food", "tabs": [2]}], "duplicates": []}'
        )

        def rows():
            return [
                (dialog.table.item(r, 0).text(), dialog.table.item(r, 1).text())
                for r in range(dialog.table.rowCount())
            ]

        # The tab it put in no group is listed, and the plan says so.
        self.assertIn(("No group", "Wikipedia"), rows())
        self.assertIn(
            "Not in a group: Wikipedia (they stay as they are).", dialog.status.text()
        )
        # Rename a group…
        dialog.group_pick.setCurrentIndex(dialog.group_pick.findText("Trips"))
        dialog.group_name.setText("Flights")
        dialog.rename_button.click()
        self.assertIn(("Flights", "Flights to Oslo"), rows())
        # …put a tab in another group…
        dialog.table.selectRow(rows().index(("No group", "Wikipedia")))
        dialog.move_to.setCurrentIndex(dialog.move_to.findText("Food"))
        self.assertIn(("Food", "Wikipedia"), rows())
        self.assertNotIn("Not in a group", dialog.status.text())
        # …or take one out of its group…
        dialog.table.selectRow(rows().index(("Flights", "Flights home")))
        dialog.move_to.setCurrentIndex(dialog.move_to.findText("No group"))
        self.assertIn(("No group", "Flights home"), rows())
        # …and remove a group: its tabs stay as they are.
        dialog.group_pick.setCurrentIndex(dialog.group_pick.findText("Food"))
        dialog.remove_button.click()
        self.assertEqual(
            [dialog.group_pick.itemText(i) for i in range(dialog.group_pick.count())],
            ["Flights"],
        )
        self.assertIsNone(tabs[0].group)  # Nothing changes before Apply.
        dialog.apply()
        self.assertEqual([tab.group for tab in tabs], ["Flights", None, None, None])

    def test_organize_tabs_without_an_agent_says_so(self):
        tabs = self.pages(("A", "https://a.test/", "a"), ("B", "https://b.test/", "b"))
        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = OrganizeDialog(self.window, tabs)
        self.assertIn("Use any model", dialog.status.text())
        self.assertFalse(dialog.apply_button.isEnabled())

    def test_compare_tabs_attaches_them_to_a_clean_question(self):
        # Round 11 (everyday): the message box filled with the pages' text
        # and "call browser.read_tab…". The tabs go as chips; the box holds
        # only the start of your question.
        tabs = self.pages(
            ("Kettle A", "https://shop.test/a", "Steel, $40"),
            ("Kettle B", "https://shop.test/b", "Glass, $55"),
            ("Kettle C", "https://shop.test/c", "Copper, $90"),
        )
        dialog = CompareDialog(self.window)
        self.assertEqual(dialog.list.count(), 3)
        dialog.compare()
        self.assertEqual(dialog.status.text(), "Tick at least two tabs.")
        for row in (0, 2):
            dialog.list.item(row).setCheckState(Qt.CheckState.Checked)
        dialog.list.item(1).setCheckState(Qt.CheckState.Unchecked)
        with patch.object(self.service, "send_message") as send:
            dialog.compare()
        send.assert_not_called()  # Nothing goes before you send it.
        self.assertEqual(self.sidebar.drafts, [COMPARE])
        self.assertEqual(self.sidebar.prepared, True)  # Yours to finish.
        self.assertEqual(self.sidebar.focused, 1)
        # Only the tabs you ticked, in the order of the tab strip.
        self.assertEqual(self.sidebar.attached, [("new-task", [tabs[0], tabs[2]])])
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)

    def test_summarise_ticks_every_tab_and_sends_at_once(self):
        self.pages(
            ("Kettle A", "https://shop.test/a", "Steel, $40"),
            ("Kettle B", "https://shop.test/b", "Glass, $55"),
        )
        dialog = CompareDialog(self.window, summarise=True)
        self.assertEqual(dialog.go.text(), "Summarise")
        self.assertEqual(len(dialog.chosen()), 2)
        dialog.list.item(1).setCheckState(Qt.CheckState.Unchecked)
        with patch.object(BrowserWindow, "agent_message") as message:
            dialog.compare()  # One page is enough to summarise.
            self.wait(lambda: message.called)
        text = message.call_args.args[0]
        self.assertTrue(text.startswith("Summarise each of these pages"))
        self.assertIn("Steel, $40", text)
        self.assertNotIn("Glass", text)
        self.assertTrue(message.call_args.kwargs["send"])
        # In a chat of its own, the page as an attachment (a chip in the chat).
        self.assertTrue(message.call_args.kwargs["new_chat"])
        self.assertIn("\n\n[Attached tab: Kettle A — https://shop.test/a]\n", text)

    def test_summarising_long_pages_fits_one_message(self):
        long = "Kettles boil water. " * 3000
        self.pages(
            ("Kettle A", "https://shop.test/a", long),
            ("Kettle B", "https://shop.test/b", "Glass, $55"),
            ("Kettle C", "https://shop.test/c", "日本語のテキスト。" * 2000),
        )
        dialog = CompareDialog(self.window, summarise=True)
        with patch.object(BrowserWindow, "agent_message", return_value="t") as message:
            dialog.compare()
            self.wait(lambda: message.called)
        text = message.call_args.args[0]
        self.assertLessEqual(len(text.encode()), 8192)
        self.assertEqual(text.count("[Attached tab: "), 3)
        self.assertIn("Glass, $55", text)  # A short page goes whole,
        # and the long ones share the rest, each saying how much of it went.
        from browser.reading.page_text import TRIMMED

        self.assertEqual(text.count(TRIMMED), 2)
        self.assertGreater(len(text), 3000)
        # A tab that does not answer in time goes with a note, not silence.
        from browser import webengine
        from browser.reading.page_text import UNREAD

        frozen = self.window.tabs[1]
        self.window._switch_tab(0)
        webengine.set_tab_state(frozen.page(), webengine.FROZEN)
        self.wait(lambda: webengine.tab_state(frozen.page()) == webengine.FROZEN)
        dialog = CompareDialog(self.window, summarise=True)
        with (
            patch.object(BrowserWindow, "agent_message", return_value="t") as message,
            patch.object(webengine, "wake"),
            # Short, but long enough for the tabs that do answer on a busy
            # machine (at 300 ms they sometimes didn't).
            patch("browser.reading.page_text.READ_WAIT_MS", 2500),
        ):
            dialog.compare()
            self.wait(lambda: message.called)
        text = message.call_args.args[0]
        self.assertIn("[Attached tab: Kettle B — https://shop.test/b]\n" + UNREAD, text)
        self.assertIn("Kettles boil water.", text)
        # No chat could start (two already busy): the dialog says why.
        dialog = CompareDialog(self.window, summarise=True)
        self.window.agent_sidebar = self.sidebar
        self.sidebar._error = "You already have two chats going."
        with patch.object(BrowserWindow, "agent_message", return_value=None):
            dialog.compare()
            self.wait(lambda: dialog.go.isEnabled())
        self.assertEqual(dialog.status.text(), "You already have two chats going.")
        self.assertFalse(dialog.result())
        dialog.reject()


class CompareInChatTests(unittest.TestCase):
    """Compare with Other Tabs in the real agent sidebar: chips and a clean
    message box; the pages' text goes only when you send."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.service = self.window.profile_manager.registry.tasks

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    wait = CollabTests.wait
    pages = CollabTests.pages

    def test_the_message_box_shows_your_question_and_the_tabs_as_chips(self):
        self.pages(
            ("Kettle A", "https://shop.test/a", "Steel, $40"),
            ("Kettle B", "https://shop.test/b", "Copper, $90"),
        )
        self.window._toggle_agent_sidebar(True)
        sidebar = self.window.agent_sidebar
        self.assertIsInstance(sidebar, AgentSidebar)
        task = self.service._create("A connected chat").task_id
        self.service.external_connection(task, True)
        sidebar.refresh()
        sidebar.select_task(task)
        dialog = CompareDialog(self.window)
        for row in range(2):
            dialog.list.item(row).setCheckState(Qt.CheckState.Checked)
        dialog.compare()
        self.assertEqual(sidebar.draft, COMPARE)
        tokens = sidebar.state["attached_pages"]
        titles = {m["id"]: m["title"] for m in sidebar.state["mention_tabs"]}
        self.assertEqual(sorted(titles[t] for t in tokens), ["Kettle A", "Kettle B"])
        self.assertNotIn("Steel", sidebar.draft)
        self.assertNotIn("read_tab", sidebar.draft)
        # You finish the question and send: the pages go with it.
        sidebar.set_draft(COMPARE + "which boils faster?")
        sidebar.send_message()
        self.wait(lambda: self.service.messages.read(task)["messages"])
        (message,) = self.service.messages.read(task)["messages"]
        text = message["text"]
        self.assertTrue(text.startswith("Compare these tabs: which boils faster?"))
        self.assertIn("[Attached tab: Kettle A — https://shop.test/a]", text)
        self.assertIn("[Attached tab: Kettle B — https://shop.test/b]", text)
        self.assertIn("Steel, $40", text)
        self.assertIn("Copper, $90", text)
        self.assertNotIn(task, sidebar._attached)  # Sent once.


if __name__ == "__main__":
    unittest.main()
