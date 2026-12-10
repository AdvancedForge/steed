"""Packaged starter connector profiles stay inside the documented wire contract.

Every profile here runs through the unchanged recipe interpreter with synthetic
accounts and committed synthetic responses. Nothing in this file installs a
service, connects a real account or contacts a provider.
"""

import copy
import hashlib
import json
import os
import re
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import repo
from app_connector_support import MemorySecrets

from browser import paths
from browser.agents.connectors.app_accounts import AccountError, AccountStore
from browser.agents.connectors.app_oauth import ApiError
from browser.agents.connectors.bundled_recipes import BundledRecipes
from browser.agents.connectors.connector_recipes import (
    RecipeError,
    RecipeStore,
    parse_recipe,
)
from browser.agents.connectors.connectors import ConnectorRequest
from browser.agents.connectors.recipe_connector import RecipeConnector, connect_recipe
from browser.agents.connectors.recipe_http import RecipeHttp
from browser.agents.tasks.task_artifacts import TaskArtifact

ROOT = repo.ROOT
PACKAGED = paths.RECIPES
FIXTURES = ROOT / "tests/fixtures/connectors"
TOKEN = "SYNTHETIC_PROFILE_TOKEN"
TITLE = "Fixture title"
DRAFT = 'Reviewed draft with "quotes"'
# The packaged picker only offers regular JSON files whose names match this.
PACKAGED_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}\.json")


def packaged_slugs():
    """Published packaged-selector name contract; templates are never listed."""

    return tuple(
        sorted(
            path.name
            for path in PACKAGED.iterdir()
            if path.is_file() and PACKAGED_NAME.fullmatch(path.name)
        )
    )


def packaged_recipe(slug):
    return parse_recipe((PACKAGED / (slug + ".json")).read_bytes())


def fixture_data(provider):
    """Committed synthetic responses; they mirror documented field names only."""

    return json.loads((FIXTURES / (provider + ".json")).read_text("utf-8"))


def draft_artifact(content=DRAFT, title=TITLE):
    return TaskArtifact(
        "profile-artifact",
        "profile-task",
        title,
        "text",
        len(content),
        hashlib.sha256(content.encode("utf-8")).hexdigest(),
        (),
        "fixture",
        content,
    )


class DocumentedApi:
    """One synthetic account per provider; unknown routes and methods fail closed."""

    def __init__(self, provider, data=None, extra_headers=()):
        self.provider = provider
        self.data = fixture_data(provider) if data is None else data
        self.calls = []
        self.posts = []
        self.pages = {}
        self.failure = None
        # Reviewed static headers a recipe pins, such as Notion-Version.
        self.extra_headers = set(extra_headers)

    def fail(self, method, path, status):
        """Documented error status for one exact route, e.g. a 429 quota response."""

        self.failure = (method, path, status)
        return self

    def with_pages(self, path, pages):
        self.pages[path] = pages
        return self

    def request(self, method, url, *, headers=None, body=None, cancelled=None):
        assert not cancelled.is_set()
        assert headers["Authorization"] == "Bearer " + TOKEN
        parts = urlsplit(url)
        self.calls.append((method, url, dict(headers), body))
        failure = self.failure if self.failure else None
        if method == "GET":
            assert body is None
            assert set(headers) <= {"Authorization", "Accept"} | self.extra_headers
            if failure and failure[:2] == ("GET", parts.path):
                raise ApiError(failure[2])
            if parts.path in self.pages:
                cursor = parse_qs(parts.query).get("cursor", [""])[0]
                return copy.deepcopy(self.pages[parts.path][cursor])
            return copy.deepcopy(self.data["routes"][parts.path])
        assert method == "POST"
        assert set(headers) == {"Authorization", "Content-Type"} | self.extra_headers
        # The payload was sent before any documented error status came back.
        self.posts.append((parts.path, json.loads(body)))
        if failure and failure[:2] == ("POST", parts.path):
            raise ApiError(failure[2])
        # A POST-only provider answers each route with its own documented document,
        # and a POST identity route is served from the identity block.
        routes = dict(self.data.get("identity", {}))
        routes.update(self.data.get("post_routes", {}))
        if parts.path in routes:
            return copy.deepcopy(routes[parts.path])
        return copy.deepcopy(self.data["created"])


def credential_values(node, key=""):
    """Yield every (key, value) pair in a fixture, for credential-shaped checks."""

    if isinstance(node, dict):
        for name, value in node.items():
            yield from credential_values(value, name)
    elif isinstance(node, list):
        for value in node:
            yield from credential_values(value, key)
    else:
        yield key, node


class ProfileCase(unittest.TestCase):
    def install(self, recipe, provider, data=None, extra_headers=(), api=None):
        """Install reviewed source, connect one synthetic account, no writes."""

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        catalog = RecipeStore(root / "catalog.json")
        catalog.install(recipe)
        accounts = AccountStore(root / "accounts.json", MemorySecrets())
        api = api or DocumentedApi(provider, data, extra_headers)
        cancelled = threading.Event()
        account = connect_recipe(
            recipe,
            catalog,
            accounts,
            TOKEN,
            [t.name for t in recipe.tools],
            cancelled,
            http=api,
        )
        # Connecting may perform the documented identity read, which is a POST for
        # RPC and GraphQL providers, but it never touches a write route.
        identity = recipe.identity_path
        self.assertTrue(
            all(path == identity for path, _ in api.posts),
            api.posts,
        )
        self.api = api
        self.cancelled = cancelled
        return RecipeConnector(recipe, catalog, account, accounts, http=api)

    def definition(self, adapter, name):
        return next(t for t in adapter.tools() if t.tool == name)

    def read(self, adapter, name, destination, inputs=None):
        return self.definition(adapter, name).execute(
            ConnectorRequest(
                "read",
                adapter.account.connector,
                name,
                "read",
                destination,
                None,
                inputs=inputs,
            ),
            self.cancelled,
        )

    def reviewed_create(self, adapter, name, destination, artifact=None):
        request = ConnectorRequest(
            "create",
            adapter.account.connector,
            name,
            "write",
            destination,
            artifact or draft_artifact(),
            "a" * 32,
        )
        definition = self.definition(adapter, name)
        return request, definition, definition.prepare_review(request, self.cancelled)


class TodoistProfileTests(ProfileCase):
    def setUp(self):
        self.recipe = packaged_recipe("todoist")
        self.adapter = self.install(self.recipe, "todoist")

    def test_identity_uses_documented_id_and_email_only(self):
        self.assertEqual(self.recipe.identity_path, "/api/v1/user")
        self.assertEqual(self.recipe.subject_pointer, "/id")
        self.assertEqual(self.recipe.label_pointer, "/email")
        self.assertEqual(self.adapter.account.subject, "1234567")
        self.assertEqual(self.adapter.account.label, "fixture@example.test")
        # Todoist's own identity document echoes the personal token; only two
        # reviewed pointers are selected, so it cannot reach a task or result.
        self.assertEqual(self.api.data["identity"]["/api/v1/user"]["token"], TOKEN)
        self.assertNotIn(TOKEN, self.api.data["routes"]["/api/v1/user"]["id"])

    def test_selected_task_reads_use_the_exact_id_and_stay_token_free(self):
        result = self.read(self.adapter, "read_task", "6XGgmFVcrG5RRjVr")
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            json.loads(result.text),
            {"id": "6XGgmFVcrG5RRjVr", "content": "Documented task"},
        )
        self.assertNotIn(TOKEN, result.text)
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.todoist.com/api/v1/tasks/6XGgmFVcrG5RRjVr",
        )
        self.assertEqual(self.api.posts, [])

    def test_omitted_optional_task_fields_do_not_break_a_minimal_profile(self):
        # The documented description is optional and absent here, so the packaged
        # profile must not require it.
        result = self.read(self.adapter, "read_task", "6XGgmFVcrG5RRjVrB")
        self.assertEqual(
            json.loads(result.text),
            {"id": "6XGgmFVcrG5RRjVrB", "content": "Task without a description"},
        )
        # A profile that selects the optional description fails closed for a task
        # that has none instead of inventing one.
        probe = parse_recipe(
            (ROOT / "tests/fixtures/connectors/compatibility/todoist.json").read_bytes()
        )
        self.assertIn(("description", "/description"), probe.tools[0].response)
        probe_adapter = self.install(probe, "todoist")
        # select() refuses to fill in a field the service did not send.
        with self.assertRaises((RecipeError, KeyError)):
            self.read(probe_adapter, "read_task", "6XGgmFVcrG5RRjVrB")

    def test_cursor_listing_is_bounded_to_three_pages(self):
        pages = {
            "": {"results": [{"id": "1", "content": "One"}], "next_cursor": "c1"},
            "c1": {"results": [{"id": "2", "content": "Two"}], "next_cursor": "c2"},
            "c2": {"results": [{"id": "3", "content": "Three"}], "next_cursor": "c3"},
        }
        self.api.with_pages("/api/v1/tasks", pages)
        result = self.read(self.adapter, "list_tasks", "account")
        selected = json.loads(result.text)
        self.assertEqual(
            [t["content"] for t in selected["tasks"]],
            ["One", "Two", "Three"],
        )
        self.assertEqual(selected["_pagination"], {"pages": 3, "more_available": True})
        self.assertEqual(
            [urlsplit(c[1]).query for c in self.api.calls if "?" in c[1]],
            ["cursor=c1", "cursor=c2"],
        )
        self.assertNotIn("cursor=c3", [c[1] for c in self.api.calls])

    def test_task_descriptions_read_separately_and_fail_closed_when_absent(self):
        result = self.read(self.adapter, "read_task_detail", "6XGgmFVcrG5RRjVr")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": "6XGgmFVcrG5RRjVr",
                "content": "Documented task",
                "description": "Documented description",
            },
        )
        self.assertEqual(self.api.posts, [])
        # description is documented as optional, so the detail read must not
        # substitute a value for a task that documents none.
        with self.assertRaises((RecipeError, KeyError)):
            self.read(self.adapter, "read_task_detail", "6XGgmFVcrG5RRjVrB")

    def test_project_metadata_reads_the_shared_documented_fields_only(self):
        result = self.read(self.adapter, "read_project", "6XGgm6PHrGgMpCFX")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": "6XGgm6PHrGgMpCFX",
                "name": "Inbox",
                "shared": False,
                "favorite": False,
            },
        )
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.todoist.com/api/v1/projects/6XGgm6PHrGgMpCFX",
        )
        self.assertEqual(self.api.posts, [])
        project = next(t for t in self.recipe.tools if t.name == "read_project")
        for value in ("220474322/6XGgm6PHrGgMpCFX", "../projects", "6XGgm6PHrGg?x=1"):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                project.destination(value)
        # A project name is not a project ID: the request is made, and the
        # service's own rejection is surfaced instead of another project.
        with self.assertRaises((RecipeError, KeyError, ApiError)):
            self.read(self.adapter, "read_project", "Inbox")

    def test_project_listing_is_bounded_and_never_creates_anything(self):
        pages = {
            "": {
                "results": [{"id": "1", "name": "One"}],
                "next_cursor": "p2",
            },
            "p2": {
                "results": [{"id": "2", "name": "Two"}],
                "next_cursor": "p3",
            },
            "p3": {"results": [{"id": "3", "name": "Three"}], "next_cursor": "p4"},
        }
        self.api.with_pages("/api/v1/projects", pages)
        selected = json.loads(self.read(self.adapter, "list_projects", "account").text)
        self.assertEqual(
            [p["name"] for p in selected["projects"]], ["One", "Two", "Three"]
        )
        self.assertEqual(selected["_pagination"], {"pages": 3, "more_available": True})
        self.assertEqual(
            [urlsplit(c[1]).query for c in self.api.calls if "?" in c[1]],
            ["cursor=p2", "cursor=p3"],
        )
        self.assertEqual(self.api.posts, [])

    def test_create_sends_the_exact_reviewed_draft_to_the_inbox(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_task", "account"
        )
        self.assertEqual(
            json.loads(review.before), {"content": TITLE, "description": DRAFT}
        )
        context = json.loads(review.context)
        self.assertEqual(context["url"], "https://api.todoist.com/api/v1/tasks")
        self.assertEqual(context["destination"], "account")
        self.assertEqual(
            context["payload_sha256"],
            hashlib.sha256(review.before.encode("utf-8")).hexdigest(),
        )
        # An unreviewed or altered payload is refused before any HTTP dispatch.
        self.assertEqual(
            definition.execute(request, self.cancelled).state, "not_applied"
        )
        self.assertEqual(
            definition.execute(
                replace(request, review=replace(review, before='{"content": "Other"}')),
                self.cancelled,
            ).state,
            "not_applied",
        )
        self.assertEqual(self.api.posts, [])
        result = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            self.api.posts,
            [("/api/v1/tasks", {"content": TITLE, "description": DRAFT})],
        )

    def test_quota_failure_after_dispatch_is_uncertain_and_never_replayed(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_task", "account"
        )
        self.api.fail("POST", "/api/v1/tasks", 429)
        outcome = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(outcome.state, "uncertain")
        self.assertIn("do not resend automatically", outcome.text)
        self.assertEqual(len(self.api.posts), 1)
        # Checking the receipt stays a manual step; Steed never resends for the user.
        self.api.failure = None
        self.assertEqual(
            self.read(self.adapter, "list_tasks", "account").state, "succeeded"
        )
        self.assertEqual(len(self.api.posts), 1)
        self.api.fail("GET", "/api/v1/tasks", 429)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "list_tasks", "account")

    def test_revoked_token_stops_before_dispatch_on_writes_and_reads(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_task", "account"
        )
        self.api.fail("GET", "/api/v1/user", 401)
        outcome = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(outcome.state, "not_applied")
        self.assertIn("was not dispatched", outcome.text)
        self.assertEqual(self.api.posts, [])
        with self.assertRaises((ApiError, AccountError)):
            self.read(self.adapter, "list_tasks", "account")

    def test_destinations_cannot_escape_a_documented_route(self):
        task = self.recipe.tools[0]
        self.assertEqual(task.destination("6XGgmFVcrG5RRjVr"), "6XGgmFVcrG5RRjVr")
        for value in (
            "1/2",
            "../../me",
            "https://api.todoist.com/x",
            "?cursor=x",
            "a b",
        ):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                task.destination(value)
        create = self.recipe.tools[2]
        self.assertEqual(create.destination_type, "account")
        with self.assertRaises(RecipeError):
            create.destination("6XGgmFVcrG5RRjVr")


