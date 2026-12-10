"""steed:activity: what your agents did, a day or a week at a time, what
each assistant used, and both spending limits (also in Settings → Agents):
ask before a chat passes an amount, and an alert when a day's cost does."""

import sqlite3
from datetime import date, datetime, timedelta

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.agents.providers.agent_activity import (
    COST_MOST,
    OTHER_AMOUNT,
    agents_line,
    background,
    billed_line,
    permissions_line,
    set_spending,
    spending,
    summarize,
    task_line,
    totals_line,
)
from browser.surfaces.html_dialog import HtmlSettingsDialog


def day_name(day: date, today: date):
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    return day.strftime("%A %-d %B %Y")


def local_time(stamp, *, with_day=False):
    try:
        moment = datetime.fromisoformat(stamp).astimezone()
    except ValueError:
        return ""
    return moment.strftime("%a %H:%M" if with_day else "%H:%M")


class ActivityDialog(HtmlSettingsDialog):
    def __init__(self, service, parent=None, *, today=None, config=None, registry=None):
        super().__init__(parent)
        self.service = service
        self.config = config
        # Automations and watches run by themselves: listed beside the agents.
        self.automations = getattr(registry, "automations", None)
        self.watches = getattr(registry, "watches", None)
        self.today = today or date.today()
        self.day = self.today
        self.week = False
        self.setWindowTitle("Agent activity")
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "What your agents did each day: sites, pages read, actions, "
                "permissions, and the tokens and cost their apps reported."
            )
        )
        days = QHBoxLayout()
        self.earlier = QPushButton("Previous day")
        self.earlier.clicked.connect(lambda: self.show_day(-1))
        self.heading = QLabel()
        self.heading.setAccessibleName("Day shown")
        self.later = QPushButton("Next day")
        self.later.clicked.connect(lambda: self.show_day(1))
        days.addWidget(self.earlier)
        days.addWidget(self.heading, 1, Qt.AlignmentFlag.AlignCenter)
        days.addWidget(self.later)
        self.span = QPushButton("Show the week")
        self.span.clicked.connect(lambda: self._span_changed(0 if self.week else 1))
        days.addWidget(self.span)
        layout.addLayout(days)
        self.totals = QLabel()
        self.totals.setWordWrap(True)
        layout.addWidget(self.totals)
        self.agents = QLabel()
        self.agents.setWordWrap(True)
        layout.addWidget(self.agents)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Conversation or task", "When", "What it did", "Permissions", "Usage"]
        )
        self.table.setProperty(
            "empty",
            "No agent activity on this day. Conversations and tasks appear here "
            "once an agent works in Steed.",
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        self.note = QLabel(
            "Tokens and cost are what each assistant's app reported; some apps "
            "report tokens only, and none are estimated."
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        # Spending: the same two amounts as Settings → Agents → Spending.
        limits = QGroupBox("Spending")
        rows = QVBoxLayout(limits)
        about = QLabel(
            "Amounts are what each assistant's app reports at API prices; on a "
            "plan they come out of its limits. Steed charges nothing."
        )
        about.setWordWrap(True)
        about.setProperty("role", "note")
        rows.addWidget(about)
        self.limits = {}
        for kind, text in (
            ("chat", "Ask me before a chat passes"),
            ("day", "Tell me when a day's reported cost passes"),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(text))
            choice = QComboBox()
            choice.setAccessibleName(text)
            choice.currentIndexChanged.connect(
                lambda _, kind=kind: self._limit_chosen(kind)
            )
            row.addWidget(choice)
            row.addStretch()
            rows.addLayout(row)
            self.limits[kind] = choice
        self.alert = self.limits["day"]
        self._show_limits()
        layout.addWidget(limits)
        # Kept up to date while open: what agents, automations and watches do.
        self._sources = [service.changed]
        if self.automations is not None:
            self._sources.append(self.automations.changed)
            self._sources.append(self.automations.finished)
        if self.watches is not None:
            self._sources.append(self.watches.looked)
        for signal in self._sources:
            signal.connect(self.refresh)
        self.finished.connect(lambda _: self._disconnect())
        self.refresh()

    def _disconnect(self):
        for signal in self._sources:
            try:
                signal.disconnect(self.refresh)
            except TypeError:
                pass

    def _show_limits(self):
        """Both amounts as they are now (Settings or the sidebar may have
        changed them), with their choices."""
        state = spending(self.config)
        for kind, choice in self.limits.items():
            choice.blockSignals(True)
            choice.clear()
            for value, label in state[kind + "_choices"]:
                choice.addItem(label, value)
            choice.setCurrentIndex(max(0, choice.findData(state[kind])))
            choice.blockSignals(False)

    def _limit_chosen(self, kind):
        value = self.limits[kind].currentData()
        if value == OTHER_AMOUNT:
            from browser.surfaces.prompts import InputDialog

            typed, ok = InputDialog.getText(
                self,
                "Your own amount",
                f"An amount in US dollars, as agents report it (up to ${COST_MOST:g}):",
            )
            value = typed if ok else ""
        if self.config is not None and value:
            set_spending(self.config, kind, value)
        self._show_limits()

    def _span_changed(self, index):
        self.week = index == 1
        self.span.setText("Show one day" if self.week else "Show the week")
        self.earlier.setText("Previous week" if self.week else "Previous day")
        self.later.setText("Next week" if self.week else "Next day")
        self.refresh()

    def show_day(self, steps):
        days = steps * (7 if self.week else 1)
        self.day = min(self.today, self.day + timedelta(days=days))
        self.refresh()

    def refresh(self):
        name = day_name(self.day, self.today)
        self.heading.setText(
            (
                "The week to "
                + (name.lower() if self.day >= self.today - timedelta(1) else name)
            )
            if self.week
            else name
        )
        self.later.setVisible(self.day < self.today)
        try:
            days = summarize(self.service.store, self.day, days=7 if self.week else 1)
        except (sqlite3.Error, RuntimeError):
            days = []
        self.totals.setText(totals_line(days))
        self.totals.setVisible(bool(days))
        self.agents.setText(agents_line(days))
        self.agents.setVisible(bool(self.agents.text()))
        self.note.setVisible(any(d.turns for d in days))
        try:
            others = background(
                self.automations, self.watches, self.day, days=7 if self.week else 1
            )
        except (OSError, ValueError, KeyError, TypeError):
            others = []
        self.table.setRowCount(0)
        for other in others:
            row = self.table.rowCount()
            self.table.insertRow(row)
            when = local_time(other["first"], with_day=self.week)
            last = local_time(other["last"], with_day=self.week)
            if last != when:
                when += "–" + last
            for column, text in enumerate(
                (other["title"], when, other["line"], "", other.get("usage", ""))
            ):
                item = QTableWidgetItem(text)
                if column == 2 and other.get("full"):
                    item.setToolTip(other["full"])  # The whole of a cut line.
                self.table.setItem(row, column, item)
        for day in days:
            row = self.table.rowCount()
            self.table.insertRow(row)
            # "Claude Code conversation", not "… (Claude Code)" again.
            title = day.objective[:120] + (
                f" ({day.agent})"
                if day.agent and day.agent not in day.objective[:120]
                else ""
            )
            when = local_time(day.first, with_day=self.week)
            last = local_time(day.last, with_day=self.week)
            if last != when:
                when += "–" + last
            for column, text in enumerate(
                (title, when, task_line(day), permissions_line(day), billed_line(day))
            ):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, day.task_id)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
