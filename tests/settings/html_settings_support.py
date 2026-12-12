"""Steed's HTML settings page in a real window, for tests of Steed's own pages."""

import json

from agents.tasks.task_profile_support import TaskProfileFixture

from browser.window.browser_window import BrowserWindow


class HtmlSettingsFixture:
    """TaskProfileFixture with helpers that open the settings page in a browser
    window, read it and click in it."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for

    def loaded(self, *, section="general"):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        window._open_settings(section)
        dialog = window.settings_dialog
        self.wait_for(lambda: dialog.surface.ready)
        self.wait_for(lambda: self.value(dialog, "!!state"))
        return window, dialog

    def value(self, dialog, script):
        result = []
        dialog.surface.page.runJavaScript(script, result.append)
        self.wait_for(lambda: bool(result))
        return result[0]

    def click(self, dialog, identifier):
        self.value(
            dialog, f"document.getElementById({json.dumps(identifier)}).click(); true"
        )

    def choose(self, dialog, key, value):
        """Pick a choice from a list, as a person does."""
        self.value(
            dialog,
            f"(() => {{ const f = document.getElementById({json.dumps(key)});"
            f" f.value = {json.dumps(value)}; f.dispatchEvent(new Event('change'));"
            " return true; })()",
        )