class GitHubOwnerTemplateTests(ProfileCase):
    OWNER = "REPLACE-WITH-YOUR-GITHUB-OWNER"
    REPOSITORY = "REPLACE-WITH-YOUR-GITHUB-REPOSITORY"

    def setUp(self):
        self.template = (
            PACKAGED / "templates" / "github-owner-template.json"
        ).read_bytes()
        # The documented user step: copy the template and fix the owner and the
        # repository, so the reviewed source names exactly one repository.
        self.recipe = parse_recipe(
            self.template.replace(self.OWNER.encode(), b"fixture-owner").replace(
                self.REPOSITORY.encode(), b"fixture-repo"
            )
        )
        self.adapter = self.install(self.recipe, "github")

    def test_template_is_not_offered_until_a_user_fixes_owner_and_repository(self):
        self.assertNotIn("github-owner-template.json", packaged_slugs())
        unedited = parse_recipe(self.template)
        for tool in unedited.tools:
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.path.count(self.OWNER), 1)
                self.assertEqual(tool.path.count(self.REPOSITORY), 1)
        # Only an issue number is selected at call time.
        self.assertEqual(
            [t.name for t in unedited.tools if "{destination}" in t.path],
            ["read_issue"],
        )
        # No packaged or template source ships a real account owner.
        for path in sorted(PACKAGED.rglob("*.json")):
            self.assertNotIn(b"octocat", path.read_bytes(), path.name)

    def test_nullable_private_email_is_never_the_account_label(self):
        self.assertEqual(self.recipe.identity_path, "/user")
        self.assertEqual(self.recipe.subject_pointer, "/id")
        self.assertEqual(self.recipe.label_pointer, "/login")
        self.assertIsNone(self.api.data["identity"]["/user"]["email"])
        self.assertEqual(self.adapter.account.subject, "42")
        self.assertEqual(self.adapter.account.label, "fixture-user")

    def test_repository_reads_stay_pinned_to_the_reviewed_source(self):
        result = self.read(self.adapter, "read_repository", "account")
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": 7,
                "name": "fixture-owner/fixture-repo",
                "url": "https://github.com/fixture-owner/fixture-repo",
            },
        )
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.github.com/repos/fixture-owner/fixture-repo",
        )
        self.assertEqual(self.api.posts, [])
        # No repository, owner or query can be chosen at call time.
        repository = self.recipe.tools[0]
        self.assertEqual(repository.destination_type, "account")
        for value in ("fixture-repo", "other-owner/repo", "repo?state=open"):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                repository.destination(value)

    def test_issue_reads_return_documented_nulls_explicitly(self):
        empty = self.read(self.adapter, "read_issue", "1")
        self.assertEqual(
            json.loads(empty.text),
            {
                "number": 1,
                "title": "Documented issue with no body",
                "state": "open",
                "state_reason": None,
                "body": None,
                "url": "https://github.com/fixture-owner/fixture-repo/issues/1",
            },
        )
        self.assertIn('"body": null', empty.text)
        self.assertNotIn(TOKEN, empty.text)
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.github.com/repos/fixture-owner/fixture-repo/issues/1",
        )
        filled = json.loads(self.read(self.adapter, "read_issue", "2").text)
        self.assertEqual(filled["state"], "closed")
        self.assertEqual(filled["state_reason"], "completed")
        self.assertEqual(filled["body"], 'Documented issue body with "quotes"')
        self.assertEqual(self.api.posts, [])
        issue = next(t for t in self.recipe.tools if t.name == "read_issue")
        for value in ("1/comments", "../../issues/1", "1?state=all", "https://x/1"):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                issue.destination(value)

    def test_a_pull_request_projects_to_the_same_fields_and_no_type_is_claimed(self):
        pull = json.loads(self.read(self.adapter, "read_issue", "3").text)
        self.assertEqual(
            pull,
            {
                "number": 3,
                "title": "Documented pull request returned by the issues route",
                "state": "open",
                "state_reason": None,
                "body": None,
                "url": "https://github.com/fixture-owner/fixture-repo/pull/3",
            },
        )
        # The documented pull_request discriminator is deliberately not selected,
        # so the projection cannot claim which kind of object it is.
        self.assertNotIn("pull_request", pull)
        self.assertIn(
            "pull request", self.definition(self.adapter, "read_issue").description
        )
        self.assertIn(
            "does not establish the object type",
            self.definition(self.adapter, "read_issue").description,
        )
        self.assertEqual(self.api.posts, [])

    def test_documented_issue_statuses_fail_without_redirects_or_guessing(self):
        route = "/repos/fixture-owner/fixture-repo/issues/1"
        for status in (301, 304, 404, 410):
            with self.subTest(status=status):
                self.api.fail("GET", route, status)
                with self.assertRaises(ApiError):
                    self.read(self.adapter, "read_issue", "1")
                self.api.failure = None
        self.assertEqual(self.api.posts, [])
        # An issue number that does not exist is the service's answer, not ours.
        with self.assertRaises((RecipeError, KeyError, ApiError)):
            self.read(self.adapter, "read_issue", "404")

    def test_issue_create_sends_only_title_and_body_to_the_pinned_repository(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "account"
        )
        self.assertEqual(json.loads(review.before), {"title": TITLE, "body": DRAFT})
        context = json.loads(review.context)
        self.assertEqual(
            context["url"],
            "https://api.github.com/repos/fixture-owner/fixture-repo/issues",
        )
        self.assertEqual(context["destination"], "account")
        self.assertIsNone(context["operation_header"])
        self.assertEqual(
            context["payload_sha256"],
            hashlib.sha256(review.before.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            definition.execute(request, self.cancelled).state, "not_applied"
        )
        self.assertEqual(self.api.posts, [])
        result = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": 9001,
                "number": 1,
                "url": "https://github.com/fixture-owner/fixture-repo/issues/1",
            },
        )
        self.assertEqual(
            self.api.posts,
            [
                (
                    "/repos/fixture-owner/fixture-repo/issues",
                    {"title": TITLE, "body": DRAFT},
                )
            ],
        )

    def test_rate_limit_after_dispatch_is_uncertain_without_replay(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "account"
        )
        self.api.fail("POST", "/repos/fixture-owner/fixture-repo/issues", 403)
        outcome = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(outcome.state, "uncertain")
        self.assertIn("Check its receipt", outcome.text)
        self.assertEqual(len(self.api.posts), 1)
        self.api.failure = None
        self.assertEqual(self.read(self.adapter, "read_issue", "1").state, "succeeded")
        self.assertEqual(len(self.api.posts), 1)

    def test_hidden_repository_and_changed_identity_fail_closed(self):
        self.api.fail("GET", "/repos/fixture-owner/fixture-repo", 404)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "read_repository", "account")
        self.api.failure = None
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "account"
        )
        self.api.data["routes"]["/user"]["login"] = "renamed-user"
        with self.assertRaises(AccountError):
            self.read(self.adapter, "read_repository", "account")
        # A changed identity cannot even be reviewed, and an already reviewed
        # payload is refused before dispatch.
        with self.assertRaises(AccountError):
            self.reviewed_create(self.adapter, "create_issue", "account")
        outcome = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(outcome.state, "not_applied")
        self.assertEqual(self.api.posts, [])


class GitLabProfileTests(ProfileCase):
    def setUp(self):
        self.recipe = packaged_recipe("gitlab")
        self.adapter = self.install(self.recipe, "gitlab")

    def test_identity_uses_the_documented_user_id_and_username(self):
        self.assertEqual(self.recipe.identity_path, "/api/v4/user")
        self.assertEqual(self.recipe.subject_pointer, "/id")
        self.assertEqual(self.recipe.label_pointer, "/username")
        self.assertEqual(self.adapter.account.subject, "42")
        self.assertEqual(self.adapter.account.label, "fixture-user")

    def test_project_reads_use_a_numeric_id_segment_only(self):
        result = self.read(self.adapter, "read_project", "7")
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": 7,
                "name": "fixture-owner/fixture-project",
                "url": "https://gitlab.com/fixture-owner/fixture-project",
            },
        )
        self.assertEqual(self.api.calls[-1][1], "https://gitlab.com/api/v4/projects/7")
        self.assertEqual(self.api.posts, [])
        project = self.recipe.tools[0]
        for value in (
            "fixture-owner/fixture-project",
            "../7",
            "7?private_token=x",
            "https://gitlab.com/api/v4/projects/7",
            "7#note",
        ):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                project.destination(value)

    def test_issue_create_sends_the_reviewed_draft_to_the_selected_project(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "7"
        )
        self.assertEqual(
            json.loads(review.before), {"title": TITLE, "description": DRAFT}
        )
        context = json.loads(review.context)
        self.assertEqual(context["url"], "https://gitlab.com/api/v4/projects/7/issues")
        self.assertEqual(context["destination"], "7")
        self.assertIsNone(context["operation_header"])
        self.assertEqual(
            definition.execute(request, self.cancelled).state, "not_applied"
        )
        self.assertEqual(self.api.posts, [])
        result = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            json.loads(result.text),
            {
                "id": 7001,
                "iid": 1,
                "url": "https://gitlab.com/fixture-owner/fixture-project/-/issues/1",
            },
        )
        self.assertEqual(
            self.api.posts,
            [("/api/v4/projects/7/issues", {"title": TITLE, "description": DRAFT})],
        )

    def test_quick_action_text_is_warned_about_and_sent_verbatim(self):
        # GitLab documents quick actions as commands that start a line of a
        # description or comment; a slash inside a title proves nothing.
        draft = "/assign @fixture-user\n/confidential\nPlease triage this draft."
        title = "Fixture title"
        artifact = draft_artifact(draft, title)
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "7", artifact
        )
        # The tool description carries the warning a source review would show.
        self.assertIn("quick action", definition.description)
        self.assertIn("/confidential", definition.description)
        self.assertIn("description or comment", definition.description)
        self.assertEqual(
            json.loads(review.before), {"title": title, "description": draft}
        )
        self.assertEqual(
            json.loads(review.context)["payload_sha256"],
            hashlib.sha256(review.before.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            definition.execute(replace(request, review=review), self.cancelled).state,
            "succeeded",
        )
        path, payload = self.api.posts[0]
        self.assertEqual(path, "/api/v4/projects/7/issues")
        # The reviewed draft is submitted verbatim: no command is stripped,
        # escaped or described as plain prose, and GitLab decides what a
        # description line means.
        self.assertEqual(payload, {"title": title, "description": draft})

    def test_no_operation_lookup_claims_to_prove_a_create(self):
        for tool in self.recipe.tools:
            self.assertIsNone(tool.reconciliation)
            self.assertEqual(tool.idempotency_header, "")
            self.assertIsNone(self.definition(self.adapter, tool.name).reconcile)
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "7"
        )
        self.api.fail("POST", "/api/v4/projects/7/issues", 429)
        outcome = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(outcome.state, "uncertain")
        self.assertIn("Check its receipt", outcome.text)
        self.assertEqual(len(self.api.posts), 1)
        # Nothing is replayed and nothing is reconciled automatically.
        self.api.failure = None
        self.assertEqual(
            self.read(self.adapter, "read_project", "7").state, "succeeded"
        )
        self.assertEqual(len(self.api.posts), 1)

    def test_incomplete_create_response_is_uncertain_rather_than_succeeded(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "7"
        )
        del self.api.data["created"]["web_url"]
        result = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(result.state, "uncertain")
        self.assertEqual(len(self.api.posts), 1)

    def test_missing_scope_and_unknown_project_fail_before_any_write(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "7"
        )
        self.api.fail("POST", "/api/v4/projects/7/issues", 403)
        self.assertEqual(
            definition.execute(replace(request, review=review), self.cancelled).state,
            "uncertain",
        )
        self.assertEqual(len(self.api.posts), 1)
        self.api.failure = ("GET", "/api/v4/projects/7", 404)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "read_project", "7")
        self.assertEqual(len(self.api.posts), 1)


PACKAGED_SLUGS = {
    "asana.json",
    "dropbox.json",
    "gitlab.json",
    "linear.json",
    "microsoft365-read.json",
    "notion.json",
    "raindrop.json",
    "todoist.json",
}
TEMPLATE_NAMES = {
    "github-owner-template.json",
    "gitlab-project-template.json",
    "zotero-library-template.json",
}


class PackagedCatalogTests(unittest.TestCase):
    def test_only_reviewable_profiles_are_listed_by_the_picker(self):
        self.assertEqual(set(packaged_slugs()), PACKAGED_SLUGS)
        self.assertEqual(
            {p.name for p in (PACKAGED / "templates").glob("*.json")}, TEMPLATE_NAMES
        )
        # A template directory is never offered as an installable service.
        self.assertNotIn("templates", PACKAGED_SLUGS)

    def test_every_packaged_profile_parses_with_the_unchanged_engine(self):
        for slug in sorted(PACKAGED_SLUGS):
            with self.subTest(slug=slug):
                recipe = packaged_recipe(slug[:-5])
                # v1/v2 for the original GET profiles, v8 for the typed POST reads.
                self.assertLessEqual(recipe.version, 8)
                self.assertEqual(recipe.authentication.kind, "bearer")
                self.assertTrue(recipe.tools)
                for tool in recipe.tools:
                    self.assertTrue(tool.response)
                    self.assertEqual(
                        tool.destination_type in ("account", "resource_id", "email"),
                        True,
                    )


