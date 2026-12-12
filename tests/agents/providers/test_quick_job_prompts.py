"""Quick jobs' questions for small models (round 15): each says its JSON
answer's shape last, its answer is read from JSON (or as older agents said
it), and a model on this computer gets a smaller question (fewer pages,
shorter lines) and is asked for the job's shape."""

import re
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from page_tools.writing_help_support import FakeOnce, WritingHelpFixture
from PyQt6.QtCore import QObject, QTimer

from browser.agents.providers import local_models, quick_jobs
from browser.history.history_find import find_prompt, parse_matches
from browser.history.history_topics import parse_topics, topics_prompt
from browser.tabs.tab_organizer import organize_prompt, parse_plan
from browser.watches import watches
from browser.window.browser_window import BrowserWindow

NOW = time.mktime((2026, 11, 20, 12, 0, 0, 0, 0, -1))
LOCAL = local_models.entry("local:qwen3:4b@http://127.0.0.1:11434/v1")


def listed(prompt):
    """The numbered lines of a prompt."""
    return [line for line in prompt.splitlines() if re.match(r"\d+\. ", line)]


class QuickJobPromptTests(unittest.TestCase):
    def test_find_a_page_sends_a_small_model_the_pages_most_like_your_words(self):
        pages = [
            (f"Page {n}", f"https://site{n}.example/", NOW - n * 600)
            for n in range(400)
        ]
        pages[249] = (
            "Heat pumps, explained",
            "https://news.example/hp",
            NOW - 86400 * 6,
        )
        pages[389] = ("Pumps for every home", "https://heat.example/", NOW - 86400 * 9)
        full = find_prompt("that heat pump article last week", pages, NOW)
        self.assertEqual(len(listed(full)), 400)
        self.assertTrue(full.endswith('{"pages": [numbers]}'))
        small = find_prompt("that heat pump article last week", pages, NOW, small=True)
        lines = listed(small)
        self.assertEqual(len(lines), 60)
        # They keep their numbers, newest first: the answer means the same.
        self.assertTrue(
            any(
                line.startswith("250. Heat pumps, explained — news.example — ")
                for line in lines
            )
        )
        self.assertIn("390. Pumps for every home — heat.example — ", small)
        self.assertEqual(lines[0][:10], "1. Page 0 ")
        self.assertTrue(small.endswith('{"pages": [numbers]}'))
        self.assertEqual(parse_matches('{"pages": [250, 3, 250]}', 400), [249, 2])
        self.assertEqual(parse_matches("<think>[7]</think>[2]", 400), [1])

    def test_topics_and_tabs_send_a_small_model_less(self):
        pages = [(f"Page {n}", f"https://site{n}.example/a/b") for n in range(150)]
        self.assertEqual(len(listed(topics_prompt(pages))), 150)
        small = topics_prompt(pages, small=True)
        self.assertEqual(len(listed(small)), 80)
        self.assertIn('{"topics": [{"topic": "...", "pages": [numbers]}]}', small)
        self.assertEqual(
            parse_topics('{"topics": [{"topic": "Trip", "pages": [2, 1]}]}', 2),
            [("Trip", [0, 1])],
        )
        tabs = [
            ("Flights to Oslo " * 10, f"https://air.example/flights/{'x' * 90}?q=1")
        ] * 120
        lines = listed(organize_prompt(tabs, small=True))
        self.assertEqual(len(lines), 60)
        self.assertEqual(
            lines[0],
            # The title's first 80 letters, the site and the path's first 40.
            "1. "
            + ("Flights to Oslo " * 10)[:80].rstrip()
            + " — air.example/flights/"
            + "x" * 31,
        )
        self.assertEqual(len(listed(organize_prompt(tabs))), 120)
        self.assertEqual(
            parse_plan(
                '```json\n{"groups": [{"name": "Trip", "tabs": [1, 2]}], '
                '"duplicates": []}\n```',
                2,
            ),
            {"groups": [("Trip", [0, 1])], "duplicates": []},
        )

    def test_a_watch_check_answers_in_json_or_as_older_agents_did(self):
        before, after = "Kettle $59. " * 400, "Kettle $44. " * 400
        prompt = watches.judge_prompt(
            "price under $50", "Kettle", "https://k.test", before, after
        )
        self.assertIn(after[:3500], prompt)
        self.assertNotIn(after[:3501], prompt)
        self.assertIn('{"notify": true, "summary": ', prompt)
        small = watches.judge_prompt(
            "price under $50", "Kettle", "https://k.test", before, after, small=True
        )
        self.assertIn(after[:1500], small)
        self.assertNotIn(after[:1501], small)
        self.assertEqual(
            watches.verdict_of('{"notify": true, "summary": "Now $44."}'), "Now $44."
        )
        quiet = '{"notify": false, "summary": "$59 is now $55."}'
        self.assertEqual(watches.verdict_of(quiet), "")
        self.assertEqual(watches.quiet_note(quiet), "$59 is now $55.")
        # Told to notify, with nothing to say: unclear (Steed says what changed).
        self.assertIsNone(watches.verdict_of('{"notify": true, "summary": ""}'))
        self.assertEqual(watches.verdict_of("NOTIFY: Back in stock."), "Back in stock.")
        self.assertEqual(watches.verdict_of("QUIET: [1, 2] went up"), "")

    def test_a_watch_asks_a_small_model_for_its_shape(self):
        asked = []

        class Once(FakeOnce):
            def __init__(self, command, prompt, parent=None, **options):
                QObject.__init__(self)
                asked.append((command, prompt, options))

        holder = SimpleNamespace(agent=lambda: LOCAL, closed=False, judge=None)
        watch = {
            "instruction": "price under $50",
            "title": "Kettle",
            "url": "https://k.test",
        }
        with patch.object(watches, "AgentOnce", Once):
            watches.WatchService._ask_agent(holder, watch, "$59 " * 1000, "$44 " * 1000)
        command, prompt, options = asked[0]
        self.assertIs(command, LOCAL)
        self.assertEqual(options["schema"], quick_jobs.WATCH_SCHEMA)
        self.assertIn(("$44 " * 1000)[:1500], prompt)
        self.assertNotIn(("$44 " * 1000)[:1501], prompt)

    def test_the_shapes_say_what_each_job_answers(self):
        self.assertTrue(quick_jobs.fits('{"pages": [3, 1]}', quick_jobs.FIND_SCHEMA))
        self.assertFalse(
            quick_jobs.fits('{"pages": [1, 2, 3, 4, 5, 6]}', quick_jobs.FIND_SCHEMA)
        )
        self.assertTrue(
            quick_jobs.fits(
                '{"groups": [{"name": "Trip", "tabs": [1]}], "duplicates": [2]}',
                quick_jobs.PLAN_SCHEMA,
            )
        )
        self.assertFalse(quick_jobs.fits('{"groups": []}', quick_jobs.PLAN_SCHEMA))
        self.assertTrue(
            quick_jobs.fits(
                '{"topics": [{"topic": "Trip", "pages": [1]}]}',
                quick_jobs.TOPICS_SCHEMA,
            )
        )
        self.assertTrue(
            quick_jobs.fits('{"notify": false, "summary": ""}', quick_jobs.WATCH_SCHEMA)
        )
        self.assertFalse(
            quick_jobs.fits('{"notify": "yes", "summary": ""}', quick_jobs.WATCH_SCHEMA)
        )
        prompt = quick_jobs.question_prompt(
            "How much?", "Kettle", "https://k.test", "x" * 9000
        )
        self.assertIn("x" * 6000, prompt)
        self.assertNotIn("x" * 6001, prompt)
        self.assertEqual(
            quick_jobs.question_answer('{"found": true, "answer": " $44 "}'),
            {"found": True, "answer": "$44"},
        )
        self.assertIsNone(quick_jobs.question_answer("It is $44."))

    def test_whether_a_message_needs_the_agent_is_asked_without_the_page(self):
        full = quick_jobs.needs_agent_prompt(
            "  What's   the price? ", "Kettle", "https://k.test", selected=True
        )
        self.assertIn('"What\'s the price?"', full)
        self.assertIn('Attached: the page "Kettle" (https://k.test), some of', full)
        self.assertIn("For example", full)
        small = quick_jobs.needs_agent_prompt(
            "What's the price?", "Kettle", "https://k.test", small=True
        )
        self.assertIn('Attached: the page "Kettle" (https://k.test).', small)
        self.assertNotIn("For example", small)
        self.assertLess(len(small), 1200)  # It would come before every message.
        self.assertIn("Attached: no page.", quick_jobs.needs_agent_prompt("Hi"))
        self.assertTrue(small.endswith("when the quick reader can answer.\n"))
        self.assertEqual(
            quick_jobs.needs_agent_answer('<think>hm</think>{"needs_agent": false}'),
            {"needs_agent": False},
        )
        for unclear in ('{"needs_agent": "no"}', "false", "The agent, I think."):
            with self.subTest(unclear=unclear):
                self.assertIsNone(quick_jobs.needs_agent_answer(unclear))
        self.assertTrue(
            quick_jobs.fits('{"needs_agent": true}', quick_jobs.NEEDS_AGENT_SCHEMA)
        )
        self.assertFalse(
            quick_jobs.fits('{"needs_agent": 1}', quick_jobs.NEEDS_AGENT_SCHEMA)
        )


