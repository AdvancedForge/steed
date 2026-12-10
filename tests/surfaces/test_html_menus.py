"""Real HTML menus/editors keep native controller behavior and stable targets."""

import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QDialog,
    QLineEdit,
    QMenuBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from settings import test_html_settings as fixtures

from browser.downloads.download_dialog import choose_download_destination
from browser.privacy.adblock_dialog import AdBlockDialog
from browser.window.browser_window import BrowserWindow


def selector(attribute, value):
    return json.dumps(f'[{attribute}="{value}"]')


class HtmlMenuTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.HtmlSettingsTests.tearDownClass.__func__)
    setUp = fixtures.HtmlSettingsTests.setUp
    tearDown = fixtures.HtmlSettingsTests.tearDown
    wait_for = fixtures.HtmlSettingsTests.wait_for
    value = fixtures.HtmlSettingsTests.value

    def window(self):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        return window

    def ready(self, host):
        self.wait_for(lambda: host.surface.ready)
        self.wait_for(lambda: self.value(host, "!!state"))
        self.wait_for(lambda: host.surface.stack.currentWidget() is host.surface.view)

    def present(self, source, window):
        host = window._present_dialog(source, modal=False, force_html=True)
        self.ready(host)
        return host

    def control(self, host, widget):
        return next(key for key, obj in host.objects.items() if obj is widget)

    def click(self, host, widget):
        key = self.control(host, widget)
        self.value(
            host,
            f"document.querySelector({json.dumps('[data-control=' + chr(34) + key + chr(34) + ']')}).click(); true",
        )

    def test_a_check_box_is_a_switch_whatever_its_words_end_with(self):
        # Export settings drew "Site permissions: … per-site zoom, JavaScript…"
        # as a plain button, its on/off state unseen, as its words end with
        # "…" (power, round 18). A check box is a switch whatever its words
        # end with; a checkable button that opens something stays a button.
        from browser.settings.settings_transfer_dialog import ExportSettingsDialog

        window = self.window()
        source = ExportSettingsDialog(window)
        opens = QPushButton("Set up app access…")
        opens.setCheckable(True)
        source.layout().addWidget(opens)
        source.boxes["site_permissions"].setChecked(False)
        self.assertTrue(source.boxes["site_permissions"].text().endswith("…"))
        host = self.present(source, window)

        def drawn(widget):
            found = selector("data-control", self.control(host, widget))
            return self.value(
                host,
                f"(b => [b.classList.contains('toggle'),"
                f" b.getAttribute('aria-pressed')])(document.querySelector({found}))",
            )

        for group, box in source.boxes.items():
            self.assertEqual(
                drawn(box), [True, "true" if box.isChecked() else "false"], group
            )
        self.assertEqual(drawn(opens), [False, None])
        # Ticked from the page, it says so.
        self.click(host, source.boxes["site_permissions"])
        self.wait_for(lambda: source.boxes["site_permissions"].isChecked())
        self.wait_for(lambda: drawn(source.boxes["site_permissions"]) == [True, "true"])

    def test_a_dialogs_choices_stay_steeds_when_it_draws_again(self):
        # Drawn again (its size fitted, a change), a dialog reset its
        # selects' classes and dropped the choice control beside each, so
        # the desktop's own list showed, 4 px taller: the Watch button moved
        # under the pointer a moment after the dialog opened (round 18).
        from PyQt6.QtWidgets import QComboBox, QLabel

        window = self.window()
        source = QDialog(window)
        source.setWindowTitle("Choices")
        layout = QVBoxLayout(source)
        few = QComboBox()
        few.addItems(["One", "Two", "Three"])
        many = QComboBox()
        many.addItems([f"Choice number {n}" for n in range(8)])
        note = QLabel("Before")
        for widget in (few, many, note):
            layout.addWidget(widget)
        host = self.present(source, window)

        def drawn(widget):
            found = selector("data-control", self.control(host, widget))
            return self.value(
                host,
                "(s => [s.classList.contains('steed-enhanced'),"
                " s.nextElementSibling === window.steedControls.controlOf(s),"
                " s.nextElementSibling?.className])"
                f"(document.querySelector({found}))",
            )

        self.wait_for(lambda: drawn(few)[0] and drawn(many)[0])
        before = [drawn(few), drawn(many)]
        self.assertEqual(
            [kind for _, _, kind in before], ["steed-segmented", "steed-select"]
        )
        note.setText("After")
        host.publish(force=True)
        self.wait_for(lambda: "After" in self.value(host, "document.body.innerText"))
        self.assertEqual([drawn(few), drawn(many)], before)

    def test_a_small_dialog_grows_to_hold_what_it_holds(self):
        # Tab group and New container open at a set size (420 by 300 and
        # 340) a few pixels shorter than what they hold, and showed a scroll
        # bar for those pixels (round 18's walk): a dialog grows to its
        # content where the screen has room, as it shrinks to it.
        from browser.profiles.containers_dialog import ContainerBox
        from browser.tabs.group_dialog import GroupNameDialog

        window = self.window()
        tab_group = GroupNameDialog(window, ["blue", "red"])
        tab_group.popup_size = (420, 300)
        container = ContainerBox(window, "", "", "New container")
        container.popup_size = (420, 340)
        fits = (
            "document.scrollingElement.scrollHeight <= innerHeight"
            " && !!window.steedFitted"
        )
        for source in (tab_group, container):
            with self.subTest(source.windowTitle()):
                host = self.present(source, window)
                self.wait_for(lambda host=host: self.value(host, fits))
                host.reject()

    def test_a_click_on_the_dimmed_window_leaves_the_keyboard_in_the_dialog(self):
        # Tab group: a click on the dimmed window behind it made that window
        # active, so the name typed went nowhere and Enter pressed nothing
        # until the field was clicked again (round 18's walk). The keyboard
        # comes back to the dialog, its field as it was.
        import traceback

        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication

        window = self.window()
        tab = window.tabs[window.current_tab_index]
        seen = {}

        def open_host():
            return next((h for h in window._html_dialogs if not h.closed), None)

        def step():
            host = open_host()
            if host is None or not host.surface.ready:
                QTimer.singleShot(50, step)
                return
            try:
                field = "document.activeElement.tagName"
                self.wait_for(lambda: self.value(host, field) == "INPUT")
                window.activateWindow()  # The click on the window behind.
                self.wait_for(lambda: QApplication.activeWindow() is host)
                QTest.keyClicks(QApplication.focusWidget(), "Trip")
                self.wait_for(lambda: host.source.name.text() == "Trip")
                QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
            except Exception:  # Seen below; the dialog must close.
                seen["error"] = traceback.format_exc()
                host.reject()

        QTimer.singleShot(0, step)
        answer = window._ask_group(tab, None)
        self.assertNotIn("error", seen, seen.get("error"))
        self.assertEqual(answer, ("Trip", ""))

    def test_a_modal_dialog_dims_the_window_behind_it(self):
        # The New Skill dialog had no scrim (design review): a modal dialog
        # dims and blurs the window behind it (40% black) and casts its
        # shadow there; one that isn't modal (a bubble) dims nothing.
        from PyQt6.QtGui import QColor

        from browser.surfaces.html_dialog import Scrim

        window = self.window()
        before = window.grab().toImage()
        source = QDialog(window)
        source.setWindowTitle("New skill")
        QVBoxLayout(source).addWidget(QLineEdit())
        source.setWindowModality(Qt.WindowModality.ApplicationModal)
        host = self.present(source, window)
        scrims = [s for s in window.findChildren(Scrim) if s.isVisible()]
        self.assertEqual(len(scrims), 1)
        scrim = scrims[0]
        self.assertEqual(scrim.geometry(), window.rect())
        shown = scrim.grab().toImage()
        point = QPoint(window.width() // 2, window.height() - 12)
        was = QColor(before.pixel(point)).valueF()
        now = QColor(shown.pixel(point)).valueF()
        self.assertAlmostEqual(now, was * 0.6, delta=0.08)
        host.reject()
        self.wait_for(
            lambda: not any(s.isVisible() for s in window.findChildren(Scrim))
        )
        # One that stays beside the page (an agent's question) dims nothing.
        bubble = QDialog(window)
        bubble.setWindowTitle("Saved")
        bubble.beside_page = True
        QVBoxLayout(bubble).addWidget(QPushButton("Done"))
        other = self.present(bubble, window)
        self.assertFalse(any(s.isVisible() for s in window.findChildren(Scrim)))
        self.assertFalse(other.isModal())
        other.reject()

    def test_every_dialog_of_its_own_has_the_same_backdrop(self):
        # Sessions, Export settings and Watch with agent, shown without
        # waiting for their answer, sat over a live page with no backdrop or
        # shadow, blending into it, while Tab group and New container dimmed
        # and blurred it (round 18's walk): each holds the window behind it
        # the same way, dimmed once however many are open.
        from browser.surfaces.html_dialog import Scrim

        window = self.window()

        def dimming():
            return [s for s in window.findChildren(Scrim) if s.isVisible() and s.dims]

        for name, opened in (
            ("Sessions", lambda: window.open_sessions()),
            ("Export settings", lambda: window.export_settings()),
        ):
            with self.subTest(name):
                host = opened()
                self.ready(host)
                self.assertTrue(host.isModal())
                self.assertEqual(len(dimming()), 1)
                self.assertEqual(dimming()[0].geometry(), window.rect())
                # A second one opened over it casts its shadow, no more dim.
                source = QDialog(window)
                source.setWindowTitle("Second")
                QVBoxLayout(source).addWidget(QLineEdit())
                second = window._present_dialog(source, modal=False)
                self.ready(second)
                self.assertEqual(len(dimming()), 1)
                host.reject()
                # Still dimmed while the second is open.
                self.wait_for(lambda host=host: len(dimming()) == 1 and host.closed)
                second.reject()
                self.wait_for(lambda: not dimming())

    def test_a_dialog_is_named_from_its_first_frame(self):
        # On a busy engine the page draws seconds before it can show what the
        # dialog holds: meanwhile it has the dialog's own name and says it is
        # loading, never an empty "Settings".
        from browser.surfaces.html_surface import HtmlSurface

        window = self.window()
        source = QDialog(window)
        source.setWindowTitle("Summarise <Tabs> with Agent")
        QVBoxLayout(source).addWidget(QPushButton("Summarise"))
        with patch.object(HtmlSurface, "_ready"):  # It never gets that far.
            host = window._present_dialog(source, modal=False, force_html=True)
            loaded = []
            host.surface.page.loadFinished.connect(loaded.append)
            self.wait_for(lambda: loaded)
            self.assertEqual(
                self.value(host, "document.getElementById('title').textContent"),
                "Summarise <Tabs> with Agent",
            )
            self.assertEqual(
                self.value(host, "document.getElementById('controls').innerText"),
                "Loading…",
            )
            host.reject()

    def test_the_ad_blocking_page_says_one_line_each_with_the_rest_a_click_away(self):
        # Too much text (all three reviewers, round 8): the page showed four
        # paragraphs and every field. What it can't block stays in one line;
        # the rest, and your own lists and rules, are a click away (open when
        # you have some).
        from browser.privacy.ad_blocker import LIMITS
        from browser.privacy.adblock_dialog import SHORT_LIMITS

        window = self.window()
        service = window.adblock
        page = AdBlockDialog(service, window)  # Goes with its window.
        self.assertIn("YouTube's video ads", SHORT_LIMITS)
        self.assertLess(len(SHORT_LIMITS), len(LIMITS) // 3)
        self.assertTrue(page.limits.isHidden())
        self.assertTrue(page.own.isHidden())
        self.assertFalse(page.exceptions.isHidden())
        if not service.count:
            self.assertEqual(
                service.summary(), "Nothing blocked yet since Steed started."
            )
        page.limits_button.click()
        self.assertFalse(page.limits.isHidden())
        self.assertEqual(page.limits.text(), LIMITS)
        page.own_button.click()
        self.assertFalse(page.own.isHidden())
        # With rules of your own, they show from the start.
        service.config.set("adblock_rules", ["||ads.example^"])
        self.assertFalse(AdBlockDialog(service, window).own.isHidden())

    def test_the_ad_blocking_page_is_in_sections_and_saves_as_you_change_it(self):
        # One run of switches, fields and buttons, Save beside Download,
        # looked unfinished next to Steed's other pages (everyday, round 9).
        from PyQt6.QtWidgets import QDialogButtonBox, QGroupBox

        window = self.window()
        page = AdBlockDialog(window.adblock, window)
        self.assertEqual(
            [box.title() for box in page.findChildren(QGroupBox)],
            [
                "Blocking",
                "Sites to leave alone",
                "Annoyances",
                "What it can't block",
                "Your own lists and rules",
            ],
        )
        # No Save at the foot: its changes save as you make them, as the rest
        # of Settings does (design reviews, 2026-12-02).
        self.assertIsNone(page.findChild(QDialogButtonBox))
        host = self.present(page, window)
        cards = self.value(
            host,
            "[...document.querySelectorAll('.form-group > h2')]"
            ".map(h => h.textContent).filter(Boolean)",
        )
        self.assertEqual(cards[:2], ["Blocking", "Sites to leave alone"])
        self.assertFalse(
            self.value(host, "!!document.querySelector('[data-footer=true] button')")
        )

    def test_adblock_editor_roundtrip_keeps_controller_validation_and_save(self):
        window = self.window()
        source = AdBlockDialog(window.adblock, window)
        host = self.present(source, window)
        self.assertFalse(QDialog.isVisible(source))
        self.assertTrue(host.surface.profile.isOffTheRecord())
        # The page says what it can't block, not only what it can.
        self.assertIn(
            "YouTube's video ads", self.value(host, "document.body.innerText")
        )
        key = self.control(host, source.exceptions)
        self.value(
            host,
            f'const input = document.querySelector({selector("data-control", key)}); input.value="Example.test, other.test"; input.dispatchEvent(new Event("input")); true',
        )
        self.wait_for(lambda: source.exceptions.text() == "Example.test, other.test")
        # Saved once typing rests, with no Save to press; the page stays.
        self.wait_for(
            lambda: (
                window.config.get("adblock_exceptions")
                == ["example.test", "other.test"]
            )
        )
        self.assertFalse(host.closed)

    def test_a_dialog_is_as_tall_as_what_it_holds(self):
        # Summarise Tabs with Agent was fitted to its controls plus a guess:
        # the page under it was taller, so it scrolled inside itself and its
        # Summarise and Cancel buttons showed only after scrolling.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QListWidgetItem

        from browser.tabs.compare_tabs import CompareDialog

        window = self.window()
        window.resize(1280, 800)
        source = CompareDialog(window, summarise=True)
        for title in ("Horse - Wikipedia", "A Light in the Attic", "Pizza form"):
            item = QListWidgetItem(title)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            source.list.addItem(item)
        host = self.present(source, window)
        self.wait_for(lambda: self.value(host, "window.steedFitted || 0") > 0)
        self.wait_for(lambda: host.height() == self.value(host, "window.steedFitted"))
        self.assertLessEqual(
            self.value(host, "document.documentElement.scrollHeight"),
            self.value(host, "innerHeight"),
        )
        go = self.control(host, source.go)
        self.assertLessEqual(
            self.value(
                host,
                f"document.querySelector({selector('data-control', go)})"
                ".getBoundingClientRect().bottom",
            ),
            self.value(host, "innerHeight"),
        )

    def test_a_question_is_as_short_as_what_it_says(self):
        # Forget private profile's question stood 220 px tall over two lines
        # and its buttons, an empty band under them (the walk after round 21).
        from browser.surfaces.prompts import MessageBox

        window = self.window()
        window.resize(1280, 800)
        source = MessageBox(window)
        source.setWindowTitle("Forget private profile")
        source.setText(
            "Close the private profile's window and forget its sign-ins,"
            " history and site data now?"
        )
        source.setStandardButtons(
            MessageBox.StandardButton.Ok | MessageBox.StandardButton.Cancel
        )
        source.button(MessageBox.StandardButton.Ok).setText("Forget")
        host = self.present(source, window)
        self.wait_for(lambda: self.value(host, "window.steedFitted || 0") > 0)
        self.wait_for(lambda: host.height() == self.value(host, "window.steedFitted"))
        self.assertLess(host.height(), 220)
        host.reject()

    def test_a_dialog_without_a_trigger_opens_over_the_window(self):
        # Opened by a shortcut or a page's button, a dialog went to the
        # window's top-left corner.
        from browser.surfaces.prompts import InputDialog

        window = self.window()
        window.resize(700, 500)
        source = InputDialog(window)
        source.setWindowTitle("Save all tabs")
        source.setLabelText("Name the saved group:")
        source.popup_size = (400, 240)
        host = window._present_dialog(source, modal=False, force_html=True)
        centre = window.mapToGlobal(window.rect().center())
        self.assertLessEqual(abs(host.geometry().center().x() - centre.x()), 2)
        self.assertGreaterEqual(host.y(), window.mapToGlobal(QPoint(0, 64)).y())

    def test_a_dialog_without_a_trigger_keeps_off_a_docked_sidebar(self):
        # Centred on the whole window, it ran over the agent sidebar.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDockWidget, QWidget

        from browser.surfaces.prompts import InputDialog

        window = self.window()
        window.resize(1000, 600)
        dock = QDockWidget("Panel", window)
        dock.setWidget(QWidget())
        dock.setMinimumWidth(320)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.show()
        try:
            self.wait_for(lambda: window.page_area().width() < 700)
            source = InputDialog(window)
            source.setWindowTitle("Save all tabs")
            source.setLabelText("Name the saved group:")
            source.popup_size = (400, 240)
            host = window._present_dialog(source, modal=False, force_html=True)
            area = window.page_area()
            right = area.mapToGlobal(QPoint(area.width(), 0)).x()
            placed = host.geometry()
            host.close()
            self.assertLessEqual(placed.right(), right)
            centre = area.mapToGlobal(area.rect().center())
            self.assertLessEqual(abs(placed.center().x() - centre.x()), 2)
        finally:
            window.removeDockWidget(dock)
            dock.deleteLater()

    def test_a_dialog_wider_than_the_page_beside_a_sidebar_is_made_to_fit(self):
        # Find a page you saw and Edit watch (780 wide) ran over the agent
        # sidebar and cut its text ("he excerpt…"): they fit the page now.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDockWidget, QWidget

        from browser.surfaces.prompts import InputDialog

        window = self.window()
        window.resize(1000, 700)
        dock = QDockWidget("Panel", window)
        dock.setWidget(QWidget())
        dock.setMinimumWidth(420)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.show()
        try:
            self.wait_for(lambda: window.page_area().width() < 600)
            source = InputDialog(window)
            source.setWindowTitle("Find a page you saw")
            source.setLabelText("Describe it:")
            source.popup_size = (780, 640)
            host = window._present_dialog(source, modal=False, force_html=True)
            area = window.page_area()
            left = area.mapToGlobal(QPoint(0, 0)).x()
            right = area.mapToGlobal(QPoint(area.width(), 0)).x()
            placed = host.geometry()
            host.close()
            self.assertGreaterEqual(placed.left(), left)
            self.assertLessEqual(placed.right(), right)
            self.assertGreaterEqual(placed.width(), 360)  # Still readable.
        finally:
            window.removeDockWidget(dock)
            dock.deleteLater()

    def test_a_dialog_keeps_its_own_height_beside_a_sidebar(self):
        # Only its width is fitted to the page: made as short as the page
        # area, a dialog's buttons and fields scrolled out of view.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDockWidget, QWidget

        from browser.surfaces.prompts import InputDialog

        window = self.window()
        window.setGeometry(0, 0, 780, 560)
        dock = QDockWidget("Panel", window)
        dock.setWidget(QWidget())
        dock.setMinimumWidth(300)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.show()
        try:
            self.wait_for(lambda: window.page_area().width() < 500)
            self.assertLess(window.page_area().height(), 500)
            source = InputDialog(window)
            source.setWindowTitle("Edit watch")
            source.setLabelText("Watch:")
            source.popup_size = (400, 520)
            host = window._present_dialog(source, modal=False, force_html=True)
            height = host.height()
            host.close()
            self.assertEqual(height, 520)
        finally:
            window.removeDockWidget(dock)
            dock.deleteLater()

    def test_a_dialogs_buttons_are_a_bar_along_its_bottom_edge(self):
        # A floating Save bar covered what scrolled under it and let it show
        # in the gap below; as in Chrome, the bar runs along the bottom edge.
        import time

        from browser.history.history_find import FindInHistoryDialog

        window = self.window()
        window.setGeometry(0, 0, 780, 560)
        dialog = FindInHistoryDialog(window, ["fake"])
        dialog.pages = [
            (f"Page {n}", f"https://site{n}.example/", time.time()) for n in range(8)
        ]
        host = self.present(dialog, window)
        dialog.show_rows(dialog.pages)
        host.publish()
        footer = "document.querySelector('[data-footer=true]').getBoundingClientRect()"
        self.wait_for(
            lambda: self.value(
                host, "document.documentElement.scrollHeight > innerHeight + 40"
            )
        )
        # Partway down (once the dialog has its height): the bar sits on the
        # bottom edge, nothing showing below it, and runs from side to side.
        flush = (
            f"(() => {{ scrollTo(0, 60); const r = {footer};"
            " return Math.abs(r.bottom - innerHeight) <= 1 && r.left <= 1"
            " && r.right >= document.documentElement.clientWidth - 1; })()"
        )
        self.wait_for(lambda: self.value(host, flush))
        host.reject()

    def test_ctrl_d_opens_a_small_bubble_under_the_star(self):
        # As Chrome's: a bubble under the star, not a big dialog over the
        # page and the agent sidebar.
        from browser.bookmarks.bookmarks_dialog import BookmarkDialog

        window = self.window()
        # Inside the test screen (800 by 600), which bounds every popup.
        window.setGeometry(0, 0, 780, 560)
        self.wait_for(lambda: window.address_bar.address_input.isVisible())
        opened = []
        with patch.object(BookmarkDialog, "exec", lambda dialog: opened.append(dialog)):
            window._bookmark_current()
        (source,) = opened
        host = self.present(source, window)
        field = window.address_bar.address_input
        corner = field.mapToGlobal(QPoint(field.width(), field.height()))
        placed = host.geometry()
        # Its three fields show above Save and Cancel (the folder field was
        # under them, in a bubble too short).
        self.wait_for(
            lambda: self.value(
                host,
                "(() => { const fields = [...document.querySelectorAll("
                "'input, select')].filter(e => e.offsetParent);"
                " const footer = document.querySelector('[data-footer=true]');"
                " if (fields.length < 3 || !footer) return false;"
                " return fields[fields.length - 1].getBoundingClientRect().bottom"
                " <= footer.getBoundingClientRect().top; })()",
            )
        )
        host.reject()
        self.assertTrue(host.compact)
        self.assertLessEqual(placed.width(), 440)
        self.assertLessEqual(abs(placed.right() + 1 - corner.x()), 2)
        self.assertGreaterEqual(placed.top(), corner.y())
        self.assertLess(placed.top(), corner.y() + 20)

    def test_closing_a_prompt_gives_the_window_back_the_keyboard(self):
        # Naming a tab group, then Ctrl+Shift+O: nothing, until a click.
        # With no window active after the prompt closed, the keyboard went to
        # a tab's hover preview (it could be made active).
        from PyQt6.QtWidgets import QApplication

        from browser.surfaces.prompts import InputDialog
        from browser.tabs.tab_preview import TabPreview

        window = self.window()
        window.activateWindow()
        field = window.address_bar.address_input
        field.setFocus()
        self.wait_for(lambda: QApplication.focusWidget() is field)
        source = InputDialog(window)
        source.setWindowTitle("Tab group")
        source.setLabelText("Group name:")
        host = self.present(source, window)
        host.activateWindow()
        self.wait_for(lambda: QApplication.activeWindow() is host)
        host.reject()
        self.wait_for(lambda: host.closed)
        self.wait_for(lambda: QApplication.activeWindow() is window)
        self.assertIs(QApplication.focusWidget(), field)
        from PyQt6.QtCore import Qt

        preview = TabPreview(window)
        self.assertTrue(preview.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        preview.deleteLater()

    def test_a_dialog_that_hands_the_keyboard_on_leaves_it_there(self):
        # Round 18 (ai): Compare tabs put "Compare these tabs:" in the chat's
        # message box and gave it the keyboard; the dialog, closing, gave it
        # back to ☰, so typing was lost and Enter opened the menu again.
        from types import SimpleNamespace

        from PyQt6.QtWidgets import QApplication

        from browser.tabs.compare_tabs import CompareDialog

        window = self.window()
        window.activateWindow()
        field = window.address_bar.address_input
        field.setFocus()
        self.wait_for(lambda: QApplication.focusWidget() is field)
        box = QLineEdit(window)  # Stands in for the chat's message box.
        box.show()
        source = CompareDialog(window)
        host = self.present(source, window)
        host.activateWindow()
        self.wait_for(lambda: QApplication.activeWindow() is host)

        def message(text, **_):
            box.setFocus()
            return "task"

        tabs = [SimpleNamespace(), SimpleNamespace()]
        with (
            patch.object(source, "chosen", return_value=tabs),
            patch.object(window, "agent_message", side_effect=message),
            patch.object(window, "agent_sidebar", None),
        ):
            source.compare()
        self.wait_for(lambda: host.closed)
        self.wait_for(lambda: QApplication.activeWindow() is window)
        self.assertIs(QApplication.focusWidget(), box)

    def test_a_dialog_has_its_words_in_its_first_frame(self):
        # Round 18 (ai): "Let Claude Code use this tab?" first showed as an
        # empty white box with only its × for about two seconds: the title
        # and body rose in (opacity 0 at first) while the × didn't, and the
        # page was slow to draw on a busy machine.
        from browser.surfaces.prompts import InputDialog

        window = self.window()
        source = InputDialog(window)
        source.setWindowTitle("Let the agent use this tab?")
        source.setLabelText("Name:")
        host = self.present(source, window)
        animated = (
            "(() => { document.documentElement.dataset.effects = 'full';"
            " return [...document.querySelectorAll("
            "'.dialog-main > main, .dialog-header > div, #controls > .form-group')]"
            ".map(e => getComputedStyle(e).animationName)"
            ".filter(name => name !== 'none'); })()"
        )
        self.assertEqual(self.value(host, animated), [])
        # Steed's pages in tabs keep their entrance.
        self.assertIn(
            "page-in",
            self.value(
                host,
                "document.body.classList.add('workspace-page'),"
                " getComputedStyle(document.querySelector('main')).animationName",
            ),
        )
        host.reject()

    def test_a_name_prompt_has_the_keyboard_and_enter_confirms_it(self):
        from PyQt6.QtWidgets import QApplication

        from browser.surfaces.prompts import InputDialog

        window = self.window()
        source = InputDialog(window)
        source.setWindowTitle("Tab group")
        source.setLabelText("Group name:")
        source.setTextValue("Reading")
        source.setVisible(False)
        source.ensurePolished()
        source.sizeHint()
        host = self.present(source, window)
        # What you type goes straight into the name, replacing what was there.
        self.wait_for(
            lambda: self.value(host, "document.activeElement.tagName") == "INPUT"
        )
        self.assertEqual(
            self.value(
                host,
                "[document.activeElement.selectionStart,"
                " document.activeElement.selectionEnd]",
            ),
            [0, len("Reading")],
        )
        self.wait_for(
            lambda: (
                QApplication.focusWidget() is not None
                and host.isAncestorOf(QApplication.focusWidget())
            )
        )
        self.value(
            host,
            "const field = document.activeElement; field.value = 'Headphones';"
            " field.dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: source.textValue() == "Headphones")
        # Enter confirms it, as OK does.
        self.value(
            host,
            "document.activeElement.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: 'Enter', bubbles: true})); true",
        )
        self.wait_for(lambda: host.closed)
        self.assertEqual(source.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(source.textValue(), "Headphones")

    def test_enter_in_a_small_dialogs_field_presses_its_main_button(self):
        # Power review, round 12: Enter did nothing in small dialogs whose
        # main button was not a default. It presses the one main button,
        # unless the field has an Enter of its own (no second press).
        from browser.navigation.search_keywords_dialog import SearchKeywordsDialog

        window = self.window()
        source = SearchKeywordsDialog(window.config, window)
        host = self.present(source, window)
        saved = []
        source.save_button.clicked.disconnect()
        source.save_button.clicked.connect(lambda: saved.append("button"))
        source.url.returnPressed.disconnect()
        source.url.returnPressed.connect(lambda: saved.append("url"))
        for widget, expected in (
            (source.keyword, ["button"]),
            (source.url, ["button", "url"]),
        ):
            key = self.control(host, widget)
            self.value(
                host,
                f"(box => {{ box.focus(); box.dispatchEvent(new KeyboardEvent('keydown',"
                " {key: 'Enter', bubbles: true})); return true; })"
                f"(document.querySelector({selector('data-control', key)}))",
            )
            self.wait_for(lambda expected=expected: saved == expected)

    def test_an_editable_choice_is_a_full_width_field_with_its_hint(self):
        from browser.bookmarks.bookmarks_dialog import BookmarkDialog

        window = self.window()
        source = BookmarkDialog(
            window.profile_manager.registry.start_pages,
            "global",
            window,
            "https://a.example/",
            "A",
        )
        host = self.present(source, window)
        key = self.control(host, source.folder)
        field = f"document.querySelector({selector('data-control', key)})"
        # Waits: the page lays the field out after it first appears.
        self.wait_for(lambda: self.value(host, f"!!{field}"))
        self.assertEqual(self.value(host, field + ".type"), "text")
        # Says what an empty field means and what you can do with it.
        # (Short: "Folder (optional)"; the tooltip says how to add one.)
        self.assertEqual(self.value(host, field + ".placeholder"), "Folder (optional)")
        # Across the bubble (the field's own width is no wider than its text).
        self.wait_for(
            lambda: self.value(
                host,
                f"{field}.getBoundingClientRect().width > innerWidth * 0.75",
            )
        )
        # Enter in it saves, as in Firefox's bookmark panel.
        self.value(
            host,
            f"const box = {field}; box.focus(); box.value = 'News';"
            " box.dispatchEvent(new Event('input'));"
            " box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter',"
            " bubbles: true})); true",
        )
        self.wait_for(lambda: host.closed)
        self.assertEqual(source.result(), QDialog.DialogCode.Accepted)
        saved = window.profile_manager.registry.start_pages.state("global")
        self.assertIn(
            ("https://a.example/", "News"),
            [(b["url"], b.get("folder", "")) for b in saved["bookmarks"]],
        )

    def test_a_button_that_cannot_act_takes_no_room(self):
        from PyQt6.QtWidgets import QPushButton

        window = self.window()
        source = QDialog(window)
        layout = QVBoxLayout(source)
        ready, waiting = QPushButton("Add"), QPushButton("Remove")
        waiting.setEnabled(False)
        layout.addWidget(ready)
        layout.addWidget(waiting)
        host = self.present(source, window)
        shown = lambda button: self.value(  # noqa: E731
            host,
            f"getComputedStyle(document.querySelector({selector('data-control', self.control(host, button))})).display",
        )
        self.assertNotEqual(shown(ready), "none")
        self.assertEqual(shown(waiting), "none")
        waiting.setEnabled(True)
        self.wait_for(lambda: shown(waiting) != "none")
        host.reject()

    def test_maintained_settings_controllers_render_in_html_hosts(self):
        from browser.agents.approvals.task_dialog import TaskDialog
        from browser.agents.connectors.app_connections_ui import AppConnectionsDialog
        from browser.agents.gateway.agent_setup import AgentSetupDialog
        from browser.agents.tasks.file_library_ui import FileLibraryDialog
        from browser.bookmarks.bookmarks_dialog import BookmarksDialog
        from browser.downloads.download_dialog import DownloadDialog
        from browser.newtab.start_page_dialog import StartPageDialog
        from browser.profiles.cookie_dialog import CookieDialog
        from browser.tabs.group_dialog import GroupDialog

        window = self.window()
        registry = window.profile_manager.registry
        sources = (
            lambda: AgentSetupDialog(registry, window),
            lambda: AppConnectionsDialog(registry.app_connections, window),
            lambda: BookmarksDialog(registry.start_pages, "global", window),
            lambda: CookieDialog(window.cookie_manager, window),
            lambda: DownloadDialog(window.download_manager, window),
            lambda: FileLibraryDialog(registry.tasks, window),
            lambda: GroupDialog(window),
            lambda: StartPageDialog(registry.start_pages, "global", window),
            lambda: TaskDialog(registry.tasks, window),
        )
        for create in sources:
            source = create()
            with self.subTest(editor=source.windowTitle()):
                host = self.present(source, window)
                self.assertFalse(QDialog.isVisible(source))
                self.assertEqual(
                    self.value(host, "document.getElementById('title').textContent"),
                    source.windowTitle(),
                )
                self.assertGreater(host.surface.view.width(), 100)
                host.reject()
                self.assertTrue(host.surface.disposed)

    def test_custom_html_tab_renders_and_edits_multiline_source_as_text(self):
        from PyQt6.QtWidgets import QTabWidget

        from browser.newtab.start_page_dialog import StartPageDialog

        window = self.window()
        source = StartPageDialog(
            window.profile_manager.registry.start_pages, "global", window
        )
        host = self.present(source, window)
        tabs = source.findChild(QTabWidget)
        token = self.control(host, tabs)
        self.value(
            host,
            f'document.querySelector({selector("data-control", token)}).querySelectorAll("nav button")[1].click(); true',
        )
        self.wait_for(lambda: tabs.currentIndex() == 1)
        key = self.control(host, source.html)
        self.wait_for(
            lambda: self.value(
                host, "!!document.querySelector(" + selector("data-control", key) + ")"
            )
        )
        self.value(
            host,
            f'const field=document.querySelector({selector("data-control", key)}); field.value="<h1>My page</h1>"; field.dispatchEvent(new Event("input")); true',
        )
        self.wait_for(lambda: source.html.toPlainText() == "<h1>My page</h1>")
        self.assertIs(host.surface.stack.currentWidget(), host.surface.view)

    def test_render_failure_offers_reload_without_saving_or_replaying(self):
        window = self.window()
        host = self.present(AdBlockDialog(window.adblock, window), window)
        revision = window.config.revision
        self.value(
            host,
            "window.steedUI.render=()=>{throw new Error('synthetic render failure')}; true",
        )
        host.surface.publish(host.surface._state, force=True)
        self.wait_for(lambda: not host.surface.ready)
        self.assertIs(host.surface.stack.currentWidget(), host.surface.fallback)
        self.assertTrue(host.surface.retry.isVisible())
        host.surface.reload()
        self.ready(host)
        self.assertEqual(window.config.revision, revision)

    def test_desktop_menus_remain_native(self):
        window = self.window()
        self.assertIs(type(window.menuBar()), QMenuBar)

    def test_the_toolbar_menu_button_opens_steeds_menu_below_it(self):
        # The ☰ button opened the Qt menu (Zoom as a sub-menu), capped at
        # 460 px without scrolling: everything after Tabs was out of reach.
        window = self.window()
        window._new_tab(url="about:blank", return_tab=True)
        button = window.address_bar.menu_btn
        self.assertIsNone(button.menu())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        popup = window._html_menu
        self.assertIs(popup.stack[0], window.browser_menu)
        self.ready(popup)
        self.wait_for(
            lambda: self.value(popup, "!!document.querySelector('.zoom-row')")
        )
        # Below the button, within the screen, every row reachable: all
        # shown, or the rows scroll to Quit.
        below = button.mapToGlobal(button.rect().bottomLeft())
        self.assertGreaterEqual(popup.y(), below.y())
        screen = popup.screen().availableGeometry()
        self.assertLessEqual(popup.geometry().bottom(), screen.bottom())
        last = (
            "(n => { n.scrollTop = n.scrollHeight;"
            " const b = [...n.querySelectorAll('button')].pop().getBoundingClientRect();"
            " return [b.bottom <= n.getBoundingClientRect().bottom + 1,"
            " [...n.querySelectorAll('button')].pop().textContent]; })"
            "(document.getElementById('items'))"
        )
        shown, text = self.value(popup, last)
        self.assertTrue(shown)
        self.assertIn("Quit Steed", text)
        # Another click on ☰ closes it, and does not open it again.
        self.assertIsNotNone(window._html_menu)
        point = popup.mapFromGlobal(button.mapToGlobal(button.rect().center()))
        QTest.mousePress(
            popup, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point
        )
        self.wait_for(lambda: popup.closed)
        self.assertFalse(button.isDown())
        QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
        QTest.qWait(200)
        self.assertIsNone(window._html_menu)

    def test_the_toolbar_menu_opens_steeds_pages_in_their_own_tabs(self):
        # As the Qt menu did (and Chrome and Firefox do): ☰ → Settings… is a
        # tab, not a dialog over the page beside the menu.
        window = self.window()
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        popup = window._html_menu
        self.ready(popup)
        self.value(
            popup,
            "[...document.querySelectorAll('nav button')].find(b =>"
            " b.querySelector('.label')?.textContent === 'Settings…').click(); true",
        )
        self.wait_for(
            lambda: window.tabs[window.current_tab_index].workspace_name == "settings"
        )
        self.assertEqual(window._html_dialogs, [])

    def test_the_menu_has_the_keyboard_and_one_click_outside_closes_it(self):
        # The ☰ menu kept the keyboard (Ctrl+Shift+P and typing went
        # nowhere), Escape seemed to do nothing, and with Tools open it took
        # two clicks outside to go (power review, round 10). As in other
        # menus: it has the keyboard at once (↑ ↓, a letter, → and ← for a
        # sub-menu, Escape one panel at a time), the window's shortcuts still
        # work, and one click outside closes every panel.
        from PyQt6.QtWidgets import QApplication

        window = self.window()

        def key(code, modifiers=Qt.KeyboardModifier.NoModifier):
            popup = QApplication.activePopupWidget()
            self.assertIsNotNone(popup)
            QTest.keyClick(popup.windowHandle(), code, modifiers)

        def focused(menu):
            return self.value(
                menu, "document.activeElement?.querySelector('.label')?.textContent"
            )

        def open_root():
            QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: window._html_menu is not None)
            root = window._html_menu
            self.ready(root)
            self.wait_for(
                lambda: (
                    QApplication.focusWidget() is not None
                    and QApplication.focusWidget().window() is root
                )
            )
            return root

        root = open_root()
        key(Qt.Key.Key_Down)
        self.wait_for(lambda: focused(root) == "New tab")
        key(Qt.Key.Key_T)
        self.wait_for(lambda: focused(root) == "Tools")
        key(Qt.Key.Key_Right)
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        first = "document.querySelector('nav button:not(:disabled) .label').textContent"
        self.wait_for(lambda: focused(tools) == self.value(tools, first))
        key(Qt.Key.Key_Left)
        self.wait_for(lambda: tools.closed)
        self.assertFalse(root.closed)
        # The menu it came from has the keyboard again, on that row.
        self.wait_for(
            lambda: (
                QApplication.focusWidget() is not None
                and QApplication.focusWidget().window() is root
            )
        )
        key(Qt.Key.Key_Down)
        self.wait_for(lambda: focused(root) == "Profile")
        self.assertTrue(self.value(root, "document.hasFocus()"))
        self.assertTrue(
            self.value(root, "document.activeElement.matches(':focus-visible')")
        )
        key(Qt.Key.Key_Escape)
        self.wait_for(lambda: root.closed)
        # A shortcut with the menu open: every panel closes and it runs.
        root = open_root()
        self.click_row(root, "Tools")
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        with patch.object(window, "_open_palette") as palette:
            key(
                Qt.Key.Key_P,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            self.wait_for(lambda: palette.called)
        self.assertTrue(root.closed and tools.closed)
        # One click outside both panels closes both.
        root = open_root()
        self.click_row(root, "Tools")
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        outside = tools.mapFromGlobal(window.mapToGlobal(window.rect().bottomRight()))
        outside -= QPoint(30, 30)
        self.assertFalse(tools.rect().contains(outside))
        self.assertFalse(root.geometry().contains(tools.mapToGlobal(outside)))
        QTest.mouseClick(tools, Qt.MouseButton.LeftButton, pos=outside)
        self.wait_for(lambda: root.closed and tools.closed)
        self.assertIsNone(window._html_menu)

    def test_a_shifted_digit_from_a_keyboard_runs_its_shortcut(self):
        # A keyboard sends Ctrl+Shift+2 as Ctrl+Shift+@ with the 2 key's code:
        # with the menu open, Ctrl+Shift+2 still switches to the second profile.
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent

        window = self.window()
        second = window.profile_manager.quick_switch_profiles()[1]
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        root = window._html_menu
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_At,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            11,
            0x40,
            0,
            "@",
        )
        self.assertTrue(root._shortcut(event))
        self.wait_for(lambda: window.profile_manager.current_profile_name == second)
        self.assertTrue(root.closed)

    def test_tools_fits_and_shows_each_item_once(self):
        # ☰ → Tools scrolled at 460 px with Quit Steed half hidden at its
        # foot, and Bitwarden, Sync, Dictation and Search Keywords were
        # buried under Tools → More Tools (power review, round 10). Tools is
        # as tall as its rows (within the screen), leaves out what the ☰
        # menu shows itself, and has those four in it or in a sub-menu named
        # for their kind. It had 17 items in one list, Bitwarden and Sync
        # beside Customize New Tab (design review): at most seven a group.
        from browser.surfaces.html_menu import ROW, SEPARATOR

        window = self.window()
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        root = window._html_menu
        self.ready(root)
        self.click_row(root, "Tools")
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        labels = self.value(
            tools,
            "[...document.querySelectorAll('nav > *')].map(n => n.tagName === 'HR'"
            " ? '---' : n.querySelector('.label').textContent)",
        )
        groups = "\n".join(labels).split("\n---\n")
        self.assertLessEqual(max(len(group.split("\n")) for group in groups), 7)
        self.assertLessEqual(len([label for label in labels if label != "---"]), 11)
        self.assertIn("Dictation", labels)
        kinds = {
            "Customize": (
                "Customize New Tab…",
                "Keyboard shortcuts…",
                "Search keywords…",
            ),
            "Import and sync": ("Import from another browser…", "Sync…", "Bitwarden…"),
        }
        menus = {a.text(): a.menu() for a in window._layout_menus["general"].actions()}
        for kind, items in kinds.items():
            self.assertIn(kind, labels)
            inside = [a.text() for a in menus[kind].actions()]
            for item in items:
                self.assertIn(item, inside)
                self.assertNotIn(item, labels)
        for item in ("More Tools", "Print…", "Settings…", "Downloads…", "Quit Steed"):
            self.assertNotIn(item, labels)
        self.assertNotEqual(labels[0], "---")
        self.assertNotIn(
            "---", [a for a, b in zip(labels, labels[1:], strict=False) if a == b]
        )
        needed = 92 + sum(SEPARATOR if label == "---" else ROW for label in labels)
        screen = tools.screen().availableGeometry()
        self.assertEqual(tools.height(), min(needed, screen.height() - 16))
        self.assertTrue(screen.contains(tools.geometry()))
        # The Qt menu keeps them all (the top menu bar).
        general = [a.text() for a in window._layout_menus["general"].actions()]
        self.assertIn("Print…", general)
        self.assertIn("Quit Steed", general)

    def click_row(self, host, text):
        self.value(
            host,
            "[...document.querySelectorAll('nav button')].find(b =>"
            f" b.querySelector('.label')?.textContent === {json.dumps(text)}).click();"
            " true",
        )

    def test_a_pick_in_a_sub_menus_sub_menu_closes_every_panel(self):
        # ☰ → Tools → Extensions → Chrome Web Store: the store loaded behind
        # the ☰ panel, which stayed open until Escape (power review, round 9).
        window = self.window()
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        root = window._html_menu
        self.ready(root)
        self.click_row(root, "Tools")
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        self.click_row(tools, "Extensions")
        self.wait_for(lambda: tools.child is not None)
        extensions = tools.child
        self.ready(extensions)
        self.click_row(extensions, "Manage extensions…")
        self.wait_for(lambda: bool(window._html_dialogs))
        self.wait_for(lambda: extensions.closed and tools.closed and root.closed)
        self.assertIsNone(window._html_menu)
        window._html_dialogs[-1].reject()

    def test_a_sub_menu_is_as_wide_as_its_labels(self):
        # "Clear Browsing Dat…" was cut off in ☰ → Tools (power review,
        # round 9): a sub-menu grows to fit its labels and shortcuts.
        window = self.window()
        # Fonts differ by a few pixels from screen to screen: a label surely
        # longer than the narrowest panel.
        long = window._layout_menus["general"].addAction(
            "Import Bookmarks, Passwords and Settings…"
        )
        long.setShortcut("Ctrl+Shift+Alt+I")
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        root = window._html_menu
        self.ready(root)
        self.click_row(root, "Tools")
        self.wait_for(lambda: root.child is not None)
        tools = root.child
        self.ready(tools)
        # (To the fraction of a pixel: half a pixel short cut the word.)
        whole = (
            "(r => [...document.querySelectorAll('nav .label')].every(l =>"
            " (r.selectNodeContents(l), r.getBoundingClientRect().width"
            " <= l.getBoundingClientRect().width)))(document.createRange())"
        )
        self.wait_for(lambda: self.value(tools, whole))
        self.assertTrue(
            self.value(
                tools,
                "[...document.querySelectorAll('nav .label')]"
                ".some(l => l.textContent === 'Clear browsing data…')",
            )
        )
        # Still beside the ☰ menu, never over it.
        self.assertFalse(tools.geometry().intersects(root.geometry()))
        root.close()

    def test_a_plain_browser_menu_is_as_tall_as_the_screen_allows(self):
        # In the plain interface the ☰ is Qt's menu. A 460 px cap cut it off
        # below Tabs (a Qt menu scrolls only past the screen's height); one
        # as tall as the screen allows scrolls to its last item.
        from PyQt6.QtWidgets import QApplication

        from browser.surfaces.interface_mode import set_native

        window = self.window()
        window.apply_dark_mode()  # The menus' own style sheet.
        for number in range(40):
            window.browser_menu.addAction(f"Extra {number}")
        set_native(True)
        try:
            window._show_browser_menu()
            self.wait_for(lambda: QApplication.activePopupWidget() is not None)
            menu = QApplication.activePopupWidget()
            self.assertIs(menu, window.browser_menu)
            screen = menu.screen().geometry().height()
            self.assertGreaterEqual(
                menu.height(), min(menu.sizeHint().height(), screen) - 4
            )
            menu.close()
        finally:
            set_native(False)

    def test_profile_menu_says_which_window_item_does_what(self):
        window = self.window()
        menu = window._layout_menus["profile"]
        items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
        # "Pop out Profile…", "Open in New Window" and "New Profile in New
        # Window…" read as three names for one thing.
        self.assertNotIn("Pop out Profile…", items)
        tips = {
            "Manage profiles…": "All your profiles in Settings",
            "Open profile in new window": "Open one of your profiles",
            "New profile in new window…": "Make a new profile",
        }
        for text, start in tips.items():
            self.assertTrue(items[text].statusTip().startswith(start), text)
            self.assertEqual(items[text].toolTip(), items[text].statusTip())
        self.assertTrue(menu.toolTipsVisible())
        with patch.object(window, "_open_settings") as opened:
            items["Manage profiles…"].trigger()
        opened.assert_called_once_with("profile")

    def test_browser_menu_starts_with_everyday_items(self):
        window = self.window()
        actions = window.browser_menu.actions()
        # Settings was ☰ → General → Settings: everyday items come first,
        # with their shortcuts, and the six menus follow.
        # (The private profile's waits, hidden, until Settings offers it.)
        top = [
            a.text()
            for a in actions
            if not a.isSeparator() and not a.menu() and a.isVisible()
        ]
        self.assertEqual(
            top,
            [
                "New tab",
                "New window",
                "New incognito window",
                "Browsing history…",
                "Downloads…",
                "Manage bookmarks…",
                # Where Chrome and Firefox have it, not only under Tools.
                "Print…",
                # The everyday review missed them here (and a zoom row).
                "Find in page…",
                "Save page as…",
                "Command palette…",
                "Settings…",
                "Quit Steed",
            ],
        )
        # With their keys, and Quit last of all, after the menus.
        keys = {a.text(): a.shortcut().toString() for a in actions}
        self.assertEqual(
            [keys["Find in page…"], keys["Save page as…"], keys["Quit Steed"]],
            ["Ctrl+F", "Ctrl+S", "Ctrl+Q"],
        )
        self.assertEqual(actions[-1].text(), "Quit Steed")
        self.assertTrue(actions[-2].isSeparator())
        # A zoom row between Bookmarks and Print: Zoom Out, Reset, Zoom In
        # (a plain menu shows them as a sub-menu).
        zoom = next(a for a in actions if a.property("steed_zoom"))
        self.assertEqual(zoom.text(), "Zoom")
        self.assertEqual(
            [a.text() for a in zoom.menu().actions()],
            ["Zoom out", window.zoom_reset_action.text(), "Zoom in"],
        )
        # A layout that reorders the menus keeps Quit last.
        window._apply_menu_order(["agents", "general"])
        self.assertEqual(window.browser_menu.actions()[-1].text(), "Quit Steed")
        actions = window.browser_menu.actions()
        # The palette finds any command by name; in View alone it went
        # unnoticed, so it sits by Settings, with its key.
        palette = next(a for a in actions if a.text() == "Command palette…")
        self.assertEqual(palette.shortcut().toString(), "Ctrl+Shift+P")
        self.assertIn(palette, window._layout_menus["view"].actions())
        self.assertEqual(
            [a.text() for a in actions if a.menu() and not a.property("steed_zoom")],
            ["Agents", "Tools", "Profile", "Tabs", "View", "Bookmarks and history"],
        )
        settings = next(a for a in actions if a.text() == "Settings…")
        self.assertEqual(settings.shortcut().toString(), "Ctrl+,")
        # The same item as in Tools, so it opens Settings the same way.
        self.assertIn(settings, window._layout_menus["general"].actions())

    def test_the_browser_menu_zooms_in_place_and_fits_its_rows(self):
        # A zoom row with − 100% + like Chrome's: the menu stays open while
        # you zoom, and the ☰ menu has no title or footer, all rows.
        window = self.window()
        tab = window._new_tab(url="about:blank", return_tab=True)
        popup = window._show_html_menu(
            window.browser_menu, window.mapToGlobal(QPoint(300, 60))
        )
        self.ready(popup)
        row = "document.querySelector('.zoom-row')"
        self.wait_for(lambda: self.value(popup, f"!!{row}"))
        self.assertEqual(
            self.value(popup, f"{row}.querySelector('.zoom-reset').textContent"), "100%"
        )
        self.value(popup, f"{row}.querySelector('.zoom-in').click(); true")
        self.wait_for(lambda: round(tab.zoomFactor() * 100) == 110)
        self.assertFalse(popup.closed)
        self.wait_for(
            lambda: (
                self.value(popup, f"{row}.querySelector('.zoom-reset').textContent")
                == "110%"
            )
        )
        self.value(popup, f"{row}.querySelector('.zoom-reset').click(); true")
        self.wait_for(lambda: round(tab.zoomFactor() * 100) == 100)
        # No submenu panel for it, and its keys show on the rows beside.
        self.assertIsNone(popup.child)
        shortcut = (
            "[...document.querySelectorAll('nav button')].find(b =>"
            " b.querySelector('.label')?.textContent === 'Find in page…')"
            ".querySelector('.shortcut').textContent"
        )
        self.assertEqual(self.value(popup, shortcut), "Ctrl+F")
        hidden = "getComputedStyle(document.querySelector('{}')).display"
        self.assertEqual(self.value(popup, hidden.format("header")), "none")
        self.assertTrue(self.value(popup, "document.querySelector('footer').hidden"))
        # Every row shows without scrolling, Quit at the bottom included.
        self.assertEqual(
            self.value(
                popup,
                "(n => n.scrollHeight <= n.clientHeight + 1)"
                "(document.getElementById('items'))",
            ),
            True,
        )
        popup.close()

    def test_every_menu_is_one_component(self):
        # Three menu styles (design reviews): rounded page menus, small square
        # ones, native-looking ones. Every menu is one panel: 14 corners, 6
        # inside, 32 px rows with a 10-corner highlight, shortcuts in the
        # tertiary text, a 12 px chevron, 28 px zoom buttons, and icons on
        # every row of a panel or on none, glass or not.
        window = self.window()
        window.address_bar.colors = {
            k: v
            for k, v in window.address_bar.colors.items()
            if k not in ("glass", "lumen")
        }
        root = window._show_html_menu(
            window.browser_menu, window.mapToGlobal(QPoint(300, 60))
        )
        self.ready(root)
        self.assertTrue(root.surface.transparent)  # Rounded, not a square box.
        style = "getComputedStyle(document.querySelector({})).{}"

        def css(host, selector, name):
            return self.value(host, style.format(json.dumps(selector), name))

        self.assertEqual(css(root, "body", "borderTopLeftRadius"), "14px")
        self.assertEqual(css(root, "body", "paddingLeft"), "6px")
        self.assertEqual(css(root, "body", "paddingRight"), "6px")
        self.assertEqual(css(root, "nav button", "height"), "32px")
        self.assertEqual(css(root, "nav button", "borderTopLeftRadius"), "10px")
        tertiary = self.value(
            root,
            "(() => { const p = document.createElement('span');"
            " p.style.color = 'var(--text-tertiary)'; document.body.append(p);"
            " const c = getComputedStyle(p).color; p.remove(); return c; })()",
        )
        self.assertEqual(css(root, ".shortcut", "color"), tertiary)
        self.assertEqual(css(root, ".shortcut", "fontVariantNumeric"), "tabular-nums")
        # Every ☰ row has an icon; its sub-menus a 12 px chevron icon.
        self.assertTrue(
            self.value(
                root, "document.getElementById('items').classList.contains('icons')"
            )
        )
        self.assertEqual(
            self.value(
                root,
                "[...document.querySelectorAll('nav button .icon')].filter(i => getComputedStyle(i).display === 'none').length",
            ),
            0,
        )
        self.assertEqual(
            self.value(
                root,
                "getComputedStyle(document.querySelector('nav button svg.arrow')).width",
            ),
            "12px",
        )
        self.assertNotIn(
            "›", self.value(root, "document.getElementById('items').textContent")
        )
        for button in ("zoom-out", "zoom-in"):
            size = self.value(
                root,
                f"(b => [b.offsetWidth, b.offsetHeight])(document.querySelector('.{button}'))",
            )
            self.assertGreaterEqual(min(size), 28, button)
        root.close()
        # A panel whose rows don't all have icons shows none.
        tabs = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 60))
        )
        self.ready(tabs)
        shown = self.value(
            tabs,
            "[...document.querySelectorAll('nav button:not(.zoom-row button) .icon')]"
            ".map(i => getComputedStyle(i).display !== 'none')",
        )
        self.assertIn(len(set(shown)), (1,))
        rows = self.value(
            tabs, "state.rows.filter(r => !r.separator).map(r => !!(r.icon || r.image))"
        )
        self.assertEqual(shown[0], all(rows))
        tabs.close()

    def test_rows_media_and_page_menus_are_steeds_menu(self):
        # History rows had small square Qt menus, and so did downloads,
        # bookmarks, the media button and Steed's pages' Copy menu (design
        # reviews): every one is Steed's menu now.
        from types import SimpleNamespace

        from browser.surfaces.html_menu import HtmlMenu
        from browser.surfaces.management_pages import HistoryDialog

        window = self.window()

        def shown(menu):
            self.wait_for(lambda: window._html_menu is not None)
            popup = window._html_menu
            self.assertIsInstance(popup, HtmlMenu)
            self.assertIs(popup.stack[0], menu)
            self.ready(popup)
            popup.close()
            self.wait_for(lambda: window._html_menu is None)

        history = window.history
        history.record("https://one.test/", "One")
        dialog = HistoryDialog(history, window, lambda *_: None)  # The window's.
        dialog.items.selectRow(1)
        dialog.items.setCurrentCell(1, 1)
        dialog.row_menu()
        shown(dialog.menu)
        # The media button's menu.
        tab = window.tabs[window.current_tab_index]
        media = SimpleNamespace(
            alive=lambda: True,
            window=window,
            tab=tab,
            playing=True,
            toggle=lambda: None,
            show=lambda: None,
        )
        with patch("browser.page_tools.media_controls.controller", return_value=media):
            window._show_media_menu()
        shown(window.media_menu)
        # A Steed page's own right-click menu (Copy, Select All).
        window._open_settings("general")
        settings = window.settings_dialog
        self.wait_for(lambda: settings.surface.ready)
        settings.surface._context_menu(QPoint(40, 40))
        self.wait_for(lambda: settings.surface.context_menu is not None)
        shown(settings.surface.context_menu)
        # The workspace button's menu opens under it.
        window.address_bar.workspace_btn.show()
        window.address_bar.workspace_btn.click()
        shown(window.workspaces_menu)

    def test_menus_grow_from_where_they_were_opened(self):
        # State changes snapped (design reviews): a menu grows from where it
        # was opened, on the motion tokens (190 ms, --ease-enter, from .96),
        # and the window fades in with it; less motion is a short fade.
        from PyQt6.QtWidgets import QMenu

        from browser.look import lumen

        window = self.window()

        def menu():
            found = QMenu(window)
            for text in ("Back", "Reload", "Inspect"):
                found.addAction(text)
            return found

        point = window.mapToGlobal(QPoint(420, 260))
        popup = window._show_html_menu(menu(), point, context=True)
        self.ready(popup)
        self.wait_for(
            lambda: self.value(
                popup, "document.documentElement.classList.contains('motion')"
            )
        )
        style = "getComputedStyle(document.body)"
        self.assertEqual(self.value(popup, f"{style}.animationName"), "popover-in")
        self.assertEqual(self.value(popup, f"{style}.animationDuration"), "0.19s")
        self.assertEqual(
            self.value(popup, f"{style}.animationTimingFunction"),
            "cubic-bezier(0.2, 0.8, 0.2, 1)",
        )
        x, y = (point - popup.pos()).x(), (point - popup.pos()).y()
        self.assertEqual(
            self.value(popup, f"{style}.transformOrigin"),
            f"{max(0, min(popup.width(), x))}px {max(0, min(popup.height(), y))}px",
        )
        animation = popup._opening
        self.assertEqual(animation.duration(), lumen.POPOVER_MS)
        self.assertEqual(animation.easingCurve().type().name, "BezierSpline")
        popup.close()
        # Less motion (Motion: Minimal): the window only fades, briefly, and
        # nothing grows.
        window.address_bar.colors = {**window.address_bar.colors, "glide": False}
        popup = window._show_html_menu(menu(), point, context=True)
        self.ready(popup)
        self.assertEqual(popup._opening.duration(), lumen.FADE_MS)
        self.assertEqual(self.value(popup, f"{style}.animationName"), "none")
        popup.close()

    def test_settings_links_in_menus_have_no_outside_arrow(self):
        # "Open in Settings ↗" read as a link out of Steed, but Settings is a
        # tab in the same window (design review): no ↗ on in-window links.
        window = self.window()
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.ready(popup)
        self.assertEqual(
            self.value(popup, "document.getElementById('open-settings').textContent"),
            "Open in Settings",
        )
        popup.close()
        html = window.profile_manager.registry.start_pages.render(
            window.profile_manager.current_profile_name, "newtab"
        ).decode()
        self.assertNotIn("Open in Settings ↗", html)

    def test_menus_over_pages_are_solid_enough_to_read(self):
        # The tab menu's see-through glass let the page behind show through
        # its words (power review): menus stay rounded and lit, but solid.
        window = self.window()
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.assertTrue(popup.glass)
        self.ready(popup)
        glass = "document.documentElement.classList.contains('glass')"
        self.wait_for(lambda: self.value(popup, glass))
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                self.value(
                    popup, f"document.documentElement.dataset.theme = '{theme}'; true"
                )
                fill = self.value(
                    popup, "getComputedStyle(document.body).backgroundImage"
                )
                alphas = re.findall(r"/\s*([\d.]+)\)", fill) + re.findall(
                    r"rgba\([^)]*,\s*([\d.]+)\)", fill
                )
                self.assertTrue(fill.startswith("linear-gradient"), fill)
                self.assertGreaterEqual(min(map(float, alphas), default=1), 0.9, fill)
        popup.close()

    def test_top_menus_stay_one_column_and_are_never_cut_short(self):
        window = self.window()
        window.apply_dark_mode()
        menus = [a.menu() for a in window.menuBar().actions() if a.menu()]
        while menus:
            menu = menus.pop()
            with self.subTest(menu=menu.title()):
                # No height cap: Qt's menus do not scroll below the screen's
                # height, so a cap hid the rows past it.
                self.assertGreater(menu.maximumHeight(), 10000)
                # One column: no menu grows wider than its longest row.
                self.assertLess(menu.sizeHint().width(), 480)
            menus += [a.menu() for a in menu.actions() if a.menu()]

    def test_the_extensions_button_opens_steeds_own_menu(self):
        # The puzzle button's menu was a plain system menu, unstyled next to
        # the rest (power, round 11): Steed's own menu, as ☰ and the site
        # menu are, with each extension's icon beside its name.
        from PyQt6 import sip
        from PyQt6.QtCore import QCoreApplication, QEvent
        from PyQt6.QtGui import QAction, QColor, QIcon, QPixmap

        from browser.surfaces.html_menu import WIDTH

        window = self.window()
        # On the screen (the offscreen one is small), the button at its right.
        screen = window.screen().availableGeometry()
        window.setGeometry(screen.adjusted(0, 0, -20, -20))
        button = window.address_bar.extensions_btn

        def placed():
            corner = button.mapToGlobal(button.rect().bottomRight())
            return window.width() == screen.width() - 20 and (
                screen.center().x() < corner.x() < screen.right()
            )

        self.wait_for(placed)
        window._show_extensions_menu()
        self.wait_for(lambda: window._html_menu is not None)
        menu = window._html_menu
        self.ready(menu)
        self.assertIs(menu.trigger, button)
        self.assertEqual(self.value(menu, "state.title"), "Extensions")
        labels = self.value(
            menu, "[...document.querySelectorAll('nav .label')].map(l => l.textContent)"
        )
        self.assertIn("Manage extensions…", labels)
        self.assertIn("Browse Chrome Web Store", labels)
        # A menu of its own: no "Open in Settings" under it.
        self.assertTrue(self.value(menu, "document.querySelector('footer').hidden"))
        # Under the button, its right edge on the button's (it is at the
        # toolbar's right end), also once it has widened for its labels.
        right = button.mapToGlobal(button.rect().bottomRight()).x()
        self.wait_for(lambda: menu.width() > WIDTH)
        self.assertEqual(menu.geometry().right(), right)
        self.assertGreaterEqual(
            menu.y(), button.mapToGlobal(button.rect().bottomLeft()).y()
        )
        # An extension's own icon beside its name.
        source = menu.stack[0]
        pixmap = QPixmap(32, 32)
        pixmap.fill(QColor("#800000"))
        source.insertAction(
            source.actions()[0], QAction(QIcon(pixmap), "Blocker", source)
        )
        menu.publish()
        image = "document.querySelector('nav img.icon')"
        self.wait_for(lambda: self.value(menu, "!!" + image))
        self.assertTrue(
            self.value(menu, image + ".src").startswith("data:image/png;base64,")
        )
        self.assertEqual(
            self.value(
                menu, image + ".closest('button').querySelector('.label').textContent"
            ),
            "Blocker",
        )
        # Closed, the menu it showed goes too.
        menu.close()
        self.wait_for(lambda: window._html_menu is None)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertTrue(sip.isdeleted(source))
        # Its list gone first (closed, as the window's own close does), the
        # menu still goes without an error.
        from qt_test_support import CALLBACK_ERRORS

        errors = len(CALLBACK_ERRORS)
        window._show_extensions_menu()
        self.wait_for(lambda: window._html_menu is not None)
        menu = window._html_menu
        window.extensions_popup_menu.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        menu.close()
        self.wait_for(lambda: window._html_menu is None)
        self.assertEqual(len(CALLBACK_ERRORS), errors)

    def test_the_container_picker_shows_each_containers_colour(self):
        # Ctrl+. (New tab in container…) listed the containers by name alone:
        # Steed's menu panel dropped their colour dots (roadmap, round 17).
        from browser.profiles import container_tabs
        from browser.profiles.containers import color_hex

        window = self.window()
        container_tabs.pick(window)
        menu = window._html_menu
        self.ready(menu)
        dots = (
            "[...document.querySelectorAll('nav img.icon')]"
            ".filter(i => getComputedStyle(i).display !== 'none' && i.complete)"
        )
        self.wait_for(lambda: self.value(menu, dots + ".length") == 4)
        self.assertEqual(
            self.value(
                menu,
                dots + ".map(i => i.closest('button').querySelector('.label')"
                ".textContent)",
            ),
            ["Personal", "Work", "Banking", "Shopping"],
        )
        # Each dot is its container's colour (Personal: blue, Work: orange).
        middle = self.value(
            menu,
            dots + ".map(i => { const c = document.createElement('canvas');"
            " c.width = c.height = 32; const g = c.getContext('2d');"
            " g.drawImage(i, 0, 0, 32, 32);"
            " return [...g.getImageData(16, 16, 1, 1).data].slice(0, 3); })",
        )
        for found, key in zip(middle, ("blue", "orange", "green", "pink"), strict=True):
            wanted = QColor(color_hex(key))
            self.assertEqual(found, [wanted.red(), wanted.green(), wanted.blue()])
        # New container… has an icon too (a panel shows icons on every row or
        # on none).
        self.assertTrue(
            self.value(
                menu,
                "[...document.querySelectorAll('nav button')].filter(b =>"
                " b.querySelector('.label').textContent === 'New container…')"
                ".every(b => getComputedStyle(b.querySelector('.icon')).display"
                " !== 'none')",
            )
        )
        menu.close()

    def test_footer_maps_profile_category_to_settings_profile(self):
        window = self.window()
        menu = window._show_html_menu(
            window._layout_menus["profile"], window.mapToGlobal(QPoint(24, 24))
        )
        self.ready(menu)
        self.value(menu, "document.getElementById('open-settings').click(); true")
        self.wait_for(lambda: window.settings_dialog is not None)
        self.assertEqual(window.settings_dialog.state["section"], "profile")

    def test_hidden_parent_controls_cannot_mutate_and_table_activation_uses_native_signal(
        self,
    ):
        window = self.window()
        source = QDialog(window)
        from PyQt6.QtWidgets import QWidget

        group = QWidget()
        field = QLineEdit("Saved")
        QVBoxLayout(group).addWidget(field)
        table = QTableWidget(1, 1)
        item = QTableWidgetItem("Synthetic row")
        table.setItem(0, 0, item)
        body = QVBoxLayout(source)
        body.addWidget(group)
        body.addWidget(table)
        selected = []
        table.itemDoubleClicked.connect(selected.append)
        host = self.present(source, window)
        key = self.control(host, field)
        group.hide()
        host.command(
            {
                "context": host.context,
                "sequence": host.sequence + 1,
                "action": "edit",
                "id": key,
                "value": "Changed",
            }
        )
        self.assertEqual(field.text(), "Saved")
        host.command(
            {
                "context": host.context,
                "sequence": host.sequence + 1,
                "action": "activate",
                "id": self.control(host, table),
                "item": self.control(host, item),
            }
        )
        self.assertEqual(selected, [item])

    def test_password_values_are_not_published_to_html(self):
        window = self.window()
        source = QDialog(window)
        field = QLineEdit("synthetic-secret")
        field.setEchoMode(QLineEdit.EchoMode.Password)
        QVBoxLayout(source).addWidget(field)
        host = self.present(source, window)
        self.assertNotIn("synthetic-secret", self.value(host, "JSON.stringify(state)"))
        self.assertTrue(self.value(host, "state.children[0].has_value"))

    def test_agents_menu_items_say_what_they_do_when_pointed_at(self):
        window = self.window()
        menu = window._show_html_menu(
            window._layout_menus["agents"], window.mapToGlobal(QPoint(24, 24))
        )
        self.ready(menu)
        self.assertEqual(
            self.value(
                menu,
                "[...document.querySelectorAll('nav button')].find(b => "
                "b.textContent.includes('Watches')).title",
            ),
            # With an example (browser/surfaces/terms.py; design reviews: no example).
            "Steed checks a page and tells you when it changes, like a kettle "
            "dropping under £40",
        )
        # The same words a new chat says of it (one place says what each is
        # for: round 9 read Watches, Automations, Errands and Agent Activity
        # as four names for one idea).
        from browser.menus.menu_layout import AGENT_PLACES

        for _command, name, words in AGENT_PLACES:
            self.assertEqual(
                self.value(
                    menu,
                    "[...document.querySelectorAll('nav button')].find(b => "
                    f"b.textContent.includes({json.dumps(name)})).title",
                ),
                words[0].upper() + words[1:],
            )

    def test_hover_opens_nothing_but_sub_menus_and_never_runs_commands(self):
        window = self.window()
        menu = window._show_html_menu(
            window._layout_menus["general"], window.mapToGlobal(QPoint(24, 24))
        )
        self.ready(menu)
        action = next(
            a for a in menu.entries.values() if a.text().startswith("Downloads")
        )
        token = next(key for key, a in menu.entries.items() if a is action)
        self.value(
            menu,
            f'document.querySelector({selector("data-action", token)}).dispatchEvent(new PointerEvent("pointerenter")); true',
        )
        QTest.qWait(1000)  # Longer than any hover delay: still nothing opened.
        self.assertFalse(window._html_dialogs)
        self.assertFalse(menu.closed)
        self.value(
            menu,
            f"document.querySelector({selector('data-action', token)}).click(); true",
        )
        # A click opens it (in its tab, as Steed's pages open from every menu).
        self.wait_for(
            lambda: window.tabs[window.current_tab_index].workspace_name == "downloads"
        )
        self.assertFalse(window._html_dialogs)
        self.assertTrue(menu.closed)
        menu = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(24, 24))
        )
        self.ready(menu)
        action = next(a for a in menu.entries.values() if a.text() == "Close tab")
        token = next(key for key, a in menu.entries.items() if a is action)
        count = len(window.tabs)
        menu.command(
            {
                "context": menu.context,
                "sequence": menu.sequence + 1,
                "action": "hover",
                "id": token,
                "x": 10,
                "y": 10,
            }
        )
        self.assertEqual(len(window.tabs), count)

    def test_one_click_on_an_item_beside_an_open_sub_menu_runs_it(self):
        # The page menu: Ask Agent About Selection, then Ask Agent To ›. With
        # Ask Agent To open, a click on Ask Agent About Selection only
        # closed the sub-menu; it took a second click.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QMenu

        window = self.window()
        menu = QMenu(window)
        asked = []
        menu.addAction("Ask agent About selection").triggered.connect(
            lambda: asked.append(True)
        )
        errands = menu.addMenu("Ask agent To")
        errands.addAction("Extract this")
        popup = window._show_html_menu(
            menu, window.mapToGlobal(QPoint(40, 40)), context=True
        )
        self.ready(popup)

        def token(host, text):
            return next(k for k, a in host.entries.items() if a.text() == text)

        def middle(host, text):
            found = self.value(
                host,
                "(() => { const r = document.querySelector("
                + selector("data-action", token(host, text))
                + ").getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()",
            )
            return host.surface.view.mapToGlobal(QPoint(int(found[0]), int(found[1])))

        self.value(
            popup,
            f"document.querySelector({selector('data-action', token(popup, 'Ask agent To'))}).click(); true",
        )
        self.wait_for(lambda: popup.child is not None and not popup.child.closed)
        child = popup.child
        self.ready(child)
        point = middle(popup, "Ask agent About selection")
        # The press reaches the open sub-menu (a popup takes every click)...
        QTest.mousePress(
            child, Qt.MouseButton.LeftButton, pos=child.mapFromGlobal(point)
        )
        self.assertTrue(child.closed)
        # ...and the release, the menu under the pointer: one click.
        target = popup.surface.view.focusProxy()
        QTest.mouseRelease(
            target, Qt.MouseButton.LeftButton, pos=target.mapFromGlobal(point)
        )
        self.wait_for(lambda: asked == [True])
        self.assertTrue(popup.closed)

    def test_one_click_switches_from_one_toolbar_popover_to_another(self):
        # With the puzzle's menu open, the first click on another toolbar
        # button only closed it; a second opened that one's (design review).
        # One click does both, as in Firefox, clicked as a person does
        # (through the window, where the open menu takes the press).
        from PyQt6.QtWidgets import QApplication

        window = self.window()
        bar = window.address_bar

        def click_on(button):
            point = button.mapToGlobal(button.rect().center())
            local = window.mapFromGlobal(point)
            handle = window.windowHandle()
            QTest.mouseMove(handle, local)
            QTest.mouseClick(
                handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, local
            )

        QTest.mouseClick(bar.extensions_btn, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: window._html_menu is not None)
        puzzle = window._html_menu
        self.ready(puzzle)
        self.assertIs(QApplication.activePopupWidget(), puzzle)
        click_on(bar.menu_btn)
        self.wait_for(lambda: window._html_menu not in (None, puzzle))
        self.assertTrue(puzzle.closed)
        root = window._html_menu
        self.assertIs(root.stack[0], window.browser_menu)
        self.ready(root)
        # ...and back, the same.
        click_on(bar.extensions_btn)
        self.wait_for(lambda: window._html_menu not in (None, root))
        self.assertTrue(root.closed)
        again = window._html_menu
        self.assertEqual(again.stack[0].title(), "Extensions")
        self.ready(again)
        # A press on the button that opened a menu still only closes it.
        click_on(bar.extensions_btn)
        self.wait_for(lambda: again.closed)
        QTest.qWait(200)
        self.assertIsNone(window._html_menu)

    def test_the_downloads_button_opens_a_small_popover_of_recent_downloads(self):
        # The toolbar's ↓ opened the whole Downloads page (ai review, round
        # 13); Chrome shows a small dropdown. A popover under the button
        # lists the latest downloads: how far each has got (a bar while it
        # runs), a click to open a finished one, Show in folder, Pause and
        # Cancel for a running one, and All Downloads for the page.
        import tempfile
        from types import SimpleNamespace

        from browser.downloads.download_manager import DownloadRecord

        window = self.window()
        manager = window.download_manager
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        done_path = Path(folder.name) / "report.pdf"
        done_path.write_bytes(b"%PDF-1.4 synthetic")
        manager.records["done"] = DownloadRecord(
            "done",
            "report.pdf",
            str(done_path),
            "global",
            state="DownloadCompleted",
            received=2048,
            total=2048,
        )
        manager.records["running"] = DownloadRecord(
            "running",
            "video.mp4",
            str(Path(folder.name) / "video.mp4"),
            "global",
            received=45 * 1024 * 1024,
            total=100 * 1024 * 1024,
        )
        asked = []
        manager.requests["running"] = SimpleNamespace(
            pause=lambda: asked.append("pause"),
            resume=lambda: asked.append("resume"),
            cancel=lambda: asked.append("cancel"),
        )
        self.addCleanup(manager.requests.pop, "running", None)
        manager.changed.emit()
        bar = window.address_bar
        self.assertTrue(bar.downloads_btn.isVisible())

        def open_popover():
            QTest.mouseClick(bar.downloads_btn, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: window._html_menu is not None)
            popup = window._html_menu
            self.ready(popup)
            self.assertEqual(popup.stack[0].title(), "Downloads")
            return popup

        popup = open_popover()
        # A popover, not the page.
        self.assertFalse(any(t.workspace_name == "downloads" for t in window.tabs))
        rows = self.value(
            popup,
            "[...document.querySelectorAll('nav button.rich')].map(b =>"
            " [b.querySelector('.label').textContent, b.querySelector('.detail').textContent,"
            " b.querySelector('.progress .fill')?.style.width || ''])",
        )
        self.assertEqual(rows[0][0], "video.mp4")
        self.assertTrue(rows[0][1].startswith("45% · 45 MB of 100 MB"), rows[0][1])
        self.assertEqual(rows[0][2], "45%")
        self.assertEqual(rows[1][:2], ["report.pdf", "2.0 KB"])
        self.assertEqual(rows[1][2], "")
        tips = self.value(
            popup,
            "[...document.querySelectorAll('.row-with-buttons')].map(w =>"
            " [...w.querySelectorAll('.row-button')].map(b => b.title))",
        )
        self.assertEqual(tips, [["Pause", "Cancel"], ["Show in folder"]])
        labels = self.value(
            popup,
            "[...document.querySelectorAll('nav .label')].map(l => l.textContent)",
        )
        self.assertEqual(labels[-1], "All downloads")
        # Pause: the download pauses, the popover stays.
        self.value(popup, "document.querySelector('.row-button').click(); true")
        self.wait_for(lambda: asked == ["pause"])
        self.assertFalse(popup.closed)
        # A click on a finished download opens it.
        opened = []
        with patch(
            "PyQt6.QtGui.QDesktopServices.openUrl",
            side_effect=lambda url: opened.append(url.toLocalFile()) or True,
        ):
            self.value(
                popup,
                "[...document.querySelectorAll('nav button.rich')]"
                ".find(b => b.textContent.includes('report.pdf')).click(); true",
            )
            self.wait_for(lambda: opened == [str(done_path)])
        self.wait_for(lambda: popup.closed)
        # All Downloads: the page.
        popup = open_popover()
        self.value(
            popup,
            "[...document.querySelectorAll('nav button')]"
            ".find(b => b.textContent.includes('All downloads')).click(); true",
        )
        self.wait_for(
            lambda: window.tabs[window.current_tab_index].workspace_name == "downloads"
        )

    def test_the_star_saves_at_once_and_opens_a_small_glass_popover(self):
        # The star opened a 420 px "Save Bookmark" dialog with a heavy header,
        # an Address field and Save / Cancel, then a "Saved to your
        # bookmarks." note (design review). As in Chrome and Firefox, the
        # star saves at once (it fills), and a 280 px glass popover under it,
        # dimming nothing, names it and files it, with Done or Remove.
        from PyQt6.QtCore import QTimer, QUrl

        from browser.surfaces.html_dialog import Scrim

        window = self.window()
        tab = window._new_tab(url="about:blank", return_tab=True)
        tab.setHtml("<title>Tide pools</title>", QUrl("https://example.org/tides"))
        self.wait_for(
            lambda: tab.title() == "Tide pools" and not tab.page().isLoading()
        )
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        seen = {}

        def look():
            host = next((h for h in window._html_dialogs if not h.closed), None)
            if host is None:
                QTimer.singleShot(50, look)
                return
            try:
                self.ready(host)
                seen["saved"] = [b["url"] for b in pages.state(profile)["bookmarks"]]
                seen["starred"] = window.address_bar.bookmarked
                seen["popover"] = self.value(
                    host, "document.body.classList.contains('popover-page')"
                )
                seen["width"] = host.width()
                seen["title"] = self.value(
                    host, "document.getElementById('title').textContent"
                )
                # As tall as what it holds (it was a fixed 260 px), so that
                # is all there, risen into place, before anything is measured.
                self.wait_for(
                    lambda: self.value(
                        host,
                        "!document.getAnimations().length && innerHeight >="
                        " document.querySelector('.dialog-main')"
                        ".getBoundingClientRect().height + 1",
                    )
                )
                seen["room"] = self.value(
                    host,
                    "(() => { const pad = parseFloat(getComputedStyle("
                    "document.documentElement).getPropertyValue('--space-card'));"
                    " const buttons = [...document.querySelectorAll("
                    "'button.control')].map(b => b.getBoundingClientRect());"
                    " const field = document.querySelector('#controls input')"
                    ".getBoundingClientRect();"
                    " return {pad, right: innerWidth - Math.max(...buttons.map("
                    "b => b.right)), bottom: innerHeight - Math.max(...buttons.map("
                    "b => b.bottom)), left: field.left, field: innerWidth - field.right,"
                    " clipped: document.documentElement.scrollHeight > innerHeight};"
                    " })()",
                )
                seen["scrim"] = bool(window.findChildren(Scrim))
                seen["fields"] = self.value(
                    host,
                    "[...document.querySelectorAll('#controls input')].map(i =>"
                    " i.placeholder || i.value)",
                )
                seen["buttons"] = self.value(
                    host,
                    "[...document.querySelectorAll('button.control')].map(b =>"
                    " [b.textContent, b.classList.contains('primary')])",
                )
                removed = self.value(
                    host,
                    "(b => b ? (b.click(), true) : false)([...document"
                    ".querySelectorAll('button.control')].find(b =>"
                    " b.textContent === 'Remove'))",
                )
                if not removed:
                    host.reject()
            except Exception as error:  # Seen below; the popover must close.
                seen["error"] = error
                host.reject()

        QTimer.singleShot(0, look)
        with patch.object(window.status_bar, "showMessage") as said:
            window._bookmark_current()
        self.assertNotIn("error", seen)
        self.assertEqual(seen["saved"], ["https://example.org/tides"])
        self.assertTrue(seen["starred"])
        self.assertTrue(seen["popover"])
        self.assertEqual(seen["width"], 280)
        # Sentence case, as its labels (round 14's walk: "Bookmark Added").
        self.assertEqual(seen["title"], "Bookmark added")
        # Remove and Done sat against its right edge and were cut off at its
        # foot: they keep the card padding, as the fields do, and nothing is
        # cut off.
        room = seen["room"]
        self.assertGreaterEqual(room["pad"], 12)
        self.assertGreaterEqual(room["right"], room["pad"])
        self.assertGreaterEqual(room["bottom"], room["pad"])
        self.assertEqual(room["left"], room["field"])
        self.assertAlmostEqual(room["right"], room["field"], delta=1)
        self.assertFalse(room["clipped"])
        self.assertFalse(seen["scrim"])
        # The name and a folder; the address is the page's.
        self.assertEqual(seen["fields"], ["Tide pools", "Folder (optional)"])
        self.assertEqual(sorted(seen["buttons"]), [["Done", True], ["Remove", False]])
        # No note: the star says it.
        self.assertFalse(
            [c for c in said.call_args_list if "Saved to" in str(c.args[:1])]
        )
        # Remove took it away, and the star empties.
        self.assertEqual(pages.state(profile)["bookmarks"], [])
        self.wait_for(lambda: not window.address_bar.bookmarked)

    def test_yolos_confirmation_highlights_cancel_and_enter_presses_it(self):
        # Its highlighted button was "Turn on YOLO" (ai, round 9): the risky
        # choice must never be the default. Cancel is the highlighted button
        # and has the keyboard, so Enter cancels.
        from PyQt6.QtCore import QTimer

        from browser.surfaces.prompts import MessageBox

        window = self.window()
        seen = {}

        def answer():
            host = next(
                (h for h in window._html_dialogs if isinstance(h.source, MessageBox)),
                None,
            )
            try:
                self.ready(host)
                seen["highlighted"] = self.value(
                    host,
                    "[...document.querySelectorAll('button.control.primary')]"
                    ".map(b => b.textContent)",
                )
                seen["keyboard"] = self.value(
                    host,
                    "document.activeElement.matches('button')"
                    " ? document.activeElement.textContent"
                    " : document.activeElement.tagName",
                )
                seen["ring"] = self.value(
                    host, "getComputedStyle(document.activeElement).outlineStyle"
                )
                # Filled as the main button is, its words readable.
                seen["filled"] = self.value(
                    host,
                    "(() => { const s = getComputedStyle("
                    "document.querySelector('button.control.primary'));"
                    " return s.backgroundColor !== 'rgba(0, 0, 0, 0)'"
                    " && s.color !== s.backgroundColor; })()",
                )
                QTest.keyClick(host.surface.view.focusProxy(), Qt.Key.Key_Return)
                self.wait_for(lambda: host.closed)
            except Exception as error:  # Never left open: exec returns.
                seen["error"] = error
            finally:
                if host is not None and not host.closed:
                    host.reject()

        QTimer.singleShot(0, answer)
        self.assertIsNone(window._confirm_yolo())
        self.assertEqual(seen.get("highlighted"), ["Cancel"])
        self.assertEqual(seen.get("keyboard"), "Cancel")
        self.assertTrue(seen.get("filled"))
        self.assertEqual(seen.get("ring"), "none")  # No ring beside the fill.
        self.assertNotIn("error", seen)

    def test_a_cell_cut_short_shows_its_whole_text_on_hover(self):
        # Round 9 (ai): Watches' "What it found" and Agent activity's lines
        # were cut; the whole text is the cell's hover text.
        window = self.window()
        source = QDialog(window)
        source.setWindowTitle("Synthetic table")
        table = QTableWidget(1, 2)
        short = QTableWidgetItem("Something changed, but…")
        short.setToolTip("Something changed, but not what you asked about.")
        table.setItem(0, 0, short)
        table.setItem(0, 1, QTableWidgetItem("Whole"))
        QVBoxLayout(source).addWidget(table)
        host = self.present(source, window)
        titles = "[...document.querySelectorAll('td')].map(td => td.title)"
        self.wait_for(lambda: len(self.value(host, titles)) == 2)
        self.assertEqual(
            self.value(host, titles),
            ["Something changed, but not what you asked about.", ""],
        )
        host.reject()

    def test_typing_in_the_watch_form_moves_nothing(self):
        # Round 9 (ai): typing in Then made "Start without asking me first"
        # appear, moving the Watch button under the pointer. It is there,
        # greyed, from the start.
        from browser.agents.providers import agent_once
        from browser.watches.watch_dialog import WatchDialog

        window = self.window()
        with patch.object(agent_once, "agent_commands", return_value={}):
            dialog = WatchDialog(
                window.profile_manager.registry.watches,
                "https://example.com/kettle",
                "global",
                "Kettle",
                None,
                "Price: $59",
            )
        host = self.present(dialog, window)
        watch = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Watch")

        def element(widget):
            key = selector("data-control", self.control(host, widget))
            return f"document.querySelector({key})"

        top = f"{element(watch)}.getBoundingClientRect().top"
        toggle = element(dialog.then_now)

        def settled():
            """Where the Watch button is once the dialog has arrived."""
            seen = []

            def still():
                seen.append(round(self.value(host, top), 1))
                QTest.qWait(50)
                return len(seen) > 2 and seen[-1] == seen[-2] == seen[-3]

            self.wait_for(still)
            return seen[-1]

        before = settled()
        self.assertNotEqual(
            self.value(host, f"getComputedStyle({toggle}).display"), "none"
        )
        self.assertTrue(self.value(host, f"{toggle}.disabled"))
        self.value(
            host,
            f"const i = {element(dialog.then)}; i.value = 'summarise what changed';"
            " i.dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: dialog.then_now.isEnabled())
        self.wait_for(lambda: not self.value(host, f"{toggle}.disabled"))
        self.assertEqual(settled(), before)
        host.reject()

    def test_stale_rows_cannot_select_a_replacement_record(self):
        window = self.window()
        source = QDialog(window)
        source.setWindowTitle("Synthetic table")
        table = QTableWidget(1, 1)
        original = QTableWidgetItem("Original")
        table.setItem(0, 0, original)
        QVBoxLayout(source).addWidget(table)
        host = self.present(source, window)
        key, row = self.control(host, table), self.control(host, original)
        table.setItem(0, 0, QTableWidgetItem("Replacement"))
        host.command(
            {
                "context": host.context,
                # After anything the page already sent (its own fit, say).
                "sequence": host.sequence + 1,
                "action": "select",
                "id": key,
                "item": row,
            }
        )
        self.assertIn("changed", host.error)
        self.assertFalse(table.item(0, 0).isSelected())

    def test_disabled_readonly_and_old_document_commands_do_not_mutate(self):
        window = self.window()
        source = QDialog(window)
        field = QLineEdit("Saved")
        field.setReadOnly(True)
        QVBoxLayout(source).addWidget(field)
        host = self.present(source, window)
        key = self.control(host, field)
        command = {
            "context": host.context,
            "sequence": host.sequence + 1,
            "action": "edit",
            "id": key,
            "value": "Changed",
        }
        host.command(command)
        self.assertEqual(field.text(), "Saved")
        field.setReadOnly(False)
        old_generation = host.surface.generation
        host.surface.reload()
        self.ready(host)
        host.surface._dispatch(json.dumps({**command, "generation": old_generation}))
        self.assertEqual(field.text(), "Saved")

    def test_profile_switch_and_window_close_dispose_editor_pages(self):
        window = self.window()
        host = self.present(AdBlockDialog(window.adblock, window), window)
        window._switch_to_profile("work")
        self.assertTrue(host.closed)
        self.assertTrue(host.surface.disposed)
        second = self.present(AdBlockDialog(window.adblock, window), window)
        window.close()
        self.assertTrue(second.closed)
        self.assertTrue(second.surface.disposed)

    def test_download_picker_starts_in_system_downloads_and_sanitizes_name(self):
        from browser.downloads import download_manager

        asking = {"ask_download_location": True}
        with (
            patch.object(
                download_manager,
                "download_folder",
                return_value=Path("/tmp/synthetic-downloads"),
            ),
            patch(
                "browser.downloads.download_dialog.QFileDialog.getSaveFileName",
                return_value=("", ""),
            ) as picker,
        ):
            self.assertEqual(
                choose_download_destination("../report.pdf", None, asking), ""
            )
            # Without asking: straight there, the name stripped of any folders.
            self.assertEqual(
                choose_download_destination("../report.pdf", None, {}),
                "/tmp/synthetic-downloads/report.pdf",
            )
        self.assertEqual(
            picker.call_args.args[2], "/tmp/synthetic-downloads/report.pdf"
        )

    def test_palette_fields_and_css_guide_save_in_style_workspace(self):
        window = self.window()
        tab = window._new_tab(url="steed:style", return_tab=True)
        controller = tab.workspace_controller
        self.ready(controller)
        self.value(
            controller,
            "$('color-bg').value='#101927'; $('color-bg').dispatchEvent(new Event('input')); $('color-ink').value='#f5f6fa'; $('color-ink').dispatchEvent(new Event('input')); $('save').click(); true",
        )
        self.wait_for(lambda: bool(controller.notice))
        self.assertEqual(controller.styles.get("global")["colors"]["bg"], "#101927")
        self.assertEqual(
            self.value(
                controller,
                "getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()",
            ),
            "#101927",
        )
        self.assertTrue(
            self.value(controller, "$('css-guide').textContent.includes('--surface')")
        )
