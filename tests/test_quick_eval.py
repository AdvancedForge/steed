"""The quick jobs' evaluation harness (browser.quick_eval): made-up tasks
for each job, scored against their expected answers, run against a fake
model on this computer, a fake coding agent and a command of your own;
reporting accuracy, answers in the job's shape, time and tokens."""

import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from browser import quick_eval
from services import agent_once, local_models
from services.quick_jobs import JOBS, fits

FIXTURES = Path(__file__).parent / "fixtures"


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
    return {"found": expected["found"], "answer": (expected["answer_has"] or [""])[0]}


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
            with patch("services.claude_code_provider.OTHER_BACKENDS", ()):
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


if __name__ == "__main__":
    unittest.main()
