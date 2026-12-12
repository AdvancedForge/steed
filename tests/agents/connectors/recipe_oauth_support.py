"""A synthetic OAuth recipe and token endpoint; no real accounts or secrets."""

import json
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app_connector_support import MemorySecrets
from recipe_support import TOKEN, SyntheticRecipeHttp, recipe_data

from browser.agents.connectors.app_accounts import AccountStore
from browser.agents.connectors.connector_recipes import RecipeStore, parse_recipe
from browser.agents.connectors.connectors import ConnectorRequest
from browser.agents.connectors.recipe_connector import RecipeConnector
from browser.agents.connectors.recipe_oauth import connect_recipe_oauth

AUTH = {
    "type": "oauth_pkce",
    "authorization_endpoint": "https://auth.fixture.example/authorize",
    "token_endpoint": "https://auth.fixture.example/token",
    "scopes": ["profile", "notes.read"],
}


REFRESH = "SYNTHETIC_REFRESH_TOKEN"


ROTATED = "SYNTHETIC_ROTATED_REFRESH"


SECRET = "SYNTHETIC_CLIENT_SECRET"


def oauth_recipe():
    data = recipe_data()
    data["authentication"] = dict(AUTH)
    data["tools"].append(
        {
            "name": "list_notes",
            "description": "Read this account's notes",
            "method": "GET",
            "path": "/notes",
            "response": [{"label": "notes", "pointer": "/items"}],
        }
    )
    return parse_recipe(json.dumps(data).encode())


class OAuthHttp(SyntheticRecipeHttp):
    def __init__(self):
        super().__init__()
        self.posts, self.access, self.rotated = [], TOKEN, TOKEN + "_ROTATED"
        self.token_change, self.no_refresh, self.credential_echo = {}, False, False
        self.on_post = None
        self.request_headers = {}

    def request(self, method, url, *, headers=None, body=None, cancelled=None):
        if method == "POST":
            assert url == AUTH["token_endpoint"]
            assert headers == {"Content-Type": "application/x-www-form-urlencoded"}
            params = parse_qs(body.decode())
            self.posts.append(params)
            if self.on_post:
                self.on_post()
            refresh = params["grant_type"] == ["refresh_token"]
            self.access = self.rotated if refresh else TOKEN
            result = {
                "token_type": "Bearer",
                "access_token": self.access,
                "expires_in": 3600,
                "scope": " ".join(AUTH["scopes"]),
            }
            if not self.no_refresh:
                result["refresh_token"] = ROTATED if refresh else REFRESH
            return {**result, **self.token_change}
        assert headers == {
            **self.request_headers,
            "Authorization": "Bearer " + self.access,
        }
        self.calls.append((method, url, headers, body))
        if url.endswith("/me"):
            return {"id": self.subject, "email": self.label}
        if urlsplit(url).path == "/notes":
            later = bool(urlsplit(url).query)
            return {
                "items": [
                    {
                        "id": "note-2" if later else "note-1",
                        "title": "Next synthetic note" if later else "Synthetic note",
                    }
                ],
                "next": None if later else "PAGE_2/+?=&",
            }
        return (
            {**self.body, "body": SECRET + " " + ROTATED}
            if self.credential_echo
            else self.body
        )


class RecipeOAuthFixture:
    """An OAuth recipe connected to an account in a temporary folder."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.recipe = oauth_recipe()
        self.catalog = RecipeStore(self.root / "recipes.json")
        self.catalog.install(self.recipe)
        self.secrets = MemorySecrets()
        self.store = AccountStore(self.root / "accounts.json", self.secrets)
        self.client_path = self.root / "client.json"
        self.client_path.write_text(
            json.dumps({"client_id": "SYNTHETIC_CLIENT", "client_secret": SECRET})
        )
        self.http, self.cancelled = OAuthHttp(), threading.Event()

    def authorize(self, endpoint, client_id, scopes, cancelled):
        self.assertEqual(endpoint, AUTH["authorization_endpoint"])
        self.assertEqual(client_id, "SYNTHETIC_CLIENT")
        self.assertEqual(scopes, tuple(AUTH["scopes"]))
        return "SYNTHETIC_CODE", "SYNTHETIC_VERIFIER", "http://127.0.0.1:12345/callback"

    def connect(self, path="default"):
        return connect_recipe_oauth(
            self.recipe,
            self.catalog,
            self.store,
            self.client_path if path == "default" else path,
            ["read_note", "list_notes"],
            self.cancelled,
            http=self.http,
            authorize=self.authorize,
        )

    def connector(self, account):
        return RecipeConnector(
            self.recipe, self.catalog, account, self.store, http=self.http
        )

    def read(self, connector, name="read_note", destination="note-1"):
        definition = next(t for t in connector.tools() if t.tool == name)
        return definition.execute(
            ConnectorRequest(
                "request",
                connector.account.connector,
                name,
                "read",
                destination,
                None,
                operation_id="operation",
            ),
            self.cancelled,
        )
