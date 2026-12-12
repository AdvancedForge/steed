"""The agent sidebar in a browser window, for tests of agents' chat."""

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.window.browser_window import BrowserWindow


class AgentSidebarFixture:
    """TaskProfileFixture with a browser window and its agent sidebar."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command

    def sidebar(self):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        self.assertIsNone(window.agent_sidebar)
        window.agent_sidebar_action.trigger()
        self.app.processEvents()
        return window, window.agent_sidebar

    def connect_task(self, sidebar, objective="Synthetic external agent"):
        task = self.command("task.create", objective=objective)
        self.service.external_connection(task.task_id, True)
        sidebar.select_task(task.task_id)
        return task.task_id
