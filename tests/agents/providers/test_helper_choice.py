"""Which assistant does Steed's quick jobs: your sidebar agent, without a
second question, unless Settings → Agents → Quick jobs picks another."""

import sys
import unittest
from unittest.mock import patch

import repo
from page_tools import test_writing_help as fixture

from browser.agents.providers import agent_once
from browser.agents.providers.assistant_choice import ensure

MODELS = [
    {"name": "Home model", "base_url": "http://127.0.0.1:9/v1", "model": "a"},
    {"name": "Work model", "base_url": "http://127.0.0.1:9/v1", "model": "b"},
]


class HelperChoiceTests(unittest.TestCase):
    setUpClass = classmethod(fixture.WritingHelpTests.setUpClass.__func__)
    setUp = fixture.WritingHelpTests.setUp
    tearDown = fixture.WritingHelpTests.tearDown
    wait = fixture.WritingHelpTests.wait

    def test_quick_jobs_use_your_sidebar_agent_without_asking(self):
        config = self.window.config
        config.set("models", MODELS)
        config.set("new_chat_agent", "model:Work model")  # Chosen in Welcome.
        used = []
        # No second question: your sidebar agent answers at once.
        self.assertIsNone(ensure(self.window, used.append))
        self.assertEqual(used[0]["name"], "Work model")
        self.assertFalse(self.window._html_dialogs)
        self.assertEqual(config.get("watch_agent", ""), "")
        # Another agent for new chats: quick jobs follow it.
        config.set("new_chat_agent", "model:Home model")
        ensure(self.window, used.append)
        self.assertEqual(used[1]["name"], "Home model")
        # Settings → Agents → Quick jobs picks another, and back.
        self.assertEqual(
            agent_once.quick_job_choices(config),
            [
                ("", "Your sidebar agent (Home model)"),
                ("model:Home model", "Home model"),
                ("model:Work model", "Work model"),
            ],
        )
        agent_once.choose_quick_jobs(config, "model:Work model")
        ensure(self.window, used.append)
        self.assertEqual(used[2]["name"], "Work model")
        agent_once.choose_quick_jobs(config, "")
        ensure(self.window, used.append)
        self.assertEqual(used[3]["name"], "Home model")
        with self.assertRaises(ValueError):
            agent_once.choose_quick_jobs(config, "model:Gone")

    def test_with_no_agent_chosen_quick_jobs_use_the_one_new_chats_would(self):
        config = self.window.config
        used = []
        with (
            patch.object(agent_once, "installed_agents", lambda: ["codex", "claude"]),
            patch("shutil.which", return_value="/usr/bin/agent"),
        ):
            # Nothing chosen anywhere: Codex, as the sidebar's first.
            ensure(self.window, used.append)
            self.assertEqual(used[0][0], "codex")
            # Claude Code chosen in Welcome: Claude Code, with its model.
            config.set("new_chat_agent", "claude")
            config.set("agent_models", {"claude": "sonnet"})
            ensure(self.window, used.append)
            self.assertEqual(used[1][0], "claude")
            self.assertEqual(used[1][-2:], ["--model", "sonnet"])
            self.assertFalse(self.window._html_dialogs)

    def test_installed_agents_count_and_none_says_so(self):
        with patch.object(agent_once, "installed_agents", lambda: ["codex", "claude"]):
            self.assertEqual(
                agent_once.helper_choices(self.window.config),
                [("codex", "Codex"), ("claude", "Claude Code")],
            )


class HelperJobsLeaveNoTraceTests(unittest.TestCase):
    def test_codex_runs_ephemeral_in_its_own_empty_folder(self):
        from unittest.mock import patch as patched

        with patched.object(agent_once, "codex_ephemeral", lambda: True):
            command = agent_once.without_saving(agent_once.agent_commands()["codex"])
            self.assertEqual(command[:3], ["codex", "exec", "--skip-git-repo-check"])
            self.assertEqual(command[-2:], ["--ephemeral", "-"])
        with patched.object(agent_once, "codex_ephemeral", lambda: False):
            self.assertNotIn(
                "--ephemeral",
                agent_once.without_saving(agent_once.agent_commands()["codex"]),
            )
        self.assertIn("--no-session-persistence", agent_once.agent_commands()["claude"])
        folder = agent_once.helper_folder()
        self.assertTrue(folder.startswith(__import__("tempfile").gettempdir()))
        self.assertEqual(__import__("os").stat(folder).st_mode & 0o777, 0o700)


