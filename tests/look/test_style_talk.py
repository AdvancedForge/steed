"""Style by talking (browser/look/style_talk.py): on the Style page, "Describe a
look" asks your agent, whose answer may change only the look; Steed applies
it at once, one control after another, each lit as it moves, with one Undo
for the whole change, and refuses anything outside the look."""

import json
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from settings.html_settings_support import HtmlSettingsFixture

from browser.look import look, style_talk


class FakeAgent(QObject):
    """A quick job that answers what the test says."""

    answered = pyqtSignal(str)
    failed = pyqtSignal(str)
    used = pyqtSignal(dict)
    asked = []
    reply = ""

    def __init__(self, command, prompt, parent=None):
        super().__init__(parent)
        FakeAgent.asked.append(prompt)
        QTimer.singleShot(0, lambda: self.answered.emit(FakeAgent.reply))

    def stop(self):
        pass


class ParseTests(unittest.TestCase):
    def test_an_answer_is_a_proposal_kept_to_the_look(self):
        found = style_talk.parse(
            "Here you go:\n```json\n"
            + json.dumps(
                {
                    "summary": "Calmer",
                    "style": {"lumen": {"light": 60}, "accent": "#EA580C"},
                    "preferences": {"visual_effects": "balanced"},
                    "layout": {"density": "compact", "tabs": {"style": "pill"}},
                }
            )
            + "\n```"
        )
        self.assertEqual(found["summary"], "Calmer")
        self.assertEqual(
            found["style"], {("lumen", "light"): 60, ("accent",): "#ea580c"}
        )
        self.assertEqual(found["preferences"], {"visual_effects": "balanced"})
        self.assertEqual(
            found["layout"], {("density",): "compact", ("tabs", "style"): "pill"}
        )

    def test_anything_outside_the_look_is_refused_whole(self):
        for outside in (
            {"preferences": {"safe_browsing": False}},
            {"preferences": {"dark_mode": True, "home_page": "https://x.example"}},
            {"shortcuts": {"Command palette…": "Ctrl+K"}},
            {"search_keywords": {"add": {"x": ["X", "https://x.example/?q={q}"]}}},
            {"blocking": {"allow_sites": ["ads.example"]}},
            {"sites": {"x.example": {"javascript": "block"}}},
            {"style": {"css": "body { display: none }"}},
            {"style": {"colors": {"bg": "#000000"}}},
            {"layout": {"toolbar": {"hidden": ["home"]}}},
            {"layout": {"tabs": {"position": "left"}}},
            {"layout": {"density": "huge"}},
            {"layout": {"tabs": {"favicons": 1}}},
            {"style": {"lumen": {"card_radius": 99}}},
        ):
            with self.subTest(outside=outside), self.assertRaises(ValueError):
                style_talk.parse(json.dumps({"summary": "x", **outside}))

    def test_the_agent_is_told_a_look_must_suit_light_and_dark(self):
        # Steed's guide for agents, as this quick job needs it: each value
        # shows in both themes, the person's own light or dark stays theirs.
        said = style_talk.prompt("warmer", {"style.accent": ""})
        self.assertIn("both the light and the dark theme", said)
        self.assertIn("Leave dark_mode as it is", said)

    def test_no_changes_say_why_and_nonsense_says_so(self):
        with self.assertRaises(style_talk.LookUnchanged) as said:
            style_talk.parse('{"summary": "Steed has no font size for that."}')
        self.assertEqual(str(said.exception), "Steed has no font size for that.")
        for nonsense in ("Sure! Make it calmer.", "[1, 2]", "{not json}"):
            with self.subTest(nonsense=nonsense), self.assertRaises(ValueError):
                style_talk.parse(nonsense)

    def test_the_look_covers_only_appearance(self):
        # View's appearance settings and the layout's looks; nothing about
        # privacy, agents or where things are.
        self.assertEqual(
            set(look.APPEARANCE), {"dark_mode", "dark_pages", "visual_effects"}
        )
        self.assertNotIn(("tabs", "position"), look.LAYOUT)
        self.assertNotIn(("css",), look.STYLE)


