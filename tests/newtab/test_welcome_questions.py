"""Welcome's four quick questions: optional, each answer sets a few defaults
(and says which), all changeable later."""

import unittest

from page_tools import test_writing_help as fixture
from PyQt6.QtCore import QUrl

from browser.engine import memory_modes
from browser.look.layout_preferences import preferences_from_config
from browser.newtab import welcome_questions
from browser.newtab.start_pages import welcome_questions as rendered
from browser.newtab.start_pages import welcome_steps
from browser.newtab.welcome_questions import EFFECTS, QUESTIONS, answers, menu_order
from browser.surfaces.interface_mode import native


class Config(dict):
    def set(self, key, value):
        self[key] = value


class PieceTests(unittest.TestCase):
    def test_every_answer_says_what_it_sets(self):
        from browser.newtab.welcome_questions import CAPTIONS

        for key, _, choices in QUESTIONS:
            self.assertEqual({value for value, _ in choices}, set(EFFECTS[key]))
            for value, _ in choices:
                self.assertTrue(EFFECTS[key][value][4].endswith("."))
                # And in a few words on its card.
                self.assertLessEqual(len(CAPTIONS[key][value].split()), 7)

    def test_the_page_offers_them_and_marks_what_you_chose(self):
        page = welcome_steps("photo", glass=False)
        self.assertIn('id="you"', page)
        self.assertIn("steed://action/welcome-answer?q=ai&amp;a=daily", page)
        self.assertNotIn('class="answer on"', page)
        # The note under each question is there before it is answered (empty),
        # so answering never moves the questions below.
        self.assertEqual(page.count('<p class="sets"></p>'), len(QUESTIONS))
        chosen = rendered({"weight": "light"})
        self.assertEqual(chosen.count('class="answer on"'), 1)
        self.assertIn(
            'aria-pressed="true" href="steed://action/welcome-answer?q=weight&amp;a=light"',
            chosen,
        )
        self.assertIn("no tab previews", chosen)
        self.assertNotIn("<script", page)

    def test_never_makes_steed_a_plain_browser(self):
        # A plain browser was only found under Settings → Agents; Welcome
        # offers it where it asks about AI.
        page = welcome_steps("photo", glass=False)
        self.assertIn("steed://action/welcome-answer?q=ai&amp;a=never", page)
        self.assertEqual(EFFECTS["ai"]["never"][0]["agent_features"], False)
        for answer in ("daily", "sometimes", "rarely"):
            self.assertIs(EFFECTS["ai"][answer][0]["agent_features"], True)
        # The last step then says how to bring agents back instead of
        # offering assistants.
        plain = welcome_steps("photo", glass=False, agents=False)
        self.assertNotIn('class="assistants"', plain)
        self.assertIn("Settings → Agents", plain)
        self.assertIn('class="assistants"', page)

    def test_answers_are_checked(self):
        config = Config(welcome_answers={"ai": "daily", "ai2": "x", "weight": "huge"})
        self.assertEqual(answers(config), {"ai": "daily"})
        self.assertEqual(answers(Config(welcome_answers="daily")), {})
        with self.assertRaises(ValueError):
            welcome_questions.apply(config, "ai", "always")
        self.assertEqual(
            menu_order(["general", "agents", "tabs"], True),
            ["agents", "general", "tabs"],
        )
        self.assertEqual(
            menu_order(["agents", "general"], False), ["general", "agents"]
        )


