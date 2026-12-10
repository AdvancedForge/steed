"""User-only review of actual recipe domains, API paths and returned fields."""

import json
import sqlite3

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog


class RecipeReviewDialog(HtmlSettingsDialog):
    def __init__(self, manager, recipe, parent=None, *, service=None, proposal=None):
        super().__init__(parent)
        self.manager, self.recipe, self.service, self.proposal = (
            manager,
            recipe,
            service,
            proposal,
        )
        self.request_key = (
            proposal.request_key if proposal else "recipe-import:" + recipe.sha256
        )
        self.task_id = proposal.task_id if proposal else None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Add this service connection?")
        self.resize(640, 540)
        layout = QVBoxLayout(self)
        summary = QLabel(
            f"Service: {recipe.name}\nDomain: {recipe.origin}\n"
            "Installs these exact API requests. Connecting an account and allowing task access are separate steps. "
            "Credentials stay in Steed's desktop keyring. "
            "Check each request's actual API behavior. Creates and sends require a separate payload preview and approval every time. "
            "Typed requests are treated as reads. Verify the service's actual endpoint behavior before installing."
        )
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        review = QPlainTextEdit()
        review.setReadOnly(True)
        review.setPlainText(
            (
                f"OAuth sign-in: {recipe.authentication.authorization_endpoint}\n"
                f"Token exchange/refresh: {recipe.authentication.token_endpoint}\n"
                f"Requested OAuth scopes: {', '.join(recipe.authentication.scopes)}\n"
                "Native PKCE; user-supplied app client stays in keyring.\n\n"
                if recipe.authentication.kind == "oauth_pkce"
                else "Authentication: this service's bearer token\n\n"
            )
            + (
                "Non-secret request headers (every API request; never OAuth token exchange):\n"
                + "\n".join(
                    f"{name}: {value}" for name, value in recipe.request_headers
                )
                + "\n\n"
                if recipe.request_headers
                else ""
            )
            + f"Account identity: {recipe.identity_method} {recipe.identity_path}\n"
            + (
                "Identity body (fixed, literal):\n"
                + json.dumps(
                    recipe.identity_request.source(), ensure_ascii=False, indent=2
                )
                + "\n"
                if recipe.identity_request is not None
                else ""
            )
            + f"Account ID: {recipe.subject_pointer}\nAccount label: {recipe.label_pointer}\n\n"
            + (
                f"Identity success rule: {json.dumps(vars(recipe.identity_success))}\n"
                if recipe.identity_success
                else ""
            )
            + (
                "Label alternatives in order: "
                + ", ".join(recipe.label_alternatives)
                + "\nOnly missing, null or empty labels fall back; account ID stays exact.\n\n"
                if recipe.label_alternatives
                else ""
            )
            + "\n\n".join(
                f"{t.effect.upper()}: {t.description}\n{t.method} {t.path}\nReturns: "
                + ", ".join(f"{label} ({path})" for label, path in t.response)
                + (
                    "\nDestination: exact resource ID"
                    if t.destination_type == "resource_id"
                    else "\nDestination: one exact email recipient"
                    if t.destination_type == "email"
                    else "\nDestination: account (fixed collection)"
                )
                + (
                    "\nPayload bindings: "
                    + (
                        "\n"
                        + json.dumps(
                            t.request_template.source(), ensure_ascii=False, indent=2
                        )
                        if t.request_template
                        else ", ".join(f"{k} ← {v}" for k, v in t.request)
                    )
                    + "\nPayload approval required for every action; no automatic retry.\nOperation header: "
                    + (t.idempotency_header or "none")
                    + (
                        f"\nReconcile: GET {t.reconciliation.path}; exact operation ID {t.reconciliation.operation_id}; status {t.reconciliation.status} = {t.reconciliation.success}"
                        if t.reconciliation
                        else "\nReconciliation: not configured"
                    )
                    if t.effect != "read"
                    else ""
                )
                + (
                    "\nTyped read inputs (agents supply values only):\n"
                    + "\n".join(
                        f"- {i.name}: {i.kind}"
                        + (
                            f", max {i.maximum_length} characters"
                            if i.kind == "string"
                            else f", {i.minimum}..{i.maximum}"
                            if i.kind == "integer"
                            else ""
                        )
                        + (
                            f", default {json.dumps(i.default)}"
                            if i.has_default
                            else ""
                        )
                        + (" (required)" if not i.has_default else "")
                        for i in t.inputs
                    )
                    + "\nRead-only POST body built from those inputs; no payload approval, "
                    "no operation header and no retry."
                    if t.inputs
                    else ""
                )
                + (
                    "\nFixed GraphQL read (no agent query text):\n"
                    + f"operation {t.query.operation}\n"
                    + t.query.document
                    + "\nvariables: "
                    + json.dumps(t.query.variables.source(), ensure_ascii=False)
                    + f"\ndata: {t.query.data_pointer}; errors reported from {t.query.errors_pointer}"
                    if t.query
                    else ""
                )
                + (
                    "\nApplication errors reported from "
                    f"{t.errors.pointer} (code {t.errors.code}, message {t.errors.message})"
                    if t.errors
                    else ""
                )
                + (
                    f"\nSuccess rule: {json.dumps(vars(t.success))}"
                    if t.success
                    else ""
                )
                + (
                    f"\nPagination: up to {t.pagination.max_pages} pages; {t.pagination.location} parameter {t.pagination.parameter}; next cursor {t.pagination.cursor}; selected fields must be arrays"
                    if t.pagination
                    else ""
                )
                + (
                    f"\nStop signal: {t.pagination.has_more} (exact boolean)"
                    if t.pagination and t.pagination.has_more
                    else ""
                )
                + (
                    f"\nContinuation: POST {t.pagination.continuation.path}\n"
                    + json.dumps(
                        t.pagination.continuation.request.source(),
                        ensure_ascii=False,
                        indent=2,
                    )
                    if t.pagination and t.pagination.continuation
                    else ""
                )
                + (
                    "\nSequential plan (separate review and receipt per POST):\n"
                    + "\n\n".join(
                        f"{i + 1}. {step.name}: {step.description}\nPOST {step.path}\n"
                        + json.dumps(
                            step.request_template.source(), ensure_ascii=False, indent=2
                        )
                        + "\nReturns: "
                        + ", ".join(f"{k} ({p})" for k, p in step.response)
                        + "\nOperation header: "
                        + (step.idempotency_header or "none")
                        for i, step in enumerate(t.steps)
                    )
                    + "\nStops on failure, denial, revocation or uncertainty. No automatic restart/resume; completed steps are not rolled back."
                    if t.steps
                    else ""
                )
                for t in recipe.tools
            )
            + "\n\nRecipe SHA-256: "
            + recipe.sha256
        )
        layout.addWidget(review)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        row = QHBoxLayout()
        self.deny_button = QPushButton("Deny")
        self.deny_button.setDefault(True)
        self.allow_button = QPushButton("Add connection recipe")
        self.allow_button.setAutoDefault(False)
        self.deny_button.clicked.connect(lambda: self.decide(False))
        self.allow_button.clicked.connect(lambda: self.decide(True))
        row.addWidget(self.deny_button)
        row.addWidget(self.allow_button)
        layout.addLayout(row)

    def decide(self, approve):
        try:
            if self.proposal is not None:
                self.service.resolve_recipe(
                    self.proposal.task_id, self.proposal.request_id, approve=approve
                )
            elif approve:
                self.manager.install_recipe(self.recipe)
        except (OSError, RuntimeError, ValueError, KeyError, sqlite3.Error):
            self.error.setText(
                "The recipe could not be installed. Check the source, task permissions and app setup, or deny it."
            )
            return
        self.accept()