class AssessedCandidateQueueTests(unittest.TestCase):
    def setUp(self):
        self.registry = json.loads(
            (FIXTURES / "assessed_candidates.json").read_text("utf-8")
        )
        self.services = self.registry["services"]

    def test_each_documented_family_is_assessed_once_from_an_official_source(self):
        names = [entry["name"] for entry in self.services]
        self.assertEqual(len(names), 21)
        self.assertEqual(len(set(names)), 21)
        for entry in self.services:
            for key in (
                "family",
                "reference",
                "auth",
                "identity",
                "paging",
                "errors",
                "host",
                "status",
                "gate",
            ):
                with self.subTest(service=entry["name"], key=key):
                    self.assertIsInstance(entry[key], str)
                    self.assertTrue(entry[key].strip())
            self.assertTrue(entry["reference"].startswith("https://"))

    def test_shipped_profiles_match_the_assessment_and_gated_ones_are_absent(self):
        by_name = {entry["name"]: entry for entry in self.services}
        for name, label, host in (
            ("todoist", "Todoist", "api.todoist.com"),
            ("gitlab", "GitLab.com", "gitlab.com"),
            ("asana", "Asana", "app.asana.com"),
            ("raindrop", "Raindrop.io", "api.raindrop.io"),
            ("microsoft365-read", "Microsoft 365", "graph.microsoft.com"),
            ("notion", "Notion", "api.notion.com"),
            ("dropbox", "Dropbox", "api.dropboxapi.com"),
            ("linear", "Linear", "api.linear.app"),
        ):
            with self.subTest(service=name):
                entry = by_name[label]
                self.assertEqual(entry["status"], "packaged")
                self.assertIn("Bearer", entry["auth"])
                recipe = packaged_recipe(name)
                self.assertEqual(urlsplit(recipe.origin).hostname, host)
                self.assertEqual(urlsplit(recipe.origin).hostname, entry["host"])
        template = parse_recipe(
            (PACKAGED / "templates" / "github-owner-template.json").read_bytes()
        )
        self.assertEqual(by_name["GitHub"]["status"], "template")
        self.assertIn("Bearer", by_name["GitHub"]["auth"])
        self.assertEqual(urlsplit(template.origin).hostname, "api.github.com")
        shipped_origins = {
            "api.todoist.com",
            "gitlab.com",
            "api.github.com",
            "app.asana.com",
            "api.raindrop.io",
            "api.notion.com",
            "api.dropboxapi.com",
            "api.linear.app",
        }
        for entry in self.services:
            if entry["status"] in ("packaged", "template", "maintained"):
                continue
            with self.subTest(service=entry["name"]):
                self.assertEqual(entry["status"], "gated")
                # An assessed candidate is never quietly shipped as a profile.
                self.assertNotIn(entry["host"], shipped_origins)
                self.assertFalse((PACKAGED / (entry["name"] + ".json")).exists())
                contract = FIXTURES / (entry["name"].split()[0].lower() + ".json")
                if contract.exists():
                    # An assessment contract is reference data, never a profile.
                    data = json.loads(contract.read_text("utf-8"))
                    self.assertEqual(data["status"], "gated")
                    self.assertTrue(data.get("blockers") or data.get("framework_gap"))

    def test_only_bearer_services_and_public_hosts_can_become_profiles(self):
        for entry in self.services:
            if "Bearer" not in entry["auth"]:
                with self.subTest(service=entry["name"], auth=entry["auth"]):
                    self.assertIn(entry["status"], ("gated", "maintained"))
            if "localhost" in entry["host"] or "instance" in entry["host"]:
                with self.subTest(service=entry["name"], host=entry["host"]):
                    self.assertEqual(entry["status"], "gated")

    def test_every_gate_is_a_written_explanation(self):
        for entry in self.services:
            if entry["status"] != "gated":
                continue
            with self.subTest(service=entry["name"]):
                self.assertGreater(len(entry["gate"]), 60)
                self.assertTrue(entry["gate"].endswith("."))


class PackagedSelectorTests(unittest.TestCase):
    @unittest.skipUnless(
        hasattr(os, "O_NOFOLLOW"),
        "packaged reads use POSIX O_NOFOLLOW, which Windows Python lacks",
    )
    def test_picker_offers_only_installable_profiles_through_bundled_recipes(self):
        catalog = BundledRecipes()
        entries = catalog.list()
        self.assertEqual(
            [entry.slug for entry in entries],
            [
                "asana",
                "dropbox",
                "gitlab",
                "linear",
                "microsoft365-read",
                "notion",
                "raindrop",
                "todoist",
            ],
        )
        for entry in entries:
            with self.subTest(slug=entry.slug):
                self.assertEqual(catalog.select(entry).sha256, entry.recipe.sha256)
        # The owner template stays outside the picker on every platform.
        with self.assertRaises(OSError):
            catalog.read("github-owner-template")


class SharedCapabilityGroupTests(unittest.TestCase):
    def setUp(self):
        self.registry = json.loads(
            (FIXTURES / "shared_capabilities.json").read_text("utf-8")
        )
        self.groups = self.registry["groups"]
        self.rows = json.loads(
            (FIXTURES / "assessed_candidates.json").read_text("utf-8")
        )["services"]
        self.names = {row["name"] for row in self.rows}

    def test_a_delivered_capability_drops_off_the_queue(self):
        groups = {group["id"]: group for group in self.groups}
        self.assertEqual(groups["static_headers"]["status"], "delivered_on_main")
        self.assertIn("delivered", groups["static_headers"])
        self.assertTrue(self.registry["capability_rule"])
        by_name = {row["name"]: row for row in self.rows}
        # Notion's required header and its nullable label are both expressible now.
        self.assertNotIn("static_headers", by_name["Notion"]["capabilities"])
        self.assertNotIn("identity_shapes", by_name["Notion"]["capabilities"])
        # Nextcloud still needs the same header shape plus its own origin and flags.
        self.assertIn("static_headers", by_name["Nextcloud"]["capabilities"])

    def test_each_group_states_the_limit_it_removes_and_who_needs_it(self):
        ids = [group["id"] for group in self.groups]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 5)
        for group in self.groups:
            with self.subTest(group=group["id"]):
                self.assertTrue(group["title"])
                self.assertTrue(group["engine_limit"].endswith("."))
                self.assertTrue(group["services"])
                self.assertTrue(group["unblocks"])
                # Every named service must exist in the assessment queue.
                for name in group["services"]:
                    self.assertIn(name, self.names)
                self.assertTrue(group["requirements"])
                for requirement in group["requirements"]:
                    self.assertIn(requirement["service"], group["services"])
                    self.assertTrue(requirement["documented"].endswith("."))
                    self.assertTrue(requirement["reference"].startswith("https://"))

    def test_every_group_carries_a_minimal_fixture_contract(self):
        for group in self.groups:
            contract = group["fixture_contract"]
            with self.subTest(group=group["id"]):
                self.assertTrue(contract["description"].endswith("."))
                self.assertTrue(contract["samples"])
                for sample in contract["samples"]:
                    self.assertIn(sample["service"], self.names)
                    self.assertTrue(sample["proves"])

    def test_assessed_rows_and_groups_agree_on_the_needed_capabilities(self):
        # A capability is listed only while a requirement still blocks something, so a
        # delivered capability drops off the queue instead of lingering as a gate.
        grouped = {}
        for group in self.groups:
            for requirement in group.get("requirements", []):
                if not requirement.get("blocks"):
                    continue
                grouped.setdefault(requirement["service"], set()).add(group["id"])
        for row in self.rows:
            with self.subTest(service=row["name"]):
                self.assertEqual(
                    set(row["capabilities"]), grouped.get(row["name"], set())
                )
                if row["status"] == "gated":
                    self.assertTrue(row["capabilities"], row["name"])

    def test_setup_guide_documents_every_group(self):
        guide = (ROOT / "docs/connector-setup.md").read_text("utf-8")
        for group in self.groups:
            with self.subTest(group=group["id"]):
                self.assertTrue(
                    group["title"] in guide,
                    group["title"] + " is missing from SETUP.md",
                )


class AssessedContractTests(unittest.TestCase):
    """Reference contracts for gated services: documented, versioned, secret-free."""

    def contract(self, provider):
        return json.loads((FIXTURES / (provider + ".json")).read_text("utf-8"))

    def test_notion_assessment_row_matches_the_contract(self):
        row = next(
            entry
            for entry in json.loads(
                (FIXTURES / "assessed_candidates.json").read_text("utf-8")
            )["services"]
            if entry["name"] == "Notion"
        )
        self.assertEqual(row["status"], "packaged")
        self.assertIn("/v1/users/me", row["identity"])
        self.assertIn("null", row["identity"])
        # The gate text now records what shipped and what is still missing.
        self.assertIn("Notion-Version", row["shipped"]["note"])
        self.assertIn("write", row["gate"])
        self.assertEqual(row["capabilities"], [])

    def test_no_fixture_or_header_example_carries_a_credential(self):
        # Documentation may name a scheme and a fixture may echo the shape of a
        # token field, but a credential-shaped value must always be an obvious
        # placeholder or a prose description of the documented scheme.
        prefixed = ("ntn_", "figd_", "ghp_", "github_pat_", "glpat-", "secret_")
        shaped = re.compile(r"authorization|token|secret|api[-_]?key|password", re.I)
        for path in sorted(FIXTURES.glob("*.json")):
            body = path.read_text("utf-8").lower()
            for marker in prefixed:
                with self.subTest(fixture=path.name, marker=marker):
                    self.assertNotIn(marker, body, path.name + " names a token prefix")
            for key, value in credential_values(json.loads(path.read_text("utf-8"))):
                if not shaped.search(key) or not isinstance(value, str):
                    continue
                with self.subTest(fixture=path.name, key=key):
                    self.assertTrue(
                        "<" in value or "synthetic" in value.lower() or " " in value,
                        path.name + " carries a credential value under " + key,
                    )
        shared = json.loads((FIXTURES / "shared_capabilities.json").read_text("utf-8"))
        credentials = ("authorization", "x-figma-token", "zotero-api-key")
        for group in shared["groups"]:
            for requirement in group["requirements"]:
                example = requirement.get("header_example")
                if example is None:
                    continue
                for header, value in example.items():
                    with self.subTest(group=group["id"], header=header):
                        self.assertNotIn("secret", value.lower())
                        if header.lower() in credentials:
                            self.assertIn("<", value)


class EmpiricalEvidenceTests(unittest.TestCase):
    """Documentation, framework tests and a real account prove different things."""

    def setUp(self):
        self.shared = json.loads(
            (FIXTURES / "shared_capabilities.json").read_text("utf-8")
        )
        self.groups = {group["id"]: group for group in self.shared["groups"]}
        self.contracts = {
            provider: json.loads((FIXTURES / (provider + ".json")).read_text("utf-8"))
            for provider in ("notion", "zotero", "figma")
        }

    def test_the_evidence_policy_separates_docs_tests_and_a_real_account(self):
        policy = self.shared["evidence_policy"]
        self.assertTrue(policy["documentation_proves"])
        self.assertTrue(policy["framework_tests_prove"])
        self.assertTrue(policy["only_a_real_account_proves"])
        joined = " ".join(policy["not_evidence"]).lower()
        # A mock or fixture is never recorded as provider evidence.
        self.assertIn("not live provider evidence", joined)
        self.assertIn(
            "never recorded as acceptance", policy["how_pending_checks_are_kept"]
        )
        self.assertTrue(policy["how_pending_checks_are_kept"])

    def test_every_contract_keeps_its_unproven_questions_pending(self):
        for provider, contract in self.contracts.items():
            status = contract["empirical_status"]
            with self.subTest(provider=provider):
                self.assertTrue(status["settled_by_documentation"])
                self.assertTrue(status["pending"])
                self.assertIn(
                    "stay pending until a real account is used", status["policy"]
                )
                for item in status["pending"]:
                    self.assertTrue(item["question"].endswith("?"))
                    self.assertEqual(item["status"], "pending", item["question"])
                    self.assertTrue(item["settled_by"].endswith("."))
                    self.assertTrue(item["blocks"])

    def test_credential_and_response_claims_are_never_marked_settled_by_tests(self):
        for provider, contract in self.contracts.items():
            questions = " ".join(
                item["question"].lower()
                for item in contract["empirical_status"]["pending"]
            )
            with self.subTest(provider=provider):
                # A test can never settle whether a provider accepts a token or
                # sends a field, so those must still be pending questions.
                self.assertTrue(
                    "personal access token" in questions
                    or "internal integration token" in questions
                    or "bearer" in questions,
                    provider + " must keep its credential question pending",
                )

    def test_figma_does_not_claim_the_document_tree_read_is_small(self):
        figma = self.contracts["figma"]
        read = figma["read_contract"]
        self.assertEqual(read["smallest_useful_read"]["path"], "/v1/files/{key}/meta")
        self.assertIn(
            "no document tree",
            read["smallest_useful_read"]["why_this_endpoint"],
        )
        tree = read["document_tree_read"]
        self.assertEqual(tree["path"], "/v1/files/{key}")
        self.assertEqual(tree["transport_bound"]["status"], "pending_empirical")
        self.assertIn("128 KiB", tree["transport_bound"]["engine_fact"])
        self.assertIn(
            "publishes no response-size limit",
            tree["transport_bound"]["documented_provider_fact"],
        )
        self.assertIn("query_inputs", figma["framework_gap"]["capabilities"])
        self.assertTrue(
            any(
                "transport bound" in item["question"]
                for item in figma["empirical_status"]["pending"]
            )
        )

    def test_zotero_records_a_pinned_library_alternative_with_disclosure(self):
        zotero = self.contracts["zotero"]
        alternative = zotero["pinned_library_id_alternative"]
        self.assertEqual(alternative["status"], "shipped_as_template")
        self.assertTrue(alternative["what_it_still_needs"])
        # The pinned id is user-supplied and the interpreter cannot check it.
        disclosure = alternative["mismatch_disclosure"]
        self.assertIn("user-supplied and unchecked", disclosure["required_disclosure"])
        self.assertIn("does not verify", disclosure["engine_fact"])
        self.assertIn("404", disclosure["documented_statuses"])
        # The key's library access flag has to be disclosed too.
        self.assertIn("access", alternative["scope_disclosure"]["documented"])
        # One sign-in stays the default goal; the template is the interim route.
        self.assertIn("interim route rather than the destination", alternative["note"])
        self.assertIn(
            "mismatch disclosure is in the tool description",
            alternative["artifact"],
        )
        self.assertTrue(
            (PACKAGED / "templates" / "zotero-library-template.json").exists()
        )

    def test_query_inputs_are_a_separate_capability_from_pagination_and_headers(self):
        group = self.groups["query_inputs"]
        self.assertIn("Figma", group["services"])
        self.assertIn("request-shaping capability", group["distinct_from"])
        self.assertNotIn(group["id"], self.groups["pagination"]["id"])
        self.assertNotIn(group["id"], self.groups["static_headers"]["id"])
        self.assertNotIn(group["id"], self.groups["credential_headers"]["id"])
        figma = next(r for r in group["requirements"] if r["service"] == "Figma")
        self.assertEqual(figma["blocks"], ["single_item_read"])
        self.assertIn("depth", figma["documented"])
        for requirement in group["requirements"]:
            self.assertIn("blocks", requirement)
            self.assertTrue(requirement["documented"].endswith("."))
            self.assertTrue(requirement["reference"].startswith("https://"))

    def test_setup_guide_states_the_evidence_split_and_both_corrections(self):
        guide = (ROOT / "docs/connector-setup.md").read_text("utf-8")
        self.assertIn("What each kind of evidence proves", guide)
        self.assertIn("proves Steed's own behaviour only", guide)
        self.assertIn("projecting less is not the same as transferring less", guide)
        self.assertIn("pinned library id is a real alternative", guide)
        self.assertIn(self.groups["query_inputs"]["title"], guide)


