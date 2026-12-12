"""Quick jobs on a model on this computer (round 15, the "GPU hours" idea):
Steed finds a local OpenAI-compatible server on its default port, lists its
models, asks one for the job's JSON shape, and when its answer doesn't fit
(or it doesn't answer) your sidebar agent answers instead, unless you said
nothing should leave this computer. Tested with a fake server: Steed never
downloads a model."""

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import repo
from qt_test_support import WAIT_SECONDS, application
from settings import test_html_settings as settings

from agents.tasks.task_service_support import TaskServiceFixture
from browser.agents.providers import agent_activity, agent_once, local_models

FAKE_AGENT = str(repo.FIXTURES / "fake_json_agent.py")
SCHEMA = {
    "type": "object",
    "properties": {"pages": {"type": "array", "items": {"type": "integer"}}},
    "required": ["pages"],
}


class FakeLocalServer(BaseHTTPRequestHandler):
    """An OpenAI-compatible server on this computer (as Ollama, llama.cpp's
    server, LM Studio and vLLM answer): its models, and scripted answers."""

    models = ["qwen3:4b", "nomic-embed-text", "llama3.2:3b"]
    answer = '{"pages": [2]}'
    status = 200
    refuse_shapes = False
    requests = []

    def log_message(self, *_):
        pass

    def _send(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/v1/models":
            self._send(200, {"data": [{"id": m} for m in type(self).models]})
        else:
            self._send(404, {"error": "no"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(body)
        if type(self).refuse_shapes and "response_format" in body:
            self._send(400, {"error": {"message": "response_format not supported"}})
            return
        if type(self).status != 200:
            self._send(type(self).status, {"error": {"message": "broken"}})
            return
        self._send(
            200,
            {
                "choices": [
                    {"message": {"role": "assistant", "content": type(self).answer}}
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 8},
            },
        )


class Config(dict):
    def set(self, key, value):
        self[key] = value


def serve():
    FakeLocalServer.requests = []
    FakeLocalServer.answer = '{"pages": [2]}'
    FakeLocalServer.status = 200
    FakeLocalServer.refuse_shapes = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLocalServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def closed_port():
    """A port nothing listens on."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class LocalModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.server = serve()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port
        self.base = f"http://127.0.0.1:{self.port}/v1"
        self.addCleanup(local_models.remember, [])
        self.servers = [("Ollama", self.port), ("vLLM", closed_port())]

    def wait(self, condition):
        TaskServiceFixture.wait_for(self, condition, WAIT_SECONDS)

    def find(self):
        finder = local_models.Finder(servers=self.servers)
        finder.look()
        self.wait(lambda: finder.finished)
        return local_models.found()

    def test_a_server_on_its_default_port_is_found_with_its_chat_models(self):
        self.assertEqual(
            [port for _, port in local_models.SERVERS], [11434, 1234, 8080, 8000]
        )
        found = self.find()
        # Models that only embed text are not offered; nothing on the other port.
        self.assertEqual(
            found,
            [
                {
                    "server": "Ollama",
                    "base_url": self.base,
                    "models": ["llama3.2:3b", "qwen3:4b"],
                }
            ],
        )
        # The same without Qt, for scripts (the evaluation harness).
        local_models.remember([])
        self.assertEqual(local_models.look_now(self.servers, timeout=2), found)

    def test_quick_jobs_offer_the_models_found_and_the_one_you_chose(self):
        config = Config()
        with patch.object(agent_once, "installed_agents", lambda: ["claude"]):
            self.assertEqual(
                agent_once.quick_job_choices(config),
                [("", "Your sidebar agent (Claude Code)"), ("claude", "Claude Code")],
            )
            self.find()
            chosen = local_models.key(self.base, "qwen3:4b")
            choices = agent_once.quick_job_choices(config)
            self.assertIn((chosen, "On this computer: qwen3:4b (Ollama)"), choices)
            # The sidebar agent is still the default, never a local model.
            self.assertEqual(choices[0], ("", "Your sidebar agent (Claude Code)"))
            agent_once.choose_quick_jobs(config, chosen)
            self.assertEqual(config["watch_agent"], chosen)
            self.assertEqual(agent_once.helper_chosen(config), chosen)
            # Not running any more: still offered, and it says so.
            local_models.remember([])
            self.assertIn(
                (chosen, "On this computer: qwen3:4b (Ollama) — not running now"),
                agent_once.quick_job_choices(config),
            )
            with self.assertRaises(ValueError):
                agent_once.choose_quick_jobs(config, "local:own")
            with self.assertRaises(ValueError):  # Not one found, nor chosen before.
                agent_once.choose_quick_jobs(
                    config, local_models.key(self.base, "other:7b")
                )

    def test_your_own_endpoint_on_this_computer_or_your_network(self):
        self.assertEqual(
            local_models.clean_endpoint(" http://localhost:11434/v1/ "),
            "http://localhost:11434/v1",
        )
        self.assertEqual(local_models.where("http://192.168.1.20:8080/v1"), "network")
        self.assertEqual(
            local_models.label("http://192.168.1.20:8080/v1", "qwen3:8b"),
            "On your network: qwen3:8b (192.168.1.20)",
        )
        self.assertEqual(
            local_models.clean_endpoint("https://models.example/v1"),
            "https://models.example/v1",
        )
        for wrong in (
            "http://models.example/v1",  # Not encrypted, and not yours.
            "ftp://localhost/v1",
            "http://user:secret@localhost:11434/v1",
            "",
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                local_models.clean_endpoint(wrong)
        with self.assertRaises(ValueError):
            local_models.clean_name("two words")

    def test_its_answer_comes_from_this_computer_in_the_jobs_shape(self):
        config = Config(watch_agent=local_models.key(self.base, "qwen3:4b"))
        command = agent_once.agent_command(config)
        self.assertEqual(command["name"], "qwen3:4b on this computer")
        answers, reports = [], []
        once = agent_once.AgentOnce(command, "Which page?", schema=SCHEMA)
        once.answered.connect(answers.append)
        once.used.connect(reports.append)
        self.wait(lambda: answers)
        self.assertEqual(answers, ['{"pages": [2]}'])
        body = FakeLocalServer.requests[0]
        self.assertEqual(body["model"], "qwen3:4b")
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["messages"], [{"role": "user", "content": "Which page?"}])
        self.assertEqual(
            body["response_format"],
            {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": SCHEMA},
            },
        )
        # What it used, and where: nothing sent anywhere.
        self.assertEqual(
            agent_activity.once_words(reports[0]),
            "qwen3:4b used 128 tokens on this computer.",
        )

    def test_a_server_that_cant_shape_answers_is_asked_plainly(self):
        FakeLocalServer.refuse_shapes = True
        config = Config(watch_agent=local_models.key(self.base, "qwen3:4b"))
        answers = []
        once = agent_once.AgentOnce(
            agent_once.agent_command(config), "Which page?", schema=SCHEMA
        )
        once.answered.connect(answers.append)
        self.wait(lambda: answers)
        self.assertEqual(answers, ['{"pages": [2]}'])
        self.assertEqual(
            ["response_format" in body for body in FakeLocalServer.requests],
            [True, False],
        )

    def test_an_answer_that_doesnt_fit_goes_to_your_sidebar_agent(self):
        FakeLocalServer.answer = "<think>hmm</think>I think the second one."
        sidebar = [sys.executable, FAKE_AGENT, "claude", '{"pages": [3]}']
        config = Config(
            watch_agent=local_models.key(self.base, "qwen3:4b"),
            new_chat_agent="claude",
        )
        with (
            patch("shutil.which", return_value="/usr/bin/claude"),
            patch.object(agent_once, "agent_commands", lambda: {"claude": sidebar}),
        ):
            command = agent_once.agent_command(config)
        self.assertEqual(command["fallback"], sidebar)
        answers, notes, failures = [], [], []
        once = agent_once.AgentOnce(command, "Which page?", schema=SCHEMA)
        once.answered.connect(answers.append)
        once.fell_back.connect(notes.append)
        once.failed.connect(failures.append)
        with patch("browser.agents.providers.claude_code_provider.OTHER_BACKENDS", ()):
            self.wait(lambda: answers or failures)
        self.assertEqual(answers, ['{"pages": [3]}'])
        self.assertEqual(
            notes,
            [
                "qwen3:4b on this computer gave an answer Steed couldn't use, so "
                "your agent answers instead."
            ],
        )
        # Nothing may leave this computer: no one else is asked.
        config["quick_job_fallback"] = "off"
        with patch("shutil.which", return_value="/usr/bin/claude"):
            self.assertNotIn("fallback", agent_once.agent_command(config))

    def test_a_server_that_isnt_running_goes_to_your_sidebar_agent_or_says_so(self):
        gone = f"http://127.0.0.1:{closed_port()}/v1"
        entry = local_models.entry(local_models.key(gone, "qwen3:4b"))
        failures = []
        once = agent_once.AgentOnce(dict(entry), "Which page?", schema=SCHEMA)
        once.failed.connect(failures.append)
        self.wait(lambda: failures)
        self.assertEqual(
            failures,
            [
                "qwen3:4b on this computer did not answer. Check that its server "
                "is running, or choose another assistant in Settings → Agents → "
                "Quick jobs."
            ],
        )
        answers, notes = [], []
        sidebar = [sys.executable, FAKE_AGENT, "claude", '{"pages": [1]}']
        once = agent_once.AgentOnce(
            {**entry, "fallback": sidebar}, "Which page?", schema=SCHEMA
        )
        once.answered.connect(answers.append)
        once.fell_back.connect(notes.append)
        with patch("browser.agents.providers.claude_code_provider.OTHER_BACKENDS", ()):
            self.wait(lambda: answers)
        self.assertEqual(answers, ['{"pages": [1]}'])
        self.assertEqual(
            notes,
            [
                "qwen3:4b on this computer did not answer, so your agent answers instead."
            ],
        )


class QuickJobSettingsTests(unittest.TestCase):
    """Settings → Agents → Quick jobs: the models found here, your own
    endpoint, what happens when an answer doesn't fit, and, plainly, whether
    anything leaves this computer."""

    setUpClass = classmethod(settings.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(settings.HtmlSettingsTests.tearDownClass.__func__)
    setUp = settings.HtmlSettingsTests.setUp
    tearDown = settings.HtmlSettingsTests.tearDown
    wait_for = settings.HtmlSettingsTests.wait_for
    loaded = settings.HtmlSettingsTests.loaded
    value = settings.HtmlSettingsTests.value
    choose = settings.HtmlSettingsTests.choose

    def note(self, dialog):
        return self.value(dialog, "$('quick_local_note').textContent")

    def more(self, dialog):
        return self.value(dialog, "$('quick_local_more').textContent")

    def test_models_found_here_your_own_endpoint_and_what_leaves(self):
        server = serve()
        self.addCleanup(server.server_close)
        self.addCleanup(local_models.remember, [])
        base = f"http://127.0.0.1:{server.server_port}/v1"
        with (
            patch.object(local_models, "SERVERS", (("Ollama", server.server_port),)),
            patch.object(agent_once, "installed_agents", lambda: ["claude"]),
            patch("shutil.which", return_value="/usr/bin/claude"),
        ):
            window, dialog = self.loaded(section="agents")
            window.config.set("new_chat_agent", "claude")
            options = "[...$('quick_jobs').options].map(o => o.text).join('|')"
            self.wait_for(
                lambda: "On this computer: qwen3:4b" in self.value(dialog, options)
            )
            self.assertEqual(
                self.value(dialog, options),
                "Your sidebar agent (Claude Code)|Claude Code|On this computer: "
                "llama3.2:3b (Ollama)|On this computer: qwen3:4b (Ollama)|Your own "
                "endpoint…",
            )
            self.assertEqual(
                self.note(dialog),
                "2 models found on this computer; with one, nothing leaves it.",
            )
            self.assertIn("Found: Ollama (2 models).", self.more(dialog))
            self.assertTrue(self.value(dialog, "$('quick_fallback_row').hidden"))
            # One of them: answered here, and said so.
            chosen = local_models.key(base, "qwen3:4b")
            self.choose(dialog, "quick_jobs", chosen)
            self.wait_for(lambda: window.config.get("watch_agent") == chosen)
            self.wait_for(
                lambda: (
                    self.note(dialog)
                    == "Answered on this computer: nothing leaves it unless Claude "
                    "Code answers instead."
                )
            )
            self.assertFalse(self.value(dialog, "$('quick_fallback_row').hidden"))
            self.assertEqual(
                self.value(dialog, "[...$('quick_fallback').options].map(o => o.text)"),
                ["Claude Code answers instead", "Say so, and ask no one else"],
            )
            self.choose(dialog, "quick_fallback", "off")
            self.wait_for(lambda: window.config.get("quick_job_fallback") == "off")
            self.wait_for(
                lambda: (
                    self.note(dialog) == "Answered on this computer: nothing leaves it."
                )
            )
            self.assertNotIn("fallback", agent_once.agent_command(window.config))
            # Your own endpoint, on your network: its address and model.
            self.choose(dialog, "quick_jobs", "local:own")
            self.wait_for(lambda: not self.value(dialog, "$('quick_local_own').hidden"))
            self.assertEqual(window.config.get("watch_agent"), chosen)  # Not yet.
            fill = (
                "$('quick_local_address').value = {!r}; "
                "$('quick_local_model').value = {!r}; $('quick_local_use').click(); true"
            )
            self.value(dialog, fill.format("http://models.example/v1", "qwen3:8b"))
            self.wait_for(lambda: "Use https" in dialog.state["error"])
            self.assertEqual(window.config.get("watch_agent"), chosen)
            self.value(dialog, fill.format("http://192.168.1.20:8080/v1/", "qwen3:8b"))
            own = "local:qwen3:8b@http://192.168.1.20:8080/v1"
            self.wait_for(lambda: window.config.get("watch_agent") == own)
            self.wait_for(lambda: self.value(dialog, "$('quick_local_own').hidden"))
            self.assertEqual(self.value(dialog, "$('quick_jobs').value"), own)
            self.assertEqual(
                self.note(dialog), "It isn't answering now: start it, then Look again."
            )
            self.assertEqual(
                self.more(dialog),
                " Answered by your server at 192.168.1.20: nothing goes beyond your "
                "network.",
            )
            # Look again: what is running now.
            server.shutdown()
            server.server_close()
            self.value(dialog, "$('quick_local_look').click(); true")
            self.wait_for(lambda: not local_models.found())
            self.choose(dialog, "quick_jobs", "")
            self.wait_for(lambda: window.config.get("watch_agent") == "")
            self.wait_for(
                lambda: self.note(dialog) == "No model found on this computer."
            )
            self.assertIn("Steed never downloads one", self.more(dialog))


class AnswerShapeTests(unittest.TestCase):
    def test_answers_are_read_and_checked_against_the_jobs_shape(self):
        from browser.agents.providers.quick_jobs import fits, json_answer

        self.assertEqual(json_answer('Sure: {"pages": [1]} done'), {"pages": [1]})
        self.assertEqual(json_answer('```json\n{"pages": []}\n```'), {"pages": []})
        self.assertEqual(json_answer("<think>[9]</think> [2, 1]"), [2, 1])
        self.assertTrue(fits('{"pages": [2, 1]}', SCHEMA))
        self.assertTrue(fits("[2, 1]", SCHEMA))  # A bare list, as small models say it.
        for wrong in (
            '{"pages": ["2"]}',
            '{"page": [2]}',
            "the second",
            '{"pages": true}',
        ):
            with self.subTest(wrong=wrong):
                self.assertFalse(fits(wrong, SCHEMA))


if __name__ == "__main__":
    unittest.main()
