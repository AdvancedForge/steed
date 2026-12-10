"""Continuing saved Claude Code sessions, and chats with ACP agents."""

import json
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

import repo

import browser.agents.providers.claude_sessions as sessions
from agents.tasks import test_task_services as fixtures
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.agents.gateway.agent_gateway import AgentGateway
from browser.agents.providers.agent_providers import AgentProviders
from browser.agents.providers.claude_code_provider import ClaudeCodeProvider

FIXTURES = repo.FIXTURES
FIRST = "11111111-2222-3333-4444-555555555555"
SECOND = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def write_session(folder, session_id, cwd, records):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session_id}.jsonl"
    lines = [json.dumps({"type": "mode", "sessionId": session_id})]
    for kind, value in records:
        if kind == "user":
            lines.append(
                json.dumps(
                    {
                        "type": "user",
                        "cwd": cwd,
                        "sessionId": session_id,
                        "message": {"role": "user", "content": value},
                    }
                )
            )
        else:
            lines.append(json.dumps({"type": "ai-title", "aiTitle": value}))
    path.write_text("\n".join(lines) + "\n")
    return path


class Config:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class SessionListTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / "projects"
        self.work = Path(self.directory.name) / "work"
        self.work.mkdir()

    def test_titles_folders_order_and_what_is_left_out(self):
        old = write_session(
            self.root / "-work",
            FIRST,
            str(self.work),
            [("user", "/compact"), ("user", "Fix the parser please"), ("title", "")],
        )
        write_session(
            self.root / "-work",
            SECOND,
            str(self.work),
            [
                ("user", [{"type": "text", "text": "hello"}]),
                ("title", "Parser rewrite"),
            ],
        )
        # Steed's own private chats and odd files are not sessions to continue.
        write_session(
            self.root / "-tmp-steed-codex-x",
            SECOND.replace("a", "c"),
            "/tmp",
            [("user", "x")],
        )
        (self.root / "-work" / "notes.jsonl").write_text("{}\n")
        stamp = time.time() - 3600
        import os

        os.utime(old, (stamp, stamp))
        found = sessions.list_sessions(self.root)
        self.assertEqual([s["id"] for s in found], [SECOND, FIRST])
        self.assertEqual(found[0]["title"], "Parser rewrite")
        self.assertEqual(found[1]["title"], "Fix the parser please")  # Not /compact.
        self.assertEqual(found[1]["cwd"], str(self.work))
        self.assertEqual(sessions.find_session(FIRST, self.root)["id"], FIRST)
        self.assertIsNone(sessions.find_session("../../etc/passwd", self.root))
        self.assertIsNone(sessions.find_session(SECOND.replace("e", "f"), self.root))
        # A session whose folder is gone cannot be continued.
        write_session(
            self.root / "-gone",
            SECOND.replace("a", "b"),
            "/no/such/folder",
            [("user", "x")],
        )
        self.assertIsNone(sessions.find_session(SECOND.replace("a", "b"), self.root))

    def test_copies_are_told_apart_by_what_was_said_last(self):
        write_session(
            self.root / "-work",
            FIRST,
            str(self.work),
            [
                ("title", "Shared title"),
                ("user", "Start here"),
                ("user", [{"type": "tool_result", "content": "not typed"}]),
                ("user", "The last thing I asked"),
            ],
        )
        (found,) = sessions.list_sessions(self.root)
        self.assertEqual(found["title"], "Shared title")
        self.assertEqual(found["last"], "The last thing I asked")


class ChatTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskServiceTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskServiceTests.tearDownClass.__func__)
    wait_for = fixtures.TaskServiceTests.wait_for

    def setUp(self):
        fixtures.TaskServiceTests.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        self.config = Config()
        registry = SimpleNamespace(
            tasks=self.service,
            agent_gateway=self.gateway,
            set_agent_access=lambda *_, **__: None,
            config=self.config,
        )

        self.claude_mode = "resume"

        def claude(parent):
            return ClaudeCodeProvider(
                parent,
                command=[
                    sys.executable,
                    str(FIXTURES / "fake_claude_code.py"),
                    self.claude_mode,
                ],
            )

        self.manager = AgentProviders(registry, factories={"claude": claude})
        self.sidebar = AgentSidebar(self.service, providers=self.manager)
        self.requests = []
        self.manager.requested.connect(
            lambda task, request, payload: self.requests.append(
                (task, request, payload)
            )
        )

    def tearDown(self):
        self.sidebar.detach()
        self.sidebar.close()
        self.manager.close()
        self.gateway.close()
        self.manager.deleteLater()
        fixtures.TaskServiceTests.tearDown(self)

    def replies(self, task, count):
        def texts():
            return [
                m["text"]
                for m in self.service.messages.read(task)["messages"]
                if m["role"] == "agent" and m["state"] == "complete"
            ]

        self.wait_for(lambda: len(texts()) >= count)
        return texts()

    def ready(self, task, name):
        self.wait_for(
            lambda: (
                self.manager.status(task) == f"{name} ready"
                or task not in self.manager.chats
            )
        )

    def test_a_saved_claude_code_session_continues_in_its_folder(self):
        root = Path(self.directory.name) / "projects"
        work = Path(self.directory.name) / "project"
        work.mkdir()
        write_session(
            root / "-project", FIRST, str(work), [("user", "Hi"), ("title", "Old chat")]
        )
        with unittest.mock.patch.object(sessions, "projects_root", return_value=root):
            with self.assertRaises(ValueError):
                self.manager.new_chat(agent="claude", resume=SECOND)
            with self.assertRaises(ValueError):  # Only Claude Code resumes.
                self.manager.new_chat(agent="codex", resume=FIRST)
            task = self.manager.new_chat(agent="claude", resume=FIRST)
        self.ready(task, "Claude Code")
        self.assertEqual(
            self.service.store.get(task).objective, "Claude Code: Old chat"
        )
        self.service.send_message(task, "and now?")
        (reply,) = self.replies(task, 1)
        self.assertEqual(reply, f"Resumed {FIRST} in {work}: and now?")

    def test_a_model_the_agent_refuses_is_never_kept_with_the_chat(self):
        self.config.config_dir = Path(self.directory.name) / "settings"
        self.claude_mode = "keep"
        task = self.manager.new_chat(agent="claude", model="sonnet")
        self.ready(task, "Claude Code")
        self.service.send_message(task, "Remember the plan")
        self.replies(task, 1)
        self.assertEqual(self.manager.saved_session(task)["model"], "sonnet")
        # Taken: kept, so the chat carries on with it after Steed closes.
        self.manager.set_chat_model(task, "haiku")
        self.wait_for(lambda: self.manager.saved_session(task)["model"] == "haiku")
        # Refused (a name typed by hand): the last one taken stays.
        self.manager.set_chat_model(task, "not-a-model")
        self.wait_for(lambda: "kept its model" in self.manager.note(task))
        self.assertEqual(self.manager.saved_session(task)["model"], "haiku")
        self.assertEqual(self.manager.chat_model(task), "haiku")

    def test_a_kept_chat_continues_after_steed_closes_it(self):
        root = Path(self.directory.name) / "projects"
        self.config.config_dir = Path(self.directory.name) / "settings"
        self.claude_mode = "keep"
        with unittest.mock.patch.object(sessions, "projects_root", return_value=root):
            first = self.manager.new_chat(agent="claude")
            self.ready(first, "Claude Code")
            self.service.send_message(first, "Remember the plan")
            self.replies(first, 1)
            saved = self.manager.saved_session(first)
            folder = self.config.config_dir / "agent_chats" / first
            self.assertEqual(saved["cwd"], str(folder))
            self.assertTrue(folder.is_dir())
            # Claude Code writes the session file; the fake runtime does not.
            write_session(
                root / "-kept", saved["session_id"], str(folder), [("user", "Hi")]
            )
            # Kept chats continue from the sidebar, not the session picker.
            self.assertEqual(sessions.list_sessions(root), [])
            self.manager.close()
            self.assertEqual(self.service.store.get(first).status, "interrupted")
            self.sidebar.select_task(first)
            self.sidebar.refresh()
            self.assertTrue(self.sidebar.state["ended"])
            self.assertTrue(self.sidebar.state["can_continue"])
            self.assertEqual(self.sidebar.state["activity"]["title"], "Chat closed")
            self.assertIn("Continue this chat", self.sidebar.state["activity"]["hint"])

            self.claude_mode = "continue"
            self.sidebar.continue_chat()
            second = self.sidebar.state["task_id"]
            self.assertNotEqual(second, first)
            self.ready(second, "Claude Code")
            self.assertEqual(self.service.store.continuations(), {first: second})
            # The same saved conversation, carried on rather than copied.
            self.service.send_message(second, "Where were we?")
            (reply,) = self.replies(second, 1)
            self.assertEqual(
                reply, f"Resumed {saved['session_id']} in {folder}: Where were we?"
            )
            self.sidebar.refresh()
            earlier = [m["text"] for m in self.sidebar.state["earlier"]]
            self.assertEqual(earlier[0], "Remember the plan")
            # The list shows the chat once: as the one that carries it on.
            ids = [chat["id"] for chat in self.sidebar.state["tasks"]]
            self.assertIn(second, ids)
            self.assertNotIn(first, ids)
            self.assertEqual(
                self.sidebar.state["tasks"][0]["title"], "Remember the plan"
            )
            # A chat continues once; the copy that carries it on is the live one.
            self.assertIsNone(self.manager.continuable(first))
            with self.assertRaises(ValueError):
                self.manager.new_chat(continues=first)

    def test_chats_are_not_kept_when_the_setting_is_off(self):
        self.config.config_dir = Path(self.directory.name) / "settings"
        self.config.set("keep_agent_chats", False)
        self.claude_mode = "normal"
        task = self.manager.new_chat(agent="claude")
        self.ready(task, "Claude Code")
        self.service.send_message(task, "Gone when closed")
        self.replies(task, 1)
        self.assertIsNone(self.manager.saved_session(task))
        self.assertFalse((self.config.config_dir / "agent_chats").exists())
        self.manager.close()
        self.assertIsNone(self.manager.continuable(task))
        self.sidebar.select_task(task)
        self.sidebar.refresh()
        self.assertFalse(self.sidebar.state["can_continue"])
        self.assertIn("Start a new chat", self.sidebar.state["activity"]["hint"])

    def acp_chat(self, mode="normal"):
        self.config.set(
            "acp_agents",
            [
                {
                    "name": "Fake ACP",
                    "command": [
                        sys.executable,
                        str(FIXTURES / "fake_acp_agent.py"),
                        mode,
                    ],
                },
                {"name": "Broken", "command": "not a list"},
            ],
        )
        self.assertIn(("acp:Fake ACP", "Fake ACP"), self.manager.agent_choices())
        self.assertNotIn("acp:Broken", dict(self.manager.agent_choices()))
        self.sidebar.set_agent("acp:Fake ACP")
        self.assertEqual(self.sidebar._new_agent, "acp:Fake ACP")
        task = self.manager.new_chat(agent="acp:Fake ACP")
        self.ready(task, "Fake ACP")
        return task

    def test_acp_agents_chat_ask_permission_and_are_refused_files(self):
        task = self.acp_chat()
        self.assertEqual(
            self.service.store.get(task).objective, "Fake ACP conversation"
        )
        self.service.send_message(task, "Hello")
        self.assertEqual(
            self.replies(task, 2),
            ["Synthetic reply: Hello (with Steed's note)", "Done."],
        )
        self.service.send_message(task, "Again")  # The note goes with the first only.
        self.assertEqual(self.replies(task, 4)[2], "Synthetic reply: Again")
        self.service.send_message(task, "ask")
        self.wait_for(lambda: self.requests)
        _, request_id, payload = self.requests[-1]
        self.assertEqual(payload["agent"], "Fake ACP")
        self.assertEqual(payload["params"]["permissions"]["tool"], "Run tests")
        self.assertEqual(
            payload["params"]["availableDecisions"],
            ["accept", "acceptForSession", "decline"],
        )
        self.manager.respond(task, request_id, {"decision": "acceptForSession"})
        self.assertEqual(self.replies(task, 5)[4], "Permission: always")
        self.service.send_message(task, "files")
        self.assertEqual(self.replies(task, 6)[5], "fs refused: -32601")
        self.assertIn(task, self.manager.chats)  # Still going.
        # Its Steed tools failing before Steed answered gets a note.
        self.service.send_message(task, "tools")
        self.replies(task, 8)
        self.assertTrue(
            self.manager.note(task).startswith(
                "Fake ACP couldn't reach Steed's browser tools (MCP server steed: "
                "connection closed)."
            ),
            self.manager.note(task),
        )

    def test_an_acp_agents_notes_between_steps_are_a_quiet_line(self):
        # Round 18: only Claude Code's notes were told apart. An ACP agent's
        # text that another tool call follows is a note on its way.
        task = self.acp_chat()
        self.service.send_message(task, "Hello")
        self.replies(task, 2)
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.sidebar.select_task(task)
        self.sidebar.refresh()
        shown = [
            (m["role"], m["text"])
            for m in self.sidebar.state["messages"]
            if m["role"] != "user"
        ]
        self.assertEqual(
            shown,
            [
                ("progress", "Synthetic reply: Hello (with Steed's note)"),
                ("agent", "Done."),
            ],
        )

    def test_acp_models_are_listed_and_the_chosen_one_is_used(self):
        from browser.agents.providers import agent_models

        task = self.acp_chat("models")
        # Reported for the next chat's choice (its default once, as the
        # default).
        self.assertEqual(
            agent_models.options(self.config, "acp:Fake ACP", "Fake ACP"),
            [("", "Fast (default)"), ("deep-2", "Deep")],
        )
        self.service.send_message(task, "which model")
        self.assertEqual(
            self.replies(task, 2)[0],
            "Synthetic reply: model fast-1 (with Steed's note)",
        )
        self.service.cancel_task(task)
        self.wait_for(lambda: task not in self.manager.chats)
        second = self.manager.new_chat(agent="acp:Fake ACP", model="deep-2")
        self.ready(second, "Fake ACP")
        self.service.send_message(second, "which model")
        self.assertEqual(
            self.replies(second, 2)[0],
            "Synthetic reply: model deep-2 (with Steed's note)",
        )

    def test_an_acp_chats_model_can_change_mid_chat(self):
        task = self.acp_chat("models")
        self.manager.set_chat_model(task, "deep-2")
        self.service.send_message(task, "which model")
        self.assertEqual(
            self.replies(task, 2)[0],
            "Synthetic reply: model deep-2 (with Steed's note)",
        )
        # Back to its own default, as it reported it.
        self.manager.set_chat_model(task, "")
        self.assertEqual(self.manager.chat_model(task), "fast-1")
        with self.assertRaises(ValueError):
            self.manager.set_chat_model(task, "not-offered")

    def test_a_refused_model_leaves_the_chat_going(self):
        self.acp_chat("models")  # Learns the list.
        for task in list(self.manager.chats):
            self.service.cancel_task(task)
            self.wait_for(lambda task=task: task not in self.manager.chats)
        self.config.set(
            "acp_agents",
            [
                {
                    "name": "Fake ACP",
                    "command": [
                        sys.executable,
                        str(FIXTURES / "fake_acp_agent.py"),
                        "models-refuse",
                    ],
                }
            ],
        )
        task = self.manager.new_chat(agent="acp:Fake ACP", model="deep-2")
        self.ready(task, "Fake ACP")
        self.service.send_message(task, "which model")
        self.assertEqual(
            self.replies(task, 2)[0],
            "Synthetic reply: model fast-1 (with Steed's note)",
        )

    def test_a_model_change_never_answered_leaves_the_chat_going(self):
        self.acp_chat("models")  # Learns the list.
        for task in list(self.manager.chats):
            self.service.cancel_task(task)
            self.wait_for(lambda task=task: task not in self.manager.chats)
        self.config.set(
            "acp_agents",
            [
                {
                    "name": "Fake ACP",
                    "command": [
                        sys.executable,
                        str(FIXTURES / "fake_acp_agent.py"),
                        "models-hang",
                    ],
                }
            ],
        )
        task = self.manager.new_chat(agent="acp:Fake ACP", model="deep-2")
        driver = self.manager.chats[task]["driver"]
        self.wait_for(lambda: driver.session_id and driver.pending)
        (asked,) = driver.pending
        callback, _, on_error = driver.pending[asked]
        driver.pending[asked] = (callback, time.monotonic() - 1, on_error)
        driver._timeouts()  # Its time is up.
        self.ready(task, "Fake ACP")
        self.assertIn(task, self.manager.chats)
        # A late answer changes nothing.
        driver._handle({"jsonrpc": "2.0", "id": asked, "result": {}})
        self.service.send_message(task, "which model")
        self.assertEqual(
            self.replies(task, 2)[0],
            "Synthetic reply: model fast-1 (with Steed's note)",
        )

    def test_acp_sign_in_and_version_problems_end_the_chat_clearly(self):
        failures = []
        self.manager.registry.tasks.changed.connect(lambda *_: None)
        for mode, expected in (
            ("auth", "Fake ACP isn't signed in. To sign in, open a terminal, run "),
            ("version", "ACP version 2"),
        ):
            task = self.acp_chat(mode)
            self.wait_for(lambda task=task: task not in self.manager.chats)
            status = self.manager.status(task) or ""
            failures.append((expected, status))
            if mode == "auth":
                self.assertEqual(self.manager.signin_needed(task), "acp:Fake ACP")
                self.sidebar.select_task(task)
                self.sidebar.refresh()
                self.assertEqual(
                    self.sidebar.state["activity"]["title"], "Fake ACP isn't signed in"
                )
        for expected, status in failures:
            self.assertIn(expected, status)

    def test_an_error_that_only_mentions_authentication_is_not_a_sign_in(self):
        from browser.agents.providers.agent_provider import signin_problem

        task = self.acp_chat("prompt-error")
        self.service.send_message(task, "Hello")
        self.wait_for(lambda: task not in self.manager.chats)
        self.assertEqual(
            self.manager.status(task),
            "Fake ACP returned an error: MCP server linear needs authentication; "
            "it answered 401.",
        )
        self.assertIsNone(self.manager.signin_needed(task))
        self.assertEqual(self.manager.signed_out, {})
        # What agents do say when they aren't signed in.
        for said in (
            "Not logged in · Please run /login",
            "Invalid API key · Please run /login",
            'Failed to authenticate. API Error: 401 {"type":"error","error":'
            '{"type":"authentication_error","message":"invalid x-api-key"}}',
            "unexpected status 401 Unauthorized",
            "OAuth token has expired. Please obtain a new token.",
        ):
            self.assertTrue(signin_problem(said), said)
        for said in (
            "MCP server github: authentication with its token failed",
            "Read 401 lines of src/authentication.py",
        ):
            self.assertFalse(signin_problem(said), said)


if __name__ == "__main__":
    unittest.main()
