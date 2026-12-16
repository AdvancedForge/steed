"""A task service on a synthetic "work" profile, for tests that drive pages in it."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage
from qt_test_support import keep_directory

from agents.tasks.task_service_support import TaskServiceFixture
from browser.config import Config
from browser.profiles.profile_manager import ProfileManager


class TaskProfileFixture:
    """A profile manager with a "work" profile in a temporary home, its task
    service, and the local page server of TaskServiceFixture."""

    # Settings → Agents → When an agent asks for approval, for a test class
    # that says so: "page" for tests of the questions themselves (they open
    # at once, beside the page); None leaves Steed's default (they wait in
    # the agent sidebar, with a notification).
    approvals = None

    setUpClass = classmethod(TaskServiceFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskServiceFixture.tearDownClass.__func__)
    wait_for = TaskServiceFixture.wait_for
    command = TaskServiceFixture.command
    request = TaskServiceFixture.request

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch.object(Path, "home", return_value=Path(self.directory.name))
        self.home.start()
        self.config = Config()
        self.config.update(
            {"home_page": "about:blank", "restore_tabs_on_startup": False}
        )
        if getattr(self, "approvals", None):
            self.config.set("agent_approvals", self.approvals)
        self.manager = ProfileManager(self.config)
        self.manager.create_profile("work")
        self.registry = self.manager.registry
        self.profile = self.registry.get("work")
        self.service = self.registry.tasks
        self.pages = []
        self.windows = []
        self.requests.clear()
        type(self).page_fixtures = {}
        type(self).post_responses = {}
        type(self).posted = []

    def tearDown(self):
        for page in self.pages:
            if not sip.isdeleted(page):
                sip.delete(page)
        for window in self.windows:
            window.close()
            sip.delete(window)
        self.manager.close()
        sip.delete(self.manager)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def named_request(self):
        task = self.command("task.create", objective="Read synthetic signed-in content")
        grant = self.request(task.task_id, profile="existing:work")
        return task.task_id, grant.grant_id

    def page(self):
        page = QWebEnginePage(self.profile)
        self.pages.append(page)
        return page

    def load(self, page, path, success=True):
        finished = []
        page.loadFinished.connect(finished.append)
        try:
            page.setUrl(QUrl(self.origin + path))
            self.wait_for(lambda: bool(finished))
            self.assertEqual(finished[-1], success)
        finally:
            page.loadFinished.disconnect(finished.append)

    def navigate(self, task_id, session_id, path, success=True):
        self.command(
            "session.navigate",
            task_id=task_id,
            session_id=session_id,
            url=self.origin + path,
        )
        self.wait_for(
            lambda: self.service.backend.inspect(session_id).load_success is success
        )
