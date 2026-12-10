"""Starting out calm: a three-step Welcome, one-time tips, a Customize panel
that shows little until asked, every Steed page reachable from Settings,
and and a New Tab menu whose sections open on hover."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWidgets import QLabel
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import paths
from browser.newtab.start_pages import WORKSPACES, customize_panel, welcome_steps
from browser.window.browser_window import BrowserWindow


class PieceTests(unittest.TestCase):
    def test_welcome_is_four_steps_with_a_way_out(self):
        page = welcome_steps("photo", glass=False)
        for step in ('id="look"', 'id="you"', 'id="bring"', 'id="agent"'):
            self.assertIn(step, page)
        self.assertIn("steed://action/import", page)
        # Every way to bring an assistant, and none needed.
        for kind in ("local", "key", "coding", "website", "cloud"):
            self.assertIn(f"steed://action/assistant?kind={kind}", page)
        self.assertIn("works fully without one", page)
        ready = welcome_steps("photo", glass=False, ready=["Codex"])
        self.assertIn("Connect Codex", ready)
        # Done, skip, or Start browsing at the end of the tour.
        self.assertEqual(page.count("steed://action/start"), 4)
        self.assertNotIn("<script", page)

    def test_welcome_can_be_skipped_from_the_top_and_the_agent_step_alone(self):
        # All three reviewers found Welcome long, asking for an agent before
        # any page; none saw the small "Skip the tour" in the corner.
        page = welcome_steps("photo", glass=False)
        skip = page.index("I'll explore myself")
        self.assertLess(skip, page.index('id="look"'))  # First, near the top.
        link = page[page.rindex("<a ", 0, skip) : skip]
        self.assertIn('href="steed://action/start"', link)
        self.assertIn("Settings → All pages", link)  # Where Welcome waits.
        self.assertNotIn("Skip the tour", page)
        # Your things ends the tour too; the agent step is a choice after it.
        bring = page.split('id="bring"')[1].split("</section>")[0]
        self.assertIn('href="steed://action/start">Start browsing', bring)
        self.assertIn("an assistant (optional)", bring)
        self.assertIn('title="Agent (optional)"', page)
        plain = welcome_steps("photo", glass=False, agents=False)
        self.assertIn("I'll explore myself", plain)
        self.assertNotIn("(optional)", plain)
        self.assertIn("newtab-set?glass=1", page)  # Glass is off: turns it on.
        self.assertIn("newtab-set?glass=0", welcome_steps("photo", glass=True))
        self.assertNotIn("<script", page)

    def test_welcome_is_one_large_choice_a_screen_under_four_dots(self):
        # Design reviews: each question its own screen of illustrated
        # choices, a 4-dot progress, one sentence per step.
        import re
        from html import escape

        from browser.newtab.start_pages import welcome_screens
        from browser.newtab.welcome_questions import CAPTIONS, QUESTIONS

        page = welcome_steps("photo", glass=False)
        dots = re.findall(r'<a class="pip" href="#(\w+)"', page)
        self.assertEqual(dots, ["look", "you", "bring", "agent"])
        screens = dict(re.findall(r'<section id="([\w-]+)"[^>]*data-dot="(\d)"', page))
        self.assertEqual(
            list(screens),
            ["look", "look-new-tab", *welcome_screens(), "bring", "agent", "tour"],
        )
        self.assertEqual({screens[s] for s in welcome_screens()}, {"2"})
        for (key, question, choices), screen in zip(
            QUESTIONS, welcome_screens(), strict=True
        ):
            body = page.split(f'<section id="{screen}"')[1].split("</section>")[0]
            self.assertIn(question, body)
            self.assertEqual(body.count("<h1"), 1)
            # Every answer a card with a picture and a few words.
            self.assertEqual(body.count('<svg class="art"'), len(choices))
            for value, _ in choices:
                self.assertIn(f"q={key}&amp;a={value}", body)
                self.assertIn(escape(CAPTIONS[key][value]), body)
        # Next leads through them to Your things.
        last = page.split(f'<section id="{welcome_screens()[-1]}"')[1]
        self.assertIn('href="#bring">Next</a>', last.split("</section>")[0])
        # One sentence under each step's heading.
        for intro in re.findall(r"</h1><p>(.*?)</p>", page):
            self.assertEqual(len(re.findall(r"[.!?](\s|$)", intro)), 1, intro)

    def test_welcomes_look_offers_the_personalities_beside_a_live_preview(self):
        # Design reviews: the personality control (Calm, Bold, Minimal, Rich)
        # in the look step, each choice drawn in its own look, beside a
        # small browser in the page's own.
        import re

        from browser.newtab.start_pages import welcome_look_styles

        page = welcome_steps("photo", glass=False)
        look = page.split('<section id="look"')[1].split("</section>")[0]
        names = re.findall(r"welcome-look\?personality=(\w+)", look)
        self.assertEqual(names, ["own", "calm", "bold", "minimal", "rich"])
        self.assertEqual(look.count('class="answer look on"'), 1)  # Steed's own.
        self.assertIn('href="steed://style/"', look)  # Your own, one by one.
        styles = welcome_look_styles(
            {"bg": "#f5f7fb", "surface": "#ffffff", "accent": "#355ed6"}
        )
        self.assertNotEqual(styles["minimal"], styles["rich"])
        self.assertIn("--radius-card", styles["rich"])
        self.assertIn("--accent", styles["bold"])
        chosen = welcome_steps("photo", glass=True, look="bold", looks=styles)
        on = chosen.split('class="answer look on"')[1].split("</a>")[0]
        self.assertIn("personality=bold", on)
        # Your own mix from Style: none of them, and said.
        self.assertNotIn("look on", welcome_steps("photo", False, look=""))
        # The preview beside the looks and New Tab's background, with glass.
        for screen in ("look", "look-new-tab"):
            body = chosen.split(f'<section id="{screen}"')[1].split("</section>")[0]
            self.assertIn('<div class="preview glass photo"', body)

    def test_welcomes_agent_step_connects_one_or_is_set_up_later(self):
        # Design reviews: a visible "set up later", and the agents already on
        # this computer connect in place.
        page = welcome_steps("photo", glass=False, ready=["Codex", "Claude Code"])
        agent = page.split('<section id="agent"')[1].split("</section>")[0]
        later = agent.split("Set up later")[0].rsplit("<a ", 1)[1]
        self.assertIn('class="button later"', later)
        self.assertIn('href="steed://action/start"', later)
        self.assertLess(agent.index("Connect Codex"), agent.index("Or another way"))
        self.assertIn('href="steed://action/welcome-agent?name=claude"', agent)
        plain = welcome_steps("photo", glass=False)
        self.assertNotIn("welcome-agent", plain)
        self.assertIn("Set up later", plain)

    def test_welcome_shows_what_is_chosen(self):
        page = welcome_steps("color", glass=True)
        chosen = page.split('class="tile colour on"')[1].split("</a>")[0]
        self.assertIn("Chosen", chosen)
        self.assertEqual(page.count("Chosen"), 1)
        self.assertIn('class="switch on" role="switch" aria-checked="true"', page)
        self.assertIn('aria-checked="false"', welcome_steps("photo", glass=False))

    def test_actions_come_from_welcome_on_any_step(self):
        from PyQt6.QtCore import QUrl

        from browser.newtab.start_pages import action_page

        self.assertEqual(action_page(QUrl("steed://welcome/#bring")), "welcome")
        self.assertEqual(action_page(QUrl("steed://newtab/")), "newtab")
        self.assertIsNone(action_page(QUrl("https://example.com/#bring")))

    def test_customize_shows_little_until_more_options(self):
        settings = {
            "background": "photo",
            "photo_source": "online",
            "photo_folder": "",
            "photo_style": "color",
            "photo_every": "6h",
            "color": "",
            "match_theme": True,
            "layout": "simple",
        }
        panel = customize_panel(settings)
        up_front = panel.split('<details class="more-options"')[0]
        self.assertIn('class="tiles"', up_front)
        self.assertIn("New photo", up_front)
        for later in ("Photos from", "Black &amp; white", "Black & white", "Every tab"):
            self.assertNotIn(later, up_front)
        self.assertIn('<details class="more-options">', panel)  # Closed.
        self.assertIn(
            '<details class="more-options" open>',
            customize_panel(settings, more_open=True),
        )

    def test_every_settings_directory_entry_is_a_real_page(self):
        from browser.settings.settings_dialog import DIRECTORY

        html = (paths.WEB / "settings.html").read_text()
        for page in DIRECTORY:
            self.assertIn(f'data-page="{page}"', html)
            self.assertTrue(
                page in WORKSPACES or page in ("welcome", "dictation", "read-aloud"),
                page,
            )
        # And every maintained page is listed (Settings itself, and its
        # Everything, which steed:everything opens, and New Tab aside).
        listed = {page for page in WORKSPACES if f'data-page="{page}"' in html}
        self.assertEqual(set(WORKSPACES) - listed, {"settings", "everything"})

    def test_the_names_people_see_are_addresses_too(self):
        # Settings → All pages and the page's tab call steed:tasks
        # "Approvals", but steed:approvals was "There is no steed:approvals
        # page" (design, round 18): each page's names, as its tab and All
        # pages show them, open it too.
        import html
        import re

        from browser.newtab.start_pages import FOLDED, internal_url, workspace_name
        from browser.surfaces.management_pages import page_title

        def address(text):
            words = text.lower().replace("&", " and ")
            return "steed:" + re.sub(r"[^a-z0-9]+", "-", words).strip("-")

        source = (paths.WEB / "settings.html").read_text()
        names = [(page, page_title(page)) for page in WORKSPACES if page not in FOLDED]
        names += [
            (page, html.unescape(text))
            for page, text in re.findall(
                r'data-page="([^"]+)"[^>]*><strong>([^<]+)</strong>', source
            )
            if page in WORKSPACES and page not in FOLDED
        ]
        for page, name in names:
            with self.subTest(name):
                typed = address(name)
                self.assertEqual(workspace_name(typed), page)
                self.assertEqual(internal_url(typed).toString(), f"steed://{page}/")
        self.assertEqual(workspace_name("steed://approvals/"), "tasks")
        self.assertIsNone(workspace_name("steed:approval"))


class TipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.tips_off = os.environ.pop("STEED_NO_TIPS", None)
        self.window = BrowserWindow()
        self.window.show()

    def tearDown(self):
        if self.tips_off is not None:
            os.environ["STEED_NO_TIPS"] = self.tips_off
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

    def test_a_tip_shows_once_one_at_a_time(self):
        from browser.window import tips

        window = self.window
        window._new_tab(url="about:blank")
        first = tips.offer(window, "address", window.address_bar)
        self.assertIsNotNone(first)
        self.assertIsNone(tips.offer(window, "dictation"))  # One at a time.
        first.dismiss()
        self.app.processEvents()
        self.assertIn("address", window.config.get("tips_seen"))
        self.assertIsNone(tips.offer(window, "address"))  # Never again.
        self.assertIsNotNone(tips.offer(window, "dictation"))
        self.assertIsNone(tips.offer(window, "no-such-tip"))

    def test_crowded_tabs_offer_tabs_on_the_side_once(self):
        # At ten tabs the titles were cut to "Sir Michael…" and nothing
        # offered groups or tabs down the side (everyday review, r11).
        window = self.window
        window.resize(1280, 800)
        window._new_tab(url="about:blank")
        self.wait(lambda: window.tab_bar.width() > 1000)
        while len(window.tabs) < 6:
            window._new_tab(url="about:blank")
        self.assertIsNone(getattr(window, "_tip", None))  # Room enough yet.
        while getattr(window, "_tip", None) is None and len(window.tabs) < 14:
            window._new_tab(url="about:blank")
        tip = window._tip
        self.assertEqual(tip.key, "side_tabs")
        self.assertGreaterEqual(len(window.tabs), 9)
        self.assertEqual(tip.action_button.text(), "Put tabs on the side")
        self.assertEqual(tip.ok_button.text(), "Not now")
        # Its words whole, not cut by the buttons beside them.
        words = tip.findChild(QLabel)
        self.assertGreaterEqual(words.width(), words.sizeHint().width())
        tip.action_button.click()
        self.wait(lambda: window.tab_bar.vertical)
        self.assertIn("side_tabs", window.config.get("tips_seen"))
        self.assertIsNone(getattr(window, "_tip", None))
        # Along the top again, still crowded: never offered again.
        window.set_side_tabs(False)
        self.wait(lambda: not window.tab_bar.vertical)
        window._new_tab(url="about:blank")
        self.assertIsNone(getattr(window, "_tip", None))

    def test_the_side_tabs_tip_is_a_bar_above_the_page_covering_nothing(self):
        # Everyday and ai reviews, round 13: "Lots of tabs?" covered a weather
        # site's header and the Downloads heading; everyday walk, round 18:
        # moved over the toolbar, it hid the right half of the address bar,
        # its reader and star buttons. It is a bar above the page, as
        # Chrome's offers are, which the page makes room for: it covers
        # neither the tabs, the toolbar nor the page, in a narrow window too.
        from PyQt6.QtCore import QPoint, QRect

        window = self.window

        def box(widget):
            return QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())

        def crowd():
            window._new_tab(url="about:blank")
            while getattr(window, "_tip", None) is None and len(window.tabs) < 14:
                window._new_tab(url="about:blank")
            tip = window._tip
            self.assertEqual(tip.key, "side_tabs")
            # Laid out: the page below it.
            self.wait(lambda: box(window.tab_container).top() > box(tip).bottom())
            for part in (window.tab_bar, window.address_bar, window.tab_container):
                self.assertFalse(box(tip).intersects(box(part)), part)
            return tip

        window.resize(1280, 800)
        window._new_tab(url="about:blank")
        self.wait(lambda: window.tab_bar.width() > 1000)
        page_top = box(window.tab_container).top()
        tip = crowd()
        self.assertGreater(box(window.tab_container).top(), page_top)
        tip.ok_button.click()
        self.app.processEvents()
        self.assertIsNone(window._tip)
        self.assertIn("side_tabs", window.config.get("tips_seen"))
        # The page has its room back.
        self.wait(lambda: box(window.tab_container).top() == page_top)
        # A narrow window: its words wrap, and it still covers nothing.
        window.config.set("tips_seen", [])
        for tab in list(window.tabs[1:]):
            window._close_tab(window.tabs.index(tab))
        window.resize(560, 700)
        self.wait(lambda: window.width() <= 600)
        crowd()
        # Tabs put on the side another way (View → Tabs on the side): the
        # offer is answered, and goes.
        window.set_side_tabs(True)
        self.wait(lambda: window._tip is None)
        window.set_side_tabs(False)

    def test_the_dictation_tip_is_a_bar_above_the_page_not_over_the_address(self):
        # Over the toolbar, the Lots of tabs tip hid the address bar's reader
        # and star buttons (everyday walk, round 18); the dictation tip sat
        # there too, over the address field and the address you were
        # reading. It is a bar above the page as well, covering nothing.
        from PyQt6.QtCore import QPoint, QRect

        from browser.window.browser_window import DICTATION_TIP_AFTER

        window = self.window

        def box(widget):
            return QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())

        window.resize(1280, 800)
        tab = window._new_tab(url="about:blank", return_tab=True)
        self.wait(lambda: window.tab_bar.width() > 1000)
        page_top = box(window.tab_container).top()
        window._web_loads = DICTATION_TIP_AFTER - 1  # Good few sites so far.
        tab.setHtml("<title>Site</title><p>Words", QUrl("https://site.test/"))
        self.wait(lambda: getattr(window, "_tip", None) is not None)
        tip = window._tip
        self.assertEqual(tip.key, "dictation")
        self.assertTrue(getattr(tip, "bar", False))
        # Laid out: the page below it.
        self.wait(lambda: box(window.tab_container).top() > box(tip).bottom())
        for part in (window.tab_bar, window.address_bar, window.tab_container):
            self.assertFalse(box(tip).intersects(box(part)), part)
        tip.ok_button.click()
        self.app.processEvents()
        self.assertIsNone(window._tip)
        self.assertIn("dictation", window.config.get("tips_seen"))
        self.wait(lambda: box(window.tab_container).top() == page_top)

    def test_a_tip_about_the_agent_panel_stays_off_its_chat(self):
        # Wider than the panel, it spilled over the toolbar beside it and
        # covered its buttons.
        from PyQt6.QtCore import QRect

        from browser.window import tips

        window = self.window
        window._new_tab(url="about:blank")  # Not Welcome, where the tour talks.
        window.resize(1280, 800)
        window._toggle_agent_sidebar(True)
        panel = window.agent_sidebar
        self.wait(lambda: panel.isVisible() and panel.width() > 0)
        # Opening the panel offers its tip (or offer it, if it hasn't yet).
        tip = getattr(window, "_tip", None) or tips.offer(window, "agent", panel)
        self.assertIsNotNone(tip)
        self.assertEqual(tip.key, "agent")
        # Not over the chat (it covered the agent's replies), nor over the
        # toolbar: on the page, beside the panel.
        chat = QRect(panel.mapTo(window, panel.rect().topLeft()), panel.size())
        page = window.tab_container
        area = QRect(page.mapTo(window, page.rect().topLeft()), page.size())
        self.assertFalse(chat.intersects(tip.geometry()), (chat, tip.geometry()))
        self.assertTrue(area.contains(tip.geometry()), (area, tip.geometry()))
        tip.dismiss()

    def test_a_tip_beside_the_sidebar_follows_when_it_is_dragged_wider(self):
        # Dragged wider, the sidebar ran under the tip beside it, which
        # stayed where it was (walk, round 19): a tip follows the page area.
        from PyQt6.QtCore import QRect, Qt

        from browser.window import tips

        window = self.window
        window._new_tab(url="about:blank")
        window.resize(1280, 800)
        stays = patch.object(tips, "SHOW_MS", 10 * 60 * 1000)  # Not timed out.
        stays.start()
        self.addCleanup(stays.stop)
        window._toggle_agent_sidebar(True)
        panel = window.agent_sidebar
        self.wait(lambda: panel.isVisible() and panel.width() > 0)
        tip = getattr(window, "_tip", None) or tips.offer(window, "agent", panel)
        self.assertIsNotNone(tip)
        window.resizeDocks([panel], [600], Qt.Orientation.Horizontal)
        self.wait(lambda: panel.width() == 600)

        def clear():
            chat = QRect(panel.mapTo(window, panel.rect().topLeft()), panel.size())
            return not chat.intersects(tip.geometry())

        self.wait(clear)
        page = window.tab_container
        area = QRect(page.mapTo(window, page.rect().topLeft()), page.size())
        self.assertTrue(area.contains(tip.geometry()), (area, tip.geometry()))
        tip.dismiss()

    def test_asking_the_agent_retires_the_tip_that_teaches_it(self):
        # The tip ("select text…, choose Ask Agent") popped up right after
        # the person had just done exactly that.
        from browser.window import tips

        window = self.window
        window.config.set("tips_seen", [])
        tab = window._new_tab(url="about:blank", return_tab=True)
        self.assertTrue(tips.wanted(window.config, "agent"))
        window.ask_agent(tab, selection="The horse is a domesticated mammal.")
        self.assertFalse(tips.wanted(window.config, "agent"))
        tip = getattr(window, "_tip", None)
        self.assertFalse(tip is not None and getattr(tip, "key", "") == "agent")

    def test_a_page_tip_shows_only_on_its_page(self):
        from browser.window import tips

        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.url().host() == "newtab")
        on_newtab = lambda: tab.url().host() == "newtab"  # noqa: E731
        window._new_tab(url="about:blank")  # Another page is in front now.
        self.assertIsNone(tips.offer(window, "customize", when=lambda: False))
        window._switch_tab(window.tabs.index(tab))
        bubble = tips.offer(window, "customize", when=on_newtab)
        self.assertIsNotNone(bubble)
        tab.setUrl(QUrl("data:text/html,<title>away</title>"))
        self.wait(lambda: window._tip is None)
        # The first websites bring no dictation tip.
        self.assertLess(getattr(window, "_web_loads", 0), 25)

    def test_new_tabs_tip_goes_as_you_move_on_not_once_the_page_loads(self):
        # The tip stayed over Wikipedia while it loaded: it went only when
        # the next page had finished loading.
        from browser.window import tips

        window = self.window
        window.config.set("tips_seen", [])
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.url().host() == "newtab")
        on_newtab = lambda: tab.url().host() == "newtab"  # noqa: E731
        self.assertIsNotNone(tips.offer(window, "customize", when=on_newtab))
        # The next page's address arrives (it has not finished loading).
        window._on_tab_url_changed(tab, QUrl("https://www.wikipedia.org/"))
        self.assertIsNone(window._tip)
        # Typed in the address bar and gone: at once, before any address.
        window.config.set("tips_seen", [])
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.url().host() == "newtab")
        self.assertIsNotNone(tips.offer(window, "customize", when=on_newtab))
        window._navigate_to_url("http://127.0.0.1:9/")
        self.assertIsNone(window._tip)

    def test_welcomes_buttons_are_in_view_on_every_step(self):
        # At 1280×800 Next was below the fold on the questions and the agent
        # step (ai and everyday reviews, r11): each step's way on stays in
        # view at the foot of the window.
        window = self.window
        window.resize(1280, 800)
        tab = window._new_tab(url="steed:welcome", return_tab=True)
        self.wait(lambda: tab.url().host() == "welcome" and not tab.page().isLoading())

        def js(source):
            out = []
            tab.page().runJavaScript(source, out.append)
            self.wait(lambda: bool(out))
            return out[0]

        self.wait(lambda: js("innerHeight") > 400)
        from browser.newtab.start_pages import welcome_screens

        for step in (
            "look",
            "look-new-tab",
            *welcome_screens(),
            "bring",
            "agent",
            "tour",
        ):
            tab.setUrl(QUrl(f"steed://welcome/#{step}"))  # As Next does.
            self.wait(lambda step=step: js(f"location.hash === '#{step}'"))
            js("scrollTo(0, 0); true")
            # Once the screen has slid in.
            self.wait(
                lambda: js(
                    "document.getAnimations().every(a => a.playState !== 'running'"
                    " || a.effect.getTiming().iterations === Infinity)"
                )
            )
            box = js(
                "(() => { const row = [...document.querySelectorAll("
                f"'#{step} > .actions')].pop(); const r = row.getBoundingClientRect();"
                " return [r.top, r.bottom, innerHeight,"
                " document.documentElement.scrollHeight]; })()"
            )
            top, bottom, height, page = box
            self.assertGreaterEqual(top, 0, (step, box))
            self.assertLessEqual(bottom, height + 1, (step, box))
        # One question a screen: none needs scrolling at 1280×800.
        tab.setUrl(QUrl("steed://welcome/#you"))
        self.wait(lambda: js("location.hash === '#you'"))
        self.assertLessEqual(
            js("document.documentElement.scrollHeight"), js("innerHeight")
        )

    def test_connecting_an_agent_from_welcome_greets_and_ends_welcome(self):
        window = self.window
        tab = window._new_tab(url="steed://welcome/#agent", return_tab=True)
        self.wait(lambda: tab.url().host() == "welcome")
        window._show_agent_panel()
        sidebar = window.agent_sidebar
        with (
            patch.object(sidebar, "_agent_choices", return_value=[("codex", "Codex")]),
            patch.object(sidebar, "start_chat", return_value="task-1") as start,
            patch.object(sidebar, "chat_agent", return_value="codex"),
        ):
            window._start_page_action(
                tab, QUrl("steed://action/welcome-agent?name=nonsense")
            )
            start.assert_not_called()
            window._start_page_action(
                tab, QUrl("steed://action/welcome-agent?name=codex")
            )
            start.assert_called_once_with("codex")
            self.assertEqual(sidebar._greeted, {"task-1"})
            sidebar._task_id = "task-1"
            self.assertEqual(sidebar._handshake(), "Codex")
        self.assertTrue(window.config.get("welcome_completed"))
        self.wait(lambda: tab.url().host() == "newtab")

    def test_welcome_slides_between_screens_but_not_when_an_answer_shows(self):
        # Design reviews: a short horizontal slide between steps. Forward
        # comes in from the right, Back from the left; an answer (which
        # shows the page again) leaves the screen where it is.
        window = self.window
        tab = window._new_tab(url="steed:welcome", return_tab=True)
        self.wait(lambda: tab.url().host() == "welcome" and not tab.page().isLoading())
        # Shown once more and loaded: Steed's script world has its slides.
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.reload()
        self.wait(lambda: loaded)

        def js(source):
            out = []
            tab.page().runJavaScript(source, out.append)
            self.wait(lambda: bool(out))
            return out[0]

        def slide(screen):
            return js(
                f"getComputedStyle(document.getElementById('{screen}')).animationName"
            )

        js("document.querySelector('#look .actions .button').click(); true")
        self.wait(lambda: js("location.hash") == "#look-new-tab")
        self.assertEqual(slide("look-new-tab"), "slide-next")
        js("document.querySelector('#look-new-tab .actions .back').click(); true")
        self.wait(lambda: js("location.hash") == "#look")
        self.assertEqual(slide("look"), "slide-back")
        js("document.querySelector('a.pip[href=\"#you\"]').click(); true")
        self.wait(lambda: js("location.hash") == "#you")
        self.assertEqual(slide("you"), "slide-next")
        loaded.clear()
        window._start_page_action(
            tab, QUrl("steed://action/welcome-answer?q=ai&a=rarely")
        )
        self.wait(
            lambda: loaded and js("document.querySelectorAll('.answer.on').length")
        )
        self.assertEqual(js("location.hash"), "#you")
        self.assertEqual(slide("you"), "none")

    def test_welcome_reads_as_one_page_on_every_step(self):
        from browser.newtab.start_pages import assistant_cards, display_url

        self.assertEqual(display_url(QUrl("steed://welcome/#agent")), "steed:welcome")
        self.assertEqual(display_url(QUrl("steed://dashboard/#x")), "steed:dashboard#x")
        both = assistant_cards(("Codex", "Claude Code"))
        self.assertIn("welcome-agent?name=codex", both)
        self.assertIn("welcome-agent?name=claude", both)
        self.assertNotIn("Claude Code</span>", assistant_cards(("Codex",)))
        self.assertNotIn("welcome-agent", assistant_cards(()))
        page = self.window.profile_manager.registry.start_pages.render(
            "global", "welcome"
        ).decode()
        self.assertNotIn('<span class="profile">Global', page)

    def test_tips_fade_in_whole_say_where_and_sit_clear(self):
        from browser.window import tips

        window = self.window
        window._new_tab(url="about:blank")  # Not over the Welcome tour.
        bubble = tips.offer(window, "customize", text=tips.CUSTOMIZE_GEAR)
        # Where: the pencil in the corner (the gear's place, design review).
        self.assertIn("pencil in the corner", bubble.findChild(QLabel).text())
        # Words and bubble fade together (no words without their bubble).
        self.assertIsNotNone(bubble.graphicsEffect())
        self.assertLess(bubble.graphicsEffect().opacity(), 1.0)
        # Opening Customize is finding it: the tip goes.
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.url().host() == "newtab")
        window._start_page_action(tab, QUrl("steed://action/newtab-set?glass=1"))
        self.wait(lambda: window._tip is None)
        # Beside a tall panel, clear of it (not over its replies or its
        # message box).
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        self.wait(lambda: sidebar.isVisible())
        bubble = tips.offer(window, "agent", sidebar)
        left = sidebar.mapTo(window, sidebar.rect().topLeft()).x()
        self.assertLessEqual(bubble.geometry().right(), left)

    def test_welcome_choices_and_links_work_on_every_step(self):
        from PyQt6.QtCore import QUrl

        window = self.window
        tab = window._new_tab(url="steed:welcome", return_tab=True)
        self.wait(lambda: tab.url().host() == "welcome")
        tab.setUrl(QUrl("steed://welcome/#bring"))  # "Next", within the page.
        self.wait(lambda: tab.url().fragment() == "bring")
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        window._start_page_action(
            tab, QUrl("steed://action/newtab-set?background=color")
        )
        self.assertEqual(pages.state(profile)["settings"]["background"], "color")
        window._start_page_action(tab, QUrl("steed://action/agents"))
        self.wait(lambda: window.agent_sidebar is not None)
        shown = []
        with patch.object(
            type(window),
            "_present_dialog",
            lambda s, d, **_: (shown.append(d), MagicMock())[1],
        ):
            window._start_page_action(tab, QUrl("steed://action/assistant?kind=key"))
            window._start_page_action(
                tab, QUrl("steed://action/assistant?kind=nonsense")
            )
        self.assertEqual([type(d).__name__ for d in shown], ["ModelsDialog"])
        self.assertEqual(shown[0].service.currentData()[1], "keyring")
        for dialog in shown:
            dialog.deleteLater()
        window._start_page_action(tab, QUrl("steed://action/start"))
        self.assertTrue(window.config.get("welcome_completed"))

    def test_no_tips_over_the_welcome_tour_or_in_tests(self):
        from browser.window import tips

        window = self.window
        tab = window._new_tab(url="steed:welcome", return_tab=True)
        self.wait(lambda: tab.url().host() == "welcome")
        self.assertIsNone(tips.offer(window, "address"))
        os.environ["STEED_NO_TIPS"] = "1"
        window._new_tab(url="about:blank")
        self.assertIsNone(tips.offer(window, "address"))
        del os.environ["STEED_NO_TIPS"]


if __name__ == "__main__":
    unittest.main()