class GitLabProjectTemplateTests(ProfileCase):
    """A per-project template, because a project ID and an issue IID are both fixed."""

    PLACEHOLDER = "REPLACE-WITH-YOUR-GITLAB-PROJECT-ID"

    def setUp(self):
        self.template = (
            PACKAGED / "templates" / "gitlab-project-template.json"
        ).read_bytes()
        self.assertIn(self.PLACEHOLDER.encode(), self.template)
        # The documented user step: copy the template and fix one project ID.
        self.recipe = parse_recipe(
            self.template.replace(self.PLACEHOLDER.encode(), b"7")
        )
        self.adapter = self.install(self.recipe, "gitlab")

    def test_template_stays_out_of_the_picker_until_a_project_is_fixed(self):
        self.assertNotIn("gitlab-project-template.json", packaged_slugs())
        unedited = parse_recipe(self.template)
        for tool in unedited.tools:
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.path.count(self.PLACEHOLDER), 1)
        self.assertEqual(
            [t.name for t in unedited.tools if "{destination}" in t.path],
            ["read_issue"],
        )
        # No source ships a real account, owner or project.
        for path in sorted(PACKAGED.rglob("*.json")):
            body = path.read_bytes()
            self.assertNotIn(b"octocat", body, path.name)
            self.assertNotIn(b"fixture-owner", body, path.name)

    def test_issue_read_uses_the_per_project_iid_and_returns_nulls_explicitly(self):
        result = self.read(self.adapter, "read_issue", "3")
        self.assertEqual(
            json.loads(result.text),
            {
                "iid": 3,
                "title": "Documented issue with a body",
                "state": "opened",
                "description": "Documented issue body",
                "url": "https://gitlab.com/fixture-owner/fixture-project/-/issues/3",
            },
        )
        self.assertEqual(
            self.api.calls[-1][1],
            "https://gitlab.com/api/v4/projects/7/issues/3",
        )
        empty = json.loads(self.read(self.adapter, "read_issue", "4").text)
        self.assertIsNone(empty["description"])
        self.assertIn(
            '"description": null', self.read(self.adapter, "read_issue", "4").text
        )
        self.assertEqual(self.api.posts, [])

    def test_only_fields_documented_for_every_tier_are_projected(self):
        issue = next(t for t in self.recipe.tools if t.name == "read_issue")
        self.assertEqual(
            [label for label, _ in issue.response],
            ["iid", "title", "state", "description", "url"],
        )
        # Documented as tier-conditional or not documented at all, so a Free tier
        # response cannot break the read.
        for pointer in ("/weight", "/epic", "/health_status", "/assignee", "/links"):
            self.assertNotIn(pointer, [p for _, p in issue.response])

    def test_issue_destinations_reject_anything_but_one_iid(self):
        issue = self.recipe.tools[1]
        self.assertEqual(issue.destination("3"), "3")
        for value in ("3/notes", "../3", "7/issues/3", "3?scope=all", "https://x/3"):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                issue.destination(value)
        # A global issue ID is not valid on this route; only the IID is documented.
        self.assertEqual(
            self.definition(self.adapter, "read_issue").description.count("IID"), 1
        )

    def test_missing_or_invisible_issue_fails_closed_without_a_write(self):
        self.api.fail("GET", "/api/v4/projects/7/issues/3", 404)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "read_issue", "3")
        self.assertEqual(self.api.posts, [])
        with self.assertRaises((RecipeError, KeyError, ApiError)):
            self.read(self.adapter, "read_issue", "9999")

    def test_created_issue_can_be_confirmed_by_reading_its_returned_iid(self):
        request, definition, review = self.reviewed_create(
            self.adapter, "create_issue", "account"
        )
        result = definition.execute(replace(request, review=review), self.cancelled)
        self.assertEqual(result.state, "succeeded")
        created = json.loads(result.text)
        self.assertEqual(created["iid"], 1)
        self.assertEqual(
            self.api.posts,
            [("/api/v4/projects/7/issues", {"title": TITLE, "description": DRAFT})],
        )
        # The documented confirm read exists and is usable by hand...
        self.api.data["routes"]["/api/v4/projects/7/issues/1"] = dict(
            self.api.data["routes"]["/api/v4/projects/7/issues/3"],
            iid=1,
            title=TITLE,
            description=DRAFT,
        )
        confirmed = json.loads(self.read(self.adapter, "read_issue", "1").text)
        self.assertEqual(confirmed["title"], TITLE)
        self.assertEqual(confirmed["description"], DRAFT)
        # ...and Steed still never runs it on its own.
        self.assertEqual(len(self.api.posts), 1)
        self.assertIsNone(self.definition(self.adapter, "create_issue").reconcile)


CONTRACT_ORIGINS = {
    "Notion": "https://api.notion.com",
    "Zotero": "https://api.zotero.org",
    "Figma": "https://api.figma.com",
}


def contract_case_recipe(case):
    """Build the recipe a case describes, from documented fields only."""

    request = case["request"]
    identity = case["identity"]
    data = {
        "version": case.get("recipe_version", 2),
        "name": "Contract case " + case["id"],
        "origin": CONTRACT_ORIGINS[case["provider"]],
        "authentication": {"type": "bearer"},
        "identity": {
            "path": identity["request_path"],
            "subject": identity["subject"],
            "label": identity["label"],
        },
        "tools": [
            {
                "name": "contract_read",
                "description": "Documented case read " + case["id"],
                "method": "GET",
                "path": request["path"],
                "response": case["read"]["response"],
            }
        ],
    }
    if case.get("request_headers"):
        data["request_headers"] = case["request_headers"]
    if case.get("label_alternatives"):
        data["identity"]["label_alternatives"] = case["label_alternatives"]
    return parse_recipe(json.dumps(data).encode("utf-8"))


class CaseTransport:
    """Serves one case's documented identity and read responses."""

    def __init__(self, case):
        self.case = case
        self.requests = []
        self.sent_headers = {}
        self.identity = case["identity"]["response"]
        self.read = case.get("documented_response")
        self.failure = case.get("failure")

    def request(self, method, url, *, headers=None, body=None, cancelled=None):
        assert method == "GET" and body is None
        self.requests.append((method, url, dict(headers)))
        self.sent_headers = dict(headers or {})
        path = urlsplit(url).path
        if path == self.case["identity"]["request_path"]:
            return copy.deepcopy(self.identity)
        if self.failure is not None:
            raise ApiError(self.failure["status"])
        return copy.deepcopy(self.read)


class ExecutableContractCaseTests(unittest.TestCase):
    """Each case states what already passes and the smallest missing behaviour."""

    def setUp(self):
        self.registry = json.loads(
            (FIXTURES / "executable_cases.json").read_text("utf-8")
        )
        self.cases = self.registry["cases"]

    def case(self, name):
        return next(c for c in self.cases if c["id"] == name)

    def test_every_case_is_documented_and_states_both_halves_of_its_gap(self):
        ids = [c["id"] for c in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        for case in self.cases:
            with self.subTest(case=case["id"]):
                self.assertIn(case["kind"], self.registry["kinds"])
                if case["kind"] == "typed_post_read":
                    # A promoted case ships as a reviewed recipe of the same name.
                    self.assertTrue((ROOT / case["shipped_recipe"]).exists())
                    self.assertEqual(case["request"]["method"], "POST")
                else:
                    # A case that runs needs an origin the engine can accept.
                    self.assertIn(case["provider"], CONTRACT_ORIGINS)
                    self.assertEqual(case["request"]["method"], "GET")
                self.assertTrue(case["request"]["path"].startswith("/"))
                self.assertTrue(case["currently_passes"].endswith("."))
                self.assertTrue(case["smallest_missing_behavior"].endswith("."))
                self.assertTrue(case["expected"]["outcome"])
                if case["kind"] == "dispatch":
                    self.assertIn("request_path", case["identity"])
                    self.assertIn("destination", case["read"])
                    self.assertTrue(case["identity"]["subject"].startswith("/"))
                    self.assertTrue(case["identity"]["label"].startswith("/"))

    def test_recipes_generated_from_cases_parse_with_the_unchanged_engine(self):
        for case in self.cases:
            if case["kind"] != "dispatch":
                continue
            with self.subTest(case=case["id"]):
                recipe = contract_case_recipe(case)
                self.assertEqual(recipe.origin, CONTRACT_ORIGINS[case["provider"]])
                self.assertEqual(recipe.tools[0].name, "contract_read")
                # No credential ever reaches a generated recipe.
                self.assertNotIn("token", json.dumps(recipe.metadata()).lower())

    def test_dispatch_cases_prove_documented_reads_through_the_adapter(self):
        for case in self.cases:
            if case["kind"] != "dispatch":
                continue
            expected = case["expected"]
            with self.subTest(case=case["id"]):
                recipe = contract_case_recipe(case)
                transport = CaseTransport(case)
                if expected["outcome"] == "succeeded_with_reviewed_alternative":
                    adapter = self.connect(recipe, transport)
                    definition = adapter.tools()[0]
                    request = ConnectorRequest(
                        "read",
                        adapter.account.connector,
                        "contract_read",
                        "read",
                        case["read"]["destination"],
                        None,
                    )
                    definition.execute(request, self.cancelled)
                    # A documented null label falls back to a reviewed pointer.
                    self.assertEqual(adapter.account.label, expected["label"])
                    self.assertEqual(adapter.account.subject, expected["subject"])
                    continue
                if expected["outcome"] == "refused_before_install":
                    with self.assertRaises(AccountError) as caught:
                        self.connect(recipe, transport)
                    self.assertIn(expected["message_fragment"], str(caught.exception))
                    # The identity request was sent and nothing else was.
                    self.assertEqual(
                        [urlsplit(c[1]).path for c in transport.requests],
                        [case["identity"]["request_path"]],
                    )
                    continue
                adapter = self.connect(recipe, transport)
                definition = adapter.tools()[0]
                request = ConnectorRequest(
                    "read",
                    adapter.account.connector,
                    "contract_read",
                    "read",
                    case["read"]["destination"],
                    None,
                )
                if expected["outcome"] == "service_failure_not_guessed":
                    with self.assertRaises(ApiError):
                        definition.execute(request, self.cancelled)
                    self.assertEqual(transport.requests[-1][0], "GET")
                    continue
                result = definition.execute(request, self.cancelled)
                self.assertEqual(result.state, expected["outcome"])
                self.assertEqual(json.loads(result.text), expected["projected"])
                if "header_check" in expected:
                    for header, value in expected["header_check"].items():
                        self.assertEqual(transport.sent_headers.get(header), value)
                # The reviewed path is used verbatim and nothing else is called.
                self.assertEqual(
                    transport.requests[-1][1],
                    CONTRACT_ORIGINS[case["provider"]]
                    + recipe.tools[0].path.replace(
                        "{destination}", case["read"]["destination"]
                    ),
                )
                self.assertNotIn(TOKEN, result.text)

    def connect(self, recipe, transport):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        catalog = RecipeStore(root / "catalog.json")
        catalog.install(recipe)
        accounts = AccountStore(root / "accounts.json", MemorySecrets())
        self.cancelled = threading.Event()
        account = connect_recipe(
            recipe,
            catalog,
            accounts,
            TOKEN,
            ["contract_read"],
            self.cancelled,
            http=transport,
        )
        return RecipeConnector(recipe, catalog, account, accounts, http=transport)

    def test_transport_cases_prove_the_header_and_query_gates_refuse_early(self):
        for name in ("figma_credential_token_header",):
            case = self.case(name)
            with self.subTest(case=name):
                http = RecipeHttp(CONTRACT_ORIGINS[case["provider"]])
                with self.assertRaises(ValueError) as caught:
                    http.request(
                        "GET",
                        CONTRACT_ORIGINS[case["provider"]] + case["request"]["path"],
                        headers=case["request"]["headers"],
                        cancelled=threading.Event(),
                    )
                self.assertIn(
                    case["expected"]["message_fragment"], str(caught.exception)
                )
                self.assertEqual(case["expected"]["outcome"], "refused_before_dispatch")

    def test_an_unreviewed_query_parameter_is_refused_before_dispatch(self):
        documented = self.case("figma_document_read_body_bound")["request"]["query"]
        self.assertEqual(documented, {"depth": "1"})
        http = RecipeHttp(CONTRACT_ORIGINS["Figma"])
        with self.assertRaises(ValueError) as caught:
            http.request(
                "GET",
                CONTRACT_ORIGINS["Figma"] + "/v1/files/fixture-file-key?depth=1",
                headers={"Authorization": "Bearer " + TOKEN},
                cancelled=threading.Event(),
            )
        self.assertIn("pagination parameter", str(caught.exception))

    def test_documented_bounds_stay_recorded_as_pending_not_executable_here(self):
        for name in (
            "figma_document_read_body_bound",
            "figma_oversized_success_is_a_failure",
        ):
            case = self.case(name)
            with self.subTest(case=name):
                bound = case["engine_bound"]["body_bytes"]
                self.assertEqual(bound, 128 * 1024)
                self.assertGreater(case["synthetic_body_bytes"], bound)
                self.assertIn(
                    "browser/agents/connectors/recipe_http.py",
                    case["engine_bound"]["source"],
                )
        local = self.case("figma_document_read_body_bound")
        self.assertEqual(local["expected"]["outcome"], "not_executable_locally")
        self.assertIn("public HTTPS domain", local["expected"]["reason"])
        # An oversized success must remain a failure, not a partial read.
        oversized = self.case("figma_oversized_success_is_a_failure")
        self.assertEqual(oversized["expected"]["outcome"], "must_remain_a_failure")
        self.assertEqual(oversized["expected"]["status"], 200)
        self.assertIn("None", oversized["smallest_missing_behavior"])


class AsanaProfileTests(ProfileCase):
    """C2 audit: a personal-token single-resource read, proved through the adapter."""

    def setUp(self):
        self.recipe = packaged_recipe("asana")
        self.adapter = self.install(self.recipe, "asana")

    def test_identity_uses_the_documented_me_route_and_data_envelope(self):
        self.assertEqual(self.recipe.identity_path, "/api/1.0/users/me")
        self.assertEqual(self.recipe.subject_pointer, "/data/gid")
        self.assertEqual(self.recipe.label_pointer, "/data/name")
        self.assertEqual(self.adapter.account.subject, "12345")
        self.assertEqual(self.adapter.account.label, "Fixture User")
        # email is opt-in through field selection, so it is never the label.
        self.assertNotEqual(self.recipe.label_pointer, "/data/email")

    def test_project_read_projects_documented_fields_and_explicit_nulls(self):
        result = self.read(self.adapter, "read_project", "1331")
        self.assertEqual(result.state, "succeeded")
        selected = json.loads(result.text)
        self.assertEqual(selected["gid"], "1331")
        self.assertEqual(selected["name"], "Fixture project")
        self.assertEqual(selected["due_on"], "2019-09-15")
        self.assertEqual(selected["owner"]["name"], "Fixture User")
        self.assertEqual(selected["url"], "https://app.asana.com/0/12345/1331/list")
        empty = json.loads(self.read(self.adapter, "read_project", "1332").text)
        self.assertIsNone(empty["due_on"])
        self.assertIsNone(empty["owner"])
        self.assertEqual(self.api.posts, [])
        self.assertEqual(
            self.api.calls[-1][1], "https://app.asana.com/api/1.0/projects/1332"
        )

    def test_task_read_returns_documented_nullable_fields_as_null(self):
        selected = json.loads(self.read(self.adapter, "read_task", "12345").text)
        self.assertEqual(selected["gid"], "12345")
        self.assertFalse(selected["completed"])
        self.assertIsNone(selected["due_on"])
        self.assertEqual(selected["assignee"]["name"], "Fixture User")
        self.assertEqual(
            [label for label, _ in self.recipe.tools[1].response],
            ["gid", "name", "notes", "completed", "due_on", "assignee", "url"],
        )
        self.assertNotIn(TOKEN, json.dumps(selected))

    def test_gid_destinations_reject_paths_queries_and_spaces(self):
        for tool in self.recipe.tools:
            for value in (
                "1331/notes",
                "../1331",
                "1331?opt_fields=name",
                "a b",
                "x/y",
            ):
                with (
                    self.subTest(tool=tool.name, value=value),
                    self.assertRaises(RecipeError),
                ):
                    tool.destination(value)
            self.assertEqual(tool.destination("1331"), "1331")

    def test_documented_failures_surface_and_never_create_anything(self):
        for status in (401, 403, 404, 429):
            with self.subTest(status=status):
                self.api.fail("GET", "/api/1.0/projects/1331", status)
                with self.assertRaises(ApiError):
                    self.read(self.adapter, "read_project", "1331")
                self.api.failure = None
        self.assertEqual(self.api.posts, [])

    def test_no_write_is_offered_because_a_create_needs_a_body_destination(self):
        self.assertEqual([t.effect for t in self.recipe.tools], ["read", "read"])
        for tool in self.recipe.tools:
            self.assertFalse(tool.request)
            self.assertFalse(tool.request_template)
            self.assertEqual(tool.idempotency_header, "")
            self.assertIsNone(tool.reconciliation)
        # Asana documents creating a task with a workspace or project named in
        # the body, which no reviewed path can carry, so nothing claims to do it.
        self.assertEqual(len(self.recipe.tools), 2)


class RaindropProfileTests(ProfileCase):
    """C2 audit: a bookmark service whose collection reads need no new capability."""

    def setUp(self):
        self.recipe = packaged_recipe("raindrop")
        self.adapter = self.install(self.recipe, "raindrop")

    def test_identity_uses_the_documented_user_document(self):
        self.assertEqual(self.recipe.origin, "https://api.raindrop.io")
        self.assertEqual(self.recipe.identity_path, "/rest/v1/user")
        self.assertEqual(self.recipe.subject_pointer, "/user/_id")
        self.assertEqual(self.recipe.label_pointer, "/user/fullName")
        self.assertEqual(self.adapter.account.subject, "32")
        self.assertEqual(self.adapter.account.label, "Fixture User")
        self.assertEqual(self.recipe.version, 2)

    def test_collection_read_projects_only_documented_fields(self):
        result = self.read(self.adapter, "read_collection", "8492393")
        self.assertEqual(
            json.loads(result.text),
            {"id": 8492393, "title": "Development", "count": 16, "view": "list"},
        )
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.raindrop.io/rest/v1/collection/8492393",
        )
        self.assertEqual(self.api.posts, [])
        collection = self.recipe.tools[0]
        for value in ("8492393/children", "../8492393", "8492393?page=1"):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                collection.destination(value)

    def test_root_collection_listing_is_one_documented_response(self):
        selected = json.loads(
            self.read(self.adapter, "list_root_collections", "account").text
        )
        self.assertEqual(
            [c["title"] for c in selected["collections"]], ["Development", "Reading"]
        )
        self.assertEqual(self.api.posts, [])
        # Paging is documented as page and perpage, so no cursor is declared.
        self.assertIsNone(self.recipe.tools[1].pagination)

    def test_an_application_level_failure_fails_closed_instead_of_looking_empty(self):
        self.api.data["routes"]["/rest/v1/collections"] = {
            "result": False,
            "error": "view",
            "errorMessage": "Collection validation failed: view: `bla` is not a valid enum value.",
        }
        with self.assertRaises((RecipeError, KeyError, ApiError)):
            self.read(self.adapter, "list_root_collections", "account")
        self.assertEqual(self.api.posts, [])
        self.assertEqual(
            self.api.data["routes"]["/rest/v1/collections"]["result"], False
        )

    def test_no_write_is_offered_because_a_bookmark_needs_a_link_input(self):
        self.assertEqual([t.effect for t in self.recipe.tools], ["read", "read"])
        self.assertEqual(self.recipe.tools[0].destination_type, "resource_id")
        self.assertEqual(self.recipe.tools[1].destination_type, "account")
        for tool in self.recipe.tools:
            self.assertFalse(tool.request)
            self.assertFalse(tool.pagination)


