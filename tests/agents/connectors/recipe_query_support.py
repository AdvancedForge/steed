"""Synthetic typed-read recipes and the API that answers them; no real accounts."""

import copy
import json
import tempfile
import threading
from pathlib import Path

from app_connector_support import MemorySecrets
from recipe_support import TOKEN

from browser.agents.connectors.app_accounts import AccountStore
from browser.agents.connectors.app_oauth import ApiError
from browser.agents.connectors.connector_recipes import (
    RECIPE_QUERY_EXAMPLE,
    RecipeStore,
    parse_recipe,
)
from browser.agents.connectors.connectors import ConnectorRequest
from browser.agents.connectors.recipe_connector import RecipeConnector, connect_recipe


def query_data(**changes):
    data = copy.deepcopy(RECIPE_QUERY_EXAMPLE)
    data.update(changes)
    return data


def parse(data):
    return parse_recipe(json.dumps(data).encode())


class QueryRecipeHttp:
    """Synthetic typed read endpoint; every request body is recorded exactly."""

    def __init__(self):
        self.calls, self.bodies, self.subject, self.label = [], [], "u-1", "a@b.test"
        self.pages = [
            {"items": [{"id": "n1"}], "cursor": "PAGE-2"},
            {"items": [], "cursor": ""},
        ]
        self.error = None
        self.gate = None
        self.entered = threading.Event()
        self.graphql = {"data": {"note": {"id": "n1", "title": "T", "body": "B"}}}
        self.fail = False

    def request(self, method, url, *, headers=None, body=None, cancelled=None):
        if cancelled is not None and cancelled.is_set():
            raise ApiError()
        self.calls.append((method, url, headers, body))
        assert headers["Authorization"] == "Bearer " + TOKEN
        if method == "GET":
            return {"id": self.subject, "email": self.label}
        assert headers["Content-Type"] == "application/json"
        payload = json.loads(body)
        self.bodies.append(payload)
        if self.fail:
            raise ApiError()
        if url.endswith("/graphql"):
            return copy.deepcopy(self.graphql)
        if self.error is not None:
            return self.error
        # Independent clients can repeat a read: paging follows the request
        # cursor, rather than consuming this fixture's process-wide call count.
        cursor = payload.get("cursor")
        index = next(
            (
                i + 1
                for i, page in enumerate(self.pages[:-1])
                if cursor and page["cursor"] == cursor
            ),
            0,
        )
        return copy.deepcopy(self.pages[index])


class TypedReadFixture:
    """A query recipe connected to a synthetic account in a temporary folder."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.addCleanup(self.directory.cleanup)
        self.catalog = RecipeStore(self.root / "recipes.json")
        self.recipe = parse(query_data())
        self.catalog.install(self.recipe)
        self.secrets = MemorySecrets()
        self.accounts = AccountStore(self.root / "accounts.json", self.secrets)
        self.http = QueryRecipeHttp()
        self.account = self.connect()
        self.tools = {
            tool.tool: tool
            for tool in RecipeConnector(
                self.recipe, self.catalog, self.account, self.accounts, http=self.http
            ).tools()
        }

    def connect(self, capabilities=("search_notes", "read_note_graphql"), http=None):
        return connect_recipe(
            self.recipe,
            self.catalog,
            self.accounts,
            TOKEN,
            capabilities,
            threading.Event(),
            http=http or self.http,
        )

    def request(self, tool="search_notes", destination="account", inputs=None):
        return ConnectorRequest(
            "read-1",
            self.account.connector,
            tool,
            "read",
            destination,
            None,
            inputs=inputs,
        )