class WindowTests(unittest.TestCase):
    setUpClass = classmethod(fixture.WritingHelpTests.setUpClass.__func__)
    setUp = fixture.WritingHelpTests.setUp
    tearDown = fixture.WritingHelpTests.tearDown
    wait = fixture.WritingHelpTests.wait

    def answer(self, question, value):
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("steed://welcome/#you"))
        self.wait(lambda: tab.url().host() == "welcome")
        self.window._start_page_action(
            tab, QUrl(f"steed://action/welcome-answer?q={question}&a={value}")
        )

    def settings(self):
        pages = self.window.profile_manager.registry.start_pages
        profile = self.window.profile_manager.current_profile_name
        return pages.state(profile)["settings"]

    def errands(self):
        return self.settings()["errands"]

    def test_answers_set_their_defaults(self):
        config = self.window.config
        self.answer("weight", "light")
        self.assertEqual(memory_modes.mode(config), "saver")
        self.assertEqual(config.get("visual_effects"), "minimal")
        self.assertFalse(config.get("tab_previews"))
        # Lighter on memory never quietly swaps the tabs and menus for plain ones.
        self.assertFalse(memory_modes.values(config)["native_interface"])
        self.assertFalse(native())
        self.answer("ai", "daily")
        self.assertEqual(preferences_from_config(config).menu_order[0], "agents")
        # "The Agents menu comes first" in the ☰ menu too: with the menu bar
        # hidden (the default) Agents was still its last sub-menu.
        submenus = [
            action.menu()
            for action in self.window.browser_menu.actions()
            # The zoom row is one only in a plain menu.
            if action.menu() is not None and not action.property("steed_zoom")
        ]
        self.assertIs(submenus[0], self.window._layout_menus["agents"])
        self.assertEqual(len(submenus), len(self.window._layout_menus))
        self.assertTrue(self.errands())
        self.assertTrue(config.get("agent_notifications"))
        # Top sites stay on whatever the answer (reviewers found New Tab bare):
        # the answer only chooses the errands.
        self.assertTrue(self.settings()["top_sites"])
        self.answer("ai", "rarely")
        self.assertEqual(preferences_from_config(config).menu_order[-1], "agents")
        submenus = [
            action.menu()
            for action in self.window.browser_menu.actions()
            if action.menu() is not None and not action.property("steed_zoom")
        ]
        self.assertIs(submenus[-1], self.window._layout_menus["agents"])
        self.assertFalse(self.errands())
        # Your most visited sites, without errands.
        self.assertTrue(self.settings()["top_sites"])
        self.assertFalse(config.get("agent_notifications"))
        self.answer("notify", "needs_me")
        self.assertEqual(
            (config.get("notifications_where"), config.get("notifications_often")),
            ("desktop", "needs_me"),
        )
        self.answer("weight", "nonsense")  # Ignored.
        self.assertEqual(
            config.get("welcome_answers"),
            {"weight": "light", "ai": "rarely", "notify": "needs_me"},
        )
        html = self.window.profile_manager.registry.start_pages.render(
            self.window.profile_manager.current_profile_name, "welcome"
        )
        html = html.decode() if isinstance(html, bytes) else str(html)
        self.assertEqual(html.count('class="answer on"'), 3)

    def test_never_hides_agent_features_and_another_answer_brings_them_back(self):
        config = self.window.config
        agents = self.window._layout_menus["agents"].menuAction()
        self.answer("ai", "never")
        self.assertFalse(config.get("agent_features"))
        self.assertFalse(agents.isVisible())
        self.assertFalse(self.window.agent_sidebar_action.isVisible())
        self.assertFalse(self.errands())
        html = self.window.profile_manager.registry.start_pages.render(
            self.window.profile_manager.current_profile_name, "welcome"
        )
        html = html.decode() if isinstance(html, bytes) else str(html)
        self.assertNotIn('class="assistants"', html)
        self.answer("ai", "sometimes")
        self.assertTrue(config.get("agent_features"))
        self.assertTrue(agents.isVisible())

    def test_it_offers_ad_blocking_and_says_what_it_can_not_block(self):
        # Blocking was on (with the starter list) without anyone being told,
        # and YouTube's ads showed anyway.
        from unittest.mock import patch

        page = welcome_steps("photo", glass=False)
        self.assertIn("Block ads and trackers?", page)
        config, blocker = self.window.config, self.window.adblock
        with patch.object(blocker, "update") as download:
            self.answer("ads", "off")
            self.assertFalse(config.get("adblock_enabled"))
            self.assertFalse(blocker.applies_now())
            download.assert_not_called()
            self.answer("ads", "lists")
            self.assertTrue(config.get("adblock_enabled"))
            self.assertTrue(blocker.applies_now())
            download.assert_called_once()
        self.assertIn("YouTube", EFFECTS["ads"]["lists"][4])
        self.assertIn("your own", EFFECTS["ads"]["starter"][4])

    def test_clicking_an_answer_shows_it_on_the_same_step(self):
        tab = self.window.tabs[self.window.current_tab_index]
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setUrl(QUrl("steed://welcome/#you"))
        self.wait(lambda: loaded)

        def chosen():
            found = []
            tab.page().runJavaScript(
                "document.querySelectorAll('.question .answer.on').length",
                found.append,
            )
            self.wait(lambda: found)
            return found[0]

        self.assertEqual(chosen(), 0)
        tab.page().runJavaScript(
            "document.querySelector('a[href*=\"q=notify&a=steed\"]').click()"
        )
        self.wait(lambda: chosen() == 1)
        self.assertEqual(tab.url().fragment(), "you")
        self.assertEqual(self.window.config.get("notifications_where"), "steed")

    def test_a_look_from_welcome_sets_the_personality_at_once(self):
        from browser.look import personality

        registry = self.window.profile_manager.registry
        profile = self.window.profile_manager.current_profile_name
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("steed://welcome/#look"))
        self.wait(lambda: tab.url().host() == "welcome")
        look = "steed://action/welcome-look?personality="
        self.window._start_page_action(tab, QUrl(look + "minimal"))
        self.assertEqual(
            registry.page_style.get(profile)["personality"],
            dict(
                zip(
                    ("boldness", "airiness"),
                    personality.PRESETS["minimal"],
                    strict=True,
                )
            ),
        )
        # Dense: Compact, in Settings → View's own place.
        self.assertEqual(preferences_from_config(self.window.config).density, "compact")
        html = registry.start_pages.render(profile, "welcome").decode()
        self.assertIn('aria-pressed="true" href="' + look + 'minimal"', html)
        self.window._start_page_action(tab, QUrl(look + "nonsense"))  # Ignored.
        self.window._start_page_action(tab, QUrl(look + "own"))
        self.assertEqual(registry.page_style.get(profile)["personality"], {})
        self.assertEqual(
            preferences_from_config(self.window.config).density, "comfortable"
        )
        # Only from Welcome.
        tab.setUrl(QUrl("steed://newtab/"))
        self.wait(lambda: tab.url().host() == "newtab")
        self.window._start_page_action(tab, QUrl(look + "rich"))
        self.assertEqual(registry.page_style.get(profile)["personality"], {})

    def test_only_from_welcome(self):
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("steed://newtab/"))
        self.wait(lambda: tab.url().host() == "newtab")
        self.window._start_page_action(
            tab, QUrl("steed://action/welcome-answer?q=weight&a=light")
        )
        self.assertIsNone(self.window.config.get("welcome_answers"))


if __name__ == "__main__":
    unittest.main()