class QuickJobUsageTests(unittest.TestCase):
    setUpClass = classmethod(fixture.WritingHelpTests.setUpClass.__func__)
    setUp = fixture.WritingHelpTests.setUp
    tearDown = fixture.WritingHelpTests.tearDown
    wait = fixture.WritingHelpTests.wait

    def test_quick_jobs_send_only_their_prompt(self):
        # Round 13: a quick job wants text back, yet each request carried the
        # agent's tools, skills, MCP servers and memory (Claude Code: 22,176
        # tokens a request on a computer with Claude's apps and skills, 3,315
        # without).
        claude = agent_once.agent_commands()["claude"]
        self.assertEqual(claude[claude.index("--tools") + 1], "")
        for flag in ("--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, claude)
        self.assertEqual(claude[claude.index("--output-format") + 1], "stream-json")
        self.assertEqual(
            agent_once.QUICK_ENVIRONMENT, {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
        )
        codex = agent_once.agent_commands()["codex"]
        self.assertIn("--json", codex)
        for override in (
            "skills.include_instructions=false",
            "features.shell_tool=false",
            "features.apps=false",
        ):
            self.assertEqual(codex[codex.index(override) - 1], "-c")
        self.assertEqual(codex[-1], "-")

    def test_a_quick_job_says_what_it_used_and_whose_plan(self):

        from browser.agents.providers import agent_activity

        fake = str(repo.FIXTURES / "fake_json_agent.py")
        for kind, said in (
            # Claude Code says which kind of account (its init); the plan's
            # name is the one its chats reported.
            ("claude", "Claude Code used 4,043 tokens on your Claude Max plan"),
            # Codex says it only in a chat; none yet: not reported.
            ("codex", "Codex used 14k tokens (plan not reported)."),
        ):
            with self.subTest(kind=kind):
                agent_activity._REPORTED.clear()
                if kind == "claude":
                    agent_activity.remember_billing("Claude Code", "claude_plan", "Max")
                answers, reports = [], []
                once = agent_once.AgentOnce(
                    [sys.executable, fake, kind, "GROUPS"], "Group these"
                )
                once.name = once.title = agent_once.NAMES[kind]
                once.used.connect(reports.append)
                once.answered.connect(answers.append)
                with patch(
                    "browser.agents.providers.claude_code_provider.OTHER_BACKENDS", ()
                ):
                    self.wait(lambda answers=answers: answers)
                self.assertEqual(answers, ["GROUPS"])
                self.assertTrue(
                    agent_activity.once_words(reports[0]).startswith(said),
                    agent_activity.once_words(reports[0]),
                )
        # Codex as its chat last said it.
        agent_activity.remember_billing("Codex", "chatgpt_plan", "Plus")
        _, report = agent_once.read_reply(
            "codex",
            '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}\n'
            '{"type":"turn.completed","usage":{"input_tokens":900}}',
        )
        self.assertEqual(
            agent_activity.once_words({"agent": "Codex", **report}),
            "Codex used 900 tokens on your ChatGPT Plus plan.",
        )
        agent_activity._REPORTED.clear()
        # Plain text, as another command prints it: the answer, no usage.
        self.assertEqual(agent_once.read_reply(None, "Just text"), ("Just text", None))


class HelperModelTests(unittest.TestCase):
    def test_helpers_use_the_model_chosen_for_their_agent(self):
        class Config(dict):
            def set(self, key, value):
                self[key] = value

        config = Config(watch_agent="claude", agent_models={"claude": "sonnet"})
        with patch("shutil.which", return_value="/usr/bin/claude"):
            command = agent_once.agent_command(config)
        self.assertEqual(command[-2:], ["--model", "sonnet"])
        config = Config(watch_agent="codex", agent_models={"codex": "gpt-6.2-sol"})
        with patch("shutil.which", return_value="/usr/bin/codex"):
            command = agent_once.agent_command(config)
        self.assertEqual(command[-3:], ["-m", "gpt-6.2-sol", "-"])
        # Without a choice, each agent's own default.
        with patch("shutil.which", return_value="/usr/bin/codex"):
            command = agent_once.agent_command(Config(watch_agent="codex"))
        self.assertNotIn("-m", command)
        self.assertFalse(any("reasoning_effort" in part for part in command))
        # How hard they think: as each agent is set, unless you choose (round
        # 13: lower costs less, and may answer less well, so never by default).
        with patch("shutil.which", return_value="/usr/bin/codex"):
            command = agent_once.agent_command(
                Config(watch_agent="codex", quick_job_effort="low")
            )
        self.assertEqual(command[-3:], ["-c", 'model_reasoning_effort="low"', "-"])
        with patch("shutil.which", return_value="/usr/bin/claude"):
            command = agent_once.agent_command(
                Config(watch_agent="claude", quick_job_effort="low")
            )
        self.assertEqual(command[-2:], ["--effort", "low"])
        with patch("shutil.which", return_value="/usr/bin/claude"):
            command = agent_once.agent_command(
                Config(watch_agent="claude", quick_job_effort="bogus")
            )
        self.assertNotIn("--effort", command)
        # No helper chosen yet: your agent in the sidebar, not the first found.
        with patch("shutil.which", return_value="/usr/bin/agent"):
            command = agent_once.agent_command(Config(new_chat_agent="codex"))
        self.assertEqual(command[:2], ["codex", "exec"])


if __name__ == "__main__":
    unittest.main()
