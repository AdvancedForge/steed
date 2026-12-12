"""A task with a data panel in a browser window, for tests of panels."""

import json
from copy import deepcopy

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.agents.panels.data_panel_format import PANEL_EXAMPLE
from browser.window.browser_window import BrowserWindow


class DataPanelFixture:
    """TaskProfileFixture with helpers that create a task, its sources and
    artifacts, and a window to show its panel."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command
    request = TaskProfileFixture.request

    def task(self, *, grant=True):
        task = self.command("task.create", objective="Synthetic profile dashboard")
        if grant:
            requested = self.request(
                task.task_id, actions=["artifact"], max_operations=1000
            )
            self.service.approve_grant(task.task_id, requested.grant_id)
        return task

    def artifact(self, task, content="SYNTHETIC_DRAFT"):
        return self.command(
            "artifact.store",
            task_id=task.task_id,
            title="Synthetic source",
            content=content,
            format="text",
        )

    def source(self, artifact=None):
        document = deepcopy(PANEL_EXAMPLE)
        if artifact:
            document["widgets"][1]["artifact_id"] = artifact.artifact_id
        else:
            document["widgets"] = document["widgets"][:1]
        return json.dumps(document)

    def approve(self, receipt, profile="work"):
        return self.service.data_panels.resolve(
            receipt.task_id, receipt.request_id, approve=True, profile=profile
        )

    def window(self, profile="work"):
        window = BrowserWindow()
        self.windows.append(window)
        window._switch_to_profile(profile)
        window.show()
        return window
