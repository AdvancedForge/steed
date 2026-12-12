"""Panels that take inputs from the person, for tests of panel inputs."""

import json
from copy import deepcopy

from agents.panels.data_panel_support import DataPanelFixture
from browser.agents.panels.data_panel_format import FORM_EXAMPLE


class PanelInputFixture:
    """DataPanelFixture with a panel proposal whose inputs a person fills in."""

    setUpClass = classmethod(DataPanelFixture.setUpClass.__func__)
    tearDownClass = classmethod(DataPanelFixture.tearDownClass.__func__)
    setUp = DataPanelFixture.setUp
    tearDown = DataPanelFixture.tearDown
    command = DataPanelFixture.command
    request = DataPanelFixture.request
    wait_for = DataPanelFixture.wait_for
    task = DataPanelFixture.task
    artifact = DataPanelFixture.artifact
    window = DataPanelFixture.window
    approve = DataPanelFixture.approve

    def proposal(self, task, artifact=None):
        document = deepcopy(FORM_EXAMPLE)
        if artifact:
            document["widgets"].insert(
                0,
                {
                    "id": "summary",
                    "kind": "text",
                    "title": "Summary",
                    "artifact_id": artifact.artifact_id,
                },
            )
        return self.command(
            "panel.propose",
            task_id=task.task_id,
            request_id="inputs",
            source=json.dumps(document),
        )

    def enabled(self):
        task = self.task(grant=False)
        receipt = self.proposal(task)
        self.assertEqual(self.service.messages.summary(task.task_id)["pending"], 1)
        self.approve(receipt)
        self.service.external_connection(task.task_id, True)
        return task, self.service.data_panels.profile_key("work")
