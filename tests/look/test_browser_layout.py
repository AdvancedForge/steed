"""A real browser window honours the saved manual layout.

The layout is presentation only. These checks confirm the window applies and
persists it, keeps Settings and Reset Layout reachable when toolbar buttons are
hidden, and never changes browser, profile or library authority.

Storage validation and the widgets themselves are covered without an engine
profile in test_layout_preferences.py.
"""

import json
import unittest

from agents.tasks import test_task_profiles as profiles
from PyQt6.QtCore import Qt
from settings import test_html_settings as html

from browser.look.layout_preferences import (
    MENU_ITEMS,
    MENU_LABELS,
    TOOLBAR_ITEMS,
    TOOLBAR_LABELS,
    TOOLBAR_ORDER,
    LayoutPreferences,
)
from browser.window.browser_window import BrowserWindow


class BrowserLayoutTests(unittest.TestCase):
    setUpClass = classmethod(profiles.TaskProfileTests.setUpClass.__func__)
    tearDownClass = classmethod(profiles.TaskProfileTests.tearDownClass.__func__)
    setUp = profiles.TaskProfileTests.setUp
    tearDown = profiles.TaskProfileTests.tearDown
    wait_for = profiles.TaskProfileTests.wait_for
    value = html.HtmlSettingsTests.value

    def window(self) -> BrowserWindow:
        window = BrowserWindow()
        self.windows.append(window)
        return window

    def style(self, window):
        """Style at its Layout section, as Tools → Layout Settings… opens it
        (Layout had a page of its own until round 9)."""
        tab = window._open_layout_settings()
        page = tab.workspace_controller
        self.assertEqual((tab.workspace_name, page.section), ("style", "layout"))
        self.wait_for(lambda: page.surface.ready)
        self.wait_for(lambda: self.value(page, "!!(state && layoutEdit)"))
        return page

    def save(self, page, script="true"):
        before = page.sequence
        self.value(page, script + "; $('save').click(); true")
        self.wait_for(lambda: page.sequence > before)

    def named(self, page, op, name):
        before = page.sequence
        field = "named-name" if op == "save" else "named-list"
        self.value(
            page,
            f"$('{field}').value = {json.dumps(name)}; $('named-{op}').click(); true",
        )
        self.wait_for(lambda: page.sequence > before)

    def _menu_titles(self, window):
        return [action.text() for action in window.menuBar().actions()]

    def test_every_address_bar_button_is_listed_by_a_written_name(self):
        # Not "downloads" or "media" beside "Reset zoom": each button by what
        # it shows, in sentence case.
        for name in TOOLBAR_ORDER:
            with self.subTest(name=name):
                label = TOOLBAR_LABELS[name]
                self.assertNotEqual(label, name)
                self.assertTrue(label[0].isupper())

    def test_toolbar_icons_say_what_they_are_after_400_ms(self):
        # The key, puzzle and reader icons explained nothing until clicked
        # (design reviews): each icon has a tooltip, shown after the pointer
        # rests 400 ms (Qt's own wait is 700), in the chrome's colours.
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QToolTip

        window = self.window()
        window.show()
        window.activateWindow()
        self.wait_for(window.isActiveWindow)
        bar = window.address_bar
        self.assertEqual(bar.extensions_btn.toolTip(), "Extensions")
        self.assertTrue(bar.passwords_btn.toolTip().startswith("Passwords"))
        for name, button in bar.buttons.items():
            # The puzzle's box holds the button with the tooltip; the
            # profile's says whose, once one shows.
            if name not in ("extensions", "profile"):
                self.assertTrue(button.toolTip(), name)
        bar.set_reader(True)
        self.assertTrue(bar.reader_action.toolTip().startswith("Reader view"))
        self.assertIn("QToolTip", bar.styleSheet())
        key = bar.passwords_btn
        point = window.mapFromGlobal(key.mapToGlobal(key.rect().center()))
        QTest.mouseMove(window.windowHandle(), point)
        QTest.qWait(550)
        self.assertTrue(QToolTip.isVisible())
        self.assertTrue(QToolTip.text().startswith("Passwords"))
        QToolTip.hideText()

    def test_reader_view_shows_as_an_accent_reader_pill(self):
        # Reader View's open state was a faint tint on the book (design
        # review): open, the book is a pill reading "Reader" in the accent,
        # inside the field beside the star; a click on it leaves.
        from PyQt6.QtGui import QColor
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QToolButton

        window = self.window()
        window.show()
        bar = window.address_bar
        field, pill = bar.address_input, bar.reader_pill
        bar.set_url("https://example.org/article")
        bar.set_reader(True)
        self.assertTrue(bar.reader_action.isVisible())
        self.assertFalse(pill.isVisible())
        bar.set_reader(True, True)
        self.assertFalse(bar.reader_action.isVisible())
        self.assertTrue(pill.isVisible())
        self.assertEqual(pill.text(), "Reader")
        self.assertTrue(field.rect().contains(pill.geometry()))
        self.assertGreaterEqual(field.textMargins().right(), pill.width())
        star = next(
            b
            for b in field.findChildren(QToolButton)
            if b.defaultAction() is bar.star_action
        )
        self.assertLessEqual(pill.geometry().right(), star.x())
        sample = pill.grab().toImage().pixelColor(pill.width() - 5, pill.height() // 2)
        accent = QColor(bar.colors["accent"])
        self.assertLess(
            max(
                abs(sample.red() - accent.red()),
                abs(sample.green() - accent.green()),
                abs(sample.blue() - accent.blue()),
            ),
            24,
        )
        left = []
        bar.reader_requested.connect(lambda: left.append(True))
        QTest.mouseClick(pill, Qt.MouseButton.LeftButton)
        self.assertEqual(left, [True])
        bar.set_reader(True, False)
        self.assertFalse(pill.isVisible())
        self.assertTrue(bar.reader_action.isVisible())
        self.assertEqual(field.textMargins().right(), 0)

    def test_a_status_message_is_not_replaced_by_loading_progress_at_once(self):
        # Switching profile, "Global's tabs are kept… (Ctrl+Shift+1)" went in
        # an instant under New Tab's "Loading… 0%": a message that tells the
        # person something stays a few seconds; progress and "Ready" wait.
        from unittest.mock import patch

        from browser.window import page_events_part

        window = self.window()
        window.show()
        tab = window.tabs[window.current_tab_index]
        said = "Global's 3 tabs are kept for this window: switch back (Ctrl+Shift+1)"
        window.status_bar.showMessage(said, 8000)
        window._on_load_progress(tab, 0)
        window._on_load_progress(tab, 40)
        self.assertEqual(window.status_bar.currentMessage(), said)
        later = (
            page_events_part.monotonic() + page_events_part.STATUS_TELL_MS / 1000 + 1
        )
        with patch.object(page_events_part, "monotonic", return_value=later):
            window._on_load_progress(tab, 60)
        self.assertEqual(window.status_bar.currentMessage(), "Loading… 60%")
        # Progress never holds up progress.
        window._on_load_progress(tab, 80)
        self.assertEqual(window.status_bar.currentMessage(), "Loading… 80%")

    def test_a_new_window_starts_on_todays_defaults(self):
        window = self.window()
        self.assertEqual(
            self._menu_titles(window), [MENU_LABELS[name] for name in MENU_ITEMS]
        )
        self.assertEqual(window.layout_preferences.visible_toolbar, list(TOOLBAR_ITEMS))
        self.assertEqual(window.address_bar.hidden_toolbar, [])

    def test_a_saved_layout_is_applied_when_the_window_opens(self):
        preferences = LayoutPreferences()
        preferences.set_toolbar(TOOLBAR_ITEMS, ["passwords", "zoom"])
        preferences.set_menu_order(
            ["agents", "tabs", "general", "profile", "view", "cookies"]
        )
        preferences.set_density("compact")
        self.config.set("layout", preferences.to_dict())

        window = self.window()
        self.assertEqual(
            self._menu_titles(window),
            ["Agents", "Tabs", "Tools", "Profile", "View", "Bookmarks and history"],
        )
        self.assertEqual(window.address_bar.hidden_toolbar, ["passwords", "zoom"])
        self.assertEqual(window.address_bar.density, "compact")
        self.assertEqual(window.tab_bar.density, "compact")

    def test_menus_keep_everyday_items_and_tuck_the_rest_away(self):
        window = self.window()
        # Tools: 20 since Bitwarden, Sync, Dictation and Search Keywords left
        # More Tools (buried there: power review, round 10); its panel in
        # the ☰ menu leaves out the four the ☰ menu shows itself (16).
        for name, most in (("general", 20), ("view", 24), ("tabs", 18)):
            menu = window._layout_menus[name]
            items = [a for a in menu.actions() if not a.isSeparator() and a.isVisible()]
            self.assertLessEqual(len(items), most, name)
        # Tools (not "General", the name of a Settings page too) has what
        # power users reach for directly, two levels from ☰, not three.
        tools = window._layout_menus["general"]
        self.assertEqual(tools.title(), "Tools")
        from browser.menus.menu_layout import label

        texts = [label(a) for a in tools.actions()]
        for item in ("User scripts & styles…", "Ad blocking…", "Website permissions…"):
            self.assertIn(item, texts)
        view = {a.text(): a for a in window._layout_menus["view"].actions()}
        advanced = view["Advanced"].menu()
        source = next(a for a in advanced.actions() if a.text() == "View page source")
        # Tucked away, still a shortcut and still in the command palette.
        self.assertIn(source, window.actions())
        self.assertEqual(source.shortcut().toString(), "Ctrl+U")
        from browser.menus.command_palette import menu_commands

        found = {
            (path, text) for path, text, _action in menu_commands(window._layout_menus)
        }
        self.assertIn(("View › Advanced", "View page source"), found)

    def test_page_bars_share_the_toolbars_look(self):
        window = self.window()
        colors = window.address_bar.colors
        bars = (
            window.password_assistant.bar,
            window.passkey_bar,
            window.store_bar,
            window.page_access_bar,
        )
        for bar in bars:
            sheet = bar.styleSheet()
            self.assertIn(colors["toolbar"], sheet)
            self.assertIn('QPushButton[primary="true"]', sheet)
            self.assertIn(colors["accent"], sheet)

    def test_hiding_toolbar_buttons_leaves_settings_and_reset_reachable(self):
        window = self.window()
        preferences = window.layout_preferences
        preferences.set_toolbar(TOOLBAR_ITEMS, list(TOOLBAR_ITEMS))
        window.apply_layout(preferences)

        general = window._layout_menus["general"]
        view = window._layout_menus["view"]
        # Tools and its sub-menus (Layout Settings is under Tools → Customize).
        general_titles = [action.text() for action in general.actions()] + [
            inner.text()
            for action in general.actions()
            if action.menu() is not None
            for inner in action.menu().actions()
        ]
        view_titles = [action.text() for action in view.actions()]
        self.assertIn("Settings…", general_titles)
        self.assertIn("Layout settings…", general_titles)
        self.assertIn("Reset layout", view_titles)
        # Hidden buttons keep a menu route to the same action.
        tabs_titles = [
            action.text() for action in window._layout_menus["tabs"].actions()
        ]
        self.assertIn("Home", tabs_titles)
        self.assertIn("Reload", tabs_titles)

    def test_home_from_the_menu_still_navigates_with_the_button_hidden(self):
        window = self.window()
        preferences = window.layout_preferences
        preferences.set_toolbar(TOOLBAR_ITEMS, ["home"])
        window.apply_layout(preferences)
        with unittest.mock.patch.object(window, "_navigate_to_url") as navigate:
            window._go_home()
        navigate.assert_called_once_with(self.config.get("home_page"))

    def test_reset_layout_restores_defaults_and_saves_them(self):
        window = self.window()
        preferences = window.layout_preferences
        preferences.set_density("compact")
        preferences.set_sidebar("left", 260)
        window.apply_layout(preferences)

        window.reset_layout()
        self.assertEqual(window.layout_preferences.density, "comfortable")
        self.assertEqual(window.layout_preferences.sidebar_side, "right")
        self.assertEqual(window.layout_preferences.sidebar_width, 320)
        stored = LayoutPreferences(self.config.get("layout"))
        self.assertEqual(stored.density, "comfortable")
        self.assertEqual(stored.sidebar_side, "right")

    def test_reset_layout_keeps_saved_named_layouts(self):
        window = self.window()
        preferences = window.layout_preferences
        preferences.set_density("compact")
        preferences.save_named("Compact")
        self.registry.commit_layout(preferences)
        window.reset_layout()
        self.assertEqual(window.layout_preferences.named_layouts, ["Compact"])
        self.assertTrue(window.layout_preferences.apply_named("Compact"))
        self.assertEqual(window.layout_preferences.density, "compact")

    def test_style_saves_the_edited_layout(self):
        window = self.window()
        page = self.style(window)
        self.save(page, "$('layout-density').value = 'compact'; $('show-back').click()")
        self.assertEqual(window.address_bar.density, "compact")
        stored = LayoutPreferences(self.config.get("layout"))
        self.assertEqual(stored.density, "compact")
        self.assertEqual(stored.hidden_toolbar, ["back"])
        # Buttons and menus move with ↑ and ↓ on their handles; the sidebar
        # takes a side.
        up = "new KeyboardEvent('keydown', {key: 'ArrowUp', bubbles: true})"
        self.save(
            page,
            f"document.querySelector('[data-row=toolbar-home] .drag-handle')"
            f".dispatchEvent({up}); document.querySelector('[data-row=menu-agents]"
            f" .drag-handle').dispatchEvent({up}); $('sidebar-side').value = 'left';"
            " $('sidebar-side').dispatchEvent(new Event('change'))",
        )
        stored = LayoutPreferences(self.config.get("layout"))
        order = stored.toolbar_order
        self.assertLess(order.index("home"), order.index("reload"))
        self.assertEqual(stored.menu_order[-2:], ["agents", "cookies"])
        self.assertEqual(window.layout_preferences.sidebar_side, "left")

    def test_the_layout_is_saved_as_you_change_it(self):
        # Style's Save, when the rest of Settings saves at once, read as
        # saved when it wasn't (power, rounds 11 and 12): a change is saved
        # at once, and the page never says it is unsaved.
        window = self.window()
        page = self.style(window)
        self.value(
            page, "$('layout-density').value = 'compact'; $('show-back').click(); true"
        )
        self.wait_for(lambda: window.address_bar.density == "compact")
        stored = LayoutPreferences(self.config.get("layout"))
        self.assertEqual(stored.hidden_toolbar, ["back"])
        self.assertTrue(self.value(page, "$('dirty').hidden"))
        # A move with ↑ keeps the keyboard on its handle as it is saved.
        up = "[data-row=toolbar-home] .drag-handle"
        self.value(page, f"document.querySelector('{up}').focus(); true")
        self.value(
            page,
            f"document.querySelector('{up}').dispatchEvent(new KeyboardEvent("
            "'keydown', {key: 'ArrowUp', bubbles: true})); true",
        )
        self.wait_for(
            lambda: (
                LayoutPreferences(self.config.get("layout")).toolbar_order.index("home")
                < LayoutPreferences(self.config.get("layout")).toolbar_order.index(
                    "reload"
                )
            )
        )
        self.wait_for(
            lambda: self.value(
                page,
                "!!document.activeElement.closest('[data-row]') &&"
                " document.activeElement.closest('[data-row]').dataset.row"
                " === 'toolbar-home'",
            )
        )

    def test_rows_move_by_dragging_their_handle(self):
        # Design reviews (2026-12-02): 24 px ↑ and ↓ buttons were fiddly. A
        # handle on each row: drag it (or press ↑ or ↓ on it).
        window = self.window()
        page = self.style(window)
        self.assertEqual(
            self.value(page, "document.querySelectorAll('.moves').length"), 0
        )
        handle = "document.querySelector('[data-row=toolbar-home] .drag-handle')"
        self.assertEqual(
            self.value(page, f"{handle}.getAttribute('aria-label')"), "Move Home"
        )
        # Drag Home above the first row.
        self.value(
            page,
            f"(() => {{ const h = {handle}; const top = h.closest('ol')"
            ".firstElementChild.getBoundingClientRect().top;"
            " const at = (type, y) => h.dispatchEvent(new PointerEvent(type,"
            " {bubbles: true, button: 0, pointerId: 7, clientY: y}));"
            " at('pointerdown', h.getBoundingClientRect().top);"
            " at('pointermove', top + 1); at('pointerup', top + 1); return true; })()",
        )
        self.wait_for(
            lambda: (
                LayoutPreferences(self.config.get("layout")).toolbar_order[0] == "home"
            )
        )
        self.assertEqual(
            self.value(page, "document.querySelector('#toolbar-list li').dataset.row"),
            "toolbar-home",
        )

    def test_the_agent_sidebar_docks_to_the_configured_side(self):
        window = self.window()
        preferences = window.layout_preferences
        preferences.set_sidebar("left", 260)
        window.apply_layout(preferences)
        self.assertEqual(
            window._sidebar_dock_area(), Qt.DockWidgetArea.LeftDockWidgetArea
        )

        window._toggle_agent_sidebar(True)
        self.assertIsNotNone(window.agent_sidebar)
        self.assertEqual(
            window.dockWidgetArea(window.agent_sidebar),
            Qt.DockWidgetArea.LeftDockWidgetArea,
        )

        preferences.set_sidebar("right", 400)
        window.apply_layout(preferences)
        self.assertEqual(
            window.dockWidgetArea(window.agent_sidebar),
            Qt.DockWidgetArea.RightDockWidgetArea,
        )

    def test_the_sidebar_opens_below_the_tab_strip_which_keeps_its_width(self):
        # Docked beside the whole window, the sidebar squeezed ten tabs to
        # stubs ("The…") and scrolled the first ones away. As Chrome's side
        # panel, it sits below the tab strip, toolbar and bars instead.
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        window = self.window()
        window.resize(1280, 800)
        window.show()
        QTest.qWait(50)
        strip, toolbar = window.tab_bar.width(), window.address_bar.width()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        pages = window.content_area
        for _ in range(100):
            if sidebar.isVisible() and pages.width() < 1100:
                break
            QTest.qWait(20)
        self.assertTrue(sidebar.isVisible())
        self.assertEqual(window.tab_bar.width(), strip)
        self.assertEqual(window.address_bar.width(), toolbar)
        below = window.address_bar.mapTo(window, QPoint(0, window.address_bar.height()))
        self.assertGreaterEqual(sidebar.mapTo(window, QPoint()).y(), below.y())
        # The pages narrow beside it, and popups keep to them.
        area = window.page_area()
        self.assertIs(area, pages)
        self.assertLessEqual(
            area.mapTo(window, QPoint(area.width(), 0)).x(),
            sidebar.mapTo(window, QPoint()).x(),
        )
        self.assertEqual(
            window.dockWidgetArea(sidebar), Qt.DockWidgetArea.RightDockWidgetArea
        )

    def test_a_layout_change_does_not_touch_browser_or_library_authority(self):
        window = self.window()
        registry = window.profile_manager.registry
        before = dict(registry.agent_context())
        self.assertTrue(window.file_library_action.isEnabled())

        preferences = window.layout_preferences
        preferences.set_sidebar("left", 260)
        preferences.set_density("compact")
        preferences.set_toolbar(TOOLBAR_ITEMS, ["passwords"])
        window.apply_layout(preferences)

        self.assertEqual(registry.agent_context(), before)
        task = registry.tasks.store.create("Synthetic layout authority check")
        self.assertEqual(registry.tasks.store.grants(task.task_id), [])
        self.assertTrue(window.file_library_action.isEnabled())
        # Private browsing still hides the library entry point.
        window._switch_to_profile("search")
        self.assertFalse(window.file_library_action.isEnabled())

    def test_a_malformed_layout_never_blocks_startup(self):
        self.config.set("layout", {"version": "one", "named": ["not", "a", "dict"]})
        window = self.window()
        self.assertEqual(
            self._menu_titles(window), [MENU_LABELS[name] for name in MENU_ITEMS]
        )
        self.assertEqual(window.layout_preferences.density, "comfortable")
        self.assertEqual(window.layout_preferences.named_layouts, [])

    def test_save_from_second_window_preserves_first_windows_named_layout(self):
        first, second = self.window(), self.window()
        page = self.style(first)
        self.save(
            page,
            "$('sidebar-side').value = 'left';"
            " $('sidebar-side').dispatchEvent(new Event('change'))",
        )
        self.named(page, "save", "Shared layout")
        self.assertEqual(second.layout_preferences.sidebar_side, "left")
        other = self.style(second)
        self.assertEqual(self.value(other, "state.layout.named"), ["Shared layout"])
        self.save(other, "$('layout-density').value = 'compact'")
        stored = LayoutPreferences(self.config.get("layout"))
        self.assertEqual(stored.sidebar_side, "left")
        self.assertEqual(stored.named_layouts, ["Shared layout"])
        self.assertEqual(first.layout_preferences.density, "compact")

    def test_a_saved_layout_is_used_at_once_and_fills_the_form(self):
        window = self.window()
        source = LayoutPreferences()
        source.set_density("compact")
        source.set_toolbar(TOOLBAR_ITEMS, ["passwords"])
        source.save_named("Compact")
        source.reset()
        self.registry.commit_layout(source)
        page = self.style(window)
        self.named(page, "use", "Compact")
        self.assertEqual(window.layout_preferences.density, "compact")
        self.wait_for(lambda: not self.value(page, "$('show-passwords').checked"))
        self.assertEqual(self.value(page, "$('layout-density').value"), "compact")
        # A name that can't be used says so and changes nothing.
        self.named(page, "save", "Bad\x07name")
        self.assertIn("can't be used", page.error)
        self.named(page, "delete", "Compact")
        self.assertEqual(window.layout_preferences.named_layouts, [])
        self.assertEqual(window.layout_preferences.density, "compact")

    def test_style_edits_quick_action_panels(self):
        window = self.window()
        page = self.style(window)
        self.value(page, "$('add-panel').click(); $('add-panel').click(); true")
        # Two at most.
        self.assertTrue(self.value(page, "$('add-panel').disabled"))
        # One to eight actions: unticking them all leaves the last one.
        kept = self.value(
            page,
            "[...document.querySelectorAll('#panel-list fieldset:first-child"
            " input[type=checkbox]')].forEach(b => b.checked && b.click());"
            " layoutEdit.panels[0].actions",
        )
        self.assertEqual(len(kept), 1)
        self.save(
            page,
            "$('panel-title-0').value = 'Daily tools';"
            " $('panel-title-0').dispatchEvent(new Event('input'));"
            " document.querySelector('#panel-list fieldset:last-child > button')"
            ".click()",
        )
        stored = LayoutPreferences(self.config.get("layout")).panels
        self.assertEqual([p["title"] for p in stored], ["Daily tools"])
        self.assertEqual(stored[0]["actions"], kept)
        self.assertEqual([p.panel_id for p in window._layout_panels], [stored[0]["id"]])
        # Saved again, the panel keeps its id.
        self.save(page, "$('layout-density').value = 'compact'")
        self.assertEqual(
            LayoutPreferences(self.config.get("layout")).panels[0]["id"],
            stored[0]["id"],
        )

    def test_concurrent_unrelated_commit_merges_and_conflict_does_not_overwrite(self):
        window = self.window()
        page = self.style(window)
        width = (
            "$('sidebar-width').value = '{}';"
            " $('sidebar-width').dispatchEvent(new Event('input'))"
        )
        self.value(page, width.format(400) + "; true")
        external = LayoutPreferences(self.config.get("layout"))
        external.save_named("Other window")
        external.set_menu_order(["agents", *MENU_ITEMS[:-1]])
        self.registry.commit_layout(external)
        self.save(page)
        self.assertEqual(window.layout_preferences.named_layouts, ["Other window"])
        self.assertEqual(window.layout_preferences.sidebar_width, 400)
        # The other window's menu order stays: only what you changed is saved.
        self.assertEqual(window.layout_preferences.menu_order[0], "agents")
        self.value(page, width.format(500) + "; true")
        external = LayoutPreferences(self.config.get("layout"))
        external.set_sidebar("right", 600)
        self.registry.commit_layout(external)
        self.save(page)
        self.assertIn("Another window changed", page.error)
        self.assertEqual(window.layout_preferences.sidebar_width, 600)
        self.assertEqual(window.layout_preferences.named_layouts, ["Other window"])

    def test_reset_propagates_to_all_windows_and_retains_presets(self):
        first, second = self.window(), self.window()
        preferences = LayoutPreferences()
        preferences.set_density("compact")
        preferences.save_named("Compact")
        self.registry.commit_layout(preferences)
        second.reset_layout()
        self.assertEqual(first.layout_preferences.density, "comfortable")
        self.assertEqual(first.layout_preferences.named_layouts, ["Compact"])

    def test_the_sidebar_keeps_the_width_its_edge_is_dragged_to(self):
        # Dragged wider, the agent sidebar came back at 320 px in a new
        # window and after a restart (roadmap, round 18): its width is kept
        # in the layout, as Chrome keeps its side panel's.
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from browser.look.layout_preferences import preferences_from_config

        window = self.window()
        window.resize(1280, 800)
        window.show()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        self.wait_for(lambda: sidebar.isVisible() and sidebar.width() == 320)
        QTest.qWait(300)  # Laid out.
        # Its edge: the docks' separator just left of it.
        host = window.dock_host
        left = sidebar.geometry().left()
        edge = next(
            x for x in range(left - 1, left - 12, -1) if not host.childAt(x, 300)
        )
        QTest.mousePress(host, Qt.MouseButton.LeftButton, pos=QPoint(edge, 300))
        for step in range(1, 4):  # Dragged, as a hand does, over a moment.
            QTest.mouseMove(host, QPoint(edge - 30 * step, 300))
            QTest.qWait(30)
        QTest.mouseRelease(host, Qt.MouseButton.LeftButton, pos=QPoint(edge - 90, 300))
        self.wait_for(
            lambda: preferences_from_config(window.config).sidebar_width != 320
        )
        width = sidebar.width()
        self.assertGreater(width, 380)
        self.assertEqual(preferences_from_config(window.config).sidebar_width, width)
        self.assertEqual(window.layout_preferences.sidebar_width, width)
        # Not a layout change of its own: Recover previous layout keeps the
        # one before your last change in Style.
        self.assertIsNone(window.config.get("layout_previous"))
        # A new window (and Steed after a restart) opens it so wide.
        other = self.window()
        other.resize(1280, 800)
        other.show()
        other._toggle_agent_sidebar(True)
        self.wait_for(lambda: other.agent_sidebar.isVisible())
        self.wait_for(lambda: other.agent_sidebar.width() == width)

    def test_the_sidebar_has_a_grip_to_drag_or_reach_from_the_keyboard(self):
        # Its edge had no grip to see, and nothing the keyboard could reach
        # (roadmap, round 18): a grip on its inner edge, as Chrome's side
        # panel has, dragged or moved with the arrow keys.
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        from browser.look.layout_preferences import preferences_from_config

        window = self.window()
        window.resize(1280, 800)
        window.show()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        self.wait_for(lambda: sidebar.isVisible() and sidebar.width() == 320)
        QTest.qWait(300)
        grip = sidebar.grip
        # On its inner edge: the left of a sidebar on the right.
        self.assertTrue(grip.isVisible())
        self.assertLess(
            grip.mapTo(sidebar, QPoint()).x(),
            sidebar.surface.mapTo(sidebar, QPoint()).x(),
        )
        # It shows: a pill in its middle, not a bare strip.
        image = grip.grab().toImage()
        middle = image.pixelColor(image.width() // 2, image.height() // 2)
        top = image.pixelColor(image.width() // 2, 2)
        self.assertNotEqual(middle.name(), top.name())
        # Named for screen readers; Tab reaches it.
        self.assertEqual(grip.accessibleName(), "Agent sidebar width")
        self.assertEqual(grip.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        # The keyboard: ← widens a sidebar on the right (Shift: further), →
        # narrows it, Home is the narrowest; what it is left at is kept.
        grip.setFocus()
        QTest.keyClick(grip, Qt.Key.Key_Left)
        self.wait_for(lambda: sidebar.width() == 336)
        QTest.keyClick(grip, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
        self.wait_for(lambda: sidebar.width() == 400)
        QTest.keyClick(grip, Qt.Key.Key_Right)
        self.wait_for(lambda: sidebar.width() == 384)
        self.wait_for(
            lambda: preferences_from_config(window.config).sidebar_width == 384
        )
        QTest.keyClick(grip, Qt.Key.Key_Home)
        self.wait_for(lambda: sidebar.width() == 300)
        # The pointer: dragged 60 px to the left, 60 px wider, and kept.
        start = grip.mapToGlobal(grip.rect().center())
        QTest.mousePress(grip, Qt.MouseButton.LeftButton, pos=grip.rect().center())
        for step in range(1, 4):
            QTest.mouseMove(grip, grip.mapFromGlobal(start - QPoint(20 * step, 0)))
            QTest.qWait(30)
        QTest.mouseRelease(
            grip,
            Qt.MouseButton.LeftButton,
            pos=grip.mapFromGlobal(start - QPoint(60, 0)),
        )
        self.wait_for(lambda: sidebar.width() == 360)
        self.wait_for(
            lambda: preferences_from_config(window.config).sidebar_width == 360
        )
        # Docked on the left, it is on its right edge, and → widens it.
        preferences = window.layout_preferences
        preferences.set_sidebar("left", 360)
        window.apply_layout(preferences)
        self.wait_for(
            lambda: (
                grip.mapTo(sidebar, QPoint()).x()
                > sidebar.surface.mapTo(sidebar, QPoint()).x()
            )
        )
        grip.setFocus()
        QTest.keyClick(grip, Qt.Key.Key_Right)
        self.wait_for(lambda: sidebar.width() == 376)
        # As a tab it has no edge to drag.
        window._open_agent_tab()
        self.wait_for(lambda: not grip.isVisible())

    def test_tab_reaches_the_sidebars_grip_between_the_page_and_the_sidebar(self):
        # Shift+Tab from the sidebar's first control went to the page's last
        # link, and Tab from that link straight to the sidebar: the grip was
        # only reached past the sidebar's last control (walk, round 19). It
        # sits between the page and the sidebar in the window's Tab order.
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QApplication

        from browser import webengine

        window = self.window()
        window.resize(1280, 800)
        window.show()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        grip = sidebar.grip
        self.wait_for(lambda: sidebar.surface.ready and grip.isVisible())
        tab = window.tabs[window.current_tab_index]
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            "<title>Links</title><a id=first href='#one'>first</a>"
            " <a id=last href='#two'>last</a>"
        )
        self.wait_for(lambda: loaded)

        def run(page, script):
            found = []
            webengine.run_script(page, script, found.append, world=webengine.PAGE_WORLD)
            self.wait_for(lambda: found)
            return found[0]

        def active(page):
            return run(page, "document.activeElement && document.activeElement.id")

        def key(name, shift=False):
            modifiers = (
                Qt.KeyboardModifier.ShiftModifier
                if shift
                else Qt.KeyboardModifier.NoModifier
            )
            QTest.keyClick(QApplication.focusWidget(), name, modifiers)

        def sidebar_has_keyboard():
            focus = QApplication.focusWidget()
            return focus is not None and sidebar.surface.view.isAncestorOf(focus)

        # Tab from the page's last link: the grip.
        tab.setFocus()
        run(tab.page(), "document.getElementById('last').focus(); true")
        self.wait_for(lambda: active(tab.page()) == "last")
        key(Qt.Key.Key_Tab)
        self.wait_for(lambda: QApplication.focusWidget() is grip)
        # Tab from the grip: the sidebar's first control.
        key(Qt.Key.Key_Tab)
        self.wait_for(sidebar_has_keyboard)
        first = run(
            sidebar.surface.page,
            "(() => { const all = [...document.querySelectorAll('button, a[href],"
            " input, select, textarea, [tabindex]')].filter(e => e.tabIndex >= 0"
            " && !e.disabled && e.offsetParent); return all[0] &&"
            " all[0] === document.activeElement; })()",
        )
        self.assertTrue(first)
        # Shift+Tab back: the grip, then the page's last link.
        key(Qt.Key.Key_Tab, shift=True)
        self.wait_for(lambda: QApplication.focusWidget() is grip)
        key(Qt.Key.Key_Tab, shift=True)
        self.wait_for(lambda: active(tab.page()) == "last")
        focus = QApplication.focusWidget()
        self.assertTrue(focus is tab or tab.isAncestorOf(focus))

        # It is only between the two: Shift+Tab past the page's first link,
        # or Tab past the sidebar's last control, goes on past it.
        def leaves(view):
            focus = QApplication.focusWidget()
            return (
                focus is not None and focus is not view and not view.isAncestorOf(focus)
            )

        run(tab.page(), "document.getElementById('first').focus(); true")
        self.wait_for(lambda: active(tab.page()) == "first")
        key(Qt.Key.Key_Tab, shift=True)
        self.wait_for(lambda: leaves(tab))
        self.assertIsNot(QApplication.focusWidget(), grip)
        grip.setFocus()
        self.wait_for(lambda: QApplication.focusWidget() is grip)
        key(Qt.Key.Key_Tab)  # Into the sidebar from the grip…
        self.wait_for(sidebar_has_keyboard)
        for _ in range(40):  # …and on through its controls, and out.
            key(Qt.Key.Key_Tab)
            QTest.qWait(50)
            if not sidebar_has_keyboard():
                break
        self.wait_for(lambda: leaves(sidebar.surface.view))
        self.assertIsNot(QApplication.focusWidget(), grip)

    def test_populated_sidebar_honors_bounds_and_survives_tab_presentation(self):
        window = self.window()
        window.show()
        preferences = LayoutPreferences()
        preferences.set_sidebar("left", 260)
        self.registry.commit_layout(preferences)
        window._toggle_agent_sidebar(True)
        self.app.processEvents()
        self.assertEqual(window.agent_sidebar.width(), 300)
        window._open_agent_tab()
        preferences.set_sidebar("right", 400)
        self.registry.commit_layout(preferences)
        window._toggle_agent_sidebar(True)
        self.app.processEvents()
        self.assertEqual(window.agent_sidebar.width(), 400)
        self.assertEqual(
            window.dockWidgetArea(window.agent_sidebar),
            Qt.DockWidgetArea.RightDockWidgetArea,
        )


if __name__ == "__main__":
    unittest.main()