class StyleTalkPageTests(unittest.TestCase):
    setUpClass = classmethod(HtmlSettingsFixture.setUpClass.__func__)
    tearDownClass = classmethod(HtmlSettingsFixture.tearDownClass.__func__)
    setUp = HtmlSettingsFixture.setUp
    tearDown = HtmlSettingsFixture.tearDown
    wait_for = HtmlSettingsFixture.wait_for

    def value(self, page, script):
        found = []
        page.surface.page.runJavaScript(script, found.append)
        self.wait_for(lambda: bool(found))
        return found[0]

    def open_style(self):
        from browser.window.browser_window import BrowserWindow

        window = BrowserWindow()
        self.windows.append(window)
        window.resize(1100, 760)
        window.show()
        tab = window._new_tab(url="steed:style", return_tab=True)
        page = tab.workspace_controller
        self.wait_for(lambda: page.surface.ready)
        self.wait_for(lambda: self.value(page, "!!state && !$('talk-section').hidden"))
        return window, page

    def describe(self, page, words):
        self.value(
            page,
            f"$('talk-text').value = {json.dumps(words)}; $('talk-send').click(); true",
        )

    def test_describe_a_look_moves_each_control_and_one_undo_puts_it_back(self):
        from browser.look.layout_preferences import preferences_from_config

        FakeAgent.asked = []
        FakeAgent.reply = json.dumps(
            {
                "summary": "Calmer and denser",
                "style": {"lumen": {"card_radius": 6, "light": 60}},
                "preferences": {"visual_effects": "balanced"},
                "layout": {"density": "compact", "tabs": {"style": "pill"}},
            }
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeAgent),
        ):
            window, page = self.open_style()
            styles = window.profile_manager.registry.page_style
            profile = window.profile_manager.current_profile_name
            config = window.config
            # Each control lit as it moves, as the page shows it.
            self.value(
                page,
                "window.lit = []; new MutationObserver(changes => { for (const c of"
                " changes) if (c.target.classList.contains('talk-lit')) lit.push("
                "(c.target.querySelector('input, select') || c.target).id ||"
                " c.target.className); }).observe(document.body, {attributes: true,"
                " subtree: true, attributeFilter: ['class']}); true",
            )
            self.describe(page, "calmer and denser")
            self.wait_for(lambda: page.talk.state == "done")
        # Your words and the look as it is went to your agent.
        (asked,) = FakeAgent.asked
        self.assertIn('"calmer and denser"', asked)
        self.assertIn("style.lumen.card_radius = 12 (whole number 0 to 28", asked)
        self.assertIn('layout.density = "comfortable"', asked)
        self.assertNotIn("safe_browsing", asked)
        # Applied at once, no popup: Style's values, View's, the layout's.
        lumen = styles.get(profile)["lumen"]
        self.assertEqual((lumen["card_radius"], lumen["light"]), (6, 60))
        self.assertEqual(config.get("visual_effects"), "balanced")
        layout = preferences_from_config(config)
        self.assertEqual((layout.density, layout.tabs["style"]), ("compact", "pill"))
        self.assertEqual(
            window.profile_manager.registry.tasks.settings_proposals.requests, {}
        )
        # The page's own fields show the new values, each lit as it moved.
        self.wait_for(lambda: self.value(page, "$('lumen-card_radius').value") == "6")
        self.wait_for(
            lambda: (
                {"lumen-card_radius", "lumen-light", "layout-density"}
                <= set(self.value(page, "lit"))
            )
        )
        rows = self.value(page, "[...$('talk-moved').children].map(r => r.textContent)")
        self.assertIn("Page corners12 px→ 6 px", rows)
        self.assertIn(
            "Calmer and denser. Changed 5 settings.",
            self.value(page, "$('talk-status').textContent"),
        )
        # One Undo puts every one back, and says so.
        self.value(page, "$('talk-undo').click(); true")
        self.wait_for(lambda: page.talk.state == "undone")
        lumen = styles.get(profile)["lumen"]
        self.assertNotIn("card_radius", lumen)
        self.assertNotIn("light", lumen)
        self.assertEqual(config.get("visual_effects"), "full")
        layout = preferences_from_config(config)
        self.assertEqual(
            (layout.density, layout.tabs["style"]), ("comfortable", "rounded")
        )
        self.wait_for(lambda: self.value(page, "$('lumen-card_radius').value") == "12")
        self.assertEqual(
            self.value(page, "$('talk-status').textContent"),
            "The look you had is back.",
        )

    def test_a_personality_goes_first_and_its_undo_puts_back_what_it_set(self):
        from browser.look.layout_preferences import preferences_from_config

        FakeAgent.reply = json.dumps(
            {"summary": "Airy", "style": {"personality": {"airiness": 90}}}
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeAgent),
        ):
            window, page = self.open_style()
            styles = window.profile_manager.registry.page_style
            profile = window.profile_manager.current_profile_name
            self.describe(page, "airy")
            self.wait_for(lambda: page.talk.state == "done")
            self.assertEqual(
                styles.get(profile)["personality"], {"boldness": 50, "airiness": 90}
            )
            self.assertEqual(preferences_from_config(window.config).density, "airy")
            # What the personality set is listed (and lit) too.
            moved = {m["control"] for m in page.talk.published()["moved"]}
            self.assertLessEqual(
                {"personality-airiness", "lumen-card_radius", "layout-density"}, moved
            )
            self.value(page, "$('talk-undo').click(); true")
            self.wait_for(lambda: page.talk.state == "undone")
        self.assertEqual(styles.get(profile)["personality"], {})
        self.assertEqual(styles.get(profile)["lumen"], {})
        self.assertEqual(preferences_from_config(window.config).density, "comfortable")

    def test_what_is_already_so_is_left_and_a_value_moved_twice_shows_once(self):
        FakeAgent.reply = json.dumps(
            {
                "summary": "Airy, corners as they are",
                "style": {
                    "personality": {"airiness": 90},
                    "lumen": {"card_radius": 12},
                    "glass": False,
                },
            }
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeAgent),
        ):
            window, page = self.open_style()
            self.describe(page, "airy, same corners")
            self.wait_for(lambda: page.talk.state == "done")
            # The personality moved the corners and the request put them
            # back: not listed as changed; glass was off already.
            moved = {m["label"] for m in page.talk.published()["moved"]}
            self.assertIn("Personality: dense to airy", moved)
            self.assertNotIn("Page corners", moved)
            self.assertNotIn("Liquid glass", moved)
            # Asked again, nothing is left to change: it says so.
            self.describe(page, "airy, same corners")
            self.wait_for(lambda: page.talk.state == "unchanged")
            self.assertEqual(
                self.value(page, "$('talk-status').textContent"),
                "Airy, corners as they are: it already looks like that.",
            )

    def test_a_request_outside_the_look_changes_nothing(self):
        FakeAgent.reply = json.dumps(
            {
                "summary": "Calmer, and safer",
                "style": {"glass": True},
                "preferences": {"safe_browsing": False},
            }
        )
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeAgent),
        ):
            window, page = self.open_style()
            styles = window.profile_manager.registry.page_style
            profile = window.profile_manager.current_profile_name
            self.describe(page, "calmer")
            self.wait_for(lambda: page.talk.state == "failed")
            self.assertIn(
                "safe_browsing is not part of the look",
                self.value(page, "$('talk-status').textContent"),
            )
        self.assertFalse(styles.get(profile)["glass"])
        self.assertIs(window.config.get("safe_browsing", True), True)

    def test_with_no_agent_to_ask_it_says_where_to_add_one(self):
        with patch(
            "browser.agents.providers.agent_once.agent_command", return_value=None
        ):
            window, page = self.open_style()
            self.describe(page, "calmer")
            self.wait_for(lambda: page.talk.state == "failed")
            self.assertIn(
                "Add an assistant", self.value(page, "$('talk-status').textContent")
            )
        # Not offered where agents are off.
        window.config.set("agent_features", False)
        page.publish()
        self.wait_for(lambda: self.value(page, "$('talk-section').hidden"))


if __name__ == "__main__":
    unittest.main()
