"""Nonmodal native-agent questions and approvals, separate from Steed grants."""

import json

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog


def plain_request(agent, permissions):
    """An agent's own web tools (Claude Code's search and fetch) in plain
    words: what it wants, and why Steed asks (it happens outside your
    browser, where Steed can't see or limit it). None for anything else."""
    tool = permissions.get("tool") if isinstance(permissions, dict) else None
    data = permissions.get("input") if isinstance(permissions, dict) else None
    data = data if isinstance(data, dict) else {}
    if tool == "WebSearch" and isinstance(data.get("query"), str):
        return (
            f"Let {agent} search the web for “{data['query'][:200]}”?",
            f"It uses {agent}'s own web search, outside your browser, so Steed "
            "asks first. Nothing from your tabs or sign-ins goes with it. "
            "Allow for this chat and it won't ask again for searches.",
        )
    if tool == "WebFetch" and isinstance(data.get("url"), str):
        return (
            f"Let {agent} read {data['url'][:300]}?",
            f"{agent} fetches the page itself, outside your browser, so Steed "
            "asks first. None of your sign-ins or cookies go with it.",
        )
    return None


QUESTIONS = ("tool/requestUserInput", "item/tool/requestUserInput")


def asked_title(agent, method):
    """What an agent's own approval asks, as its dialog's first line."""
    return {
        "item/commandExecution/requestApproval": f"Allow {agent} to run this command?",
        "item/fileChange/requestApproval": f"Allow {agent} to make these file changes?",
        "item/permissions/requestApproval": f"Allow {agent} this additional access?",
    }.get(method, f"{agent} needs your input.")


def request_words(payload):
    """An agent's own request in one plain line, for the notification that
    it waits (Settings → Agents → When an agent asks for approval), and
    whether it is a question rather than an approval: (question, words)."""
    agent = payload.get("agent") or "Codex"
    method = payload.get("method")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    if method in QUESTIONS:
        questions = params.get("questions") or []
        first = questions[0] if questions and isinstance(questions[0], dict) else {}
        return True, " ".join(str(first.get("question") or "").split())[:200] or (
            f"{agent} needs your input."
        )
    if method == "item/permissions/requestApproval":
        plain = plain_request(agent, params.get("permissions"))
        if plain is not None:
            return False, plain[0]
    if method in (
        "item/commandExecution/requestApproval",
        "item/fileChange/requestApproval",
        "item/permissions/requestApproval",
    ):
        return False, asked_title(agent, method)
    return False, f"{agent} asks for your approval."


