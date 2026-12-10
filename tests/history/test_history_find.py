"""Find a Page I Saw: what is sent, what comes back, and opening the match."""

import time
import unittest
from unittest.mock import patch

from page_tools import test_writing_help as fixture

from browser.history.browsing_history import HistoryEntry
from browser.history.history_find import candidates, find_prompt, parse_matches

NOW = time.time()


class FindFunctionTests(unittest.TestCase):
    def test_a_month_of_titles_sites_and_dates_without_sensitive_sites(self):
        entries = [
            HistoryEntry(
                "https://news.example/heat-pumps",
                "Heat pumps, explained",
                NOW - 6 * 86400,
            ),
            HistoryEntry("https://mybank.example/", "Balance", NOW - 30),
            HistoryEntry("https://old.example/", "Old", NOW - 40 * 86400),
            HistoryEntry(
                "https://news.example/heat-pumps",
                "Heat pumps, explained",
                NOW - 7 * 86400,
            ),
        ]
        pages = candidates(entries, NOW)
        self.assertEqual(
            [p[:2] for p in pages],
            [("Heat pumps, explained", "https://news.example/heat-pumps")],
        )
        prompt = find_prompt("that heat pump article last week", pages, NOW)
        self.assertIn("“that heat pump article last week”", prompt)
        self.assertIn("1. Heat pumps, explained — news.example — ", prompt)
        self.assertNotIn("/heat-pumps", prompt)  # Sites, not full addresses.
        self.assertIn("Today is", prompt)

    def test_describing_words_leave_out_filler(self):
        from browser.history.history_find import content_words

        self.assertEqual(
            content_words("that heat pump article I read last week"), "heat pump"
        )

    def test_replies_are_checked(self):
        self.assertEqual(parse_matches('Here: [3, 1, 3, 99, "x"]', 3), [2, 0])
        self.assertEqual(parse_matches("none", 3), [])
        self.assertEqual(parse_matches("[]", 3), [])


