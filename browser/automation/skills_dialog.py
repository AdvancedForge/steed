"""Agents → Skills → Manage Skills…: your skills, and writing new ones."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog

BUILDER = (
    "Write the instruction for a reusable browser skill from this description. "
    "The skill is sent to an assistant together with the page the person is "
    "on. Reply with the instruction only, two or three sentences, addressed to "
    "the assistant.\n\nDescription: {description}"
)


class SkillEditor(HtmlSettingsDialog):
    def __init__(self, window, skill=None, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.skills = window.profile_manager.registry.skills
        self.skill = skill
        self.asking = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Edit skill" if skill else "New skill")
        skill = skill or {}
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel("Name (type / and this name in the agent chat to run it)")
        )
        self.name = QLineEdit(skill.get("name", ""))
        self.name.setPlaceholderText("Summarize this page")
        layout.addWidget(self.name)
        # Its two ways, one at a time: write what to ask, or describe it and
        # let your assistant write it (a box, then an "Or describe it…" line,
        # had no order: design review).
        self.ways = QTabWidget()
        written = QWidget()
        write_layout = QVBoxLayout(written)
        write_layout.addWidget(QLabel("What to ask your assistant"))
        self.ask = QPlainTextEdit(skill.get("ask", ""))
        self.ask.setPlaceholderText(
            "Summarize this page in five short bullets, then say what I should do."
        )
        write_layout.addWidget(self.ask)
        self.ways.addTab(written, "Write it")
        described = QWidget()
        describe_layout = QVBoxLayout(described)
        describe_layout.addWidget(
            QLabel("What it should do (your assistant writes what to ask)")
        )
        self.describe = QLineEdit()
        self.describe.setPlaceholderText("Turn recipes into a shopping list")
        # Enter writes it (Save would keep an empty skill).
        self.describe.returnPressed.connect(self.write_for_me)
        describe_layout.addWidget(self.describe)
        write = QPushButton("Write it for me")
        write.clicked.connect(self.write_for_me)
        describe_layout.addWidget(write)
        self.ways.addTab(described, "Describe it")
        layout.addWidget(self.ways)
        # What Write it for me is doing, under both ways.
        self.write_status = QLabel("")
        self.write_status.setWordWrap(True)
        self.write_status.setProperty("role", "note")
        layout.addWidget(self.write_status)
        layout.addWidget(QLabel("It looks at"))
        self.context = QComboBox()
        self.context.addItem("The page you are on", "page")
        self.context.addItem("Nothing but what you ask", "none")
        self.context.setCurrentIndex(0 if skill.get("context", "page") == "page" else 1)
        layout.addWidget(self.context)
        from browser.automation.routine_steps import describe_step

        self.steps = list(skill.get("steps") or [])
        self.keep_steps = QCheckBox(
            "Keep its saved steps (Steed does them first, with no model):\n"
            + "\n".join(f"{n}. {describe_step(s)}" for n, s in enumerate(self.steps, 1))
        )
        self.keep_steps.setChecked(True)
        if self.steps:
            layout.addWidget(self.keep_steps)
        self.routines = QComboBox()
        self.routines.addItem("Take saved steps from a routine…", None)
        for routine in window.profile_manager.registry.routines.list():
            if routine.get("steps"):
                self.routines.addItem(routine["name"], routine["steps"])
        self.routines.currentIndexChanged.connect(self._take_steps)
        if self.routines.count() > 1:
            layout.addWidget(self.routines)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        save = QPushButton("Save")
        save.setProperty("primary", True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(save)
        row.addWidget(cancel)
        layout.addLayout(row)
        self.finished.connect(lambda _: self.asking and self.asking.stop())

    def _take_steps(self, *_):
        steps = self.routines.currentData()
        if steps:
            self.steps = list(steps)
            self.keep_steps.setChecked(True)
            self.status.setText(f"Takes the routine's {len(steps)} saved steps.")

    def write_for_me(self):
        from browser.agents.providers.assistant_choice import ensure

        description = self.describe.text().strip()
        if not description:
            self.write_status.setText("Describe what the skill should do first.")
            return
        ensure(self.browser, lambda command: self._write(description, command))

    def _write(self, description, command):
        from PyQt6 import sip

        from browser.agents.providers.agent_once import AgentOnce, agent_name

        if sip.isdeleted(self):
            return
        if command is None:
            self.write_status.setText(
                "Add an assistant first (Agents → Add an assistant…)."
            )
            return
        self.write_status.setText(f"Writing with {agent_name(command)}…")
        self.asking = AgentOnce(command, BUILDER.format(description=description), self)
        self.asking.answered.connect(self._written)
        self.asking.failed.connect(self.write_status.setText)

    def _written(self, text):
        self.ask.setPlainText(text.strip())
        self.ways.setCurrentIndex(0)  # What it wrote, to check.
        if not self.name.text().strip():
            self.name.setText(self.describe.text().strip()[:60].capitalize())
        self.write_status.setText("Check it, change it if you like, then Save.")

    def values(self):
        return {
            "name": self.name.text(),
            "ask": self.ask.toPlainText(),
            "context": self.context.currentData(),
            "steps": self.steps if self.keep_steps.isChecked() else [],
        }

    def save(self):
        try:
            if self.skill:
                self.skills.update(self.skill["id"], self.values())
            else:
                self.skills.add(self.values())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.accept()


class SkillsDialog(HtmlSettingsDialog):
    def __init__(self, window, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.skills = window.profile_manager.registry.skills
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Skills")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Things you ask your assistant often, run in one go. Type / in the "
            "agent chat to use one."
        )
        intro.setWordWrap(True)
        intro.setProperty("role", "note")
        layout.addWidget(intro)
        self.list = QListWidget()
        self.list.setProperty("empty_title", "No skills yet")
        self.list.setProperty(
            "empty", "Something you ask your assistant often, run in one go."
        )
        self.list.setProperty("empty_icon", "skills")
        self.list.itemDoubleClicked.connect(lambda _: self.edit())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.selection_buttons = []
        for text, callback in (
            ("New skill…", self.new),
            ("Edit…", self.edit),
            ("Run", self.run),
            ("Remove", self.remove),
        ):
            button = QPushButton(text)
            if text == "New skill…":
                button.setProperty("primary", True)
            else:
                self.selection_buttons.append(button)
            if text == "Remove":
                row.addStretch()
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        self.list.currentItemChanged.connect(lambda *_: self._selection_changed())
        self.skills.changed.connect(self.refresh)
        self.finished.connect(lambda _: self.skills.changed.disconnect(self.refresh))
        self.refresh()

    def refresh(self):
        self.list.clear()
        for skill in self.skills.list():
            item = QListWidgetItem(
                skill["name"] + (" · with saved steps" if skill.get("steps") else "")
            )
            item.setData(Qt.ItemDataRole.UserRole, skill["id"])
            item.setToolTip(skill["ask"])
            self.list.addItem(item)
        self._selection_changed()

    def _selection_changed(self):
        for button in self.selection_buttons:
            button.setEnabled(self.list.currentItem() is not None)

    def selected(self):
        item = self.list.currentItem()
        return self.skills.get(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def new(self):
        editor = SkillEditor(self.browser)
        # Answered before the window goes on: it dims the window behind it
        # (it floated loose over a page you could still use: design review).
        editor.setWindowModality(Qt.WindowModality.WindowModal)
        self.browser._present_dialog(editor, modal=False)
        return editor

    def edit(self):
        skill = self.selected()
        if skill is not None:
            editor = SkillEditor(self.browser, skill)
            editor.setWindowModality(Qt.WindowModality.WindowModal)
            self.browser._present_dialog(editor, modal=False)
            return editor
        return None

    def run(self):
        skill = self.selected()
        if skill is not None:
            self.browser.run_skill(skill["id"])
            self.accept()

    def remove(self):
        skill = self.selected()
        if skill is not None:
            self.skills.remove(skill["id"])