class AgentRequestDialog(HtmlSettingsDialog):
    # Asked while you browse: it stays beside the page, which stays yours
    # (no backdrop, not modal: HtmlDialog.beside_page).
    beside_page = True

    def __init__(self, payload, respond, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        agent = payload.get("agent", "Codex")
        self.setWindowTitle(f"{agent} asks")
        self.resize(620, 430)
        self.respond = respond
        self.method, self.params = payload["method"], payload["params"]
        self.answered = False
        self.answers = {}
        layout = QVBoxLayout(self)
        title = QLabel(asked_title(agent, self.method))
        title.setWordWrap(True)
        layout.addWidget(title)
        plain = (
            plain_request(agent, self.params.get("permissions"))
            if self.method == "item/permissions/requestApproval"
            else None
        )
        if plain is not None:
            asked, why = plain
            title.setText(asked)
            title.setTextFormat(Qt.TextFormat.PlainText)
            if self.params.get("reason"):
                why = f"{agent} says: {self.params['reason'][:300]}\n\n{why}"
            reason = QLabel(why)
            reason.setTextFormat(Qt.TextFormat.PlainText)
            reason.setWordWrap(True)
            layout.addWidget(reason)
        if self.method in QUESTIONS:
            questions = self.params.get("questions", [])
            if not 1 <= len(questions) <= 3:
                raise ValueError("Unsupported agent question count")
            for question in questions:
                label = QLabel(question["question"])
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                layout.addWidget(label)
                options = question.get("options") or []
                if len(options) > 10:
                    raise ValueError("Unsupported agent option count")
                choices = QComboBox()
                choices.addItem("Choose an answer…", None)
                for option in options:
                    choices.addItem(option["label"], option["label"])
                    choices.setItemData(
                        choices.count() - 1,
                        option["description"],
                        Qt.ItemDataRole.ToolTipRole,
                    )
                choices.setVisible(bool(options))
                layout.addWidget(choices)
                answer = QLineEdit()
                answer.setMaxLength(8192)
                answer.setPlaceholderText("Your answer")
                if question.get("isSecret"):
                    answer.setEchoMode(QLineEdit.EchoMode.Password)
                layout.addWidget(answer)
                self.answers[question["id"]] = (choices, answer)
        elif plain is None:
            details = QPlainTextEdit()
            details.setReadOnly(True)
            if self.method == "item/commandExecution/requestApproval":
                preview = "Command:\n" + str(
                    self.params.get("command") or "Not provided"
                )
                preview += "\n\nFolder: " + str(
                    self.params.get("cwd") or f"{agent} workspace"
                )
            elif self.method == "item/fileChange/requestApproval":
                changes = payload.get("item", {}).get("changes", [])
                preview = (
                    "\n\n".join(
                        str(change.get("path", "")) + "\n" + str(change.get("diff", ""))
                        for change in changes
                    )
                    or f"{agent} has not supplied a file change preview."
                )
                if self.params.get("grantRoot"):
                    preview += "\n\nWrite access requested: " + self.params["grantRoot"]
            else:
                preview = json.dumps(
                    self.params["permissions"], ensure_ascii=False, indent=2
                )
            if self.params.get("reason"):
                preview += "\n\nReason: " + self.params["reason"]
            details.setPlainText(preview)
            layout.addWidget(details, 1)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        self.allow = QPushButton("Send answer" if self.answers else "Allow once")
        if self.answers:
            # The main button: Enter in an answer sends it (round 13: Enter
            # there did nothing). An approval keeps no default to press.
            self.allow.setProperty("primary", True)
            self.allow.setDefault(True)
        self.allow.clicked.connect(lambda: self.complete("accept"))
        buttons.addWidget(self.allow)
        self.session = QPushButton("Allow for this chat")
        decisions = self.params.get("availableDecisions")
        self.allow.setEnabled(
            decisions is None or "accept" in decisions or bool(self.answers)
        )
        self.session.setVisible(
            not self.answers
            and self.method not in QUESTIONS
            and (decisions is None or "acceptForSession" in decisions)
        )
        self.session.clicked.connect(lambda: self.complete("acceptForSession"))
        buttons.addWidget(self.session)
        self.all_commands = QPushButton("Allow all commands for this chat")
        self.all_commands.setVisible(
            not self.answers and "acceptAllCommands" in (decisions or ())
        )
        self.all_commands.clicked.connect(lambda: self.complete("acceptAllCommands"))
        buttons.addWidget(self.all_commands)
        deny = QPushButton("Cancel" if self.answers else "Deny")
        deny.clicked.connect(self.reject)
        buttons.addWidget(deny)
        layout.addLayout(buttons)

    def complete(self, decision):
        if self.answers:
            answers = {}
            for question_id, (choices, answer) in self.answers.items():
                text = answer.text().strip() or choices.currentData()
                if not text:
                    self.error.setText("Answer each question before sending.")
                    return
                answers[question_id] = {"answers": [text]}
            result = {"answers": answers}
        elif self.method == "item/permissions/requestApproval":
            result = {
                "permissions": self.params["permissions"]
                if decision != "decline"
                else {},
                "scope": "session" if decision == "acceptForSession" else "turn",
            }
        else:
            result = {"decision": decision}
        self.answered = True
        try:
            self.respond(result)
        except (ValueError, RuntimeError, OSError) as error:
            self.answered = False
            self.error.setText(str(error))
            return
        self.accept()

    def reject(self):
        if not self.answered:
            if self.answers:
                result = {"answers": {key: {"answers": []} for key in self.answers}}
                try:
                    self.respond(result)
                except (ValueError, RuntimeError, OSError):
                    pass
                self.answered = True
            else:
                self.complete("decline")
        super().reject()
