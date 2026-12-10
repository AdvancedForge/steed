"""Letting an agent use your tabs: which ones, and whether it may press
buttons and send forms, in one plain sentence with the details a click away
(browser.agents.approvals.permission_prompt, the pattern every agent permission uses).

Giving control is one approval, whether you start it (Give tab control…) or
the agent asks (browser.request_control).
"""

from urllib.parse import urlsplit

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from browser.agents.approvals import permission_prompt
from browser.agents.pages import live_tabs
from browser.agents.pages.live_tabs import is_website, offered_tab
from browser.agents.tasks.agent_errors import AgentRequestError
from browser.agents.tasks.task_policy import MAX_SHARED_TABS, network_needs_permission
from browser.surfaces.html_dialog import HtmlSettingsDialog

_ERRORS = (ValueError, RuntimeError, OSError, PermissionError, KeyError)
# Your last choice is chosen next time; until you have chosen, the safe one.
SEND_KEY = "agent_tab_buttons"
# One wording for the choice, the popup's sentence and the banner above the
# tab, so they never seem to say different things.
YOU_PRESS = "You press buttons and send forms yourself"
# The banner's button: the tab comes back to you and the agent stops using
# it (round 10: "Take Back" alone read as jargon). Said the same everywhere.
TAKE_BACK = "Take back tab"
TAKE_BACK_TIP = (
    "Your tab comes back to you and the agent stops using it. The chat goes on."
)
SEND_CHOICES = (
    ("ask", YOU_PRESS),
    ("send", "It may press buttons and send forms"),
)


def website_tabs(window):
    """The current profile's website tabs, as Give tab control shares them:
    the one you used most recently first."""
    service = window.profile_manager.registry.tasks
    return live_tabs.website_tabs(
        service.profiles, window.profile_manager.current_profile_name
    )


__all__ = ["is_website", "offered_tab", "website_tabs"]


def tab_list(views, ticked=None):
    """The tabs to hand over, each with a tick: untick any to keep it to
    yourself. The first ones (the most recently used) are ticked, up to the
    safety cap."""
    ticked = MAX_SHARED_TABS if ticked is None else ticked
    listing = QListWidget()
    for number, view in enumerate(views):
        item = QListWidgetItem((view.title() or view.url().host())[:80])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(
            Qt.CheckState.Checked if number < ticked else Qt.CheckState.Unchecked
        )
        item.setData(Qt.ItemDataRole.UserRole, number)
        listing.addItem(item)
    return listing


def ticked(listing, views):
    return [
        views[listing.item(row).data(Qt.ItemDataRole.UserRole)]
        for row in range(listing.count())
        if listing.item(row).checkState() == Qt.CheckState.Checked
    ]


# What went wrong, in words for the person (the services' own messages are
# meant for developers and agents: "Provide an exact origin…").
PLAIN_ERRORS = {
    "Choose at least one tab": "Tick at least one tab to hand over.",
    f"Choose up to {MAX_SHARED_TABS} tabs": f"Steed hands over up to "
    f"{MAX_SHARED_TABS} tabs at once. Untick some, then try again.",
    "Select a website tab; internal Steed workspaces cannot be delegated": (
        "Open a website first: Steed's own pages can't be handed to an agent."
    ),
    "Select a browsing tab before delegating it": "Open a website first: Steed's "
    "own pages can't be handed to an agent.",
    "Tab closed before delegation": "That tab was closed. Choose another.",
    "This tab is already shared with another task": "Another chat is using this "
    "tab. Take it back there first.",
    "Take back this tab before delegating it again": "An agent is already using "
    f"this tab. Press {TAKE_BACK} at its top first.",
    "Close this tab's Developer tools before delegating": "Close this tab's "
    "Developer tools first.",
    "Choose tabs from one named profile": "Choose tabs from one profile.",
    "Resolve this task's pending permission request first": "The agent is "
    "waiting for your answer to another question. Answer it first.",
    "Agents are not allowed in this workspace.": "Agents are turned off for this "
    "workspace.",
}
GENERIC_ERROR = (
    "Control could not be given; the tabs or the chat changed. Try again in a moment."
)


