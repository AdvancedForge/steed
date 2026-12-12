"""Help me write: shown first, inserted only on Insert, never in secrets."""

import unittest
from unittest.mock import patch

from browser.window.browser_window import BrowserWindow
from page_tools.writing_help_support import FakeOnce, WritingHelpFixture


class WritingHelpTests(WritingHelpFixture, unittest.TestCase):
    def value(self, script):
        found = []
        self.tab.page().runJavaScript(script, found.append)
        self.wait(lambda: found)
        return found[0]

    def test_rewrite_is_shown_then_inserted_and_secrets_are_refused(self):
        shown = []
        with (
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["fake"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeOnce),
            patch.object(
                BrowserWindow,
                "_present_dialog",
                lambda self, dialog, **_: shown.append(dialog),
            ),
        ):
            self.value("document.getElementById('p').focus(); true")
            self.window.help_me_write(self.tab)
            self.wait(lambda: "card fields" in self.window.status_bar.currentMessage())
            self.assertEqual(shown, [])
            self.value("document.getElementById('t').focus(); true")
            self.window.help_me_write(self.tab)
            self.wait(lambda: shown)
            dialog = shown[0]
            self.assertEqual(
                dialog.original.toPlainText(), "hello wrold, see you tomorow"
            )
            dialog.ask("Fix spelling, grammar and punctuation only.")
            self.wait(lambda: dialog.insert.isEnabled())
            self.assertIn("hello wrold", FakeOnce.asked[-1])
            self.assertNotIn("secret", FakeOnce.asked[-1])
            # Nothing changes before Insert.
            self.assertEqual(
                self.value("document.getElementById('t').value"),
                "hello wrold, see you tomorow",
            )
            dialog.put_in()
            self.wait(
                lambda: (
                    self.value("document.getElementById('t').value")
                    == "Hello world, see you tomorrow."
                )
            )


if __name__ == "__main__":
    unittest.main()
