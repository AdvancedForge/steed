"""Claude Code chats over the real child/Qt/gateway path with a synthetic runtime."""

import json
import sys
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import repo

from agents.tasks import test_task_services as fixtures
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.agents.gateway.agent_gateway import AgentGateway
from browser.agents.providers.agent_providers import AgentProviders
from browser.agents.providers.claude_code_provider import ClaudeCodeProvider
from browser.agents.tasks.task_store import ACTIVE_STATUSES


class ClaudeCodeProviderTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskServiceTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskServiceTests.tearDownClass.__func__)
    wait_for = fixtures.TaskServiceTests.wait_for

    def setUp(self):
        fixtures.TaskServiceTests.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        registry = SimpleNamespace(
            tasks=self.service,
            agent_gateway=self.gateway,
            set_agent_access=lambda *_, **__: None,
        )
        self.mode = "normal"
        self.drivers = []

        def factory(parent):
            driver = ClaudeCodeProvider(
                parent,
                command=[
                    sys.executable,
                    str(repo.FIXTURES / "fake_claude_code.py"),
                    self.mode,
                ],
            )
            self.drivers.append(driver)
            return driver

        self.manager = AgentProviders(registry, factories={"claude": factory})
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

    def chat(self, mode="normal", model=None):
        self.mode = mode
        task = self.manager.new_chat(model=model, agent="claude")
        self.sidebar.select_task(task)
        self.wait_for(
            lambda: (
                self.manager.status(task) == "Claude Code ready"
                or task not in self.manager.chats
            )
        )
        return task

    def agent_texts(self, task, count=1):
        def texts():
            return [
                m["text"]
                for m in self.service.messages.read(task)["messages"]
                if m["role"] == "agent" and m["state"] == "complete"
            ]

        self.wait_for(lambda: len(texts()) >= count)
        return texts()

    def test_turning_off_the_agents_own_web_search_reaches_claude_code(self):
        from PyQt6.QtCore import QProcess

        def launched(own_web_search):
            driver = ClaudeCodeProvider(command=["claude"])
            driver.own_web_search = own_web_search
            folder = Path(self.directory.name)
            with patch.object(QProcess, "start"):
                driver.start(folder / "discovery.json", folder / "binding.json")
            driver.deadline.stop()
            arguments = driver.process.arguments()
            driver.stopped = True
            driver.deleteLater()
            return arguments

        on = launched(True)
        disallowed = on[
            on.index("--disallowedTools") + 1 : on.index("--append-system-prompt")
        ]
        self.assertNotIn("WebSearch", disallowed)
        self.assertNotIn("WebFetch", disallowed)
        off = launched(False)
        disallowed = off[
            off.index("--disallowedTools") + 1 : off.index("--append-system-prompt")
        ]
        self.assertIn("WebSearch", disallowed)
        self.assertIn("WebFetch", disallowed)
        prompt = off[off.index("--append-system-prompt") + 1]
        self.assertIn("own web search is turned off", prompt)

    def test_chats_bring_the_claude_code_tools_a_browser_chat_needs(self):
        from PyQt6.QtCore import QProcess

        from browser.agents.providers.claude_code_provider import (
            chosen_tools,
            tool_arguments,
        )

        environments = []

        def launched(tool_set, own_web_search=True):
            driver = ClaudeCodeProvider(command=["claude"])
            driver.tool_set, driver.own_web_search = tool_set, own_web_search
            folder = Path(self.directory.name)
            with patch.object(QProcess, "start"):
                driver.start(folder / "discovery.json", folder / "binding.json")
            driver.deadline.stop()
            arguments = driver.process.arguments()
            environments.append(driver.process.processEnvironment())
            driver.stopped = True
            driver.deleteLater()
            return arguments

        # By default: its tools for files and the web, and its tool search
        # (without which every Steed tool's description goes in each
        # request); not its skills, subagents, workflows or wake-ups, which
        # every request of a page question carried, nor its shell (round 9:
        # a browser chat asked the person to allow jq and python command
        # lines).
        lean = launched("browsing")
        tools = lean[lean.index("--tools") + 1].split(",")
        for name in ("Read", "Grep", "Edit", "Write", "WebSearch", "ToolSearch"):
            self.assertIn(name, tools)
        for name in (
            "Bash",
            "Agent",
            "Skill",
            "Workflow",
            "ScheduleWakeup",
            "CronCreate",
        ):
            self.assertNotIn(name, tools)
        self.assertIn("--disable-slash-commands", lean)
        # Nor your other MCP servers (4,786 tokens a request, measured on a
        # computer with Claude's apps connected) or its auto memory, which a
        # chat in a folder of its own never recalls.
        self.assertIn("--strict-mcp-config", lean)
        self.assertEqual(environments[-1].value("CLAUDE_CODE_DISABLE_AUTO_MEMORY"), "1")
        # Its own web search turned off: not brought either.
        off = launched("browsing", own_web_search=False)
        self.assertNotIn("WebSearch", off[off.index("--tools") + 1].split(","))
        # All of Claude Code's, as before.
        everything = launched("all")
        self.assertNotIn("--tools", everything)
        self.assertNotIn("--disable-slash-commands", everything)
        # With your MCP servers and its memory.
        self.assertNotIn("--strict-mcp-config", everything)
        self.assertFalse(
            environments[-1].contains("CLAUDE_CODE_DISABLE_AUTO_MEMORY")
            and environments[-1].value("CLAUDE_CODE_DISABLE_AUTO_MEMORY") == "1"
        )
        self.assertNotIn("--strict-mcp-config", launched(["Read", "Bash"]))
        # Your own list: tool search added, skills kept when Skill is in it.
        self.assertEqual(
            tool_arguments(["Bash", "Skill"]), ["--tools", "Bash,Skill,ToolSearch"]
        )
        # The choice, as saved (anything else is the default).
        for saved, chosen in (
            (None, "browsing"),
            ("all", "all"),
            ("bogus", "browsing"),
            (["Read", "bad name!", "Agent"], ["Read", "Agent"]),
            ([], "browsing"),
        ):
            config = SimpleNamespace(
                get=lambda key, default=None, v=saved: v or default
            )
            self.assertEqual(chosen_tools(config), chosen)
        # New chats get it from your settings.
        values = {"keep_agent_chats": False, "claude_code_tools": ["Read", "Grep"]}
        self.manager.registry.config = SimpleNamespace(
            config_dir=Path(self.directory.name) / "settings",
            get=lambda key, default=None: values.get(key, default),
        )
        self.chat()
        self.assertEqual(self.drivers[-1].tool_set, ["Read", "Grep"])

    def test_chats_think_and_answer_as_you_chose(self):
        # Round 13: less effort and short replies use fewer tokens, and may
        # answer less well: each agent's own setting unless you choose.
        from PyQt6.QtCore import QProcess

        from browser.agents.providers.agent_provider import SHORT_REPLIES

        def launched(effort, short):
            driver = ClaudeCodeProvider(command=["claude"])
            driver.effort, driver.short_replies = effort, short
            folder = Path(self.directory.name)
            with patch.object(QProcess, "start"):
                driver.start(folder / "discovery.json", folder / "binding.json")
            driver.deadline.stop()
            arguments = driver.process.arguments()
            driver.stopped = True
            driver.deleteLater()
            return arguments

        plain = launched("", False)
        self.assertNotIn("--effort", plain)
        self.assertNotIn(
            SHORT_REPLIES, plain[plain.index("--append-system-prompt") + 1]
        )
        chosen = launched("low", True)
        self.assertEqual(chosen[chosen.index("--effort") + 1], "low")
        self.assertIn(SHORT_REPLIES, chosen[chosen.index("--append-system-prompt") + 1])
        # New chats get it from your settings.
        values = {
            "keep_agent_chats": False,
            "chat_effort": "low",
            "chat_replies": "short",
        }
        self.manager.registry.config = SimpleNamespace(
            config_dir=Path(self.directory.name) / "settings",
            get=lambda key, default=None: values.get(key, default),
        )
        self.chat()
        self.assertEqual(
            (self.drivers[-1].effort, self.drivers[-1].short_replies), ("low", True)
        )

    def test_its_own_web_search_follows_the_mode(self):
        from browser.agents.access import access_levels

        values = {"keep_agent_chats": False}
        self.manager.registry.config = SimpleNamespace(
            config_dir=Path(self.directory.name) / "settings",
            get=lambda key, default=None: values.get(key, default),
        )
        # Read public sites (the default mode): no popup, and the lookup is
        # noted for Agent Activity.
        task = self.chat("websearch")
        self.service.send_message(task, "Look it up")
        self.assertEqual(self.agent_texts(task), ["Permission allow (once)"])
        self.assertEqual(self.requests, [])
        (event,) = self.service.store.recent_events(task, kinds=("agent.web_lookup",))
        self.assertEqual(
            event.payload,
            {
                "agent": "Claude Code",
                "tool": "search",
                "query": "synthetic headphones review",
            },
        )
        # A page on this computer still asks.
        local = self.chat("webfetch-local")
        self.service.send_message(local, "Read it")
        self.wait_for(lambda: self.requests)
        # Always ask brings the popup back.
        values[access_levels.MODE_KEY] = "ask"
        self.requests.clear()
        for done in (task, local):
            self.manager._stop(done)
        asked = self.chat("websearch")
        self.service.send_message(asked, "Look it up")
        self.wait_for(lambda: self.requests)
        self.assertEqual(self.requests[0][0], asked)

    def test_deny_everything_from_this_chat_refuses_its_own_lookups_too(self):
        # After a popup's Deny everything from this chat, the agent's own web
        # search still showed a popup.
        task = self.chat("websearch")
        self.service.deny_chat(task)
        self.service.send_message(task, "Look it up")
        self.assertEqual(self.agent_texts(task), ["Permission deny (once)"])
        self.assertEqual(self.requests, [])  # No popup.
        refused = self.service.store.recent_events(
            task, kinds=("agent.request_refused",)
        )
        self.assertEqual(refused[-1].payload["reason"], "denied_for_chat")
        self.assertEqual(
            self.service.store.recent_events(task, kinds=("agent.web_lookup",)), []
        )
        # A page on this computer, which would ask, is refused the same way.
        local = self.chat("webfetch-local")
        self.service.deny_chat(local)
        self.service.send_message(local, "Read it")
        self.assertEqual(self.agent_texts(local), ["Permission deny (once)"])
        self.assertEqual(self.requests, [])
        # A new chat is asked as usual (its search goes without a popup).
        for done in (task, local):
            self.manager._stop(done)
        fresh = self.chat("websearch")
        self.service.send_message(fresh, "Look it up")
        self.assertEqual(self.agent_texts(fresh), ["Permission allow (once)"])

    def test_turns_stream_once_and_report_the_runtime_model(self):
        task = self.chat()
        self.assertEqual(self.manager.status(task), "Claude Code ready")
        self.assertEqual(
            self.service.store.get(task).objective, "Claude Code conversation"
        )
        self.service.send_message(task, "First")
        self.service.send_message(task, "Second")
        self.assertEqual(
            self.agent_texts(task, 2),
            ["Synthetic reply: First", "Synthetic reply: Second"],
        )
        model = self.manager.model_info(task)
        self.assertEqual(
            (model["model"], model["provider"], model["agent"]),
            ("claude-default", "Anthropic", "Claude Code"),
        )
        activity = self.sidebar._activity(True)
        self.assertEqual(activity["title"], "Claude Code is ready")
        self.assertEqual(activity["model"], "Model: claude-default · Anthropic")
        self.assertRegex(activity["hint"], r"^Last agent update [0-9:]+\.$")

    def test_each_turn_records_the_tokens_and_cost_claude_code_reported(self):
        task = self.chat()
        self.service.send_message(task, "Count me")
        self.agent_texts(task)
        self.wait_for(
            lambda: self.service.store.recent_events(task, kinds=("agent.usage",))
        )
        (event,) = self.service.store.recent_events(task, kinds=("agent.usage",))
        self.assertEqual(
            event.payload,
            {
                "input_tokens": 115,
                "output_tokens": 20,
                "cached_tokens": 100,
                "cost_usd": 0.0123,
                "agent": "Claude Code",
                "model": "claude-default",
            },
        )

    def test_claude_code_says_whose_account_its_use_comes_out_of(self):
        # Round 10 (everyday): "This chat: about $0.35 · 77k tokens" with
        # nothing on who pays. Claude Code's init says where its credential
        # came from: none (signed in with claude.ai, a Claude plan), or an
        # API key. Only the kind is kept, never the key or the account.
        from browser.agents.providers.claude_code_provider import claude_billing

        for init, environment, billing in (
            ({"apiKeySource": "none"}, (), "claude_plan"),
            ({"apiKeySource": "none", "apiProvider": "firstParty"}, (), "claude_plan"),
            ({"apiKeySource": "ANTHROPIC_API_KEY"}, (), "anthropic_api"),
            ({"apiKeySource": "apiKeyHelper"}, (), "anthropic_api"),
            ({"apiKeySource": "/login managed key"}, (), "anthropic_api"),
            # Another backend or a bearer token: its own bill, not said.
            ({"apiKeySource": "none", "apiProvider": "bedrock"}, (), None),
            ({"apiKeySource": "none"}, ("CLAUDE_CODE_USE_VERTEX",), None),
            ({"apiKeySource": "none"}, ("ANTHROPIC_AUTH_TOKEN",), None),
            ({}, (), None),  # An older Claude Code that doesn't say.
        ):
            with self.subTest(init=init, environment=environment):
                self.assertEqual(claude_billing(init, environment), billing)
        with patch("browser.agents.providers.claude_code_provider.OTHER_BACKENDS", ()):
            task = self.chat(mode="plan")
            self.service.send_message(task, "Count me")
            self.agent_texts(task)
            self.wait_for(
                lambda: self.service.store.recent_events(task, kinds=("agent.usage",))
            )
        (event,) = self.service.store.recent_events(task, kinds=("agent.usage",))
        self.assertEqual(event.payload["billing"], "claude_plan")
        # Round 13: its account names the plan ("Claude Max"), which the
        # chat says; never who the account is.
        self.assertEqual(event.payload["plan"], "Max")
        for private in ("someone@example.com", "Synthetic Org"):
            self.assertNotIn(private, json.dumps(event.payload))
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["billed"], "your Claude Max plan")
        self.assertTrue(self.sidebar.state["usage_parts"]["plan"])
        self.assertTrue(self.sidebar.state["usage_parts"]["billed"])

    def test_passing_the_daily_cost_limit_alerts_once(self):
        alerts = []
        self.manager.cost_alert.connect(lambda spent, limit: alerts.append(limit))
        config = {"agent_cost_alert": 0.01}
        with patch.object(self.manager.registry, "config", config, create=True):
            task = self.chat()
            for text in ("One", "Two"):
                self.service.send_message(task, text)
            self.agent_texts(task, 2)
            self.wait_for(
                lambda: (
                    len(self.service.store.recent_events(task, kinds=("agent.usage",)))
                    == 2
                )
            )
        self.assertEqual(alerts, [0.01])  # Past the limit twice; told once.

    def test_the_chat_says_whose_account_and_its_total_grows_as_it_replies(self):
        task = self.chat()
        self.service.send_message(task, "Count me")
        self.agent_texts(task)
        self.wait_for(
            lambda: self.service.store.recent_events(task, kinds=("agent.usage",))
        )
        self.sidebar.refresh()
        before = self.sidebar.state["usage"]
        self.assertIn("$0.01", before)
        # An agent that doesn't say what its use comes out of: nothing is
        # guessed (the line says "plan not reported").
        self.assertEqual(self.sidebar.state["billed"], "")
        # A reply under way: each model call's tokens count in as they come
        # (one call can come as several messages), its cost when it ends.
        driver = self.drivers[-1]
        call = {"input_tokens": 4000, "cache_read_input_tokens": 1000}
        # Usage reported with no reply under way is not counted as one.
        driver._progress({"id": "msg_z", "usage": {**call, "output_tokens": 1}})
        self.assertIsNone(self.manager.so_far(task))
        driver.turn_calls.clear()
        self.manager.chats[task]["current"] = {"message_id": "under-way"}
        for message in (
            {"id": "msg_a", "usage": {**call, "output_tokens": 10}},
            {"id": "msg_a", "usage": {**call, "output_tokens": 200}},
            {"id": "msg_b", "usage": {**call, "output_tokens": 300}},
        ):
            driver._progress(message)
        self.assertEqual(
            self.manager.so_far(task),
            {"input_tokens": 10000, "output_tokens": 500, "cached_tokens": 2000},
        )
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["usage"], "11k tokens, $0.01")
        self.assertNotEqual(self.sidebar.state["usage"], before)
        self.manager.chats[task]["current"] = None
        # The turn's own report replaces what it said along the way.
        self.service.send_message(task, "Again")
        self.agent_texts(task, 2)
        self.wait_for(lambda: self.manager.so_far(task) is None)

    def test_a_chat_past_the_amount_you_chose_waits_for_you(self):
        held = []
        self.manager.cost_held.connect(lambda task, spent, limit: held.append(limit))
        config = {"agent_chat_cost_ask": 0.01}
        with patch.object(self.manager.registry, "config", config, create=True):
            task = self.chat()
            self.service.send_message(task, "One")  # Reported $0.0123.
            self.agent_texts(task)
            self.wait_for(lambda: self.manager.cost_hold(task))
            self.assertEqual(held, [0.01])
            self.sidebar.refresh()
            self.assertEqual(
                self.sidebar.state["cost_held"], {"spent": "$0.01", "limit": "$0.01"}
            )
            # What you send meanwhile waits, and says so.
            self.service.send_message(task, "Two")
            for _ in range(50):
                self.app.processEvents()
            self.assertEqual(len(self.agent_texts(task)), 1)
            (_, waiting) = self.service.messages.read(task)["messages"][-2:]
            self.assertEqual(
                self.manager.delivery(task, waiting["message_id"]),
                "Waits for you to keep going",
            )
            # Keep going: it carries on, until it has used as much again.
            self.sidebar.keep_going()
            self.assertIsNone(self.manager.cost_hold(task))
            self.agent_texts(task, 2)
            self.wait_for(lambda: self.manager.cost_hold(task))
        self.assertEqual(held, [0.01, 0.01])

    def test_the_chats_model_is_by_the_message_box_and_can_change(self):
        task = self.chat(model="sonnet")
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["chat_model"], "sonnet")
        self.assertIn(["haiku", "Haiku"], self.sidebar.state["chat_models"])
        self.sidebar._on_command(
            {"action": "chat_model", "context": self.sidebar._context, "value": "haiku"}
        )
        self.wait_for(
            lambda: (self.manager.model_info(task) or {}).get("model") == "claude-haiku"
        )
        self.assertEqual(self.sidebar.state["chat_model"], "haiku")
        self.service.send_message(task, "Still there?")
        self.assertEqual(self.agent_texts(task), ["Synthetic reply: Still there?"])
        self.assertEqual(self.manager.model_info(task)["model"], "claude-haiku")
        # A model Claude Code doesn't know: the chat goes on with the one it
        # had, and says so.
        self.manager.set_chat_model(task, "not-a-model")
        self.wait_for(lambda: "kept its model" in self.manager.note(task))
        self.assertEqual(self.manager.chat_model(task), "haiku")
        self.assertIn(task, self.manager.chats)

    def test_selected_model_and_unstreamed_replies(self):
        task = self.chat("no-partial", model="haiku")
        self.service.send_message(task, "Plain")
        self.assertEqual(self.agent_texts(task), ["Synthetic reply: Plain"])
        self.assertEqual(self.manager.model_info(task)["model"], "claude-haiku")

    def test_notes_on_the_way_to_an_answer_are_a_quiet_line_not_a_reply(self):
        # Round 9: "Need a snapshot with the link target. Load page.inspect /
        # page.target." showed as a reply between the agent's tool calls.
        for mode in ("notes", "notes-plain"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.service.send_message(task, "Find the gait")
                self.agent_texts(task, 2)
                self.wait_for(
                    lambda task=task: self.manager.chats[task]["current"] is None
                )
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
                        ("progress", "Need a snapshot. Load page.inspect."),
                        ("agent", "Synthetic reply: Find the gait"),
                    ],
                )
        # The guide says to write only for the person.
        import agent_mcp
        from browser.agents.providers.claude_code_provider import INSTRUCTIONS

        self.assertIn("write only for them", agent_mcp.CHAT_INSTRUCTIONS)
        self.assertIn("no notes to yourself", INSTRUCTIONS)

    def test_a_recorded_claude_code_turn_paused_mid_reply(self):
        # Pause All Agents against Claude Code's own stream (a recorded turn:
        # stream events without Steed's api_message_id, the interruption
        # noted as a user message, an error_during_execution result).
        task = self.chat("recorded")
        self.service.send_message(task, "Write a long essay")
        self.wait_for(
            lambda: any(
                "long essay" in m["text"]
                for m in self.service.messages.read(task)["messages"]
                if m["role"] == "agent"
            )
        )
        self.service.set_agents_paused(True)
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.assertIn(task, self.manager.chats)
        self.assertIn("You paused agents", self.manager.note(task))
        said = [
            m["text"]
            for m in self.service.messages.read(task)["messages"]
            if m["role"] == "agent"
        ]
        self.assertEqual(said, ["Here is the start of a long essay about"])
        self.assertNotIn("Request interrupted", str(said))
        self.assertEqual(self.manager.model_info(task)["model"], "claude-sonnet-4-5")
        self.service.set_agents_paused(False)
        self.service.send_message(task, "And another thing")
        self.assertEqual(
            self.agent_texts(task, 2)[-1], "Synthetic reply: And another thing"
        )

    def test_subagent_output_is_not_this_chats_reply(self):
        task = self.chat("subagent")
        self.service.send_message(task, "Delegate")
        texts = self.agent_texts(task)
        self.assertEqual(texts, ["Synthetic reply: Delegate"])
        self.assertNotIn("CHILD", str(self.service.messages.read(task)))

    def test_native_permission_once_session_and_deny(self):
        for decision, expected in (
            ({"decision": "accept"}, "Permission allow (once)"),
            ({"decision": "acceptForSession"}, "Permission allow (session)"),
            # Claude Code's own session rule for every command in this chat.
            ({"decision": "acceptAllCommands"}, "Permission allow (all commands)"),
            ({"decision": "decline"}, "Permission deny (once)"),
        ):
            with self.subTest(decision=decision):
                task = self.chat("permission")
                self.service.send_message(task, "Run it")
                self.wait_for(
                    lambda task=task: any(r[0] == task for r in self.requests)
                )
                _, request_id, payload = next(r for r in self.requests if r[0] == task)
                self.assertEqual(payload["agent"], "Claude Code")
                self.assertEqual(
                    payload["method"], "item/commandExecution/requestApproval"
                )
                self.assertEqual(payload["params"]["command"], "echo synthetic")
                self.assertIn(
                    "acceptForSession", payload["params"]["availableDecisions"]
                )
                self.assertIn(
                    "acceptAllCommands", payload["params"]["availableDecisions"]
                )
                self.assertEqual(self.manager.activity(task)["state"], "waiting")
                self.manager.respond(task, request_id, decision)
                self.assertEqual(self.agent_texts(task), [expected])
                self.manager._stop(task)

    def test_ask_user_question_returns_answers_by_question(self):
        task = self.chat("question")
        self.service.send_message(task, "Ask me")
        self.wait_for(lambda: bool(self.requests))
        _, request_id, payload = self.requests[0]
        self.assertEqual(payload["method"], "tool/requestUserInput")
        question = payload["params"]["questions"][0]
        self.assertEqual(question["question"], "Which colour?")
        self.assertEqual([o["label"] for o in question["options"]], ["Blue", "Red"])
        self.manager.respond(
            task, request_id, {"answers": {"0": {"answers": ["Blue"]}}}
        )
        self.assertEqual(self.agent_texts(task), ['Answer: {"Which colour?": "Blue"}'])

    def test_unsupported_host_requests_are_refused_without_stopping(self):
        task = self.chat("hook")
        self.service.send_message(task, "Hooked")
        self.assertEqual(self.agent_texts(task), ["Synthetic reply: Hooked"])
        self.assertIn(task, self.manager.chats)

    def test_failures_stop_the_chat_and_cancel_its_task(self):
        for mode, text in (
            ("error-result", "Synthetic failure"),
            ("disconnect", "Claude Code"),
            ("mcp-failed", "could not connect to Steed"),
        ):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                if mode != "mcp-failed":
                    self.service.send_message(task, "Go")
                self.wait_for(lambda task=task: task not in self.manager.chats)
                self.assertIn(text, self.manager.status(task))
                self.assertNotIn(self.service.store.get(task).status, ACTIVE_STATUSES)

    def test_not_signed_in_says_how_and_offers_another_agent(self):
        task = self.chat("signin")
        self.assertEqual(
            self.sidebar.state["activity"]["title"], "Claude Code is ready"
        )
        self.service.send_message(task, "Hi")
        self.wait_for(lambda: task not in self.manager.chats)
        # Its own "Not logged in · Please run /login" is not shown as a reply.
        texts = [m["text"] for m in self.service.messages.read(task)["messages"]]
        self.assertEqual(texts, ["Hi"])
        agents = [("claude", "Claude Code"), ("codex", "Codex")]
        with patch.object(self.sidebar, "_agent_choices", return_value=agents):
            self.sidebar.refresh()
            activity = self.sidebar.state["activity"]
            self.assertEqual(activity["title"], "Claude Code isn't signed in")
            self.assertTrue(
                activity["hint"].startswith(
                    "To sign in, open a terminal, run claude and follow its steps"
                ),
                activity["hint"],
            )
            self.assertNotIn("Receipts", activity["hint"])
            self.assertTrue(self.sidebar.state["signin"])  # Shown, not folded.
            self.assertEqual(
                self.sidebar.state["switch_to"], {"id": "codex", "name": "Codex"}
            )
            with patch.object(self.sidebar, "start_chat") as start:
                self.sidebar.use_other_agent()
            start.assert_called_once()
            self.assertEqual(self.sidebar._new_agent, "codex")
        # A new chat with it is not called ready until it answers.
        again = self.chat()
        self.assertEqual(
            self.sidebar.state["activity"]["title"],
            "Claude Code may not be signed in",
        )
        self.assertIn("run claude", self.sidebar.state["activity"]["hint"])
        self.assertEqual(self.sidebar.state["connection"]["label"], "Check sign-in")
        self.service.send_message(again, "Hello")
        self.assertEqual(self.agent_texts(again), ["Synthetic reply: Hello"])
        self.wait_for(
            lambda: self.sidebar.state["activity"]["title"] == "Claude Code is ready"
        )
        self.assertEqual(self.sidebar.state["connection"]["label"], "Connected")

    def test_steed_tools_that_failed_to_start_get_a_note_in_the_chat(self):
        task = self.chat("tool-error")
        self.service.send_message(task, "Fill the form")
        self.assertEqual(self.agent_texts(task), ["Synthetic reply: Fill the form"])
        # The call Steed never got is noted; the one Steed refused is not
        # (Steed shows its own refusals).
        self.assertEqual(
            self.sidebar.state["note"],
            "Claude Code couldn't reach Steed's browser tools (MCP error -32000: "
            "Connection closed). Nothing was done in the browser. If it keeps "
            "happening, start a new chat or try another agent.",
        )
        self.sidebar.dismiss_note()
        self.assertEqual(self.sidebar.state["note"], "")

    def test_its_own_wrong_call_puts_no_schema_in_the_chat(self):
        # Round 10 (ai, power): Claude Code called a Steed tool before
        # loading its schema; "Input validation error: … The input schema
        # is: {…}" showed in the chat beside the permission prompt. The
        # agent reads that and calls again: nothing for the person.
        task = self.chat("tool-schema")
        self.service.send_message(task, "Fill the form")
        self.assertEqual(self.agent_texts(task), ["Synthetic reply: Fill the form"])
        self.assertEqual(self.sidebar.state["note"], "")

    def test_a_tools_note_never_carries_a_technical_dump(self):
        from browser.agents.providers.agent_provider import tools_note

        note = tools_note(
            "Codex", 'tool failed: {"type":"object","properties":{"x":{}}}\nmore'
        )
        self.assertEqual(
            note,
            "Codex couldn't reach Steed's browser tools (tool failed). Nothing "
            "was done in the browser. If it keeps happening, start a new chat or "
            "try another agent.",
        )

    def test_missing_cli_explains_how_to_install(self):
        provider = ClaudeCodeProvider(command=None)
        failures = []
        provider.failed.connect(failures.append)
        with unittest.mock.patch("shutil.which", return_value=None):
            provider.start(self.directory.name, Path(self.directory.name) / "b.json")
        self.assertIn("Install Claude Code", failures[0])
        provider.deleteLater()

    def test_sidebar_switches_agent_and_resets_model_choice(self):
        self.sidebar.set_model("gpt-5.4")
        self.sidebar.set_agent("claude")
        self.assertIsNone(self.sidebar._new_model)
        self.sidebar.set_model("gpt-5.4")
        self.assertIsNone(self.sidebar._new_model)
        self.sidebar.set_model("opus")
        self.assertEqual(self.sidebar._new_model, "opus")
        self.sidebar.set_agent("unknown")
        self.assertEqual(self.sidebar._new_agent, "claude")


if __name__ == "__main__":
    unittest.main()
