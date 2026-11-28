"""Letting an agent use your tabs: which ones, and whether it may press
buttons and send forms, in plain words with the details a click away.

Giving control is one approval, whether you start it (Give tab control…) or
the agent asks (browser.request_control).
"""

from urllib.parse import urlsplit

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from services.agent_errors import AgentRequestError
from services.live_tabs import LIVE_ACTIONS, SEND_ACTIONS
from services.task_policy import network_needs_permission
from ui.html_dialog import HtmlSettingsDialog

_ERRORS = (ValueError, RuntimeError, OSError, PermissionError, KeyError)
# Your last choice is chosen next time; until you have chosen, the safe one.
SEND_KEY = "agent_tab_buttons"
SEND_CHOICES = (
    ("ask", "Ask me to press buttons and send forms"),
    ("send", "Let it press buttons and send forms"),
)


def website_tabs(window):
    """The current profile's website tabs, as Give tab control shares them."""
    name = window.profile_manager.current_profile_name
    service = window.profile_manager.registry.tasks
    return [
        tab
        for owner in service.profiles.owners
        if owner.current_profile_name == name
        for tab in getattr(owner.parent(), "tabs", ())
        if not getattr(tab, "agent_panel", False)
        and not tab.workspace_name
        and tab.url().scheme() in ("http", "https")
    ]


def _origin(view):
    url = urlsplit(view.url().toString())
    return f"{url.scheme}://{url.netloc}"


def plain_summary(agent, views, send_forms):
    """What the agent may do, as a person would say it."""
    hosts = list(dict.fromkeys(view.url().host() for view in views))
    sites = ", ".join(hosts[:3]) + (" and others" if len(hosts) > 3 else "")
    pages = (
        "this page and see it"
        if len(views) <= 1
        else f"these {len(views)} pages and see them"
    )
    text = (
        f"{capital(agent)} can read {pages} as you do, scroll, follow links "
        f"on {sites or 'these sites'} and fill in forms."
    )
    text += (
        " It can also press buttons and send forms, which can place an order, "
        "post something or change your account."
        if send_forms
        else " It can't press buttons or send forms: when one needs pressing, "
        "it points to it on the page and you check it and press it yourself."
    )
    return text + (
        " It uses your sign-ins there. You can keep browsing; Take Back above "
        "the tab stops it at any time, and access ends after 10 minutes."
    )


def details(profile, views, send_forms):
    """The exact permission, for anyone who wants it."""
    from services.start_pages import profile_title
    from ui.task_approval import ACTION_LABELS

    actions = sorted(LIVE_ACTIONS | (SEND_ACTIONS if send_forms else set()))
    origins = sorted({_origin(view) for view in views})
    lines = [
        f"Profile: {profile_title(profile)}",
        "Sites: " + ", ".join(origins),
        "What it may do:",
        *("• " + ACTION_LABELS[action] for action in actions),
        "Access lasts 10 minutes and up to 100 actions.",
        "The pages keep running their own scripts while it works, so a button "
        "it presses does whatever the site makes it do.",
    ]
    if send_forms:
        lines.append(
            "Forms send all their fields, including hidden ones the site added. "
            "Password and file forms are left to you."
        )
    if any(network_needs_permission(origin) for origin in origins):
        lines.append(
            "These sites may also reach addresses on your own network (Steed "
            "needs this to look up a site by name)."
        )
    lines.append("What it reads leaves out what you typed into forms.")
    return "\n".join(lines)


def agent_label(registry, task_id):
    providers = getattr(registry, "_agent_providers", None)
    name = providers.agent_names.get(task_id) if providers is not None else None
    return name or "the agent"


def capital(text):
    return text[:1].upper() + text[1:]


