"""Start-page proposals from a task, for tests of proposals a person reviews."""

import json

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.agents.proposals.start_page_format import EXAMPLE


class PageProposalFixture:
    """TaskProfileFixture with a granted task that proposes a start page."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    request = TaskProfileFixture.request

    def command(self, name, *, client=None, **arguments):
        future = (client or self.service.broker).submit(name, **arguments)
        self.wait_for(future.done)
        return future.result()

    def propose(self, task=None, request="one", source=None):
        task = task or self.command("task.create", objective="Design my new-tab page")
        receipt = self.command(
            "start_page.propose",
            task_id=task.task_id,
            request_id=request,
            source=source or json.dumps(EXAMPLE),
        )
        return task, receipt
