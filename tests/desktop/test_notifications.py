"""Notifications where and as often as you chose: on the desktop, only in
Steed or none; every time, gathered into one, or only when needed."""

import unittest
from unittest.mock import patch

from page_tools.writing_help_support import WritingHelpFixture
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtTest import QTest
from qt_test_support import application

from browser.desktop.desktop_notify import DesktopNotifier
from browser.desktop.notifications import (
    GAPS,
    Notifications,
    notifications_for,
    settings,
)


class Config(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class Registry(QObject):
    def __init__(self, **settings):
        super().__init__()
        self.config = Config(settings)
        self.last_active_owner = None


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class PolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.sent = []

        def notify(notifier, summary, body="", on_click=None, replaces=0):
            self.sent.append((summary, body, on_click))
            return len(self.sent)

        delivered = patch.object(DesktopNotifier, "notify", notify)
        delivered.start()
        self.addCleanup(delivered.stop)
        self.clock = Clock()

    def notifications(self, **settings):
        registry = Registry(**settings)
        self.addCleanup(registry.deleteLater)
        return Notifications(registry, clock=self.clock)

    def test_every_time_on_the_desktop_by_default(self):
        self.assertEqual(settings(Config()), ("desktop", "every"))
        self.assertEqual(
            settings(Config(notifications_where="x")), ("desktop", "every")
        )
        notes = self.notifications()
        notes.notify("One")
        notes.notify("Two", "body", kind="needs_me")
        self.assertEqual([s[0] for s in self.sent], ["One", "Two"])

    def test_none(self):
        notes = self.notifications(notifications_where="off")
        self.assertEqual(notes.notify("One", kind="needs_me"), 0)
        self.assertEqual(self.sent, [])

    def test_only_when_something_needs_you(self):
        notes = self.notifications(notifications_often="needs_me")
        notes.notify("Watch fired")
        notes.notify("Approve this?", kind="needs_me")
        self.assertEqual([s[0] for s in self.sent], ["Approve this?"])

    def test_at_most_one_in_15_minutes_with_the_rest_gathered(self):
        notes = self.notifications(notifications_often="15min")
        notes.notify("Kettle", "$45")
        notes.notify("News", "a headline")
        notes.notify("Approve this?", kind="needs_me")  # Never held back.
        notes.notify("Routine ran")
        self.assertEqual([s[0] for s in self.sent], ["Kettle", "Approve this?"])
        self.assertTrue(notes.timer.isActive())
        self.assertGreater(notes.timer.interval(), 14 * 60 * 1000)
        self.clock.now += GAPS["15min"]
        notes.flush()  # What the timer does.
        self.assertEqual(self.sent[-1][0], "2 updates from Steed")
        self.assertEqual(self.sent[-1][1], "News; Routine ran")
        # A quiet spell later, one comes through at once again.
        self.clock.now += GAPS["15min"] + 1
        notes.notify("Later")
        self.assertEqual(self.sent[-1][0], "Later")

    def test_one_held_comes_as_itself(self):
        notes = self.notifications(notifications_often="hourly")
        notes.notify("First")
        clicked = []
        notes.notify("Second", "body", on_click=lambda: clicked.append(1))
        notes.flush()
        self.assertEqual(self.sent[-1][:2], ("Second", "body"))
        self.sent[-1][2]()
        self.assertEqual(clicked, [1])

    def test_markdown_from_an_agent_shows_as_plain_text(self):
        notes = self.notifications()
        notes.notify(
            "**Watch:** kettle",
            "## Summary\n- **Horse:** fast, see [the page](https://example.org/h)\n"
            "> quoted `code` and *emphasis*\n| A | B |\n| --- | --- |\n| 1 | 2 |",
        )
        self.assertEqual(
            self.sent[-1][:2],
            (
                "Watch: kettle",
                "Summary\n• Horse: fast, see the page\nquoted code and emphasis\n"
                "A · B\n1 · 2",
            ),
        )
        # Plain words stay as they are: file_names, 2 * 3, prices.
        notes.notify("Done", "Saved my_file_name.txt; 2 * 3 = 6 for $4.50.")
        self.assertEqual(
            self.sent[-1][1], "Saved my_file_name.txt; 2 * 3 = 6 for $4.50."
        )

    def test_turned_off_while_held(self):
        notes = self.notifications(notifications_often="15min")
        notes.notify("First")
        notes.notify("Second")
        notes.config["notifications_where"] = "off"
        notes.flush()
        self.assertEqual([s[0] for s in self.sent], ["First"])


class InSteedTests(unittest.TestCase):
    setUpClass = classmethod(WritingHelpFixture.setUpClass.__func__)
    setUp = WritingHelpFixture.setUp
    tearDown = WritingHelpFixture.tearDown
    wait = WritingHelpFixture.wait

    def test_only_inside_steed_shows_a_note_in_the_window(self):
        registry = self.window.profile_manager.registry
        self.window.config.set("notifications_where", "steed")
        clicked = []
        with patch.object(DesktopNotifier, "notify") as desktop:
            notes = notifications_for(registry)
            self.assertIs(notifications_for(registry), notes)
            notes.notify("Kettle", "$45", on_click=lambda: clicked.append(1))
        desktop.assert_not_called()
        toasts = self.window._toasts
        self.assertEqual(len(toasts), 1)
        toast = toasts[0]
        self.assertTrue(toast.isVisible())
        self.assertEqual(toast.title.text(), "Kettle")
        self.assertEqual(toast.body.text(), "$45")
        QTest.mouseClick(toast, Qt.MouseButton.LeftButton)
        self.assertEqual(clicked, [1])
        self.assertEqual(self.window._toasts, [])
        for n in range(5):
            notes.notify(f"Note {n}")
        self.assertEqual(
            [t.title.text() for t in self.window._toasts],
            ["Note 2", "Note 3", "Note 4"],
        )
        newest = self.window._toasts[-1]
        self.assertLess(newest.y(), self.window._toasts[0].y())  # Newest on top.

    def test_a_note_leaves_your_keyboard_and_window_where_they_were(self):
        # Round 22: a note's text was shown before it had a parent, a window
        # of its own for a moment, which took the keyboard from what you
        # were typing.
        from PyQt6.QtGui import QGuiApplication
        from PyQt6.QtWidgets import QApplication

        registry = self.window.profile_manager.registry
        self.window.config.set("notifications_where", "steed")
        self.window.activateWindow()
        field = self.window.address_bar.address_input
        field.setFocus()
        self.wait(lambda: QApplication.focusWidget() is field)
        changes = []
        QGuiApplication.instance().focusWindowChanged.connect(changes.append)
        self.addCleanup(
            lambda: QGuiApplication.instance().focusWindowChanged.disconnect(
                changes.append
            )
        )
        notifications_for(registry).notify("Claude Code needs you", "Type the code.")
        for _ in range(10):
            QApplication.processEvents()
        self.assertEqual(changes, [])
        self.assertIs(QApplication.activeWindow(), self.window)
        self.assertIs(QApplication.focusWidget(), field)

    def test_a_note_sits_beside_a_panel_docked_on_the_right_never_over_it(self):
        from PyQt6.QtWidgets import QDockWidget, QWidget

        registry = self.window.profile_manager.registry
        self.window.config.set("notifications_where", "steed")
        self.window.resize(1200, 800)
        self.wait(lambda: self.window.width() == 1200)
        notifications_for(registry).notify("Claude Code replied", "Done.")
        (toast,) = self.window._toasts
        self.assertGreater(toast.geometry().right(), 1100)  # The corner, at first.
        # The agent sidebar docks on the right: the note moves beside it.
        panel = QDockWidget("Agents", self.window)
        panel.setWidget(QWidget())
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, panel)
        self.window.resizeDocks([panel], [320], Qt.Orientation.Horizontal)
        self.wait(lambda: panel.isVisible() and panel.width() >= 300)
        self.wait(lambda: toast.geometry().right() < panel.geometry().left())
        self.assertGreaterEqual(toast.x(), 0)

    def test_notes_wait_until_you_are_back_then_go_unless_they_need_you(self):
        from PyQt6 import sip

        from browser.desktop.notifications import TOAST_SECONDS, Toast

        toast = Toast(self.window, "Claude Code replied", "", None)
        self.addCleanup(lambda: sip.isdeleted(toast) or toast.deleteLater())
        state = "PyQt6.QtGui.QGuiApplication.applicationState"
        away = Qt.ApplicationState.ApplicationInactive
        with patch(state, return_value=away):  # You are in another app.
            for _ in range(20):
                toast._tick()
        self.assertEqual(toast.left, TOAST_SECONDS)
        with patch.object(toast, "underMouse", return_value=True):  # Reading it.
            toast._tick()
        self.assertEqual(toast.left, TOAST_SECONDS)
        # Back in Steed, even with another of its windows (a dialog) in front.
        back = Qt.ApplicationState.ApplicationActive
        with (
            patch(state, return_value=back),
            patch.object(self.window, "isActiveWindow", return_value=False),
        ):
            for _ in range(TOAST_SECONDS):
                toast._tick()
        self.assertFalse(toast.isVisible())
        # One that needs you stays until you see to it.
        registry = self.window.profile_manager.registry
        self.window.config.set("notifications_where", "steed")
        notifications_for(registry).notify(
            "Claude Code needs you", "Allow it to read the page?", kind="needs_me"
        )
        (waiting,) = self.window._toasts
        with patch(state, return_value=back):
            for _ in range(TOAST_SECONDS * 3):
                waiting._tick()
        self.assertTrue(waiting.isVisible())

    def test_settings_are_checked(self):
        from browser.settings.settings_dialog import DEFAULTS, SettingsDialog

        for key in ("notifications_where", "notifications_often"):
            with self.assertRaises(ValueError):
                SettingsDialog._validate_values({**DEFAULTS, key: "sometimes"})
        SettingsDialog._validate_values(
            {**DEFAULTS, "notifications_where": "steed", "notifications_often": "15min"}
        )


if __name__ == "__main__":
    unittest.main()
