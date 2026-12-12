"""A browser window with a web chat open, for tests of chats in tabs and the sidebar."""

from PyQt6.QtCore import QUrl

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.window.browser_window import BrowserWindow


class WebChatFixture:
    """TaskProfileFixture with a browser window and helpers to open a chat in it."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command

    def window(self):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        return window

    def chat(self, window, html="<textarea></textarea>"):
        view = window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        view.loadFinished.connect(loaded.append)
        view.setHtml(html, QUrl("https://chatgpt.com/"))
        self.wait_for(lambda: loaded and view.url().host() == "chatgpt.com")
        return view

    def value(self, view, script):
        result = []
        view.page().runJavaScript(script, result.append)
        self.wait_for(lambda: bool(result))
        return result[0]