def _origin(view):
    url = urlsplit(view.url().toString())
    return f"{url.scheme}://{url.netloc}"


def plain_summary(agent, views, send_forms):
    """What the agent may do, in one sentence, as a person would say it."""
    hosts = list(dict.fromkeys(view.url().host() for view in views))
    sites = ", ".join(hosts[:3]) + (" and others" if len(hosts) > 3 else "")
    pages = "this page" if len(views) <= 1 else f"these {len(views)} pages"
    can = (
        f"{capital(agent)} can see and read {pages}, scroll, follow links on "
        f"{sites or 'these sites'} and fill in forms, signed in as you"
    )
    if send_forms:
        return (
            can + ", and press buttons and send forms, which can place an order, "
            "post something or change your account."
        )
    return can + f". {YOU_PRESS}: it shows you which one."


def details(profile, views, send_forms):
    """The permission in a few short lines, for anyone who wants more than
    the sentence (round 9: eleven dense lines, with an exact "102 actions",
    read as a contract)."""
    from browser.newtab.start_pages import profile_title

    origins = sorted({_origin(view) for view in views})
    lines = [
        f"Where: your {profile_title(profile)} profile, signed in as you.",
        # Secure sites by name; a site without https says so.
        "Sites: " + ", ".join(origin.removeprefix("https://") for origin in origins),
        "It may read, scroll and see these pages, follow their links and fill "
        "in boxes and choices"
        + (
            "; it may also press buttons, send forms and type anywhere on them."
            if send_forms
            else ". It can't press buttons or send forms."
        ),
        f"It stops using the tab when you press {TAKE_BACK} at its top, or "
        "after 10 minutes.",
    ]
    if send_forms:
        lines.append(
            "A button does whatever the site makes it do, and a form sends all "
            "it holds, even values the site hid. Password and file forms stay "
            "yours."
        )
    if any(network_needs_permission(origin) for origin in origins):
        lines.append("A site's name could lead to a device at home, such as a router.")
    lines.append("What you typed into forms stays out of what it reads.")
    return "\n".join(lines)


def agent_label(registry, task_id):
    providers = getattr(registry, "_agent_providers", None)
    name = providers.agent_names.get(task_id) if providers is not None else None
    return name or "the agent"


def capital(text):
    return text[:1].upper() + text[1:]


class TabControl(HtmlSettingsDialog):
    """The plain approval both dialogs share: what it is about, one sentence,
    the button choice, details on request, then the main button and the one
    that declines (Enter declines)."""

    allow_text, deny_text = permission_prompt.ALLOW, permission_prompt.DENY

    def build(self, config, intro_widgets=()):
        self.config = config
        layout = QVBoxLayout(self)
        for widget in intro_widgets:
            layout.addWidget(widget)
        self.summary = permission_prompt.sentence("")
        layout.addWidget(self.summary)
        self.sending_label = QLabel("Buttons and forms")
        layout.addWidget(self.sending_label)
        self.sending = QComboBox()
        from browser.agents.access import access_levels

        # Always ask: every button and form is yours to press, so pressing
        # them isn't offered (the mode follows the popup and the banner).
        asks = config is not None and access_levels.agent_mode(config) == "ask"
        for key, text in SEND_CHOICES:
            if not (asks and key == "send"):
                self.sending.addItem(text, key)
        if asks:
            self.sending_label.setText("Buttons and forms (you chose Always ask)")
        last = config.get(SEND_KEY, "ask") if config is not None else "ask"
        self.sending.setCurrentIndex(max(0, self.sending.findData(last)))
        layout.addWidget(self.sending)
        self.more, more = permission_prompt.details(self, layout)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setProperty("role", "note")
        more.addWidget(self.details)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.give_button, self.cancel_button = permission_prompt.decision(
            layout, self.allow_text, self.deny_text
        )
        self.give_button.clicked.connect(self.give)
        self.cancel_button.clicked.connect(self.reject)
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
                "that in Agent permissions."
            )
        else:
            # The services' words are meant for developers and agents: only
            # those with a plain version reach you.
            text = PLAIN_ERRORS.get(str(error).strip("'"), GENERIC_ERROR)
        self.error.setText(text)
        self._republish()


