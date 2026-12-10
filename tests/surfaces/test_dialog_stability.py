"""Steed's HTML dialogs stay usable whatever happens around them.

Round 11 (ai): New Tab → Summarise my tabs → Summarise, with two chats
waiting, froze the whole browser: the "Close a chat?" question it asked
showed "Loading…" and then "could not load", and nothing closed it.
"""

import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import repo
from agents.pages import test_live_tabs as live_fixture
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, QTimer, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.surfaces import html_surface
from browser.surfaces.html_surface import _LocalPage
from browser.surfaces.prompts import MessageBox
from browser.tabs.compare_tabs import SUMMARISE, CompareDialog
from browser.window.browser_window import BrowserWindow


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

    def set_draft_for(self, task, text, prepared=False):
        return self.set_draft(text, prepared=prepared)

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
            # Never a dialog over a dialog (round 12, ai): Summarise is out
            # of sight while the chat starts, so the question is alone.
            seen.setdefault(
                "under",
                [
                    h.source.windowTitle()
                    for h in window._html_dialogs
                    if h is not question and not h.closed and h.isVisible()
                ],
            )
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
        self.assertEqual(seen["under"], [])
        # The chat waiting longest closed, and the summary went to a new one.
        self.assertEqual(sidebar.closed, ["horse"])
        self.wait_for(lambda: host.closed)
        # Its message box shows the request; the pages go once it connects.
        self.assertEqual(sidebar.drafts[-1], SUMMARISE)
        with patch.object(self.service, "send_message") as send:
            self.service.external_tasks.add("summary")
            try:
                self.wait_for(lambda: send.called)
            finally:
                self.service.external_tasks.discard("summary")
        task, message = send.call_args.args
        self.assertEqual(task, "summary")
        self.assertTrue(message.startswith(SUMMARISE))
        self.assertIn("[Attached tab: Pizza order — ", message)


class GiveTabControlTests(unittest.TestCase):
    setUpClass = classmethod(live_fixture.LiveTabsTests.setUpClass.__func__)
    tearDownClass = classmethod(live_fixture.LiveTabsTests.tearDownClass.__func__)
    setUp = live_fixture.LiveTabsTests.setUp
    tearDown = live_fixture.LiveTabsTests.tearDown
    wait_for = live_fixture.LiveTabsTests.wait_for
    command = live_fixture.LiveTabsTests.command
    window = live_fixture.LiveTabsTests.window
    task = live_fixture.LiveTabsTests.task

    def test_with_no_chat_open_it_asks_once_the_new_chat_connects(self):
        # Walk r11a: Give Tab Control from the palette with no chat open
        # started a chat and showed nothing.
        from browser.agents.access.tab_control import TabControlDialog

        window, view = self.window()
        window.agent_sidebar_action.trigger()
        sidebar = window.agent_sidebar
        task = self.task()

        def starting(agent=None, leaving=None):
            # A new chat, still connecting; connected a moment later.
            sidebar.select_task(task)
            QTimer.singleShot(300, lambda: self.service.external_connection(task, True))
            return task

        shown = []
        delegate = sidebar.delegate_tabs
        with (
            patch.object(sidebar, "start_chat", side_effect=starting),
            patch.object(
                sidebar,
                "delegate_tabs",
                side_effect=lambda: shown.append(delegate()) or shown[-1],
            ),
        ):
            self.assertFalse(sidebar.state.get("can_delegate"))
            window._give_tab_control()  # The palette's Give Tab Control…
            self.wait_for(lambda: shown and shown[-1] is not None)
        dialog = shown[-1]
        self.assertIsInstance(dialog, TabControlDialog)
        self.assertEqual(dialog.task_id, task)
        self.assertEqual(dialog.which.itemText(0), "This tab: Live fixture")
        self.assertIsNotNone(dialog.presentation_host())
        dialog.reject()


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


class QtNameTests(WindowTests):
    """Steed's widgets keep Qt's own names: an attribute called window (or
    actions, scroll, result) hid QWidget.window() and the rest, so
    widget.window() failed on Memory, Export settings and 50 others (the
    walk harness threw 65 tracebacks there: round 18)."""

    def test_no_widget_hides_a_qt_method_with_an_attribute(self):
        import ast
        import importlib
        import inspect

        from PyQt6.QtWidgets import QWidget

        from browser.window.browser_window import BrowserWindow

        hidden = []
        for path in repo.python_files():
            module = importlib.import_module(repo.module_name(path))
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                found = (
                    getattr(module, node.name, None)
                    if isinstance(node, ast.ClassDef)
                    else None
                )
                if inspect.isclass(found) and found in BrowserWindow.__mro__:
                    # A part of the window (browser/window/*_part.py): its
                    # attributes are the window's.
                    found = BrowserWindow
                if not (inspect.isclass(found) and issubclass(found, QWidget)):
                    continue
                qt = next(
                    base
                    for base in found.__mro__
                    if base.__module__.startswith("PyQt6")
                )
                for target in ast.walk(node):
                    if (
                        isinstance(target, ast.Attribute)
                        and isinstance(target.ctx, ast.Store)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                        and callable(getattr(qt, target.attr, None))
                    ):
                        hidden.append(f"{path.name}: {node.name}.{target.attr}")
        self.assertEqual(hidden, [])

    def test_window_works_on_steeds_pages_and_dialogs(self):
        from browser.settings.settings_transfer_dialog import ExportSettingsDialog

        for name in ("memory", "config", "style", "passwords", "userscripts"):
            tab = self.window._new_tab(url="steed:" + name, return_tab=True)
            page = tab.workspace_controller
            self.assertIs(page.window(), self.window, name)
            self.assertIs(page.browser, self.window, name)
        export = ExportSettingsDialog(self.window)
        self.addCleanup(export.deleteLater)
        self.assertIs(export.window(), export)
        self.assertIs(export.browser, self.window)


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


