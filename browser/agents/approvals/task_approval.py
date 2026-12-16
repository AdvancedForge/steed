"""Automatic, nonmodal user approval for queued task permission requests."""

import sqlite3
from urllib.parse import urlsplit

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from browser.agents.approvals import permission_prompt
from browser.agents.approvals.task_recovery_ui import TaskRecoveryDialog
from browser.i18n import N_
from browser.surfaces.html_dialog import HtmlSettingsDialog

# Where an agent's question comes up (Settings → Agents → When an agent asks
# for approval): it waits in the agent sidebar, with a notification, until
# you choose to open it (the default), or opens beside your page at once.
APPROVALS = "agent_approvals"
WHERE = (
    ("sidebar", N_("Wait in the agent sidebar, with a notification")),
    ("page", N_("Open beside your page at once")),
)


def waits_in_sidebar(config):
    """Whether agents' questions wait in the sidebar (Settings' choice)."""
    return config is None or config.get(APPROVALS, "sidebar") != "page"


def chat_window(registry, task_id):
    """The window you use (in front, or the one you used last) that shows
    this chat: its sidebar open on it, or its chats' tab in front; None when
    none does. There an agent's questions open at once (Steed's approvals,
    and its own requests and questions)."""
    from browser.window.browser_window import last_used_window

    used = (QApplication.activeWindow(), last_used_window(registry))
    for owner in list(getattr(registry, "owners", ())):
        window = owner.parent()
        sidebar = getattr(window, "agent_sidebar", None)
        if (
            window is not None
            and window in used
            and sidebar is not None
            and not (isinstance(sidebar, sip.simplewrapper) and sip.isdeleted(sidebar))
            and not getattr(window, "_closing", False)
            and window.isVisible()
            and not window.isMinimized()
            and sidebar.isVisible()
            and getattr(sidebar, "_task_id", None) == task_id
        ):
            return window
    return None


def note_waiting(registry, task_id, summary, body, on_click):
    """Tell you an agent's question waits for you in its chat: a
    notification, as Settings → Notifications says, and with agent
    notifications off (or none shown) still a note in the corner of the
    window you used last, which stays until it is answered. What was shown
    (a note, a desktop notification's id), else 0."""
    shown = 0
    try:
        config = getattr(registry, "config", None)
        if config is None or config.get("agent_notifications", True):
            from browser.desktop.notifications import notifications_for

            shown = notifications_for(registry).notify(
                summary, body, on_click=on_click, kind="needs_me", about=task_id
            )
        if not shown:
            from browser.desktop.notifications import show_toast
            from browser.window.browser_window import last_used_window

            window = last_used_window(registry)
            if window is not None:
                shown = show_toast(
                    window, summary, body, on_click, stays=True, about=task_id
                )
    except Exception:
        # No notification service: the agent sidebar still says it waits.
        return 0
    return shown


def take_down(registry, note):
    """Take down what note_waiting showed (a note, a desktop notification)."""
    if isinstance(note, QObject):
        if not sip.isdeleted(note) and hasattr(note, "dismiss"):
            note.dismiss()
    elif note:
        found = getattr(registry, "_notifications", None)
        desktop = (
            getattr(found, "desktop", None)
            if found is not None and not sip.isdeleted(found)
            else None
        )
        if desktop is not None:
            desktop.close(note)


# What each permission lets an agent do, in plain words.
ACTION_LABELS = {
    "computer": "Click, type and press keys anywhere on these pages, including boxes from other sites and private fields: this can send forms and change your accounts",
    "visual": "See screenshots of its pages, including what's typed in fields and boxes from other sites (shown to the agent, not kept)",
    "live": "Use pages as you would: their own scripts keep running, so what it does there can change your account",
    "navigate": "Open links on these sites",
    "inspect": "See page addresses and titles",
    "read": "Read page text and the names of buttons and fields",
    "attach": "Show you its pages when you choose to watch or take over, or when it asks for your help",
    "edit": "Fill in text boxes, choices, checkboxes and radio buttons",
    "scroll": "Scroll its pages",
    "submit": "Send forms on these sites (this can change account data)",
    "download": "Save downloads to the exact files listed below (never over an existing file)",
    "upload": "Send the listed files from your computer to the listed sites",
    "artifact": "Save notes and drafts here and read them back (kept after the chat ends)",
    "workspace": "Create and read files for this chat, including ones you share with it, and prepare code for an integration (no access to your folders, no running code, no network)",
    "worker": "Ask to run its own Python code; each package needs your separate approval (no network, your files or other programs)",
    "connector": "Suggest new service connections; each needs your separate review before it is added (no account or network access is given here)",
    "app": "Use the exact app tools and destinations below (results kept here)",
}