class TabControlDialog(TabControl):
    """Give tab control…: choose the tabs to hand to the chat's agent. You
    started it, so its buttons say what they do."""

    allow_text, deny_text = "Give control", "Cancel"
    # A prompt you opened: an agent's question waits until it closes.
    your_prompt = True

    def __init__(self, window, task_id, agent="the agent"):
        super().__init__(window)
        self.window_, self.task_id, self.agent = window, task_id, agent
        self.setWindowTitle(f"Let {agent} use your tabs?")
        self.which = QComboBox()
        # Steed's own pages (New Tab…) have no web address to hand over: the
        # website tab you had in front of you last is offered instead.
        tab, current = offered_tab(window)
        self.tab = tab
        title = (tab.title() or tab.url().host()) if tab is not None else ""
        label = "This tab" if current else "Your last website tab"
        if tab is not None:
            self.which.addItem(f"{label}: {title[:60]}" if title else label, False)
        # Every website tab of the profile, the most recently used first;
        # you untick any you keep to yourself.
        self.all_tabs = website_tabs(window)
        count = len(self.all_tabs)
        if count > 1 or (count and tab is None):
            self.which.addItem(
                f"All {count} website tabs in this profile"
                if count > 1
                else "Your website tab in another window",
                True,
            )
        self.which_label = QLabel("Which tabs")
        self.tabs_note = QLabel(
            "Untick any you'd rather keep to yourself."
            if count <= MAX_SHARED_TABS
            else f"Steed hands over up to {MAX_SHARED_TABS} tabs at once: the "
            f"{MAX_SHARED_TABS} you used most recently are ticked."
        )
        self.tabs_note.setWordWrap(True)
        self.tab_list = tab_list(self.all_tabs)
        self.tab_list.itemChanged.connect(lambda _: self.update_text())
        self.build(
            window.config,
            (self.which_label, self.which, self.tabs_note, self.tab_list),
        )
        self.which.currentIndexChanged.connect(lambda _: self.update_text())
        self.update_text()

    def update_text(self):
        listed = bool(self.which.currentData())
        self.tabs_note.setHidden(not listed)
        self.tab_list.setHidden(not listed)
        if self.which.count():
            super().update_text()
            self._republish()
            return
        self.summary.setText(
            "Open a website first. Steed's own pages, such as New Tab and "
            "Settings, can't be handed to an agent."
        )
        self.details.setText("")
        # Nothing to choose: just the sentence, and Close.
        for widget in (
            self.which_label,
            self.which,
            self.sending_label,
            self.sending,
            self.more,
            self.give_button,
        ):
            widget.setHidden(True)
        self.give_button.setEnabled(False)
        self.cancel_button.setText("Close")

    def views(self):
        if self.which.currentData():
            return ticked(self.tab_list, self.all_tabs)
        return [self.tab] if self.tab is not None else []

    def profile(self):
        return self.window_.profile_manager.current_profile_name

    def give(self):
        service = self.window_.profile_manager.registry.tasks
        try:
            grant = self.window_.delegate_tabs(
                self.task_id,
                send_forms=self.send_forms,
                tabs=self.views(),
            )
            if grant.status == "requested":
                # This dialog is the approval: nothing more to confirm.
                service.approve_grant(self.task_id, grant.grant_id)
        except _ERRORS as error:
            self.failed(error)
            return
        self.remember_choice()
        self.accept()