class TabControl(HtmlSettingsDialog):
    """The plain approval both dialogs share: a summary, the button choice,
    details on request, then Cancel or Give control."""

    def build(self, config, intro_widgets=()):
        self.config = config
        layout = QVBoxLayout(self)
        for widget in intro_widgets:
            layout.addWidget(widget)
        layout.addWidget(QLabel("Buttons and forms"))
        self.sending = QComboBox()
        for key, text in SEND_CHOICES:
            self.sending.addItem(text, key)
        last = config.get(SEND_KEY, "ask") if config is not None else "ask"
        self.sending.setCurrentIndex(max(0, self.sending.findData(last)))
        layout.addWidget(self.sending)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setProperty("role", "note")
        layout.addWidget(self.summary)
        self.more = QPushButton("Show details")
        self.more.clicked.connect(self._toggle_details)
        layout.addWidget(self.more)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.hide()
        layout.addWidget(self.details)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.give_button = QPushButton("Give control")
        self.give_button.setProperty("primary", True)
        self.give_button.clicked.connect(self.give)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.give_button)
        layout.addLayout(buttons)
        self.sending.currentIndexChanged.connect(lambda _: self.update_text())

    @property
    def send_forms(self):
        return self.sending.currentData() == "send"

    def views(self):
        return []

    def profile(self):
        return ""

    def update_text(self):
        views = self.views()
        self.summary.setText(plain_summary(self.agent, views, self.send_forms))
        self.details.setText(details(self.profile(), views, self.send_forms))

    def _toggle_details(self):
        self.details.setHidden(not self.details.isHidden())
        self.more.setText("Show details" if self.details.isHidden() else "Hide details")
        self._republish()

    def _republish(self):
        host = self.presentation_host()
        if host is not None:
            host.publish()

    def remember_choice(self):
        if self.config is not None:
            self.config.set(SEND_KEY, self.sending.currentData())

    def failed(self, error):
        if isinstance(error, AgentRequestError) and error.code == "access_blocked":
            text = (
                "Your access settings don't let agents control tabs. Change "
                "that in Access & permissions."
            )
        elif isinstance(error, AgentRequestError) or not str(error):
            # Its words are meant for the agent.
            text = (
                "Control could not be given; the tabs or the chat changed. "
                "Try again in a moment."
            )
        else:
            text = str(error).strip("'")
        self.error.setText(text)
        self._republish()


class TabControlDialog(TabControl):
    """Give tab control…: choose the tabs to hand to the chat's agent."""

    def __init__(self, window, task_id, agent="the agent"):
        super().__init__(window)
        self.window_, self.task_id, self.agent = window, task_id, agent
        self.setWindowTitle(f"Let {agent} use your tabs?")
        self.which = QComboBox()
        tab = window.tabs[window.current_tab_index] if window.tabs else None
        if getattr(tab, "agent_panel", False):
            tab = getattr(tab, "agent_source", None)
        self.tab = tab
        title = (tab.title() or tab.url().host()) if tab is not None else ""
        self.which.addItem(f"This tab: {title[:60]}" if title else "This tab", False)
        count = len(website_tabs(window))
        self.which.addItem(
            f"All {count} website tabs in this profile"
            if 1 < count <= 10
            else "All website tabs in this profile (up to 10)",
            True,
        )
        self.build(window.config, (QLabel("Which tabs"), self.which))
        self.which.currentIndexChanged.connect(lambda _: self.update_text())
        self.update_text()

    def views(self):
        if self.which.currentData():
            return website_tabs(self.window_)[:10]
        return [self.tab] if self.tab is not None else []

    def profile(self):
        return self.window_.profile_manager.current_profile_name

    def give(self):
        service = self.window_.profile_manager.registry.tasks
        try:
            grant = self.window_.delegate_tabs(
                self.task_id,
                whole_profile=bool(self.which.currentData()),
                send_forms=self.send_forms,
            )
            if grant.status == "requested":
                # This dialog is the approval: nothing more to confirm.
                service.approve_grant(self.task_id, grant.grant_id)
        except _ERRORS as error:
            self.failed(error)
            return
        self.remember_choice()
        self.accept()
