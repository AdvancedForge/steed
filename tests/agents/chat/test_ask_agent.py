"""Asking your agent from anywhere: page menu, "@" in the address bar, and
desktop notifications when it replies or needs you."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMenu
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.window.browser_window import BrowserWindow


class FakeSidebar:
    def __init__(self):
        self._task_id = None
        self.drafts = []
        self.started = 0
        self.attached = []
        self.quotes = []
        self.focused = 0

    def select_task(self, task):
        self._task_id = task

    def set_draft(self, text, version=None, prepared=False):
        self.drafts.append(text)
        self.prepared = prepared
        return True

    def draft_of(self, task):
        return self.drafts[-1] if self.drafts else ""

    def set_draft_for(self, task, text, prepared=False):
        return self.set_draft(text, prepared=prepared)

    def start_chat(self, agent=None):
        self.started += 1
        self._task_id = "new-task"
        return self._task_id

    def focus_composer(self):
        self.focused += 1

    def isVisible(self):
        return True

    def refresh(self):
        pass

    def attach_tab(self, task_id, tab):
        self.attached.append((task_id, tab))

    def attach_quote(self, task_id, quote, words=""):
        self.quotes.append((task_id, quote, words))

    def attach_tabs(self, task_id, tabs):
        self.attached.append((task_id, list(tabs)))


class Shop(BaseHTTPRequestHandler):
    """A product page, and an address that no longer exists (a 404 with the
    site's own "not found" page, as Best Buy answers)."""

    def do_GET(self):
        gone = self.path == "/gone"
        title = "Shop - Page not found" if gone else "Kettle"
        body = f"<title>{title}</title><p>{title}.</p>".encode()
        self.send_response(404 if gone else 200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Request:
    def __init__(self, selection="", link="", editable=None):
        self.selection, self.link = selection, link
        if editable is not None:
            self.isContentEditable = lambda: editable

    def selectedText(self):
        return self.selection

    def linkUrl(self):
        return QUrl(self.link)


class AskAgentTests(unittest.TestCase):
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
        self.tab = self.window.tabs[self.window.current_tab_index]
        self.tab.setHtml(
            "<title>Tide pools</title><p>Anemones and crabs.</p>",
            QUrl("https://example.org/tides"),
        )
        self.wait(
            lambda: (
                self.tab.title() == "Tide pools"
                and self.tab.url().toString() == "https://example.org/tides"
            )
        )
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

    def test_the_page_menu_asks_about_a_selection_link_or_page(self):
        for request, label in (
            (Request(selection="Anemones and crabs."), "About selection"),
            (Request(link="https://example.org/more"), "About this link"),
            (Request(), "About this page"),
        ):
            menu = QMenu()
            menu.addAction("Back")
            menu.addAction("Reload")
            menu.addSeparator()
            # The engine's View page source, found by what it does.
            menu.addAction(webengine.menu_action(self.tab.page(), "view_source"))
            menu.addAction("Inspect")
            self.window._add_ask_agent_item(menu, self.tab, request)
            texts = [a.text() for a in menu.actions()]
            # Ordinary browsing first; the agent's items, under one Ask
            # Agent ▸, before the developer ones at the end.
            self.assertEqual(texts[:2], ["Back", "Reload"])
            self.assertLess(texts.index("Ask agent"), texts.index("View page source"))
            agent = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
            self.assertEqual(agent.actions()[0].text(), label)
            # Nothing of the agent's outside it.
            self.assertEqual(
                [t for t in texts if "agent" in t.lower() or "watch" in t.lower()],
                ["Ask agent"],
            )
        # With no conversation yet: a new chat starts, with an empty message
        # box for your question.
        self.window.ask_agent(self.tab, selection="Anemones and crabs.\nAnd kelp.")
        self.assertEqual(self.sidebar.started, 1)
        (draft,) = self.sidebar.drafts
        self.assertEqual(draft, "")
        # The words are a chip (a short quote under the page's title, not its
        # whole address) that goes before your question, and the page is
        # attached, so the agent has the article it is from.
        self.assertEqual(
            self.sidebar.quotes,
            [
                (
                    "new-task",
                    "From “Tide pools” (page attached):\n> Anemones and crabs.\n"
                    "> And kelp.",
                    "Anemones and crabs.\nAnd kelp.",
                )
            ],
        )
        self.assertEqual(self.sidebar.attached, [("new-task", self.tab)])
        # A long title is shortened in the quote's heading.
        self.tab.setHtml(
            "<title>" + "Philippines ex-president goes on trial " * 4 + "</title>",
            QUrl("https://example.org/tides"),
        )
        self.wait(lambda: self.tab.title().startswith("Philippines"))
        self.window.ask_agent(self.tab, selection="Hague")
        heading = self.sidebar.quotes[-1][1].split("\n")[0]
        self.assertEqual(
            heading,
            "From “Philippines ex-president goes on trial Philippines ex-presi…” "
            "(page attached):",
        )
        self.tab.setHtml(
            "<title>Tide pools</title><p>Anemones and crabs.</p>",
            QUrl("https://example.org/tides"),
        )
        self.wait(lambda: self.tab.title() == "Tide pools")
        # The page itself: the draft says its text goes along, and it does.
        self.window.ask_agent(self.tab, page="")
        self.assertEqual(
            self.sidebar.drafts[-1],
            "About “Tide pools” (page attached)\n\n",
        )
        self.assertEqual(self.sidebar.attached[-1], ("new-task", self.tab))

    def test_a_selection_is_quoted_in_whole_words_and_says_when_shortened(self):
        from PyQt6.QtTest import QTest

        self.tab.setHtml(
            "<title>Horse</title><p id=p>Besides these basic gaits, some horses"
            " perform a two-beat pace, instead of the trot.</p>",
            QUrl("https://example.org/horse"),
        )
        self.wait(lambda: self.tab.title() == "Horse")
        # The drag stopped inside "pace".
        selected = []
        self.tab.page().runJavaScript(
            "(() => { const text = document.getElementById('p').firstChild;"
            " const range = document.createRange(); range.setStart(text, 0);"
            " range.setEnd(text, text.data.indexOf('pace') + 2);"
            " getSelection().removeAllRanges(); getSelection().addRange(range);"
            " return getSelection().toString(); })()",
            selected.append,
        )
        self.wait(lambda: selected)
        self.assertTrue(selected[0].endswith("two-beat pa"))
        menu = QMenu()
        menu.addAction("Back")
        self.window._add_ask_agent_item(menu, self.tab, Request(selection=selected[0]))
        QTest.qWait(500)  # The menu is up a moment before you choose.
        agent = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
        next(a for a in agent.actions() if a.text() == "About selection").trigger()
        self.assertTrue(
            self.sidebar.quotes[-1][1].endswith(
                "\n> Besides these basic gaits, some horses perform a two-beat pace"
            )
        )
        # A long selection is cut at a whole word, and says so.
        self.window.ask_agent(self.tab, selection="horses " * 1000)
        draft = self.sidebar.quotes[-1][1]
        quoted = [line for line in draft.splitlines() if line.startswith("> ")]
        self.assertTrue(quoted[-1].endswith(" horses …"))
        self.assertIn(
            "(Your selection was shortened to its first 3,996 of 7,000 characters;"
            " the whole page is attached.)",
            draft,
        )

    def test_ask_agent_to_fill_extract_and_compare(self):
        menus = []

        def errands(request):
            menu = QMenu()
            menus.append(menu)  # Kept alive while its actions are used.
            menu.addAction("Back")
            self.window._add_ask_agent_item(menu, self.tab, request)
            found = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
            return {a.text(): a for a in found.actions() if not a.isSeparator()}

        plain = errands(Request())
        # One web tab, not in a field: filling a form is still offered, as
        # Welcome's tour says.
        self.assertEqual(
            list(plain),
            [
                "About this page",
                "Fill a form on this page",
                "Extract this",
                "Watch this page…",
            ],
        )
        field = errands(Request(editable=True))
        self.assertIn("Fill this form", field)
        field["Fill this form"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("Fill in the form"))
        self.assertIn("(page attached)", self.sidebar.drafts[-1])
        self.assertEqual(self.sidebar.attached[-1][1], self.tab)
        # Extract This puts its ask in the message box, as Ask Agent ▸ About
        # This Page does, so you can say what to pull out before it goes:
        # the selection quoted, or the page attached.
        errands(Request(selection="Anemones: 4"))["Extract this"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("Pull the key facts"))
        self.assertIn("> Anemones: 4", self.sidebar.quotes[-1][1])
        self.assertTrue(self.sidebar.prepared)
        errands(Request())["Extract this"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("Pull the main facts"))
        self.assertIn("(page attached)", self.sidebar.drafts[-1])
        self.assertEqual(self.sidebar.attached[-1][1], self.tab)
        self.assertTrue(self.sidebar.prepared)
        # With another web tab open, Compare is offered.
        self.window._new_tab(url="https://example.org/other")
        other = self.window.tabs[self.window.current_tab_index]
        self.assertIsNot(other, self.tab)
        self.assertIn("Compare with other tabs…", errands(Request()))
        self.window._close_tab(self.window.tabs.index(other))

    def test_a_selection_is_asked_about_as_words_not_as_a_form(self):
        # A selected word offered "Fill a Form on This Page" (design review):
        # for a selection, Ask Agent ▸ is about the words: Explain, Define (a
        # term of a few words), Translate into your language, Find More Like
        # This; each waits in the message box with the words quoted when
        # answers go to the sidebar (Settings → Agents; beside the words:
        # test_margin_notes).
        self.window.config.set("translate_language", "de")
        self.window.config.set("selection_answers", "sidebar")
        menus = []

        def errands(request):
            menu = QMenu()
            menus.append(menu)
            menu.addAction("Back")
            self.window._add_ask_agent_item(menu, self.tab, request)
            found = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
            return {a.text(): a for a in found.actions() if not a.isSeparator()}

        word = errands(Request(selection="photosynthesis"))
        self.assertEqual(
            list(word),
            [
                "About selection",
                "Explain",
                "Define",
                "Translate into German",
                "Find more like this",
                "Extract this",
                "Watch this…",
            ],
        )
        passage = errands(
            Request(selection="Plants turn light, water and air into sugar and oxygen.")
        )
        self.assertNotIn("Define", passage)
        self.assertNotIn("Fill a form on this page", passage)
        self.assertNotIn("Compare with other tabs…", passage)
        word["Explain"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("Explain this"))
        self.assertIn("> photosynthesis", self.sidebar.quotes[-1][1])
        word["Translate into German"].trigger()
        self.assertTrue(
            self.sidebar.drafts[-1].startswith("Translate this into German.")
        )
        word["Define"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("What does this mean?"))
        word["Find more like this"].trigger()
        self.assertTrue(self.sidebar.drafts[-1].startswith("Find a few more pages"))
        # Typing in a field, a form is still the thing.
        self.assertIn("Fill this form", errands(Request(selection="x", editable=True)))

    def test_a_selection_goes_to_a_chat_about_its_page_and_you_type_there(self):
        providers = self.registry.agent_providers

        def chat(pages):
            return {
                "fresh": True,
                "held": False,
                "seen": {"m1"},
                "requests": {},
                "agent_key": "claude",
                "pages": set(pages),
            }

        chats = {"pizza-form": chat({"https://httpbin.org/forms/post"})}
        self.service.external_tasks.add("pizza-form")
        self.sidebar._task_id = "pizza-form"
        with patch.object(providers, "chats", chats):
            # The chat shown is about another page: a new chat for this one,
            # with the selection, and the keyboard in its message box.
            task = self.window.ask_agent(self.tab, selection="Anemones and crabs.")
            self.assertEqual(task, "new-task")
            self.assertEqual(self.sidebar.started, 1)
            self.assertIn("> Anemones and crabs.", self.sidebar.quotes[-1][1])
            self.assertEqual(self.sidebar.focused, 1)
            # A chat about this page takes more about it.
            chats["tides"] = chat({"https://example.org/tides"})
            self.service.external_tasks.add("tides")
            self.sidebar._task_id = "tides"
            task = self.window.ask_agent(self.tab, selection="And kelp.")
            self.assertEqual(task, "tides")
            self.assertEqual(self.sidebar.started, 1)
            self.assertEqual(self.sidebar.focused, 2)
            # An "@" question follows on in the chat shown, whatever it is about.
            self.sidebar._task_id = "pizza-form"
            with patch.object(self.service, "send_message") as send:
                self.window._navigate_tab_to_url(self.tab, "@ and the crabs?")
                self.wait(lambda: send.called)
            self.assertEqual(send.call_args.args[0], "pizza-form")
            # With the sidebar closed you aren't in that chat: an "@" question
            # about this page doesn't go into a chat about another one, a new
            # chat starts (round 12, everyday: "@ summarise this page" on a
            # BBC article went into the earlier headphones chat).
            with (
                patch.object(self.sidebar, "isVisible", return_value=False),
                patch.object(providers, "full", return_value=False),
                patch.object(self.service, "send_message") as send,
            ):
                self.window._navigate_tab_to_url(self.tab, "@ summarise this page")
                self.wait(lambda: self.sidebar.started == 2)
            send.assert_not_called()
            self.assertEqual(self.sidebar._task_id, "new-task")
            # A chat about this page still takes it, sidebar open or not.
            self.sidebar._task_id = "tides"
            with (
                patch.object(self.sidebar, "isVisible", return_value=False),
                patch.object(self.service, "send_message") as send,
            ):
                self.window._navigate_tab_to_url(self.tab, "@ and the kelp?")
                self.wait(lambda: send.called)
            self.assertEqual(send.call_args.args[0], "tides")
            self.assertEqual(self.sidebar.started, 2)
            self.sidebar._task_id = "pizza-form"
            # Two going, one waiting for you: room is made for a new chat (the
            # waiting one rests), as with room to spare.
            with (
                patch.object(providers, "full", return_value=True),
                patch.object(providers, "idle", return_value=["tides"]),
            ):
                task = self.window.ask_agent(self.tab, selection="Urchins.")
            self.assertEqual(task, "new-task")
            self.assertEqual(self.sidebar.started, 3)
            # With no room for another chat (both busy), the one shown takes it.
            self.sidebar._task_id = "pizza-form"
            with (
                patch.object(providers, "full", return_value=True),
                patch.object(providers, "idle", return_value=[]),
            ):
                task = self.window.ask_agent(self.tab, selection="Starfish.")
            self.assertEqual(task, "pizza-form")
        self.service.external_tasks.difference_update({"pizza-form", "tides"})

    def test_new_tab_errands_ask_which_page_then_carry_on(self):
        from browser.newtab.errands import ANOTHER, ErrandDialog

        self.window._new_tab(url="steed:newtab")
        newtab = self.window.tabs[self.window.current_tab_index]
        # Watch a price: which page, then the watch dialog for it.
        price = self.window.start_errand("price")
        self.assertIsInstance(price, ErrandDialog)
        self.assertIsNotNone(price.presentation_host())  # Steed's own dialog.
        self.assertEqual(price.windowTitle(), "Watch a price")
        self.assertEqual(price.page.itemText(0), "Tide pools (example.org)")
        # A box to paste an address into is there from the start (round 12,
        # ai: "it only lists my tabs, there's no box to paste a web address").
        self.assertFalse(price.address.isHidden())
        self.assertEqual(price.address_label.text(), "Or paste a web address")
        with patch.object(self.window, "watch_page") as watch:
            price.go.click()
        watch.assert_called_once_with(self.tab)
        # The tab in front stays (round 9, ai: "Watch a price" switched to
        # the book's tab by itself); the watch form names the page.
        self.assertIs(self.window.tabs[self.window.current_tab_index], newtab)
        self.assertEqual(self.sidebar.drafts, [])  # No template in the chat.
        # Another page: an address pasted is the page (the choice above says
        # so), checked, then opened and watched; a tab chosen instead clears it.
        price = self.window.start_errand("price")
        price.address.setFocus()
        QTest.keyClicks(price.address, "not a page")
        self.assertEqual(price.page.currentData(), ANOTHER)
        price.go.click()
        self.assertEqual(price.error.text(), "Enter the address of a web page.")
        price.page.setCurrentIndex(0)
        self.assertEqual(price.address.text(), "")
        price.reject()
        # Fill a form: only a tab with a form to fill is offered. This one
        # has none (a search box doesn't count): the address is asked for.
        self.tab.setHtml(
            "<title>Tide pools</title><form role=search><input name=q>"
            "<input name=near></form><p>Anemones and crabs.</p>",
            QUrl("https://example.org/tides"),
        )
        self.wait(lambda: not self.tab.is_loading)
        form = self.window.start_errand("form")
        self.wait(lambda: form.go.isEnabled())
        self.assertEqual(form.page.count(), 1)
        self.assertEqual(form.page.currentData(), ANOTHER)
        self.assertIn("None of your tabs has a form", form.error.text())
        self.assertFalse(form.address.isHidden())
        form.reject()
        orders = self.window._new_tab(url="about:blank", return_tab=True)
        orders.setHtml(
            "<title>Pizza order</title><form><input name=name>"
            "<input name=email type=email><textarea name=notes></textarea></form>",
            QUrl("https://pizza.example/order"),
        )
        self.wait(lambda: orders.title() == "Pizza order" and not orders.is_loading)
        self.window._switch_tab(self.window.tabs.index(self.tab))
        form = self.window.start_errand("form")
        self.wait(lambda: form.go.isEnabled())
        self.assertEqual(
            [form.page.itemText(i) for i in range(form.page.count())],
            ["Pizza order (pizza.example)", "Another page: paste its address below"],
        )
        self.assertEqual(form.error.text(), "")
        # Which page and your notes, then your assistant.
        form.notes.setPlainText("Name: Sam Lee")
        with patch.object(self.window, "ask_agent") as ask:
            form.go.click()
        (tab,), options = ask.call_args
        self.assertIs(tab, orders)
        self.assertTrue(options["question"].startswith("Fill in the form"))
        self.assertTrue(options["question"].endswith("My details:\nName: Sam Lee"))
        # Round 11 (ai): it asks for what it needs rather than claiming to
        # know about you ("I don't have any personal details for you").
        self.assertNotIn("what you know about me", options["question"])
        self.assertIn(
            "Ask me for the rest it needs in one message", options["question"]
        )
        self.assertTrue(options["send"])

    def test_a_shop_or_article_page_is_no_form_to_fill(self):
        from browser.newtab.errands import ANOTHER

        # A product page: its search box (named by its words, in no search
        # form), a quantity, buy once or subscribe, a menu's hidden checkbox
        # and a coupon box nobody can see. An article: its search and its
        # menus' checkboxes. Neither is a form to fill from your notes.
        pages = (
            "<title>Kettle : Shop</title><div><input id=searchbox "
            "name=field-keywords aria-label='Search Shop' placeholder='Search Shop'>"
            "</div><select name=quantity><option>1</option></select>"
            "<input type=radio name=buy checked><input type=radio name=buy>"
            "<input type=checkbox style='opacity:0'><input type=number value=1>"
            "<input name=coupon style='display:none'>"
            "<input name=gift style='visibility:hidden'><p>A steel kettle.</p>",
            "<title>Kettle - Wiki</title><form action=/w/index.php>"
            "<input name=search placeholder='Search Wiki'></form>"
            "<input type=checkbox id=menu><input type=checkbox id=tools>"
            "<p>A kettle boils water.</p>",
        )
        for html in pages:
            with self.subTest(page=html[:30]):
                self.tab.setHtml(html, QUrl("https://shop.example/kettle"))
                title = html[7 : html.index("</title>")]
                self.wait(lambda t=title: self.tab.title() == t)
                self.wait(lambda: not self.tab.is_loading)
                form = self.window.start_errand("form")
                self.wait(lambda form=form: form.go.isEnabled())
                self.assertEqual(form.page.count(), 1)
                self.assertEqual(form.page.currentData(), ANOTHER)
                form.reject()

    def test_an_errand_address_that_does_not_open_says_so(self):
        from browser.newtab.errands import ANOTHER

        server = HTTPServer(("127.0.0.1", 0), Shop)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        price = self.window.start_errand("price")
        price.page.setCurrentIndex(price.page.findData(ANOTHER))
        price.address.setText(origin + "/gone")
        with patch.object(self.window, "watch_page") as watch:
            price.go.click()
            # It waits for the page, then says why it didn't open: it doesn't
            # close without a word.
            self.wait(lambda: "didn't open" in price.error.text())
            self.assertIn("“Shop - Page not found”", price.error.text())
            self.assertTrue(price.isVisible())
            self.assertTrue(price.go.isEnabled())
            watch.assert_not_called()
            # The address fixed: the same tab opens it and the watch form follows.
            tabs = len(self.window.tabs)
            price.address.setText(origin + "/kettle")
            price.go.click()
            self.wait(lambda: watch.called)
        (tab,) = watch.call_args.args
        self.assertEqual(tab.title(), "Kettle")
        self.assertEqual(len(self.window.tabs), tabs)
        self.assertFalse(price.isVisible())

    def test_at_in_the_address_bar_sends_the_question_with_the_page(self):
        self.service.external_tasks.add("connected-task")
        self.sidebar._task_id = "connected-task"
        with patch.object(self.service, "send_message") as send:
            self.window._navigate_tab_to_url(self.tab, "@ summarize this")
            self.wait(lambda: send.called)  # Once the page's text is read.
        send.assert_called_once_with(
            "connected-task",
            "summarize this\n\n[This page: Tide pools — https://example.org/tides]\n"
            "Anemones and crabs.",
        )
        self.assertEqual(self.tab.url().toString(), "https://example.org/tides")
        self.assertEqual(self.sidebar.drafts, [])
        # Asked on New Tab, the question isn't about New Tab: it goes as typed.
        newtab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: newtab.url().scheme() == "steed")
        with patch.object(self.service, "send_message") as send:
            self.window._navigate_tab_to_url(
                newtab, "@ weather in Toronto this weekend?"
            )
            self.wait(lambda: send.called)
        send.assert_called_once_with(
            "connected-task", "weather in Toronto this weekend?"
        )
        # "@" alone there opens the chat to type in, not "On the page “New
        # Tab”": New Tab has no page to ask about.
        self.sidebar.drafts.append("my words")
        focused = self.sidebar.focused
        self.window._navigate_tab_to_url(newtab, "@")
        self.assertEqual(self.sidebar.drafts[-1], "my words")
        self.assertEqual(self.sidebar.focused, focused + 1)
        self.service.external_tasks.discard("connected-task")
        # Incognito has no agents.
        with patch.object(
            self.window.profile_manager, "current_profile_name", "search"
        ):
            self.assertIsNone(self.window.ask_agent(self.tab, page=""))

    def test_at_in_a_new_chat_still_connecting_shows_only_your_question(self):
        # Round 11 (power, shot 129): the box filled with "[This page: …]"
        # and the page's text while Codex connected.
        with patch.object(self.service, "send_message") as send:
            self.window._navigate_tab_to_url(self.tab, "@ summarize this")
            self.wait(lambda: self.sidebar.drafts)  # Once the page is read.
            self.assertEqual(self.sidebar.drafts, ["summarize this"])
            send.assert_not_called()
            self.service.external_tasks.add("new-task")
            try:
                self.wait(lambda: send.called)
            finally:
                self.service.external_tasks.discard("new-task")
        send.assert_called_once_with(
            "new-task",
            "summarize this\n\n[This page: Tide pools — https://example.org/tides]\n"
            "Anemones and crabs.",
        )
        self.assertEqual(self.sidebar.drafts[-1], "")

    def test_at_sends_the_tab_the_question_names(self):
        # Round 10 (everyday): "@ Using my RTINGS tab, list the top 3…" sent
        # the Guardian page in front, and the agent answered from an earlier
        # message ("I didn't re-read the RTINGS tab").
        rtings = self.window._new_tab(url="about:blank", return_tab=True)
        rtings.setHtml(
            "<title>The 6 Best Noise Cancelling Headphones - RTINGS.com</title>"
            "<p>Sony WH-1000XM6: 31 hours.</p>",
            QUrl("https://www.rtings.com/headphones"),
        )
        self.wait(lambda: rtings.url().host() == "www.rtings.com" and rtings.title())
        self.window._switch_tab(self.window.tabs.index(self.tab))
        self.wait(lambda: self.window.tabs[self.window.current_tab_index] is self.tab)
        # Said where you type it, before you send.
        self.assertEqual(
            self.window.named_pages_words("Using my RTINGS tab, list the top 3"),
            "your rtings.com tab",
        )
        self.assertEqual(self.window.named_pages_words("summarize this"), "")
        self.service.external_tasks.add("connected-task")
        self.sidebar._task_id = "connected-task"
        sent = []
        with patch.object(
            self.service, "send_message", side_effect=lambda *a: sent.append(a)
        ):
            self.window._navigate_tab_to_url(
                self.tab, "@ Using my RTINGS tab, list the top 3"
            )
            self.wait(lambda: sent)
            # The tide pools in front go too when the question says so.
            self.window._navigate_tab_to_url(
                self.tab, "@ compare this page with my rtings tab"
            )
            self.wait(lambda: len(sent) == 2)
            # Naming no other tab: the page in front, as always.
            self.window._navigate_tab_to_url(self.tab, "@ summarize this")
            self.wait(lambda: len(sent) == 3)
        rtings_page = (
            "[Attached tab: The 6 Best Noise Cancelling Headphones - RTINGS.com"
            " — https://www.rtings.com/headphones]\nSony WH-1000XM6: 31 hours."
        )
        tides = (
            "[This page: Tide pools — https://example.org/tides]\nAnemones and crabs."
        )
        self.assertEqual(
            sent,
            [
                (
                    "connected-task",
                    "Using my RTINGS tab, list the top 3\n\n" + rtings_page,
                ),
                (
                    "connected-task",
                    f"compare this page with my rtings tab\n\n{tides}\n\n{rtings_page}",
                ),
                ("connected-task", f"summarize this\n\n{tides}"),
            ],
        )
        self.service.external_tasks.discard("connected-task")

    def test_at_in_incognito_searches_your_words_and_says_agents_are_off(self):
        navigated = []
        with (
            patch.object(self.window.profile_manager, "current_profile_name", "search"),
            patch.object(
                self.window.navigation,
                "navigate",
                side_effect=lambda tab, url: navigated.append(url.toString()),
            ),
            patch.object(self.window, "ask_agent") as asked,
        ):
            self.window._navigate_tab_to_url(self.tab, "@ how long do horses live")
        asked.assert_not_called()
        (searched,) = navigated
        self.assertTrue(searched.endswith("?q=how long do horses live"), searched)
        self.assertIn(
            "Agents are off in incognito", self.window.status_bar.currentMessage()
        )

    def test_at_lists_the_agent_for_new_chats_first_with_no_chat_open(self):
        # Round 11: a new profile's window, nothing open in its sidebar,
        # listed Codex first though Claude Code was chosen in setup, so the
        # palette's first row (Enter) asked Codex.
        providers = self.registry.agent_providers
        choices = [("codex", "Codex"), ("claude", "Claude Code")]
        self.window.config.set("new_chat_agent", "claude")
        with patch.object(providers, "agent_choices", return_value=choices):
            self.assertEqual(
                self.window._suggestion_agents(),
                [("claude", "Claude Code"), ("codex", "Codex")],
            )
            # The open chat's agent still comes first.
            sidebar = FakeSidebar()
            sidebar._task_id = "open-chat"
            with (
                patch.object(self.window, "agent_sidebar", sidebar),
                patch.dict(providers.chats, {"open-chat": {"agent_key": "codex"}}),
            ):
                self.assertEqual(
                    self.window._suggestion_agents()[0], ("codex", "Codex")
                )

    def test_at_name_in_the_address_bar_asks_that_assistant(self):
        providers = self.registry.agent_providers
        choices = [("codex", "Codex"), ("claude", "Claude Code")]
        with (
            patch.object(providers, "agent_choices", return_value=choices),
            patch.object(self.window, "ask_agent") as ask,
        ):
            self.assertEqual(
                self.window._suggestion_agents(),
                [("codex", "Codex"), ("claude", "Claude Code")],
            )
            self.window._navigate_tab_to_url(self.tab, "@claude how fast?")
            ask.assert_called_with(
                self.tab,
                question="how fast?",
                send=True,
                agent="claude",
                follow_up=True,
                tabs=[],
            )
            self.window._navigate_tab_to_url(self.tab, "@how fast?")
            ask.assert_called_with(
                self.tab,
                question="how fast?",
                send=True,
                agent=None,
                follow_up=True,
                tabs=[],
            )
            self.window._navigate_tab_to_url(self.tab, "@codex")
            ask.assert_called_with(self.tab, page="", agent="codex", follow_up=True)
        # With only one assistant set up, a question that names none still
        # goes to the open chat, whichever agent it is with.
        with (
            patch.object(providers, "agent_choices", return_value=choices[:1]),
            patch.object(self.window, "ask_agent") as ask,
        ):
            self.window._navigate_tab_to_url(self.tab, "@summarise this")
            ask.assert_called_with(
                self.tab,
                question="summarise this",
                send=True,
                agent=None,
                follow_up=True,
                tabs=[],
            )
            self.window._navigate_tab_to_url(self.tab, "@codex summarise this")
            ask.assert_called_with(
                self.tab,
                question="summarise this",
                send=True,
                agent="codex",
                follow_up=True,
                tabs=[],
            )
        self.assertEqual(self.tab.url().toString(), "https://example.org/tides")

    def test_desktop_notifications_when_the_agent_replies_or_needs_you(self):
        from browser.desktop.desktop_notify import DesktopNotifier

        shown = []

        def notify(notifier, summary, body="", on_click=None, replaces=0):
            shown.append((summary, body, on_click))
            return 1

        delivered = patch.object(DesktopNotifier, "notify", notify)
        delivered.start()
        self.addCleanup(delivered.stop)
        self.window._agent_alerts()
        providers = self.registry.agent_providers
        providers.agent_names["t1"] = "Claude Code"
        with patch.object(
            self.service.messages,
            "read",
            return_value={
                "messages": [
                    {"role": "agent", "text": "Done:\n1. **Horse:** the  tests pass."}
                ]
            },
        ):
            providers.replied.emit("t1")
        # Its Markdown as plain words, on one line.
        self.assertEqual(
            shown[-1][:2], ("Claude Code replied", "Done: 1. Horse: the tests pass.")
        )
        providers.requested.emit("t1", "r1", {"agent": "Claude Code"})
        self.assertEqual(shown[-1][0], "Claude Code needs your approval")
        # Clicking brings the conversation up in the window you used last,
        # not in whichever window happens to be listed first.
        other = BrowserWindow()
        other.show()
        self.addCleanup(other.close)
        self.registry.last_active_owner = self.window.profile_manager
        with patch(
            "PyQt6.QtWidgets.QApplication.topLevelWidgets",
            return_value=[other, self.window],
        ):
            shown[-1][2]()
        self.assertEqual(self.sidebar._task_id, "t1")
        # Not while you are looking at that conversation (or when turned off).
        count = len(shown)
        self.window.config.set("agent_notifications", False)
        providers.requested.emit("t1", "r2", {"agent": "Claude Code"})
        self.assertEqual(len(shown), count)

    def test_a_reply_note_is_not_put_over_the_chat_it_is_about(self):
        self.window.config.set("notifications_where", "steed")
        self.window._agent_alerts()
        providers = self.registry.agent_providers
        providers.agent_names["t1"] = "Claude Code"
        self.show_sidebar(True)
        self.sidebar._task_id = "t1"
        reply = {"messages": [{"role": "agent", "text": "Here are the summaries."}]}
        with patch.object(self.service.messages, "read", return_value=reply):
            # The sidebar shows the chat, with a dialog of Steed's in front
            # (Summarise my tabs): the reply is in view, so no note over it.
            with patch.object(self.window, "isActiveWindow", return_value=False):
                providers.replied.emit("t1")
            self.assertFalse(getattr(self.window, "_toasts", []))
            # Another chat shown: a note, about that chat.
            self.sidebar._task_id = "t2"
            providers.replied.emit("t1")
        (note,) = self.window._toasts
        self.assertEqual(note.title.text(), "Claude Code replied")
        self.assertEqual(note.about, "t1")
        self.assertFalse(note.stays)
        # It needs you: that note stays until the question is answered…
        with patch.object(providers, "chats", {"t1": {"requests": {"r1": {}}}}):
            providers.requested.emit("t1", "r1", {"agent": "Claude Code"})
            providers.changed.emit()
            self.assertEqual(len([t for t in self.window._toasts if t.stays]), 1)
        # …and goes once nothing waits any more.
        providers.changed.emit()
        self.assertEqual([t for t in self.window._toasts if t.stays], [])

    def test_a_notification_click_skips_an_incognito_window_used_last(self):
        from browser.desktop.desktop_notify import DesktopNotifier

        clicks = []

        def notify(notifier, summary, body="", on_click=None, replaces=0):
            clicks.append(on_click)
            return 1

        delivered = patch.object(DesktopNotifier, "notify", notify)
        delivered.start()
        self.addCleanup(delivered.stop)
        self.window._agent_alerts()
        incognito = self.window._open_window("search")
        self.addCleanup(incognito.close)
        # You browsed in incognito last, where agents are off: the chat comes
        # up in the window that has them.
        self.registry.last_active_owner = incognito.profile_manager
        self.registry.agent_providers.requested.emit("t1", "r1", {"agent": "Codex"})
        clicks[-1]()
        self.assertEqual(self.sidebar._task_id, "t1")
        self.assertIsNone(incognito.agent_sidebar)

    def test_notes_and_watches_skip_an_incognito_window_used_last(self):
        from browser.desktop.desktop_notify import DesktopNotifier
        from browser.desktop.notifications import notifications_for

        incognito = self.window._open_window("search")
        self.addCleanup(incognito.close)
        self.registry.last_active_owner = incognito.profile_manager
        # A note shown inside Steed shows in the window you used last that
        # isn't incognito…
        self.window.config.set("notifications_where", "steed")
        notifications_for(self.registry).notify("Kettle", "It is $44.")
        toasts = getattr(self.window, "_toasts", [])
        self.assertEqual([t.title.text() for t in toasts], ["Kettle"])
        self.assertFalse(getattr(incognito, "_toasts", []))
        # …and a watch's page opens there.
        self.window.config.set("notifications_where", "desktop")
        clicks = []

        def notify(notifier, summary, body="", on_click=None, replaces=0):
            clicks.append(on_click)
            return 1

        self.window._watch_alerts()
        with patch.object(DesktopNotifier, "notify", notify):
            self.registry.watches.fired.emit(
                {"id": "w", "title": "Kettle", "url": "about:blank#kettle"},
                "It is $44.",
            )
        opened = len(self.window.tabs)
        clicks[-1]()
        self.assertEqual(len(self.window.tabs), opened + 1)
        self.assertEqual(len(incognito.tabs), 1)


if __name__ == "__main__":
    unittest.main()
