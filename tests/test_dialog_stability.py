"""Steed's HTML dialogs stay usable whatever happens around them.

Round 11 (ai): New Tab → Summarise my tabs → Summarise, with two chats
waiting, froze the whole browser: the "Close a chat?" question it asked
showed "Loading…" and then "could not load", and nothing closed it.
"""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_live_tabs as live_fixture
from PyQt6.QtCore import QCoreApplication, QEvent, QTimer, QUrl
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.browser_window import BrowserWindow
from ui.agent_sidebar import AgentSidebar
from ui.compare_tabs import CompareDialog
from ui.prompts import MessageBox


class TwoChatsWaiting:
    """The agent sidebar with two chats going, both waiting for you: a new
    chat first asks which of them to close, with the sidebar's own question
    (AgentSidebar._choose_chat_to_end)."""

    def __init__(self, window):
        self.browser_window = window
        self._choices = [
            {"id": "horse", "title": "Horse - Wikipedia"},
            {"id": "form", "title": "Fill the pizza form"},
        ]
        self._task_id = None
        self.drafts = []
        self.closed = []

    def start_chat(self, agent=None):
        chosen = AgentSidebar._choose_chat_to_end(self, ["horse", "form"])
        self.closed.append(chosen)
        if chosen is None:
            return None
        self._task_id = "summary"
        return self._task_id

    def select_task(self, task):
        self._task_id = task

    def set_draft(self, text, version=None, prepared=False):
        self.drafts.append(text)
        return True

    def draft_of(self, task):
        return self.drafts[-1] if self.drafts else ""

    def focus_composer(self):
        pass

    def isVisible(self):
        return True

    def refresh(self):
        pass


class SummariseTabsTests(unittest.TestCase):
    setUpClass = classmethod(live_fixture.LiveTabsTests.setUpClass.__func__)
    tearDownClass = classmethod(live_fixture.LiveTabsTests.tearDownClass.__func__)
    setUp = live_fixture.LiveTabsTests.setUp
    wait_for = live_fixture.LiveTabsTests.wait_for
    command = live_fixture.LiveTabsTests.command
    window = live_fixture.LiveTabsTests.window
    task = live_fixture.LiveTabsTests.task
    share = live_fixture.LiveTabsTests.share

    def tearDown(self):
        for window in self.windows:
            if isinstance(window.agent_sidebar, TwoChatsWaiting):
                window.agent_sidebar = None
        live_fixture.LiveTabsTests.tearDown(self)

    def test_summarise_my_tabs_after_a_tab_was_handed_over_and_taken_back(self):
        window, view = self.window()
        self.page_fixtures["/pizza"] = live_fixture.PIZZA.encode()
        view.setUrl(QUrl(self.origin + "/pizza"))
        self.wait_for(
            lambda: view.title() == "Pizza order" and not view.page().isLoading()
        )
        # The agent filled the form in this tab; then you took it back.
        self.share(window)
        window._take_back_tab(view)
        self.assertIsNone(self.service.backend.live_session(view))
        # New Tab → Summarise my tabs.
        newtab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait_for(lambda: not newtab.page().isLoading())
        sidebar = TwoChatsWaiting(window)
        shown = patch.object(
            window,
            "_toggle_agent_sidebar",
            side_effect=lambda visible: setattr(window, "agent_sidebar", sidebar),
        )
        shown.start()
        self.addCleanup(shown.stop)
        window._start_page_action(newtab, QUrl("steed://action/errand?name=tabs"))
        host = window._html_dialogs[-1]
        source = host.source
        self.assertIsInstance(source, CompareDialog)
        self.assertEqual([tab.title() for tab in source.chosen()], ["Pizza order"])
        self.wait_for(lambda: host.surface.ready)
        # The question that comes up must load and be answerable: answer it
        # once it shows (or, failing, close it after a while: never hang).
        seen = {}

        def answer():
            modal = QApplication.activeModalWidget()
            if isinstance(modal, MessageBox):
                # Asked natively (inside a page's answer): answered, but it
                # isn't the dialog it should be.
                seen["drawn"] = False
                watcher.stop()
                next(b for b in modal.buttons() if b.text().startswith("Close")).click()
                return
            question = next(
                (h for h in window._html_dialogs if isinstance(h.source, MessageBox)),
                None,
            )
            if question is None or question.closed:
                return
            since = seen.setdefault("asked", time.monotonic())
            surface = question.surface
            if surface.ready and surface.stack.currentWidget() is surface.view:
                seen["drawn"] = True
                watcher.stop()
                first = next(
                    b for b in question.source.buttons() if b.text().startswith("Close")
                )
                first.click()
            elif time.monotonic() - since > 10:
                seen["drawn"] = False
                watcher.stop()
                question.reject()

        watcher = QTimer()
        watcher.timeout.connect(answer)
        watcher.start(50)
        self.addCleanup(watcher.stop)
        source.go.click()
        self.wait_for(lambda: "drawn" in seen)
        self.assertTrue(seen["drawn"], "the question's page never loaded")
        # The chat waiting longest closed, and the summary went to a new one.
        self.assertEqual(sidebar.closed, ["horse"])
        self.wait_for(lambda: host.closed)
        self.assertTrue(sidebar.drafts[-1].startswith("Summarise each of these"))
        self.assertIn("[Attached tab: Pizza order — ", sidebar.drafts[-1])


class WindowTests(unittest.TestCase):
    """A browser window in a temporary home, and a question to ask in it."""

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

    def question(self):
        box = MessageBox(self.window)
        box.setWindowTitle("Close a chat?")
        box.setText("Steed runs two chats at once. Close one?")
        box.addButton("Close “Horse”", MessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", MessageBox.ButtonRole.RejectRole)
        return box


class AskedInAnswerTests(WindowTests):
    def test_a_question_asked_inside_a_pages_answer_shows_natively(self):
        # The engine runs nothing else until the answer returns: Steed's
        # HTML question would wait on a page that never loads.
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setHtml("<title>A</title><p>A page</p>", QUrl("https://a.test/"))
        self.wait(lambda: tab.title() == "A" and not tab.page().isLoading())
        answered = []

        def ask(_value):
            box = self.question()

            def answer():
                modal = QApplication.activeModalWidget()
                answered.append(modal is box and box.presentation_host() is None)
                box.buttons()[0].click()

            QTimer.singleShot(100, answer)
            box.exec()
            answered.append(box.clickedButton().text())

        webengine.run_script(tab.page(), "1", ask, world=webengine.PAGE_WORLD)
        self.wait(lambda: len(answered) == 2)
        self.assertEqual(answered, [True, "Close “Horse”"])
        self.assertFalse(webengine.answering())


if __name__ == "__main__":
    unittest.main()
