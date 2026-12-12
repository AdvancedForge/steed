"""Keep one chat ready (Settings → Agents → New chats, off by default): after
a reply, when there is room, one chat starts out of sight, so the next new
chat doesn't wait for its agent to connect; nobody sees it until a window
takes it, and unused it stops after the idle time, leaving nothing listed."""

import time
import unittest
from unittest.mock import patch

from settings import test_html_settings as settings

from agents.providers import test_agent_providers as fixture
from agents.tasks.task_service_support import TaskServiceFixture
from browser.agents.chat import new_chat_settings
from browser.agents.providers import agent_providers


class Config(dict):
    def set(self, key, value):
        self[key] = value


class KeepOneChatReadyTests(unittest.TestCase):
    setUpClass = classmethod(TaskServiceFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskServiceFixture.tearDownClass.__func__)
    wait_for = fixture.AgentProviderTests.wait_for
    setUp = fixture.AgentProviderTests.setUp
    tearDown = fixture.AgentProviderTests.tearDown
    chat = fixture.AgentProviderTests.chat
    send = fixture.AgentProviderTests.send
    complete = fixture.AgentProviderTests.complete
    messages = fixture.AgentProviderTests.messages

    def configure(self, **values):
        self.config = Config(new_chat_agent="codex", **values)
        self.manager.registry.config = self.config

    def listed(self):
        self.sidebar.refresh()
        return [choice["id"] for choice in self.sidebar._choices]

    def test_off_by_default_no_chat_waits_out_of_sight(self):
        self.configure()
        task = self.chat()
        self.send("Hello")
        self.complete(task)
        for _ in range(20):
            self.app.processEvents()
        self.assertEqual(set(self.manager.chats), {task})
        self.assertEqual(self.manager.spares, set())
        state = new_chat_settings.keep_ready_state(self.config, self.manager)
        self.assertFalse(state["value"])
        self.assertIn("it holds about 500 MB", state["note"])
        self.assertIn("1-3 second wait", state["more"])

    def test_a_chat_gets_ready_after_a_reply_and_the_next_new_chat_takes_it(self):
        self.configure(agent_keep_ready=True)
        first = self.chat()
        self.send("Hello")
        self.complete(first)
        self.wait_for(lambda: self.manager.ready() is not None)
        ready = self.manager.ready()
        self.wait_for(lambda: self.manager.status(ready) == "Codex ready")
        # Out of sight: not in the chat list, and only one at a time.
        self.assertNotIn(ready, self.listed())
        self.assertIn(first, self.listed())
        self.manager._keep_one_ready()
        self.assertEqual(len(self.manager.chats), 2)
        self.assertEqual(
            self.service.store.recent_events(ready, kinds=("chat.spare",))[0].kind,
            "chat.spare",
        )
        # Settings says what it holds now.
        with patch.object(agent_providers, "tree_mb", return_value=512):
            note = new_chat_settings.keep_ready_state(self.config, self.manager)
        self.assertEqual(note["note"], "One chat is ready, holding 512 MB of memory.")
        self.assertIn("it stops after 10 minutes", note["more"])
        # A new chat (Ask Agent on another page): that one, already connected.
        drivers = len(self.drivers)
        started = time.monotonic()
        task = self.sidebar.start_chat()
        self.assertEqual(task, ready)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(len(self.drivers), drivers)
        self.assertNotIn(task, self.manager.spares)
        self.assertIn(task, self.listed())
        self.send("Next question")
        self.complete(task)
        self.assertEqual(self.messages(task)[0]["text"], "Next question")

    def test_unused_it_stops_after_the_idle_time_and_leaves_nothing_listed(self):
        self.configure(agent_keep_ready=True)
        first = self.chat()
        self.send("Hello")
        self.complete(first)
        self.wait_for(lambda: self.manager.ready() is not None)
        ready = self.manager.ready()
        self.wait_for(lambda: self.manager.status(ready) == "Codex ready")
        self.manager.chats[ready]["used_at"] = time.time() - 11 * 60
        self.manager.reported[ready] = time.time() - 11 * 60
        self.manager._rest_idle()
        self.assertNotIn(ready, self.manager.chats)
        self.assertIn(first, self.manager.chats)  # Used lately: it keeps running.
        self.assertNotIn(ready, self.manager.rested)
        self.assertEqual(self.service.store.get(ready).status, "cancelled")
        self.assertNotIn(ready, self.listed())
        self.assertIsNone(self.manager.ready())

    def test_only_when_there_is_room(self):
        self.configure(agent_keep_ready=True)
        first = self.chat()
        with patch.object(agent_providers, "memory_free_mb", return_value=1500):
            self.send("Hello")
            self.complete(first)
            for _ in range(20):
                self.app.processEvents()
            self.assertIsNone(self.manager.ready())
        state = new_chat_settings.keep_ready_state(self.config, self.manager)
        self.assertTrue(state["value"])
        self.assertIn("when there is room", state["note"])
        # Two chats going, the most Steed runs: none kept ready either.
        second = self.chat()
        self.manager._keep_one_ready()
        self.assertEqual(set(self.manager.chats), {first, second})
        # Settings turns it on and off.
        new_chat_settings.choose(self.config, self.manager, "keep_ready", "off")
        self.assertFalse(self.config["agent_keep_ready"])
        with self.assertRaises(ValueError):
            new_chat_settings.choose(self.config, self.manager, "keep_ready", "yes")


class KeepReadySettingsTests(unittest.TestCase):
    setUpClass = classmethod(settings.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(settings.HtmlSettingsTests.tearDownClass.__func__)
    setUp = settings.HtmlSettingsTests.setUp
    tearDown = settings.HtmlSettingsTests.tearDown
    wait_for = settings.HtmlSettingsTests.wait_for
    loaded = settings.HtmlSettingsTests.loaded
    value = settings.HtmlSettingsTests.value

    def test_new_chats_card_turns_it_on_and_says_the_memory_it_costs(self):
        window, dialog = self.loaded(section="agents")
        note = "$('new_chat_ready_note').textContent"
        self.assertFalse(self.value(dialog, "$('new_chat_ready').checked"))
        self.assertIn("it holds about 500 MB", self.value(dialog, note))
        self.value(dialog, "$('new_chat_ready').click(); true")
        self.wait_for(lambda: window.config.get("agent_keep_ready") is True)
        self.wait_for(lambda: "when there is room" in self.value(dialog, note))
        self.assertTrue(self.value(dialog, "$('new_chat_ready').checked"))
        self.value(dialog, "$('new_chat_ready').click(); true")
        self.wait_for(lambda: window.config.get("agent_keep_ready") is False)


if __name__ == "__main__":
    unittest.main()
