"""The quick jobs' evaluation harness (browser.quick_eval): made-up tasks
for each job, scored against their expected answers, run against a fake
model on this computer, a fake coding agent and a command of your own;
reporting accuracy, answers in the job's shape, time and tokens."""

import colorsys
import io
import json
import re
import statistics
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import repo

from browser import quick_eval
from browser.agents.providers import agent_once, local_models
from browser.agents.providers.quick_jobs import JOBS, accepts, fits

FIXTURES = repo.FIXTURES
HARD = FIXTURES / "quick_jobs_hard"


def a_value(spec):
    """A value a style request's spec accepts."""
    if not isinstance(spec, dict):
        return spec
    if "any" in spec:
        return spec["any"][0]
    if "hue" in spec:
        start, end = spec["hue"]
        hue = (start + end + (360 if start > end else 0)) / 2 % 360
        rgb = colorsys.hls_to_rgb(hue / 360, 0.45, 0.7)
        return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)
    low, high = spec.get("min", spec.get("max")), spec.get("max", spec.get("min"))
    return (low + high) // 2


def look_reply(changes):
    """A style request's reply: {"style.lumen.light": 60} as Style by talking
    takes it ({"style": {"lumen": {"light": 60}}})."""
    reply = {"summary": "As asked."}
    for name, value in changes.items():
        area, *path, last = name.split(".")
        place = reply.setdefault(area, {})
        for key in path:
            place = place.setdefault(key, {})
        place[last] = value
    return reply


def right_answer(job, expected):
    """The reply a perfect assistant gives, as JSON of the job's shape."""
    if job == "find_page":
        return {"pages": expected["pages"]}
    if job == "history_topics":
        return {
            "topics": [
                {"topic": f"Topic {n}", "pages": p}
                for n, p in enumerate(expected["topics"])
            ]
        }
    if job == "organize_tabs":
        return {
            "groups": [
                {"name": f"Group {n}", "tabs": t}
                for n, t in enumerate(expected["groups"])
            ],
            "duplicates": expected["duplicates"],
        }
    if job == "watch_check":
        return {
            "notify": expected["notify"],
            "summary": " ".join(expected["mentions"]) or "It changed.",
        }
    if job == "needs_agent":
        return {"needs_agent": expected["needs_agent"]}
    if job == "style_request":
        # The first way each change may be made.
        first = [next(iter(need.items())) for need in expected["change"]]
        return look_reply({name: a_value(spec) for name, spec in first})
    return {"found": expected["found"], "answer": (expected["answer_has"] or [""])[0]}


def wrong_answer(job, task):
    """A reply of the job's shape that gets the task wrong."""
    expected, given = task["expected"], task["input"]
    if job == "find_page":
        pages = range(1, len(given["pages"]) + 1)
        return {"pages": [next(n for n in pages if n not in expected["pages"])]}
    if job == "history_topics":
        every = list(range(1, len(given["pages"]) + 1))
        return {"topics": [{"topic": "Everything", "pages": every}]}
    if job == "organize_tabs":
        every = list(range(1, len(given["tabs"]) + 1))
        return {"groups": [{"name": "Everything", "tabs": every}], "duplicates": []}
    if job == "watch_check":
        return {"notify": not expected["notify"], "summary": "It changed."}
    if job == "needs_agent":
        return {"needs_agent": not expected["needs_agent"]}
    if job == "style_request":
        # A setting nobody asked about.
        named = {name for need in expected["change"] for name in need}
        named |= set(expected.get("may", {}))
        name = next(
            name
            for name in ("style.status_bar", "style.menu_bar", "layout.tabs.favicons")
            if name not in named
        )
        return look_reply({name: not given["now"][name]})
    return {"found": not expected["found"], "answer": "It doesn't say."}