# Asking for these only is asking to browse sites: said in one sentence.
BROWSING = {"read", "navigate", "inspect", "attach", "scroll", "live", "edit", "submit"}


def requester(objective):
    """Who asks, from the task's name ("Claude Code conversation", "Codex:
    …"), or "the agent" for a task named for what it does."""
    words = " ".join(objective.split())
    agent, colon, _ = words.partition(": ")
    if not colon:
        agent = (
            words.removesuffix(" conversation")
            if words.endswith(" conversation")
            else ""
        )
    return agent if agent and len(agent) <= 40 else "the agent"


def plain_ask(objective, scope):
    """A request to browse sites, as one plain question and why Steed asks,
    or None for anything else (files, apps, code)."""
    actions = set(scope["actions"])
    origins = scope["origins"]
    if not origins or not actions <= BROWSING or "read" not in actions:
        return None
    agent = requester(objective)
    hosts = [origin.split("://", 1)[-1] for origin in origins]
    sites = ", ".join(hosts[:3]) + (
        f" and {len(hosts) - 3} more" if len(hosts) > 3 else ""
    )
    private = scope["profile"] == "private"
    seconds = scope["duration_seconds"]
    minutes = f"{seconds // 60} minutes" if seconds >= 120 else f"{seconds} seconds"
    where = (
        "in its own window, with none of your sign-ins"
        if private
        else "with your sign-ins in your "
        + scope["profile"].removeprefix("existing:")
        + " profile"
    )
    can = "read its pages and follow links there"
    # The question names the most it allows: "to read it" for a request that
    # also sends forms understated it.
    if "submit" in actions:
        can += ", fill in forms and send them"
        asked = f"Let {agent} send forms on {sites}?"
    elif "edit" in actions:
        can += " and fill in forms (not send them)"
        asked = f"Let {agent} fill in forms on {sites}?"
    else:
        asked = (
            f"Let {agent} open {sites} to read {'it' if len(hosts) == 1 else 'them'}?"
        )
    return (asked, f"It opens {sites} {where}, and can {can}, for {minutes}.")


def app_description(service, permission):
    try:
        definition = service.connectors.get(permission["connector"], permission["tool"])
        if permission["effect"] == "read" and definition.effect != "read":
            return "Check a previous result (read only): " + definition.description
        return definition.description
    except ValueError:
        return "App connection is no longer available."


