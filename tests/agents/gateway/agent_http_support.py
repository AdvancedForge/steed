"""A synthetic discovery file, for tests of the agents' HTTP adapter."""

import asyncio
import json
import tempfile
from pathlib import Path


class AgentHTTPFixture:
    """A temporary folder with a synthetic browser.json discovery file."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.discovery = Path(self.directory.name) / "browser.json"
        self.discovery.write_text(
            json.dumps({"version": 1, "socket": "/unused", "token": "synthetic"})
        )
        self.discovery.chmod(0o600)
        self.connections = []
        self.pending = asyncio.Event()

    def tearDown(self):
        self.directory.cleanup()
