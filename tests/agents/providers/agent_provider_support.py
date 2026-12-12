"""A chat with a deterministic external agent, for tests of agent providers."""

import sys
from types import SimpleNamespace

import repo

from agents.tasks.task_service_support import TaskServiceFixture
from browser.agents.chat.agent_sidebar import AgentSidebar
from browser.agents.gateway.agent_gateway import AgentGateway
from browser.agents.providers.agent_providers import AgentProviders
from browser.agents.providers.codex_provider import CodexProvider


class AgentProviderFixture:
    """TaskServiceFixture with a stand-in agent runtime and a chat to drive it."""

    setUpClass = classmethod(TaskServiceFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskServiceFixture.tearDownClass.__func__)
    wait_for = TaskServiceFixture.wait_for

    def setUp(self):
        TaskServiceFixture.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        self.access = []
        registry = SimpleNamespace(
            tasks=self.service,
            agent_gateway=self.gateway,
            set_agent_access=lambda *on, **how: self.access.append((on, how)),
        )
        self.mode = "normal"
        self.drivers = []

        def factory(parent):
            driver = CodexProvider(
                parent,
                command=[
                    sys.executable,
                    str(repo.FIXTURES / "fake_codex_server.py"),
                    self.mode,
                ],
            )
            self.drivers.append(driver)
            return driver

        self.manager = AgentProviders(registry, factory=factory)
        self.sidebar = AgentSidebar(self.service, providers=self.manager)

    def tearDown(self):
        self.sidebar.detach()
        self.sidebar.close()
        self.manager.close()
        self.gateway.close()
        self.manager.deleteLater()
        TaskServiceFixture.tearDown(self)

    def chat(self, mode="normal", model=None):
        self.mode = mode
        task = self.manager.new_chat(model=model)
        self.sidebar.select_task(task)
        self.wait_for(
            lambda: (
                self.manager.status(task) == "Codex ready"
                or task not in self.manager.chats
            )
        )
        return task

    def send(self, text):
        self.sidebar.set_draft(text)
        self.sidebar.send_message()

    def complete(self, task, count=1):
        self.wait_for(
            lambda: (
                len(
                    [
                        m
                        for m in self.messages(task)
                        if m["role"] == "agent" and m["state"] == "complete"
                    ]
                )
                == count
            )
        )

    def messages(self, task):
        return self.service.messages.read(task)["messages"]