class ZoteroLibraryTemplateTests(ProfileCase):
    """C2 audit: a user-pinned library id, with the mismatch disclosed in source."""

    PLACEHOLDER = "REPLACE-WITH-YOUR-ZOTERO-USER-ID"

    def setUp(self):
        self.template = (
            PACKAGED / "templates" / "zotero-library-template.json"
        ).read_bytes()
        self.assertIn(self.PLACEHOLDER.encode(), self.template)
        self.recipe = parse_recipe(
            self.template.replace(self.PLACEHOLDER.encode(), b"12345")
        )
        self.adapter = self.install(self.recipe, "zotero")

    def test_template_is_offered_only_after_a_user_fixes_a_library_id(self):
        self.assertNotIn("zotero-library-template.json", packaged_slugs())
        unedited = parse_recipe(self.template)
        for tool in unedited.tools:
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.path.count(self.PLACEHOLDER), 1)
                self.assertIn("user-supplied and unchecked", tool.description)

    def test_identity_and_read_use_the_documented_routes(self):
        self.assertEqual(self.recipe.identity_path, "/keys/current")
        self.assertEqual(self.recipe.subject_pointer, "/userID")
        self.assertEqual(self.recipe.label_pointer, "/username")
        self.assertEqual(self.adapter.account.subject, "12345")
        self.assertEqual(self.adapter.account.label, "Fixture User")
        result = self.read(self.adapter, "read_item", "ABCD2345")
        self.assertEqual(
            json.loads(result.text),
            {
                "key": "ABCD2345",
                "version": 301,
                "item_type": "journalArticle",
                "date_added": "2025-01-15T10:30:00Z",
                "date_modified": "2025-01-16T10:30:00Z",
            },
        )
        self.assertEqual(
            self.api.calls[-1][1],
            "https://api.zotero.org/users/12345/items/ABCD2345",
        )
        self.assertEqual(self.api.posts, [])

    def test_only_one_documented_item_key_form_is_accepted(self):
        read = self.recipe.tools[0]
        self.assertEqual(read.destination("ABCD2345"), "ABCD2345")
        for value in (
            "ABCD2345/children",
            "../ABCD2345",
            "ABCD2345?format=json",
            "a/b",
        ):
            with self.subTest(value=value), self.assertRaises(RecipeError):
                read.destination(value)

    def test_a_wrong_library_or_item_fails_with_the_service_own_answer(self):
        self.api.fail("GET", "/users/12345/items/ABCD2345", 404)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "read_item", "ABCD2345")
        self.assertEqual(self.api.posts, [])
        # The pinned id is never re-derived from identity or retried another way.
        self.assertEqual(
            [urlsplit(c[1]).path for c in self.api.calls[-1:]],
            ["/users/12345/items/ABCD2345"],
        )


class Microsoft365ReadProfileTests(ProfileCase):
    """C4 audit: Graph reads with a token the user obtains outside Steed."""

    def setUp(self):
        self.recipe = packaged_recipe("microsoft365-read")
        self.adapter = self.install(self.recipe, "microsoft365")

    def test_identity_uses_user_principal_name_not_a_nullable_mail(self):
        self.assertEqual(self.recipe.identity_path, "/v1.0/me")
        self.assertEqual(self.recipe.subject_pointer, "/id")
        self.assertEqual(self.recipe.label_pointer, "/userPrincipalName")
        self.assertIsNone(self.api.data["identity"]["/v1.0/me"]["mail"])
        self.assertEqual(self.adapter.account.subject, "fixture-user-id")
        self.assertEqual(self.adapter.account.label, "fixture@example.test")

    def test_drive_item_read_works_for_a_file_and_for_a_folder(self):
        document = json.loads(
            self.read(self.adapter, "read_drive_item", "fixture-item").text
        )
        self.assertEqual(document["id"], "fixture-item")
        self.assertEqual(document["url"], "https://fixture.example/document")
        self.assertEqual(document["size"], 1024)
        # A folder omits the file facet entirely, and both kinds still read.
        folder = json.loads(
            self.read(self.adapter, "read_drive_item", "fixture-folder").text
        )
        self.assertEqual(folder["id"], "fixture-folder")
        self.assertNotIn("file", folder)
        self.assertNotIn("folder", folder)
        self.assertEqual(self.api.posts, [])

    def test_collection_reads_stop_at_the_first_page_and_never_follow_next_link(self):
        events = json.loads(
            self.read(self.adapter, "list_events_first_page", "account").text
        )
        self.assertEqual([e["subject"] for e in events["events"]], ["Fixture meeting"])
        self.assertNotIn("@odata.nextLink", events)
        self.assertIn(
            "@odata.nextLink",
            json.dumps(self.api.data["routes"]["/v1.0/me/events"]),
        )
        lists = json.loads(
            self.read(self.adapter, "list_todo_lists_first_page", "account").text
        )
        self.assertEqual(
            [row["displayName"] for row in lists["lists"]], ["Fixture list"]
        )
        self.assertFalse(any("?" in call[1] for call in self.api.calls))
        self.assertIn(
            "never follows it",
            self.definition(self.adapter, "list_events_first_page").description,
        )
        for tool in self.recipe.tools:
            self.assertIsNone(tool.pagination)

    def test_no_write_is_offered_for_this_first_subset(self):
        self.assertEqual(
            [t.effect for t in self.recipe.tools], ["read", "read", "read"]
        )
        self.assertEqual(
            [t.name for t in self.recipe.tools if t.destination_type == "account"],
            ["list_events_first_page", "list_todo_lists_first_page"],
        )

    def test_documented_failure_statuses_surface_and_change_nothing(self):
        for status in (401, 403, 404, 429):
            with self.subTest(status=status):
                self.api.fail("GET", "/v1.0/me/drive/items/fixture-item", status)
                with self.assertRaises(ApiError):
                    self.read(self.adapter, "read_drive_item", "fixture-item")
                self.api.failure = None
        self.assertEqual(self.api.posts, [])


class ProjectedFieldSetTests(ProfileCase):
    """C8: only fields a provider returns by default may be projected."""

    def setUp(self):
        self.asana = json.loads((FIXTURES / "asana.json").read_text("utf-8"))
        self.raindrop = json.loads((FIXTURES / "raindrop.json").read_text("utf-8"))

    def test_no_asana_opt_in_field_is_projected(self):
        opt_in = {
            "created_by",
            "dependencies",
            "dependents",
            "external",
            "html_notes",
            "has_subtasks_date_mismatch",
            "is_rendered_as_separator",
            "num_subtasks",
            "current_status",
            "project_brief",
            "created_from_template",
        }
        projected = set()
        for tool in packaged_recipe("asana").tools:
            for _, pointer in tool.response:
                for field in pointer.strip("/").split("/"):
                    projected.add(field)
        self.assertFalse(projected & opt_in, projected & opt_in)
        # notes is returned by default and is projected; html_notes is not.
        self.assertIn("notes", projected)
        self.assertNotIn("html_notes", projected)
        self.assertTrue(any("Opt In" in note for note in self.asana["notes"]))

    def test_asana_projection_stays_inside_the_documented_schema(self):
        declared = {
            "gid",
            "resource_type",
            "name",
            "notes",
            "archived",
            "completed",
            "due_on",
            "start_on",
            "owner",
            "assignee",
            "completed_at",
            "permalink_url",
        }
        for tool in packaged_recipe("asana").tools:
            with self.subTest(tool=tool.name):
                for label, pointer in tool.response:
                    self.assertIn(pointer.strip("/").split("/")[-1], declared, label)
        # A project has no assignee and a task has no projects field.
        project = {p for _, p in packaged_recipe("asana").tools[0].response}
        task = {p for _, p in packaged_recipe("asana").tools[1].response}
        self.assertNotIn("/data/assignee", project)
        self.assertNotIn("/data/projects", task)

    def test_raindrop_uses_the_documented_singular_item_route(self):
        read = packaged_recipe("raindrop").tools[0]
        self.assertEqual(read.path, "/rest/v1/collection/{destination}")
        self.assertEqual(
            [p for _, p in read.response],
            ["/item/_id", "/item/title", "/item/count", "/item/view"],
        )
        listing = packaged_recipe("raindrop").tools[1]
        self.assertEqual(listing.path, "/rest/v1/collections")
        self.assertIn(
            "no failure body is documented", " ".join(self.raindrop["notes"]).lower()
        )
        self.assertEqual(
            self.raindrop["errors"]["application_failure"]["status"], "undocumented"
        )

    def test_token_lifetime_facts_are_recorded_per_provider(self):
        # C8 asks for expiry to be tracked per provider rather than assumed.
        expected = {
            "asana": ("persistent by default", "no documented expiry duration"),
            "gitlab": ("midnight UTC", "cannot be reactivated"),
            "github": ("1 and 366", "30 days"),
            "todoist": ("no expiry is documented", "401"),
        }
        for provider, phrases in expected.items():
            lifetime = json.loads((FIXTURES / (provider + ".json")).read_text("utf-8"))[
                "token_lifetime"
            ]["documented"]
            with self.subTest(provider=provider):
                for phrase in phrases:
                    self.assertIn(phrase.lower(), lifetime.lower(), provider)

    def test_the_setup_guide_states_each_token_lifetime(self):
        guide = (ROOT / "docs/connector-setup.md").read_text("utf-8").lower()
        for phrase in (
            "persistent by default",
            "midnight utc",
            "between 1 and 366 days",
            "no expiry is documented for a todoist personal token",
        ):
            self.assertIn(phrase, guide)


