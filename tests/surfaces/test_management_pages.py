"""Management pages exercise real HTML, profile boundaries and dialog lifetimes."""

import json
import unittest
from unittest.mock import patch

from agents.tasks.task_profile_support import TaskProfileFixture
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from browser.newtab.start_pages import WORKSPACES, workspace_name
from browser.surfaces.management_pages import PAGES, SHARED_PAGES
from browser.surfaces.prompts import InputDialog, MessageBox
from surfaces.html_menus_support import HtmlMenuFixture


class ManagementPageTests(unittest.TestCase):
    setUpClass = classmethod(HtmlMenuFixture.setUpClass.__func__)
    tearDownClass = classmethod(HtmlMenuFixture.tearDownClass.__func__)
    setUp = HtmlMenuFixture.setUp
    tearDown = HtmlMenuFixture.tearDown
    wait_for = HtmlMenuFixture.wait_for
    value = HtmlMenuFixture.value
    window = HtmlMenuFixture.window
    ready = HtmlMenuFixture.ready
    control = HtmlMenuFixture.control
    click = HtmlMenuFixture.click
    command = TaskProfileFixture.command
    request = TaskProfileFixture.request

    def opened(self, name):
        window = self.window()
        tab = window._new_tab(url="steed:" + name, return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        return window, tab, host

    def test_steeds_own_things_say_what_they_are_and_show_one_while_empty(self):
        # Design reviews: Watches, Your pages, Packs, Agent dashboards and
        # Panel apps came with no example; each page says what it is with
        # one, and while empty shows a small picture of one in use.
        from browser.surfaces import terms

        for page, key in (
            ("watches", "watches"),
            ("pages", "pages"),
            ("packs", "packs"),
            ("panels", "panels"),
        ):
            window, tab, host = self.opened(page)
            figure = "document.querySelector('figure.picture')"
            self.wait_for(lambda f=figure, h=host: self.value(h, f"!!{f}"))
            self.assertTrue(self.value(host, f"!!{figure}.querySelector('svg rect')"))
            self.assertEqual(
                self.value(host, f"{figure}.querySelector('figcaption').textContent"),
                terms.TERMS[key][3],
            )
            self.assertIn(terms.line(key), self.value(host, "document.body.innerText"))
        window, tab, host = self.opened("apps")
        self.wait_for(lambda: not self.value(host, "$('empty').hidden"))
        self.assertTrue(self.value(host, "!!document.querySelector('#empty svg')"))

    def test_the_watches_timer_is_greyed_out_where_none_can_be_added(self):
        # Offered while the line under it said no systemd session was
        # running, and choosing it only failed (design walk, round 18).
        from browser.watches import background_watches

        why = "No systemd session is running for you, so use your own scheduler."
        timer = (
            "[...document.querySelectorAll('select option')].filter(o =>"
            " o.textContent.includes('a timer on this computer'))"
            ".map(o => [o.disabled, o.title])"
        )
        with patch.object(background_watches, "available", return_value=why):
            window, tab, host = self.opened("watches")
            self.wait_for(lambda: bool(self.value(host, timer)))
            self.assertEqual(self.value(host, timer), [[True, why]])
            self.assertIn(why, self.value(host, "document.body.innerText"))
            # It can't be chosen from the page either.
            row = host.source.keep_checking
            self.assertEqual(row.choice.currentData(), "off")
        # Where one can be added, it is offered as before.
        with patch.object(background_watches, "available", return_value=""):
            row.refresh()
            self.wait_for(lambda: self.value(host, timer) == [[False, ""]])

    def test_a_page_opens_by_the_name_people_see(self):
        # Settings and its tab call steed:tasks "Approvals"; typed,
        # steed:approvals was "There is no steed:approvals page" (design,
        # round 18). It opens Approvals, at its own address.
        window = self.window()
        tab = window._new_tab(url="steed:approvals", return_tab=True)
        self.ready(tab.workspace_controller)
        self.assertEqual(tab.workspace_name, "tasks")
        self.assertEqual(window.address_bar.address_input.text(), "steed:tasks")
        window._navigate_tab_to_url(tab, "steed:files")
        self.wait_for(lambda: tab.workspace_name == "library")
        # A page of yours can't take one of these names.
        pages = window.profile_manager.registry.start_pages
        with self.assertRaisesRegex(ValueError, "one of Steed's own pages"):
            pages.save_your_page(
                window.profile_manager.current_profile_name, "approvals", "Mine", ""
            )

    def test_a_lists_checkboxes_and_arrows_say_which_row_they_are_for(self):
        # A screen reader heard "checkbox", "checkbox"… and "upwards arrow"
        # beside Customize start pages' sections (accessibility audit, round
        # 17): each names its row.
        window, tab, host = self.opened("newtab-settings")
        named = (
            "[...document.querySelectorAll('tr[data-row]')].filter(tr =>"
            " tr.querySelector('input[type=checkbox]')).map(tr => {"
            " const title = tr.querySelector('td').textContent.replace(/[↑↓]/g, '');"
            " return [title, tr.querySelector('input[type=checkbox]')"
            ".getAttribute('aria-label'), [...tr.querySelectorAll('.row-button')]"
            ".map(b => b.getAttribute('aria-label'))]; })"
        )
        self.wait_for(lambda: bool(self.value(host, named)))
        rows = self.value(host, named)
        for title, checkbox, arrows in rows:
            self.assertTrue(title.strip())
            self.assertIn(checkbox, title)
            self.assertEqual(arrows, [f"Move {checkbox} up", f"Move {checkbox} down"])
        # Its choices are named by their rows ("New photo"), not their value.
        names = self.value(
            host,
            "[...document.querySelectorAll('.steed-segmented, .steed-select')]"
            ".map(c => c.getAttribute('aria-label'))",
        )
        self.assertIn("New photo", names)
        self.assertIn("Photo look", names)
        # Its section tabs are named by the page.
        self.assertEqual(
            self.value(
                host,
                "document.querySelector('[role=tablist]')"
                ".getAttribute('aria-labelledby')",
            ),
            "title",
        )

    def test_a_bookmark_dragged_onto_a_folder_moves_into_it(self):
        # Everyday review, round 12: the manager was a flat list. Folders sit
        # beside the bookmarks, and a bookmark dragged onto one moves there.
        window = self.window()
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        pages.add_bookmark(profile, "https://bbc.example/", "BBC", folder="News")
        pages.add_bookmark(profile, "https://loose.example/", "Loose")
        window, tab, host = self.opened("bookmarks")
        rows = "[...document.querySelectorAll('tr[draggable=true]')]"
        self.wait_for(lambda: self.value(host, rows + ".length") == 2)
        # Side by side: the folders on the left, the bookmarks beside them.
        left, right = self.value(
            host,
            "[...document.querySelectorAll('[data-role=panes] .table-wrap')]"
            ".map(t => { const b = t.getBoundingClientRect(); return [b.left, b.top]; })",
        )
        self.assertLess(left[0], right[0])
        self.assertEqual(left[1], right[1])
        dropped = self.value(
            host,
            "(() => { const loose = "
            + rows
            + ".find(r => r.textContent.includes('Loose'));"
            " const folder = [...document.querySelectorAll('tbody tr')]"
            ".find(r => !r.draggable && r.textContent.startsWith('News'));"
            " if (!loose || !folder) return false;"
            " const data = new DataTransfer();"
            " const fire = (node, type) => node.dispatchEvent(new DragEvent(type,"
            " {bubbles: true, cancelable: true, dataTransfer: data}));"
            " fire(loose, 'dragstart'); fire(folder, 'dragover'); fire(folder, 'drop');"
            " fire(loose, 'dragend'); return true; })()",
        )
        self.assertTrue(dropped)

        def folder_of(title):
            return next(
                b["folder"]
                for b in pages.state(profile)["bookmarks"]
                if b["title"] == title
            )

        self.wait_for(lambda: folder_of("Loose") == "News")
        self.wait_for(lambda: "News (2)" in self.value(host, "document.body.innerText"))

    def test_a_steed_page_stays_on_top_of_a_new_engine_surface(self):
        # After full screen the engine gives the tab a new drawing surface;
        # added last, it covered Steed's page, which showed as a blank page.
        from PyQt6.QtWidgets import QWidget

        window, tab, host = self.opened("history")

        def top():
            widgets = [c for c in tab.children() if isinstance(c, QWidget)]
            return widgets[-1]

        self.assertIs(top(), tab.native_panel)
        QWidget(tab).show()  # As the engine adds its surface.
        self.wait_for(lambda: top() is tab.native_panel)

    def test_a_steed_page_on_its_own_leads_back_into_settings(self):
        # Power and ai reviews: Steed's pages pile up as tabs. Opened on its
        # own, a page keeps its tab, with a plain way back into Settings,
        # which lists every Steed page.
        window, tab, host = self.opened("adblock")
        link = "document.querySelector('.steed-settings-link')"
        self.wait_for(lambda: self.value(host, f"!!{link}"))
        self.assertEqual(self.value(host, f"{link}.textContent"), "‹ Settings")
        # Above the page's title, in its header.
        self.assertTrue(
            self.value(
                host,
                f"{link}.closest('header') !== null && ({link}.compareDocumentPosition("
                "document.getElementById('title')) & Node.DOCUMENT_POSITION_FOLLOWING)"
                " > 0",
            )
        )
        count = len(window.tabs)
        self.value(host, f"{link}.click(); true")
        # No Settings tab yet: Settings shows in this tab, at the section with
        # the page's card, and Back returns to the page.
        self.wait_for(lambda: tab.workspace_name == "settings")
        self.assertEqual(len(window.tabs), count)
        self.wait_for(lambda: window.settings_dialog.state["section"] == "privacy")
        self.assertTrue(window._step_workspace(tab, back=True))
        self.assertEqual(tab.workspace_name, "adblock")
        # Another page on its own (its own kind, not a form): its link goes to
        # the Settings tab there is, leaving the page's tab as it was.
        memory = window._new_tab(url="steed:memory", return_tab=True)
        self.assertIsNot(memory, tab)
        page = memory.workspace_controller
        self.ready(page)
        self.wait_for(lambda: self.value(page, f"!!{link}"))
        self.value(page, f"{link}.click(); true")
        self.wait_for(lambda: tab.workspace_name == "settings")
        self.assertIs(window._current_browser_tab(), tab)
        self.assertEqual(memory.workspace_name, "memory")
        self.wait_for(lambda: window.settings_dialog.state["section"] == "everything")
        # Settings itself has no such link; its nav leads to every page.
        self.assertFalse(self.value(window.settings_dialog, f"!!{link}"))
        self.assertTrue(
            self.value(
                window.settings_dialog,
                "!!document.querySelector('.settings-nav [data-section=everything]')",
            )
        )

    def test_history_shows_each_day_under_its_heading_with_site_icons(self):
        # History was a bare table (AI review, round 9): pages under a
        # heading for their day, each with its site's icon (a globe when the
        # site showed none), search and right-click as before.
        import base64
        import time

        from PyQt6.QtCore import QBuffer, QIODevice, Qt
        from PyQt6.QtGui import QColor

        window = self.window()
        now = time.time()
        with patch(
            "browser.history.browsing_history.time.time", return_value=now - 86400
        ):
            window.history.record("https://shop.example/kettle", "Kettle")
        window.history.record("https://news.example/today", "Today's news")
        window.history.record("https://shop.example/toaster", "Toaster")
        pixmap = QPixmap(16, 16)
        pixmap.fill(QColor("#d6457a"))
        data = QBuffer()
        data.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(data, "PNG")
        png = "data:image/png;base64," + base64.b64encode(bytes(data.data())).decode()
        window.profile_manager.registry.start_pages.remember_icon(
            "global", "https://shop.example/", png
        )
        tab = window._new_tab(url="steed:history", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        rows = (
            "[...document.querySelectorAll('tbody tr')].map(tr =>"
            " tr.classList.contains('row-heading') ? ['#', tr.textContent]"
            " : [tr.cells[1].textContent, tr.querySelector('img')?.src || ''])"
        )
        self.wait_for(lambda: len(self.value(host, rows)) == 5)
        shown = self.value(host, rows)
        self.assertEqual(
            [cells[1] if cells[0] == "#" else cells[0] for cells in shown],
            ["Today", "Toaster", "Today's news", "Yesterday", "Kettle"],
        )
        icons = {cells[0]: cells[1] for cells in shown if cells[0] != "#"}
        self.assertTrue(icons["Toaster"].startswith("data:image/png"))
        self.assertEqual(icons["Toaster"], icons["Kettle"])  # The shop's own.
        self.assertTrue(icons["Today's news"].startswith("data:image/png"))
        self.assertNotEqual(icons["Today's news"], icons["Toaster"])  # A globe.
        # A heading is never chosen; the pages are, and searched as before.
        source = host.source
        heading = source.items.item(0, 0)
        self.assertIsNone(source.items.item(0, 0).data(Qt.ItemDataRole.UserRole))
        self.assertFalse(heading.flags() & Qt.ItemFlag.ItemIsSelectable)
        self.value(
            host, "document.querySelector('tbody tr:not(.row-heading)').click(); true"
        )
        self.wait_for(lambda: source.selected() == "https://shop.example/toaster")
        self.value(
            host,
            "(f => { f.value = 'kettle'; f.dispatchEvent(new Event('input')); })"
            "(document.querySelector('input[type=search], input[type=text]')); true",
        )
        self.wait_for(lambda: len(self.value(host, rows)) == 2)
        self.assertEqual(self.value(host, rows)[0], ["#", "Yesterday"])

    def test_narrow_page_keeps_its_content_and_no_navigation_chrome(self):
        window, tab, host = self.opened("history")
        window.resize(560, 600)
        # A view still being laid out reports a tiny placeholder width (100 px);
        # wait for the real narrow width rather than any width below the limit.
        self.wait_for(lambda: self.value(host, "innerWidth > 300 && innerWidth < 620"))
        for chrome in ("workspace-nav", "workspace-picker"):
            self.assertEqual(
                self.value(
                    host,
                    f"getComputedStyle(document.getElementById('{chrome}')).display",
                ),
                "none",
            )
        # The page's own content uses the width there is.
        self.assertGreater(
            self.value(
                host, "document.querySelector('main').getBoundingClientRect().width"
            ),
            300,
        )
        self.assertIn(tab, window.tabs)

    def test_a_scrolled_dialog_never_shows_through_its_title(self):
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        source.setWindowTitle("Allow task access?")
        layout = QVBoxLayout(source)
        for number in range(60):
            layout.addWidget(QLabel(f"Line {number} of a long request"))
        source.show()
        host = source.presentation_host()
        self.ready(host)
        # Opaque: the computed colour has no alpha part.
        self.assertTrue(
            self.value(
                host,
                "/^rgb\\(/.test(getComputedStyle("
                "document.querySelector('.dialog-header')).backgroundColor)",
            )
        )
        source.reject()

    def test_a_long_dialog_opens_at_its_top_with_the_keyboard_on_its_button(self):
        # The walk (2026-12-15): an agent's question opened scrolled down to
        # its default button, its first lines (what it asks, Show details)
        # out of sight. The button still has the keyboard, without scrolling.
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        source.setWindowTitle("Let the agent have this access?")
        layout = QVBoxLayout(source)
        for number in range(60):
            layout.addWidget(QLabel(f"Line {number} of a long request"))
        deny = QPushButton("Deny")
        deny.setDefault(True)
        layout.addWidget(deny)
        source.show()
        host = source.presentation_host()
        self.ready(host)
        self.wait_for(
            lambda: self.value(
                host,
                "document.activeElement?.matches('button.control[data-default=\"true\"]')",
            )
        )
        self.assertEqual(
            self.value(
                host,
                "Math.max(document.scrollingElement.scrollTop, ...[...document"
                ".querySelectorAll('*')].map(element => element.scrollTop))",
            ),
            0,
        )
        source.reject()

    def test_steed_pages_give_their_own_address_not_the_blank_page(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtWidgets import QApplication

        for name in ("settings", "watches"):
            window, tab, host = self.opened(name)
            index = window.tabs.index(tab)
            self.assertEqual(tab.url().toString(), "steed:" + name)
            # The tab's hover card, and Copy Link Address in its menu.
            window.tab_bar.tab_hovered.emit(index, QPoint(10, 10))
            self.assertEqual(window.tab_preview.site.text(), "steed:" + name)
            window.tab_bar.hover_ended.emit()
            with patch.object(window, "_show_html_menu") as shown:
                window._show_tab_menu(index, QPoint(10, 10))
            menu = shown.call_args.args[0]
            copy = next(a for a in menu.actions() if a.text() == "Copy link address")
            self.assertTrue(copy.isEnabled())
            copy.trigger()
            self.assertEqual(QApplication.clipboard().text(), "steed:" + name)
            # Nothing under it to go back to: Back is off and stays (never
            # the empty page under it), as Chrome's settings in a new tab.
            self.assertFalse(window.address_bar.back_btn.isEnabled())
            window._go_back()
            self.assertEqual(tab.url().toString(), "steed:" + name)

    def test_back_to_a_steed_page_then_forward_at_once_stays_forward(self):
        # Back to a Steed page left for a website, then Forward at once: the
        # Back's empty page landed after the Forward, leaving the tab blank,
        # on neither page (round 18: the Back and Forward test below failed
        # one run in two).
        window, tab, host = self.opened("watches")
        self.wait_for(lambda: tab.page_released)
        first = self.origin + "/first"
        window._navigate_tab_to_url(tab, first)

        def at_first():
            return (
                tab.url().toString() == first
                and not tab.is_loading
                and tab.history().currentItemIndex() == 1
                and not tab.workspace_name
            )

        self.wait_for(at_first)
        for _ in range(5):
            window._go_back()
            self.assertEqual(tab.workspace_name, "watches")
            window._go_forward()
            self.wait_for(at_first)
            self.settle(0.3)
            self.assertTrue(at_first(), tab.history().currentItemIndex())

    def test_back_and_forward_find_a_steed_page_left_for_a_website(self):
        # Everyday review, round 12: Wikipedia from the bookmarks bar in a tab
        # showing Watches, then Back twice, went to about:blank, not Watches.
        # Back from a website returns to the Steed page it replaced, Forward
        # to one left with Back, and the empty page under a Steed page never
        # shows in Back or Forward.
        window, tab, host = self.opened("watches")
        self.wait_for(lambda: tab.page_released)  # Its empty page went.
        first, second = self.origin + "/first", self.origin + "/second"
        profile = window.profile_manager.current_profile_name
        window.profile_manager.registry.start_pages.add_bookmark(
            profile, first, "First"
        )
        window.bookmarks_bar.show()
        window._refresh_bookmarks_bar()
        button = next(b for b in window.bookmarks_bar.buttons if b.url == first)
        button.click()  # In this tab, as a click on the bar opens it.

        def at(url):
            return lambda: (
                tab.url().toString() == url
                and not tab.is_loading
                and tab.history().currentItem().url().toString() == url
            )

        self.wait_for(at(first))
        window._navigate_tab_to_url(tab, second)
        self.wait_for(at(second))
        window._go_back()
        self.wait_for(at(first))
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        self.assertEqual(window.address_bar.address_input.text(), "steed:watches")
        self.assertEqual(tab.url().toString(), "steed:watches")
        self.ready(tab.workspace_controller)
        self.assertTrue(tab.workspace_controller.surface.isVisible())
        # Nothing before it: Back is off and does nothing, as in Chrome.
        self.assertFalse(window.address_bar.back_btn.isEnabled())
        self.assertTrue(window.address_bar.forward_btn.isEnabled())
        window._go_back()
        self.settle(0.5)
        self.assertEqual(tab.workspace_name, "watches")
        # The empty page under it goes again once it is shown.
        self.wait_for(lambda: tab.page_released)
        window._go_forward()
        self.wait_for(at(first))
        self.assertIsNone(tab.workspace_name)
        self.assertTrue(window.address_bar.back_btn.isEnabled())
        # The page's right-click Back too.
        from PyQt6.QtWidgets import QMenu

        from browser import webengine

        menu = QMenu()
        for name in ("back", "forward"):
            menu.addAction(webengine.menu_action(tab.page(), name))
        window._chrome_menu_items(menu, tab, None)
        back = next(a for a in menu.actions() if a.text() == "Back")
        self.assertTrue(back.isEnabled())
        back.trigger()
        self.assertEqual(tab.workspace_name, "watches")
        window._go_forward()
        self.wait_for(at(first))
        window._go_forward()
        self.wait_for(at(second))
        # A Steed page over a website: Back to the website, Forward to it.
        window._navigate_tab_to_url(tab, "steed:downloads")
        self.wait_for(lambda: tab.page_released)
        window._go_back()
        self.wait_for(at(second))
        window._go_forward()
        self.wait_for(lambda: tab.workspace_name == "downloads")
        self.assertEqual(window.address_bar.address_input.text(), "steed:downloads")
        self.assertFalse(window.address_bar.forward_btn.isEnabled())

    def test_a_website_opened_where_a_steed_page_was_shows_its_icon(self):
        # Everyday and ai reviews, round 13: YouTube typed into the Settings
        # tab, and Wikipedia's Pony page into Automations', showed a plain
        # globe in their tabs, History and New Tab. The empty page under a
        # Steed page is let go (unloaded), and the engine never reports an
        # icon for that page again: Steed fetches the icon the page names.
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QColor, QImage

        from browser.newtab.start_pages import site_host

        image = QImage(16, 16, QImage.Format.Format_ARGB32)
        image.fill(QColor("#2f9e44"))
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        type(self).page_fixtures = {
            "/iconic": b'<html><head><title>Iconic</title><link rel="icon"'
            b' href="/iconic.png"></head><body>Iconic</body></html>',
            "/iconic.png": bytes(buffer.data()),
        }
        window, tab, host = self.opened("settings")
        self.wait_for(lambda: tab.page_released)  # Its empty page went.
        address = self.origin + "/iconic"
        window._navigate_tab_to_url(tab, address)
        self.wait_for(lambda: tab.title() == "Iconic" and not tab.is_loading)
        index = window.tabs.index(tab)
        self.wait_for(lambda: window.tab_bar.records[index]["icon"].startswith("data:"))
        self.assertFalse(tab.icon().isNull())
        # Kept for the site: History and New Tab's tiles show it too.
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        self.wait_for(lambda: site_host(address) in pages.icons(profile))

    def test_a_website_typed_where_a_steed_page_was_finishes_loading_as_itself(self):
        # Qt 6.11: the empty page under a Steed page is let go (unloaded);
        # sent to a website after that, its load reported finishing as the
        # old about:blank, never as the site, so what runs once a page has
        # loaded (extensions' onCompleted, the password assistant, Reader
        # View's check, focus) never ran for the first site typed into a
        # former Settings tab.
        type(self).page_fixtures = {
            "/loaded": b"<html><head><title>Loaded</title></head>"
            b"<body><p>Loaded</p></body></html>",
        }
        window, tab, host = self.opened("settings")
        self.wait_for(lambda: tab.page_released)  # Its empty page went.
        address = self.origin + "/loaded"
        finished = []
        events = []
        loaded = []
        real_event = window._navigation_event
        real_loaded = window.password_assistant.page_loaded

        def event(target, name, *rest):
            if target is tab:
                events.append((name, target.url().toString()))
            return real_event(target, name, *rest)

        def page_loaded(target, ok):
            if target is tab:
                loaded.append((ok, target.url().toString()))
            return real_loaded(target, ok)

        tab.loadFinished.connect(
            lambda ok: finished.append((ok, tab.page().url().toString()))
        )
        with (
            patch.object(window, "_navigation_event", event),
            patch.object(window.password_assistant, "page_loaded", page_loaded),
        ):
            window._navigate_tab_to_url(tab, address)
            # Its empty page loads again first; the site waits for it.
            self.assertTrue(tab.waking)
            self.wait_for(lambda: tab.title() == "Loaded")
            self.wait_for(lambda: (True, address) in finished, timeout=8)
            self.assertIn(("onCompleted", address), events)
            self.assertIn((True, address), loaded)
        self.assertTrue(tab.load_succeeded)

    def test_back_and_forward_into_a_website_from_a_released_steed_page_finish(self):
        # Qt 6.11: Back or Forward from a Steed page whose empty page had
        # gone into a website often reported finishing as the old
        # about:blank, never as the site (in most of eight tries), so what
        # runs once a page has loaded (extensions' onCompleted, the password
        # assistant, Reader View's check, focus) never ran for it. Back and
        # Forward into a website wait the moment the empty page takes to
        # load again; a Back and a Forward at once still end where they lead.
        type(self).page_fixtures = {
            "/first": b"<html><head><title>First</title></head>"
            b"<body><p>First</p></body></html>",
        }
        window, tab, host = self.opened("watches")
        self.wait_for(lambda: tab.page_released)  # Its empty page went.
        first = self.origin + "/first"
        window._navigate_tab_to_url(tab, first)
        self.wait_for(lambda: tab.title() == "First" and not tab.is_loading)
        finished, events, loaded = [], [], []
        real_event = window._navigation_event
        real_loaded = window.password_assistant.page_loaded

        def event(target, name, *rest):
            if target is tab:
                events.append((name, target.url().toString()))
            return real_event(target, name, *rest)

        def page_loaded(target, ok):
            if target is tab:
                loaded.append((ok, target.url().toString()))
            return real_loaded(target, ok)

        def into_website(step):
            del finished[:], events[:], loaded[:]
            step()
            self.wait_for(lambda: (True, first) in finished, timeout=8)
            self.wait_for(lambda: ("onCompleted", first) in events)
            self.assertIn((True, first), loaded)
            self.assertIsNone(tab.workspace_name)
            self.assertTrue(tab.load_succeeded)
            text = []
            tab.page().runJavaScript("document.body.innerText.trim()", text.append)
            self.wait_for(lambda: text)
            self.assertEqual(text[0], "First")

        tab.loadFinished.connect(
            lambda ok: finished.append((ok, tab.page().url().toString()))
        )
        with (
            patch.object(window, "_navigation_event", event),
            patch.object(window.password_assistant, "page_loaded", page_loaded),
        ):
            for _ in range(4):
                # Forward from Watches, its empty page let go.
                window._go_back()
                self.wait_for(lambda: tab.workspace_name == "watches")
                self.wait_for(lambda: tab.page_released)
                into_website(window._go_forward)
            window._navigate_tab_to_url(tab, "steed:downloads")
            self.wait_for(lambda: tab.page_released)
            into_website(window._go_back)
            for _ in range(3):
                # Back from Downloads over the website.
                window._go_forward()
                self.wait_for(lambda: tab.workspace_name == "downloads")
                self.wait_for(lambda: tab.page_released)
                into_website(window._go_back)
        # Back and then Forward at once: Downloads again, never the empty
        # page under it, nor the website the Back would have gone to.
        window._go_forward()
        self.wait_for(lambda: tab.workspace_name == "downloads")
        self.wait_for(lambda: tab.page_released)
        window._go_back()
        window._go_forward()
        self.assertEqual(tab.workspace_name, "downloads")
        self.settle(1.5)
        self.assertEqual(tab.workspace_name, "downloads")
        self.assertEqual(window.address_bar.address_input.text(), "steed:downloads")
        self.assertTrue(tab.workspace_controller.surface.isVisible())
        self.assertEqual(tab.history().currentItemIndex(), 2)
        self.wait_for(lambda: tab.page_released)  # It goes again.
        # Forward and then Back at once, from Watches: Watches again.
        window._go_back()
        self.wait_for(lambda: tab.title() == "First" and not tab.is_loading)
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        self.wait_for(lambda: tab.page_released)
        window._go_forward()
        window._go_back()
        self.settle(1.5)
        self.assertEqual(tab.workspace_name, "watches")
        self.assertEqual(tab.history().currentItemIndex(), 0)
        self.assertFalse(window.address_bar.back_btn.isEnabled())
        self.assertTrue(window.address_bar.forward_btn.isEnabled())
        # Back and Back at once, from Downloads: the second counts from
        # where the first went (Watches, past the website).
        window._go_forward()
        self.wait_for(lambda: tab.title() == "First" and not tab.is_loading)
        window._go_forward()
        self.wait_for(lambda: tab.workspace_name == "downloads")
        self.wait_for(lambda: tab.page_released)
        window._go_back()
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        self.settle(1.5)
        self.assertEqual(tab.workspace_name, "watches")
        self.assertEqual(tab.history().currentItemIndex(), 0)

    def test_back_to_settings_left_for_a_website_finds_where_you_were(self):
        # Settings at a section, a page shown in its place (Watches), then a
        # website: Back finds Watches, Back again Settings at that section.
        window, tab, host = self.opened("settings")
        window.settings_dialog.open_section("privacy")
        window._show_workspace_in(tab, "watches")
        self.ready(tab.workspace_controller)
        page = self.origin + "/away"
        window._navigate_tab_to_url(tab, page)
        self.wait_for(
            lambda: (
                not tab.is_loading
                and tab.history().currentItem().url().toString() == page
            )
        )
        self.assertIsNone(tab.workspace_name)
        # Settings has gone with no tab showing it; Back brings it again.
        self.wait_for(lambda: window.settings_dialog is None)
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        self.assertEqual(tab.workspace_back, ["settings"])
        window._go_back()
        self.assertEqual(tab.workspace_name, "settings")
        self.assertEqual(window.settings_dialog._section, "privacy")
        # Settings shown in another tab keeps its one tab: Back passes over
        # its place here (never the empty page under it).
        window._go_forward()
        window._go_forward()
        self.wait_for(
            lambda: (
                not tab.is_loading
                and tab.history().currentItem().url().toString() == page
            )
        )
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        window._go_forward()
        self.wait_for(lambda: tab.workspace_name is None and not tab.is_loading)
        other = window._new_tab(url="steed:settings", return_tab=True)
        self.assertIsNot(other, tab)
        window._switch_tab(window.tabs.index(tab))
        window._go_back()
        self.wait_for(lambda: tab.workspace_name == "watches")
        self.assertEqual(tab.workspace_back, [])
        self.assertIs(window._settings_tab(), other)

    def test_a_reopened_settings_tab_comes_back_where_it_was(self):
        # Power review, round 12: Ctrl+Shift+T brought a closed Settings tab
        # back at General, not at Everything where it was. Settings comes
        # back at its section, Style at its own, and a page shown in place
        # of Settings with its way back to Settings where you left it.
        window, tab, host = self.opened("settings")
        window.settings_dialog.open_section("everything")
        window._close_tab(window.tabs.index(tab))
        self.wait_for(lambda: window.settings_dialog is None)  # Gone with it.
        window._restore_closed_tab()
        reopened = window.tabs[window.current_tab_index]
        self.assertEqual(reopened.workspace_name, "settings")
        self.ready(reopened.workspace_controller)
        self.assertEqual(window.settings_dialog._section, "everything")
        self.wait_for(
            lambda: (
                self.value(reopened.workspace_controller, "state.section")
                == "everything"
            )
        )
        style = window._open_page_style("layout")
        window._close_tab(window.tabs.index(style))
        window._restore_closed_tab()
        style = window.tabs[window.current_tab_index]
        self.assertEqual(style.workspace_name, "style")
        self.assertEqual(style.workspace_controller.section, "layout")
        window.settings_dialog.open_section("privacy")
        window._show_workspace_in(reopened, "watches")
        window._switch_tab(window.tabs.index(reopened))
        window._close_tab(window.tabs.index(reopened))
        self.wait_for(lambda: window.settings_dialog is None)
        window._restore_closed_tab()
        watches = window.tabs[window.current_tab_index]
        self.assertEqual(watches.workspace_name, "watches")
        self.assertTrue(window.address_bar.back_btn.isEnabled())
        window._go_back()
        self.assertEqual(watches.workspace_name, "settings")
        self.assertEqual(window.settings_dialog._section, "privacy")

    def settle(self, seconds):
        import time

        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)

    def from_settings(self, host, page):
        """Click page's button in Settings (Everything, or a section's card)."""
        self.ready(host)
        selector = f'button[data-action=open_page][data-page="{page}"]'
        self.wait_for(
            lambda: self.value(host, f"!document.querySelector('{selector}').disabled")
        )
        self.value(host, f"document.querySelector('{selector}').click(); true")

    def test_pages_from_settings_show_in_its_tab_and_others_get_their_own(self):
        window, tab, host = self.opened("settings")
        web = window._new_tab(url="about:blank", return_tab=True)
        window._switch_tab(window.tabs.index(tab))
        count = len(window.tabs)
        # From Settings every page shows in its tab, History too, as Chrome's
        # settings pages do.
        self.from_settings(host, "history")
        self.wait_for(lambda: tab.workspace_name == "history")
        self.assertEqual(len(window.tabs), count)
        self.assertEqual(window.address_bar.address_input.text(), "steed:history")
        # Back returns to Settings, and Forward comes back.
        window._go_back()
        self.assertEqual(tab.workspace_name, "settings")
        self.assertTrue(window.address_bar.forward_btn.isEnabled())
        window._go_forward()
        self.assertEqual(tab.workspace_name, "history")
        window._go_back()
        # From a page shown there (Style's link to User Scripts), in place too.
        self.from_settings(host, "style")
        self.wait_for(lambda: tab.workspace_name == "style")
        style = tab.workspace_controller
        self.wait_for(lambda: style.surface.ready)
        link = "document.querySelector('[data-open=userscripts]')"
        self.wait_for(lambda: self.value(style, "!!" + link))
        self.value(style, link + ".click(); true")
        self.wait_for(lambda: tab.workspace_name == "userscripts")
        self.assertEqual(len(window.tabs), count)
        # Opened on its own (a shortcut, a menu), a page gets a tab of its
        # own even with Settings in front; that tab is reused after.
        window._go_back()
        window._go_back()
        self.assertEqual(tab.workspace_name, "settings")
        window._open_management("history")
        history = window.tabs[window.current_tab_index]
        self.assertIsNot(history, tab)
        self.assertEqual(history.workspace_name, "history")
        self.assertEqual(tab.workspace_name, "settings")
        window._open_page_style()
        style = window.tabs[window.current_tab_index]
        self.assertNotIn(style, (tab, history))
        self.assertEqual(len(window.tabs), count + 2)
        window._switch_tab(window.tabs.index(web))
        self.assertIs(window._new_tab(url="steed:history", return_tab=True), history)
        # Typed into a tab's address bar, it shows in that tab, as in Chrome.
        window._switch_tab(window.tabs.index(web))
        window._navigate_to_url("steed:memory")
        self.assertEqual(
            (web.workspace_name, tab.workspace_name), ("memory", "settings")
        )
        # Settings on its own goes back to its one tab, showing what it led to.
        self.from_settings(host, "watches")
        self.wait_for(lambda: tab.workspace_name == "watches")
        window._switch_tab(window.tabs.index(web))
        window._open_settings("privacy")
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertEqual(tab.workspace_name, "settings")
        window._go_back()
        self.assertEqual(tab.workspace_name, "watches")
        window._switch_tab(window.tabs.index(web))
        window._navigate_to_url("steed:settings")
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertEqual(
            (web.workspace_name, tab.workspace_name), ("memory", "settings")
        )
        # Agents is a tab of its own, from Settings too.
        self.from_settings(host, "agents")
        self.wait_for(lambda: window.tabs[window.current_tab_index] is not tab)
        self.assertTrue(window.tabs[window.current_tab_index].agent_panel)
        self.assertEqual(tab.workspace_name, "settings")

    def test_other_browsers_settings_addresses_open_settings_with_its_search(self):
        # about:config typed in the address bar turned the tab into a blank
        # about:blank#blocked, with no word (power review, round 9). Other
        # browsers' settings addresses open Settings, its search ready; and
        # about:config is Steed's own every-setting page, steed:config (the
        # user's call, round 13).
        from browser.navigation.navigation_service import (
            config_address,
            settings_address,
        )

        for address in (
            "about:preferences",
            "about:preferences#privacy",
            "chrome://settings/cookies",
            " About:Preferences ",
        ):
            self.assertTrue(settings_address(address), address)
            self.assertFalse(config_address(address), address)
        for address in ("about:config", " About:Config ", "about:config?filter=tab"):
            self.assertTrue(config_address(address), address)
            self.assertFalse(settings_address(address), address)
        for address in ("about:blank", "about:configure", "https://about.config/"):
            self.assertFalse(settings_address(address), address)
            self.assertFalse(config_address(address), address)
        window = self.window()
        tab = window._new_tab(url="about:blank", return_tab=True)
        window._navigate_to_url("about:preferences")
        self.wait_for(lambda: tab.workspace_name == "settings")
        host = window.settings_dialog
        self.ready(host)
        self.wait_for(
            lambda: self.value(host, "document.activeElement?.id") == "settings-search"
        )
        # From another tab: Settings keeps its one tab, which shows, search
        # ready; the tab typed in is left as it was, never blank.
        other = window._new_tab(url="about:blank", return_tab=True)
        self.value(host, "document.getElementById('settings-content').focus(); true")
        window._navigate_to_url("chrome://settings")
        self.wait_for(lambda: window.tabs[window.current_tab_index] is tab)
        self.wait_for(
            lambda: self.value(host, "document.activeElement?.id") == "settings-search"
        )
        self.assertNotIn("blocked", other.url().toString())
        # about:config: every setting by name, in a tab of its own.
        window._switch_tab(window.tabs.index(other))
        window._navigate_to_url("about:config")
        self.wait_for(lambda: other.workspace_name == "config")
        self.assertEqual(window.address_bar.address_input.text(), "steed:config")
        self.assertEqual(tab.workspace_name, "settings")
        # Typed again elsewhere: that tab shows, the other left as it was.
        third = window._new_tab(url="about:blank", return_tab=True)
        window._navigate_to_url("about:config")
        self.wait_for(lambda: window.tabs[window.current_tab_index] is other)
        self.assertNotIn("blocked", third.url().toString())
        self.assertIsNone(third.workspace_name)

    def test_steed_everything_extensions_and_a_steed_page_that_isnt_one(self):
        # steed:everything gave Chromium's white "This site can't be reached
        # / ERR_FAILED" (power review, round 10) while Settings says every
        # Steed page is under Everything; steed:extensions did too.
        from browser.navigation.navigation_service import extensions_address

        for address in ("steed:extensions", "chrome://extensions/", "about:addons"):
            self.assertTrue(extensions_address(address), address)
        self.assertFalse(extensions_address("https://extensions.test/"))
        window = self.window()
        tab = window._new_tab(url="about:blank", return_tab=True)
        window._navigate_to_url("steed:everything")
        self.wait_for(lambda: tab.workspace_name == "settings")
        self.assertEqual(window.settings_dialog._section, "everything")
        # Manage Extensions; the tab typed in stays as it was.
        other = window._new_tab(url="about:blank", return_tab=True)
        with patch.object(window, "_open_extensions") as manage:
            window._navigate_to_url("steed:extensions")
        manage.assert_called_once_with()
        self.assertIsNone(other.workspace_name)
        self.assertEqual(window.address_bar.address_input.text(), "about:blank")
        # A steed: name that is no page: Steed's own page in Steed's
        # colours, dark when Steed is, leading to Settings → All pages (its
        # name since round 14).
        window.profile_manager.registry.page_style.set_dark(True)
        window._navigate_to_url("steed:nosuchpage")
        proxy = type("Host", (), {"surface": type("S", (), {"page": other.page()})})
        self.wait_for(
            lambda: (
                "There is no steed:nosuchpage page"
                in (
                    self.value(proxy, "document.body ? document.body.innerText : ''")
                    or ""
                )
            )
        )
        self.assertEqual(
            self.value(proxy, "document.documentElement.dataset.theme"), "dark"
        )
        self.assertNotEqual(
            self.value(proxy, "getComputedStyle(document.body).backgroundColor"),
            "rgb(255, 255, 255)",
        )
        self.assertEqual(
            self.value(proxy, "document.querySelector('a.button').textContent"),
            "Open Settings → All pages",
        )
        self.value(proxy, "document.querySelector('a.button').click(); true")
        self.wait_for(lambda: window.tabs[window.current_tab_index] is tab)
        self.assertEqual(window.settings_dialog._section, "everything")

    def test_a_page_in_the_settings_tab_opens_in_a_new_tab(self):
        window, tab, host = self.opened("settings")
        count = len(window.tabs)
        self.from_settings(host, "history")
        self.wait_for(lambda: tab.workspace_name == "history")
        page = tab.workspace_controller
        self.ready(page)
        self.wait_for(lambda: self.value(page, "!$('new-tab').hidden"))
        self.assertEqual(
            self.value(page, "$('new-tab').textContent"), "Open in new tab"
        )
        self.value(page, "$('new-tab').click(); true")
        self.wait_for(lambda: len(window.tabs) == count + 1)
        # History moves to a tab of its own, beside Settings, whose tab goes
        # back to Settings (Forward no longer leads to History there).
        own = window.tabs[window.current_tab_index]
        self.assertEqual(own.workspace_name, "history")
        self.assertEqual(window.tabs.index(own), window.tabs.index(tab) + 1)
        self.assertEqual(tab.workspace_name, "settings")
        self.assertEqual(tab.workspace_forward, [])
        # In a tab of its own, there is nowhere else to open it.
        self.ready(own.workspace_controller)
        self.assertTrue(self.value(own.workspace_controller, "$('new-tab').hidden"))
        # A page that is part of Settings (Ad blocking) stays in its tab.
        window._switch_tab(window.tabs.index(tab))
        self.from_settings(host, "adblock")
        self.wait_for(lambda: tab.workspace_name == "adblock")
        self.ready(tab.workspace_controller)
        self.assertTrue(self.value(tab.workspace_controller, "$('new-tab').hidden"))

    def test_middle_or_ctrl_click_in_settings_opens_a_page_in_a_new_tab(self):
        window, tab, host = self.opened("settings")
        count = len(window.tabs)

        def press(page, event):
            self.ready(host)
            selector = f'button[data-action=open_page][data-page="{page}"]'
            button = f"document.querySelector('{selector}')"
            self.wait_for(lambda: self.value(host, f"!{button}.disabled"))
            self.value(host, f"{button}.dispatchEvent(new MouseEvent({event})); true")

        # Middle-click: a new tab beside Settings, which stays in front, as
        # links in Chrome's settings do.
        press("history", "'auxclick', {button: 1, bubbles: true}")
        self.wait_for(lambda: len(window.tabs) == count + 1)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertEqual(tab.workspace_name, "settings")
        self.assertEqual(
            window.tabs[window.tabs.index(tab) + 1].workspace_name, "history"
        )
        # Ctrl+click as well.
        press("bookmarks", "'click', {ctrlKey: true, bubbles: true}")
        self.wait_for(lambda: len(window.tabs) == count + 2)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertEqual(tab.workspace_name, "settings")
        self.assertIn("bookmarks", [t.workspace_name for t in window.tabs])
        # One already open in a tab: that tab is shown.
        press("history", "'auxclick', {button: 1, bubbles: true}")
        self.wait_for(lambda: window.tabs[window.current_tab_index] is not tab)
        self.assertEqual(len(window.tabs), count + 2)
        self.assertEqual(
            window.tabs[window.current_tab_index].workspace_name, "history"
        )

    def test_history_downloads_and_bookmarks_are_places_not_settings_pages(self):
        # Design review (Must): History, Downloads and Bookmarks were framed
        # as settings pages, with "‹ Settings" above their titles and an ×
        # inside a tab that has one. They are places of their own: no
        # breadcrumb and no inner ×; a page that is a setting (Ad blocking)
        # keeps its way back into Settings, and so does History shown in the
        # Settings tab, opened from there.
        link = "!!document.querySelector('.steed-settings-link')"
        shown = "!document.getElementById('close').hidden"
        window = self.window()
        for name in ("history", "downloads", "bookmarks"):
            tab = window._new_tab(url="steed:" + name, return_tab=True)
            host = tab.workspace_controller
            self.ready(host)
            self.settle(0.3)
            self.assertFalse(self.value(host, link), name)
            self.assertFalse(self.value(host, shown), name)
        tab = window._new_tab(url="steed:adblock", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        self.wait_for(lambda: self.value(host, link))
        self.assertFalse(self.value(host, shown))
        window, tab, host = self.opened("settings")
        self.from_settings(host, "history")
        self.wait_for(lambda: tab.workspace_name == "history")
        page = tab.workspace_controller
        self.ready(page)
        self.wait_for(lambda: self.value(page, link))

    def test_history_is_a_timeline_whose_rows_offer_their_actions_in_place(self):
        # Design review: History was a dated table (Time / Page / Address);
        # Open, Copy address and Remove appeared below it once a row was
        # chosen, moving the page; and Clear history… was red at rest.
        from PyQt6.QtWidgets import QApplication

        window = self.window()
        window.history.record("https://one.test/a", "One")
        window.history.record("https://www.two.test/b", "Two")
        tab = window._new_tab(url="steed:history", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        rows = "[...document.querySelectorAll('tbody tr[data-row]')]"
        self.wait_for(lambda: self.value(host, rows + ".length") == 2)
        self.assertEqual(
            self.value(host, "document.querySelector('table').dataset.variant"),
            "timeline",
        )
        self.assertTrue(self.value(host, "document.querySelector('thead').hidden"))
        # Each page: its time, its title (with its site's icon) and its site.
        self.assertEqual(
            self.value(
                host,
                rows + ".map(r => [...r.cells].slice(1, 3).map(c => c.textContent))",
            ),
            [["Two", "two.test"], ["One", "one.test"]],
        )
        self.assertTrue(
            self.value(host, rows + ".every(r => r.querySelector('.row-icon'))")
        )
        # What a row offers is in it, unseen until it is pointed at.
        actions = rows + "[1].querySelectorAll('.row-actions button')"
        self.assertEqual(
            self.value(host, f"[...{actions}].map(b => b.textContent)"),
            ["Open", "Copy address", "Remove"],
        )
        self.assertEqual(
            self.value(host, f"getComputedStyle({actions}[0]).visibility"), "hidden"
        )
        buttons = (
            "[...document.querySelectorAll('button.control')]"
            ".filter(b => getComputedStyle(b).display !== 'none')"
            ".map(b => [b.textContent, b.dataset.tone])"
        )
        before = self.value(host, buttons)
        self.assertEqual(
            before,
            [["Clear history…", ""], ["Ask your agent to find a page…", ""]],
        )
        self.value(host, rows + "[1].click(); true")
        self.wait_for(lambda: host.source.selected() == "https://one.test/a")
        self.settle(0.3)
        self.assertEqual(self.value(host, buttons), before)  # Nothing moved.
        self.value(host, f"{actions}[1].click(); true")
        self.wait_for(lambda: QApplication.clipboard().text() == "https://one.test/a")
        with patch.object(host.source, "open_url") as opened:
            self.value(host, f"{actions}[0].click(); true")
            self.wait_for(lambda: opened.called)
        self.assertEqual(opened.call_args.args[0], "https://one.test/a")
        self.value(
            host, rows + "[0].querySelectorAll('.row-actions button')[2].click(); true"
        )
        self.wait_for(
            lambda: [e.url for e in window.history.entries()] == ["https://one.test/a"]
        )

    def test_empty_pages_say_what_goes_there_with_a_way_to_start(self):
        # Design review: an empty page was one grey line in a box. It has a
        # glyph, a title, a line and, where there is one, its first step.
        window = self.window()
        tab = window._new_tab(url="steed:downloads", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        if host.source.manager.records:
            self.skipTest("Downloads from another test are listed")
        state = "document.querySelector('.empty-state')"
        self.wait_for(lambda: self.value(host, "!!" + state))
        self.assertEqual(
            self.value(host, state + ".querySelector('.empty-title').textContent"),
            "Nothing downloaded yet",
        )
        self.assertTrue(self.value(host, "!!" + state + ".querySelector('svg')"))
        self.assertFalse(
            self.value(host, "!!document.querySelector('.table-paging:not([hidden])')")
        )
        with patch(
            "browser.downloads.download_dialog.QDesktopServices.openUrl",
            return_value=True,
        ) as opened:
            self.value(host, state + ".querySelector('button').click(); true")
            self.wait_for(lambda: opened.called)
        from browser.downloads import download_manager

        self.assertEqual(
            opened.call_args.args[0].toLocalFile(),
            str(download_manager.download_folder()),
        )
        tab = window._new_tab(url="steed:history", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        self.wait_for(lambda: self.value(host, "!!" + state))
        self.assertEqual(
            self.value(
                host, f"[...{state}.querySelectorAll('p')].map(p => p.textContent)"
            ),
            ["No history yet", "Pages you visit appear here, by day."],
        )
        self.assertFalse(self.value(host, f"!!{state}.querySelector('button')"))

    def test_bookmarks_line_up_their_addresses_and_folders_open_with_a_chevron(self):
        # Design review: a bookmark's address sat under its icon, not its
        # name; a "−" box opened folders; "Unfiled" named those in none.
        window = self.window()
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        pages.add_bookmark(profile, "https://loose.example/", "Loose")
        window, tab, host = self.opened("bookmarks")
        sub = "document.querySelector('.row-sub')"
        self.wait_for(lambda: self.value(host, "!!" + sub))
        self.assertEqual(
            self.value(host, sub + ".textContent"), "https://loose.example/"
        )
        title = "document.querySelector('.row-title')"
        # Where each line's text starts.
        starts = (
            "(node => { const r = document.createRange(); r.selectNodeContents(node);"
            " return r.getBoundingClientRect().left; })"
        )
        self.assertAlmostEqual(
            self.value(host, f"{starts}({sub})"),
            self.value(host, f"{starts}({title})"),
            delta=1,
        )
        self.assertEqual(self.value(host, f"getComputedStyle({sub}).fontSize"), "12px")
        self.assertNotEqual(
            self.value(host, f"getComputedStyle({sub}).color"),
            self.value(host, f"getComputedStyle({title}).color"),
        )
        folders = "[...document.querySelectorAll('tbody tr:not([draggable])')]"
        self.assertIn(
            "Other bookmarks (1)",
            self.value(host, folders + ".map(r => r.textContent)"),
        )
        chevron = "document.querySelector('.row-disclosure')"
        self.assertEqual(self.value(host, chevron + ".textContent"), "")
        self.assertEqual(
            self.value(host, chevron + ".getAttribute('aria-expanded')"), "true"
        )
        self.value(host, chevron + ".click(); true")
        self.wait_for(
            lambda: (
                self.value(host, chevron + ".getAttribute('aria-expanded')") == "false"
            )
        )

    def test_website_permissions_with_nothing_kept_shows_one_empty_state(self):
        # Design review: two near-identical empty boxes, one for each list,
        # with two near-identical sentences. One empty state says it for
        # both; a list shows once it has something.
        window = self.window()
        tab = window._new_tab(url="steed:permissions", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        dialog = host.source
        if dialog.rules or (dialog.sites is not None and dialog.sites.rowCount()):
            self.skipTest("Permissions from another test are kept")
        lists = "document.querySelectorAll('.table-wrap').length"
        self.wait_for(lambda: self.value(host, lists) == 1)
        self.assertEqual(
            self.value(host, "document.querySelectorAll('.empty-state').length"), 1
        )
        self.assertEqual(
            self.value(host, "document.querySelector('.empty-title').textContent"),
            "No website permissions yet",
        )
        self.assertNotIn(
            "Site settings in", self.value(host, "document.body.innerText")
        )
        site_settings = dialog.site_settings
        site_settings.set("a.example", "javascript", "block")
        self.wait_for(lambda: self.value(host, lists) == 1)
        self.wait_for(
            lambda: "a.example" in self.value(host, "document.body.innerText")
        )
        self.assertEqual(
            self.value(host, "document.querySelectorAll('.empty-state').length"), 0
        )
        site_settings.clear("a.example")

    def test_the_file_library_names_its_folder_and_takes_files_from_its_empty_state(
        self,
    ):
        # Design review: an unlabelled, empty dropdown came first, and the
        # empty library said "Add files" with no add button; no drag and drop.
        import tempfile
        from pathlib import Path

        from PyQt6.QtCore import QMimeData, QPointF, Qt
        from PyQt6.QtGui import QDragEnterEvent, QDropEvent

        window, tab, host = self.opened("library")
        source = host.source
        if source.folders.count():
            self.skipTest("Library folders from another test are kept")
        self.assertTrue(source.folder_label.isHidden())
        self.assertTrue(source.folders.isHidden())
        state = "document.querySelector('.empty-state')"
        self.wait_for(lambda: self.value(host, "!!" + state))
        self.assertEqual(
            self.value(host, state + ".querySelector('.empty-title').textContent"),
            "No files yet",
        )
        self.assertEqual(
            self.value(
                host,
                "getComputedStyle(document.querySelector('.table-wrap.drop-zone'))"
                ".borderTopStyle",
            ),
            "dashed",
        )
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        first = Path(folder.name) / "notes.txt"
        first.write_text("Synthetic notes")
        with patch(
            "browser.agents.tasks.file_library_ui.QFileDialog.getOpenFileNames",
            return_value=([str(first)], ""),
        ):
            self.value(host, state + ".querySelector('button').click(); true")
            self.wait_for(lambda: source.files.topLevelItemCount() == 1)
        # A first folder was made for it, now named above its list.
        self.assertEqual(source.folders.currentText(), "My files")
        self.assertFalse(source.folder_label.isHidden())
        self.assertIn("Folder", self.value(host, "document.body.innerText"))
        # Files dropped on the page are added the same way.
        second = Path(folder.name) / "plan.txt"
        second.write_text("Synthetic plan")
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(second))])
        view = host.surface.view
        target = view.focusProxy() or view
        point = QPointF(40, 40)
        enter = QDragEnterEvent(
            point.toPoint(),
            Qt.DropAction.CopyAction,
            data,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, enter)
        self.assertTrue(enter.isAccepted())
        self.wait_for(
            lambda: self.value(host, "document.body.classList.contains('dropping')")
        )
        drop = QDropEvent(
            point,
            Qt.DropAction.CopyAction,
            data,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, drop)
        self.wait_for(lambda: source.files.topLevelItemCount() == 2)
        self.wait_for(
            lambda: not self.value(host, "document.body.classList.contains('dropping')")
        )

    def test_new_skill_offers_its_two_ways_as_tabs_and_dims_the_window(self):
        # Design review (Must): New Skill had no scrim, labels sat 4px above
        # their fields, and its two ways (a box, then "Or describe it…")
        # had no order.
        from browser.surfaces.html_dialog import Scrim

        window, tab, host = self.opened("skills")
        editor = host.source.new()
        dialog = editor._html_host
        self.ready(dialog)
        self.assertTrue(dialog.isModal())
        self.wait_for(lambda: any(s.isVisible() for s in window.findChildren(Scrim)))
        self.assertEqual(
            self.value(
                dialog,
                "[...document.querySelectorAll('[role=tab]')].map(t => t.textContent)",
            ),
            ["Write it", "Describe it"],
        )
        gap = (
            "(() => { const label = [...document.querySelectorAll('.form-label')]"
            ".find(p => p.textContent.startsWith('Name'));"
            " return label.nextElementSibling.getBoundingClientRect().top"
            " - label.getBoundingClientRect().bottom; })()"
        )
        self.assertAlmostEqual(self.value(dialog, gap), 8, delta=1)
        self.value(dialog, "document.querySelectorAll('[role=tab]')[1].click(); true")
        self.wait_for(lambda: editor.ways.currentIndex() == 1)
        self.wait_for(
            lambda: self.value(dialog, "document.body.innerText").count(
                "Write it for me"
            )
        )
        dialog.reject()
        self.wait_for(
            lambda: not any(s.isVisible() for s in window.findChildren(Scrim))
        )

    def test_closing_a_page_in_the_settings_tab_goes_back_to_settings(self):
        window, tab, host = self.opened("settings")
        self.from_settings(host, "tab-groups")
        self.wait_for(lambda: tab.workspace_name == "tab-groups")
        page = tab.workspace_controller
        self.ready(page)
        # Escape goes back to Settings, not to a New Tab (the tab's own ×
        # closes the tab; the page has none of its own).
        self.value(
            page,
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));"
            " true",
        )
        self.wait_for(lambda: tab.workspace_name == "settings")
        self.assertEqual((tab.workspace_back, tab.workspace_forward), ([], []))
        self.assertEqual(window.address_bar.address_input.text(), "steed:settings")

    def test_closing_the_settings_tab_frees_its_page(self):
        # Kept hidden once its tab had gone, Settings held a page process of
        # its own for the rest of the session.
        window, tab, host = self.opened("settings")
        surface = window.settings_dialog.surface
        window._new_tab(url="about:blank")
        # Shown in place from Settings, another page keeps it for Back.
        window._switch_tab(window.tabs.index(tab))
        self.from_settings(host, "access")
        self.wait_for(lambda: tab.workspace_name == "access")
        for _ in range(5):
            QApplication.processEvents()
        self.assertIsNotNone(window.settings_dialog)
        self.assertFalse(surface.disposed)
        window._close_tab(window.tabs.index(tab))
        self.wait_for(lambda: window.settings_dialog is None and surface.disposed)
        # Opened again, it is built afresh.
        window._open_settings("privacy")
        self.assertEqual(window.settings_dialog._section, "privacy")
        self.ready(window.settings_dialog)

    def test_back_to_settings_finds_the_section_you_left(self):
        window, tab, host = self.opened("settings")
        window.settings_dialog.open_section("agents")
        # Agent permissions, from Settings → Agents, takes the Settings tab.
        self.from_settings(host, "access")
        self.wait_for(lambda: tab.workspace_name == "access")
        window._go_back()
        self.assertEqual(tab.workspace_name, "settings")
        # Back where you were, not at General.
        self.assertEqual(window.settings_dialog._section, "agents")
        # Settings opened afresh still starts where it is asked to.
        window._open_settings("privacy")
        self.assertEqual(window.settings_dialog._section, "privacy")

    def test_restored_tabs_show_what_they_showed_two_of_a_page_too(self):
        from browser.window.browser_window import BrowserWindow

        window = self.window()
        window._open_management("history")  # Ctrl+H: a tab of its own.
        window._open_settings()
        tab = window.tabs[window.current_tab_index]
        # History from Settings as well, in the Settings tab.
        self.from_settings(window.settings_dialog, "history")
        self.wait_for(lambda: tab.workspace_name == "history")
        window.config.set("restore_tabs_on_startup", True)
        window._save_current_tabs()
        saved = window.tab_manager.get_saved_tabs()
        self.assertEqual([s.url for s in saved].count("steed:history"), 2)
        window.close()
        restored = BrowserWindow()
        self.windows.append(restored)
        # Each tab as it was, the two History tabs too.
        self.assertEqual(
            [(t.tab_id, t.workspace_name) for t in restored.tabs],
            [(s.tab_id, workspace_name(s.url)) for s in saved],
        )

    def test_saved_sessions_name_steed_pages_as_their_tabs_do(self):
        window, tab, host = self.opened("tab-groups")
        window._save_current_tabs()
        saved = {
            state.url: state.title for state in window.tab_manager.get_saved_tabs()
        }
        self.assertEqual(saved["steed:tab-groups"], "Tab groups")

    def test_the_keyboard_goes_to_the_page_a_shortcut_opens(self):
        from PyQt6.QtGui import QAction
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QApplication

        window = self.window()
        window.activateWindow()
        page = window.tabs[0]
        self.wait_for(lambda: not page.is_loading)
        page.setFocus()
        self.wait_for(lambda: page.isAncestorOf(QApplication.focusWidget()))

        def typed_into(host, text):
            view = host.surface.view
            self.wait_for(lambda: view.isAncestorOf(QApplication.focusWidget()))
            search = "document.activeElement.placeholder.startsWith('Search')"
            self.wait_for(lambda: self.value(host, search))
            QTest.keyClicks(QApplication.focusWidget(), text)
            self.wait_for(lambda: host.source.search.text() == text)

        def shortcut(keys):
            next(
                action
                for action in window.findChildren(QAction)
                if action.shortcut().toString() == keys
            ).trigger()

        shortcut("Ctrl+H")  # History, from a web page: its search box.
        history = window.tabs[window.current_tab_index].workspace_controller
        self.ready(history)
        typed_into(history, "news")
        shortcut("Ctrl+Shift+O")  # Bookmarks, from History.
        bookmarks = window.tabs[window.current_tab_index].workspace_controller
        self.ready(bookmarks)
        typed_into(bookmarks, "docs")
        # Back to the open History page: on its search box again.
        shortcut("Ctrl+H")
        self.wait_for(
            lambda: (
                window.tabs[window.current_tab_index].workspace_controller is history
            )
        )
        self.wait_for(lambda: self.value(history, "document.activeElement.value"))
        self.assertEqual(self.value(history, "document.activeElement.value"), "news")
        # Switching tabs and closing one keep the keyboard in the page shown,
        # never in the tab strip.
        window._switch_tab(window.tabs.index(page))
        self.assertTrue(page.isAncestorOf(QApplication.focusWidget()))
        window._switch_tab(window.tabs.index(page) + 1)
        window._close_tab(window.current_tab_index)
        shown = window.tabs[window.current_tab_index]
        self.wait_for(lambda: shown.isAncestorOf(QApplication.focusWidget()))

    def test_keyboard_tabs_skip_disabled_sections_and_keep_visible_focus(self):
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        layout = QVBoxLayout(source)
        tabs = QTabWidget()
        for title in ("First", "Unavailable", "Last"):
            tabs.addTab(QWidget(), title)
        tabs.setTabEnabled(1, False)
        layout.addWidget(tabs)
        source.show()
        host = source.presentation_host()
        self.ready(host)
        self.value(
            host,
            "const tab=document.querySelector('[role=tab][aria-selected=true]'); tab.focus(); tab.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true})); true",
        )
        self.wait_for(lambda: tabs.currentIndex() == 2)
        self.wait_for(
            lambda: self.value(
                host,
                "document.activeElement.textContent === 'Last' && document.activeElement.getAttribute('role') === 'tab'",
            )
        )
        self.value(
            host,
            "document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Home', bubbles:true})); true",
        )
        self.wait_for(lambda: tabs.currentIndex() == 0)
        source.reject()

    def test_every_management_route_renders_html_without_native_controller_window(self):
        window = self.window()
        # Passwords is a full page of its own (see test_password_assistant).
        for name in (name for name in PAGES if name != "passwords"):
            with self.subTest(page=name):
                tab = window._new_tab(url="steed:" + name, return_tab=True)
                host = tab.workspace_controller
                self.ready(host)
                self.assertEqual(tab.workspace_name, name)
                self.assertFalse(QDialog.isVisible(host.source))
                self.assertFalse(host.isWindow())
                self.assertTrue(host.surface.profile.isOffTheRecord())
                self.assertEqual(self.value(host, "state.workspace"), name)
                # One page design: a centred column, no sidebar, and (with
                # Global and Work here) which profile the page shows.
                self.assertTrue(
                    self.value(host, "document.getElementById('workspace-nav').hidden")
                )
                self.assertEqual(
                    self.value(host, "document.getElementById('scope').textContent"),
                    "All profiles" if name in SHARED_PAGES else "Profile: Global",
                )
                self.assertIs(
                    window._new_tab(url="steed:" + name, return_tab=True), tab
                )
                window._close_tab(window.tabs.index(tab))
                self.assertTrue(host.surface.disposed)

    def test_cookie_menu_and_download_shortcut_open_pages(self):
        window = self.window()
        window._view_cookies()
        self.assertEqual(
            window.tabs[window.current_tab_index].workspace_name, "cookies"
        )
        action = next(
            a for a in window.actions() if a.shortcut().toString() == "Ctrl+J"
        )
        action.trigger()
        self.assertEqual(
            window.tabs[window.current_tab_index].workspace_name, "downloads"
        )

    def test_cookies_page_receives_live_profile_cookies_and_deletes_selected_cookie(
        self,
    ):
        window, _, host = self.opened("cookies")
        page = window._new_tab(url=self.origin + "/cookie", return_tab=True)
        self.wait_for(lambda: not page.is_loading and page.url().path() == "/cookie")
        source = host.source
        self.wait_for(
            lambda: any(
                cookie.name == "task_cookie" for cookie in source.displayed_cookies
            )
        )
        cookie_tab = next(tab for tab in window.tabs if tab.workspace_name == "cookies")
        window._switch_tab(window.tabs.index(cookie_tab))
        self.wait_for(
            lambda: self.value(
                host, "document.body.textContent.includes('task_cookie')"
            )
        )
        self.value(
            host,
            "[...document.querySelectorAll('tbody tr')].find(row => row.textContent.includes('task_cookie')).click(); true",
        )
        self.wait_for(lambda: bool(source.table.selectedItems()))
        with patch(
            "browser.profiles.cookie_dialog.QMessageBox.question",
            return_value=MessageBox.StandardButton.Yes,
        ):
            self.click(host, source.delete_btn)
            self.wait_for(
                lambda: (
                    not any(
                        cookie.name == "task_cookie"
                        for cookie in source.displayed_cookies
                    )
                )
            )

    def test_history_filters_and_opens_without_recording_internal_pages(self):
        window = self.window()
        window.history.record("https://history.example.test/report", "Quarterly report")
        window.history.record("https://other.example.test/", "Other")
        tab = window._new_tab(url="steed:history", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        source = host.source
        token = self.control(host, source.search)
        selector = json.dumps('[data-control="' + token + '"]')
        self.value(
            host,
            f'const input=document.querySelector({selector}); input.value="quarterly"; input.dispatchEvent(new Event("input")); true',
        )
        # The page, under its day's heading.
        self.wait_for(lambda: source.items.rowCount() == 2)
        source.items.selectRow(1)
        with patch.object(window, "_navigate_tab_to_url") as opened:
            source.open_selected()
            # That tab goes there, as in other browsers' History.
            self.wait_for(lambda: opened.called)
            opened.assert_called_once_with(tab, "https://history.example.test/report")
        self.assertEqual(len(window.history.entries()), 2)

    def test_a_second_profile_names_the_profile_a_page_belongs_to(self):
        window, tab, host = self.opened("history")
        self.assertEqual(window.profile_manager.list_profiles(), ["global", "work"])
        self.wait_for(
            lambda: (
                self.value(host, "document.getElementById('scope').textContent")
                == "Profile: Global"
            )
        )
        self.assertFalse(self.value(host, "document.getElementById('scope').hidden"))
        self.assertIn(
            "belongs to this profile",
            self.value(host, "document.getElementById('scope').title"),
        )

    def test_profile_switch_disposes_pages_and_private_library_is_unavailable(self):
        window, tab, host = self.opened("library")
        window._switch_to_profile("work")
        self.assertTrue(host.closed)
        self.assertTrue(host.surface.disposed)
        window._switch_to_profile("search")
        tab = window._new_tab(url="steed:library", return_tab=True)
        self.ready(tab.workspace_controller)
        self.assertTrue(
            self.value(
                tab.workspace_controller,
                "document.body.textContent.includes('regular profile')",
            )
        )

    def test_save_keeps_a_page_open_in_its_tab(self):
        from browser.surfaces.management_pages import SAVE_STAYS

        for name in sorted(SAVE_STAYS):
            with self.subTest(page=name):
                window, tab, host = self.opened(name)
                count = len(window.tabs)
                host.source.accept()  # What the page's Save does once saved.
                self.wait_for(
                    lambda tab=tab, host=host: (
                        tab.workspace_controller is not None
                        and tab.workspace_controller is not host
                    )
                )
                for _ in range(20):  # A page that leaves does so on a later turn.
                    QApplication.processEvents()
                self.assertTrue(host.closed)
                self.assertEqual(tab.workspace_name, name)
                self.assertEqual(len(window.tabs), count)
                self.ready(tab.workspace_controller)
                self.assertEqual(
                    window.address_bar.address_input.text(), "steed:" + name
                )
        # Cancel (and Close) still leave the page.
        window, tab, host = self.opened("adblock")
        host.source.reject()
        self.wait_for(lambda: tab.workspace_name is None)

    def test_opening_from_history_or_bookmarks_goes_there_in_that_tab(self):
        window, tab, host = self.opened("history")
        page = self.origin + "/from-history"
        window.history.record(page, "From history")
        history = host.source
        history.refresh()
        history.items.selectRow(1)  # Under Today.
        count = len(window.tabs)
        history.open_selected()
        # As other browsers' History: that tab goes there, no tab is added.
        self.wait_for(lambda: tab.workspace_name is None)
        self.wait_for(lambda: tab.url().toString() == page)
        self.assertEqual(len(window.tabs), count)
        profile = window.profile_manager.current_profile_name
        window.profile_manager.registry.start_pages.add_bookmark(
            profile, self.origin + "/from-bookmarks", "From bookmarks"
        )
        tab = window._new_tab(url="steed:bookmarks", return_tab=True)
        host = tab.workspace_controller
        self.ready(host)
        bookmarks = host.source
        bookmarks.refresh()
        bookmarks.items.setCurrentRow(0)
        count = len(window.tabs)
        # Open in New Tab when that is what you ask for: the list stays.
        bookmarks.open_selected(new_tab=True)
        self.wait_for(lambda: len(window.tabs) == count + 1)
        self.assertEqual(tab.workspace_name, "bookmarks")
        bookmarks.open_selected()
        self.wait_for(lambda: tab.workspace_name is None)
        self.wait_for(lambda: tab.url().toString() == self.origin + "/from-bookmarks")
        self.assertEqual(len(window.tabs), count + 1)

    def test_a_middle_click_or_ctrl_click_opens_a_bookmark_behind_the_list(self):
        # As in Chrome's bookmark manager (everyday review, round 10): a
        # middle-click or Ctrl+click opens a bookmark in a tab behind the
        # list, and Shift+Enter in a new window; the list stays in front.
        window, tab, host = self.opened("bookmarks")
        profile = window.profile_manager.current_profile_name
        window.profile_manager.registry.start_pages.add_bookmark(
            profile, self.origin + "/behind", "Behind"
        )
        # A bookmark's row (the folders are rows too, on the left).
        row = "document.querySelector('tr[data-row][draggable=true]')"
        self.wait_for(lambda: self.value(host, f"!!{row}"))
        count = len(window.tabs)
        self.value(
            host,
            f"{row}.dispatchEvent(new MouseEvent('auxclick',"
            " {button: 1, bubbles: true, cancelable: true})); true",
        )
        self.wait_for(lambda: len(window.tabs) == count + 1)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertEqual(tab.workspace_name, "bookmarks")
        self.value(
            host,
            f"{row}.dispatchEvent(new MouseEvent('click',"
            " {ctrlKey: true, detail: 1, bubbles: true})); true",
        )
        self.wait_for(lambda: len(window.tabs) == count + 2)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        with patch.object(window, "_open_window", return_value=None) as opened:
            self.value(
                host,
                f"{row}.dispatchEvent(new KeyboardEvent('keydown',"
                " {key: 'Enter', shiftKey: true, bubbles: true})); true",
            )
            self.wait_for(lambda: opened.called)
        opened.assert_called_once_with(profile, states=[])
        self.assertEqual(tab.workspace_name, "bookmarks")

    def test_an_action_that_opens_nothing_keeps_the_page_and_close_leaves(self):
        window, tab, host = self.opened("tab-groups")
        host.source.accept()  # As an action that ends the page's form does.
        self.wait_for(
            lambda: (
                tab.workspace_controller is not None
                and tab.workspace_controller is not host
            )
        )
        self.assertEqual(tab.workspace_name, "tab-groups")
        self.ready(tab.workspace_controller)
        # Close leaves the page.
        host = tab.workspace_controller
        close = next(
            button
            for button in host.source.findChildren(QPushButton)
            if button.text() == "Close"
        )
        close.click()
        self.wait_for(lambda: tab.workspace_name is None)

    def test_password_menu_opens_the_built_in_password_page(self):
        window = self.window()
        window._open_management("passwords")
        tab = window.tabs[window.current_tab_index]
        self.assertEqual(tab.workspace_name, "passwords")
        self.assertEqual(type(tab.workspace_controller).__name__, "PasswordsPage")

    def test_hidden_page_refreshes_live_data_when_reopened(self):
        window, tab, host = self.opened("history")
        window._new_tab(url="steed:settings")
        window.history.record("https://new.example.test/", "New report")
        window._switch_tab(window.tabs.index(tab))
        self.wait_for(
            lambda: self.value(host, "document.body.textContent.includes('New report')")
        )

    def test_reload_retries_unavailable_backend_without_replaying_actions(self):
        window = self.window()
        with patch(
            "browser.surfaces.management_pages.controller",
            side_effect=ValueError("Synthetic unavailable backend"),
        ):
            tab = window._new_tab(url="steed:downloads", return_tab=True)
        old = tab.workspace_controller
        self.ready(old)
        self.assertTrue(old.source.page_unavailable)
        window._reload()
        self.assertTrue(old.closed)
        self.ready(tab.workspace_controller)
        self.assertEqual(tab.workspace_controller.source.windowTitle(), "Downloads")

    def test_website_navigation_cannot_open_any_management_bridge(self):
        window = self.window()
        page = window.tabs[0].page()
        from PyQt6.QtWebEngineCore import QWebEnginePage

        for name in PAGES:
            with (
                self.subTest(page=name),
                patch.object(window, "_navigate_tab_to_url") as navigate,
            ):
                self.assertFalse(
                    page.acceptNavigationRequest(
                        QUrl("steed://" + name + "/"),
                        QWebEnginePage.NavigationType.NavigationTypeLinkClicked,
                        True,
                    )
                )
                navigate.assert_not_called()
                self.assertIn(name, WORKSPACES)
                self.assertEqual(workspace_name("steed:" + name), name)

    def test_inputs_and_confirmation_prompts_render_html_and_return_native_values(self):
        window = self.window()
        observed = []

        def answer():
            if not window._html_dialogs:
                QTimer.singleShot(10, answer)
                return
            host = window._html_dialogs[-1]
            if not host.surface.ready:
                QTimer.singleShot(10, answer)
                return
            source = host.source
            self.assertFalse(QDialog.isVisible(source))
            observed.append(type(source))
            if isinstance(source, InputDialog):
                source.setTextValue("Synthetic answer")
                source.accept()
            else:
                source.button(MessageBox.StandardButton.No).click()

        QTimer.singleShot(10, answer)
        value, accepted = InputDialog.getText(window, "Name", "Name:")
        self.assertTrue(accepted)
        self.assertEqual(value, "Synthetic answer")
        QTimer.singleShot(10, answer)
        self.assertEqual(
            MessageBox.question(window, "Confirm", "Keep this?"),
            MessageBox.StandardButton.No,
        )
        self.assertEqual(observed, [InputDialog, MessageBox])

    def test_bookmark_search_enter_opens_the_first_match_in_that_tab(self):
        window = self.window()
        window.profile_manager.registry.start_pages.add_bookmark(
            "global", "https://bookmark.example.test/", "Report"
        )
        tab = window._manage_bookmarks()
        host = tab.workspace_controller
        self.ready(host)
        token = self.control(host, host.source.search)
        selector = json.dumps('[data-control="' + token + '"]')
        self.value(
            host,
            f'const field=document.querySelector({selector}); field.value="Report"; field.dispatchEvent(new Event("input")); true',
        )
        self.wait_for(lambda: host.source.items.count() == 1)
        with patch.object(window, "_navigate_tab_to_url") as opened:
            self.value(
                host,
                f'document.querySelector({selector}).dispatchEvent(new KeyboardEvent("keydown", {{key:"Enter"}})); true',
            )
            self.wait_for(lambda: opened.called)
            opened.assert_called_once_with(tab, "https://bookmark.example.test/")

    def test_a_bookmark_row_menu_opens_where_it_was_right_clicked(self):
        from PyQt6.QtCore import QPoint

        window = self.window()
        window.profile_manager.registry.start_pages.add_bookmark(
            "global", "https://bookmark.example.test/", "Report"
        )
        tab = window._manage_bookmarks()
        host = tab.workspace_controller
        self.ready(host)
        self.wait_for(lambda: host.source.items.count() == 1)
        bookmark = "tr[data-row][draggable=true]"  # Not a folder's row.
        self.wait_for(
            lambda: self.value(host, f"!!document.querySelector('{bookmark}')")
        )
        # A right-click on the row, as the page gets it.
        x, y = self.value(
            host,
            f"(() => {{ const row = document.querySelector('{bookmark}');"
            " const box = row.getBoundingClientRect();"
            " const x = Math.round(box.left + 40), y = Math.round(box.top + 5);"
            " row.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true,"
            " button: 2, clientX: x, clientY: y})); return [x, y]; })()",
        )
        # Steed's menu, where the click was on the screen (not its corner).
        self.wait_for(lambda: window._html_menu is not None)
        self.assertIs(window._html_menu.stack[0], host.source.menu)
        self.assertEqual(
            window._html_menu.anchor, host.surface.view.mapToGlobal(QPoint(x, y))
        )
        self.assertIn("Edit…", [a.text() for a in host.source.menu.actions()])
        window._html_menu.close()

    def test_html_permission_review_requires_an_explicit_user_click(self):
        # Opened at once (Settings → Agents → When an agent asks for approval).
        self.registry.config.set("agent_approvals", "page")
        self.window()
        task = self.command("task.create", objective="Review access through HTML")
        grant = self.request(task.task_id, profile="existing:work")
        self.wait_for(lambda: self.registry.task_approvals.dialog is not None)
        source = self.registry.task_approvals.dialog
        host = source.presentation_host()
        self.ready(host)
        self.assertEqual(
            self.service.store.grant(task.task_id, grant.grant_id).status, "requested"
        )
        self.assertFalse(QDialog.isVisible(source))
        self.click(host, source.approve_button)
        self.wait_for(
            lambda: (
                self.service.store.grant(task.task_id, grant.grant_id).status
                == "approved"
            )
        )

    def test_html_agent_secret_answer_is_not_published(self):
        from browser.agents.chat.agent_request import AgentRequestDialog

        window = self.window()
        answers = []
        source = AgentRequestDialog(
            {
                "method": "item/tool/requestUserInput",
                "params": {
                    "questions": [
                        {
                            "id": "secret",
                            "question": "Synthetic secret?",
                            "isSecret": True,
                        }
                    ]
                },
            },
            answers.append,
            window,
        )
        source.answers["secret"][1].setText("synthetic-secret-value")
        source.show()
        host = source.presentation_host()
        self.ready(host)
        self.assertNotIn(
            "synthetic-secret-value", self.value(host, "JSON.stringify(state)")
        )
        self.click(host, source.allow)
        self.wait_for(lambda: bool(answers))
        self.assertEqual(
            answers[0], {"answers": {"secret": {"answers": ["synthetic-secret-value"]}}}
        )

    def test_enter_in_an_agents_question_sends_the_answer(self):
        # Enter in the answer field did nothing: "Send answer" wasn't the
        # dialog's main button.
        from browser.agents.chat.agent_request import AgentRequestDialog

        window = self.window()
        answers = []
        source = AgentRequestDialog(
            {
                "method": "item/tool/requestUserInput",
                "params": {"questions": [{"id": "city", "question": "Which city?"}]},
            },
            answers.append,
            window,
        )
        # The main button (it reads as one, too).
        self.assertTrue(source.allow.property("primary"))
        source.show()
        host = source.presentation_host()
        self.ready(host)
        field = json.dumps(
            "[data-control="
            + chr(34)
            + self.control(host, source.answers["city"][1])
            + chr(34)
            + "]"
        )
        self.value(
            host,
            f"""(() => {{ const box = document.querySelector({field});
              box.value = 'Lisbon'; box.dispatchEvent(new Event('input', {{bubbles: true}}));
              return true; }})()""",
        )
        self.wait_for(lambda: source.answers["city"][1].text() == "Lisbon")
        self.value(
            host,
            f"""document.querySelector({field}).dispatchEvent(new KeyboardEvent(
              'keydown', {{key: 'Enter', bubbles: true}})); true""",
        )
        self.wait_for(lambda: bool(answers))
        self.assertEqual(answers[0], {"answers": {"city": {"answers": ["Lisbon"]}}})

    def test_large_tables_page_and_refuse_stale_row_targets(self):
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        table = QTableWidget(501, 1)
        for index in range(501):
            table.setItem(index, 0, QTableWidgetItem(f"Row {index}"))
        QVBoxLayout(source).addWidget(table)
        source.show()
        host = source.presentation_host()
        self.ready(host)
        target = self.control(host, table)
        stale = self.control(host, table.item(0, 0))
        table.selectRow(0)
        host.command(
            {
                "context": host.context,
                "sequence": host.sequence + 1,
                "action": "page",
                "id": target,
                "value": 1,
            }
        )
        self.wait_for(lambda: self.value(host, "state.children[0].offset") == 500)
        self.assertEqual(
            self.value(host, "state.children[0].rows[0].cells[0]"), "Row 500"
        )
        self.assertEqual(table.currentRow(), -1)
        host.command(
            {
                "context": host.context,
                "sequence": host.sequence + 1,
                "action": "select",
                "id": target,
                "item": stale,
            }
        )
        self.assertEqual(table.currentRow(), -1)

    def test_tables_leave_out_hidden_columns_and_show_row_icons(self):
        from PyQt6.QtGui import QIcon

        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        table = QTableWidget(2, 3)
        table.setHorizontalHeaderLabels(["Name", "Size", "Problem"])
        table.setProperty("row_icons", True)
        image = QPixmap(16, 16)
        image.fill()
        icon = QIcon(image)
        for row, name in enumerate(("a.pdf", "b.txt")):
            for column, text in enumerate((name, "1 KB", "")):
                table.setItem(row, column, QTableWidgetItem(text))
            table.item(row, 0).setIcon(icon)
        table.setColumnHidden(2, True)
        QVBoxLayout(source).addWidget(table)
        source.show()
        host = source.presentation_host()
        self.ready(host)
        self.assertEqual(
            self.value(host, "state.children[0].headers"), ["Name", "Size"]
        )
        self.assertEqual(
            self.value(host, "state.children[0].rows[1].cells"), ["b.txt", "1 KB"]
        )
        # One copy of the icon, named by both rows, drawn before each name.
        self.assertEqual(
            self.value(host, "Object.keys(state.children[0].icons).length"), 1
        )
        self.wait_for(
            lambda: (
                self.value(host, "document.querySelectorAll('img.row-icon').length")
                == 2
            )
        )
        self.assertTrue(
            self.value(
                host,
                "document.querySelector('img.row-icon').src"
                ".startsWith('data:image/png;base64,')",
            )
        )
        table.setColumnHidden(2, False)
        host.publish()
        self.wait_for(lambda: self.value(host, "state.children[0].headers.length") == 3)

    def test_image_previews_render_as_raster_and_clear_from_state_and_cache(self):
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window = self.window()
        source = HtmlSettingsDialog(window)
        image = QImage(20, 20, QImage.Format.Format_RGB32)
        image.fill(0xFF223344)
        preview = QLabel()
        preview.setPixmap(QPixmap.fromImage(image))
        QVBoxLayout(source).addWidget(preview)
        source.show()
        host = source.presentation_host()
        self.ready(host)
        self.wait_for(
            lambda: self.value(host, "document.querySelector('img')?.complete")
        )
        self.assertTrue(
            self.value(
                host, "state.children[0].value.startsWith('data:image/png;base64,')"
            )
        )
        preview.clear()
        host.refresh_sensitive()
        self.wait_for(lambda: self.value(host, "!document.querySelector('img')"))
        self.assertEqual(host.image_cache, {})
