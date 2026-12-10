"""Agent activity: one day of every task's journal, counted per task."""

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from browser.agents.providers import agent_activity as activity
from browser.agents.tasks.task_store import TaskStore


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = TaskStore(Path(self.directory.name) / "tasks.sqlite")

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def record(self, task, kind, **payload):
        self.store.record_event(task, kind, payload)

    def test_a_day_counts_sites_reads_actions_permissions_and_usage(self):
        chat = self.store.create("Claude Code conversation").task_id
        quiet = self.store.create("Codex conversation").task_id
        self.record(chat, "conversation.updated", message_id="m1", role="user")
        self.record(chat, "conversation.updated", message_id="m1", role="user")
        self.record(chat, "grant.requested", grant_id="g", scope={})
        self.record(chat, "grant.approved", grant_id="g")
        self.record(chat, "grant.requested", grant_id="h", scope={})
        self.record(chat, "grant.denied", grant_id="h")
        self.record(chat, "session.opened", url="https://shop.example", title="x")
        self.record(chat, "session.navigation_requested", url="https://docs.example")
        self.record(chat, "page.inspected", session_id="s")
        self.record(chat, "page.inspected", session_id="s")
        for action, operation in (("a1", "enter"), ("a2", "submit")):
            self.record(
                chat, "page.action_requested", action_id=action, operation=operation
            )
            self.record(chat, "page.action_finished", action_id=action)
        self.record(chat, "download.finished", download_id="d")
        self.record(chat, "handoff.requested", request_id="r", reason="captcha")
        self.record(
            chat,
            "agent.usage",
            input_tokens=12000,
            output_tokens=800,
            cached_tokens=9000,
            cost_usd=0.25,
            agent="Claude Code",
        )
        self.record(chat, "agent.usage", input_tokens=1000, output_tokens=200)
        self.record(quiet, "conversation.updated", message_id="m2", role="user")
        days = activity.summarize(self.store, date.today())
        self.assertEqual([d.task_id for d in days], [chat, quiet])
        day = days[0]
        self.assertEqual(day.sites, {"shop.example", "docs.example"})
        self.assertEqual((day.pages_read, day.actions, day.forms), (2, 2, 1))
        self.assertEqual((day.downloads, day.asked_you, day.messages), (1, 1, 1))
        self.assertEqual(
            (day.permissions_asked, day.permissions_approved, day.permissions_refused),
            (2, 1, 1),
        )
        self.assertEqual((day.tokens, day.turns, day.turns_with_cost), (14000, 2, 1))
        self.assertEqual(day.agent, "Claude Code")
        self.assertEqual(
            activity.task_line(day),
            "1 message from you; visited docs.example, shop.example; read 2 pages; "
            "took 2 actions (1 form sent); downloaded 1 file; asked you for help 1 time",
        )
        self.assertEqual(
            activity.permissions_line(day), "Asked you 2 times: 1 allowed, 1 refused"
        )
        self.assertEqual(activity.usage_line(day), "14k tokens, $0.25 (where reported)")
        self.assertEqual(activity.usage_line(days[1]), "")
        self.assertEqual(
            activity.totals_line(days),
            "2 conversations and tasks: read 2 pages, took 2 actions, asked you for "
            "permission 2 times (1 refused), used 14k tokens ($0.25 reported).",
        )

    def test_only_questions_you_were_asked_count_as_asked(self):
        # Round 13 (ai): "asked for permission 4 times (1 refused)" when the
        # person was asked 3 times and refused nothing: one grant Read public
        # sites allowed by itself, and one step Steed refused on its own (a
        # private window's page outside what was allowed).
        chat = self.store.create("Codex conversation").task_id
        self.record(chat, "grant.requested", grant_id="tab", scope={})
        self.record(chat, "grant.approved", grant_id="tab")
        self.record(chat, "tab_read.requested", request_id="r")
        self.record(chat, "tab_read.approved", request_id="r")
        self.record(chat, "grant.requested", grant_id="public", scope={})
        self.record(chat, "grant.approved", grant_id="public")
        self.record(chat, "permission.auto_approved", grant_id="public", mode="public")
        self.record(chat, "permission.denied", reason="origin_out_of_scope")
        # An approval saved earlier answers without asking; one you save now
        # ("Always on this site") was your answer.
        self.record(chat, "grant.requested", grant_id="saved", scope={})
        self.record(chat, "grant.approved", grant_id="saved", reason="saved_approval:x")
        self.record(chat, "grant.requested", grant_id="now", scope={})
        self.record(chat, "permission.remembered", rule_id="y", mode="global")
        self.record(chat, "grant.approved", grant_id="now", reason="saved_approval:y")
        day = activity.summarize(self.store, date.today())[0]
        self.assertEqual(
            (
                day.permissions_asked,
                day.permissions_approved,
                day.permissions_refused,
                day.permissions_auto,
                day.permissions_blocked,
            ),
            (3, 3, 0, 2, 1),
        )
        self.assertEqual(
            activity.permissions_line(day),
            "Asked you 3 times: 3 allowed; 2 requests allowed by your settings; "
            "Steed stopped 1 step it wasn't allowed to take",
        )
        self.assertEqual(
            activity.totals_line([day]),
            "1 conversation or task: read 1 page, took 0 actions, asked you for "
            "permission 3 times, Steed stopped 1 step it wasn't allowed.",
        )

    def test_pages_you_attach_count_as_read(self):
        from browser.agents.tasks.task_messages import TaskMessages

        chat = self.store.create("Codex conversation").task_id
        messages = TaskMessages(self.store)
        messages.post_user(
            chat,
            "Compare these\n\n[Attached tab: Kettles — https://shop.example/k]\n"
            "Steel, 1.7 l\n\n[Attached tab: Reviews — https://reviews.example/]\n"
            "Four stars",
        )
        messages.post_user(chat, "Which is cheaper?")
        day = activity.summarize(self.store, date.today())[0]
        self.assertEqual((day.messages, day.pages_read), (2, 2))
        self.assertEqual(
            activity.task_line(day), "2 messages from you; read 2 pages you attached"
        )
        self.assertIn("read 2 pages", activity.totals_line([day]))
        # The journal keeps a count, never the pages' text.
        self.assertNotIn("Kettles", repr(self.store.events_between("", "~")))
        self.record(chat, "page.inspected", session_id="s")
        day = activity.summarize(self.store, date.today())[0]
        self.assertIn("read 3 pages (2 you attached)", activity.task_line(day))

    def test_other_days_are_empty(self):
        task = self.store.create("Task").task_id
        self.record(task, "page.inspected", session_id="s")
        self.assertEqual(
            activity.summarize(self.store, date.today() - timedelta(1)), []
        )
        self.assertEqual(activity.totals_line([]), "")

    def test_a_week_totals_per_assistant_and_todays_cost(self):
        claude = self.store.create("Claude Code conversation").task_id
        codex = self.store.create("Codex conversation").task_id
        self.record(
            claude,
            "agent.usage",
            input_tokens=40000,
            output_tokens=2000,
            cost_usd=0.4,
            agent="Claude Code",
        )
        self.record(
            claude, "agent.usage", input_tokens=1000, cost_usd=0.1, agent="Claude Code"
        )
        self.record(
            codex, "agent.usage", input_tokens=16045, output_tokens=5, agent="Codex"
        )
        week = activity.summarize(self.store, date.today(), days=7)
        self.assertEqual({d.task_id for d in week}, {claude, codex})
        self.assertEqual(
            activity.agents_line(week),
            "By assistant: Claude Code 43k tokens, $0.50 (plan not reported); "
            "Codex 16k tokens (plan not reported).",
        )
        self.assertAlmostEqual(activity.cost_on(self.store, date.today()), 0.5)
        self.assertEqual(activity.cost_on(self.store, date.today() - timedelta(1)), 0)
        self.assertEqual(activity.agents_line([]), "")

    def test_a_chat_shows_what_its_agent_reported_using(self):
        first = self.store.create("Claude Code conversation").task_id
        later = self.store.create("Claude Code conversation").task_id
        self.assertEqual(activity.chat_usage(self.store, [first]), "")
        self.record(
            first, "agent.usage", input_tokens=50000, cost_usd=0.12, agent="Claude Code"
        )
        self.record(
            later,
            "agent.usage",
            input_tokens=7000,
            output_tokens=1000,
            cost_usd=0.04,
            agent="Claude Code",
        )
        self.assertEqual(
            activity.chat_usage(self.store, [later]), "8,000 tokens, $0.04"
        )
        # A chat carried on counts the one it continues too.
        self.assertEqual(
            activity.chat_usage(self.store, [later, first]), "58k tokens, $0.16"
        )

    def test_a_new_install_is_told_when_a_day_passes_five_dollars(self):
        self.assertEqual(activity.cost_alert({}), 5.0)
        # A choice you made stays yours, Never included.
        self.assertEqual(activity.cost_alert({"agent_cost_alert": 0.0}), 0.0)
        self.assertEqual(activity.cost_alert({"agent_cost_alert": 20.0}), 20.0)
        self.assertEqual(activity.cost_alert(None), 0.0)

    def test_the_alert_shows_the_limit_saved_even_off_the_list(self):
        from PyQt6.QtCore import QObject, pyqtSignal
        from qt_test_support import application

        from browser.agents.chat.activity_page import ActivityDialog

        application()

        class Service(QObject):
            changed = pyqtSignal()

        service = Service()
        service.store = self.store

        class Config(dict):
            def set(self, key, value):
                self[key] = value

        for saved, shown in (
            ({}, "$5"),  # Not chosen yet.
            ({"agent_cost_alert": 0.0}, "Never"),
            ({"agent_cost_alert": 7.5}, "$7.50 (yours)"),
            ({"agent_cost_alert": 3.0}, "$3 (yours)"),
        ):
            config = Config(saved)
            dialog = ActivityDialog(service, config=config)
            self.assertEqual(dialog.alert.currentText(), shown)
            dialog.alert.setCurrentIndex(dialog.alert.findText("$10"))
            self.assertEqual(config["agent_cost_alert"], 10.0)
            dialog.deleteLater()

    def test_lookups_late_usage_and_empty_chats_in_plain_words(self):
        chat = self.store.create("Codex conversation").task_id
        empty = self.store.create("Claude Code conversation").task_id
        self.record(chat, "conversation.updated", message_id="m1", role="user")
        self.record(chat, "agent.usage", input_tokens=1000, output_tokens=100)
        # The last call, reported after its turn ended: the same turn.
        self.record(
            chat, "agent.usage", input_tokens=5000, output_tokens=20, addendum=True
        )
        self.record(chat, "agent.web_lookup", agent="Codex", tool="search", query="q")
        self.record(
            chat,
            "agent.web_lookup",
            agent="Codex",
            tool="fetch",
            url="https://a.example/",
        )
        self.record(empty, "chat.profile", profile="global")
        days = {d.task_id: d for d in activity.summarize(self.store, date.today())}
        day = days[chat]
        self.assertEqual((day.tokens, day.turns), (6120, 1))
        self.assertEqual(activity.chat_total(self.store, [chat]).tokens, day.tokens)
        self.assertIn(
            "looked things up on the web 2 times with its own search, outside Steed",
            activity.task_line(day),
        )
        self.assertEqual(
            activity.task_line(days[empty]), "Started, but nothing was sent in it"
        )

    def test_automation_runs_and_watch_looks_are_listed_and_kept_current(self):
        import time

        from PyQt6.QtCore import QObject, pyqtSignal
        from qt_test_support import application

        from browser.agents.chat.activity_page import ActivityDialog

        application()
        now = time.time()

        class Automations(QObject):
            changed = pyqtSignal()
            finished = pyqtSignal(dict, str)
            runs = [{"started": now - 60, "ended": now - 55, "outcome": "Done."}]

            def list(self):
                return [{"id": "a", "name": "BBC headlines"}]

            def history(self, _id):
                return list(reversed(self.runs))

        class Watches(QObject):
            looked = pyqtSignal(dict, str)
            looks = []

            def list(self):
                return [{"title": "A Light in the Attic", "history": self.looks}]

        class Service(QObject):
            changed = pyqtSignal()

        service, automations, watches = Service(), Automations(), Watches()
        service.store = self.store
        rows = activity.background(automations, watches, date.today())
        self.assertEqual(
            [(r["title"], r["line"]) for r in rows],
            [("Automation “BBC headlines”", "Ran 1 time; last: Done.")],
        )
        self.assertEqual(
            activity.background(automations, watches, date(2020, 1, 1)), []
        )
        registry = type("Registry", (), {})()
        registry.automations, registry.watches = automations, watches
        dialog = ActivityDialog(service, registry=registry)
        texts = lambda: [  # noqa: E731
            dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())
        ]
        self.assertEqual(texts(), ["Automation “BBC headlines”"])
        # A watch looks while the page is open: it shows at once.
        watches.looks.append({"at": now, "found": "No change"})
        watches.looked.emit({}, "No change")
        self.assertIn("Watch “A Light in the Attic”", texts())
        row = texts().index("Watch “A Light in the Attic”")
        self.assertEqual(
            dialog.table.item(row, 2).text(), "Steed looked 1 time; last: No change"
        )
        self.assertEqual(dialog.table.item(row, 2).toolTip(), "")
        # A long finding is cut at a word, never mid-word (round 9: "…
        # unchanged; only t"), with the whole of it on hover.
        found = (
            "Something changed, but not what you asked about: the lifespan (25 "
            "to 30 years) and domestication facts (4000 BCE, Botai, 3000 BCE) "
            "are unchanged; only the page's menus differed."
        )
        watches.looks.append({"at": now + 1, "found": found})
        watches.looked.emit({}, found)
        line = dialog.table.item(row, 2).text()
        lead = "Steed looked 2 times; last: "
        self.assertTrue(line.startswith(lead) and line.endswith("…"), line)
        self.assertTrue(found.startswith(line[len(lead) : -1]))
        self.assertEqual(found[len(line) - len(lead) - 1], " ")
        self.assertEqual(dialog.table.item(row, 2).toolTip(), lead + found)
        dialog.deleteLater()

    def test_the_cost_line_says_this_chat_and_why_tokens_can_cost_little(self):
        # Everyday: "60k tokens, about $0.17", later "279k tokens, about
        # $0.10": two chats (a new one starts from nothing), the second mostly
        # earlier messages read again from the prompt cache.
        first = self.store.create("Claude Code conversation").task_id
        later = self.store.create("Claude Code conversation").task_id
        self.record(
            first,
            "agent.usage",
            input_tokens=55000,
            output_tokens=5000,
            cached_tokens=5000,
            cost_usd=0.17,
            agent="Claude Code",
        )
        for _ in range(3):
            self.record(
                later,
                "agent.usage",
                input_tokens=92000,
                output_tokens=1000,
                cached_tokens=84000,
                cost_usd=0.033,
                agent="Claude Code",
            )
        self.assertEqual(
            activity.chat_usage_parts(self.store, [first]),
            {
                "tokens": "60k tokens",
                "cost": "$0.17",
                "partial": False,
                "pending": False,
                "cached": "",
                "plan": False,
                # The agent didn't say whose account: the line names none.
                "billed": False,
            },
        )
        # A reply under way: its tokens count in, its cost is still to come.
        going = activity.chat_usage_parts(
            self.store, [first], {"input_tokens": 40000, "output_tokens": 0}
        )
        self.assertEqual((going["tokens"], going["cost"]), ("100k tokens", "$0.17"))
        self.assertTrue(going["pending"])
        parts = activity.chat_usage_parts(self.store, [later])
        self.assertEqual(parts["tokens"], "279k tokens")
        self.assertEqual(parts["cost"], "$0.10")
        self.assertEqual(
            parts["cached"], "252k of them read again from its cache, which costs less"
        )
        # Within one chat it only grows.
        self.assertEqual(
            activity.chat_usage_parts(self.store, [later, first])["cost"], "$0.27"
        )

    def test_steeds_tool_names_read_as_plain_words(self):
        from browser.agents.providers.agent_provider import (
            PLAIN_WORDS,
            plain_tool_names,
        )
        from browser.agents.providers.claude_code_provider import INSTRUCTIONS as CLAUDE
        from browser.agents.providers.codex_provider import INSTRUCTIONS as CODEX

        self.assertEqual(
            plain_tool_names(
                "I can then read it with `browser.read_tab`, which asks first."
            ),
            "I can then read it with Steed's page reader, which asks first.",
        )
        self.assertEqual(
            plain_tool_names("Use `steed_browser_request_control` or `ls -la`."),
            "Use a request to use your tabs or `ls -la`.",
        )
        # By its full name in a chat, with the connection's name (round 13:
        # the same in every chat).
        from browser.agents.providers.claude_code_provider import CHAT_SERVER

        self.assertEqual(
            plain_tool_names(f"Via `mcp__{CHAT_SERVER}__steed_page_inspect`."),
            "Via a look at the page.",
        )
        for instructions in (CLAUDE, CODEX):
            self.assertIn(PLAIN_WORDS, instructions)

    def test_what_agents_used_today_and_this_month_per_assistant(self):
        from datetime import datetime, time, timezone
        from unittest.mock import patch

        from browser.agents.tasks.task_store import TaskEvent

        events = []

        def used(task, day, **payload):
            noon = datetime.combine(day, time(12)).astimezone().astimezone(timezone.utc)
            events.append(
                TaskEvent(
                    len(events) + 1, task, "agent.usage", payload, noon.isoformat()
                )
            )

        def between(start, end, kinds=(), **_):
            return [
                e for e in events if start <= e.created_at < end and e.kind in kinds
            ]

        chat, other = "chat", "other"
        patch.object(self.store, "events_between", side_effect=between).start()
        self.addCleanup(patch.stopall)
        today = date(2026, 11, 20)
        self.assertEqual(activity.spent_words(self.store, today), {})
        used(
            chat,
            today,
            input_tokens=600000,
            output_tokens=88000,
            cost_usd=0.74,
            agent="Claude Code",
        )
        used(
            other,
            today,
            input_tokens=270000,
            output_tokens=6000,
            agent="Codex",
            billing="chatgpt_plan",
        )
        used(
            chat,
            date(2026, 11, 3),
            input_tokens=900000,
            output_tokens=20000,
            cost_usd=2.36,
            agent="Claude Code",
        )
        # Last month's is not this month's.
        used(
            chat, date(2026, 10, 31), input_tokens=5, cost_usd=9.0, agent="Claude Code"
        )
        words = activity.spent_words(self.store, today)
        # Short, for under the chat list, per assistant in what each reported:
        # dollars, or tokens on the plan they count toward. Never dollars and
        # tokens added together (round 9: "Today $0.74 + 276k tokens").
        self.assertEqual(
            words["line"],
            "Used today: Claude Code $0.74 (plan not reported) · Codex 276k tokens "
            "on your ChatGPT plan\nThis month: Claude Code $3.10 (plan not reported)"
            " · Codex 276k tokens on your ChatGPT plan",
        )
        self.assertEqual(
            words["detail"],
            "Today: Claude Code 688k tokens, $0.74 (plan not reported), Codex 276k "
            "tokens on your ChatGPT plan. This month: Claude Code 1.6M tokens, $3.10 "
            "(plan not reported), Codex 276k tokens on your ChatGPT plan. Costs are "
            "what each assistant reported at "
            "API prices (on a plan they come out of its limits). Codex reports "
            "tokens, not dollars: on a plan (Codex's ChatGPT plan) they count "
            "toward its limits, with no price per question. Steed charges nothing "
            "and estimates nothing.",
        )
        # Nothing today yet: this month's only.
        self.assertEqual(
            activity.spent_words(self.store, date(2026, 11, 21))["line"],
            "This month: Claude Code $3.10 (plan not reported) · Codex 276k tokens "
            "on your ChatGPT plan",
        )
        # All of the month today: one line. An assistant that didn't say what
        # its tokens come out of says so (round 13: "not reported", never a
        # guess).
        events[:] = []
        used(chat, today, input_tokens=9000, cost_usd=0.04, agent="Claude Code")
        used(other, today, input_tokens=55000, agent="Codex")
        self.assertEqual(
            activity.spent_words(self.store, today)["line"],
            "Used today: Codex 55k tokens (plan not reported) · Claude Code $0.04 "
            "(plan not reported)",
        )
        # Claude Code on a Claude plan: its tokens on the plan, as the chat's
        # line says it; the price at API rates only in the details (round 10:
        # dollars read as money each question cost).
        events[:] = []
        used(
            chat,
            today,
            input_tokens=600000,
            output_tokens=88000,
            cost_usd=0.74,
            agent="Claude Code",
            billing="claude_plan",
        )
        words = activity.spent_words(self.store, today)
        self.assertEqual(
            words["line"], "Used today: Claude Code 688k tokens on your Claude plan"
        )
        self.assertTrue(
            words["detail"].startswith(
                "Today: Claude Code 688k tokens on your Claude plan ($0.74 at API "
                "prices)."
            ),
            words["detail"],
        )
        # With the plan's name when the agent said it (round 13).
        events[:] = []
        used(
            chat,
            today,
            input_tokens=600000,
            output_tokens=88000,
            cost_usd=0.74,
            agent="Claude Code",
            billing="claude_plan",
            plan="Max",
        )
        used(other, today, input_tokens=55000, agent="Codex", billing="openai_api")
        self.assertEqual(
            activity.spent_words(self.store, today)["line"],
            "Used today: Claude Code 688k tokens on your Claude Max plan · Codex 55k "
            "tokens on your OpenAI API account",
        )

    def test_a_plan_is_named_only_as_the_agent_said_it(self):
        # Round 13: "on your Claude Max plan" where the agent names its plan,
        # the kind alone where it doesn't, "plan not reported" where it says
        # nothing; never an account, and never a name it didn't give.
        for billing, value, name in (
            ("claude_plan", "Claude Max", "Max"),
            ("claude_plan", "Claude Pro", "Pro"),
            ("claude_plan", "Claude Team", "Team"),
            ("claude_plan", "Claude API", None),
            ("claude_plan", "someone@example.com", None),
            ("chatgpt_plan", "plus", "Plus"),
            ("chatgpt_plan", "prolite", "Pro Lite"),
            ("chatgpt_plan", "unknown", None),
            ("chatgpt_plan", None, None),
            ("openai_api", "plus", None),
        ):
            with self.subTest(value=value):
                self.assertEqual(activity.plan_name(billing, value), name)
        self.assertEqual(
            activity.billed_words("chatgpt_plan", "Plus"), "your ChatGPT Plus plan"
        )
        self.assertEqual(activity.billed_words("claude_plan"), "your Claude plan")
        self.assertEqual(
            activity.billed_words("claude_plan", "Plus"), "your Claude plan"
        )
        self.assertEqual(activity.billed_words(""), "")
        # Agent Activity: each task's usage and the line per assistant say it
        # the same way as the chat.
        claude, codex, other = (self.store.create(t).task_id for t in "abc")
        self.record(
            claude,
            "agent.usage",
            input_tokens=58000,
            cost_usd=0.16,
            agent="Claude Code",
            billing="claude_plan",
            plan="Max",
        )
        self.record(
            codex,
            "agent.usage",
            input_tokens=55000,
            agent="Codex",
            billing="chatgpt_plan",
            plan="someone@example.com",
        )
        self.record(other, "agent.usage", input_tokens=9000, cost_usd=0.04, agent="X")
        days = {d.task_id: d for d in activity.summarize(self.store, date.today())}
        self.assertEqual(
            activity.billed_line(days[claude]),
            "58k tokens on your Claude Max plan ($0.16 at API prices)",
        )
        self.assertEqual(
            activity.billed_line(days[codex]), "55k tokens on your ChatGPT plan"
        )
        self.assertEqual(
            activity.billed_line(days[other]), "9,000 tokens, $0.04 (plan not reported)"
        )
        self.assertEqual(
            activity.agents_line(days.values()),
            "By assistant: Claude Code 58k tokens on your Claude Max plan ($0.16 at "
            "API prices); Codex 55k tokens on your ChatGPT plan; X 9,000 tokens, "
            "$0.04 (plan not reported).",
        )

    def test_bounds_cover_the_local_day_in_utc(self):
        start, end = activity.day_bounds(date(2026, 11, 22))
        self.assertLess(start, end)
        self.assertTrue(start.endswith("+00:00"))


if __name__ == "__main__":
    unittest.main()