class ScriptedModel(BaseHTTPRequestHandler):
    """A model on this computer that answers each prompt it knows."""

    answers = {}
    fallback = "I don't know."

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][-1]["content"]
        text = type(self).answers.get(prompt, type(self).fallback)
        raw = json.dumps(
            {
                "choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": len(prompt) // 4, "completion_tokens": 12},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        raw = json.dumps({"data": [{"id": "tiny:1b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class QuickEvalTests(unittest.TestCase):
    def setUp(self):
        self.tasks = quick_eval.load_tasks()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        ScriptedModel.answers = {}
        self.addCleanup(local_models.remember, [])

    def test_every_job_has_made_up_tasks_whose_expected_answers_score_fully(self):
        self.assertEqual(set(self.tasks), set(JOBS))
        for job, tasks in self.tasks.items():
            self.assertGreaterEqual(len(tasks), 3, job)
            self.assertEqual(len({t["id"] for t in tasks}), len(tasks), job)
            for task in tasks:
                with self.subTest(job=job, task=task["id"]):
                    reply = json.dumps(right_answer(job, task["expected"]))
                    self.assertTrue(fits(reply, JOBS[job].schema))
                    answer = JOBS[job].answer(reply, task["input"])
                    self.assertEqual(JOBS[job].score(answer, task["expected"]), 1.0)
                    for small in (False, True):
                        self.assertIn("JSON", JOBS[job].prompt(task["input"], small))
        # Nothing real: every address is a made-up one.
        text = "".join(p.read_text() for p in (FIXTURES / "quick_jobs").glob("*.json"))
        self.assertNotIn("http://", text)
        for address in __import__("re").findall(r"https://([^/\"]+)", text):
            self.assertTrue(address.endswith(".example"), address)

    def test_a_model_on_this_computer_is_measured_as_steed_asks_it(self):
        for job, tasks in self.tasks.items():
            for task in tasks:
                prompt = JOBS[job].prompt(task["input"], True)  # Small prompts.
                ScriptedModel.answers[prompt] = json.dumps(
                    right_answer(job, task["expected"])
                )
        asker = quick_eval.LocalAsker(self.base, "tiny:1b")
        results = quick_eval.run(asker, self.tasks)
        self.assertEqual(len(results), sum(len(t) for t in self.tasks.values()))
        table = quick_eval.summary(results)
        self.assertEqual(table["all"]["accuracy"], 1.0)
        self.assertEqual(table["all"]["in_shape"], 1.0)
        self.assertEqual(table["all"]["errors"], 0)
        self.assertEqual(table["find_page"]["output_tokens"], 12)
        self.assertGreater(table["find_page"]["input_tokens"], 100)
        text = quick_eval.report(asker.name, table, True)
        self.assertIn(
            "Quick jobs on tiny:1b at " + self.base + " (small prompts)", text
        )
        self.assertIn("find_page", text)
        # An assistant that doesn't answer in shape scores little.
        ScriptedModel.answers = {}
        table = quick_eval.summary(quick_eval.run(asker, self.tasks))
        self.assertEqual(table["all"]["in_shape"], 0.0)
        self.assertLess(table["all"]["accuracy"], 0.2)

    def test_a_coding_agent_or_your_own_command_and_a_json_record(self):
        fake = str(FIXTURES / "fake_json_agent.py")
        found = {
            "claude": [sys.executable, fake, "claude", '{"pages": [10]}'],
            "codex": [],
        }
        with patch.object(agent_once, "agent_commands", lambda: found):
            asker = quick_eval.AgentAsker("claude")
            tasks = {"find_page": self.tasks["find_page"][:1]}
            with patch(
                "browser.agents.providers.claude_code_provider.OTHER_BACKENDS", ()
            ):
                [result] = quick_eval.run(asker, tasks, keep_replies=True)
        self.assertEqual(result["score"], 1.0)  # The heat pump article.
        self.assertEqual((result["input_tokens"], result["output_tokens"]), (4003, 40))
        self.assertEqual(result["reply"], '{"pages": [10]}')
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run.json"
            command = f'{sys.executable} -c "print(\'{{\\"pages\\": []}}\')"'
            printed = io.StringIO()
            with redirect_stdout(printed), patch("sys.stderr", io.StringIO()):
                quick_eval.main(
                    ["--provider", "command", "--command", command, "--jobs",
                     "find_page", "--json", str(out)]
                )  # fmt: skip
            record = json.loads(out.read_text())
        self.assertIn("accuracy", printed.getvalue())
        self.assertEqual(record["summary"]["find_page"]["tasks"], 10)
        self.assertEqual(record["summary"]["find_page"]["accuracy"], 0.1)  # [] once.
        self.assertIsNone(record["summary"]["all"]["input_tokens"])
        self.assertFalse(record["small_prompts"])

    def test_a_look_scores_what_was_asked_less_what_was_not(self):
        job = JOBS["style_request"]
        task = {
            "request": "rounder and dark",
            "now": self.tasks["style_request"][0]["input"]["now"],
        }
        self.assertEqual(task["now"]["style.lumen.card_radius"], 12)
        expected = {
            "change": [
                {"style.lumen.card_radius": {"min": 14, "max": 18}},
                {"preferences.dark_mode": True, "preferences.dark_pages": True},
            ],
            "may": {"style.lumen.card_shadow": None},
        }

        def score(reply, expected=expected):
            return job.score(job.answer(json.dumps(reply), task), expected)

        both = {
            "style": {"lumen": {"card_radius": 16}},
            "preferences": {"dark_mode": True},
        }
        self.assertEqual(score(both), 1.0)
        # Either way of a change will do; what may change costs nothing.
        other = {"style": {"lumen": {"card_radius": 14, "card_shadow": 40}},
                 "preferences": {"dark_pages": True}}  # fmt: skip
        self.assertEqual(score(other), 1.0)
        self.assertEqual(score({"style": {"lumen": {"card_radius": 16}}}), 0.5)
        # Too far, or a setting nobody asked about: a quarter off each.
        too_far = {
            "style": {"lumen": {"card_radius": 26}},
            "preferences": {"dark_mode": True},
        }
        self.assertEqual(score(too_far), 0.25)
        self.assertEqual(score({**both, "layout": {"tabs": {"style": "pill"}}}), 0.75)
        # A value already so is no change.
        same = {
            "style": {"lumen": {"card_radius": 12}},
            "preferences": {"dark_mode": True},
        }
        self.assertEqual(score(same), 0.5)
        # Anything outside the look: Steed refuses the whole answer.
        outside = {
            **both,
            "preferences": {"dark_mode": True, "home_page": "https://x.example"},
        }
        self.assertEqual(score(outside), 0.0)
        self.assertIsNone(job.answer("Rounder and darker, done!", task))
        # Something Style can't do: no change is right, any change wrong.
        self.assertEqual(
            score({"summary": "Style has no setting for that."}, {"change": []}), 1.0
        )
        self.assertEqual(score(both, {"change": []}), 0.0)
        # Colours by their hue (not greys), numbers in a range.
        self.assertTrue(accepts({"hue": [90, 160]}, "#2f9e44"))
        self.assertFalse(accepts({"hue": [90, 160]}, "#d9480f"))
        self.assertFalse(accepts({"hue": [90, 160]}, "#7a7d7a"))
        self.assertTrue(accepts({"hue": [340, 15]}, "#E03131"))
        self.assertTrue(accepts({"min": 14}, 20))
        self.assertFalse(accepts({"min": 14}, True))
        # The prompt is Style by talking's, for any assistant.
        from browser.look import style_talk

        asked = style_talk.prompt("rounder and dark", task["now"])
        self.assertEqual(job.prompt(task, False), asked)
        self.assertEqual(job.prompt(task, True), asked)
        self.assertTrue(fits(json.dumps({"summary": "x", **both}), job.schema))
        self.assertFalse(
            fits('{"summary": "x", "layout": {"density": "huge"}}', job.schema)
        )

    def test_with_no_address_it_uses_a_model_found_on_this_computer(self):
        printed = io.StringIO()
        with (
            patch.object(
                local_models, "SERVERS", (("Ollama", self.server.server_port),)
            ),
            redirect_stdout(printed),
        ):
            quick_eval.main(["--jobs", "watch_check", "--limit", "2", "--quiet"])
        self.assertIn(
            f"Quick jobs on tiny:1b at {self.base} (small prompts)", printed.getvalue()
        )
        with patch.object(local_models, "SERVERS", ()), self.assertRaises(SystemExit):
            with patch("sys.stderr", io.StringIO()):
                quick_eval.main(["--jobs", "watch_check"])


class HardSetTests(unittest.TestCase):
    """The hard set (tests/fixtures/quick_jobs_hard), for evaluation only and
    never for training: each expected answer scores fully, a wrong one
    doesn't, and what Steed sends a model on this computer holds the answer."""

    def setUp(self):
        self.tasks = quick_eval.load_tasks(HARD)

    def test_expected_answers_score_fully_and_wrong_ones_do_not(self):
        self.assertEqual(set(self.tasks), set(JOBS))
        self.assertGreaterEqual(sum(len(t) for t in self.tasks.values()), 200)
        for job, tasks in self.tasks.items():
            self.assertGreaterEqual(len(tasks), 30, job)
            self.assertEqual(len({t["id"] for t in tasks}), len(tasks), job)
            for task in tasks:
                with self.subTest(job=job, task=task["id"]):
                    reply = json.dumps(right_answer(job, task["expected"]))
                    self.assertTrue(fits(reply, JOBS[job].schema))
                    answer = JOBS[job].answer(reply, task["input"])
                    self.assertEqual(JOBS[job].score(answer, task["expected"]), 1.0)
                    reply = json.dumps(wrong_answer(job, task))
                    self.assertTrue(fits(reply, JOBS[job].schema))
                    answer = JOBS[job].answer(reply, task["input"])
                    self.assertLess(JOBS[job].score(answer, task["expected"]), 1.0)

    def test_a_small_model_is_sent_all_it_needs(self):
        from browser.agents.providers.quick_jobs import (
            QUESTION_CHARS,
            _when,
            question_prompt,
        )
        from browser.history import history_find, history_topics
        from browser.tabs import tab_organizer
        from browser.watches.watches import SMALL_JUDGE_CHARS

        for task in self.tasks["find_page"]:
            with self.subTest(job="find_page", task=task["id"]):
                given = task["input"]
                days = [_when(p["visited"]) for p in given["pages"]]
                self.assertEqual(days, sorted(days, reverse=True))  # Newest first.
                oldest = _when(given["today"]) - history_find.DAYS * 86400
                self.assertTrue(all(oldest < d <= _when(given["today"]) for d in days))
                pages = [(p["title"], p["url"], 0) for p in given["pages"]]
                shown = history_find.shortlist(given["description"], pages)
                for n in task["expected"]["pages"]:
                    self.assertIn(n - 1, shown)  # Still listed in a small prompt.
        for task in self.tasks["history_topics"]:
            pages, topics = task["input"]["pages"], task["expected"]["topics"]
            self.assertLessEqual(len(pages), history_topics.SMALL_PAGES, task["id"])
            self.assertLessEqual(len(topics), 8, task["id"])
        for task in self.tasks["organize_tabs"]:
            tabs, expected = task["input"]["tabs"], task["expected"]
            self.assertLessEqual(len(tabs), tab_organizer.SMALL_TABS, task["id"])
            self.assertTrue(all(len(t["title"]) <= 80 for t in tabs), task["id"])
            self.assertLessEqual(len(expected["groups"]), tab_organizer.MAX_GROUPS)
            grouped = {n for group in expected["groups"] for n in group}
            self.assertFalse(grouped & set(expected["duplicates"]), task["id"])
        for task in self.tasks["watch_check"]:
            for text in (task["input"]["before"], task["input"]["after"]):
                self.assertLessEqual(len(text), SMALL_JUDGE_CHARS, task["id"])
        for task in self.tasks["page_question"]:
            text = task["input"]["text"]
            self.assertLessEqual(len(text), QUESTION_CHARS // 2, task["id"])
        # No longer than the other jobs' small prompts (a page question's at
        # its longest); whether a message needs the agent would be asked
        # before every message, so far shorter, and its set is balanced.
        most = len(question_prompt("?" * 300, "t" * 200, "u" * 300, "x" * 9000, True))
        for task in self.tasks["needs_agent"]:
            prompt = JOBS["needs_agent"].prompt(task["input"], True)
            self.assertLessEqual(len(prompt), min(most, 1200), task["id"])
        share = statistics.mean(
            t["expected"]["needs_agent"] for t in self.tasks["needs_agent"]
        )
        self.assertTrue(0.4 <= share <= 0.6, share)
        # A look's prompt (the same for any assistant) lists every value
        # Style by talking may change, as it is now; a task names only those.
        from browser.look import look

        names = {"style." + ".".join(path) for path in look.STYLE}
        names |= {"preferences." + key for key in look.APPEARANCE}
        names |= {"layout." + ".".join(path) for path in look.LAYOUT}
        for task in self.tasks["style_request"]:
            given, expected = task["input"], task["expected"]
            self.assertEqual(set(given["now"]), names, task["id"])
            named = {name for need in expected["change"] for name in need}
            self.assertLessEqual(named | set(expected.get("may", {})), names)
            prompt = JOBS["style_request"].prompt(given, True)
            self.assertLessEqual(len(prompt), most, task["id"])

    def test_it_is_made_up_and_marked_for_evaluation_only(self):
        text = ""
        for path in HARD.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("never train", data["about"], path.name)
            text += path.read_text(encoding="utf-8")
        self.assertNotIn("http://", text)
        for address in re.findall(r"https://([^/\"?#]+)", text):
            self.assertTrue(address.endswith(".example"), address)


if __name__ == "__main__":
    unittest.main()
