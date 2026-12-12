"""A task with an installed write recipe, for tests of reviewed writes to apps."""

from recipe_support import WriteRecipeHttp, write_recipe

from agents.proposals.recipe_proposal_support import RecipeProposalFixture
from browser.agents.connectors.recipe_connector import RecipeConnector


class RecipeWriteFixture:
    """RecipeProposalFixture with a write recipe installed for a synthetic app.
    setUp installs write_recipe() from this module: tests patch it here to
    install another recipe."""

    setUpClass = RecipeProposalFixture.__dict__["setUpClass"]
    tearDown = RecipeProposalFixture.tearDown
    wait_for = RecipeProposalFixture.wait_for
    call = RecipeProposalFixture.call
    upload = RecipeProposalFixture.upload

    def setUp(self):
        RecipeProposalFixture.setUp(self)
        self.http = WriteRecipeHttp()
        self.recipe = write_recipe()
        self.manager.install_recipe(self.recipe)
        self.manager.connect_recipe_account(
            self.recipe.provider,
            "SYNTHETIC_RECIPE_TOKEN",
            [t.name for t in self.recipe.tools],
        )
        self.wait_for(lambda: not self.manager.busy)
        self.assertFalse(self.manager.failure)
        self.account = self.accounts.list()[0]
        self.adapter = RecipeConnector(
            self.recipe,
            self.manager.recipes,
            self.account,
            self.accounts,
            http=self.http,
        )

    def task(self, actions=None, **scope):
        task = self.service._create("Synthetic recipe action")
        grant = self.service._request_grant(
            task.task_id, {"actions": actions or ["workspace", "connector"], **scope}
        )
        if grant.status == "requested":
            self.service.approve_grant(task.task_id, grant.grant_id)
        return self.service.client(task.task_id)

    def write_task(
        self, tool="create_note", destination="account", effect="write", *, probe=False
    ):
        permissions = [
            {
                "connector": self.account.connector,
                "tool": tool,
                "effect": effect,
                "destination": destination,
            }
        ]
        if probe:
            permissions.append({**permissions[0], "effect": "read"})
        client = self.task(["app", "artifact"], connector_permissions=permissions)
        artifact = self.call(
            "artifact.store",
            client=client,
            title='A "quoted" title',
            content='Draft with "quotes", <html> and\nnewlines',
            format="text",
        )
        args = {
            "connector": self.account.connector,
            "tool": tool,
            "destination": destination,
            "request_id": "write-1",
            "artifact_id": artifact.artifact_id,
        }
        self.call("app.call_tool", client=client, **args)
        self.wait_for(lambda: not self.service._connector_jobs)
        return client, args

    def review(self, client):
        return self.service.app_reviews.get(client.task_id, "write-1")

    def decide(self, client, approve=True):
        self.service.resolve_app_review(client.task_id, "write-1", approve=approve)
        self.wait_for(lambda: not self.service._connector_jobs)
        return self.call("app.status", client=client, request_id="write-1")