class FailingPageTests(WindowTests):
    """A dialog whose page fails, crashes or never comes says what failed,
    in plain words, and closes: with its Close button, Escape or the
    window's close. The browser is never left under a modal dialog that
    nothing closes."""

    def asked(self, box, then):
        """Ask box as a modal question; then(host) once its host is up
        (inside the question's own wait), and the question's result. One
        that nothing closes fails the test after a while, not hangs it."""
        seen = []

        def look():
            host = getattr(box, "_html_host", None)
            if host is None or not host.isVisible():
                QTimer.singleShot(20, look)
                return
            seen.append(host)
            then(host)

        def give_up():
            host = getattr(box, "_html_host", None)
            if host is not None and not host.closed:
                stuck.append(True)
                host.reject()

        stuck = []
        limit = QTimer()
        limit.setSingleShot(True)
        limit.timeout.connect(give_up)
        limit.start(10000)
        QTimer.singleShot(0, look)
        result = box.exec()
        limit.stop()
        self.assertEqual(stuck, [], "nothing closed the dialog")
        self.assertEqual(len(seen), 1)
        return seen[0], result

    def test_a_dialog_whose_page_crashes_says_so_and_closes(self):
        box = self.question()
        box.show()
        host = box._html_host
        self.wait(lambda: host.surface.opened)
        os.kill(host.surface.page.renderProcessPid(), signal.SIGKILL)
        self.wait(lambda: host.surface.failure)
        surface = host.surface
        self.assertEqual(
            surface.notice.text(),
            "“Close a chat?” stopped: its page was stopped, perhaps to free memory.",
        )
        self.assertNotIn("interface", surface.notice.text())
        self.assertIs(surface.stack.currentWidget(), surface.fallback)
        self.assertTrue(surface.retry.isVisible())
        self.assertEqual(surface.retry.text(), "Try again")
        self.assertTrue(surface.close_button.isVisible())
        # The keyboard is on Close (Enter presses it); Escape closes too.
        self.assertIs(host.focusWidget(), surface.close_button)
        self.assertTrue(surface.close_button.isDefault())
        QTest.keyClick(surface.close_button, Qt.Key.Key_Escape)
        self.assertTrue(host.closed)
        self.assertFalse(box.isVisible())
        self.assertIsNone(box.clickedButton())  # Cancel: nothing was chosen.

    def test_a_modal_dialog_whose_page_fails_closes_with_its_button(self):
        def fail(host):
            host.surface.page.loadFinished.emit(False)
            texts.append(host.surface.notice.text())
            host.surface.close_button.click()

        texts = []
        host, result = self.asked(self.question(), fail)
        self.assertEqual(
            texts, ["“Close a chat?” couldn't open: its page didn't load."]
        )
        self.assertEqual(result, QDialog.DialogCode.Rejected)
        self.assertTrue(host.closed)
        self.assertIsNone(QApplication.activeModalWidget())

    def test_a_modal_dialog_whose_page_never_comes_closes_with_escape(self):
        # The round 11 freeze: "Loading…" for good. Close shows after a
        # moment; Escape closes it at any time, and so does Alt+F4.
        def stuck(host):
            surface = host.surface
            self.assertEqual(surface.notice.text(), "Loading…")
            self.assertFalse(surface.close_button.isVisible())

            def later():
                shown.append(surface.close_button.isVisible())
                QTest.keyClick(host.focusWidget() or host, Qt.Key.Key_Escape)

            QTimer.singleShot(400, later)

        shown = []
        with (
            patch.object(_LocalPage, "setHtml", lambda *_: None),
            patch.object(html_surface, "SLOW_MS", 200),
        ):
            host, result = self.asked(self.question(), stuck)
        self.assertEqual(shown, [True])
        self.assertEqual(result, QDialog.DialogCode.Rejected)
        self.assertIsNone(QApplication.activeModalWidget())
        with patch.object(_LocalPage, "setHtml", lambda *_: None):
            host, result = self.asked(
                self.question(),
                lambda host: QTest.keyClick(
                    host, Qt.Key.Key_F4, Qt.KeyboardModifier.AltModifier
                ),
            )
        self.assertTrue(host.closed)
        self.assertIsNone(QApplication.activeModalWidget())


if __name__ == "__main__":
    unittest.main()
