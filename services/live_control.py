"""Explicit live-tab takeover requests pinned to the user's selected window."""

import weakref
from dataclasses import dataclass, field

from PyQt6 import sip
from PyQt6.QtCore import QUrl

from services.agent_errors import AgentRequestError
from services.task_policy import origin_url


def view_origin(view):
    return origin_url(
        view.url()
        .adjusted(
            QUrl.UrlFormattingOption.RemovePath
            | QUrl.UrlFormattingOption.RemoveQuery
            | QUrl.UrlFormattingOption.RemoveFragment
            | QUrl.UrlFormattingOption.RemoveUserInfo
        )
        .toString()
    )


@dataclass
class ControlRequest:
    task_id: str
    request_id: str
    selection: str
    profile: str
    window: object = field(repr=False)
    views: tuple = field(repr=False)
    origins: tuple = field(repr=False)
    state: str = "requested"
    grant_id: str = ""

    @property
    def request_key(self):
        return "control:" + self.task_id + ":" + self.request_id

    def payload(self):
        return {
            "request_id": self.request_id,
            "state": self.state,
            "selection": self.selection,
            "grant_id": self.grant_id,
        }


def already_yours(service, task_id, views):
    """Whether you already handed every one of these tabs to this task."""
    held = service.live_tabs.controlled(task_id)
    return bool(views) and all(any(v is h for h in held) for v in views)


def presses_buttons(service, task_id):
    """Whether this task's tabs let it press buttons and send forms."""
    live = service._grants.get(task_id)
    return live is not None and "submit" in live[1].scope.actions


def chat_profile(service, task_id):
    """The profile a chat belongs to (recorded when it started in a
    profile's window), or None (an outside agent's task)."""
    lookup = getattr(service.store, "chat_profile", None)
    if lookup is not None:
        return lookup(task_id)
    found = service.store.recent_events(task_id, limit=1, kinds=("chat.profile",))
    return found[-1].payload.get("profile") if found else None


def request(service, task_id, request_id, selection="current_tab"):
    service._active(task_id)
    if (
        not isinstance(request_id, str)
        or not request_id.isascii()
        or not 1 <= len(request_id) <= 64
        or not all(c.isalnum() or c in "_-" for c in request_id)
    ):
        raise AgentRequestError(
            "invalid_request_id",
            "Use a stable request_id with up to 64 letters, digits, underscores or hyphens.",
        )
    if selection not in ("current_tab", "profile_tabs"):
        raise AgentRequestError(
            "invalid_tab_selection", "Choose current_tab or profile_tabs."
        )
    key = (task_id, request_id)
    if key in service.control_requests:
        record = service.control_requests[key]
        if record.selection != selection:
            raise AgentRequestError(
                "request_id_conflict",
                "This request_id already names a different selection.",
            )
        return service._control_status(task_id, request_id)
    if service.profiles is None:
        raise AgentRequestError(
            "browser_unavailable",
            "Live takeover needs the desktop browser. Use a private task session instead.",
        )
    if any(
        owner == task_id and r.state == "requested"
        for (owner, _), r in service.control_requests.items()
    ):
        raise AgentRequestError(
            "control_request_pending",
            "Another takeover request is pending. Poll its control_status before requesting another selection.",
        )
    if sum(owner == task_id for owner, _ in service.control_requests) >= 100:
        raise AgentRequestError(
            "control_request_limit",
            "This task reached its takeover-request limit. Start a new task before requesting more handoffs.",
        )
    context = service.profiles.agent_context()
    window = next(
        (
            o.parent()
            for o in service.profiles.owners
            if getattr(o.parent(), "browser_window_id", None) == context["window_id"]
        ),
        None,
    )
    if window is None or window._closing:
        raise AgentRequestError(
            "browser_unavailable", "Open a browser window before requesting control."
        )
    profile = window.profile_manager.current_profile_name
    if profile == "search":
        raise AgentRequestError(
            "private_tab_not_shareable",
            "For isolated browsing use profile='private' and session.open(mode='live'). User incognito tabs are not implicitly shared.",
        )
    # A chat started in Work is never offered a Global window's tabs (the
    # popup would sit in front of them): it asks in its own profile's window.
    owner = chat_profile(service, task_id)
    if owner and owner != profile:
        raise AgentRequestError(
            "other_profile",
            f"This chat belongs to the {owner} profile, and the window in front "
            f"is another profile's; ask the person to switch to a {owner} "
            "window to hand you its tabs.",
        )
    if selection == "profile_tabs":
        views = [
            v
            for o in service.profiles.owners
            if o.current_profile_name == profile
            for v in o.parent().tabs
            if not getattr(v, "agent_panel", False)
            and not getattr(v, "workspace_name", None)
            and v.url().scheme() in ("http", "https")
        ]
    else:
        view = window.tabs[window.current_tab_index]
        if getattr(view, "agent_panel", False):
            view = getattr(view, "agent_source", None)
        if getattr(view, "workspace_name", None):
            view = None
        views = (
            [view]
            if view is not None and view.url().scheme() in ("http", "https")
            else []
        )
    if not 1 <= len(views) <= 10:
        raise AgentRequestError(
            "no_shareable_tabs",
            "Select a loaded HTTP(S) browsing tab, or choose a profile with one to ten website tabs.",
        )
    record = ControlRequest(
        task_id,
        request_id,
        selection,
        profile,
        weakref.ref(window),
        tuple(weakref.ref(v) for v in views),
        tuple(view_origin(v) for v in views),
    )
    service.control_requests[key] = record
    service.store.record_event(
        task_id,
        "browser.control_requested",
        {"request_id": request_id, "selection": selection},
    )
    if already_yours(service, task_id, views):
        # You handed these tabs to this conversation already: no second ask,
        # and buttons stay as you chose then.
        resolve(
            service,
            record,
            approve=True,
            send_forms=presses_buttons(service, task_id),
        )
    elif service.auto_approve_requests and not service.always_asks(task_id):
        resolve(service, record, approve=True)
    service.changed.emit()
    return record.payload()


def resolve(service, record, *, approve=False, send_forms=True):
    service._active(record.task_id)
    if record.state != "requested":
        return record.payload()
    if not approve:
        record.state = "denied"
    else:
        window = record.window()
        views = [reference() for reference in record.views]
        if (
            window is None
            or sip.isdeleted(window)
            or window._closing
            or window.profile_manager.current_profile_name != record.profile
            or any(
                v is None
                or sip.isdeleted(v)
                or v not in v.browser_window.tabs
                or v.browser_window._closing
                or getattr(v, "native_panel", None) is not None
                or v.url().scheme() not in ("http", "https")
                or v.browser_window.profile_manager.current_profile_name
                != record.profile
                for v in views
            )
            or tuple(view_origin(v) for v in views) != record.origins
        ):
            record.state = "stale"
        elif already_yours(service, record.task_id, views) and (
            send_forms == presses_buttons(service, record.task_id)
        ):
            # Already handed over as you chose now: nothing changes.
            record.grant_id = service.live_tabs.granted(record.task_id)
            record.state = "approved"
        else:
            for grant in service.store.grants(record.task_id):
                if grant.status == "requested":
                    service.deny_grant(record.task_id, grant.grant_id)
            grant = service.live_tabs.request(
                record.task_id, views, send_forms=send_forms
            )
            if grant.status == "requested":
                grant = service.approve_grant(record.task_id, grant.grant_id)
            record.grant_id = grant.grant_id
            record.state = "approved"
    service.store.record_event(
        record.task_id,
        "browser.control_resolved",
        {"request_id": record.request_id, "state": record.state},
    )
    service.changed.emit()
    return record.payload()
