"""Find a Page I Saw: what is sent, what comes back, and opening the match."""

import time
import unittest
from unittest.mock import patch

import test_writing_help as fixture

from browser.browsing_history import HistoryEntry
from ui.history_find import candidates, find_prompt, parse_matches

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
        from ui.history_find import content_words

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
            patch("services.agent_once.agent_command", return_value=["fake"]),
            patch("services.agent_once.AgentOnce", Once),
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

    def test_find_with_names_each_assistant_and_the_one_it_uses(self):
        from ui.history_find import FindInHistoryDialog

        config = self.window.config
        config.set("watch_agent", "claude")  # Your helper,
        config.set("new_chat_agent", "codex")  # and your sidebar agent.
        with (
            patch(
                "services.agent_once.installed_agents",
                return_value=["claude", "codex"],
            ),
            patch(
                "services.agent_once.shutil.which",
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
            self.assertIn(
                "Claude Code (your helper assistant) looks through", dialog.note.text()
            )
            # Your sidebar agent instead: it is your helper from now on.
            dialog.find_with.setCurrentIndex(1)
            self.assertEqual(config.get("watch_agent"), "codex")
            self.assertEqual(dialog.command[0], "codex")
            self.assertIn(
                "Codex (your helper assistant) looks through", dialog.note.text()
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
            patch("services.agent_once.agent_command", return_value=["fake"]),
            patch("services.agent_once.AgentOnce", Once),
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
