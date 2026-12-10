"""Choose a shipped service; source, account and payload reviews remain separate."""

import re

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtWidgets import QComboBox, QLabel, QPushButton, QVBoxLayout

from browser.agents.connectors.recipe_review import RecipeReviewDialog
from browser.surfaces.html_dialog import HtmlSettingsDialog


def plain_action(tool):
    """What a connector tool does, in a few words: its description up to the
    technical detail ("Read one Asana task by its GID, …" → "Read one Asana
    task"), marked when it changes something."""
    words = re.split(r" by | using |, which|[,.;(]", tool.description, maxsplit=1)[0]
    words = words.strip() or tool.name.replace("_", " ")
    words = words[:1].upper() + words[1:]
    return words if tool.effect == "read" else words + " (asks you first)"


class BundledRecipesDialog(HtmlSettingsDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Add a service")
        self.resize(620, 350)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Choose a packaged connector, review its requests, then connect your account and choose allowed actions."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.entries = manager.bundled_recipes.list()
        self.choice = QComboBox()
        for entry in self.entries:
            self.choice.addItem(
                f"{entry.recipe.name} ({entry.recipe.origin.removeprefix('https://')})"
            )
        layout.addWidget(self.choice)
        self.description = QLabel()
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.review_button = QPushButton("Review connection")
        self.review_button.clicked.connect(self.review)
        self.review_button.setEnabled(bool(self.entries))
        layout.addWidget(self.review_button)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.choice.currentIndexChanged.connect(self.describe)
        self.describe()

    def describe(self):
        if not self.entries:
            self.description.setText(
                "No packaged connectors are available in this installation. You can still use Google or import a connector recipe from App connections."
            )
            return
        recipe = self.entries[self.choice.currentIndex()].recipe
        host = QUrl(recipe.origin).host() or recipe.origin
        self.description.setText(
            f"{recipe.name}, at {host}. Agents could:\n"
            + "\n".join(f"• {plain_action(t)}" for t in recipe.tools)
            + "\n\nAdding it only sets it up: you still sign in, choose what each "
            "agent may use, and approve anything it creates or sends."
        )

    def review(self):
        try:
            recipe = self.manager.bundled_recipes.select(
                self.entries[self.choice.currentIndex()]
            )
        except (OSError, ValueError):
            self.status.setText(
                "This packaged connector is unavailable or changed. Close and reopen the service list."
            )
            return
        self.review_dialog = RecipeReviewDialog(self.manager, recipe, self)
        self.review_dialog.show()
