"""Which assistant helps with Steed's small jobs: asked once when there are
several, remembered, and changed in Agents → Helper Assistant."""

import unittest
from unittest.mock import patch

import test_writing_help as fixture

from services import agent_once
from ui.assistant_choice import HelperDialog, ensure

MODELS = [
    {"name": "Home model", "base_url": "http://127.0.0.1:9/v1", "model": "a"},
    {"name": "Work model", "base_url": "http://127.0.0.1:9/v1", "model": "b"},
]


class HelperChoiceTests(unittest.TestCase):
    setUpClass = classmethod(fixture.WritingHelpTests.setUpClass.__func__)
    setUp = fixture.WritingHelpTests.setUp
    tearDown = fixture.WritingHelpTests.tearDown
    wait = fixture.WritingHelpTests.wait

    def test_several_assistants_ask_once_then_remember(self):
        config = self.window.config
        config.set("models", MODELS)
        used = []
        dialog = ensure(self.window, used.append)
        self.assertIsInstance(dialog, HelperDialog)
        self.assertEqual(used, [])  # Nothing is sent before you choose.
        # It opens by saying what the helper does, in everyday words, not by
        # naming Steed's commands.
        from PyQt6.QtWidgets import QLabel

        intro = dialog.findChildren(QLabel)[0].text()
        self.assertTrue(intro.startswith("Some small jobs in Steed need"))
        self.assertNotIn("Describe it instead", intro)
        dialog.list.setCurrentRow(1)
        dialog.use()
        self.assertEqual(config.get("watch_agent"), "model:Work model")
        self.assertEqual(used[0]["name"], "Work model")
        self.assertIsNone(ensure(self.window, used.append))  # Not asked again.
        self.assertEqual(used[1]["name"], "Work model")
        # The menu shows it and changes it.
        self.window._fill_helper_menu()
        actions = self.window.helper_menu.actions()
        self.assertEqual([a.text() for a in actions], ["Home model", "Work model"])
        self.assertTrue(actions[1].isChecked())
        actions[0].trigger()
        self.assertEqual(agent_once.agent_command(config)["name"], "Home model")

    def test_cancel_sends_nothing_and_one_assistant_needs_no_question(self):
        config = self.window.config
        config.set("models", MODELS)
        used = []
        dialog = ensure(self.window, used.append)
        dialog.reject()
        self.assertEqual(used, [])
        self.assertEqual(config.get("watch_agent", ""), "")
        config.set("models", MODELS[:1])
        self.assertIsNone(ensure(self.window, used.append))
        self.assertEqual(used[0]["name"], "Home model")
        self.assertEqual(config.get("watch_agent"), "model:Home model")

    def test_your_sidebar_agent_is_offered_first_in_one_click(self):
        from PyQt6.QtWidgets import QLabel

        config = self.window.config
        config.set("new_chat_agent", "claude")  # Set up in Welcome.
        used = []
        with (
            patch.object(agent_once, "installed_agents", lambda: ["codex", "claude"]),
            patch("shutil.which", return_value="/usr/bin/agent"),
        ):
            dialog = ensure(self.window, used.append)
            self.assertIsInstance(dialog, HelperDialog)
            self.assertEqual(dialog.choices[0][0], "claude")
            self.assertEqual(
                dialog.list.item(0).text(), "Claude Code (your sidebar agent)"
            )
            # The difference, in one line.
            texts = [label.text() for label in dialog.findChildren(QLabel)]
            self.assertIn(
                "Claude Code is your agent in the sidebar, where it chats and can "
                "use your tabs; as the helper it only answers these questions, "
                "with no browser access.",
                texts,
            )
            self.assertEqual(dialog.use_button.text(), "Use Claude Code")
            dialog.use_button.click()
            self.assertEqual(config.get("watch_agent"), "claude")
            self.assertEqual(used[0][0], "claude")
            # Agents → Helper Assistant says which is the sidebar's.
            self.window._fill_helper_menu()
            self.assertEqual(
                [a.text() for a in self.window.helper_menu.actions()],
                ["Codex", "Claude Code (your sidebar agent)"],
            )

    def test_installed_agents_count_and_none_says_so(self):
        with patch.object(agent_once, "installed_agents", lambda: ["codex", "claude"]):
            self.assertEqual(
                agent_once.helper_choices(self.window.config),
                [("codex", "Codex"), ("claude", "Claude Code")],
            )
        self.window._fill_helper_menu()
        (none,) = self.window.helper_menu.actions()
        self.assertFalse(none.isEnabled())


class HelperJobsLeaveNoTraceTests(unittest.TestCase):
    def test_codex_runs_ephemeral_in_its_own_empty_folder(self):
        from unittest.mock import patch as patched

        with patched.object(agent_once, "codex_ephemeral", lambda: True):
            self.assertEqual(
                agent_once.without_saving(agent_once.agent_commands()["codex"]),
                ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "-"],
            )
        with patched.object(agent_once, "codex_ephemeral", lambda: False):
            self.assertNotIn(
                "--ephemeral",
                agent_once.without_saving(agent_once.agent_commands()["codex"]),
            )
        self.assertIn("--no-session-persistence", agent_once.agent_commands()["claude"])
        folder = agent_once.helper_folder()
        self.assertTrue(folder.startswith(__import__("tempfile").gettempdir()))
        self.assertEqual(__import__("os").stat(folder).st_mode & 0o777, 0o700)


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
        # No helper chosen yet: your agent in the sidebar, not the first found.
        with patch("shutil.which", return_value="/usr/bin/agent"):
            command = agent_once.agent_command(Config(new_chat_agent="codex"))
        self.assertEqual(command[:2], ["codex", "exec"])


if __name__ == "__main__":
    unittest.main()
