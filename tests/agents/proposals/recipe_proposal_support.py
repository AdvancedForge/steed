"""A task that proposes recipes for synthetic apps, for tests of recipe proposals."""

import base64
import hashlib
import tempfile
import time
from pathlib import Path

from app_connector_support import MemorySecrets
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application
from recipe_support import SyntheticRecipeHttp, recipe

from browser.agents.connectors.app_accounts import AccountStore
from browser.agents.connectors.app_connections import AppConnections
from browser.agents.tasks.task_service import TaskService


class RecipeProposalFixture:
    """A task service and account store in a temporary folder, with a task
    allowed to propose recipes."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.secrets = MemorySecrets()
        self.accounts = AccountStore(self.root / "accounts.json", self.secrets)
        self.http = SyntheticRecipeHttp()
        self.manager = AppConnections(
            self.accounts.path,
            store=self.accounts,
            providers=(),
            recipe_http_factory=lambda recipe: self.http,
        )
        self.service = TaskService(
            self.root / "tasks.sqlite",
            connectors=self.manager.connectors,
            connections=self.manager,
        )
        self.manager.task_service = self.service
        self.client = self.task()
        self.dialogs = []

    def tearDown(self):
        if self.http.gate:
            self.http.gate.set()
        self.wait_for(
            lambda: not self.manager.busy and not self.service._connector_jobs
        )
        for dialog in self.dialogs:
            if not sip.isdeleted(dialog):
                dialog.close()
                sip.delete(dialog)
        self.manager.close()
        self.service.close()
        sip.delete(self.manager)
        sip.delete(self.service)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.directory.cleanup()

    def wait_for(self, condition):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.002)
        self.fail("Recipe fixture did not settle")

    def call(self, command, client=None, **args):
        future = (client or self.client).submit(command, **args)
        self.wait_for(future.done)
        return future.result()

    def task(self, actions=None, **scope):
        task = self.service._create("Design a synthetic service connection")
        grant = self.service._request_grant(
            task.task_id, {"actions": actions or ["workspace", "connector"], **scope}
        )
        self.service.approve_grant(task.task_id, grant.grant_id)
        return self.service.client(task.task_id)

    def upload(self, raw=None, name="recipe.json"):
        raw = raw or recipe().raw
        item = self.call(
            "workspace.begin",
            name=name,
            media_type="application/json",
            byte_count=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        self.call(
            "workspace.write",
            file_id=item.file_id,
            offset=0,
            data_base64=base64.b64encode(raw).decode(),
        )
        return self.call("workspace.seal", file_id=item.file_id)
