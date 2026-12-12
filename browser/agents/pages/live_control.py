"""Explicit live-tab takeover requests pinned to the user's selected window."""

import weakref
from dataclasses import dataclass, field

from PyQt6 import sip
from PyQt6.QtCore import QUrl

from browser.agents.pages.live_tabs import is_website, offered_tab, website_tabs
from browser.agents.tasks.agent_errors import AgentRequestError
from browser.agents.tasks.task_policy import MAX_SHARED_TABS, origin_url
from browser.incognito import is_private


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
    # Website tabs past the safety cap, not offered (profile_tabs).
    left_out: int = 0
    # How many of the offered tabs were handed over (the person may untick some).
    shared: int = 0

    @property
    def request_key(self):
        return "control:" + self.task_id + ":" + self.request_id

    def payload(self):
        result = {
            "request_id": self.request_id,
            "state": self.state,
            "selection": self.selection,
            "grant_id": self.grant_id,
        }
        if self.state == "approved":
            result["tabs_shared"] = self.shared
            left = len(self.views) - self.shared + self.left_out
            if left:
                result["tabs_not_shared"] = left
        return result


def already_yours(service, task_id, views):
    """Whether you already handed every one of these tabs to this task."""
    held = service.live_tabs.controlled(task_id)
    return bool(views) and all(any(v is h for h in held) for v in views)


def presses_buttons(service, task_id):
    """Whether this task's tabs let it press buttons and send forms."""
    from browser.agents.access.chat_grants import TABS

    live = service._grants.slot(task_id, TABS)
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
            "Live takeover needs the desktop browser. Use a session in your own "
            "window (session.open with profile='private') instead.",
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
    if is_private(profile):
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
    left_out = 0
    if selection == "profile_tabs":
        # Every website tab of the profile (frozen and unloaded ones too),
        # the most recently used first, up to the safety cap.
        views = website_tabs(service.profiles, profile)
        left_out = max(0, len(views) - MAX_SHARED_TABS)
        views = views[:MAX_SHARED_TABS]
    else:
        # A Steed page (Memory, Settings…) or New Tab in front: the website
        # tab you had in front of you last, as Give tab control offers.
        view, _ = offered_tab(window)
        views = [view] if is_website(view) else []
    config = getattr(service.profiles, "config", None)
    if config is not None and views:
        from browser.agents.access import access_levels

        # A site you set to Never is never offered to an agent.
        allowed = [
            v
            for v in views
            if access_levels.site_rule(config, v.url().host()) != "never"
        ]
        if not allowed:
            raise service.refuse(task_id, "site_never")
        views = allowed
    if not views:
        raise AgentRequestError(
            "no_shareable_tabs",
            "The person has no website tab open in this profile: Steed's own "
            "pages (New Tab, Settings, Memory…) can't be shared. Ask them to "
            "open the website, or to attach the page to their message.",
        )
    verdict, how = (
        ("mine", "")
        if already_yours(service, task_id, views)
        else service.agent_verdict(
            task_id, hosts=[v.url().host() for v in views], reading=True, signed_in=True
        )
    )
    if verdict == "deny":
        raise service.refuse(task_id, how)
    record = ControlRequest(
        task_id,
        request_id,
        selection,
        profile,
        weakref.ref(window),
        tuple(weakref.ref(v) for v in views),
        tuple(view_origin(v) for v in views),
        left_out=left_out,
    )
    service.control_requests[key] = record
    service.store.record_event(
        task_id,
        "browser.control_requested",
        {"request_id": request_id, "selection": selection},
    )
    if verdict == "mine":
        # You handed these tabs to this conversation already: no second ask,
        # and buttons stay as you chose then.
        resolve(
            service,
            record,
            approve=True,
            send_forms=presses_buttons(service, task_id),
        )
    elif verdict == "approve":
        # YOLO, or sites you trust: it may press buttons too. Read
        # everything: it reads and fills in, and you press buttons yourself.
        resolve(service, record, approve=True, send_forms=how in ("yolo", "site"))
    service.changed.emit()
    return record.payload()


def resolve(service, record, *, approve=False, send_forms=True, chosen=None):
    """chosen: the offered tabs the person left ticked (all when None)."""
    service._active(record.task_id)
    if record.state != "requested":
        return record.payload()
    if not approve:
        record.state = "denied"
    else:
        window = record.window()
        offered = [
            (reference(), origin)
            for reference, origin in zip(record.views, record.origins, strict=True)
        ]
        if chosen is not None:
            if not chosen or any(
                not any(view is v for v, _ in offered) for view in chosen
            ):
                raise ValueError("Choose at least one tab")
            # Only the tabs the person left ticked are handed over.
            offered = [(v, o) for v, o in offered if any(v is c for c in chosen)]
        views = [view for view, _ in offered]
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
                or view_origin(v) != origin
                for v, origin in offered
            )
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
        if record.state == "approved":
            record.shared = len(views)
    service.store.record_event(
        record.task_id,
        "browser.control_resolved",
        {"request_id": record.request_id, "state": record.state},
    )
    service.changed.emit()
    return record.payload()
