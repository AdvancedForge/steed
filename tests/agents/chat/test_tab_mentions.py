"""@-mentioned tabs go with a message: title, address and bounded text."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.window.browser_window import BrowserWindow


class TabMentionTests(unittest.TestCase):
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

    def tearDown(self):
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

    @staticmethod
    def sent_to(sent):
        """A stand-in for sending: what would go, and that it went."""

        def send(sidebar, text=None, version=None):
            sent.append(sidebar.draft if text is None else text)
            return True

        return send

    def test_a_mentioned_tab_travels_with_the_message(self):
        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            "<title>Kettle review</title><p>The steel kettle boils in 3 minutes.</p>"
            + "<p>"
            + "filler " * 3000
            + "</p>",
            QUrl("https://reviews.example/kettle"),
        )
        self.wait(lambda: loaded)
        self.window._toggle_agent_sidebar(True)
        sidebar = self.window.agent_sidebar
        self.assertIsInstance(sidebar, AgentSidebar)
        sidebar._publish()
        mentions = sidebar._state["mention_tabs"]
        token = next(m["id"] for m in mentions if m["title"] == "Kettle review")
        sent = []
        sidebar._task_id = "task"
        sidebar._drafts["task"] = "Is this a good kettle?"
        with patch.object(AgentSidebar, "_send_now", self.sent_to(sent)):
            sidebar.send_with_tabs([token, "tab-unknown"])
            self.wait(lambda: sent)
        message = sent[0]
        self.assertTrue(message.startswith("Is this a good kettle?"))
        self.assertIn(
            "[Attached tab: Kettle review — https://reviews.example/kettle]", message
        )
        self.assertIn("boils in 3 minutes", message)
        # Cut short: it says how much went, and how the agent reads on.
        self.assertRegex(
            message,
            r"… \(Only part of this page was sent: its first [\d,]+ of [\d,]+ "
            r"characters\.",
        )
        self.assertLessEqual(len(message.encode("utf-8")), 8192)
        # A page you asked about goes with your next message, once.
        sidebar._drafts["task"] = "What do reviewers think?"
        sidebar.attach_tab("task", tab)
        with patch.object(AgentSidebar, "_send_now", self.sent_to(sent)):
            sidebar.send_message()
            self.wait(lambda: len(sent) == 2)
            self.assertIn("[Attached tab: Kettle review", sent[1])
            self.assertTrue(sent[1].startswith("What do reviewers think?"))
            sidebar._drafts["task"] = "Thanks"
            sidebar.send_message()
        self.assertEqual(sent[2], "Thanks")

    def test_a_sleeping_tab_never_holds_the_message_up(self):
        from browser import webengine
        from browser.reading.page_text import UNREAD

        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            "<title>Kettle review</title><p>The steel kettle boils in 3 minutes.</p>",
            QUrl("https://reviews.example/kettle"),
        )
        self.wait(lambda: loaded)
        self.window._switch_tab(0)  # The review is now behind.
        self.window._toggle_agent_sidebar(True)
        sidebar = self.window.agent_sidebar
        sidebar._publish()
        token = next(
            m["id"]
            for m in sidebar._state["mention_tabs"]
            if m["title"] == "Kettle review"
        )
        sent = []
        sidebar._task_id = "task"
        with patch.object(AgentSidebar, "_send_now", self.sent_to(sent)):
            # Frozen in the background: woken and read.
            webengine.set_tab_state(tab.page(), webengine.FROZEN)
            self.wait(lambda: webengine.tab_state(tab.page()) == webengine.FROZEN)
            sidebar._drafts["task"] = "Is this a good kettle?"
            sidebar.send_with_tabs([token])
            self.wait(lambda: sent)
            self.assertIn("boils in 3 minutes", sent[0])
            # A tab that does not answer in time: the message goes anyway,
            # saying the page could not be read.
            webengine.set_tab_state(tab.page(), webengine.FROZEN)
            self.wait(lambda: webengine.tab_state(tab.page()) == webengine.FROZEN)
            sidebar._drafts["task"] = "And this one?"
            with (
                patch.object(webengine, "wake"),
                patch("browser.reading.page_text.READ_WAIT_MS", 300),
            ):
                sidebar.send_with_tabs([token])
                self.wait(lambda: len(sent) == 2)
        self.assertTrue(sent[1].startswith("And this one?"))
        self.assertIn(
            "[Attached tab: Kettle review — https://reviews.example/kettle]", sent[1]
        )
        self.assertIn(UNREAD, sent[1])

    def test_a_message_not_sent_keeps_the_draft_and_the_page_asked_about(self):
        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            "<title>Kettle review</title><p>The steel kettle boils in 3 minutes.</p>",
            QUrl("https://reviews.example/kettle"),
        )
        self.wait(lambda: loaded)
        self.window._toggle_agent_sidebar(True)
        sidebar = self.window.agent_sidebar
        service = sidebar.service
        task = service._create("A connected chat").task_id
        service.external_connection(task, True)
        sidebar.refresh()
        sidebar.select_task(task)
        typed = "  Is this a good kettle?\n\n"
        sidebar.set_draft(typed)
        sidebar.attach_tab(task, tab)
        with patch.object(
            service, "send_message", side_effect=ValueError("Too long")
        ) as send:
            sidebar.send_message()
            self.wait(lambda: send.called)
        self.assertIn("[Attached tab: Kettle review", send.call_args.args[1])
        # Exactly as you typed it, and the page still goes with the next try.
        self.assertEqual(sidebar.draft, typed)
        self.assertEqual(sidebar.state["draft"], typed)
        self.assertIn("draft is kept", sidebar.state["error"])
        self.assertEqual(sidebar._attached[task], [tab])
        sidebar.send_message()
        self.wait(lambda: service.messages.read(task)["messages"])
        (message,) = service.messages.read(task)["messages"]
        self.assertTrue(message["text"].startswith("Is this a good kettle?"))
        self.assertIn("boils in 3 minutes", message["text"])
        self.assertEqual(sidebar.draft, "")
        self.assertNotIn(task, sidebar._attached)


if __name__ == "__main__":
    unittest.main()
