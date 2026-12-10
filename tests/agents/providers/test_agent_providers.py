"""Real child/Qt/gateway chat lifecycle with a deterministic external runtime."""

import json
import sqlite3
import sys
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import repo
from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import QLabel

from agents.tasks import test_task_services as fixtures
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.agents.gateway.agent_gateway import AgentGateway
from browser.agents.providers.agent_providers import AgentProviders
from browser.agents.providers.codex_provider import CodexProvider


class AgentProviderTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskServiceTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskServiceTests.tearDownClass.__func__)
    wait_for = fixtures.TaskServiceTests.wait_for

    def setUp(self):
        fixtures.TaskServiceTests.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        self.access = []
        registry = SimpleNamespace(
            tasks=self.service,
            agent_gateway=self.gateway,
            set_agent_access=lambda *on, **how: self.access.append((on, how)),
        )
        self.mode = "normal"
        self.drivers = []

        def factory(parent):
            driver = CodexProvider(
                parent,
                command=[
                    sys.executable,
                    str(repo.FIXTURES / "fake_codex_server.py"),
                    self.mode,
                ],
            )
            self.drivers.append(driver)
            return driver

        self.manager = AgentProviders(registry, factory=factory)
        self.sidebar = AgentSidebar(self.service, providers=self.manager)

    def tearDown(self):
        self.sidebar.detach()
        self.sidebar.close()
        self.manager.close()
        self.gateway.close()
        self.manager.deleteLater()
        fixtures.TaskServiceTests.tearDown(self)

    def chat(self, mode="normal", model=None):
        self.mode = mode
        task = self.manager.new_chat(model=model)
        self.sidebar.select_task(task)
        self.wait_for(
            lambda: (
                self.manager.status(task) == "Codex ready"
                or task not in self.manager.chats
            )
        )
        return task

    def send(self, text):
        self.sidebar.set_draft(text)
        self.sidebar.send_message()

    def complete(self, task, count=1):
        self.wait_for(
            lambda: (
                len(
                    [
                        m
                        for m in self.messages(task)
                        if m["role"] == "agent" and m["state"] == "complete"
                    ]
                )
                == count
            )
        )

    def messages(self, task):
        return self.service.messages.read(task)["messages"]

    def test_a_page_the_chat_already_had_goes_as_a_note(self):
        from browser.reading.page_text import attached_pages

        task = self.chat()
        driver = self.drivers[-1]
        given = []
        original = driver.send

        def send(message_id, text):
            given.append(text)
            return original(message_id, text)

        page = [("Horse", "https://en.example/Horse", "Horses graze. " * 100)]
        with patch.object(driver, "send", side_effect=send):
            self.service.send_message(task, attached_pages("How long?", page))
            self.complete(task)
            self.service.send_message(
                task, attached_pages("And sleep?", page, label="This page")
            )
            self.complete(task, 2)
        # The second time, the agent gets the page's line and a note, not
        # its text again; the chat keeps your message as you sent it.
        self.assertIn("Horses graze.", given[0])
        self.assertNotIn("Horses graze.", given[1])
        self.assertIn("(The same text as sent earlier in this chat", given[1])
        self.assertIn("Horses graze.", self.messages(task)[-2]["text"])

    def test_a_kept_codex_chat_continues_its_saved_thread(self):
        settings = Path(self.directory.name) / "settings"
        codex_home = Path(self.directory.name) / "codex"
        self.manager.registry.config = SimpleNamespace(
            config_dir=settings, get=lambda key, default=None: default
        )
        with unittest.mock.patch.dict("os.environ", {"CODEX_HOME": str(codex_home)}):
            first = self.chat("keep", model="gpt-6.2-sol")
            self.send("Remember the plan")
            self.complete(first)
            saved = self.manager.saved_session(first)
            self.assertEqual(saved["agent"], "codex")
            self.assertEqual(saved["model"], "gpt-6.2-sol")
            folder = settings / "agent_chats" / first
            self.assertEqual(saved["cwd"], str(folder))
            # Not offered until Codex has the thread saved.
            self.manager.close()
            self.assertIsNone(self.manager.continuable(first))
            day = codex_home / "sessions" / "2026" / "11" / "16"
            day.mkdir(parents=True)
            (day / f"rollout-2026-11-16T00-00-00-{saved['session_id']}.jsonl").touch()
            self.sidebar.select_task(first)
            self.sidebar.refresh()
            self.assertTrue(self.sidebar.state["can_continue"])
            self.mode = "continue"
            self.sidebar.continue_chat()
            second = self.sidebar.state["task_id"]
            self.assertNotEqual(second, first)
            self.wait_for(lambda: self.manager.status(second) == "Codex ready")
            self.send("Where were we?")
            self.complete(second)
            self.assertEqual(
                self.messages(second)[-1]["text"],
                f"Resumed {saved['session_id']} in {folder}: Where were we?",
            )
            self.assertEqual(self.service.store.continuations(), {first: second})
            # It runs the model it was started with, not the agent's default.
            self.assertEqual(self.drivers[-1].model, "gpt-6.2-sol")

    def test_an_unused_agent_stops_to_free_memory_and_starts_with_your_next_message(
        self,
    ):
        # Round 11 (power): Codex, Claude Code and their tools held 526 MB
        # with no chat open. An agent left unused stops; the chat stays, says
        # so, and its next message starts it again where it left off.
        import time

        settings = Path(self.directory.name) / "settings"
        codex_home = Path(self.directory.name) / "codex"
        chosen = {}
        self.manager.registry.config = SimpleNamespace(
            config_dir=settings,
            get=lambda key, default=None: chosen.get(key, default),
        )
        with unittest.mock.patch.dict("os.environ", {"CODEX_HOME": str(codex_home)}):
            first = self.chat("keep")
            self.send("Remember the plan")
            self.complete(first)
            saved = self.manager.saved_session(first)
            day = codex_home / "sessions" / "2026" / "12" / "02"
            day.mkdir(parents=True)
            (day / f"rollout-2026-12-02T00-00-00-{saved['session_id']}.jsonl").touch()
            spare = self.chat()  # Opened, nothing said: nothing to keep.
            self.sidebar.select_task(first)
            # Used lately: it keeps running.
            self.manager._rest_idle()
            self.assertEqual(set(self.manager.chats), {first, spare})
            # Ten minutes unused (the default): both stop.
            long_ago = time.time() - 11 * 60
            for task in (first, spare):
                self.manager.chats[task]["used_at"] = long_ago
                self.manager.reported[task] = long_ago
            # "Never" keeps them.
            chosen["agent_rest_minutes"] = 0
            self.manager._rest_idle()
            self.assertEqual(set(self.manager.chats), {first, spare})
            del chosen["agent_rest_minutes"]
            self.manager._rest_idle()
            self.assertEqual(self.manager.chats, {})
            self.assertEqual(self.service.store.get(first).status, "interrupted")
            self.assertEqual(self.manager.connection(first)["reason"], "rested")
            self.sidebar.refresh()
            state = self.sidebar.state
            self.assertTrue(state["rested"])
            self.assertEqual(state["activity"]["title"], "Codex is paused")
            self.assertEqual(
                state["activity"]["hint"].split(" Last agent update")[0],
                "Steed pauses a chat you aren't using, to free memory and make room "
                "for others. Your next message picks up where it left off.",
            )
            # Your next message starts it again, carrying on its thread.
            self.mode = "continue"
            self.send("Where were we?")
            second = self.sidebar.state["task_id"]
            self.assertNotEqual(second, first)
            self.complete(second)
            self.assertEqual(
                self.messages(second)[-1]["text"],
                f"Resumed {saved['session_id']} in {settings / 'agent_chats' / first}:"
                " Where were we?",
            )
            self.assertEqual(self.service.store.continuations(), {first: second})

    def test_a_codex_chats_model_changes_from_its_next_message(self):
        settings = Path(self.directory.name) / "settings"
        self.manager.registry.config = SimpleNamespace(
            config_dir=settings, get=lambda key, default=None: default
        )
        codex_home = Path(self.directory.name) / "codex"
        with unittest.mock.patch.dict("os.environ", {"CODEX_HOME": str(codex_home)}):
            task = self.chat("keep", model="gpt-6.2-sol")
            self.send("First")
            self.complete(task)
            self.assertEqual(self.manager.chat_model(task), "gpt-6.2-sol")
            self.manager.set_chat_model(task, "gpt-6.3-sol")
            self.send("Second")
            self.complete(task, 2)
            self.assertEqual(
                [m["text"] for m in self.messages(task) if m["role"] == "agent"],
                ["Synthetic reply: First", "[gpt-6.3-sol] Synthetic reply: Second"],
            )
            # Carried on after Steed closes, it runs the new one.
            self.assertEqual(self.manager.saved_session(task)["model"], "gpt-6.3-sol")
            # Codex's default can't be named: it says so, and nothing changes.
            with self.assertRaises(ValueError):
                self.manager.set_chat_model(task, "")
            self.assertEqual(self.manager.chat_model(task), "gpt-6.3-sol")

    def test_a_chat_saved_before_its_model_was_kept_continues_with_your_choice(self):
        settings = Path(self.directory.name) / "settings"
        folder = settings / "agent_chats" / "older"
        folder.mkdir(parents=True)
        self.manager.registry.config = SimpleNamespace(
            config_dir=settings,
            get=lambda key, default=None: (
                {"codex": "gpt-6.2-sol"} if key == "agent_models" else default
            ),
        )
        older = self.chat()
        self.manager.close()
        older_session = {"id": "kept-older", "cwd": str(folder), "agent": "codex"}
        self.mode = "continue"
        with patch.object(self.manager, "continuable", return_value=older_session):
            later = self.manager.new_chat(continues=older)
        self.wait_for(lambda: self.manager.status(later) == "Codex ready")
        self.assertEqual(self.drivers[-1].model, "gpt-6.2-sol")

    def test_sidebar_starts_turn_and_continues_same_task(self):
        task = self.chat()
        self.assertTrue(self.sidebar.state["active"])
        self.send("First prompt")
        self.complete(task)
        self.send("Follow-up")
        self.complete(task, 2)
        self.assertEqual(
            [m["text"] for m in self.messages(task)],
            [
                "First prompt",
                "Synthetic reply: First prompt",
                "Follow-up",
                "Synthetic reply: Follow-up",
            ],
        )
        self.assertEqual(self.service.store.grants(task), [])
        self.assertIn("Agent fetched", self.sidebar.state["status"])
        self.assertEqual(len(self.drivers), 1)

    def test_a_turn_adds_up_the_tokens_codex_reported_without_a_cost(self):
        task = self.chat()
        self.send("Count me")
        self.complete(task)
        self.wait_for(
            lambda: self.service.store.recent_events(task, kinds=("agent.usage",))
        )
        (event,) = self.service.store.recent_events(task, kinds=("agent.usage",))
        payload = dict(event.payload)
        payload.pop("model", None)
        self.assertEqual(
            payload,
            {
                "input_tokens": 100,
                "output_tokens": 14,
                "cached_tokens": 80,
                "agent": "Codex",
            },
        )

    def test_codex_on_a_chatgpt_plan_says_so_beside_its_tokens(self):
        # Round 9 (ai): Codex showed "55k → 124k tokens" with no word on
        # what they cost. Codex reports no dollars, and on a ChatGPT plan a
        # question has no price of its own: the chat says whose plan they
        # count toward, and Steed keeps only that (never the account).
        task = self.chat("plan")
        self.send("Count me")
        self.complete(task)
        self.wait_for(
            lambda: self.service.store.recent_events(task, kinds=("agent.usage",))
        )
        (event,) = self.service.store.recent_events(task, kinds=("agent.usage",))
        self.assertEqual(event.payload["billing"], "chatgpt_plan")
        # Round 13: the plan's name ("plus": Plus) goes with it, never the
        # e-mail.
        self.assertEqual(event.payload["plan"], "Plus")
        self.assertNotIn("example.com", json.dumps(event.payload))
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["billed"], "your ChatGPT Plus plan")
        self.assertTrue(self.sidebar.state["usage_parts"]["plan"])
        self.assertEqual(self.sidebar.state["usage_parts"]["cost"], "")

    def test_clock_optional_rpc_and_child_events_keep_followups_connected(self):
        for mode in ("clock", "unsupported-rpc", "child-events"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.send("Begin working")
                self.complete(task)
                self.send("Continue")
                self.complete(task, 2)
                self.wait_for(
                    lambda task=task: self.manager.status(task) == "Codex ready"
                )
                self.assertIn(task, self.manager.chats)
                self.assertNotIn("CHILD_PRIVATE", self.sidebar.transcript_text)
                self.assertEqual(self.service.store.grants(task), [])
                self.service.cancel_task(task)

    def test_native_tool_event_changes_the_visible_working_state(self):
        task = self.chat("tool-work")
        self.send("Use a tool")
        self.wait_for(lambda: "working" in self.sidebar.state["activity"]["title"])
        self.assertTrue(self.sidebar.state["activity"]["busy"])
        self.complete(task)
        self.wait_for(lambda: self.manager.status(task) == "Codex ready")
        self.assertIn("ready", self.sidebar.state["activity"]["title"])
        self.assertFalse(self.sidebar.state["activity"]["busy"])

    def test_foreign_thread_reply_is_never_imported_or_treated_as_our_turn(self):
        task = self.chat("wrong-thread")
        self.send("Owned prompt")
        self.wait_for(lambda: self.manager.status(task) == "Codex ready")
        self.assertIn(task, self.manager.chats)
        self.assertFalse(any(m["role"] == "agent" for m in self.messages(task)))
        self.assertEqual(self.service.store.grants(task), [])

    def test_current_question_method_uses_the_existing_answer_popup(self):
        task = self.chat("question-current")
        self.send("Ask me before working")
        self.wait_for(lambda: self.manager.chats[task]["requests"])
        self.assertEqual(self.manager.activity(task)["state"], "waiting")
        self.assertIn("needs your input", self.sidebar.state["activity"]["title"])
        self.sidebar.show_requests()
        dialog = self.sidebar._request_dialogs[(task, "native-request")]
        dialog.answers["choice"][0].setCurrentIndex(1)
        dialog.allow.click()
        self.complete(task)
        self.assertEqual(self.service.store.grants(task), [])

    def test_a_question_pops_up_even_from_a_chat_not_showing(self):
        task = self.chat("question-current")
        self.sidebar._task_id = None  # Another chat (or none) is showing.
        self.service.send_message(task, "Ask me before working")
        self.wait_for(lambda: (task, "native-request") in self.sidebar._request_dialogs)
        dialog = self.sidebar._request_dialogs[(task, "native-request")]
        dialog.answers["choice"][0].setCurrentIndex(1)
        dialog.allow.click()
        self.complete(task)

    def test_working_states_and_queue_are_visible_without_task_details(self):
        task = self.chat("hang")
        self.send("Start")
        self.assertEqual(self.manager.activity(task)["state"], "sending")
        self.assertEqual(
            self.sidebar.state["messages"][0]["delivery"], "Awaiting acceptance"
        )
        self.assertIn("Sending", self.sidebar.state["activity"]["title"])
        self.manager._accepted(task, self.messages(task)[0]["message_id"])
        self.assertIn("thinking", self.sidebar.state["activity"]["title"])
        self.drivers[-1].activity.emit("working")
        self.assertIn("working", self.sidebar.state["activity"]["title"])
        self.assertTrue(self.sidebar.state["activity"]["busy"])
        self.send("Follow-up")
        self.assertEqual(
            self.sidebar.state["messages"][-1]["delivery"], "Queued for agent"
        )
        self.assertIn("1 follow-up", self.sidebar.state["activity"]["hint"])
        self.drivers[-1].activity.emit("replying")
        self.assertIn("replying", self.sidebar.state["activity"]["title"])
        self.sidebar.cancel_task()
        self.assertFalse(self.sidebar.state["activity"]["busy"])

    def test_busy_queue_keeps_order_and_does_not_duplicate(self):
        task = self.chat()
        first = self.service.send_message(task, "First")
        self.service.user_message_sent.emit(task, first)
        self.service.send_message(task, "Second")
        self.service.send_message(task, "Third")
        self.complete(task, 3)
        self.assertEqual(
            [m["text"] for m in self.messages(task) if m["role"] == "agent"],
            [
                "Synthetic reply: First",
                "Synthetic reply: Second",
                "Synthetic reply: Third",
            ],
        )

    def test_message_sent_while_codex_finishes_connecting_is_delivered(self):
        ready = []
        with patch.object(self.manager, "_ready", ready.append):
            task = self.manager.new_chat()
            self.wait_for(lambda: ready and task in self.service.external_tasks)
        self.assertFalse(self.manager.can_send(task))
        # Panel instructions reach a connected conversation without the UI gate.
        self.service.send_message(task, "Early instruction")
        self.manager._ready(task)
        self.complete(task)
        self.assertEqual(
            [m["text"] for m in self.messages(task)],
            ["Early instruction", "Synthetic reply: Early instruction"],
        )

    def test_a_message_sent_while_its_chat_connects_goes_once_it_is(self):
        # Round 10 (ai): switched to Codex and typed straight away while it
        # connected; Enter did nothing and the words were lost. Sent while
        # the chat connects, a message waits and goes once it is connected.
        ready = []
        with patch.object(self.manager, "_ready", ready.append):
            task = self.manager.new_chat()
            self.sidebar.select_task(task)
            self.wait_for(lambda: ready and task in self.service.external_tasks)
            self.sidebar.refresh()
            self.assertEqual(self.sidebar.state["connection"]["state"], "connecting")
            self.assertFalse(self.sidebar.state["active"])
            self.sidebar.set_draft("Plan my trip")
            self.sidebar.send_message()
            self.assertEqual(self.messages(task), [])  # It waits.
            self.assertEqual(self.sidebar.draft, "")
            # No answer to the page yet: it shows the message as sending.
            self.assertEqual(self.sidebar.state["send_result"]["context"], -1)
            # What you type meanwhile is your next message, not this one.
            self.sidebar.set_draft("And a hotel")
        self.manager._ready(task)
        self.complete(task)
        self.assertEqual(
            [m["text"] for m in self.messages(task)],
            ["Plan my trip", "Synthetic reply: Plan my trip"],
        )
        self.assertEqual(self.sidebar.draft, "And a hotel")
        self.assertTrue(self.sidebar.state["send_result"]["sent"])

    def test_events_before_turn_response_are_retained(self):
        task = self.chat("early-events")
        self.send("Early")
        self.complete(task)
        self.assertEqual(self.messages(task)[-1]["text"], "Synthetic reply: Early")

    def test_long_utf8_reply_is_split_without_corruption(self):
        task = self.chat("long")
        self.send("Long")
        self.complete(task, 2)
        replies = [m for m in self.messages(task) if m["role"] == "agent"]
        self.assertEqual("".join(m["text"] for m in replies), "🌍" * 2500)
        self.assertTrue(all(len(m["text"].encode()) <= 8192 for m in replies))

    def test_clear_discards_queued_prompts(self):
        task = self.chat()
        self.send("Already sent")
        self.service.send_message(task, "Queued then cleared")
        self.service.clear_messages(task)
        self.wait_for(
            lambda: (
                self.manager.status(task) == "Codex ready"
                or task not in self.manager.chats
            )
        )
        self.assertFalse(
            any(
                m["role"] == "agent" and "Queued then cleared" in m["text"]
                for m in self.messages(task)
            )
        )

    def test_clear_during_stream_does_not_restore_text_or_end_task(self):
        task = self.chat("slow")
        self.send("Stream then clear")
        self.wait_for(
            lambda: any(m["state"] == "streaming" for m in self.messages(task))
        )
        self.service.send_message(task, "Queued before clear")
        self.service.clear_messages(task)
        self.wait_for(lambda: self.manager.status(task) == "Codex ready")
        self.assertTrue(all(m["state"] == "cleared" for m in self.messages(task)))
        self.assertIn(task, self.manager.chats)
        self.send("New prompt")
        self.complete(task)
        self.assertIn("Synthetic reply: New prompt", self.sidebar.transcript_text)

    def test_cancel_stops_child_and_keeps_history(self):
        task = self.chat()
        self.send("Explicitly shared")
        self.sidebar.cancel_task()
        self.wait_for(
            lambda: self.drivers[0].process.state() == QProcess.ProcessState.NotRunning
        )
        self.assertNotIn(task, self.manager.chats)
        self.assertEqual(self.service.store.get(task).status, "cancelled")
        self.assertEqual(self.messages(task)[0]["text"], "Explicitly shared")
        self.assertFalse(self.sidebar.state["active"])

    def test_incognito_disables_new_chat_without_cancelling_work(self):
        task = self.chat()
        self.sidebar.set_private(True)
        self.assertFalse(self.sidebar.state["available"])
        self.assertFalse(self.sidebar.state["active"])
        self.assertIn(task, self.manager.chats)

    def test_signin_is_external_and_failure_retains_readonly_task(self):
        task = self.chat("signin")
        self.assertNotIn(task, self.manager.chats)
        self.assertIn("codex login", self.sidebar.state["status"])
        self.assertEqual(self.service.store.get(task).status, "cancelled")
        self.assertFalse(self.sidebar.state["active"])

    def test_an_expired_codex_sign_in_says_how_to_sign_in(self):
        task = self.chat("unauthorized")
        self.send("Hello")
        self.wait_for(lambda: task not in self.manager.chats)
        self.assertEqual(self.manager.signin_needed(task), "codex")
        self.assertEqual(
            self.sidebar.state["activity"]["title"], "Codex isn't signed in"
        )
        self.assertIn("run codex login", self.sidebar.state["activity"]["hint"])

    def test_steed_tools_that_failed_to_start_get_a_note_in_the_chat(self):
        task = self.chat("tool-error")
        self.send("Fill the form")
        self.complete(task)
        note = self.sidebar.state["note"]
        self.assertTrue(
            note.startswith(
                "Codex couldn't reach Steed's browser tools (failed to spawn "
                "code-mode host). Nothing was done in the browser."
            ),
            note,
        )
        self.assertIn(task, self.manager.chats)  # The chat goes on.
        self.sidebar.dismiss_note()
        self.assertEqual(self.sidebar.state["note"], "")
        # Steed's tools not starting at all ends the chat, saying so.
        failed = self.chat("tools-error")
        self.assertNotIn(failed, self.manager.chats)
        self.assertIn(
            "Codex couldn't reach Steed's browser tools (failed to start: No such "
            "file)",
            self.manager.status(failed),
        )

    def test_extra_server_and_wrong_task_fail_closed(self):
        for mode in ("extra-server", "wrong-task"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.assertNotIn(task, self.manager.chats)
                self.assertEqual(self.service.store.get(task).status, "cancelled")
                self.assertFalse(self.sidebar.state["active"])

    def launched(self, provider, own_web_search):
        """The arguments a provider starts its program with."""
        driver = provider(command=["agent-program"])
        driver.own_web_search = own_web_search
        folder = Path(self.directory.name)
        with patch.object(QProcess, "start"):
            driver.start(folder / "discovery.json", folder / "binding.json")
        driver.deadline.stop()
        arguments = driver.process.arguments()
        driver.stopped = True
        driver.deleteLater()
        return arguments

    def test_turning_off_the_agents_own_web_search_reaches_codex(self):
        # Codex looked up prices with its own web search, outside Steed.
        # On (the default), its own settings stand; off, Steed starts it
        # with web_search = "disabled".
        on = self.launched(CodexProvider, True)
        self.assertNotIn('web_search="disabled"', on)
        self.assertFalse(any(a.startswith("web_search") for a in on))
        off = self.launched(CodexProvider, False)
        self.assertIn('web_search="disabled"', off)
        self.assertEqual(off[off.index('web_search="disabled"') - 1], "-c")
        self.assertLess(off.index('web_search="disabled"'), off.index("app-server"))

    def test_codex_leaves_out_what_a_browser_chat_does_not_use(self):
        # Round 13, measured in round 12's sessions: every request carried
        # Codex's skills list (5,865 characters), plugins to install (1,773),
        # goals (2,975) and image making (2,548), none of which a browser chat
        # uses. Launch overrides only: the person's config files stay as
        # they are.
        from browser.agents.providers.codex_provider import chosen_extras

        lean = self.launched(CodexProvider, True)
        for override in (
            "skills.include_instructions=false",
            "features.tool_suggest=false",
            "features.goals=false",
            "features.image_generation=false",
        ):
            self.assertIn(override, lean)
            self.assertEqual(lean[lean.index(override) - 1], "-c")
            self.assertLess(lean.index(override), lean.index("app-server"))
        # Its tools for files, commands, the web and your apps stay.
        self.assertFalse(any(a.startswith("features.apps") for a in lean))
        self.assertFalse(any(a.startswith("features.plugins") for a in lean))
        # All of Codex's: as it is in a terminal.
        driver = CodexProvider(command=["agent-program"])
        driver.extras = "all"
        folder = Path(self.directory.name)
        with patch.object(QProcess, "start"):
            driver.start(folder / "discovery.json", folder / "binding.json")
        driver.deadline.stop()
        everything = driver.process.arguments()
        driver.stopped = True
        driver.deleteLater()
        self.assertFalse(any(a.startswith("skills.") for a in everything))
        self.assertFalse(any(a.startswith("features.goals") for a in everything))
        # The choice, as saved (anything else is the default), and new chats
        # get it from your settings.
        for saved, chosen in ((None, "browsing"), ("all", "all"), ("x", "browsing")):
            config = SimpleNamespace(
                get=lambda key, default=None, v=saved: v or default
            )
            self.assertEqual(chosen_extras(config), chosen)
        values = {"codex_extras": "all"}
        self.manager.registry.config = SimpleNamespace(
            config_dir=Path(self.directory.name) / "settings",
            get=lambda key, default=None: values.get(key, default),
        )
        self.chat()
        self.assertEqual(self.drivers[-1].extras, "all")

    def test_codex_thinks_and_answers_as_you_chose(self):
        # Round 13: Settings → Agents → Chats; Codex's own setting until then.
        from browser.agents.providers.agent_provider import SHORT_REPLIES

        plain = self.launched(CodexProvider, True)
        self.assertFalse(any("model_reasoning_effort" in a for a in plain))
        self.assertFalse(any("model_verbosity" in a for a in plain))
        driver = CodexProvider(command=["agent-program"])
        driver.effort, driver.short_replies = "low", True
        folder = Path(self.directory.name)
        with patch.object(QProcess, "start"):
            driver.start(folder / "discovery.json", folder / "binding.json")
        driver.deadline.stop()
        chosen = driver.process.arguments()
        for override in ('model_reasoning_effort="low"', 'model_verbosity="low"'):
            self.assertEqual(chosen[chosen.index(override) - 1], "-c")
        sent = []
        driver._request = lambda method, params, _then: sent.append(params)
        driver._config({"config": {}})
        self.assertIn(SHORT_REPLIES, sent[0]["developerInstructions"])
        driver.stopped = True
        driver.deleteLater()

    def test_chats_follow_the_own_web_search_setting(self):
        from browser.agents.access import access_levels

        values = {}
        self.manager.registry.config = SimpleNamespace(
            config_dir=Path(self.directory.name) / "settings",
            get=lambda key, default=None: values.get(key, default),
        )
        task = self.chat()
        self.assertTrue(self.drivers[-1].own_web_search)
        self.assertEqual(
            access_levels.own_web_search(self.manager.registry.config), "on"
        )
        values[access_levels.OWN_SEARCH_KEY] = "off"
        second = self.manager.new_chat()
        self.wait_for(lambda: self.manager.status(second) == "Codex ready")
        self.assertFalse(self.drivers[-1].own_web_search)
        self.assertIn('web_search="disabled"', self.drivers[-1].process.arguments())
        self.assertIn(task, self.manager.chats)

    def test_notes_on_the_way_to_an_answer_are_a_quiet_line_not_a_reply(self):
        # Round 18: Claude Code's notes were told apart, Codex's showed as
        # replies. Codex says which text is commentary; without that (older
        # models), text a tool call follows is a note.
        for mode in ("notes", "notes-plain"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.send("Find the gait")
                self.wait_for(
                    lambda task=task: (
                        self.manager.chats[task]["current"] is None
                        and any(
                            m["text"] == "Synthetic reply: Find the gait"
                            for m in self.messages(task)
                        )
                    )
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

    def test_a_recorded_codex_turn_paused_mid_reply(self):
        # Pause All Agents against Codex's own messages (a recorded turn in
        # the shapes of its app-server schema; test_agent_recordings checks
        # them against the Codex installed), not only a stand-in's.
        task = self.chat("recorded")
        self.send("Write a long essay")
        self.wait_for(
            lambda: any(
                "long essay" in m["text"]
                for m in self.messages(task)
                if m["role"] == "agent"
            )
        )
        self.service.set_agents_paused(True)
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.assertIn(task, self.manager.chats)
        self.assertIn("You paused agents", self.manager.note(task))
        said = [m["text"] for m in self.messages(task) if m["role"] == "agent"]
        self.assertEqual(said, ["Here is the start of a long essay about"])
        self.assertEqual(self.manager.so_far(task), None)
        self.service.set_agents_paused(False)
        self.send("And another thing")
        self.complete(task, count=2)
        self.assertEqual(
            self.messages(task)[-1]["text"], "Synthetic reply: And another thing"
        )

    def test_pausing_agents_stops_a_reply_and_holds_messages_until_resume(self):
        # Round 7: after ">pause" an "Agents paused" pill showed, then Codex
        # answered a new message. Pause All Agents is a kill switch now.
        task = self.chat("interruptible")
        self.send("Write a long essay")
        self.wait_for(
            lambda: any(
                "Partial answer" in m["text"]
                for m in self.messages(task)
                if m["role"] == "agent"
            )
        )
        self.service.set_agents_paused(True)
        # The reply under way stops; the chat stays, with a plain note.
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.assertIn(task, self.manager.chats)
        self.assertIn("You paused agents", self.manager.note(task))
        # A new message waits while paused…
        self.send("And another thing")
        for _ in range(20):
            self.app.processEvents()
        self.assertIsNone(self.manager.chats[task]["current"])
        self.assertEqual(len(self.manager.chats[task]["queue"]), 1)
        # …and goes once you resume.
        self.service.set_agents_paused(False)
        self.complete(task, count=2)
        self.assertEqual(
            self.messages(task)[-1]["text"], "Synthetic reply: And another thing"
        )

    def test_a_reply_you_stop_says_you_stopped_it(self):
        # Round 18 (ai): Stop during a reply left it cut off mid-word, with
        # Copy, Retry and Save as note under it and "ready" above: it looked
        # finished, and nothing said it was stopped.
        task = self.chat("interruptible")
        self.send("Write a 300-word story about a bee")
        self.wait_for(
            lambda: any(
                "Partial answer" in m["text"]
                for m in self.messages(task)
                if m["role"] == "agent"
            )
        )
        self.assertTrue(self.manager.stop_reply(task))
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.assertIn(task, self.manager.chats)  # The chat stays.
        self.sidebar.refresh()
        said = [(m["role"], m["text"]) for m in self.sidebar.state["messages"]]
        # Right under the reply it cut short.
        cut = said.index(("agent", "Partial answer"))
        self.assertEqual(said[cut + 1], ("note", "You stopped Codex's reply."))
        # A reply that goes to its end has no such line.
        self.send("Shorter, please")
        self.complete(task, 2)
        self.sidebar.refresh()
        said = [(m["role"], m["text"]) for m in self.sidebar.state["messages"]]
        self.assertEqual(said[-1], ("agent", "Synthetic reply: Shorter, please"))
        self.assertEqual(said.count(("note", "You stopped Codex's reply.")), 1)

    def test_a_reply_refused_the_same_call_again_and_again_is_stopped(self):
        # Round 12 (ai): Codex was refused page.inspect again and again and the
        # chat went from 214k to 970k tokens with no answer. A runaway guard
        # (not a spending limit): the same call refused three times in a row
        # in one reply stops the reply, and the chat says why.
        task = self.chat("interruptible")
        self.send("Find Canada's population on Wikipedia")
        self.wait_for(
            lambda: any(
                "Partial answer" in m["text"]
                for m in self.messages(task)
                if m["role"] == "agent"
            )
        )
        answered = self.service.call_answered
        answered.emit(task, "page.inspect", "action_out_of_scope")
        answered.emit(task, "page.inspect", "")  # Done once: counted afresh.
        answered.emit(task, "page.inspect", "action_out_of_scope")
        answered.emit(task, "grant.request", "invalid_scope")  # Another call.
        answered.emit(task, "page.inspect", "page_not_ready")  # Passes by itself.
        answered.emit(task, "page.inspect", "session_not_owned")
        for _ in range(20):
            self.app.processEvents()
        self.assertIsNotNone(self.manager.chats[task]["current"])  # Two so far.
        answered.emit(task, "page.inspect", "action_out_of_scope")
        self.wait_for(lambda: self.manager.chats[task]["current"] is None)
        self.assertIn(task, self.manager.chats)  # The chat stays.
        self.sidebar.refresh()
        (line,) = [
            m for m in self.sidebar.state["messages"] if m["id"].startswith("stopped-")
        ]
        self.assertEqual(line["role"], "note")
        self.assertEqual(
            line["text"],
            "Codex kept asking for something Steed can't give (to work on a page "
            "without the permission for it), so Steed stopped its reply. Ask "
            "again, or say what to do instead.",
        )
        # The next reply starts with nothing counted.
        self.send("Try once more")
        self.complete(task)
        self.assertEqual(self.manager.chats[task]["refused"], {})

    def test_a_reply_that_goes_quiet_says_so_and_retry_asks_again(self):
        # Round 11 (power): "Codex is thinking…" for 40+ seconds, its last
        # update time unchanged, no error, timeout or retry. The stream from
        # Codex's service went silent; the chat now says so, with Retry.
        task = self.chat("interruptible")
        driver = self.drivers[-1]
        given = []
        original = driver.send

        def send(message_id, text):
            given.append((message_id, text))
            return original(message_id, text)

        with patch.object(driver, "send", side_effect=send):
            self.send("Sum up this page")
            self.wait_for(
                lambda: any(
                    "Partial answer" in m["text"]
                    for m in self.messages(task)
                    if m["role"] == "agent"
                )
            )
            self.assertIsNone(self.manager.quiet(task))  # It just spoke.
            self.sidebar.refresh()
            self.assertIsNone(self.sidebar.state["quiet"])
            with patch("browser.agents.providers.agent_providers.QUIET_SECONDS", 0):
                self.assertIsNotNone(self.manager.quiet(task))
                self.sidebar.refresh()
                quiet = self.sidebar.state["quiet"]
                self.assertEqual(quiet["title"], "Codex isn't answering")
                self.assertIn("Nothing has come from Codex since", quiet["text"])
                self.assertIn("Retry asks again", quiet["text"])
                self.assertEqual(
                    self.sidebar.state["activity"]["title"], "Codex isn't answering"
                )
                self.sidebar._on_command(
                    {"action": "retry_reply", "context": self.sidebar._context}
                )
                self.assertIsNone(self.manager.quiet(task))  # Being asked again.
            self.complete(task, count=2)
        # The same message went again, once the quiet reply stopped.
        self.assertEqual(
            [text for _, text in given], ["Sum up this page", "Sum up this page"]
        )
        self.assertEqual(given[0][0], given[1][0])
        self.assertEqual(
            self.messages(task)[-1]["text"], "Synthetic reply: Sum up this page"
        )
        self.assertIsNone(self.manager.chats[task].get("retry"))
        self.sidebar.refresh()
        self.assertIsNone(self.sidebar.state["quiet"])

    def test_a_quiet_reply_that_wont_stop_closes_its_chat_and_says_why(self):
        task = self.chat("hang")
        self.send("Hello?")
        self.wait_for(lambda: self.manager.chats[task]["current"] is not None)
        # Codex never took the turn: nothing to stop, so Retry says so.
        with patch("browser.agents.providers.agent_providers.QUIET_SECONDS", 0):
            self.sidebar.refresh()
            self.assertIsNotNone(self.sidebar.state["quiet"])
            self.sidebar._on_command(
                {"action": "retry_reply", "context": self.sidebar._context}
            )
        self.assertIn("couldn't be asked to stop", self.sidebar.state["error"])
        # A retry that doesn't stop the reply in time closes the chat, with why.
        chat = self.manager.chats[task]
        chat["retry"], chat["retry_at"] = chat["current"], 0.0
        self.manager._check_quiet()
        self.assertNotIn(task, self.manager.chats)
        self.assertIn("didn't answer, nor stop when asked", self.manager.status(task))

    def test_the_chats_total_and_agent_activity_agree(self):
        # Round 7: Codex 139k in Agent Activity, 261k in the sidebar. The
        # last call's usage came after its turn ended: the sidebar showed it
        # as a reply "under way" and the journal never got it.
        from datetime import date

        from browser.agents.providers.agent_activity import (
            chat_total,
            summarize,
            task_line,
        )

        task = self.chat("late-usage")
        self.send("Find the price")
        self.complete(task)
        self.wait_for(
            lambda: (
                sum(
                    e.payload.get("input_tokens", 0)
                    for e in self.service.store.recent_events(
                        task, kinds=("agent.usage",)
                    )
                )
                == 5100
            )
        )
        self.assertIsNone(self.manager.so_far(task))
        shown = chat_total(self.service.store, [task], self.manager.so_far(task))
        (day,) = [
            d for d in summarize(self.service.store, date.today()) if d.task_id == task
        ]
        self.assertEqual(shown.tokens, day.tokens)
        self.assertEqual(day.tokens, 2 * (50 + 7) + 5000 + 20)
        self.assertEqual(day.turns, 1)
        # Its own web search is listed too.
        self.assertIn("looked things up on the web 1 time", task_line(day))

    def test_native_permission_settings_are_preserved(self):
        task = self.chat("unsafe-profile")
        self.assertIn(task, self.manager.chats)
        self.assertEqual(self.service.store.grants(task), [])
        self.send("Native capabilities retained")
        self.wait_for(lambda: self.messages(task)[-1]["state"] == "complete")

    def test_native_approval_popup_does_not_grant_steed_access(self):
        task = self.chat("approval")
        self.send("Run a native tool")
        self.wait_for(lambda: self.manager.chats[task]["requests"])
        self.sidebar.show_requests()
        dialog = self.sidebar._request_dialogs[(task, "native-request")]
        self.assertIn("synthetic-native-command", dialog.params["command"])
        dialog.session.click()
        self.complete(task)
        self.assertEqual(self.service.store.grants(task), [])
        self.assertEqual(self.manager.chats[task]["requests"], {})

    def test_an_agents_own_web_search_is_asked_in_plain_words(self):
        from browser.agents.chat.agent_request import AgentRequestDialog

        answered = []
        payload = {
            "agent": "Claude Code",
            "method": "item/permissions/requestApproval",
            "params": {
                "permissions": {
                    "tool": "WebSearch",
                    "input": {"query": "Toronto weather this weekend"},
                },
                "reason": "The forecast isn't in the chat.",
            },
        }
        dialog = AgentRequestDialog(payload, answered.append)
        texts = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertEqual(
            texts[0],
            "Let Claude Code search the web for “Toronto weather this weekend”?",
        )
        self.assertIn("outside your browser, so Steed asks first", texts[1])
        self.assertIn("Claude Code says: The forecast isn't in the chat.", texts[1])
        self.assertNotIn('"tool"', " ".join(texts))  # No JSON to read.
        self.assertEqual(dialog.windowTitle(), "Claude Code asks")
        dialog.session.click()  # Allow for this chat.
        self.assertEqual(answered[0]["scope"], "session")
        fetch = {
            **payload,
            "params": {
                "permissions": {
                    "tool": "WebFetch",
                    "input": {"url": "https://weather.gc.ca/", "prompt": "Forecast"},
                }
            },
        }
        dialog = AgentRequestDialog(fetch, answered.append)
        label = dialog.findChildren(QLabel)[0].text()
        self.assertEqual(label, "Let Claude Code read https://weather.gc.ca/?")
        dialog.reject()  # Deny: it closes.

    def test_native_question_returns_answer_without_storing_it_in_chat(self):
        task = self.chat("question")
        self.send("Ask me")
        self.wait_for(lambda: self.manager.chats[task]["requests"])
        self.sidebar.show_requests()
        dialog = self.sidebar._request_dialogs[(task, "native-request")]
        dialog.allow.click()
        self.assertIn("Answer each", dialog.error.text())
        dialog.answers["choice"][0].setCurrentIndex(1)
        dialog.allow.click()
        self.complete(task)
        self.assertEqual(self.service.store.grants(task), [])
        self.assertFalse(any(m["text"] == "Plain" for m in self.messages(task)))

    def test_native_permission_deny_and_cancel_cleanup(self):
        task = self.chat("permission")
        self.send("Request native network")
        self.wait_for(lambda: self.manager.chats[task]["requests"])
        self.sidebar.show_requests()
        dialog = self.sidebar._request_dialogs[(task, "native-request")]
        dialog.reject()
        self.complete(task)
        self.assertEqual(self.service.store.grants(task), [])
        self.send("Another request")
        self.wait_for(lambda: self.manager.chats[task]["requests"])
        self.sidebar.show_requests()
        self.service.cancel_task(task)
        self.assertNotIn(task, self.manager.chats)
        self.assertEqual(self.sidebar._request_dialogs, {})

    def test_protocol_failures_stop_without_replaying_queued_messages(self):
        for mode in (
            "disconnect",
            "malformed",
            "oversized",
            "host-request",
            "wrong-turn",
        ):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.send("Prompt")
                self.service.send_message(task, "Queued")
                self.wait_for(lambda task=task: task not in self.manager.chats)
                # Every way a turn is cut off (a lost connection included) is
                # recorded as interrupted, never as a cancel you did not ask for.
                self.assertEqual(self.service.store.get(task).status, "interrupted")
                self.assertEqual(self.messages(task)[1]["text"], "Queued")
                self.assertNotIn(
                    "synthetic-private-command", self.sidebar.state["status"]
                )
                self.assertEqual(self.service.store.grants(task), [])

    def test_shutdown_mid_turn_is_recorded_as_interrupted_not_cancelled(self):
        task = self.chat("hang")
        self.send("Cut off by shutdown")
        self.manager.close()
        self.assertEqual(self.service.store.get(task).status, "interrupted")
        self.assertEqual(self.manager.connection(task)["reason"], "closed")
        self.assertEqual(self.manager.connection(task)["live"], False)
        self.sidebar.refresh()
        activity = self.sidebar.state["activity"]
        self.assertEqual(activity["title"], "Chat closed")
        self.assertIn("Steed closed this chat", activity["hint"])
        self.assertIn(
            "Cut off by shutdown", [m["text"] for m in self.sidebar.state["messages"]]
        )
        self.assertFalse(self.sidebar.state["active"])
        self.assertEqual(len(self.messages(task)), 1)

    def test_a_cut_off_turn_is_never_resent_or_duplicated(self):
        task = self.chat("hang")
        self.send("Delivered once")
        self.service.send_message(task, "Queued for a later turn")
        before = len(self.messages(task))
        self.manager.close()
        with self.assertRaises(ValueError):
            self.service.send_message(task, "Resent after the interruption")
        self.assertEqual(len(self.messages(task)), before)
        self.assertEqual(
            [m["text"] for m in self.messages(task)],
            ["Delivered once", "Queued for a later turn"],
        )
        self.assertEqual(self.service.messages.read_sequence(task), 0)

    def test_a_partial_reply_is_kept_and_labelled_interrupted(self):
        task = self.chat("slow")
        self.send("Streamed then cut")
        self.wait_for(
            lambda: any(m["state"] == "streaming" for m in self.messages(task))
        )
        partial = self.messages(task)[-1]["text"]
        self.manager.close()
        self.wait_for(lambda: self.messages(task)[-1]["state"] == "interrupted")
        self.sidebar.refresh()
        shown = self.sidebar.state["messages"][-1]
        self.assertEqual(
            shown["state"], "interrupted"
        )  # "interrupted before finishing"
        self.assertIn(partial, shown["text"])
        self.assertEqual(self.service.store.get(task).status, "interrupted")

    def test_an_interrupted_task_without_a_recorded_reason_says_so(self):
        task = self.chat()
        self.send("Never finished")
        # A crash or restart ends the turn with no provider record at all.
        self.service.store.transition(task, "interrupted")
        self.manager._stop(task)
        self.sidebar.refresh()
        activity = self.sidebar.state["activity"]
        self.assertEqual(activity["title"], "Chat interrupted")
        self.assertIn("Start a new chat", activity["hint"])
        self.assertFalse(self.sidebar.state["active"])

    def test_a_failed_start_without_a_turn_is_not_called_interrupted(self):
        task = self.chat("signin")
        self.assertNotIn(task, self.manager.chats)
        self.assertEqual(self.service.store.get(task).status, "cancelled")
        self.assertEqual(self.messages(task), [])

    def test_failed_chat_explains_the_reason_and_when_the_agent_last_reported(self):
        task = self.chat("malformed")
        self.send("Prompt")
        self.service.send_message(task, "Queued but unread")
        self.wait_for(lambda: task not in self.manager.chats)
        connection = self.manager.connection(task)
        self.assertFalse(connection["live"])
        self.assertEqual(connection["reason"], "failed")
        self.assertEqual(connection["queued"], 0)
        self.assertIsInstance(connection["reported_at"], float)
        self.sidebar.refresh()
        activity = self.sidebar.state["activity"]
        self.assertEqual("Stopped after an error", activity["title"])
        self.assertIn("Start a new chat", activity["hint"])
        self.assertEqual(self.service.store.get(task).status, "interrupted")
        self.assertIn("Last agent update", activity["hint"])
        self.assertIn("this chat has stopped", self.sidebar.state["status"])
        self.assertNotIn("waiting for the agent", self.sidebar.state["status"])

    def test_ended_and_disconnected_chats_are_not_reported_as_failures(self):
        ended = self.chat()
        self.service.cancel_task(ended)
        self.wait_for(lambda: ended not in self.manager.chats)
        self.assertEqual(self.manager.connection(ended)["reason"], "ended")
        self.sidebar.select_task(ended)
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["activity"]["title"], "Chat ended")
        self.assertIn("Start a new chat", self.sidebar.state["activity"]["hint"])
        closed = self.chat()
        self.manager.close()
        self.assertEqual(self.manager.connection(closed)["reason"], "closed")
        self.sidebar.select_task(closed)
        self.sidebar.refresh()
        self.assertEqual(self.sidebar.state["activity"]["title"], "Chat closed")
        # Steed closing an idle chat is not a cancellation either.
        self.assertEqual(self.service.store.get(closed).status, "interrupted")
        self.assertEqual(self.interrupted_reason(closed), "closed")

    def interrupted_reason(self, task):
        (event,) = self.service.store.recent_events(
            task, limit=1, kinds=("task.interrupted",)
        )
        return event.payload.get("reason", "")

    def test_live_chat_reports_the_last_runtime_update_time(self):
        task = self.chat()
        connection = self.manager.connection(task)
        self.assertTrue(connection["live"])
        self.assertEqual(connection["reason"], "")
        self.assertEqual(connection["detail"], "Codex ready")
        self.assertIsInstance(connection["reported_at"], float)
        self.sidebar.refresh()
        self.assertIn("Last agent update", self.sidebar.state["activity"]["hint"])
        self.send("Still connected")
        self.complete(task)
        self.assertIn(task, self.manager.chats)

    def test_client_without_a_reported_update_shows_no_agent_time(self):
        task = self.chat()
        stub = SimpleNamespace(
            chats={},
            status=lambda _: "",
            can_send=lambda _: True,
            activity=lambda _: None,
            model_info=lambda _: None,
            connection=lambda _: {
                "live": False,
                "reason": "",
                "detail": "",
                "reported_at": None,
                "queued": 0,
                "requests": 0,
            },
        )
        self.sidebar.providers = stub
        try:
            activity = self.sidebar._activity(True)
            self.assertNotIn("Last agent update", activity["hint"])
        finally:
            self.sidebar.providers = self.manager
            self.service.cancel_task(task)

    def test_two_tasks_are_isolated_and_limit_is_enforced(self):
        first, second = self.chat(), self.chat()
        self.send("Second only")
        self.complete(second)
        self.assertEqual(self.messages(first), [])
        self.sidebar.select_task(first)
        self.send("First too")
        self.complete(first)
        self.assertEqual(len(self.messages(first)), 2)
        with self.assertRaises(ValueError) as raised:
            self.manager.new_chat()
        self.assertIn("Stop chat", str(raised.exception))
        self.manager.close()
        self.assertEqual(self.manager.chats, {})

    def test_a_chat_nothing_was_sent_in_does_not_count_toward_the_limit(self):
        used = self.chat()
        self.send("Hello")
        self.complete(used)
        # + on a new chat nothing was sent in is that same chat.
        self.sidebar.start_chat()
        unused = self.sidebar.state["task_id"]
        self.assertNotEqual(unused, used)
        self.wait_for(lambda: self.manager.status(unused) == "Codex ready")
        self.assertEqual(self.sidebar.start_chat(), unused)
        self.assertEqual(len(self.manager.chats), 2)
        # Another agent (or model) needs a chat of its own: the unused one
        # makes room instead of the limit stopping it.
        self.sidebar.set_model("gpt-5.4")
        third = self.sidebar.start_chat()
        self.assertNotIn(third, (used, unused))
        self.assertEqual(set(self.manager.chats), {used, third})
        # Steed closed it; you did not stop it. Nothing was said in it, so
        # it is not kept in the chat list.
        self.assertEqual(self.service.store.get(unused).status, "interrupted")
        self.assertEqual(self.interrupted_reason(unused), "room")
        self.assertNotIn(unused, {c["id"] for c in self.sidebar.state["tasks"]})
        self.sidebar.select_task(third)
        self.assertIn(used, self.manager.chats)  # The chat in use carries on.
        self.wait_for(lambda: self.manager.status(third) == "Codex ready")
        self.send("Busy too")
        self.complete(third)
        # Both in use: you are offered to end one waiting for you; keeping
        # both starts nothing and is no error.
        with patch.object(
            self.sidebar, "_choose_chat_to_end", return_value=None
        ) as asked:
            self.assertIsNone(self.sidebar.start_chat())
        asked.assert_called_once()
        self.assertEqual(self.sidebar.state["error"], "")
        self.assertEqual(self.sidebar.state["task_id"], third)
        self.assertEqual(set(self.manager.chats), {used, third})

    def test_two_chats_waiting_one_ends_in_one_click_for_the_new_one(self):
        from browser.surfaces.prompts import MessageBox

        first = self.chat()
        self.send("Plan a trip")
        self.complete(first)
        second = self.chat()
        self.send("Find a kettle")
        self.complete(second)
        # Summarise my tabs, New chat…: the chat you used longest ago is the
        # one offered first, and one click ends it and carries on.
        shown = []

        def click_first(box):
            shown.append(
                (
                    box.text(),
                    [b.text() for b in box.buttons()],
                    box.defaultButton().text(),
                    box.escapeButton().text(),
                )
            )
            box.defaultButton().click()
            return 0

        with patch.object(MessageBox, "exec", click_first):
            third = self.sidebar.start_chat()
        self.assertNotIn(third, (None, first, second))
        self.assertEqual(self.sidebar.state["task_id"], third)
        self.assertEqual(set(self.manager.chats), {second, third})
        text, buttons, default, escape = shown[0]
        # Short, by name, and answered from the keyboard: Enter closes the
        # one used longest ago, Escape cancels.
        self.assertEqual(
            text,
            "Steed runs two chats at once. Close one that is waiting for you to "
            "start this one? It stays in Chats.",
        )
        self.assertEqual(
            buttons, ["Close “Plan a trip”", "Close “Find a kettle”", "Cancel"]
        )
        self.assertEqual((default, escape), ("Close “Plan a trip”", "Cancel"))
        # Ended by Steed, not stopped by you: it says so in the list.
        self.assertEqual(self.service.store.get(first).status, "interrupted")
        # Closed for the new chat, not because Steed closed (round 10:
        # Approvals said "Stopped when Steed closed").
        self.assertEqual(self.interrupted_reason(first), "room")
        self.sidebar.select_task(first)
        self.assertEqual(self.sidebar.state["activity"]["title"], "Chat closed")

    def test_another_profiles_chat_offered_to_close_says_whose_it_is(self):
        from browser.surfaces.prompts import MessageBox

        work = self.manager.new_chat(profile="work")  # In a Work window.
        self.wait_for(lambda: self.manager.status(work) == "Codex ready")
        self.service.send_message(work, "Plan a trip")
        self.complete(work)
        mine = self.chat()
        self.send("Find a kettle")
        self.complete(mine)
        # This window isn't Work's: the Work chat isn't in its list, but the
        # limit counts it, so the question names it with its profile.
        self.assertNotIn(work, {c["id"] for c in self.sidebar.state["tasks"]})
        shown = []

        def cancel(box):
            shown.append([b.text() for b in box.buttons()])
            box.escapeButton().click()
            return 0

        with patch.object(MessageBox, "exec", cancel):
            self.assertIsNone(self.sidebar.start_chat())
        self.assertEqual(
            shown,
            [["Close “Plan a trip (work)”", "Close “Find a kettle”", "Cancel"]],
        )

    def test_two_busy_chats_are_never_ended_for_a_new_one(self):
        first = self.chat("hang")
        self.send("Still thinking")
        second = self.chat("hang")
        self.send("Also thinking")
        self.wait_for(
            lambda: all(self.manager.chats[t]["current"] for t in (first, second))
        )
        with patch.object(self.sidebar, "_choose_chat_to_end") as asked:
            self.assertIsNone(self.sidebar.start_chat())
        asked.assert_not_called()
        self.assertIn("both are busy", self.sidebar.state["error"])
        self.assertIn("Stop chat", self.sidebar.state["error"])
        self.assertEqual(set(self.manager.chats), {first, second})

    def test_timeout_stops_without_acknowledging_or_retrying(self):
        task = self.chat("hang")
        self.send("Uncertain delivery")
        driver = self.drivers[-1]
        driver.pending = {
            key: (callback, 0) for key, (callback, _) in driver.pending.items()
        }
        driver._timeouts()
        self.wait_for(lambda: task not in self.manager.chats)
        self.assertEqual(self.service.messages.read_sequence(task), 0)
        self.assertEqual(self.service.store.get(task).status, "interrupted")
        self.assertEqual(len(self.drivers), 1)

    def test_acknowledgement_storage_failure_does_not_escape_signal(self):
        task = self.chat("hang")
        self.send("Synthetic prompt")
        driver = self.drivers[-1]
        message_id = self.messages(task)[0]["message_id"]
        with patch.object(
            self.service.messages,
            "acknowledge",
            side_effect=sqlite3.OperationalError("Synthetic database failure"),
        ):
            driver.accepted.emit(message_id)
        self.assertTrue(self.service.failure)
        self.assertNotIn(task, self.manager.chats)

    def test_new_binding_file_is_private_and_removed_once_connected(self):
        self.mode = "normal"
        task = self.manager.new_chat()
        path = self.manager.chats[task]["binding_file"]
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        # The chat's own credential only: its agent's shell can read this
        # file, and the run's shared token would let it connect outside the
        # chat. Nor does starting a chat let outside agents in.
        written = json.loads(path.read_text())
        self.assertEqual(set(written), {"version", "socket", "chat"})
        self.assertNotIn(self.gateway.token, path.read_text())
        self.assertEqual(self.access, [((True,), {"outside": False})])
        self.wait_for(lambda: self.manager.status(task) == "Codex ready")
        self.assertFalse(path.exists())
        self.assertEqual(self.gateway.bindings, {})

    def test_missing_dependency_creates_no_task_or_connection(self):
        from unittest.mock import patch

        with patch(
            "browser.agents.providers.agent_providers.importlib.util.find_spec",
            return_value=None,
        ):
            with self.assertRaises(RuntimeError):
                self.manager.new_chat()
        self.assertEqual(self.service.store.list_tasks(), [])

    def test_an_empty_chat_closed_to_make_room_hands_on_its_draft(self):
        used = self.chat()
        self.send("Hello")
        self.complete(used)
        unused = self.sidebar.start_chat()
        self.wait_for(lambda: self.manager.status(unused) == "Codex ready")
        self.sidebar.set_draft("Half a thought")
        self.sidebar.set_model("gpt-5.4")  # Needs a chat of its own.
        third = self.sidebar.start_chat()
        self.assertNotIn(unused, self.manager.chats)
        self.assertEqual(self.sidebar.state["task_id"], third)
        self.assertEqual(self.sidebar.draft, "Half a thought")
        self.assertEqual(self.sidebar.draft_of(unused), "")
        self.assertEqual(self.sidebar.draft_of(used), "")

    def test_a_chat_typed_in_another_window_is_not_closed_to_make_room(self):
        other = AgentSidebar(self.service, providers=self.manager)
        try:
            self.manager.registry.owners = [
                SimpleNamespace(parent=lambda s=s: SimpleNamespace(agent_sidebar=s))
                for s in (self.sidebar, other)
            ]
            typed = other.start_chat()  # A new chat in the other window...
            other.set_draft("Typed over there")  # ...with something typed, unsent.
            empty = self.manager.new_chat(model="gpt-5.4")
            # Room for another: the chat nobody typed in closes, not that one.
            third = self.manager.new_chat(model="gpt-5.5")
            self.assertEqual(set(self.manager.chats), {typed, third})
            self.assertNotIn(empty, self.manager.chats)
            # The only one left to close has a draft elsewhere: the limit says so.
            self.sidebar.select_task(third)
            self.wait_for(lambda: self.manager.status(third) == "Codex ready")
            self.send("Busy")
            self.complete(third)
            self.sidebar.set_model("gpt-5.4")
            # Of the two, only the one nobody is typing in is offered to end.
            with patch.object(
                self.sidebar, "_choose_chat_to_end", return_value=None
            ) as asked:
                self.assertIsNone(self.sidebar.start_chat())
            asked.assert_called_once_with([third])
            self.assertIn(typed, self.manager.chats)
            self.assertEqual(other.draft_of(typed), "Typed over there")
            # The window that typed it may close it: its text comes along.
            other.set_model("gpt-5.4")
            fourth = other.start_chat()
            self.assertNotIn(typed, self.manager.chats)
            self.assertEqual(other.state["task_id"], fourth)
            self.assertEqual(other.draft, "Typed over there")
        finally:
            other.detach()
            other.close()

    def test_another_agent_for_a_chat_takes_its_place_when_steed_runs_no_more(self):
        self.manager.factories["claude"] = self.manager.factories["codex"]
        first = self.chat()
        self.send("Plan a trip")
        self.complete(first)
        second = self.chat()
        self.send("Find a kettle")
        self.complete(second)
        # Two chats going, both waiting for you. Another agent for the one
        # you are in asks once (and says that one closes for it), then starts
        # its new chat in that one's place: no second question.
        self.sidebar.set_draft("And a cheaper one?")
        with (
            patch.object(self.sidebar, "_choose_chat_to_end") as asked,
            patch.object(self.sidebar, "_ask_switch", return_value="fresh") as switch,
        ):
            self.sidebar.switch_agent("claude")
        asked.assert_not_called()
        switch.assert_called_once_with(second, "claude")
        third = self.sidebar.state["task_id"]
        self.assertNotIn(third, (first, second))
        self.assertEqual(self.sidebar.state["chat_agent"], "claude")
        self.assertEqual(set(self.manager.chats), {first, third})
        self.assertEqual(self.sidebar.draft, "And a cheaper one?")
        # The chat you left is in the list, closed by Steed, not stopped.
        self.assertEqual(self.service.store.get(second).status, "interrupted")
        self.assertEqual(self.sidebar.state["error"], "")

    def test_a_saved_chat_waiting_for_you_rests_for_a_new_one_without_asking(self):
        # Round 12 (ai): "Close a chat?" came over Summarise my tabs, a dialog
        # over a dialog, and a chat had to close. A chat waiting for you whose
        # conversation is saved rests instead (as an unused one does after a
        # while): its next message starts it again where it left off.
        first = self.chat()
        self.send("Plan a trip")
        self.complete(first)
        second = self.chat()
        self.send("Find a kettle")
        self.complete(second)
        self.service.store.record_event(
            first,
            "agent.session",
            {"agent": "codex", "session_id": "thread-1", "cwd": self.directory.name},
        )
        with patch.object(self.sidebar, "_choose_chat_to_end") as asked:
            third = self.sidebar.start_chat()
        asked.assert_not_called()
        self.assertNotIn(third, (None, first, second))
        self.assertEqual(set(self.manager.chats), {second, third})
        self.assertEqual(self.interrupted_reason(first), "rested")
        # The new chat says which rested, and how to carry on with it.
        self.assertEqual(self.sidebar.state["set_aside"], "Plan a trip")
        self.assertEqual(self.sidebar.state["error"], "")
        # In the chat list it is paused, not closed (round 13, ai: earlier
        # chats "quietly became closed"); it carries on with your next message.
        row = next(t for t in self.sidebar.state["tasks"] if t["id"] == first)
        self.assertEqual(row["status"], "paused")
        self.assertEqual(
            self.manager.states[first], "Codex paused to make room for another chat"
        )
        self.sidebar.select_task(first)
        self.assertTrue(self.sidebar.state["rested"])  # Its message box stays.
        # One that couldn't carry on (nothing saved) is closed only once you
        # say: Steed asks, and Cancel keeps both.
        self.sidebar.select_task(third)
        self.wait_for(lambda: self.manager.status(third) == "Codex ready")
        self.send("Pack for it")
        self.complete(third)
        with patch.object(
            self.sidebar, "_choose_chat_to_end", return_value=None
        ) as asked:
            self.assertIsNone(self.sidebar.start_chat())
        asked.assert_called_once_with([second, third])
        self.assertEqual(set(self.manager.chats), {second, third})

    def test_another_agent_for_the_open_chat_is_a_new_chat_with_the_draft(self):
        self.manager.factories["claude"] = self.manager.factories["codex"]
        first = self.chat()
        self.assertEqual(self.sidebar.state["chat_agent"], "codex")
        self.sidebar.set_draft("Plan my trip")
        self.sidebar.switch_agent("claude")
        second = self.sidebar.state["task_id"]
        self.assertNotEqual(second, first)
        self.assertEqual(self.sidebar.state["chat_agent"], "claude")
        # Its model is shown while it starts (the message box keeps its
        # shape), and can be changed once it is ready.
        self.assertTrue(self.sidebar.state["chat_models"])
        self.assertFalse(self.sidebar.state["chat_model_ready"])
        self.assertEqual(self.sidebar._new_agent, "claude")  # New chats too.
        self.assertEqual(self.sidebar.draft, "Plan my trip")  # It came along.
        # Nothing was sent in the first: it closed rather than lingering.
        self.assertNotIn(first, self.manager.chats)
        self.assertEqual(self.sidebar.state["others_live"], 0)
        self.wait_for(lambda: self.manager.status(second) == "Claude Code ready")
        self.wait_for(lambda: self.sidebar.state["chat_model_ready"])
        self.send("Hello")
        self.complete(second)
        # A chat in use keeps going in the list while you start another.
        with patch.object(self.sidebar, "_ask_switch", return_value="fresh"):
            self.sidebar.switch_agent("codex")
        third = self.sidebar.state["task_id"]
        self.assertNotIn(third, (first, second))
        self.assertIn(second, self.manager.chats)
        self.assertEqual(self.sidebar.state["others_live"], 1)
        self.assertEqual(self.sidebar.draft, "")
        # The same agent, or a chat Steed does not run, changes nothing.
        self.sidebar.switch_agent("codex")
        self.assertEqual(self.sidebar.state["task_id"], third)

    def test_after_switching_agent_typing_goes_to_its_message_box(self):
        # Round 10 (ai): switched to Codex and typed straight away while it
        # connected; the words went to the agent list by the message box,
        # which still had the keyboard, and were lost.
        self.manager.factories["claude"] = self.manager.factories["codex"]
        self.chat()
        with patch.object(self.sidebar, "focus_composer") as focused:
            self.sidebar.switch_agent("claude")  # Nothing said yet: no question.
            focused.assert_called_once_with()
            second = self.sidebar.state["task_id"]
            self.wait_for(lambda: self.manager.status(second) == "Claude Code ready")
            self.send("Hello")
            self.complete(second)
            # Cancelled: nothing new to type in; the list keeps the keyboard.
            with patch.object(self.sidebar, "_ask_switch", return_value=None):
                self.sidebar.switch_agent("codex")
            self.assertEqual(focused.call_count, 1)
            # Past the question Steed asks, in the new chat.
            with patch.object(self.sidebar, "_ask_switch", return_value="carry"):
                self.sidebar.switch_agent("codex")
            self.assertEqual(focused.call_count, 2)
            self.assertNotEqual(self.sidebar.state["task_id"], second)

    def test_switching_agent_asks_first_and_can_carry_the_conversation(self):
        self.manager.factories["claude"] = self.manager.factories["codex"]
        first = self.chat()
        self.send("Plan a trip to Oslo")
        self.complete(first)
        said = [m["text"] for m in self.messages(first) if m["role"] == "agent"]
        # Cancel: nothing changes, and the list shows Codex again.
        with patch.object(self.sidebar, "_ask_switch", return_value=None) as asked:
            self.sidebar.switch_agent("claude")
        asked.assert_called_once_with(first, "claude")
        self.assertEqual(self.sidebar.state["task_id"], first)
        self.assertEqual(self.sidebar.state["chat_agent"], "codex")
        self.assertEqual(self.sidebar.state["switches_cancelled"], 1)
        self.assertEqual(self.sidebar._new_agent, "codex")
        self.assertEqual(set(self.manager.chats), {first})
        # Continue this conversation: a new chat with Claude Code, and what
        # was said goes with your first message there (once).
        with patch.object(self.sidebar, "_ask_switch", return_value="carry"):
            self.sidebar.switch_agent("claude")
        second = self.sidebar.state["task_id"]
        self.assertNotEqual(second, first)
        self.assertEqual(self.sidebar.state["chat_agent"], "claude")
        self.assertEqual(self.sidebar.state["carried"], "Codex")
        self.assertIn(first, self.manager.chats)  # It keeps going in the list.
        self.wait_for(lambda: self.manager.status(second) == "Claude Code ready")
        self.send("And a cheaper hotel?")
        sent = self.messages(second)[0]["text"]
        self.assertTrue(
            sent.startswith(
                "And a cheaper hotel?\n\n[Earlier conversation: with Codex]\n"
            ),
            sent[:200],
        )
        self.assertIn("You: Plan a trip to Oslo", sent)
        self.assertIn(f"Codex: {said[0].strip()}", sent)
        self.assertIsNone(self.sidebar.state["carried"])
        self.complete(second)
        self.send("Thanks")
        self.assertEqual(self.messages(second)[-1]["text"], "Thanks")
        self.complete(second, 2)
        # Start fresh: a new chat with nothing carried.
        with patch.object(self.sidebar, "_ask_switch", return_value="fresh"):
            self.sidebar.switch_agent("codex")
        self.assertNotIn(self.sidebar.state["task_id"], (first, second))
        self.assertIsNone(self.sidebar.state["carried"])

    def test_switching_from_a_chat_that_never_answered_takes_the_question(self):
        # Round 11 (power): Codex never answered. Switching to Claude Code
        # hit "Steed runs two chats at once", so another chat had to be
        # closed first, and "Continue this conversation" carried the old
        # chat only as background: the question had to be typed again.
        from PyQt6.QtCore import QUrl

        from browser.surfaces.prompts import MessageBox

        self.manager.factories["claude"] = self.manager.factories["codex"]
        waiting = self.chat()
        self.send("Plan a trip")
        self.complete(waiting)
        stuck = self.chat("hang")
        page = SimpleNamespace(
            url=lambda: QUrl("https://shop.example/kettle"), title=lambda: "Kettles"
        )
        from PyQt6.QtWidgets import QWidget

        window = QWidget()
        self.addCleanup(window.deleteLater)
        window.tabs = [page]
        self.sidebar.browser_window = window
        self.service.send_message(
            stuck,
            "Summarise this page in two sentences\n\n[This page: Kettles — "
            "https://shop.example/kettle]\nSteel kettles last longest.",
        )
        self.wait_for(lambda: self.manager.chats[stuck]["current"] is not None)
        self.sidebar.refresh()
        self.assertTrue(self.manager.full(self.sidebar))
        shown = []

        def answer(box):
            shown.append(box.text())
            box.defaultButton().click()  # Continue this conversation.
            return 0

        with (
            patch.object(MessageBox, "exec", answer),
            patch.object(self.sidebar, "_choose_chat_to_end") as close_another,
        ):
            self.sidebar.switch_agent("claude")
        self.assertEqual(
            shown,
            [
                "Claude Code starts a new chat. Continuing puts your question "
                "Codex hasn't answered in its message box, to send again. Your "
                "chat with Codex stops and closes to make room (it stays in "
                "Chats)."
            ],
        )
        # No other chat to close: the one replaced made room.
        close_another.assert_not_called()
        new = self.sidebar.state["task_id"]
        self.assertNotIn(new, (waiting, stuck))
        self.assertEqual(set(self.manager.chats), {waiting, new})
        self.assertEqual(self.service.store.get(stuck).status, "interrupted")
        # The question waits in the new chat's box, with its page attached
        # (sent as yours: no second prompt to read it), not as background.
        self.assertEqual(self.sidebar.draft, "Summarise this page in two sentences")
        self.assertEqual(self.sidebar._attached[new], [page])
        self.assertFalse(self.sidebar.draft_prepared())  # Enter sends it.
        self.assertIsNone(self.sidebar.state["carried"])  # Nothing else said.

    def test_the_switch_question_is_short_and_answered_from_the_keyboard(self):
        from browser.surfaces.prompts import MessageBox

        self.manager.factories["claude"] = self.manager.factories["codex"]
        first = self.chat()
        self.send("Plan a trip")
        self.complete(first)
        shown = []

        def answer(box):
            shown.append(
                (
                    box.windowTitle(),
                    box.text(),
                    [b.text() for b in box.buttons()],
                    box.defaultButton().text(),
                    box.escapeButton().text(),
                )
            )
            box.escapeButton().click()
            return 0

        with patch.object(MessageBox, "exec", answer):
            self.sidebar.switch_agent("claude")
        self.assertEqual(
            shown,
            [
                (
                    "Switch to Claude Code?",
                    "Claude Code starts a new chat. Your chat with Codex keeps "
                    "going in Chats.",
                    [
                        "Continue this conversation with Claude Code",
                        "Start fresh",
                        "Cancel",
                    ],
                    "Continue this conversation with Claude Code",
                    "Cancel",
                )
            ],
        )
        self.assertEqual(self.sidebar.state["task_id"], first)

    def test_a_chat_belongs_to_the_profile_it_started_in(self):
        from types import SimpleNamespace as Window

        self.sidebar.browser_window = Window(
            profile_manager=Window(current_profile_name="work")
        )
        self.sidebar.start_chat()
        first = self.sidebar.state["task_id"]
        self.assertEqual(self.service.store.chat_profile(first), "work")
        # Named outright (a session continued from another window's dialog),
        # or carried on from a closed chat: that profile, never incognito's.
        named = self.manager.new_chat(profile="global")
        self.assertEqual(self.service.store.chat_profile(named), "global")
        private = self.manager.new_chat(profile="search")
        self.assertIsNone(self.service.store.chat_profile(private))
        self.assertEqual(
            self.service.store.chat_profiles(), {first: "work", named: "global"}
        )

    def test_trusted_model_choice_is_scoped_to_this_chat(self):
        self.sidebar.set_model("gpt-5.4")
        self.sidebar.start_chat()
        task = next(iter(self.manager.chats))
        self.wait_for(lambda: self.manager.status(task) == "Codex ready")
        self.assertEqual(self.drivers[-1].model, "gpt-5.4")
        self.assertIn(
            "synthetic-runtime-model", self.sidebar.state["activity"]["model"]
        )
        self.assertNotIn("gpt-5.4", self.sidebar.state["activity"]["model"])
        self.sidebar.set_model(None)
        self.assertEqual(self.drivers[-1].model, "gpt-5.4")
        self.assertIn(
            "synthetic-runtime-model", self.sidebar.state["activity"]["model"]
        )
        with self.assertRaises(ValueError):
            self.manager.new_chat(model="invalid model/argument")
        self.assertEqual(len(self.service.store.list_tasks()), 1)

    def test_unreported_or_invalid_model_is_never_inferred_from_selection(self):
        for mode in ("model-unreported", "model-invalid"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                # Nothing is shown rather than a guess from the selection.
                self.assertEqual(self.sidebar.state["activity"]["model"], "")
                self.send("Still connected")
                self.complete(task)
                self.assertIn(task, self.manager.chats)
                self.assertEqual(self.service.store.grants(task), [])
                self.service.cancel_task(task)

    def test_runtime_model_reroute_and_early_notification_are_visible(self):
        for mode in ("model-rerouted", "model-rerouted-early"):
            with self.subTest(mode=mode):
                task = self.chat(mode)
                self.send("Synthetic turn")
                self.complete(task)
                self.assertEqual(
                    self.manager.model_info(task)["model"], "synthetic-rerouted-model"
                )
                self.assertIn(
                    "rerouted this turn", self.sidebar.state["activity"]["model"]
                )
                self.assertIn(
                    "synthetic-runtime-model", self.sidebar.state["activity"]["model"]
                )
                self.service.cancel_task(task)
                self.assertIn("last reported", self.sidebar.state["activity"]["model"])

    def test_foreign_model_reroute_cannot_change_the_selected_chat(self):
        task = self.chat("model-foreign-reroute")
        self.send("Owned turn")
        self.complete(task)
        self.assertEqual(
            self.manager.model_info(task)["model"], "synthetic-runtime-model"
        )
        self.assertNotIn("rerouted", self.sidebar.state["activity"]["model"])

    def test_invalid_reroute_marks_the_model_unknown_and_keeps_chat_connected(self):
        task = self.chat("model-invalid-reroute")
        self.send("Synthetic turn")
        self.complete(task)
        self.assertIsNone(self.manager.model_info(task))
        self.assertEqual(self.sidebar.state["activity"]["model"], "")
        self.assertIn(task, self.manager.chats)

    def test_new_turn_does_not_inherit_the_previous_turns_reroute(self):
        task = self.chat("model-rerouted-once")
        self.send("Rerouted turn")
        self.complete(task)
        self.assertIn(
            "synthetic-rerouted-model", self.sidebar.state["activity"]["model"]
        )
        self.send("Normal next turn")
        self.complete(task, 2)
        self.assertEqual(self.manager.model_info(task)["source"], "thread")
        self.assertIn(
            "synthetic-runtime-model", self.sidebar.state["activity"]["model"]
        )
        self.assertNotIn("rerouted", self.sidebar.state["activity"]["model"])

    def test_model_reports_remain_scoped_when_switching_conversations(self):
        first = self.chat("model-rerouted")
        self.send("First")
        self.complete(first)
        second = self.chat()
        self.assertNotIn(
            "synthetic-rerouted-model", self.sidebar.state["activity"]["model"]
        )
        self.sidebar.select_task(first)
        self.assertIn(
            "synthetic-rerouted-model", self.sidebar.state["activity"]["model"]
        )
        self.assertEqual(self.manager.model_info(second)["source"], "thread")
