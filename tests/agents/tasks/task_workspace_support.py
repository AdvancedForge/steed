"""A task workspace with synthetic files, for tests and the workspace smoke check."""

import base64
import hashlib
import json
import tempfile
import time
from pathlib import Path

from PyQt6 import sip
from qt_test_support import WAIT_SECONDS, application

from browser.agents.tasks.task_service import TaskService
from browser.agents.tasks.task_workspace import CHUNK_BYTES


class WorkspaceFixture:
    """A task service in a temporary folder with a granted workspace task, and
    helpers that write synthetic files to it."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.service = TaskService(self.root / "tasks.sqlite")
        self.client = self.task()

    def tearDown(self):
        self.service.close()
        sip.delete(self.service)
        self.temp.cleanup()

    def task(self, actions=None, **scope):
        task = self.service._create("Synthetic file task")
        grant = self.service._request_grant(
            task.task_id,
            {"actions": actions or ["workspace"], "max_operations": 1000, **scope},
        )
        self.service.approve_grant(task.task_id, grant.grant_id)
        return self.service.client(task.task_id)

    def call(self, command, client=None, **args):
        future = (client or self.client).submit(command, **args)
        deadline = time.monotonic() + WAIT_SECONDS
        while not future.done() and time.monotonic() < deadline:
            self.app.processEvents()
        return future.result(timeout=0)

    def begin(self, name, data, client=None):
        return self.call(
            "workspace.begin",
            client=client,
            name=name,
            media_type="application/octet-stream",
            byte_count=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    def file(self, name="report.bin", data=b"PRIVATE\x00\xff", client=None):
        item = self.begin(name, data, client)
        for offset in range(0, len(data), CHUNK_BYTES):
            self.call(
                "workspace.write",
                client=client,
                file_id=item.file_id,
                offset=offset,
                data_base64=base64.b64encode(
                    data[offset : offset + CHUNK_BYTES]
                ).decode(),
            )
        return self.call("workspace.seal", client=client, file_id=item.file_id)

    def package(self, **changes):
        self.file("main.py", b"raise RuntimeError('must never execute')")
        manifest = {
            "version": 1,
            "name": "custom-helper",
            "entrypoint": "main.py",
            "files": ["main.py"],
            "capabilities": [
                {
                    "connector": "google",
                    "tool": "send",
                    "effect": "send",
                    "destination": "person@example.test",
                }
            ],
            **changes,
        }
        return self.file("extension.json", json.dumps(manifest).encode())
