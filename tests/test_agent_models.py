"""Choosing each connected agent's model in Steed: the lists, your own
model names, the remembered choice, and Codex's own list of its models."""

import os
import stat
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from qt_test_support import WAIT_SECONDS, application

from services import agent_models
from services.agent_models import (
    CodexModelList,
    add_own,
    choose,
    chosen,
    listed,
    options,
    remember_list,
)


class Config(dict):
    def set(self, key, value):
        self[key] = value


FAKE_CODEX = textwrap.dedent(
    """\
    #!{python}
    import json, sys
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("id") == 1:
            print(json.dumps({{"id": 1, "result": {{"userAgent": "fake"}}}}), flush=True)
        elif message.get("id") == 2:
            print(json.dumps({{"id": 2, "result": {{"data": [
                {{"model": "gpt-6.2-sol", "displayName": "GPT-6.2-Sol", "isDefault": True}},
                {{"model": "gpt-6.2-astra", "displayName": "GPT-6.2-Astra"}},
                {{"model": "secret", "displayName": "Hidden", "hidden": True}},
                {{"model": "bad name!", "displayName": "Bad"}}
            ]}}}}), flush=True)
    """
)


class ChoiceTests(unittest.TestCase):
    def test_claude_code_offers_its_aliases_and_your_own(self):
        config = Config()
        ids = [model for model, _ in options(config, "claude")]
        self.assertEqual(ids, ["", "fable", "opus", "sonnet", "haiku"])
        add_own(config, "claude", "claude-opus-5-5")
        self.assertEqual(chosen(config, "claude"), "claude-opus-5-5")
        self.assertIn("claude-opus-5-5", [m for m, _ in options(config, "claude")])
        choose(config, "claude", "")
        self.assertIsNone(chosen(config, "claude"))
        with self.assertRaises(ValueError):
            add_own(config, "claude", "rm -rf /")

    def setUp(self):
        # Codex's own config is read for its default: an empty one here.
        self.codex_home = tempfile.TemporaryDirectory()
        patcher = patch.dict(os.environ, {"CODEX_HOME": self.codex_home.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.codex_home.cleanup)

    def test_codex_default_names_the_model_your_config_sets(self):
        config = Config()
        remember_list(
            config,
            "codex",
            [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.1-terra", "GPT-6.1-Terra")],
            "gpt-6.2-sol",
        )
        settings = Path(self.codex_home.name) / "config.toml"
        settings.write_text(
            'model = "gpt-6.1-terra"  # cheaper\nmodel_reasoning_effort = "low"\n'
            '[profiles.big]\nmodel = "gpt-6.2-astra"\n'
        )
        self.assertEqual(
            options(config, "codex", "Codex")[0],
            ("", "Codex's default (GPT-6.1-Terra)"),
        )
        # Asked again and again (each keystroke in the agent panel), the file
        # is read only once it has changed.
        read = Path.read_text
        with patch.object(Path, "read_text", autospec=True, side_effect=read) as reads:
            for _ in range(3):
                self.assertEqual(
                    options(config, "codex", "Codex")[0],
                    ("", "Codex's default (GPT-6.1-Terra)"),
                )
        self.assertEqual(reads.call_count, 0)
        # A model Codex didn't list is named as written; none set: Codex's own.
        settings.write_text('model = "gpt-7-preview"\n')
        self.assertEqual(
            options(config, "codex", "Codex")[0],
            ("", "Codex's default (gpt-7-preview)"),
        )
        settings.write_text('[profiles.big]\nmodel = "gpt-6.2-astra"\n')
        self.assertEqual(
            options(config, "codex", "Codex")[0], ("", "Codex's default (GPT-6.2-Sol)")
        )

    def test_reported_lists_with_their_default(self):
        config = Config()
        self.assertEqual(options(config, "codex", "Codex"), [("", "Codex's default")])
        remember_list(config, "codex", [("gpt-6.2-sol", "GPT-6.2-Sol")], "gpt-6.2-sol")
        self.assertEqual(
            options(config, "codex", "Codex"),
            [("", "Codex's default (GPT-6.2-Sol)"), ("gpt-6.2-sol", "GPT-6.2-Sol")],
        )
        self.assertEqual(options(config, "model:Local"), [])
        self.assertEqual(options(config, "web:ChatGPT"), [])
        choose(config, "acp:Gemini", "gemini-3-pro")
        self.assertIn(("gemini-3-pro", "gemini-3-pro"), options(config, "acp:Gemini"))

    def test_broken_settings_are_ignored(self):
        config = Config(
            agent_models={"codex": "bad name!"},
            agent_model_lists={"codex": "nonsense"},
            agent_model_extra={"codex": ["fine-1", 4]},
        )
        self.assertIsNone(chosen(config, "codex"))
        self.assertEqual(listed(config, "codex"), [])
        self.assertIn(("fine-1", "fine-1"), options(config, "codex", "Codex"))


class CodexListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    setUp = ChoiceTests.setUp  # Never your own Codex config.

    def test_codex_lists_its_models(self):
        import sys

        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "codex"
            program.write_text(FAKE_CODEX.format(python=sys.executable))
            program.chmod(program.stat().st_mode | stat.S_IEXEC)
            config = Config()
            fetch = CodexModelList(config, program=str(program))
            done = []
            fetch.done.connect(lambda: done.append(True))
            fetch.start()
            end = time.monotonic() + WAIT_SECONDS
            while not done and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertEqual(done, [True])
        self.assertEqual(
            listed(config, "codex"),
            [("gpt-6.2-sol", "GPT-6.2-Sol"), ("gpt-6.2-astra", "GPT-6.2-Astra")],
        )
        self.assertEqual(
            options(config, "codex", "Codex")[0][1], "Codex's default (GPT-6.2-Sol)"
        )
        self.assertLess(agent_models.list_age(config, "codex"), 60)

    def test_whoever_asked_may_close_before_codex_answers(self):
        import sys
        from unittest.mock import patch

        from PyQt6.QtCore import QObject

        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "codex"
            program.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
            program.chmod(program.stat().st_mode | stat.S_IEXEC)

            class Panel(QObject):
                told = []

                def publish(self):
                    Panel.told.append(True)

            panel = Panel()
            with (
                patch.object(agent_models, "FETCH_MS", 300),
                patch("shutil.which", return_value=str(program)),
            ):
                listing = agent_models.list_codex_models(Config(), panel.publish)
            from PyQt6 import sip

            sip.delete(panel)  # Closed before Codex answers.
            end = time.monotonic() + 3
            while not listing.finished and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertTrue(listing.finished)
            self.assertEqual(Panel.told, [])

    def test_without_codex_it_just_finishes(self):
        config = Config()
        fetch = CodexModelList(config, program="no-such-codex-here")
        done = []
        fetch.done.connect(lambda: done.append(True))
        fetch.start()
        self.assertEqual(done, [True])
        self.assertEqual(listed(config, "codex"), [])


if __name__ == "__main__":
    unittest.main()
