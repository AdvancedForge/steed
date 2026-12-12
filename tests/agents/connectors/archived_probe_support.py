"""A finished task whose app call is checked again later, for tests of archived checks."""

from qt_test_support import application

from agents.connectors.connector_support import ConnectorFixture
from browser.agents.connectors.connectors import ConnectorOutcome


class ArchivedProbeFixture:
    """ConnectorFixture with a finished source task and a follow-up task that
    may check its result."""

    setUp = ConnectorFixture.setUp
    tearDown = ConnectorFixture.tearDown
    execute = ConnectorFixture.execute
    reconcile = ConnectorFixture.reconcile
    wait_for = ConnectorFixture.wait_for
    resolve = ConnectorFixture.resolve
    client = ConnectorFixture.client
    call = ConnectorFixture.call
    finished = ConnectorFixture.finished
    gate = ConnectorFixture.gate

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def source(self):
        self.behavior = lambda request, cancel: ConnectorOutcome("uncertain")
        client, _, artifact = self.client()
        self.call(client, artifact)
        receipt = self.finished(client)
        self.service._finish_task(client.task_id)
        return client, artifact, receipt

    def followup(self, source, artifact=None, *, evidence=True, approve=True, **limits):
        task = self.service._create("Check a previous result")
        self.service._request_recovery(task.task_id)
        self.service.approve_recovery(
            task.task_id,
            source.task_id,
            [artifact.artifact_id] if artifact else [],
            evidence=evidence,
        )
        if approve:
            self.authorize(task.task_id, **limits)
        return self.service.client(task.task_id)

    def authorize(self, task_id, **limits):
        grant = self.service._request_grant(
            task_id,
            {
                "actions": ["app"],
                "connector_permissions": [
                    {
                        "connector": "documents",
                        "tool": "create",
                        "effect": "read",
                        "destination": "workspace-a",
                    }
                ],
                **limits,
            },
        )
        self.assertEqual(grant.status, "requested")
        self.service.approve_grant(task_id, grant.grant_id)
        return grant

    def probe(self, client, request_id="history-check", source_request_id="document-1"):
        return self.resolve(
            client.submit(
                "app.reconcile_history",
                request_id=request_id,
                source_request_id=source_request_id,
            )
        )