class AcceptanceWorksheetTests(unittest.TestCase):
    """C6: a complete, reproducible worksheet with live fields left empty."""

    def setUp(self):
        self.worksheet = json.loads(
            (FIXTURES / "acceptance_worksheet.json").read_text("utf-8")
        )
        self.rows = {row["provider"]: row for row in self.worksheet["providers"]}

    def test_a_worksheet_row_exists_for_every_shipped_provider(self):
        self.assertEqual(
            set(self.rows),
            {
                "asana",
                "dropbox",
                "gitlab",
                "github",
                "linear",
                "microsoft365",
                "notion",
                "raindrop",
                "todoist",
                "zotero",
            },
        )
        expectations = set(self.worksheet["fields"]) - {
            "date",
            "api_version",
            "case",
            "setup_and_least_permission",
        }
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                self.assertTrue(row["reviewed_source"])
                self.assertTrue(row["official_reference"].startswith("https://"))
                self.assertTrue(row["tools"])
                self.assertTrue(row["least_permission"].endswith("."))
                self.assertEqual(
                    sorted(row["synthetic_expectations"]), sorted(expectations)
                )

    def phase_contract(self):
        return {
            phase["id"]: phase for phase in self.worksheet["phase_contract"]["phases"]
        }

    def phase_sequence(self, row):
        """The phase sequence actually required, with not-applicable phases dropped."""

        required = [
            phase
            for phase in self.worksheet["phase_contract"]["phases"]
            if phase.get("applies_to") != "services_offering_a_write"
            or any(tool.startswith("create_") for tool in row["tools"])
        ]
        return [phase["id"] for phase in required]

    def test_phase_order_is_structurally_enforced_for_every_service(self):
        phases = self.phase_contract()
        self.assertEqual(phases["disconnect"].get("last"), True)
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                recorded = [step["phase"] for step in row["steps"]]
                required = self.phase_sequence(row)
                # Every required phase appears, in order, with no phase after
                # disconnect and no unknown phase.
                position = 0
                for phase in required:
                    with self.subTest(provider=provider, phase=phase):
                        self.assertIn(phase, recorded[position:], provider)
                        index = recorded.index(phase, position)
                        self.assertGreaterEqual(index, position, provider)
                        position = index + 1
                self.assertNotIn("disconnect", recorded[:-1], provider)
                self.assertEqual(recorded[-1], "disconnect", provider)
                for step in row["steps"]:
                    self.assertIn(step["phase"], phases, provider)
                    self.assertTrue(step["operation"].strip(), provider)
                    self.assertLessEqual(len(step["operation"]), 400, provider)

    def test_step_statuses_declare_themselves_rather_than_implying_success(self):
        allowed = set(self.worksheet["step_statuses"])
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                for step in row["steps"]:
                    self.assertIn(
                        step.get("status", "executable"),
                        allowed | {"executable"},
                        provider,
                    )

    def test_write_and_receipt_phases_are_explicitly_unavailable_when_read_only(self):
        writes = {
            provider: any(tool.startswith("create_") for tool in row["tools"])
            for provider, row in self.rows.items()
        }
        for provider, row in self.rows.items():
            marked = [
                step.get("status", "executable")
                for step in row["steps"]
                if step["phase"] in ("write", "receipt")
            ]
            with self.subTest(provider=provider):
                if writes[provider]:
                    self.assertNotIn("not_applicable", marked, provider)
                    for step in row["steps"]:
                        if step["phase"] in ("write", "receipt"):
                            self.assertTrue(step["operation"].strip())
                else:
                    # A read-only service says so instead of leaving a gap.
                    self.assertEqual(set(marked), {"not_applicable"}, provider)

    def test_uncertain_writes_are_checked_in_the_service_and_never_resent(self):
        for provider, row in self.rows.items():
            if not any(tool.startswith("create_") for tool in row["tools"]):
                continue
            joined = " ".join(step["operation"] for step in row["steps"]).lower()
            with self.subTest(provider=provider):
                self.assertIn("uncertain", joined, provider)
                self.assertIn("do not resend", joined, provider)
                self.assertIn("service ui", joined, provider)

    def test_the_github_confirming_read_is_recorded_once_and_called_manual(self):
        row = self.rows["github"]
        receipts = [s for s in row["steps"] if s["phase"] == "receipt"]
        self.assertEqual(len(receipts), 2, "one receipt and one uncertain check")
        manual = [s for s in receipts if "manual" in s["operation"].lower()]
        self.assertEqual(len(manual), 1, "the confirming read appears exactly once")
        self.assertIn("not automatic reconciliation", manual[0]["operation"].lower())
        self.assertEqual(
            sum(
                1
                for s in row["steps"]
                if "not automatic reconciliation" in s["operation"].lower()
            ),
            1,
        )

    def test_the_zotero_mismatch_check_does_not_claim_opening_a_library_changes_a_read(
        self,
    ):
        row = self.rows["zotero"]
        joined = " ".join(step["operation"] for step in row["steps"]).lower()
        self.assertIn("opening another library in the service does not change", joined)
        self.assertIn("item key that belongs to a different library", joined)
        self.assertIn("separately reviewed copy", joined)
        # The optional alternative is labelled, and cleanup is covered.
        optional = [
            step
            for step in row["steps"]
            if step.get("status") == "optional_separately_instantiated"
        ]
        self.assertEqual(len(optional), 1)
        self.assertIn("disable that second profile", optional[0]["operation"].lower())
        self.assertIn(
            "both accounts", joined, "cleanup mentions the optional second account"
        )

    def test_the_gitlab_quick_action_subcase_is_bounded_or_pending(self):
        row = self.rows["gitlab"]
        quick = [
            step
            for step in row["steps"]
            if "quick-action" in step["operation"].lower()
            or "quick action" in step["operation"].lower()
        ]
        self.assertEqual(len(quick), 1)
        step = quick[0]
        self.assertEqual(step["status"], "pending_owner_approval")
        operation = step["operation"].lower()
        self.assertIn("non-destructive", operation)
        self.assertIn("cleanup", operation)
        self.assertIn("leave pending", operation)
        # The ordinary write step must not smuggle a quick action in.
        plain = [
            step
            for step in row["steps"]
            if step["phase"] == "write"
            and step.get("status") != "pending_owner_approval"
        ]
        self.assertEqual(len(plain), 1)
        self.assertIn("no slash command", plain[0]["operation"].lower())

    def test_live_fields_are_empty_and_cannot_be_filled_from_a_fixture(self):
        self.assertIn(
            "Live fields stay empty",
            self.worksheet["live_fields_may_not_be_filled_from_fixtures"],
        )
        self.assertIn(
            "synthetic_expectations",
            self.worksheet["live_fields_may_not_be_filled_from_fixtures"],
        )
        self.assertIn("a fixture cannot fill a live field", self.worksheet["note"])
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                self.assertEqual(sorted(row["live"]), sorted(self.worksheet["fields"]))
                for field, value in row["live"].items():
                    self.assertEqual(value, "", provider + "." + field)
                self.assertEqual(row["live"]["case"], "")
                self.assertTrue(row["synthetic_expectations"])

    def test_live_acceptance_needs_an_approved_task_and_specific_preconditions(self):
        note = (
            self.worksheet["note"] + " " + " ".join(self.worksheet["how_to_use"])
        ).lower()
        self.assertIn("no account has been connected", note)
        self.assertIn("never upgraded to live by editing this file", note)
        self.assertIn(
            "a fixture cannot fill a live field", self.worksheet["note"].lower()
        )
        self.assertTrue(self.worksheet["live_acceptance_preconditions"])
        self.assertTrue(
            any(
                "maintainer-approved live acceptance task" in item
                for item in self.worksheet["live_acceptance_preconditions"]
            )
        )
        self.assertTrue(
            any(
                "delete" in item
                for item in self.worksheet["live_acceptance_preconditions"]
            )
        )
        self.assertTrue(
            any(
                "credential" in item
                for item in self.worksheet["live_acceptance_preconditions"]
            )
        )


class TypedPostReadCaseTests(unittest.TestCase):
    """C7: official POST-read contracts, now expressed by the shared typed contract."""

    def setUp(self):
        self.registry = json.loads(
            (FIXTURES / "executable_cases.json").read_text("utf-8")
        )
        self.gated = [
            case for case in self.registry["cases"] if case["kind"] == "typed_post_read"
        ]

    def test_every_priority_family_has_a_promoted_post_read_case(self):
        self.assertEqual(
            sorted(case["provider"] for case in self.gated),
            ["Dropbox", "Linear", "Notion"],
            "one promoted POST-read case per priority family",
        )
        self.assertEqual(len(self.gated), 3)
        self.assertIn("typed_post_read", self.registry["kinds"])
        self.assertNotIn("gated_post_read", self.registry["kinds"])
        self.assertIn("promoted", self.registry["typed_post_read_note"])
        # Each case names the shipped recipe it is reviewed against.
        for case in self.gated:
            recipe = ROOT / case["shipped_recipe"]
            with self.subTest(case=case["id"]):
                self.assertTrue(recipe.exists(), case["shipped_recipe"])

    def test_each_gated_case_records_the_official_wire_contract(self):
        for case in self.gated:
            with self.subTest(case=case["id"]):
                request = case["request"]
                self.assertEqual(request["method"], "POST")
                self.assertTrue(request["path"].startswith("/"))
                self.assertIn("Authorization", request["headers"])
                self.assertTrue(case["reviewed_inputs"])
                self.assertTrue(case["documented_response"])
                self.assertTrue(case["documented_failures"])
                self.assertTrue(case["documented_limits"])
                self.assertTrue(case["documented_do_not"])
                self.assertTrue(case["currently_passes"].endswith("."))
                self.assertTrue(case["smallest_missing_behavior"].endswith("."))
                self.assertEqual(
                    case["expected"]["outcome"],
                    "not_executable_until_shared_contract",
                )
                self.assertTrue(case["expected"]["reason"].endswith("."))

    def test_each_gated_case_is_self_contained_for_the_runtime_owner(self):
        self.assertRegex(
            self.registry["documentation_check_date"], r"^\d{4}-\d{2}-\d{2}$"
        )
        origins = {
            "Notion": "https://api.notion.com",
            "Linear": "https://api.linear.app",
            "Dropbox": "https://api.dropboxapi.com",
        }
        for case in self.gated:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["origin"], origins[case["provider"]])
                self.assertTrue(case["references"])
                for reference in case["references"]:
                    self.assertTrue(reference.startswith("https://"), reference)
                # A synthesized document is labelled as such, never as an example.
                if (
                    "response_provenance" in case
                    or "documented_response_provenance" in case
                ):
                    provenance = case.get(
                        "response_provenance",
                        case.get("documented_response_provenance"),
                    )
                    self.assertTrue(provenance.strip())
                self.assertIn("cancellation", case)
                self.assertIn("before dispatch", case["cancellation"])

    def test_linear_case_qualifies_every_rate_and_complexity_figure(self):
        case = next(c for c in self.gated if c["provider"] == "Linear")
        self.assertIn("https://linear.app/developers/rate-limiting", case["references"])
        limits = " ".join(case["documented_limits"])
        for phrase in (
            "2,500 for an API key",
            "5,000 for an OAuth app",
            "600 per IP unauthenticated",
            "3,000,000 points for an API key",
            "2,000,000 for an OAuth app",
            "100,000 unauthenticated",
            "10,000 complexity points",
        ):
            self.assertIn(phrase, limits, phrase)
        # No unqualified complexity budget may remain.
        self.assertNotIn("the hourly complexity budget is", limits)
        # Identity is a POST, and the body schema is undocumented.
        self.assertIn("no separate identity endpoint", case["identity"]["note"])
        self.assertFalse(case["reviewed_inputs"]["body_schema_documented"])
        self.assertIn("not published", case["reviewed_inputs"]["body_note"])
        self.assertIn("query Me", case["official_example_query"])

    def test_notion_case_separates_documented_fields_from_synthesized_documents(self):
        case = next(c for c in self.gated if c["provider"] == "Notion")
        self.assertIn("synthesized", case["documented_response_provenance"])
        self.assertIn("2025-09-03", case["request"]["headers"]["Notion-Version"])
        identity = case["identity"]
        self.assertEqual(identity["path"], "/v1/users/me")
        self.assertEqual(identity["subject_pointer"], "/id")
        self.assertIn("optional rather than nullable", identity["label_limitation"])
        self.assertTrue(case["pagination"]["protocol"].startswith("documented cursor"))
        self.assertIn("must not be parsed", case["pagination"]["note"])

    def test_dropbox_case_documents_identity_body_and_continuation(self):
        case = next(c for c in self.gated if c["provider"] == "Dropbox")
        identity = case["identity"]
        self.assertEqual(identity["method"], "POST")
        self.assertEqual(identity["path"], "/2/users/get_current_account")
        self.assertEqual(identity["body"], {})
        self.assertEqual(identity["auth"], "user")
        self.assertIn("Void", identity["body_note"])
        self.assertIn("account_id", identity["documented_prohibition"])
        continuation = case["continuation"]
        self.assertEqual(continuation["path"], "/2/files/list_folder/continue")
        self.assertEqual(continuation["method"], "POST")
        self.assertEqual(list(continuation["body"]), ["cursor"])
        self.assertIn("has_more", continuation["same_response_shape"])
        pages = case["empty_and_continued_pages"]
        self.assertIn("empty entries array", pages["empty_page"]["documented"])
        self.assertIn("new cursor", pages["continued_page"]["documented"])
        # The unverifiable error envelope is called out, not quietly dropped.
        self.assertIn("error_summary", case["verification_note"])
        self.assertIn("unverified", case["verification_note"].lower())

    def test_promoted_cases_and_their_recipes_carry_no_credential(self):
        for case in self.gated:
            body = json.dumps(case).lower()
            with self.subTest(case=case["id"]):
                for marker in ("secret_", "ntn_", "ghp_", "glpat-"):
                    self.assertNotIn(marker, body)
                # The shipped recipe is reviewed too, and holds no credential.
                recipe = (ROOT / case["shipped_recipe"]).read_text("utf-8").lower()
                for marker in ("secret", 'token":', "bearer ", TOKEN.lower()):
                    self.assertNotIn(marker, recipe)
                # Exactly one recipe ships per promoted family, with no template twin.
                slug = case["shipped_recipe"].rsplit("/", 1)[-1]
                self.assertTrue((PACKAGED / slug).exists())
                self.assertFalse((PACKAGED / "templates" / slug).exists())

    def test_notion_case_records_the_documented_prohibitions_and_limits(self):
        case = next(c for c in self.gated if c["provider"] == "Notion")
        joined = " ".join(case["documented_do_not"])
        self.assertIn("Do not parse, validate or store cursors", joined)
        self.assertIn("in_trash", joined)
        self.assertIn("sort order", joined)
        self.assertIn("10,000 results", " ".join(case["documented_limits"]))
        self.assertIn("is_archived", case["documented_body_fields"])
        self.assertIn("2025-09-03", json.dumps(case["request"]["headers"]))

    def test_linear_case_records_partial_success_as_a_failure_not_data(self):
        case = next(c for c in self.gated if c["provider"] == "Linear")
        self.assertIn("partial", case["documented_failures"])
        self.assertIn("200", case["documented_failures"]["partial"])
        self.assertIn(
            "errors array before assuming success",
            " ".join(case["documented_do_not"]),
        )
        self.assertIn("10,000 complexity points", " ".join(case["documented_limits"]))
        self.assertEqual(
            case["reviewed_inputs"]["query"], "query Me { viewer { id name email } }"
        )

    def test_dropbox_case_separates_identity_from_listing_and_names_the_limits(self):
        case = next(c for c in self.gated if c["provider"] == "Dropbox")
        identity = case["documented_identity"]
        self.assertEqual(identity["subject_pointer"], "/account_id")
        self.assertEqual(identity["label_pointer"], "/name/display_name")
        joined = " ".join(case["documented_do_not"])
        self.assertIn("email as an account key", joined)
        self.assertIn("email_verified", joined)
        self.assertIn("2000", " ".join(case["documented_limits"]))
        # Identity is a POST too, so nothing about this family is expressible yet.
        self.assertIn("Identity is a POST", case["expected"]["reason"])

    def test_shared_capability_queue_records_post_reads_as_delivered(self):
        shared = json.loads((FIXTURES / "shared_capabilities.json").read_text("utf-8"))
        group = next(g for g in shared["groups"] if g["id"] == "post_reads")
        self.assertEqual(group["status"], "delivered")
        self.assertIn("Delivered on main", group["engine_limit"])
        self.assertEqual(sorted(group["services"]), ["Dropbox", "Linear", "Notion"])
        # A delivered capability blocks nothing and drops off the queue.
        for requirement in group["requirements"]:
            self.assertEqual(requirement["blocks"], [])
            self.assertTrue((ROOT / requirement["delivered_by"]).exists())
        # What the contract still cannot express stays written down.
        self.assertTrue(group["still_missing"])
        for gap in group["still_missing"]:
            self.assertTrue(gap.endswith("."))


