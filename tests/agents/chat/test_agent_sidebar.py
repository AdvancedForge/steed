"""Sidebar interaction leaves page authority and task lifecycle explicit."""

import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import repo
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from agents.chat.agent_sidebar_support import AgentSidebarFixture
from browser.agents.approvals.task_dialog import TaskDialog
from browser.agents.providers.codex_provider import CodexProvider
from browser.window.browser_window import BrowserWindow


class AgentSidebarTests(AgentSidebarFixture, unittest.TestCase):
    def test_the_close_button_closes_the_sidebar_in_incognito(self):
        window, sidebar = self.sidebar()
        window.toggle_incognito()
        self.app.processEvents()
        self.assertTrue(sidebar._private)
        window._show_agent_panel()
        self.app.processEvents()
        self.assertTrue(sidebar.isVisible())
        sidebar._on_command({"action": "hide_sidebar", "context": sidebar._context})
        self.app.processEvents()
        self.assertFalse(sidebar.isVisible())

    def test_no_agent_hints_where_agents_are_off(self):
        # Incognito showed "Start a chat" over "Agent chats are off", and
        # tips about @ and Ask agent (the walk after round 20).
        from browser.window import tips

        window, sidebar = self.sidebar()
        window.toggle_incognito()
        window._show_agent_panel()
        self.app.processEvents()
        self.wait_for(lambda: sidebar.surface.ready)
        found = []

        def shown():
            found.clear()
            sidebar.surface.page.runJavaScript(
                "[!document.getElementById('welcome-title').hidden,"
                " !document.getElementById('welcome-off').hidden]",
                found.append,
            )
            self.wait_for(lambda: found)
            return found[0]

        self.wait_for(lambda: shown() == [False, True])
        with patch.dict("os.environ", {"STEED_NO_TIPS": ""}):
            for key in tips.AGENT_TIPS:
                self.assertIsNone(tips.offer(window, key, window.address_bar))
            self.assertIsNotNone(tips.offer(window, "dictation", bar=True))
        window.toggle_incognito()
        self.app.processEvents()
        self.wait_for(lambda: shown() == [True, False])

    def test_a_coding_agent_from_welcome_sets_up_the_sidebar_in_plain_words(self):
        from PyQt6.QtCore import QUrl

        from browser.agents.chat.agent_sessions import AcpAgentsDialog
        from browser.agents.chat.coding_agent import CodingAgentDialog

        window, sidebar = self.sidebar()
        welcome = window._new_tab(url="steed:welcome", return_tab=True)
        self.wait_for(lambda: welcome.url().scheme() == "steed")
        # Only Claude Code here: chosen at once, no dialog about protocols.
        with patch.object(
            sidebar, "_agent_choices", return_value=[("claude", "Claude Code")]
        ):
            window._start_page_action(
                welcome, QUrl("steed://action/assistant?kind=coding")
            )
            self.assertEqual(sidebar._new_agent, "claude")
        self.assertFalse(
            [h for h in window._html_dialogs if isinstance(h.source, AcpAgentsDialog)]
        )
        # Both: a short choice, with another agent one link away.
        with patch.object(
            sidebar,
            "_agent_choices",
            return_value=[("codex", "Codex"), ("claude", "Claude Code")],
        ):
            dialog = sidebar.choose_coding_agent()
            self.assertIsInstance(dialog, CodingAgentDialog)
            self.assertEqual(list(dialog.cards), ["codex", "claude"])
            dialog.cards["codex"].click()
            self.assertEqual(sidebar._new_agent, "codex")
            dialog = sidebar.choose_coding_agent()
            dialog.another.click()
        other = next(
            h.source
            for h in window._html_dialogs
            if isinstance(h.source, AcpAgentsDialog)
        )
        self.assertEqual(other.windowTitle(), "Another agent")
        texts = [label.text() for label in other.findChildren(QLabel)]
        self.assertTrue(
            texts[0].startswith(
                "Add an agent that runs on this computer: its name and the "
                "command that starts it."
            )
        )
        other.reject()

    def test_each_agents_model_is_chosen_here_and_remembered(self):
        from unittest.mock import patch

        from browser.agents.chat.agent_sidebar import OTHER_MODEL
        from browser.agents.providers import agent_models

        window, sidebar = self.sidebar()
        with patch.object(
            sidebar,
            "_agent_choices",
            return_value=[("codex", "Codex"), ("claude", "Claude Code")],
        ):
            agent_models.remember_list(
                window.config,
                "codex",
                [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.2-astra", "GPT-6.2-Astra")],
                "gpt-6.2-sol",
            )
            sidebar._publish()
            codex = next(a for a in sidebar.state["agents"] if a["id"] == "codex")
            # The default once, as the default; names written one way.
            self.assertEqual(
                codex["models"],
                [
                    ["", "GPT-6.2 Sol (default)"],
                    ["gpt-6.2-astra", "GPT-6.2 Astra"],
                    [OTHER_MODEL, "Other model…"],
                ],
            )
            sidebar.set_model("gpt-6.2-astra")
            self.assertEqual(sidebar._new_model, "gpt-6.2-astra")
            self.assertEqual(
                agent_models.chosen(window.config, "codex"), "gpt-6.2-astra"
            )
            sidebar.set_model("not-in-the-list")  # Only listed ones, or typed.
            self.assertEqual(sidebar._new_model, "gpt-6.2-astra")
            # Back to the agent's own default, as the Model list sends it.
            sidebar._on_command(
                {"action": "model", "context": sidebar._context, "value": ""}
            )
            self.assertIsNone(sidebar._new_model)
            self.assertIsNone(agent_models.chosen(window.config, "codex"))
            sidebar.set_model("gpt-6.2-astra")
            sidebar.set_agent("claude")
            self.assertIsNone(sidebar._new_model)
            with patch(
                "browser.surfaces.prompts.InputDialog.getText",
                return_value=("claude-opus-5-5", True),
            ):
                sidebar.set_model(OTHER_MODEL)
            self.assertEqual(sidebar._new_model, "claude-opus-5-5")
            claude = next(a for a in sidebar.state["agents"] if a["id"] == "claude")
            self.assertIn(["claude-opus-5-5", "claude-opus-5-5"], claude["models"])
            with patch(
                "browser.surfaces.prompts.InputDialog.getText",
                return_value=("bad name!", True),
            ):
                sidebar.set_model(OTHER_MODEL)
            self.assertIn("letters, digits", sidebar.state["error"])
            sidebar.set_agent("codex")  # Back: its own remembered model.
            self.assertEqual(sidebar._new_model, "gpt-6.2-astra")

    def test_the_running_model_is_named_as_the_model_list_names_it(self):
        from browser.agents.providers import agent_models

        window, sidebar = self.sidebar()
        self.connect_task(sidebar)
        providers = window.profile_manager.registry.agent_providers
        agent_models.remember_list(
            window.config, "codex", [("gpt-6.1-terra", "GPT-6.1 Terra")], None
        )
        report = {
            "model": "gpt-6.1-terra",
            "provider": "openai",
            "live": True,
            "source": "thread",
        }
        with (
            patch.object(sidebar, "chat_agent", return_value="codex"),
            patch.object(providers, "model_info", return_value=report, create=True),
        ):
            sidebar.refresh()
        # Round 9: "Model: gpt-6.1-terra" above a model list saying
        # "GPT-6.1 Terra".
        self.assertEqual(
            sidebar.state["activity"]["model"], "Model: GPT-6.1 Terra · openai"
        )

    def test_a_chat_back_on_its_default_shows_the_default_once(self):
        # Codex and ACP agents go back to their default by its name: the
        # chip shows the default's entry, not the name again beside it.
        from browser.agents.providers import agent_models

        window, sidebar = self.sidebar()
        self.connect_task(sidebar)
        providers = window.profile_manager.registry.agent_providers
        agent_models.remember_list(
            window.config,
            "codex",
            [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.2-astra", "GPT-6.2-Astra")],
            "gpt-6.2-sol",
        )
        with (
            patch.object(sidebar, "chat_agent", return_value="codex"),
            patch.object(
                providers, "chat_model", return_value="gpt-6.2-sol", create=True
            ),
        ):
            sidebar.refresh()
        self.assertEqual(sidebar.state["chat_model"], "")
        self.assertEqual(
            sidebar.state["chat_models"],
            [["", "GPT-6.2 Sol (default)"], ["gpt-6.2-astra", "GPT-6.2 Astra"]],
        )

    def test_the_agent_for_new_chats_is_remembered_after_a_restart(self):
        from browser.agents.providers import agent_models
        from browser.config import Config

        choices = [("codex", "Codex"), ("claude", "Claude Code")]
        with patch(
            "browser.agents.providers.agent_providers.AgentProviders.agent_choices",
            return_value=choices,
        ):
            _, sidebar = self.sidebar()
            self.assertEqual(sidebar._new_agent, "codex")  # The first, untouched.
            # Welcome's Start: Claude Code with Sonnet.
            sidebar.set_agent("claude")
            sidebar.set_model("sonnet")
            # Both are saved for the next time Steed starts…
            saved = Config()
            self.assertEqual(saved.get("new_chat_agent"), "claude")
            self.assertEqual(agent_models.chosen(saved, "claude"), "sonnet")
            # …and a sidebar opened later starts with them.
            window, later = self.sidebar()
            self.assertEqual(later._new_agent, "claude")
            self.assertEqual(later._new_model, "sonnet")
            self.assertEqual(later.state["new_agent"], "claude")
            # Chosen in another window: this one follows.
            later.set_agent("codex")
            sidebar._publish()
            self.assertEqual(sidebar._new_agent, "codex")
            later.set_agent("claude")
            # A question naming another agent starts a chat with it, and
            # leaves the agent for new chats as you chose it.
            providers = window.profile_manager.registry.agent_providers
            with patch.object(providers, "new_chat", return_value="named") as new:
                window.agent_message("How fast?", agent="codex")
            self.assertEqual(new.call_args.kwargs["agent"], "codex")
            self.assertEqual(later._new_agent, "claude")
            self.assertEqual(window.config.get("new_chat_agent"), "claude")

    def test_a_page_the_agent_read_shows_in_the_chat_with_how_much(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "How fast can a horse run?")
        # What browser.read_tab keeps: how much of what it read, by request.
        self.service.tab_reading.requests[(task, "r1")] = {
            "title": "Horse – Wikipedia",
            "url": "https://en.example/Horse",
            "state": "answered",
        }
        for request, offset, length in (("r1", 0, 20000), ("r2", 20000, 19000)):
            self.service.store.record_event(
                task,
                "tab_read.answered",
                {
                    "request_id": request,
                    "offset": offset,
                    "length": length,
                    "total": 214503 if request == "r1" else 39000,
                },
            )
        sidebar.refresh()
        messages = sidebar.state["messages"]
        self.assertEqual(
            [(m["role"], m["text"]) for m in messages],
            [
                ("user", "How fast can a horse run?"),
                # In words, not characters (round 12, ai: "characters
                # 7,576–47,569 of 99,873; the page goes on").
                (
                    "note",
                    "The agent read the start of “Horse – Wikipedia” (a small part).",
                ),
                ("note", "The agent read the rest of the page."),
            ],
        )
        self.assertNotIn("sequence", messages[0])
        # One page read in parts, one after another: one line, not a line a
        # part (Codex read "Horse gait" in two and the chat said so twice).
        self.service.messages.post_user(task, "And the tölt?")
        for request in ("r3", "r4"):
            self.service.tab_reading.requests[(task, request)] = {
                "title": "Horse gait",
                "url": "https://en.example/Horse_gait",
                "state": "answered",
            }
        for request, offset, length in (("r3", 0, 19998), ("r4", 19998, 3662)):
            self.service.store.record_event(
                task,
                "tab_read.answered",
                {
                    "request_id": request,
                    "offset": offset,
                    "length": length,
                    "total": 23660,
                },
            )
        sidebar.refresh()
        self.assertEqual(
            [(m["role"], m["text"]) for m in sidebar.state["messages"]][3:],
            [
                ("user", "And the tölt?"),
                ("note", "The agent read “Horse gait” (the whole page)."),
            ],
        )
        # Further down a long page, after the part that went with a message:
        # how far it has got, as Codex read on through "Horse – Wikipedia".
        self.service.messages.post_user(task, "And their lifespan?")
        self.service.tab_reading.requests[(task, "r5")] = {
            "title": "Horse – Wikipedia",
            "url": "https://en.example/Horse",
            "state": "answered",
        }
        self.service.store.record_event(
            task,
            "tab_read.answered",
            {"request_id": "r5", "offset": 7575, "length": 39994, "total": 99873},
        )
        sidebar.refresh()
        self.assertEqual(
            sidebar.state["messages"][-1]["text"],
            "The agent read more of “Horse – Wikipedia” (about half so far).",
        )

    def test_pages_read_out_of_sight_show_in_the_chat(self):
        # Round 10 (ai): Codex read rei.com and two other sites in private
        # windows; the page in front got "Codex read … (the whole page)",
        # these got no line at all.
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Open the top 3 results")
        record = self.service.store.record_event
        for session, address in (("a", "https://:@www.rei.com"), ("b", "")):
            record(task, "session.open_requested", {"profile": "private"})
            record(task, "session.opened", {"session_id": session, "url": ""})
            if address:
                record(
                    task,
                    "session.navigation_requested",
                    {"session_id": session, "url": address},
                )
        record(
            task,
            "session.navigation_requested",
            {"session_id": "b", "url": "https://gearjunkie.com"},
        )
        # A tab you handed over is in front of you: no line for it.
        record(
            task,
            "session.live_adopted",
            {"session_id": "t", "url": "https://duckduckgo.com"},
        )
        for session in ("t", "a", "b", "a"):
            record(task, "page.inspected", {"session_id": session})
        sidebar.refresh()
        self.assertEqual(
            [(m["role"], m["text"]) for m in sidebar.state["messages"]],
            [
                ("user", "Open the top 3 results"),
                (
                    "note",
                    "The agent read rei.com and gearjunkie.com in its own windows.",
                ),
            ],
        )
        self.service.messages.post_user(task, "And REI's pick?")
        record(task, "page.inspected", {"session_id": "a"})
        sidebar.refresh()
        self.assertEqual(
            sidebar.state["messages"][-1]["text"],
            "The agent read rei.com in its own window.",
        )
        # Round 11 (ai): the line leads to the steps, to see which pages.
        self.assertTrue(sidebar.state["messages"][-1]["steps"])
        self.assertNotIn("steps", sidebar.state["messages"][0])
        with patch.object(sidebar, "open_details") as opened:
            sidebar._on_command({"action": "steps", "context": sidebar._context})
        opened.assert_called_once_with("Steps")

    def test_a_page_read_out_of_sight_is_said_as_it_starts(self):
        # Round 13 (ai): Codex opened a search result in its own window and
        # the chat said so only afterwards ("Codex read hikeseeker.com in a
        # private window", as it was called then). While the reply is under way, the line comes as
        # it starts: opening the window, then the site it reads.
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Open the top result")
        record = self.service.store.record_event
        lines = []
        with patch.object(sidebar, "_reply_under_way", return_value=True, create=True):
            record(task, "session.open_requested", {"profile": "private"})
            record(task, "session.opened", {"session_id": "p", "url": ""})
            sidebar.refresh()
            lines.append(sidebar.state["messages"][-1]["text"])
            record(
                task,
                "session.navigation_requested",
                {"session_id": "p", "url": "https://hikeseeker.com/trails"},
            )
            sidebar.refresh()
            lines.append(sidebar.state["messages"][-1]["text"])
            record(task, "page.inspected", {"session_id": "p"})
            sidebar.refresh()
            lines.append(sidebar.state["messages"][-1]["text"])
        self.assertEqual(
            lines,
            [
                "The agent is opening its own window…",
                "The agent is reading hikeseeker.com in its own window…",
                "The agent read hikeseeker.com in its own window.",
            ],
        )
        # One line throughout, which changes as it goes.
        self.assertEqual(
            len({m["id"] for m in sidebar.state["messages"] if m["role"] == "note"}),
            1,
        )
        # The reply ended before it read a site it went to: it opened it.
        self.service.messages.post_user(task, "And the second?")
        record(
            task,
            "session.navigation_requested",
            {"session_id": "p", "url": "https://trails.example"},
        )
        sidebar.refresh()
        self.assertEqual(
            sidebar.state["messages"][-1]["text"],
            "The agent opened trails.example in its own window.",
        )

    def test_pages_read_with_your_sign_ins_are_told_apart(self):
        # Round 21 left the notes calling an agent's own window "a private
        # window" (incognito's and the private profile's word since round
        # 20). Its own window is named as Settings names it, and a page it
        # opened in a profile of yours says so, not "a window of its own".
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.messages.post_user(task, "Check my orders")
        record = self.service.store.record_event
        for session, profile, address in (
            ("w", "existing:work", "https://shop.example/orders"),
            ("p", "private", "https://news.example"),
        ):
            record(task, "session.open_requested", {"profile": profile})
            record(task, "session.opened", {"session_id": session, "url": ""})
            record(
                task,
                "session.navigation_requested",
                {"session_id": session, "url": address},
            )
            record(task, "page.inspected", {"session_id": session})
            sidebar.refresh()
        self.assertEqual(
            sidebar.state["messages"][-1]["text"],
            "The agent read shop.example and news.example in its own windows, "
            "some with your sign-ins.",
        )
        self.service.messages.post_user(task, "And the invoice?")
        record(task, "page.inspected", {"session_id": "w"})
        sidebar.refresh()
        self.assertEqual(
            sidebar.state["messages"][-1]["text"],
            "The agent read shop.example in a window with your sign-ins.",
        )
        texts = " ".join(m["text"] for m in sidebar.state["messages"])
        self.assertNotIn("private", texts)

    def test_a_chat_shows_only_in_its_own_profiles_windows(self):
        work_window, work_sidebar = self.sidebar()
        work_window.profile_manager.switch_to_profile("work")
        self.wait_for(
            lambda: work_window.profile_manager.current_profile_name == "work"
        )
        _, global_sidebar = self.sidebar()
        # A chat started in the Work window belongs to Work…
        chat = self.command("task.create", objective="Claude Code: Plan a trip")
        self.service.store.record_event(
            chat.task_id, "chat.profile", {"profile": "work"}
        )
        self.service.external_connection(chat.task_id, True)
        # …and an outside agent's task to none: every window shows it.
        outside = self.command("task.create", objective="Outside agent")
        for sidebar in (work_sidebar, global_sidebar):
            sidebar.refresh()
        listed = lambda s: {c["id"] for c in s.state["tasks"]}  # noqa: E731
        self.assertEqual(listed(work_sidebar), {chat.task_id, outside.task_id})
        self.assertEqual(listed(global_sidebar), {outside.task_id})
        self.assertTrue(work_sidebar.owns(chat.task_id))
        self.assertFalse(global_sidebar.owns(chat.task_id))
        # The Global window can't open it (nor carry it on), however asked.
        global_sidebar.select_task(chat.task_id)
        self.assertIsNone(global_sidebar.state["task_id"])
        work_sidebar.select_task(chat.task_id)
        self.assertEqual(work_sidebar.state["task_id"], chat.task_id)
        # The Work window switched to Global: Work's chat leaves it.
        work_window.profile_manager.switch_to_profile("global")
        self.wait_for(
            lambda: work_window.profile_manager.current_profile_name == "global"
        )
        self.assertIsNone(work_sidebar.state["task_id"])
        self.assertEqual(listed(work_sidebar), {outside.task_id})

    def test_first_open_is_available_without_a_conversation_or_grants(self):
        _, sidebar = self.sidebar()
        self.assertTrue(sidebar.state["available"])
        self.assertFalse(sidebar.state["usable"])
        self.assertEqual(sidebar.state["messages"], [])
        self.assertEqual(sidebar.state["pending"], 0)
        self.assertTrue(sidebar.state["can_library"])

    def test_connected_chat_keeps_its_draft_local(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.assertTrue(sidebar.state["usable"])
        sidebar.set_draft("Draft stays local")
        self.assertEqual(sidebar.draft, "Draft stays local")
        self.assertEqual(self.service.store.grants(task), [])
        self.assertTrue(sidebar.state["active"])

    def test_pending_permissions_stay_visible_with_options_collapsed(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.command("grant.request", task_id=task, scope={"actions": ["artifact"]})
        self.assertEqual(sidebar.state["pending"], 1)
        sidebar.open_details("Permissions")
        dialog = sidebar.findChildren(TaskDialog)[-1]
        self.assertEqual(dialog.selection()[0].task_id, task)
        self.assertEqual(
            dialog.panels.tabText(dialog.panels.currentIndex()), "Permissions"
        )
        dialog.close()

    def test_pending_agent_questions_follow_conversation_selection(self):
        _, sidebar = self.sidebar()
        first = self.connect_task(sidebar, "Needs an answer")
        second = self.connect_task(sidebar, "No question")
        provider = SimpleNamespace(
            chats={first: {"requests": {"question": {}}}},
            can_send=lambda task: True,
            status=lambda task: "",
        )
        with patch.object(sidebar, "providers", provider):
            sidebar.refresh()
            self.assertEqual(sidebar.state["requests"], 0)
            sidebar.select_task(first)
            self.assertEqual(sidebar.state["requests"], 1)
            sidebar.select_task(second)
            self.assertEqual(sidebar.state["requests"], 0)

    def test_light_dark_sections_and_speaker_headers_preserve_plain_text(self):
        window, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.send_message(task, "Hello 🌍")
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="styled",
            text="<b>Literal reply</b>",
        )
        self.assertIn("<b>Literal reply</b>", sidebar.transcript_text)
        self.assertEqual(len(sidebar.state["messages"]), 2)
        self.assertIn("External agent connected", sidebar.state["activity"]["title"])
        self.assertFalse(sidebar.state["activity"]["busy"])
        self.assertFalse(sidebar.state["dark"])
        window.config.dark_mode = True
        window.apply_dark_mode()
        self.assertTrue(sidebar.state["dark"])
        self.assertEqual(len(sidebar.state["messages"]), 2)
        self.assertEqual(self.service.store.grants(task), [])
        sidebar.set_private(True)
        self.assertFalse(sidebar.state["usable"])
        self.assertEqual(sidebar.transcript_text, "")

    def test_a_message_sent_once_its_chat_connects_leaves_no_draft_behind(self):
        window, sidebar = self.sidebar()
        shown = self.connect_task(sidebar, "The chat you went back to")
        starting = self.command("task.create", objective="A new chat").task_id
        sidebar.refresh()
        sidebar.select_task(starting)
        sidebar.set_draft("Summarise my tabs")  # Held here while it connects.
        window._send_when_ready(starting, "Summarise my tabs")
        sidebar.select_task(shown)  # You went back to the other chat.
        self.service.external_connection(starting, True)
        self.wait_for(
            lambda: (
                [m["text"] for m in self.service.messages.read(starting)["messages"]]
                == ["Summarise my tabs"]
            )
        )
        self.assertEqual(sidebar.draft_of(starting), "")
        sidebar.select_task(starting)
        self.assertEqual(sidebar.state["draft"], "")

    def test_a_question_for_a_new_chat_shows_as_sent_while_it_connects(self):
        # Round 13 (ai): an "@" question put a new chat on "Connecting to
        # Codex…" with the question sitting in the message box, as if nothing
        # had happened. It shows at once as your message, sending, and goes
        # once the chat is connected; what you had typed stays in the box.
        window, sidebar = self.sidebar()
        starting = self.command("task.create", objective="Codex conversation").task_id
        sidebar.refresh()
        sidebar.select_task(starting)
        sidebar.set_draft("Half a thought")
        providers = self.registry.agent_providers
        with (
            patch.object(sidebar, "start_chat", return_value=starting),
            patch.object(providers, "hold") as hold,
            patch.object(window, "_chat_about", return_value=False),
        ):
            task = window.agent_message(
                "What does this PDF say?", send=True, new_chat=True
            )
        self.assertEqual(task, starting)
        hold.assert_called_once_with(starting)
        self.assertEqual(sidebar.state["held"], "What does this PDF say?")
        self.assertEqual(sidebar.draft, "Half a thought")
        self.assertEqual(self.service.messages.read(starting)["messages"], [])
        self.service.external_connection(starting, True)
        self.wait_for(
            lambda: (
                [m["text"] for m in self.service.messages.read(starting)["messages"]]
                == ["What does this PDF say?"]
            )
        )
        self.assertEqual(sidebar.draft, "Half a thought")
        self.assertIsNone(sidebar.state["held"])

    def test_two_messages_for_new_chats_each_get_their_own(self):
        window, sidebar = self.sidebar()
        providers = self.registry.agent_providers
        providers.factory = lambda parent: CodexProvider(
            parent,
            command=[
                sys.executable,
                str(repo.FIXTURES / "fake_codex_server.py"),
                "normal",
            ],
        )
        # Routines at once, each a new chat, while the chats still connect.
        first = window.agent_message("First routine", send=True, new_chat=True)
        second = window.agent_message("Second routine", send=True, new_chat=True)
        self.assertNotEqual(first, second)
        # Two chats going: a message waiting in one keeps it from closing.
        self.assertIsNone(
            window.agent_message("Third routine", send=True, new_chat=True)
        )
        self.assertIn("two chats going", sidebar.state["error"])

        def sent(task):
            messages = self.service.messages.read(task)["messages"]
            return [m["text"] for m in messages if m["role"] == "user"]

        self.wait_for(lambda: sent(first) and sent(second))
        self.assertEqual(sent(first), ["First routine"])
        self.assertEqual(sent(second), ["Second routine"])
        self.assertEqual(sidebar.draft_of(first), "")
        self.assertEqual(sidebar.draft_of(second), "")

    def test_paused_agents_read_paused_not_ready(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        ready = {"state": "ready", "queued": 0, "agent": "Codex"}
        with patch.object(sidebar.providers, "activity", return_value=ready):
            sidebar.refresh()
            self.assertEqual(sidebar.state["activity"]["title"], "Codex is ready")
            self.assertEqual(sidebar.state["connection"]["label"], "Connected")
            sidebar.set_agents_paused(True)
            self.assertTrue(sidebar.state["paused"])
            self.assertEqual(sidebar.state["activity"]["title"], "Codex is paused")
            self.assertIn("until you resume", sidebar.state["activity"]["hint"])
            self.assertEqual(
                sidebar.state["connection"],
                {"state": "paused", "label": "Paused", "tone": "warning"},
            )
            self.assertTrue(sidebar.state["status"].startswith("Paused"))
            sidebar.set_agents_paused(False)
            self.assertEqual(sidebar.state["activity"]["title"], "Codex is ready")
            self.assertEqual(sidebar.state["connection"]["label"], "Connected")
        self.assertIn(task, self.service.external_tasks)

    def test_managed_codex_chat_is_shared_and_access_toggle_leaves_it(self):
        first_window, first = self.sidebar()
        second_window, second = self.sidebar()
        providers = self.registry.agent_providers
        self.assertEqual(providers.chats, {})
        self.assertIsNone(self.registry.agent_gateway)
        providers.factory = lambda parent: CodexProvider(
            parent,
            command=[
                sys.executable,
                str(repo.FIXTURES / "fake_codex_server.py"),
                "normal",
            ],
        )
        first.start_chat()
        task = next(iter(providers.chats))
        self.wait_for(lambda: providers.status(task) == "Codex ready")
        second.select_task(task)
        first.set_draft("First window")
        first.send_message()
        second.set_draft("Second window")
        second.send_message()
        self.wait_for(
            lambda: "Synthetic reply: Second window" in second.transcript_text
        )
        self.assertIn("Synthetic reply: Second window", first.transcript_text)
        self.assertEqual(self.service.store.grants(task), [])
        first_window.close()
        self.assertIn(task, providers.chats)
        self.assertTrue(second.state["active"])
        # The chat connects with its own credential: it doesn't turn on local
        # agent access for outside agents, nor publish the shared token.
        gateway = self.registry.agent_gateway
        self.assertIsNotNone(gateway)
        self.assertEqual(
            second_window.agent_access_action.text(), "Enable local agent access"
        )
        self.assertFalse(gateway.discovery.exists())
        # Turning it on lets outside agents in; the chat goes on as it was.
        second_window.agent_access_action.trigger()
        self.assertEqual(
            second_window.agent_access_action.text(), "Turn off local agent access"
        )
        self.assertIs(self.registry.agent_gateway, gateway)
        self.assertTrue(gateway.discovery.exists())
        self.assertIn(task, providers.chats)
        self.assertTrue(second.state["active"])
        # Turning it off stops outside agents; the chat, Steed's own, goes on
        # (round 18, ai: it was closed too, "Chat closed").
        second_window.agent_access_action.trigger()
        self.assertEqual(
            second_window.agent_access_action.text(), "Enable local agent access"
        )
        self.assertIs(self.registry.agent_gateway, gateway)
        self.assertFalse(gateway.discovery.exists())
        self.assertIn(task, providers.chats)
        second.set_draft("Still there?")
        second.send_message()
        self.wait_for(lambda: "Synthetic reply: Still there?" in second.transcript_text)
        self.assertEqual(self.service.store.get(task).status, "created")
        self.assertTrue(second.state["active"])

    def test_send_and_stream_are_plain_text_without_grants(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        sidebar.set_draft("Only explicitly shared text")
        sidebar.send_message()
        self.assertEqual(sidebar.draft, "")
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="reply",
            text="<script>literal</script>",
            state="streaming",
        )
        self.assertIn("<script>literal</script>", sidebar.transcript_text)
        self.command(
            "conversation.reply",
            task_id=task,
            message_id="reply",
            text="<script>literal</script> finished",
            revision=1,
        )
        self.assertEqual(sidebar.transcript_text.count("Agent\n"), 1)
        self.assertNotIn("streaming", sidebar.transcript_text)
        self.assertEqual(self.service.store.grants(task), [])
        self.assertFalse(self.service._sessions)
        self.assertIn("waiting for the agent", sidebar.state["status"])
        self.command("conversation.read", task_id=task)
        self.assertIn("Agent fetched", sidebar.state["status"])

    def test_the_close_button_names_the_sidebars_shortcut_now(self):
        from browser.menus import shortcuts

        window, sidebar = self.sidebar()
        self.assertEqual(sidebar.state["close_key"], "Ctrl+Shift+A")
        shortcuts.change(window, "Agent sidebar", "Ctrl+Alt+A")
        self.assertEqual(sidebar.state["close_key"], "Ctrl+Alt+A")
        self.wait_for(lambda: sidebar.surface.ready)
        found = []

        def title():
            found.clear()
            sidebar.surface.page.runJavaScript(
                "document.getElementById('hide-sidebar').title", found.append
            )
            self.wait_for(lambda: found)
            return found[0]

        self.wait_for(lambda: title() == "Close (Ctrl+Alt+A)")
        shortcuts.change(window, "Agent sidebar", "")
        self.wait_for(lambda: title() == "Close")

    def test_hide_show_keeps_task_and_draft_cancel_is_explicit(self):
        window, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        sidebar.set_draft("Unsent draft")
        window.agent_sidebar_action.trigger()
        self.assertFalse(sidebar.isVisible())
        self.assertIn(self.service.store.get(task).status, ("created", "running"))
        window.agent_sidebar_action.trigger()
        self.assertEqual(sidebar.draft, "Unsent draft")
        sidebar.cancel_task()
        self.assertEqual(self.service.store.get(task).status, "cancelled")
        self.assertFalse(sidebar.state["active"])

    def test_task_switch_retains_drafts_without_sharing_them(self):
        _, sidebar = self.sidebar()
        first = self.connect_task(sidebar, "First")
        sidebar.set_draft("Draft for first")
        second = self.connect_task(sidebar, "Second")
        self.assertEqual(sidebar.draft, "")
        sidebar.set_draft("Message for second")
        sidebar.send_message()
        sidebar.select_task(first)
        self.assertEqual(sidebar.draft, "Draft for first")
        self.assertNotIn("Message for second", sidebar.transcript_text)
        self.assertEqual(self.service.messages.read(first)["messages"], [])
        self.assertEqual(
            self.service.messages.read(second)["messages"][0]["text"],
            "Message for second",
        )

    def test_incognito_erases_visible_content_and_disables_conversation(self):
        window, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.send_message(task, "Regular profile text")
        sidebar.set_draft("Unsent regular draft")
        window._switch_to_profile("search")
        self.assertEqual(sidebar.transcript_text, "")
        self.assertEqual(sidebar.draft, "")
        self.assertFalse(sidebar.state["active"])
        self.assertEqual(sidebar.state["tasks"], [])
        window._switch_to_profile("default")
        self.assertEqual(sidebar.transcript_text, "")
        self.assertEqual(
            self.service.messages.read(task)["messages"][0]["text"],
            "Regular profile text",
        )

    def test_two_windows_share_only_sent_messages_and_profile_grant_stays_pinned(self):
        first_window, first = self.sidebar()
        _, second = self.sidebar()
        task = self.connect_task(first)
        second.select_task(task)
        grant = self.command(
            "grant.request",
            task_id=task,
            scope={"profile": "existing:work", "actions": ["artifact"]},
        )
        self.service.approve_grant(task, grant.grant_id)
        first_window._switch_to_profile("default")
        self.assertIn(
            "The agent may save notes and drafts in your work profile",
            first.state["status"],
        )
        self.assertIn("0 pending", first.state["summary"])
        first.set_draft("Shared conversation")
        first.send_message()
        self.assertIn("Shared conversation", second.transcript_text)
        first.set_draft("Unsent private draft")
        self.assertEqual(second.draft, "")
        first.clear_messages()
        self.assertEqual(first.transcript_text, "")
        self.assertEqual(second.transcript_text, "")

    def test_permissions_files_and_receipts_select_the_same_task_nonmodally(self):
        _, sidebar = self.sidebar()
        self.connect_task(sidebar, "First")
        task = self.connect_task(sidebar, "Second")
        for panel in ("Permissions", "Files", "Receipts"):
            sidebar.open_details(panel)
            dialog = sidebar.findChildren(TaskDialog)[-1]
            self.assertEqual(dialog.selection()[0].task_id, task)
            self.assertEqual(dialog.panels.tabText(dialog.panels.currentIndex()), panel)
            self.assertEqual(dialog.windowModality(), Qt.WindowModality.NonModal)
            dialog.close()
            self.app.processEvents()

    def test_task_details_name_their_sections_plainly_and_skip_empty_ones(self):
        _, sidebar = self.sidebar()
        self.connect_task(sidebar, "Fill in the pizza form")
        sidebar.open_details("Receipts")
        dialog = sidebar.findChildren(TaskDialog)[-1]
        shown = [
            dialog.panels.tabText(i)
            for i in range(dialog.panels.count())
            if dialog.panels.isTabVisible(i)
        ]
        # Nothing made or done in apps yet: only what always applies, and
        # Receipts, which you asked for.
        self.assertEqual(shown, ["Permissions", "Activity", "Steps", "Receipts"])
        every = [dialog.panels.tabText(i) for i in range(dialog.panels.count())]
        for jargon in (
            "Artifacts",
            "Workspace",
            "Connector Recipes",
            "Data Panels",
            "Panels",
        ):
            self.assertNotIn(jargon, every)
        self.assertIn("Dashboards", every)  # The agent's dashboards, by name.
        # States in words, not the journal's.
        self.assertEqual(
            [dialog.table.item(0, c).text() for c in (1, 2)], ["Open", "None asked"]
        )
        # Steed's own presentation leaves the hidden sections out too.
        node = dialog.presentation_host().node(dialog.panels)
        labels = zip(node["labels"], node["tab_visible"], strict=True)
        self.assertEqual([label for label, seen in labels if seen], shown)
        dialog.close()
        self.app.processEvents()

    def test_disconnected_or_oversized_send_preserves_composer(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        sidebar.set_draft("é" * 4097)
        sidebar.send_message()
        self.assertTrue(sidebar.state["error"])
        self.assertEqual(sidebar.draft, "é" * 4097)
        self.service.external_connection(task, False)
        self.assertFalse(sidebar.state["active"])
        self.assertEqual(self.service.messages.read(task)["messages"], [])

    def test_sidebar_startup_failure_leaves_browsing_available(self):
        window = BrowserWindow()
        self.windows.append(window)
        with (
            patch(
                "browser.agents.chat.agent_sidebar.AgentSidebar",
                side_effect=RuntimeError("fixture"),
            ),
            patch("browser.window.agent_chat_part.QMessageBox.warning"),
        ):
            window.agent_sidebar_action.trigger()
        self.assertIsNone(window.agent_sidebar)
        self.assertFalse(window.agent_sidebar_action.isChecked())
        self.assertTrue(window.tabs)

    def test_selection_storage_failure_disables_sidebar_without_closing_page(self):
        window, sidebar = self.sidebar()
        self.connect_task(sidebar, "First")
        task = self.command("task.create", objective="Second")
        self.service.external_connection(task.task_id, True)
        with patch.object(
            self.service.messages,
            "read",
            side_effect=sqlite3.OperationalError("fixture"),
        ):
            sidebar.select_task(task.task_id)
        self.assertFalse(sidebar.state["active"])
        self.assertFalse(sidebar.state["usable"])
        self.assertEqual(sidebar.transcript_text, "")
        self.assertTrue(sidebar.state["error"])
        self.assertTrue(window.tabs)

    def test_recovering_storage_read_restores_already_seen_messages_and_draft(self):
        _, sidebar = self.sidebar()
        task = self.connect_task(sidebar)
        self.service.send_message(task, "Already seen message")
        sidebar.set_draft("Unsent text survives")
        with patch.object(
            self.service.messages,
            "read",
            side_effect=sqlite3.OperationalError("fixture"),
        ):
            sidebar.refresh()
        self.assertFalse(sidebar.state["usable"])
        self.assertEqual(sidebar.transcript_text, "")
        sidebar.refresh()
        self.assertTrue(sidebar.state["usable"])
        self.assertIn("Already seen message", sidebar.transcript_text)
        self.assertEqual(sidebar.draft, "Unsent text survives")
        self.assertEqual(sidebar.state["error"], "")

    def test_chats_are_named_by_the_question_and_empty_ones_leave_the_list(self):
        _, sidebar = self.sidebar()
        asked = [
            (
                "About “Horse - Wikipedia” (page attached)\n\nHow long do horses"
                " typically live, and when were they first domesticated?",
                "How long do horses typically live, and when were they…",
            ),
            (
                "Is this book suitable for a 7 year old?\n\n[This page: A Light in"
                " the Attic — https://books.example/a]\nA Light in the Attic is a"
                " book.",
                "Is this book suitable for a 7 year old?",
            ),
            (
                "From “Horse” (page attached):\n> some horses perform a two-beat"
                " pace.\n\nWhat's a pace?",
                "What's a pace?",
            ),
            # Nothing asked beyond the page: its title.
            ("About “Horse - Wikipedia” (page attached)\n\n", "Horse - Wikipedia"),
            # Typed on after Steed's line, as if it went on: no leading dash.
            (
                "About “Horse - Wikipedia” (page attached)\n\n — how long do horses"
                " usually live, and how much do they sleep? Keep it short.",
                "how long do horses usually live, and how much do they…",
            ),
        ]
        chats = {}
        for opener, _ in asked:
            chat = self.command("task.create", objective="Codex: Codex conversation")
            self.service.messages.post_user(chat.task_id, opener)
            chats[opener] = chat.task_id
        # A chat closed with nothing said in it…
        empty = self.command("task.create", objective="Claude Code conversation")
        self.service.cancel_task(empty.task_id)
        # …and one still open, waiting for its first message.
        waiting = self.command("task.create", objective="Codex conversation")
        self.service.external_connection(waiting.task_id, True)
        sidebar.refresh()
        titles = {c["id"]: c["title"] for c in sidebar.state["tasks"]}
        for opener, title in asked:
            self.assertEqual(titles[chats[opener]], title)
        self.assertNotIn(empty.task_id, titles)
        self.assertEqual(titles[waiting.task_id], "New chat")
        # "Close a chat?" names them as the list does, cut at a word.
        from browser.surfaces.prompts import MessageBox

        shown = []

        def ask(box):
            shown.extend(b.text() for b in box.buttons())
            return 0

        horses = chats[asked[-1][0]]
        with patch.object(MessageBox, "exec", ask):
            sidebar._choose_chat_to_end([horses, chats[asked[0][0]]])
        self.assertIn("Close “how long do horses usually live, and…”", shown)
        self.assertIn("Close “How long do horses typically live, and…”", shown)
