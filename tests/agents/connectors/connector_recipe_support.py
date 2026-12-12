"""A recipe store and connector in a temporary folder; synthetic accounts only."""

import tempfile
import threading
from pathlib import Path

from app_connector_support import MemorySecrets
from recipe_support import TOKEN, SyntheticRecipeHttp, recipe

from browser.agents.connectors.app_accounts import AccountStore
from browser.agents.connectors.connector_recipes import RecipeStore
from browser.agents.connectors.recipe_connector import connect_recipe


class RecipeStoreFixture:
    """A recipe store, account store and synthetic API for connecting recipes."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.addCleanup(self.directory.cleanup)
        self.catalog = RecipeStore(self.root / "recipes.json")
        self.recipe = recipe()
        self.catalog.install(self.recipe)
        self.secrets = MemorySecrets()
        self.accounts = AccountStore(self.root / "accounts.json", self.secrets)
        self.http = SyntheticRecipeHttp()

    def connect(self):
        return connect_recipe(
            self.recipe,
            self.catalog,
            self.accounts,
            TOKEN,
            ("read_note",),
            threading.Event(),
            http=self.http,
        )