def _project(adapter, tool_name, document):
    """The labels a tool selects, from a documented response document."""

    tool = next(t for t in adapter.recipe.tools if t.name == tool_name)
    from browser.agents.connectors.connector_recipes import select

    return {label: select(document, pointer) for label, pointer in tool.response}


class StarterWorkflowTests(ProfileCase):
    """C9: a whole task-to-result run for the starters that can express one.

    Each test walks the shape a real task would: connect an account, read context,
    build a draft, review the exact payload, dispatch it once, read the receipt, then
    confirm the result by a follow-up read the caller performs. The confirming read is
    never claimed as automatic reconciliation, an altered draft is refused before any
    dispatch, and an uncertain write is never resent.
    """

    def workflow(
        self,
        adapter,
        read_tool,
        read_destination,
        write_tool,
        write_destination,
        confirm_tool,
        confirm_path,
        confirm_document,
        artifact,
    ):
        api, cancelled = self.api, self.cancelled

        context = self.read(adapter, read_tool, read_destination)
        self.assertEqual(context.state, "succeeded")
        self.assertEqual(api.posts, [], "reading context must not write")

        request, definition, review = self.reviewed_create(
            adapter, write_tool, write_destination, artifact
        )
        # An unreviewed payload is refused before dispatch.
        self.assertEqual(definition.execute(request, cancelled).state, "not_applied")
        self.assertEqual(api.posts, [])
        receipt = definition.execute(replace(request, review=review), cancelled)
        self.assertEqual(receipt.state, "succeeded")
        self.assertEqual(len(api.posts), 1, "exactly one dispatch")

        # The service stores what was reviewed, and the caller reads it back.
        api.data["routes"][confirm_path] = confirm_document
        confirmed = self.read(
            adapter, confirm_tool, urlsplit(confirm_path).path.strip("/").split("/")[-1]
        )
        self.assertEqual(confirmed.state, "succeeded")
        self.assertEqual(
            json.loads(confirmed.text),
            _project(adapter, confirm_tool, confirm_document),
        )
        self.assertEqual(len(api.posts), 1, "the confirming read must not write")
        return receipt, confirmed

    def test_todoist_read_draft_review_receipt_and_confirming_read(self):
        adapter = self.install(packaged_recipe("todoist"), "todoist")
        receipt, confirmed = self.workflow(
            adapter,
            "read_task",
            "6XGgmFVcrG5RRjVr",
            "create_task",
            "account",
            "read_task",
            "/api/v1/tasks/6XGgmFVcrG5RRjVrC",
            {"id": "6XGgmFVcrG5RRjVrC", "content": "Workflow title"},
            draft_artifact("Workflow draft", "Workflow title"),
        )
        self.assertEqual(
            self.api.posts,
            [
                (
                    "/api/v1/tasks",
                    {"content": "Workflow title", "description": "Workflow draft"},
                )
            ],
        )
        self.assertEqual(json.loads(receipt.text)["id"], "6XGgmFVcrG5RRjVrC")
        self.assertEqual(json.loads(confirmed.text)["content"], "Workflow title")
        self.assertNotIn(TOKEN, confirmed.text)

    def test_todoist_uncertain_create_is_reported_once_and_never_resent(self):
        adapter = self.install(packaged_recipe("todoist"), "todoist")
        api, cancelled = self.api, self.cancelled
        self.read(adapter, "read_task", "6XGgmFVcrG5RRjVr")
        request, definition, review = self.reviewed_create(
            adapter, "create_task", "account", draft_artifact("Draft", "Body")
        )
        api.fail("POST", "/api/v1/tasks", 429)
        outcome = definition.execute(replace(request, review=review), cancelled)
        self.assertEqual(outcome.state, "uncertain")
        self.assertIn("do not resend automatically", outcome.text)
        self.assertEqual(len(api.posts), 1)
        # Clearing the failure changes nothing: Steed does not retry on its own.
        api.failure = None
        self.read(adapter, "read_task", "6XGgmFVcrG5RRjVr")
        self.assertEqual(len(api.posts), 1)

    def github_recipe(self):
        template = (PACKAGED / "templates" / "github-owner-template.json").read_bytes()
        return parse_recipe(
            template.replace(
                b"REPLACE-WITH-YOUR-GITHUB-OWNER", b"fixture-owner"
            ).replace(b"REPLACE-WITH-YOUR-GITHUB-REPOSITORY", b"fixture-repo")
        )

    def test_github_workflow_confirms_the_created_issue_by_a_manual_read(self):
        adapter = self.install(self.github_recipe(), "github")
        receipt, confirmed = self.workflow(
            adapter,
            "read_repository",
            "account",
            "create_issue",
            "account",
            "read_issue",
            "/repos/fixture-owner/fixture-repo/issues/1",
            {
                "number": 1,
                "title": "Workflow issue",
                "state": "open",
                "state_reason": None,
                "body": "Workflow draft body",
                "html_url": "https://github.com/fixture-owner/fixture-repo/issues/1",
            },
            draft_artifact("Workflow draft body", "Workflow issue"),
        )
        self.assertEqual(
            self.api.posts,
            [
                (
                    "/repos/fixture-owner/fixture-repo/issues",
                    {"title": "Workflow issue", "body": "Workflow draft body"},
                )
            ],
        )
        self.assertEqual(json.loads(receipt.text)["number"], 1)
        self.assertEqual(json.loads(confirmed.text)["body"], "Workflow draft body")
        # The confirming read is a caller-driven read, not a reconciliation step.
        self.assertIsNone(self.definition(adapter, "create_issue").reconcile)

    def test_github_workflow_refuses_an_altered_draft_before_any_dispatch(self):
        adapter = self.install(self.github_recipe(), "github")
        api, cancelled = self.api, self.cancelled
        self.read(adapter, "read_repository", "account")
        request, definition, review = self.reviewed_create(
            adapter, "create_issue", "account", draft_artifact("Body", "Original")
        )
        for altered in ('{"title": "Rewritten", "body": "Body"}', "{}"):
            with self.subTest(altered=altered):
                outcome = definition.execute(
                    replace(request, review=replace(review, before=altered)), cancelled
                )
                self.assertEqual(outcome.state, "not_applied")
                self.assertEqual(api.posts, [])

    def test_gitlab_workflow_ends_at_the_receipt_and_says_how_to_confirm_it(self):
        """The generic GitLab profile stops at the receipt.

        It ships read_project and create_issue, so the iid in the receipt is the
        thing a person confirms in the GitLab UI. The project template adds
        read_issue, which the readiness matrix records as the confirming read.
        """

        adapter = self.install(packaged_recipe("gitlab"), "gitlab")
        api, cancelled = self.api, self.cancelled
        self.assertEqual(self.read(adapter, "read_project", "7").state, "succeeded")
        request, definition, review = self.reviewed_create(
            adapter,
            "create_issue",
            "7",
            draft_artifact("Workflow draft description", "Workflow issue"),
        )
        receipt = definition.execute(replace(request, review=review), cancelled)
        self.assertEqual(receipt.state, "succeeded")
        self.assertEqual(
            api.posts,
            [
                (
                    "/api/v4/projects/7/issues",
                    {
                        "title": "Workflow issue",
                        "description": "Workflow draft description",
                    },
                )
            ],
        )
        iid = json.loads(receipt.text)["iid"]
        self.assertEqual(iid, 1)
        # Nothing claims to confirm it, and this profile has no read that could.
        self.assertIsNone(definition.reconcile)
        self.assertNotIn("read_issue", [tool.tool for tool in adapter.tools()])
        # A repeated read must not create a second issue.
        self.read(adapter, "read_project", "7")
        self.assertEqual(len(api.posts), 1)

    def test_a_read_only_starter_produces_a_report_without_a_write(self):
        adapter = self.install(packaged_recipe("asana"), "asana")
        result = self.read(adapter, "read_project", "1331")
        self.assertEqual(result.state, "succeeded")
        report = {
            "project": json.loads(result.text),
            "writes_available": [
                tool.tool for tool in adapter.tools() if tool.requires_artifact
            ],
        }
        self.assertEqual(report["writes_available"], [])
        self.assertEqual(self.api.posts, [])
        self.assertNotIn(TOKEN, json.dumps(report))


