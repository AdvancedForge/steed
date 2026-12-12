"""A task store in a temporary folder, for tests of stored tasks."""

import tempfile
from pathlib import Path

from browser.agents.tasks.task_store import TaskStore


class TaskStoreFixture:
    """A task store in a temporary folder."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "tasks.sqlite"
        self.store = TaskStore(self.path)

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()
