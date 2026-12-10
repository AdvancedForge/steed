"""Group colours and saved groups: save and close, reopen, delete."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.tabs.tab_manager import GROUP_COLORS, TabManager
from browser.tabs.tab_strip import GROUP_COLORS as AUTOMATIC
from browser.tabs.tab_strip import group_palette
from browser.window.browser_window import BrowserWindow


class PaletteTests(unittest.TestCase):
    def test_chosen_colours_win_and_the_rest_are_automatic(self):
        records = [{"group": name} for name in ("Work", "Fun", "Work", None, "News")]
        colors = group_palette(records, {"Fun": "#e5484d"})
        self.assertEqual(colors["Fun"], "#e5484d")
        self.assertEqual(colors["Work"], AUTOMATIC[0])
        self.assertEqual(colors["News"], AUTOMATIC[1])

    def test_a_colour_of_your_own_stands_out_from_the_strip(self):
        # Your own colour is moved, keeping its hue, until it stands out from
        # what the strip shows behind it (3:1 for its dot and edge; 4.5:1
        # where it colours the tabs' text); the nine stay as they are.
        from browser.look.contrast import TEXT, contrast

        records = [{"group": "Work"}, {"group": "Fun"}]
        dark = ["#202124"]
        chosen = {"Work": "#202125", "Fun": GROUP_COLORS["grey"]}
        shown = group_palette(records, chosen, against=dark)
        self.assertGreaterEqual(contrast(shown["Work"], dark[0]), 3)
        self.assertEqual(shown["Fun"], GROUP_COLORS["grey"])
        text = group_palette(records, chosen, against=dark, ratio=TEXT)
        self.assertGreaterEqual(contrast(text["Work"], dark[0]), TEXT)
        # Already clear of the strip, or nothing known behind it: as chosen.
        self.assertEqual(
            group_palette(records, {"Work": "#ff00aa"}, against=dark)["Work"], "#ff00aa"
        )
        self.assertEqual(group_palette(records, chosen)["Work"], "#202125")

    def test_the_first_automatic_colour_is_the_browsers_accent(self):
        # A first group was a flat blue whatever the theme (everyday review).
        records = [{"group": name} for name in ("Work", "News")]
        colors = group_palette(records, {}, accent="#b5651d")
        self.assertEqual(colors, {"Work": "#b5651d", "News": AUTOMATIC[1]})
        self.assertEqual(group_palette(records, {}, accent="red")["Work"], AUTOMATIC[0])


class GroupTests(unittest.TestCase):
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

    def grouped(self, name, urls):
        tabs = []
        for url in urls:
            tab = self.window._new_tab(url=url, return_tab=True)
            self.window._set_tab_group_existing(self.window.tabs.index(tab), name)
            tabs.append(tab)
        return self.window.tab_manager.ensure_group(name), tabs

    def test_a_new_tab_never_splits_a_group(self):
        window = self.window
        group, (first, second) = self.grouped(
            "Browsers & Linux", ["https://example.org/a", "https://example.org/b"]
        )
        window._switch_tab(window.tabs.index(first))
        # Bookmarks (Ctrl+Shift+O) from the group's first tab opens after the
        # group, outside it: it used to land inside and split it in two.
        page = window._open_management("bookmarks")
        self.assertEqual(window.tabs.index(page), window.tabs.index(second) + 1)
        self.assertIsNone(page.group_id)
        # A web page opened beside a grouped tab joins the group instead.
        window._switch_tab(window.tabs.index(first))
        tab = window._new_tab(url="https://example.org/c", return_tab=True)
        self.assertEqual(tab.group_id, group.group_id)
        members = [i for i, t in enumerate(window.tabs) if t.group_id == group.group_id]
        self.assertEqual(members, list(range(members[0], members[-1] + 1)))
        self.assertEqual(len(members), 3)

    def test_folding_a_group_hides_all_its_tabs_as_in_chrome(self):
        # Everyday review, round 12: clicking a group's chip only showed
        # "1 tab ▸"; the group's first tab stayed in the strip, so a group of
        # one did not fold at all.
        window = self.window
        strip = window.tab_bar
        group, (member,) = self.grouped("News", ["about:blank"])
        after = window._new_tab(url="about:blank", return_tab=True)
        window._switch_tab(window.tabs.index(member))
        strip.group_toggle_requested.emit("News")  # A click on its chip.
        self.assertTrue(group.collapsed)
        self.assertFalse(strip.is_tab_visible(window.tabs.index(member)))
        # The tab in front was in it: the next tab after the group shows.
        self.assertIs(window.tabs[window.current_tab_index], after)
        self.assertIn("News", strip.records_groups())  # Its chip stays.
        # Clicked again, it opens.
        strip.group_toggle_requested.emit("News")
        self.assertFalse(group.collapsed)
        self.assertTrue(strip.is_tab_visible(window.tabs.index(member)))
        # Chosen another way while folded (tab search, Ctrl+1…): it opens.
        window.toggle_group(group.group_id)
        window._switch_tab(window.tabs.index(member))
        self.assertFalse(group.collapsed)
        self.assertTrue(strip.is_tab_visible(window.tabs.index(member)))
        # Every tab in the group: folding it opens a new tab to show.
        for tab in list(window.tabs):
            if tab is not member:
                window._set_tab_group_existing(window.tabs.index(tab), "News")
        count = len(window.tabs)
        window.toggle_group(group.group_id)
        self.assertEqual(len(window.tabs), count + 1)
        shown = [i for i in range(len(window.tabs)) if strip.is_tab_visible(i)]
        self.assertEqual(shown, [window.current_tab_index])
        self.assertIsNone(window.tabs[window.current_tab_index].group_id)

    def test_a_new_group_is_named_and_coloured_from_the_tab_in_one_box(self):
        # Everyday review, round 8: the first group took right-click → Add Tab
        # to Group → New Group… → a name box with no colour.
        from PyQt6.QtWidgets import QDialog

        from browser.surfaces.html_dialog import HtmlDialog

        window = self.window
        tab = window._new_tab(url="about:blank", return_tab=True)
        index = window.tabs.index(tab)

        def menu_of(i):
            with patch.object(window, "_show_html_menu") as shown:
                window._show_tab_menu(i, QPoint(10, 10))
            return shown.call_args.args[0]

        def visible(menu):
            return [a.text() for a in menu.actions() if a.isVisible() and a.text()]

        shown = visible(menu_of(index))
        self.assertIn("Add tab to new group…", shown)
        self.assertNotIn("Add tab to group", shown)  # No groups to add it to yet.
        answers = []

        def answer(host):
            box = host.source
            # One box: a name and a colour, Automatic to begin with.
            answers.append((box.name.text(), box.color.currentData()))
            box.name.setText(answers[0][0] and "Ignored" or "Headphones")
            box.color.setCurrentIndex(box.color.findData("green"))
            return QDialog.DialogCode.Accepted

        with patch.object(HtmlDialog, "exec", answer):
            next(
                a
                for a in menu_of(index).actions()
                if a.text() == "Add tab to new group…"
            ).trigger()
        self.assertEqual(answers, [("", "")])
        self.assertEqual(tab.group, "Headphones")
        group = window.tab_manager.ensure_group("Headphones")
        self.assertEqual(group.color, "green")
        self.assertEqual(
            window.tab_bar.group_colors, {"Headphones": GROUP_COLORS["green"]}
        )
        # With a group, the tab menu offers it too.
        other = window._new_tab(url="about:blank", return_tab=True)
        self.assertIn("Add tab to group", visible(menu_of(window.tabs.index(other))))
        # Left unnamed, a new group is a group all the same.
        with patch.object(HtmlDialog, "exec", lambda host: QDialog.DialogCode.Accepted):
            window._handle_group_rename_request(window.tabs.index(other), new=True)
        self.assertEqual(other.group, "Group")

    def test_the_group_name_box_opens_at_its_tab(self):
        # It opened where the menu was clicked, sized for a settings page:
        # off to one side, half over the agent sidebar.
        from browser.surfaces.html_dialog import HtmlDialog

        window = self.window
        tab = window._new_tab(url="about:blank", return_tab=True)
        index = window.tabs.index(tab)
        strip = window.tab_bar
        clicked = strip.mapToGlobal(QPoint(200, strip.height() // 2))
        with patch.object(window, "_show_html_menu"):
            window._show_tab_menu(index, clicked)
        placed = []

        def shown(host):
            placed.append(host.geometry())
            return 0  # Cancel.

        with patch.object(HtmlDialog, "exec", shown):
            window._handle_group_rename_request(index)
        (box,) = placed
        self.assertEqual(box.width(), 420)
        self.assertEqual(box.left(), clicked.x() - 40)
        self.assertEqual(
            box.top(), strip.mapToGlobal(QPoint(0, strip.height())).y() + 4
        )
        self.assertIsNone(tab.group_id)

    def test_the_group_name_box_keeps_off_a_panel_beside_the_page(self):
        # For a tab at the right it ran on over the agent sidebar.
        from browser.surfaces.html_dialog import HtmlDialog

        window = self.window
        # The page area ends well before the screen does (a sidebar docked
        # beside it, or a narrower window): the box keeps to the page area.
        screen = window.screen().availableGeometry()
        size = window.size()
        self.addCleanup(window.resize, size)
        window.resize(max(640, screen.width() - 400), size.height())
        window.move(screen.left(), window.y())
        QCoreApplication.processEvents()
        tab = window._new_tab(url="about:blank", return_tab=True)
        index = window.tabs.index(tab)
        strip, area = window.tab_bar, window.tab_container
        right = area.mapToGlobal(QPoint(area.width(), 0)).x()
        clicked = QPoint(right - 60, strip.mapToGlobal(QPoint(0, 0)).y() + 10)
        with patch.object(window, "_show_html_menu"):
            window._show_tab_menu(index, clicked)
        placed = []

        def shown(host):
            placed.append(host.geometry())
            return 0  # Cancel.

        with patch.object(HtmlDialog, "exec", shown):
            window._handle_group_rename_request(index)
        (box,) = placed
        self.assertEqual(box.width(), 420)
        self.assertLessEqual(box.right(), right, (screen, window.geometry()))

    def test_colours_are_shown_and_kept(self):
        group, _ = self.grouped("Work", ["https://example.org/a"])
        self.window.set_group_color(group.group_id, "red")
        self.assertEqual(
            self.window.tab_bar.group_colors, {"Work": GROUP_COLORS["red"]}
        )
        self.window.set_group_color(group.group_id, "chartreuse")
        self.assertEqual(group.color, "red")
        stored = json.loads(self.window.tab_manager.groups_file.read_text())
        self.assertEqual(stored[0]["color"], "red")
        again = TabManager(self.window.tab_manager.profile_dir)
        self.assertEqual(again.groups[group.group_id].color, "red")
        self.window.set_group_color(group.group_id, "")
        self.assertEqual(self.window.tab_bar.group_colors, {})

    def test_a_colour_of_your_own(self):
        # Beyond the nine, any colour (as a container takes one, round 18):
        # the group menu's Colour ▸ Your own colour…, or the group box.
        from PyQt6.QtWidgets import QDialog

        from browser.surfaces.html_dialog import HtmlDialog

        window = self.window
        group, tabs = self.grouped("Work", ["https://example.org/a"])
        window.set_group_color(group.group_id, "#12AB34")
        self.assertEqual(group.color, "#12ab34")
        self.assertEqual(window.tab_bar.group_colors, {"Work": "#12ab34"})
        stored = json.loads(window.tab_manager.groups_file.read_text())
        self.assertEqual(stored[0]["color"], "#12ab34")
        again = TabManager(window.tab_manager.profile_dir)
        self.assertEqual(again.groups[group.group_id].color, "#12ab34")
        window.set_group_color(group.group_id, "#12ab3")  # Not a colour.
        self.assertEqual(group.color, "#12ab34")
        # The menu: each colour with its dot, and your own, ticked.
        with patch.object(window, "_show_html_menu") as shown:
            window._show_group_menu("Work", QPoint(0, 0))
        colours = next(
            a.menu() for a in shown.call_args.args[0].actions() if a.text() == "Colour"
        )
        self.assertTrue(colours.property("steed_images"))
        self.assertFalse(
            next(a for a in colours.actions() if a.text() == "Red").icon().isNull()
        )
        own = next(a for a in colours.actions() if a.text() == "Your own colour…")
        self.assertTrue(own.isChecked())
        with patch(
            "browser.surfaces.prompts.InputDialog.getText",
            return_value=("#5B2A86", True),
        ):
            own.trigger()
        self.assertEqual(group.color, "#5b2a86")
        with patch(
            "browser.surfaces.prompts.InputDialog.getText",
            return_value=("purple-ish", True),
        ):
            own.trigger()
        self.assertEqual(group.color, "#5b2a86")
        # Saved and reopened, it keeps it.
        saved = window.save_and_close_group(group.group_id)
        self.assertEqual(saved["color"], "#5b2a86")
        reopened = window.open_saved_group(saved["group_id"])
        self.assertEqual(reopened.color, "#5b2a86")

        # The group box: your own, typed below the list.
        def answer(host):
            box = host.source
            self.assertEqual(box.own.text(), "#5b2a86")
            box.own.setText("#C0FFEE")
            host.done(QDialog.DialogCode.Accepted)  # Closed, as Done does.
            return QDialog.DialogCode.Accepted

        member = next(t for t in window.tabs if t.group_id == reopened.group_id)
        with patch.object(HtmlDialog, "exec", answer):
            window._handle_group_rename_request(window.tabs.index(member))
        self.assertEqual(reopened.color, "#c0ffee")

    def test_save_and_close_then_reopen(self):
        group, tabs = self.grouped(
            "Research", ["https://example.org/one", "https://example.org/two"]
        )
        self.window.set_group_color(group.group_id, "teal")
        before = len(self.window.tabs)
        saved = self.window.save_and_close_group(group.group_id)
        self.assertEqual(len(self.window.tabs), before - 2)
        self.assertNotIn(group.group_id, self.window.tab_manager.groups)
        self.assertEqual(
            [t["url"] for t in saved["tabs"]],
            ["https://example.org/one", "https://example.org/two"],
        )
        (listed,) = self.window.tab_manager.saved_groups()
        self.assertEqual(listed["color"], "teal")
        self.window._fill_saved_groups_menu()
        (entry,) = self.window.saved_groups_menu.actions()
        self.assertEqual(entry.text(), "Research (2 tabs)")
        # A group with the same name is open: the reopened one is renamed.
        self.grouped("Research", ["https://example.org/other"])
        reopened = self.window.open_saved_group(listed["group_id"])
        self.assertEqual(reopened.name, "Research 2")
        self.assertEqual(reopened.color, "teal")
        members = [t for t in self.window.tabs if t.group_id == reopened.group_id]
        self.assertEqual(
            [t.url().toString() for t in members],
            ["https://example.org/one", "https://example.org/two"],
        )
        # Only the selected one loads; the other waits until it is selected.
        self.assertIsNone(members[0].pending_url)
        self.assertIsNotNone(members[1].pending_url)
        self.assertEqual(self.window.tab_manager.saved_groups(), [])
        self.assertIsNone(self.window.open_saved_group(listed["group_id"]))

    def test_closing_the_only_group_keeps_the_window_and_delete_removes(self):
        for tab in list(self.window.tabs):
            tab.group = None
        group, _ = self.grouped("Only", ["https://example.org/x"])
        for tab in list(self.window.tabs):
            if tab.group_id != group.group_id:
                self.window._close_tab_object(tab)
        self.assertEqual(len(self.window.tabs), 1)
        self.window.save_and_close_group(group.group_id)
        self.assertEqual(len(self.window.tabs), 1)
        self.assertIsNone(self.window.tabs[0].group_id)
        (saved,) = self.window.tab_manager.saved_groups()
        self.window.tab_manager.delete_saved_group(saved["group_id"])
        self.assertEqual(self.window.tab_manager.saved_groups(), [])
        self.window._fill_saved_groups_menu()
        (empty,) = self.window.saved_groups_menu.actions()
        self.assertFalse(empty.isEnabled())

    def test_save_all_tabs_and_find_saved_groups_in_search(self):
        from browser.menus.command_palette import NativeCommandPalette

        self.window._new_tab(url="https://example.org/a")
        self.window._new_tab(url="https://example.org/b")
        before = len(self.window.tabs)
        saved = self.window.save_all_tabs_as_group("Evening reading")
        self.assertEqual(len(self.window.tabs), before)
        self.assertEqual(
            [t["url"] for t in saved["tabs"]],
            ["https://example.org/a", "https://example.org/b"],
        )
        palette = NativeCommandPalette(self.window)
        try:
            palette.present("*evening")
            texts = [
                palette.results.item(i).text() for i in range(palette.results.count())
            ]
            self.assertEqual(texts, ["Group · Evening reading"])
            palette.present("evening")
            self.assertEqual(palette.results.item(0).text(), "Group · Evening reading")
            palette._choose_current()
        finally:
            palette.hide()
            palette.deleteLater()
        self.assertEqual(len(self.window.tabs), before + 2)
        self.assertEqual(self.window.tab_manager.saved_groups(), [])

    def test_incognito_does_not_save_groups(self):
        manager = TabManager(Path())
        self.assertTrue(manager.private)
        self.assertEqual(manager.saved_groups(), [])
        group = manager.ensure_group("Secret")
        with self.assertRaises(ValueError):
            manager.save_closed_group(
                group, [{"url": "https://a.example/", "title": ""}]
            )

    def test_saved_file_is_validated(self):
        manager = self.window.tab_manager
        manager.saved_groups_file.write_text(
            json.dumps(
                [
                    {
                        "group_id": "a",
                        "name": "Good",
                        "color": "blue",
                        "tabs": [{"url": "https://x.example/", "title": "X"}],
                    },
                    {"group_id": "b", "name": "No tabs", "tabs": []},
                    {
                        "group_id": "c",
                        "name": "Bad colour",
                        "color": "plaid",
                        "tabs": [{"url": "https://y.example/"}, {"title": "no url"}],
                    },
                    "junk",
                ]
            )
        )
        names = [
            (g["name"], g["color"], len(g["tabs"])) for g in manager.saved_groups()
        ]
        self.assertEqual(names, [("Good", "blue", 1), ("Bad colour", "", 1)])


if __name__ == "__main__":
    unittest.main()
