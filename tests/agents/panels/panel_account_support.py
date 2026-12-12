"""Panels that read a linked account, for tests of account panels."""

import json

from app_connector_support import MemorySecrets
from recipe_support import TOKEN, SyntheticRecipeHttp, recipe

from agents.panels.data_panel_support import DataPanelFixture
from browser.agents.connectors.app_accounts import AccountStore


class AccountPanelFixture:
    """DataPanelFixture with a synthetic linked account for panels to read."""

    setUpClass = classmethod(DataPanelFixture.setUpClass.__func__)
    tearDownClass = classmethod(DataPanelFixture.tearDownClass.__func__)
    command = DataPanelFixture.command
    wait_for = DataPanelFixture.wait_for
    window = DataPanelFixture.window

    def setUp(self):
        DataPanelFixture.setUp(self)
        self.connections = self.registry.app_connections
        self.accounts = AccountStore(
            self.config.config_dir / "app_accounts.json", MemorySecrets()
        )
        self.connections.store = self.accounts
        self.http = SyntheticRecipeHttp()
        self.connections.recipe_http_factory = lambda _: self.http
        self.recipe = recipe()
        self.connections.install_recipe(self.recipe)
        self.connections.connect_recipe_account(
            self.recipe.provider, TOKEN, ["read_note"]
        )
        self.wait_for(lambda: not self.connections.busy)
        self.account = self.accounts.list()[0]
        self.service.set_connector_access(self.account.connector, "read", True)
        self.owner = self.command("task.create", objective="Reusable account dashboard")
        self.source = {
            "version": 5,
            "name": "Selected note",
            "widgets": [
                {
                    "id": "note",
                    "kind": "text",
                    "title": "Note",
                    "account": {
                        "connector": self.account.connector,
                        "tool": "read_note",
                        "destination": "note-1",
                        "inputs": {},
                    },
                }
            ],
        }
        self.key = self.service.data_panels.profile_key("work", create=True)

    def tearDown(self):
        if self.http.gate:
            self.http.gate.set()
        if not self.service._closed:
            self.wait_for(lambda: not self.service.data_panels.account_reads.inflight)
        DataPanelFixture.tearDown(self)

    def propose(self, *, allow=True):
        receipt = self.command(
            "panel.propose",
            task_id=self.owner.task_id,
            request_id="account-panel",
            source=json.dumps(self.source),
        )
        self.service.data_panels.resolve(
            self.owner.task_id,
            receipt.request_id,
            approve=True,
            profile="work",
            profile_key=self.key,
            library_access=allow,
        )
        return receipt

    def view(self):
        return self.service.data_panels.view(self.owner.task_id, "account-panel")[0]

    def refresh(self):
        self.service.data_panels.account_reads.refresh(
            self.owner.task_id, "account-panel", profile_key=self.key
        )

    def finished(self):
        self.wait_for(lambda: not self.service.data_panels.account_reads.inflight)
