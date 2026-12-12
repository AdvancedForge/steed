"""The agent sidebar's HTML page, loaded and driven like a person would."""

import json

from agents.chat.agent_sidebar_support import AgentSidebarFixture


class HtmlAgentFixture:
    """AgentSidebarFixture with helpers that read, type in and click the
    sidebar page."""

    setUpClass = classmethod(AgentSidebarFixture.setUpClass.__func__)
    tearDownClass = classmethod(AgentSidebarFixture.tearDownClass.__func__)
    setUp = AgentSidebarFixture.setUp
    tearDown = AgentSidebarFixture.tearDown
    wait_for = AgentSidebarFixture.wait_for
    command = AgentSidebarFixture.command
    sidebar = AgentSidebarFixture.sidebar
    connect_task = AgentSidebarFixture.connect_task

    def value(self, sidebar, script):
        results = []
        sidebar.surface.page.runJavaScript(script, results.append)
        self.wait_for(lambda: bool(results))
        return results[0]

    def loaded(self):
        window, sidebar = self.sidebar()
        self.wait_for(lambda: sidebar.surface.ready)
        self.wait_for(lambda: self.value(sidebar, "!!state"))
        return window, sidebar

    def input(self, sidebar, text):
        self.value(
            sidebar,
            f"composer.value = {json.dumps(text)}; composer.dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: sidebar.draft == text)

    def click(self, sidebar, identifier):
        self.value(
            sidebar, f"document.getElementById({json.dumps(identifier)}).click(); true"
        )