class AcceptanceReadinessMatrixTests(unittest.TestCase):
    """C10: provider, task, attempt, phase and outcome, in one reviewable place."""

    def setUp(self):
        self.matrix = json.loads(
            (FIXTURES / "acceptance_matrix.json").read_text("utf-8")
        )
        self.rows = {row["provider"]: row for row in self.matrix["tasks"]}
        self.worksheet = json.loads(
            (FIXTURES / "acceptance_worksheet.json").read_text("utf-8")
        )
        self.cases = json.loads((FIXTURES / "executable_cases.json").read_text("utf-8"))

    # Three of the seven providers ship as templates a person fills in.
    RECIPE_FILES = {
        "github": "templates/github-owner-template.json",
        "gitlab": "templates/gitlab-project-template.json",
        "zotero": "templates/zotero-library-template.json",
        "microsoft365": "microsoft365-read.json",
    }
    # A packaged file whose name is not the provider name.
    ALIASED_FILES = {"microsoft365-read"}

    def recipe(self, name):
        relative = self.RECIPE_FILES.get(name, f"{name}.json")
        return json.loads((PACKAGED / relative).read_text("utf-8"))

    def test_the_matrix_covers_exactly_the_packaged_templates(self):
        self.assertEqual(
            sorted(self.rows),
            sorted(
                (
                    set(self.RECIPE_FILES)
                    | {path.stem for path in PACKAGED.glob("*.json")}
                )
                - self.ALIASED_FILES
            ),
        )
        self.assertEqual(
            sorted(self.rows),
            sorted(row["provider"] for row in self.worksheet["providers"]),
        )

    def test_every_row_states_readiness_attempts_phases_and_outcomes(self):
        vocabulary = self.matrix["vocabulary"]
        self.assertEqual(self.matrix["version"], 1)
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                self.assertEqual(
                    [task["task"] for task in row["tasks"]],
                    ["read_context", "write_draft", "confirm_result"],
                )
                for task in row["tasks"]:
                    self.assertIn(task["readiness"], vocabulary["readiness"])
                    self.assertIn(task["readiness"], vocabulary["readiness_meaning"])
                    self.assertIsInstance(task["phases"], list)
                    self.assertTrue(task["phases"])
                    self.assertTrue(task["evidence"].strip())
                    for outcome in task["outcomes"]:
                        self.assertIn(outcome, vocabulary["outcomes"])
                    if task["readiness"] == "not_applicable":
                        self.assertEqual(task["outcomes"], ["not_applicable"])
                        self.assertEqual(task["attempts"], 0)
                        self.assertTrue(
                            task["smallest_missing_behavior"].strip(),
                            "an unavailable task must name what would enable it",
                        )
                    else:
                        self.assertGreaterEqual(task["attempts"], 1)
                        self.assertNotIn("not_applicable", task["outcomes"])

    def test_a_write_task_is_claimed_only_where_a_write_tool_exists(self):
        for provider, row in self.rows.items():
            with self.subTest(provider=provider):
                recipe = self.recipe(provider)
                writes = [t for t in recipe["tools"] if t.get("effect") == "write"]
                task = next(t for t in row["tasks"] if t["task"] == "write_draft")
                self.assertEqual(task["readiness"] == "ready", bool(writes))
                if not writes:
                    continue
                self.assertEqual(task["phases"], ["write", "receipt"])
                self.assertEqual(task["attempts"], 1, "a write is never resent")
                self.assertIn("uncertain", task["outcomes"])
                self.assertIn("blocked", task["outcomes"])
                self.assertIn("create_", " ".join(t["name"] for t in writes))

    def test_a_read_task_never_claims_a_write_or_an_automatic_retry(self):
        for provider, row in self.rows.items():
            task = next(t for t in row["tasks"] if t["task"] == "read_context")
            with self.subTest(provider=provider):
                self.assertEqual(task["attempts"], 1)
                self.assertEqual(task["phases"][-1], "disconnect")
                self.assertNotIn("uncertain", task["outcomes"])
                self.assertIn(
                    "never retried",
                    " ".join(self.matrix["vocabulary"]["attempt_rules"]),
                )

    def test_confirmation_is_manual_exactly_where_no_read_covers_the_written_object(
        self,
    ):
        for provider, row in self.rows.items():
            recipe = self.recipe(provider)
            task = next(t for t in row["tasks"] if t["task"] == "confirm_result")
            with self.subTest(provider=provider):
                if task["readiness"] == "not_applicable":
                    continue
                self.assertEqual(task["phases"], ["receipt"])
                self.assertEqual(task["attempts"], 1)
                reads = {
                    t["name"] for t in recipe["tools"] if t.get("effect") != "write"
                }
                creates = {
                    t["name"] for t in recipe["tools"] if t.get("effect") == "write"
                }
                if not creates:
                    continue
                # A read that can confirm must exist, or the row says it is manual.
                confirming = [name for name in reads if name.startswith("read_")]
                self.assertEqual(
                    task["readiness"] == "manual",
                    not any("issue" in name or "task" in name for name in confirming),
                )
                if task["readiness"] == "manual":
                    self.assertIn("iid", task["evidence"])

    def test_deferred_providers_are_gated_or_absent_and_never_half_claimed(self):
        deferred = {row["provider"]: row for row in self.matrix["deferred"]}
        gated = {
            case["provider"].lower(): case["id"]
            for case in self.cases["cases"]
            if case["kind"] == "gated_post_read"
        }
        for provider, row in deferred.items():
            with self.subTest(provider=provider):
                self.assertIn("reason", row)
                if row["gated_case"] is None:
                    self.assertNotIn(provider, gated)
                else:
                    self.assertEqual(gated.get(provider), row["gated_case"])
                # A deferred provider must not also appear as a starter task row.
                self.assertNotIn(provider, self.rows)

    def test_the_vocabulary_is_closed_and_defines_every_term_it_uses(self):
        vocabulary = self.matrix["vocabulary"]
        for key, meanings in (
            ("readiness", "readiness_meaning"),
            ("outcomes", "outcome_meaning"),
        ):
            with self.subTest(key=key):
                self.assertEqual(sorted(vocabulary[key]), sorted(vocabulary[meanings]))
        used_readiness = {
            task["readiness"] for row in self.rows.values() for task in row["tasks"]
        }
        used_outcomes = {
            outcome
            for row in self.rows.values()
            for task in row["tasks"]
            for outcome in task["outcomes"]
        }
        self.assertTrue(used_readiness <= set(vocabulary["readiness"]))
        self.assertTrue(used_outcomes <= set(vocabulary["outcomes"]))
        # Every attempt rule is a plain sentence a reviewer can act on.
        for rule in vocabulary["attempt_rules"]:
            self.assertTrue(rule.endswith("."))


class NotionQueryProfileTests(ProfileCase):
    """Notion's read is a POST that the typed contract now expresses."""

    def setUp(self):
        self.recipe = packaged_recipe("notion")
        self.adapter = self.install(
            self.recipe, "notion", extra_headers={"Notion-Version"}
        )

    def test_identity_uses_the_documented_pointers_with_reviewed_alternatives(self):
        self.assertEqual(self.recipe.identity_path, "/v1/users/me")
        self.assertEqual(self.recipe.subject_pointer, "/id")
        self.assertEqual(self.recipe.label_pointer, "/name")
        # name is documented as optional rather than nullable, so a fallback exists.
        self.assertEqual(
            self.recipe.label_alternatives, ("/bot.owner.user.name", "/id")
        )
        self.assertEqual(self.adapter.account.subject, "notion-user-id")
        self.assertEqual(self.adapter.account.label, "Fixture Notion User")

    def test_the_required_version_header_is_sent_on_every_request(self):
        self.assertEqual(
            self.recipe.request_headers, (("Notion-Version", "2025-09-03"),)
        )
        self.read(self.adapter, "query_data_source", "ds-1")
        for _, _, headers, _ in self.api.calls:
            self.assertEqual(headers["Notion-Version"], "2025-09-03")

    def test_the_query_sends_only_the_reviewed_page_size(self):
        result = self.read(self.adapter, "query_data_source", "ds-1")
        self.assertEqual(result.state, "succeeded")
        queries = [body for path, body in self.api.posts if path.endswith("/query")]
        self.assertEqual(queries, [{"page_size": 25, "start_cursor": None}])
        # Only the results array is projected.
        self.assertIn("results", json.loads(result.text))

    def test_page_size_is_bounded_and_unknown_inputs_never_dispatch(self):
        schema = self.definition(self.adapter, "query_data_source").input_schema
        self.assertEqual([item["name"] for item in schema], ["page_size"])
        self.assertEqual(schema[0]["maximum"], 100)
        before = len(self.api.posts)
        for inputs in ({"page_size": 0}, {"page_size": 101}, {"depth": 1}):
            with self.subTest(inputs=inputs):
                # An unreviewed or out-of-range value fails closed before dispatch.
                with self.assertRaises(RecipeError):
                    self.read(self.adapter, "query_data_source", "ds-1", inputs)
        self.assertEqual(
            len(self.api.posts), before, "a refused input never dispatches"
        )

    def test_paging_follows_the_returned_cursor_and_stops_on_has_more_false(self):
        pages = fixture_data("notion")["paging_documents"]

        class Paging(DocumentedApi):
            """Serves the two documented pages in the order Notion returns them."""

            def request(self, method, url, *, headers=None, body=None, cancelled=None):
                if method == "POST" and urlsplit(url).path.endswith("/query"):
                    self.calls.append((method, url, dict(headers), body))
                    self.posts.append((urlsplit(url).path, json.loads(body or "{}")))
                    cursor = (json.loads(body or "{}") or {}).get("start_cursor")
                    return copy.deepcopy(pages["second"] if cursor else pages["first"])
                return super().request(
                    method, url, headers=headers, body=body, cancelled=cancelled
                )

        api = Paging("notion", extra_headers={"Notion-Version"})
        adapter = self.install(
            self.recipe, "notion", api=api, extra_headers={"Notion-Version"}
        )
        result = self.read(adapter, "query_data_source", "ds-1")
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(
            [body["start_cursor"] for _, body in api.posts],
            [None, "CURSOR-2"],
            "the returned cursor is the only paging input",
        )
        document = json.loads(result.text)
        self.assertEqual(
            [entry["id"] for entry in document["results"]], ["page-1", "page-2"]
        )
        self.assertFalse(document["_pagination"]["more_available"])
        self.assertEqual(document["_pagination"]["pages"], 2)
        self.assertNotIn(TOKEN, result.text)

    def test_a_data_source_the_integration_cannot_read_is_reported_not_invented(self):
        # Notion answers 404 when the data source is not shared with the
        # integration, so the failure is surfaced instead of an empty result.
        self.api.fail("POST", "/v1/data_sources/ds-1/query", 404)
        with self.assertRaises(ApiError):
            self.read(self.adapter, "query_data_source", "ds-1")


class LinearGraphqlProfileTests(ProfileCase):
    """Linear reads are fixed reviewed GraphQL documents, never agent-authored."""

    def setUp(self):
        self.recipe = packaged_recipe("linear")
        self.adapter = self.install(self.recipe, "linear")

    def test_connecting_already_performs_the_documented_viewer_query(self):
        self.assertEqual(self.recipe.identity_method, "POST")
        self.assertEqual(self.recipe.identity_path, "/graphql")
        identities = [body for path, body in self.api.posts if path == "/graphql"]
        self.assertTrue(identities)
        for body in identities:
            self.assertIn("query Me", body["query"])
        self.assertEqual(self.adapter.account.subject, "fixture-user-id")
        self.assertEqual(self.adapter.account.label, "Fixture Linear User")

    def test_a_read_sends_the_fixed_document_and_selects_documented_fields(self):
        result = self.read(self.adapter, "read_viewer", "account")
        self.assertEqual(result.state, "succeeded")
        body = self.api.posts[-1][1]
        self.assertEqual(
            body["query"],
            "query Viewer {\n  viewer {\n    id\n    name\n    email\n  }\n}",
        )
        self.assertEqual(json.loads(result.text)["viewer"]["id"], "fixture-user-id")

    def test_a_team_read_binds_only_the_exact_destination(self):
        result = self.read(self.adapter, "read_team", "fixture-team-id")
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(self.api.posts[-1][1]["variables"], {"id": "fixture-team-id"})
        self.assertEqual(json.loads(result.text)["team"]["key"], "FIX")

    def test_the_agent_cannot_supply_a_query_or_variables(self):
        before = len(self.api.posts)
        for inputs in ({"query": "query { me { id } }"}, {"operationName": "X"}):
            with self.subTest(inputs=inputs):
                # The document is fixed in the recipe, so an agent query is refused.
                with self.assertRaises(RecipeError):
                    self.read(self.adapter, "read_viewer", "account", inputs)
        self.assertEqual(len(self.api.posts), before)

    def test_an_http_200_errors_array_is_reported_rather_than_returned(self):
        class Failing(DocumentedApi):
            """HTTP 200 with an errors array, which is Linear's failure shape."""

            def request(self, method, url, *, headers=None, body=None, cancelled=None):
                if method == "POST" and url.endswith("/graphql"):
                    self.calls.append((method, url, dict(headers), body))
                    payload = json.loads(body or "{}")
                    self.posts.append((urlsplit(url).path, payload))
                    if "query Me" in payload.get("query", ""):
                        # Connecting still works; only the read document fails.
                        return super().request(
                            method, url, headers=headers, body=body, cancelled=cancelled
                        )
                    return {
                        "data": {"viewer": None},
                        "errors": [
                            {
                                "message": "Authentication failed",
                                "extensions": {"code": "AUTHENTICATION_ERROR"},
                            }
                        ],
                    }
                return super().request(
                    method, url, headers=headers, body=body, cancelled=cancelled
                )

        adapter = self.install(self.recipe, "linear", api=Failing("linear"))
        # The read fails closed: partial data never reaches the caller.
        with self.assertRaises(RecipeError):
            self.read(adapter, "read_viewer", "account")


class DropboxPostProfileTests(ProfileCase):
    """Dropbox's identity and listing are POST reads with a continuation route."""

    def setUp(self):
        self.recipe = packaged_recipe("dropbox")
        self.adapter = self.install(self.recipe, "dropbox")

    def test_identity_is_a_void_argument_post_and_never_uses_email(self):
        self.assertEqual(self.recipe.identity_method, "POST")
        self.assertEqual(self.recipe.identity_path, "/2/users/get_current_account")
        self.assertIn(("/2/users/get_current_account", {}), self.api.posts)
        self.assertEqual(self.recipe.subject_pointer, "/account_id")
        self.assertEqual(self.recipe.label_pointer, "/name/display_name")
        self.assertEqual(self.adapter.account.subject, "dbid-fixture-account")
        self.assertEqual(self.adapter.account.label, "Fixture Dropbox User")

    def test_a_folder_listing_sends_the_reviewed_inputs_verbatim(self):
        result = self.read(
            self.adapter,
            "list_folder",
            "account",
            {"path": "/Reports", "recursive": True, "limit": 10},
        )
        self.assertEqual(result.state, "succeeded")
        listings = [
            (path, body)
            for path, body in self.api.posts
            if path == "/2/files/list_folder"
        ]
        self.assertEqual(len(listings), 1)
        self.assertEqual(
            listings[0][1],
            {
                "path": "/Reports",
                "recursive": True,
                "include_deleted": False,
                "limit": 10,
                "cursor": None,
            },
        )

    def test_the_continuation_route_carries_only_the_returned_cursor(self):
        result = self.read(self.adapter, "list_folder", "account", {"path": "/Reports"})
        self.assertEqual(result.state, "succeeded")
        listing = [path for path, _ in self.api.posts if path.startswith("/2/files")]
        self.assertEqual(
            listing, ["/2/files/list_folder", "/2/files/list_folder/continue"]
        )
        # The continuation body is the returned cursor and nothing else.
        self.assertEqual(self.api.posts[-1][1], {"cursor": "FIXTURE-CURSOR-2"})
        self.assertEqual(len(json.loads(result.text)["entries"]), 2)

    def test_listing_inputs_are_bounded_before_any_dispatch(self):
        before = len(self.api.posts)
        for inputs in (
            {"path": "/" + "a" * 512},
            {"path": "/Reports", "limit": 0},
            {"path": "/Reports", "limit": 2001},
            {"path": "/Reports", "unknown": True},
            {"path": "/Reports", "recursive": "yes"},
        ):
            with self.subTest(inputs=inputs):
                with self.assertRaises(RecipeError):
                    self.read(self.adapter, "list_folder", "account", inputs)
        self.assertEqual(len(self.api.posts), before)

    def test_an_empty_folder_path_is_the_documented_root(self):
        # Dropbox documents "" as the root, so it is accepted while an over-long
        # path is not.
        result = self.read(self.adapter, "list_folder", "account", {"path": ""})
        self.assertEqual(result.state, "succeeded")

    def test_a_path_destination_is_refused_so_no_single_item_read_ships(self):
        # The engine refuses a path-like destination, and Dropbox documents metadata
        # by path only, so the honest subset lists a folder rather than reading a file.
        self.assertEqual([tool.tool for tool in self.adapter.tools()], ["list_folder"])

    def test_an_empty_folder_returns_no_entries_and_stops(self):
        data = fixture_data("dropbox")
        data["post_routes"]["/2/files/list_folder"] = data["empty_folder"]
        self.adapter = self.install(self.recipe, "dropbox", data=data)
        result = self.read(self.adapter, "list_folder", "account", {"path": "/Empty"})
        self.assertEqual(result.state, "succeeded")
        self.assertEqual(json.loads(result.text)["entries"], [])
        listing = [path for path, _ in self.api.posts if path.startswith("/2/files")]
        # has_more false ends the listing; no continuation route is called.
        self.assertEqual(listing, ["/2/files/list_folder"])