class WrappedLabel(QLabel):
    """Keep complete wrapped text visible inside the scrollable scope."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMinimumHeight(self.heightForWidth(event.size().width()))


class TaskApprovalDialog(HtmlSettingsDialog):
    """An agent asks for access: the question, one plain sentence, the exact
    terms behind Show details (open from the start when there is no plain
    sentence for them), then Allow and Deny (browser.agents.approvals.permission_prompt)."""

    # Asked while you browse: it stays beside the page, which stays yours
    # (no backdrop, not modal: HtmlDialog.beside_page).
    beside_page = True

    def __init__(self, service, task, grant, parent=None):
        super().__init__(parent)
        self.service, self.task_id, self.grant_id = (
            service,
            task.task_id,
            grant.grant_id,
        )
        self.request_key = grant.grant_id
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(500, 560)
        outer = QVBoxLayout(self)
        scope = grant.scope
        existing = scope["profile"] != "private"
        seconds = scope["duration_seconds"]
        duration = (
            f"{seconds // 60} minutes" if seconds % 60 == 0 else f"{seconds} seconds"
        )
        # Browsing a site: one plain question first, the exact terms below.
        plain = plain_ask(task.objective, scope)
        if plain is not None:
            asked, why = plain
        else:
            asked = f"Let {requester(task.objective)} have this access?"
            why = f"It asks for the access below, for {duration}."
        if getattr(grant, "widens", ""):
            # The same sites as access it has: this adds to that grant; its
            # other grants (your tabs, other sites) stay as they are.
            why += " It adds to what it already may do there."
        self.setWindowTitle(asked)
        question = WrappedLabel(why)
        question.setTextFormat(Qt.TextFormat.PlainText)
        question.setWordWrap(True)
        question.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        outer.addWidget(question)
        self.more, terms = permission_prompt.details(self, outer, shown=plain is None)
        objective = WrappedLabel("Task: " + task.objective[:256])
        objective.setTextFormat(Qt.TextFormat.PlainText)
        objective.setWordWrap(True)
        objective.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum
        )
        terms.addWidget(objective)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        terms.addWidget(scroll)
        summary = WrappedLabel(
            (
                "Where: your "
                + scope["profile"].removeprefix("existing:")
                + " profile, with its sign-ins and cookies"
                if existing
                else "Where: its own window, with none of your sign-ins"
            )
            + "\n"
            + "\n".join("• " + ACTION_LABELS[action] for action in scope["actions"])
            + f"\nAccess lasts {duration}."
        )
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setWordWrap(True)
        summary.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        layout.addWidget(summary)
        if "live" in scope["actions"] and not existing:
            private_notice = WrappedLabel(
                "It opens new pages in its own window, where sites run their scripts as usual. It doesn't take over your tabs."
            )
            private_notice.setWordWrap(True)
            layout.addWidget(private_notice)
        if "live" in scope["actions"] and existing:
            titles = []
            for owner, grant_id, reference in service.live_tabs.offers.values():
                view = reference()
                if (
                    owner == task.task_id
                    and grant_id == grant.grant_id
                    and view is not None
                    and not sip.isdeleted(view)
                ):
                    titles.append(view.title()[:256] or "Untitled tab")
            selected = WrappedLabel(
                "Shared tabs: "
                + (
                    ", ".join(titles)
                    if titles
                    else "None yet. Share tabs from the agent sidebar (Give tab control…): this alone doesn't give it your tabs."
                )
            )
            selected.setTextFormat(Qt.TextFormat.PlainText)
            selected.setWordWrap(True)
            layout.addWidget(selected)
        if service.store.recovery(task.task_id)["status"] == "approved":
            recovery_notice = WrappedLabel(
                "This continues earlier work, with fresh permissions: what you shared from it doesn't bring back its old access or let it redo anything it sent."
            )
            recovery_notice.setWordWrap(True)
            layout.addWidget(recovery_notice)
        layout.addWidget(QLabel("Sites:"))
        self.sites = QPlainTextEdit("\n".join(scope["origins"]) or "No websites")
        self.sites.setReadOnly(True)
        self.sites.setMaximumHeight(100)
        layout.addWidget(self.sites)
        if scope.get("download_destinations"):
            destinations = QPlainTextEdit("\n".join(scope["download_destinations"]))
            destinations.setReadOnly(True)
            destinations.setMaximumHeight(100)
            layout.addWidget(QLabel("Allowed download files:"))
            layout.addWidget(destinations)
            size = scope["max_download_bytes"]
            layout.addWidget(QLabel(f"Each download is limited to {size:,} bytes."))
        if scope.get("upload_sources"):
            layout.addWidget(QLabel("Local files allowed for upload:"))
            files = QPlainTextEdit("\n".join(scope["upload_sources"]))
            files.setReadOnly(True)
            files.setMaximumHeight(80)
            layout.addWidget(files)
            sites = QPlainTextEdit("\n".join(scope["upload_origins"]))
            sites.setReadOnly(True)
            sites.setMaximumHeight(70)
            layout.addWidget(QLabel("Allowed upload sites:"))
            layout.addWidget(sites)
            layout.addWidget(
                QLabel(f"Up to {scope['max_upload_bytes']:,} staged bytes per page.")
            )
        if "worker" in scope["actions"]:
            worker_notice = WrappedLabel(
                "Python standard library only. Each run: up to 20 seconds, 10 CPU "
                "seconds and 512 MiB memory; at most two workers at once. Code can "
                "use only the file/draft/app operations separately listed in this request."
            )
            worker_notice.setWordWrap(True)
            layout.addWidget(worker_notice)
        if scope.get("connector_permissions"):
            layout.addWidget(QLabel("App actions:"))
            apps = QPlainTextEdit(
                "\n\n".join(
                    f"{p['effect'].upper()}: {app_description(service, p)}"
                    + f"\nDestination: {p['destination']}"
                    for p in scope["connector_permissions"]
                )
            )
            apps.setReadOnly(True)
            apps.setMaximumHeight(180)
            layout.addWidget(apps)
            app_notice = WrappedLabel(
                "Read-only app access to the listed tools and destinations."
                if all(p["effect"] == "read" for p in scope["connector_permissions"])
                else "App tools may send drafts or change data in the app, only to "
                "the destinations listed. Cancelling can't call back what was "
                "already sent."
            )
            app_notice.setWordWrap(True)
            layout.addWidget(app_notice)
        notice = WrappedLabel(
            (
                "It uses your sign-ins and what these sites keep, and you can keep "
                "browsing. What it changes on a site stays changed and can affect "
                "your account. "
                if existing
                else "It uses its own window, with none of your sign-ins. "
            )
            + (
                "These sites may also reach devices on your own network, such as "
                "a router or printer. "
                if scope["allow_private_network"]
                else ""
            )
            + (
                "The sites' own scripts run, as in any browser, in the background too. "
                if "live" in scope["actions"]
                else "The sites' own scripts are turned off. "
            )
            + (
                "A form sends everything in it, including hidden values the site "
                "added. "
                + (
                    "Password forms, and forms with several files or a folder, are "
                    "left to you. "
                    if "upload" in scope["actions"]
                    else "Password and file forms are left to you. "
                )
                if "submit" in scope["actions"]
                else ""
            )
            + "You can take this access back in Agents → Approvals."
        )
        notice.setWordWrap(True)
        notice.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        layout.addWidget(notice)
        self.limits = WrappedLabel(
            f"Up to {scope['max_operations']} actions in up to "
            f"{scope['max_sessions']} window{'s' if scope['max_sessions'] != 1 else ''}.\n"
            + (
                "The sites' own background requests aren't limited or counted.\n"
                if "live" in scope["actions"]
                else f"Up to {scope['max_requests']} requests to these sites; even "
                "opening a page can change something on some sites.\n"
            )
            + "What it reads leaves out what you typed into fields."
            + (
                "\nApp tools:\n"
                + "\n".join(
                    f"{p['connector']}.{p['tool']}"
                    for p in scope["connector_permissions"]
                )
                if scope.get("connector_permissions")
                else ""
            )
        )
        self.limits.setWordWrap(True)
        self.limits.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum
        )
        layout.addWidget(self.limits)
        self.remember = QComboBox()
        self.remember.addItem("Allow once", "once")
        self.remember.addItem("Allow every time", "global")
        self.remember.addItem("Allow every time on this profile", "profile")
        if not existing:
            self.remember.model().item(2).setEnabled(False)
        self.remember_notice = QLabel()
        self.remember_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.remember_notice.setWordWrap(True)
        self.remember_notice.setProperty("role", "note")
        self.remember.currentIndexChanged.connect(self.update_remember_notice)
        terms.addWidget(self.remember)
        terms.addWidget(self.remember_notice)
        self.update_remember_notice()
        self.error = QLabel()
        self.error.setWordWrap(True)
        outer.addWidget(self.error)
        self.approve_button, self.deny_button = permission_prompt.decision(outer)
        self.deny_button.clicked.connect(lambda: self.decide(False))
        self.approve_button.clicked.connect(lambda: self.decide(True))
        self.choices = permission_prompt.site_choices(
            outer,
            service=service,
            task_id=self.task_id,
            hosts=[urlsplit(o).hostname for o in scope["origins"]],
            allow=lambda: self.decide(True),
            deny=lambda: self.decide(False),
        )

    def update_remember_notice(self):
        mode = self.remember.currentData()
        if mode == "once":
            message = "Only this time, for this chat."
        else:
            where = (
                "in every profile and in agents' own windows"
                if mode == "global"
                else "in this profile only"
            )
            message = (
                "From now on Steed allows the same request from any agent you "
                f"connect, {where}, without asking: the same sites, actions, files "
                "and app destinations, never more. Each chat still gets its own "
                "time limit. Remove it in Agents → Approvals."
            )
        self.remember_notice.setText(message)

    def decide(self, approve):
        try:
            if approve:
                self.service.approve_grant(
                    self.task_id, self.grant_id, remember=self.remember.currentData()
                )
            else:
                self.service.deny_grant(self.task_id, self.grant_id)
        except (
            ValueError,
            PermissionError,
            KeyError,
            RuntimeError,
            OSError,
            sqlite3.Error,
        ):
            self.error.setText(
                "Access could not be saved. Review the request and try again."
            )
            return
        self.done(QDialog.DialogCode.Accepted)


def your_prompt(windows):
    """The open prompt you started yourself (its source says your_prompt), as
    its window shows it, or None."""
    for window in windows:
        for host in getattr(window, "_html_dialogs", ()):
            source = getattr(host, "source", None)
            if (
                not host.closed
                and source is not None
                and not sip.isdeleted(source)
                and getattr(source, "your_prompt", False)
            ):
                return host
    return None


class TaskApprovalQueue(QObject):
    def __init__(self, registry, service):
        super().__init__(registry)
        self.registry, self.service = registry, service
        self.dialog = None
        self.deferred = set()
        # Settings → Agents → When an agent asks for approval, Wait in the
        # agent sidebar: the questions waiting there, each with what told you
        # (by request key: a note inside Steed, a desktop notification's id,
        # or 0 when nothing could), and those you chose to open (their
        # notification, Review above their chat).
        self.notes = {}
        self.chosen = set()
        # Each chat's pending questions (request keys), as last seen.
        self.asked = {}
        self.scheduled = False
        service.changed.connect(self.schedule)
        self.schedule()

    def schedule(self):
        if not self.scheduled:
            self.scheduled = True
            QTimer.singleShot(0, self.refresh)

    def items(self, task_id):
        """What a chat asks you that waits for your answer (None: its
        recovery), in the order the queue lists them."""
        service = self.service
        found = []
        if service.store.recovery(task_id)["status"] == "requested":
            found.append(None)
        found.extend(
            r
            for (owner, _), r in list(service.control_requests.items())
            if owner == task_id and r.state == "requested"
        )
        found.extend(
            grant
            for grant in service.store.grants(task_id)
            if grant.status == "requested"
        )
        for source in (
            service.app_reviews,
            service.workers.store,
            service.recipes,
            service.layouts,
            service.data_panels,
            service.start_pages,
            service.customizations,
            service.watches,
            service.routines,
            service.reading,
            service.tab_reading,
            service.customization_changes,
            service.signin,
            service.settings_proposals,
            service.creations,
        ):
            found.extend(source.pending(task_id))
        return found

    def refresh(self):
        self.scheduled = False
        pending = []
        if not self.service._closed and not self.service.failure:
            try:
                for task in self.service.store.list_tasks():
                    pending.extend((task, item) for item in self.items(task.task_id))
            except (sqlite3.Error, OSError, ValueError):
                self.service._fatal()
        windows = [
            owner.parent()
            for owner in self.registry.owners
            if owner.parent() is not None
            and not getattr(owner.parent(), "_closing", False)
        ]
        if not self._wait(pending, windows):
            return
        if self.dialog is not None and not sip.isdeleted(self.dialog):
            shown = getattr(self, "dialog_item", None)
            if shown is not None and shown[0] in self.service.denied_chats:
                # Deny for this chat: what it asked is declined too.
                self._decline(self.dialog, *shown)
                return
            if self.service.auto_approve_requests and not (
                shown is not None and self.service.held_for_you(*shown)
            ):
                self.dialog.done(QDialog.DialogCode.Accepted)
                return
            if any(
                self.request_key(task, grant) == self.dialog.request_key
                for task, grant in pending
            ):
                return
            self.dialog.done(QDialog.DialogCode.Accepted)
            return
        if not windows:
            return
        if pending and not self.service.auto_approve_requests:
            # One prompt at a time: an agent's question waits while one you
            # opened yourself (Give tab control…) is open, then comes up
            # whole, rather than drawn over it.
            yours = your_prompt(windows)
            if yours is not None:
                if not getattr(yours, "_queue_waits", False):
                    yours._queue_waits = True
                    yours.finished.connect(lambda _: self.schedule())
                return
        parent = QApplication.activeWindow()
        if parent not in windows:
            parent = windows[0]
        waiting = waits_in_sidebar(getattr(self.registry, "config", None))
        for task, grant in reversed(pending):
            key = self.request_key(task, grant)
            if key in self.deferred and not self.service.auto_approve_requests:
                continue
            if waiting:
                if self.waits(task, grant, key):
                    continue  # In the agent sidebar, until you open it.
                # Beside its chat, when you are in it.
                parent = self.chat_window(task.task_id) or parent
            from browser.agents.pages.reading_access import ReadingRequest
            from browser.agents.pages.tab_reading import TabReadRequest
            from browser.agents.pages.vault_signin import SigninRequest
            from browser.agents.panels.data_panels import PanelReceipt
            from browser.agents.proposals.creation_proposals import CreationProposal
            from browser.agents.proposals.customization_changes import ChangeRequest
            from browser.agents.proposals.customization_proposals import (
                CustomizationProposal,
            )
            from browser.agents.proposals.layout_proposals import LayoutProposal
            from browser.agents.proposals.routine_proposals import RoutineProposal
            from browser.agents.proposals.settings_proposals import SettingsProposal
            from browser.agents.proposals.start_page_proposals import PageProposal
            from browser.agents.proposals.watch_proposals import WatchProposal

            if (
                not self.service.auto_approve_requests
                and isinstance(
                    grant,
                    (
                        PanelReceipt,
                        PageProposal,
                        CustomizationProposal,
                        WatchProposal,
                        RoutineProposal,
                        ReadingRequest,
                        TabReadRequest,
                        ChangeRequest,
                        SigninRequest,
                        SettingsProposal,
                        CreationProposal,
                    ),
                )
                and parent.profile_manager.is_private()
            ):
                normal = [w for w in windows if not w.profile_manager.is_private()]
                if not normal:
                    self.deferred.add(key)
                    continue
                parent = normal[0]
            try:
                dialog = self._dialog(task, grant, parent)
            except (ValueError, KeyError):
                # Unavailable source/review remains manageable through trusted UI.
                self.deferred.add(key)
                continue
            except (OSError, sqlite3.Error):
                self.service._fatal()
                return
            if task.task_id in self.service.denied_chats:
                # You declined everything this chat asks for: no popup.
                self._decline(dialog, task.task_id, grant)
                dialog.deleteLater()
                self.schedule()
                return
            if self.service.auto_approve_requests and not self.service.held_for_you(
                task.task_id, grant
            ):
                try:
                    self.service.store.record_event(
                        task.task_id,
                        "permission.automatic_review",
                        {"request_key": key, "mode": "yolo"},
                    )
                except (sqlite3.Error, OSError):
                    dialog.deleteLater()
                    self.service._fatal()
                    return
                if grant is None:
                    # Recovery is a source picker, not an approval of an exact
                    # agent request. Never silently select archived private data.
                    self.service.deny_recovery(task.task_id)
                elif isinstance(grant, PanelReceipt):
                    dialog.linked_access.setChecked(True)
                    dialog.approve()
                    if dialog.result() != QDialog.DialogCode.Accepted:
                        dialog.decline()
                elif isinstance(
                    grant,
                    (
                        PageProposal,
                        CustomizationProposal,
                        WatchProposal,
                        RoutineProposal,
                        ReadingRequest,
                        TabReadRequest,
                        ChangeRequest,
                        SigninRequest,
                        SettingsProposal,
                        CreationProposal,
                    ),
                ):
                    dialog.apply()
                    if dialog.result() != QDialog.DialogCode.Accepted:
                        dialog.decline()
                elif isinstance(grant, LayoutProposal):
                    dialog.apply_layout()
                    if dialog.result() != QDialog.DialogCode.Accepted:
                        self.service.layouts.resolve(
                            task.task_id, grant.request_id, approve=False
                        )
                else:
                    dialog.decide(True)
                    if dialog.result() != QDialog.DialogCode.Accepted:
                        dialog.decide(False)
                dialog.deleteLater()
                self.schedule()
                return
            self.dialog = dialog
            self.dialog_item = (task.task_id, grant)
            dialog.finished.connect(lambda result, gid=key: self._finished(result, gid))
            # The agent asks, not you: beside your page (never modal, never
            # dimming it), the keyboard left where you are typing unless you
            # are in its chat (round 22; HtmlDialog.quiet). One you chose to
            # open (its notification, Review) takes the keyboard.
            dialog.beside_page = True
            dialog.agent_asked = key not in self.chosen
            # You see it now: what said it waits goes.
            self._unnote(key)
            dialog.show()
            return

    def _dialog(self, task, grant, parent):
        """The dialog that asks you this question (not shown)."""
        from browser.agents.approvals.app_review import AppReviewDialog
        from browser.agents.approvals.creation_review import CreationReviewDialog
        from browser.agents.approvals.customization_change_review import (
            CustomizationChangeDialog,
        )
        from browser.agents.approvals.customization_review import (
            CustomizationReviewDialog,
        )
        from browser.agents.approvals.live_control_review import LiveControlDialog
        from browser.agents.approvals.reading_review import ReadingReviewDialog
        from browser.agents.approvals.settings_review import SettingsReviewDialog
        from browser.agents.approvals.signin_review import SigninReviewDialog
        from browser.agents.approvals.start_page_review import StartPageReviewDialog
        from browser.agents.approvals.tab_read_review import TabReadReviewDialog
        from browser.agents.approvals.watch_review import WatchReviewDialog
        from browser.agents.connectors.connector_reviews import AppReview
        from browser.agents.connectors.recipe_review import RecipeReviewDialog
        from browser.agents.pages.live_control import ControlRequest
        from browser.agents.pages.reading_access import ReadingRequest
        from browser.agents.pages.tab_reading import TabReadRequest
        from browser.agents.pages.vault_signin import SigninRequest
        from browser.agents.panels.data_panels import PanelReceipt
        from browser.agents.panels.data_panels_ui import DataPanelReviewDialog
        from browser.agents.proposals.creation_proposals import CreationProposal
        from browser.agents.proposals.customization_changes import ChangeRequest
        from browser.agents.proposals.customization_proposals import (
            CustomizationProposal,
        )
        from browser.agents.proposals.layout_proposals import LayoutProposal
        from browser.agents.proposals.recipe_proposals import RecipeProposal
        from browser.agents.proposals.routine_proposals import RoutineProposal
        from browser.agents.proposals.settings_proposals import SettingsProposal
        from browser.agents.proposals.start_page_proposals import PageProposal
        from browser.agents.proposals.watch_proposals import WatchProposal
        from browser.agents.workers.worker_approval import WorkerApprovalDialog
        from browser.agents.workers.worker_store import WorkerReceipt
        from browser.automation.routines_dialog import RoutineReviewDialog
        from browser.look.layout_review import LayoutReviewDialog

        return (
            LiveControlDialog(self.service, grant, parent)
            if isinstance(grant, ControlRequest)
            else StartPageReviewDialog(self.service, grant, parent)
            if isinstance(grant, PageProposal)
            else CustomizationReviewDialog(self.service, grant, parent)
            if isinstance(grant, CustomizationProposal)
            else WatchReviewDialog(self.service, grant, parent)
            if isinstance(grant, WatchProposal)
            else RoutineReviewDialog(self.service, grant, parent)
            if isinstance(grant, RoutineProposal)
            else ReadingReviewDialog(self.service, grant, parent)
            if isinstance(grant, ReadingRequest)
            else TabReadReviewDialog(self.service, grant, parent)
            if isinstance(grant, TabReadRequest)
            else CustomizationChangeDialog(self.service, grant, parent)
            if isinstance(grant, ChangeRequest)
            else SigninReviewDialog(self.service, grant, parent)
            if isinstance(grant, SigninRequest)
            else SettingsReviewDialog(self.service, grant, parent)
            if isinstance(grant, SettingsProposal)
            else CreationReviewDialog(self.service, grant, parent)
            if isinstance(grant, CreationProposal)
            else DataPanelReviewDialog(self.service, grant, parent)
            if isinstance(grant, PanelReceipt)
            else LayoutReviewDialog(
                self.registry,
                self.service.layouts.definition(grant),
                parent,
                service=self.service,
                proposal=grant,
            )
            if isinstance(grant, LayoutProposal)
            else RecipeReviewDialog(
                self.service.recipes.connections,
                self.service.recipes.recipe(grant),
                parent,
                service=self.service,
                proposal=grant,
            )
            if isinstance(grant, RecipeProposal)
            else AppReviewDialog(self.service, task, grant, parent)
            if isinstance(grant, AppReview)
            else WorkerApprovalDialog(self.service, task, grant, parent)
            if isinstance(grant, WorkerReceipt)
            else (
                TaskApprovalDialog(self.service, task, grant, parent)
                if grant
                else TaskRecoveryDialog(self.service, task, parent)
            )
        )

    def waits(self, task, grant, key):
        """Whether this question waits in the agent sidebar rather than
        opening now: Settings says so, nothing answers it for you (Deny for
        this chat, auto-approve), you didn't choose to open it and you
        aren't in its chat."""
        return (
            waits_in_sidebar(getattr(self.registry, "config", None))
            and key not in self.chosen
            and task.task_id not in self.service.denied_chats
            and not (
                self.service.auto_approve_requests
                and not self.service.held_for_you(task.task_id, grant)
            )
            and self.chat_window(task.task_id) is None
        )

    def chat_window(self, task_id):
        """The window you use that shows this chat (see chat_window)."""
        return chat_window(self.registry, task_id)

    def _wait(self, pending, windows):
        """Wait in the agent sidebar (Settings → Agents): a question from a
        chat you aren't in waits there, and Steed tells you once for each
        (a notification, or a note inside Steed when agent notifications
        are off); what told you goes once the question is answered, taken
        back or shown. False when Steed's task store failed."""
        asked = {}
        for task, item in pending:
            asked.setdefault(task.task_id, []).append(self.request_key(task, item))
        self.asked = asked
        keys = {key for found in asked.values() for key in found}
        for key in [key for key in self.notes if key not in keys]:
            self._unnote(key)
        self.chosen &= keys
        if not windows:
            return True
        shown = (
            self.dialog.request_key
            if self.dialog is not None and not sip.isdeleted(self.dialog)
            else None
        )
        for task, item in pending:
            key = self.request_key(task, item)
            if (
                key in self.notes
                or key in self.deferred
                or key == shown
                or not self.waits(task, item, key)
            ):
                continue
            normal = [w for w in windows if not _private(w)]
            try:
                dialog = self._dialog(task, item, (normal or windows)[0])
            except (ValueError, KeyError):
                # Unavailable source/review remains manageable through trusted UI.
                self.deferred.add(key)
                continue
            except (OSError, sqlite3.Error):
                self.service._fatal()
                return False
            question = " ".join(dialog.windowTitle().split())
            dialog.deleteLater()
            self.notes[key] = self._notify(task, key, question)
        return True

    def _notify(self, task, key, question):
        """Tell you a question waits for you, as Settings → Notifications
        says; with agent notifications off (or none shown), still a note in
        the corner of the window you used last. Clicking it opens the
        question. What was shown, else 0."""
        from browser.agents.access.tab_control import agent_label, capital
        from browser.i18n import fill, tr

        name = agent_label(self.registry, task.task_id)
        if name == "the agent":
            name = requester(task.objective)
        summary = fill(tr("{agent} needs your approval"), agent=capital(name))
        if question and not question.endswith((".", "!", "?", "…")):
            question += "."
        body = fill(tr("{question} Click to review it."), question=question)

        def go(task_id=task.task_id, key=key):
            self.open_request(task_id, key)

        shown = note_waiting(self.registry, task.task_id, summary, body, go)
        if isinstance(shown, QObject):
            # Taken down here, when the question is answered or shown.
            shown.approval = key
        return shown

    def _unnote(self, key):
        """Take down what told you of a question (a note, a notification)."""
        take_down(self.registry, self.notes.pop(key, None))

    def open_request(self, task_id, key=None, *, bring=True):
        """You chose to answer a chat's question (its notification, Review
        above its chat): the question opens beside your page and takes the
        keyboard; bring: its chat comes up too. key: that question, else the
        chat's first. False when the chat has none waiting."""
        dialog = self.dialog
        if dialog is not None and not sip.isdeleted(dialog):
            shown = getattr(self, "dialog_item", None)
            if (
                shown is not None
                and shown[0] == task_id
                and key in (None, dialog.request_key)
            ):
                # Already open: in front.
                host = dialog.presentation_host()
                if host is not None:
                    host.show()
                    host.raise_()
                    host.activateWindow()
                return True
        keys = self.asked.get(task_id, [])
        if key is None:
            key = next(reversed(keys), None)
        if key is None or key not in keys:
            return False
        self.chosen.add(key)
        self.deferred.discard(key)
        if bring:
            from browser.window.agent_chat_part import bring_up_chat

            bring_up_chat(self.registry, task_id)
        self.schedule()
        return True

    def request_key(self, task, item):
        from browser.agents.connectors.connector_reviews import AppReview
        from browser.agents.pages.live_control import ControlRequest
        from browser.agents.pages.reading_access import ReadingRequest
        from browser.agents.pages.tab_reading import TabReadRequest
        from browser.agents.pages.vault_signin import SigninRequest
        from browser.agents.panels.data_panels import PanelReceipt
        from browser.agents.proposals.creation_proposals import CreationProposal
        from browser.agents.proposals.customization_changes import ChangeRequest
        from browser.agents.proposals.customization_proposals import (
            CustomizationProposal,
        )
        from browser.agents.proposals.layout_proposals import LayoutProposal
        from browser.agents.proposals.recipe_proposals import RecipeProposal
        from browser.agents.proposals.routine_proposals import RoutineProposal
        from browser.agents.proposals.settings_proposals import SettingsProposal
        from browser.agents.proposals.start_page_proposals import PageProposal
        from browser.agents.proposals.watch_proposals import WatchProposal
        from browser.agents.workers.worker_store import WorkerReceipt

        return (
            item.request_key
            if isinstance(
                item,
                (
                    AppReview,
                    ControlRequest,
                    WorkerReceipt,
                    RecipeProposal,
                    LayoutProposal,
                    PanelReceipt,
                    PageProposal,
                    CustomizationProposal,
                    WatchProposal,
                    RoutineProposal,
                    ReadingRequest,
                    TabReadRequest,
                    ChangeRequest,
                    SigninRequest,
                    SettingsProposal,
                    CreationProposal,
                ),
            )
            else item.grant_id
            if item
            else "recovery:" + task.task_id
        )

    def step_aside(self, dialog):
        """You opened a prompt of your own (Give tab control…) while an
        agent's question is up: the question steps aside until yours closes,
        then comes back as it was, so one prompt shows at a time."""
        asked = self.dialog
        host = (
            asked.presentation_host()
            if asked is not None and not sip.isdeleted(asked)
            else None
        )
        if host is None or not host.isVisible():
            return
        host.hide()

        def back(_=None):
            if not sip.isdeleted(host) and not host.closed:
                host.show()
                host.raise_()

        dialog.finished.connect(back)

    def _decline(self, dialog, task_id, grant):
        """Answer No to a request without asking."""
        from browser.agents.proposals.layout_proposals import LayoutProposal

        if grant is None:
            self.service.deny_recovery(task_id)
        elif isinstance(grant, LayoutProposal):
            self.service.layouts.resolve(task_id, grant.request_id, approve=False)
        elif hasattr(dialog, "decline"):
            dialog.decline()
        elif hasattr(dialog, "decide"):
            dialog.decide(False)
        else:
            dialog.reject()

    def _finished(self, result, grant_id):
        # Closing/Escape leaves a request pending in the management dialog.
        if result == QDialog.DialogCode.Rejected:
            self.deferred.add(grant_id)
        self.chosen.discard(grant_id)
        self.dialog = None
        self.schedule()


def _private(window):
    """Whether a window is a private one (where agents are off)."""
    manager = getattr(window, "profile_manager", None)
    return bool(manager is not None and manager.is_private())