class FindDialogTests(unittest.TestCase):
    setUpClass = classmethod(fixture.WritingHelpTests.setUpClass.__func__)
    setUp = fixture.WritingHelpTests.setUp
    tearDown = fixture.WritingHelpTests.tearDown
    wait = fixture.WritingHelpTests.wait

    def test_describing_a_page_finds_and_opens_it(self):
        prompts = []

        class Once(fixture.FakeOnce):
            def __init__(self, command, prompt, parent=None, **_):
                fixture.QObject.__init__(self, parent)
                prompts.append(prompt)
                self.running = True
                fixture.QTimer.singleShot(0, lambda: self.answered.emit("[1]"))

        self.window.history.record(
            "https://news.example/heat-pumps", "Heat pumps, explained"
        )
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Once),
            patch.object(
                fixture.BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
            dialog = shown[0]
            dialog.description.setText("that heat pump article")
            dialog.search()
            self.wait(lambda: dialog.matches)
            self.assertEqual(dialog.table.item(0, 0).text(), "Heat pumps, explained")
            self.assertIn("that heat pump article", prompts[0])
            before = len(self.window.tabs)
            dialog.open_selected()
        self.assertEqual(len(self.window.tabs), before + 1)

    def test_a_short_list_says_how_many_and_its_buttons_stay_in_view(self):
        # Five of six pages read as one cut off, and Open and Close scrolled
        # out of the dialog below the matches (everyday review).
        from PyQt6.QtWidgets import QDialogButtonBox

        class Once(fixture.FakeOnce):
            def __init__(self, command, prompt, parent=None, **_):
                fixture.QObject.__init__(self, parent)
                self.running = True
                fixture.QTimer.singleShot(
                    0, lambda: self.answered.emit("[1, 2, 3, 4, 5]")
                )

        for number in range(6):
            self.window.history.record(
                f"https://site{number}.example/", f"Page {number}"
            )
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Once),
            patch.object(
                fixture.BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
            dialog = shown[0]
            dialog.description.setText("a page")
            dialog.search()
            self.wait(lambda: dialog.matches)
        self.assertEqual(len(dialog.matches), 5)
        self.assertIn("5 closest of the 6 pages", dialog.status.text())
        # A button box is drawn as the dialog's footer, always in view, and
        # what the matches are is said above them, not under that footer.
        self.assertIsInstance(dialog.open_button.parent(), QDialogButtonBox)
        layout = dialog.layout()
        self.assertLess(layout.indexOf(dialog.status), layout.indexOf(dialog.table))
        dialog.close()

    def test_find_with_names_each_assistant_and_the_one_it_uses(self):
        from browser.history.history_find import FindInHistoryDialog

        config = self.window.config
        config.set("watch_agent", "claude")  # Your helper,
        config.set("new_chat_agent", "codex")  # and your sidebar agent.
        with (
            patch(
                "browser.agents.providers.agent_once.installed_agents",
                return_value=["claude", "codex"],
            ),
            patch(
                "browser.agents.providers.agent_once.shutil.which",
                side_effect=lambda name: "/bin/" + name,
            ),
        ):
            dialog = FindInHistoryDialog(self.window, ["claude", "-p"])
            self.assertEqual(
                [dialog.find_with.itemText(i) for i in range(dialog.find_with.count())],
                [
                    "Claude Code (titles, sites and dates)",
                    "Codex, your sidebar agent (titles, sites and dates)",
                    "Your embeddings service (search by meaning)",
                ],
            )
            self.assertEqual(dialog.find_with.currentIndex(), 0)
            self.assertIn("Claude Code looks through", dialog.note.text())
            # Your sidebar agent instead: it does the quick jobs from now on.
            dialog.find_with.setCurrentIndex(1)
            self.assertEqual(config.get("watch_agent"), "codex")
            self.assertEqual(dialog.command[0], "codex")
            self.assertIn("Codex looks through", dialog.note.text())
        # Remember what I read: whether it is on, and its switch, right here
        # (not only "with Remember what I read on").
        config.set("remember_pages", False)
        dialog = FindInHistoryDialog(self.window, ["claude", "-p"])
        self.assertNotIn("Remember what I read on", dialog.note.text())
        self.assertFalse(dialog.remember.isChecked())
        self.assertTrue(dialog.remember_note.text().startswith("Off: only titles"))
        self.assertIn("Settings → General", dialog.remember.toolTip())
        dialog.remember.setChecked(True)
        self.assertTrue(config.get("remember_pages"))
        self.assertTrue(dialog.remember_note.text().startswith("On: your words"))
        dialog.close()
        config.set("remember_pages", False)

    def test_find_says_what_its_agent_used(self):
        # Round 13: what the agent reported using, and whose plan it said.
        class Once(fixture.FakeOnce):
            def __init__(self, command, prompt, parent=None, **_):
                fixture.QObject.__init__(self, parent)
                self.running = True

                def answer():
                    self.used.emit(
                        {
                            "agent": "Claude Code",
                            "input_tokens": 4003,
                            "output_tokens": 40,
                            "cost_usd": 0.0123,
                            "billing": "claude_plan",
                            "plan": "Max",
                        }
                    )
                    self.answered.emit("[1]")

                fixture.QTimer.singleShot(0, answer)

        self.window.history.record(
            "https://news.example/heat-pumps", "Heat pumps, explained"
        )
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Once),
            patch.object(
                fixture.BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
            dialog = shown[0]
            dialog.description.setText("that heat pump article")
            dialog.search()
            self.wait(lambda: not dialog.used.isHidden())
        self.assertEqual(
            dialog.used.text(),
            "Claude Code used 4,043 tokens on your Claude Max plan ($0.01 at API "
            "prices).",
        )
        dialog.close()

    def test_remembered_text_finds_pages_on_this_computer(self):
        class Once(fixture.FakeOnce):
            def __init__(self, command, prompt, parent=None, **_):
                fixture.QObject.__init__(self, parent)
                self.running = True
                fixture.QTimer.singleShot(0, lambda: self.answered.emit("[]"))

        memory = self.window.history.memory
        if memory is None:
            self.skipTest("This profile keeps no page text")
        memory.remember(
            "https://energy.example/guide",
            "A guide",
            "Choosing a heat pump for an old house, with costs.",
        )
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Once),
            patch.object(
                fixture.BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
            dialog = shown[0]
            dialog.description.setText("that heat pump article last week")
            dialog.search()
            # Shown at once, before the assistant answers, and kept after.
            self.assertEqual(dialog.table.item(0, 0).text(), "A guide")
            self.wait(lambda: dialog.go.isEnabled())
        self.assertEqual(dialog.matches[0][1], "https://energy.example/guide")


if __name__ == "__main__":
    unittest.main()
