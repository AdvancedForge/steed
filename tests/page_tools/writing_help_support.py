"""A browser window with a page to write in, and a stand-in for the one-off agent."""

import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QTimer, pyqtSignal
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.window.browser_window import BrowserWindow

PAGE = (
    "<title>Mail</title><textarea id=t>hello wrold, see you tomorow</textarea>"
    "<input id=p type=password value=secret>"
)


class FakeOnce(QObject):
    answered = pyqtSignal(str)
    failed = pyqtSignal(str)
    used = pyqtSignal(dict)
    fell_back = pyqtSignal(str)
    asked = []

    def __init__(self, command, prompt, parent=None, **_):
        super().__init__(parent)
        FakeOnce.asked.append(prompt)
        self.running = True
        QTimer.singleShot(
            0, lambda: self.answered.emit("Hello world, see you tomorrow.")
        )

    def stop(self):
        self.running = False


class WritingHelpFixture:
    """A browser window in a temporary home with a mail-like page open."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        self.tab.loadFinished.connect(loaded.append)
        self.tab.setHtml(PAGE)
        self.wait(lambda: loaded)

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")
