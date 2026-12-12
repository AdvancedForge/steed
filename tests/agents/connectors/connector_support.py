"""A task service with a synthetic documents connector, for tests of app calls."""

import tempfile
import threading
import time
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application

from browser.agents.connectors.connectors import (
    ConnectorOutcome,
    ConnectorRegistry,
    ConnectorTool,
)
from browser.agents.tasks.task_service import TaskService


class ConnectorFixture:
    """A task service in a temporary folder whose "documents" connector records
    calls and answers as each test sets behavior and probe_behavior."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "tasks.sqlite"
        self.registry = ConnectorRegistry()
        self.calls, self.probes = [], []
        self.behavior = lambda request, cancel: ConnectorOutcome(
            reference="doc-" + request.request_id
        )
        self.probe_behavior = lambda probe, cancel: ConnectorOutcome(
            reference="doc-" + probe.request_id
        )
        self.registry.register(
            ConnectorTool(
                "documents",
                "create",
                "write",
                "Create a document in the approved workspace",
                True,
                self.execute,
                self.reconcile,
            )
        )
        self.registry.register(
            ConnectorTool(
                "documents",
                "read",
                "read",
                "Read the approved document",
                False,
                lambda request, cancel: ConnectorOutcome(text="REMOTE_DOCUMENT"),
            )
        )
        self.service = TaskService(self.path, connectors=self.registry)
        self.gates = []

    def tearDown(self):
        for gate in self.gates:
            gate.set()
        self.wait_for(lambda: not self.service._connector_jobs)
        self.service.close()
        sip.delete(self.service)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.directory.cleanup()

    def execute(self, request, cancel):
        self.calls.append(request)
        return self.behavior(request, cancel)

    def reconcile(self, probe, cancel):
        self.probes.append(probe)
        return self.probe_behavior(probe, cancel)

    def wait_for(self, predicate):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.002)
        self.fail("Connector fixture did not settle")

    def resolve(self, future):
        self.wait_for(future.done)
        return future.result()

    def client(
        self,
        *,
        effect="write",
        tool="create",
        destination="workspace-a",
        actions=("artifact", "app"),
        **limits,
    ):
        task = self.service._create("Use a synthetic app")
        scope = {
            "actions": list(actions),
            "connector_permissions": [
                {
                    "connector": "documents",
                    "tool": tool,
                    "effect": effect,
                    "destination": destination,
                }
            ],
            **limits,
        }
        grant = self.service._request_grant(task.task_id, scope)
        self.service.approve_grant(task.task_id, grant.grant_id)
        client = self.service.client(task.task_id)
        artifact = (
            self.resolve(
                client.submit(
                    "artifact.store", title="Draft", content="PRIVATE_DOCUMENT_BODY"
                )
            )
            if "artifact" in actions
            else None
        )
        return client, grant.grant_id, artifact

    def call(self, client, artifact, **changes):
        args = {
            "connector": "documents",
            "tool": "create",
            "request_id": "document-1",
            "destination": "workspace-a",
            "artifact_id": artifact.artifact_id,
        }
        args.update(changes)
        return self.resolve(client.submit("app.call_tool", **args))

    def finished(self, client, request_id="document-1"):
        self.wait_for(
            lambda: (client.task_id, request_id) not in self.service._connector_jobs
        )
        return self.service.connector_store.get(client.task_id, request_id)

    def gate(self):
        gate = threading.Event()
        self.gates.append(gate)
        return gate