class QuickJobDialogTests(unittest.TestCase):
    setUpClass = classmethod(WritingHelpFixture.setUpClass.__func__)
    setUp = WritingHelpFixture.setUp
    tearDown = WritingHelpFixture.tearDown
    wait = WritingHelpFixture.wait

    def test_dialogs_ask_for_their_shape_and_say_who_answers_instead(self):
        asked = []

        class Once(FakeOnce):
            def __init__(self, command, prompt, parent=None, **options):
                QObject.__init__(self, parent)
                asked.append((prompt, options))
                self.running = True
                QTimer.singleShot(
                    0,
                    lambda: self.fell_back.emit(
                        "qwen3:4b on this computer gave an answer Steed couldn't "
                        "use, so Claude Code answers instead."
                    ),
                )

        self.window.history.record("https://news.example/heat-pumps", "Heat pumps")
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command", return_value=LOCAL
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", Once),
            patch.object(
                BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.window.find_in_history()
            dialog = shown[0]
            dialog.description.setText("that heat pump article")
            dialog.search()
            self.wait(lambda: "answers instead" in dialog.status.text())
        self.assertEqual(asked[0][1]["schema"], quick_jobs.FIND_SCHEMA)
        self.assertIn("Claude Code answers instead", dialog.status.text())


if __name__ == "__main__":
    unittest.main()
