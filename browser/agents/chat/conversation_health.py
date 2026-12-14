"""Presentation-only connection facts and maintained, value-free diagnostics."""

import json
import time

from browser.agents.gateway.agent_tools import TOOLS
from browser.agents.tasks.task_store import ACTIVE_STATUSES

_COMMANDS = {tool.command for tool in TOOLS}
_GUIDANCE = {
    "control_unsupported": (
        "Unsupported control action",
        "Inspect the control's available operations and constraints. A new grant cannot add an unsupported action; approved screenshot/computer input may help.",
        "receipts",
    ),
    "target_not_editable": (
        "Control is not editable",
        "The control is disabled, readonly, hidden or changed. Inspect the current page before another attempt.",
        "receipts",
    ),
    "focus_unavailable": (
        "Input focus changed",
        "The website refused or redirected focus. Inspect the intended control and current page before retrying.",
        "receipts",
    ),
    "approval_required": (
        "Access needs approval",
        "Review Permissions, then let the agent check its approved grant.",
        "permissions",
    ),
    "invalid_scope": (
        "Invalid permission request",
        "The agent must correct its permission fields using task capabilities. Discovery does not need a grant.",
        "permissions",
    ),
    "action_out_of_scope": (
        "Action outside approved access",
        "The agent tried something you haven't allowed. If you chose to press "
        "buttons and send forms yourself, it should point you to the button "
        "instead; otherwise it can ask for the missing permission.",
        "permissions",
    ),
    "origin_out_of_scope": (
        "Site outside approved access",
        "The agent needs approval for this exact site's origin.",
        "permissions",
    ),
    "private_address_out_of_scope": (
        "Site name points at your own network",
        "The site's name resolves to this computer or your network, so the "
        "agent's page was refused. Approve that address itself, or list the "
        "name in steed:config (agent_local_names), if you meant it.",
        "permissions",
    ),
    "profile_out_of_scope": (
        "Profile outside approved access",
        "Use the profile selected in the approved grant.",
        "permissions",
    ),
    "live_tab_not_shared": (
        "Tabs have not been shared",
        "Use Give tab control to choose the tabs this agent may adopt.",
        "permissions",
    ),
    "user_control_active": (
        "You have tab control",
        "Return control when you want the agent to continue using that tab.",
        "permissions",
    ),
    "expired": (
        "Permission expired",
        "Continue in a new task with a suitable reviewed duration. Check earlier effects before continuing.",
        "permissions",
    ),
    "operation_budget_exhausted": (
        "Operation limit reached",
        "Continue in a new task with a suitable reviewed limit. Completed actions must not be repeated.",
        "permissions",
    ),
    "request_budget_exhausted": (
        "Request limit reached",
        "Continue in a new task with a suitable reviewed limit. Completed actions must not be repeated.",
        "permissions",
    ),
    "task_inactive": (
        "Task has ended",
        "Prepare a continuation for a new chat or another connected agent. Old permissions stay ended.",
        "receipts",
    ),
    "native_input_timeout": (
        "Input outcome is uncertain",
        "Check the website before another attempt; the input may already have reached it.",
        "receipts",
    ),
    "native_input_unavailable": (
        "Input could not be confirmed",
        "Check a fresh screenshot before trying again; part of the action may have reached the site.",
        "receipts",
    ),
    "capture_unavailable": (
        "Screenshot unavailable",
        "Show the task page and close its Developer tools, then ask for a fresh capture. This is not a denied permission.",
        "receipts",
    ),
    "native_frontend_unavailable": (
        "Browser integration unavailable",
        "Show the page, close Developer tools and check engine capabilities. A new grant will not repair an engine failure.",
        "receipts",
    ),
    "native_frontend_in_use": (
        "Developer tools is using the page bridge",
        "Close Developer tools on that tab before requesting screenshots or native input.",
        "receipts",
    ),
    "stale_capture": (
        "Screenshot is out of date",
        "The agent needs a fresh capture before another computer action.",
        "receipts",
    ),
    "stale_snapshot": (
        "Page controls changed",
        "The agent needs a fresh inspection and new control references.",
        "receipts",
    ),
    "session_not_owned": (
        "Page session is no longer available",
        "The page was closed, returned or replaced. Inspect available tabs or open a new approved session.",
        "permissions",
    ),
    "page_not_ready": (
        "Page is not ready",
        "Check whether the site loaded, then wait or reload before inspecting its controls.",
        "receipts",
    ),
    "visible_view_required": (
        "Page must be visible",
        "The agent can't see a tab of yours that is behind another one; go back "
        "to that tab when you want it to carry on by sight.",
        "receipts",
    ),
    "invalid_request": (
        "Invalid tool request",
        "The agent must use the published tool schema. Task identity is supplied by its connection.",
        "permissions",
    ),
    # Nothing happened and nothing needs checking: no button but Dismiss.
    "steed_page": (
        "Agents can't read Steed's own pages",
        "Switch to the website you want it to read, then ask again. Nothing "
        "was changed.",
        None,
    ),
    "no_web_page": (
        "Agents can only read websites",
        "This tab isn't a web page. Switch to the one you want it to read, then "
        "ask again. Nothing was changed.",
        None,
    ),
    "private_tab_not_shareable": (
        "Incognito tabs stay private",
        "Agents can't read or use incognito tabs. Nothing was changed.",
        None,
    ),
    "agents_paused": (
        "Agents are paused",
        "Nothing an agent asks Steed to do runs until you resume agents.",
        None,
    ),
    "no_shareable_tabs": (
        "No website tab to hand over",
        "Steed's own pages (New Tab, Settings, Memory…) can't be handed to an "
        "agent. Open the website, then ask again. Nothing was changed.",
        None,
    ),
    "other_profile": (
        "This chat belongs to another profile",
        "To hand it tabs, switch to a window of the profile it started in, then "
        "ask again. Nothing was changed.",
        None,
    ),
    "access_blocked": (
        "Your Agent permissions don't allow this",
        "You set this to Never. Change it in Agent permissions if you want "
        "agents to do it. Nothing was changed.",
        None,
    ),
}
# What the agent was trying to do, in words, by the tool it called (any
# other refusal names this): "Steed didn't let the agent use your tabs".
_DOING = {
    "browser.request_control": "use your tabs",
    "browser.tabs": "use your tabs",
    "session.adopt": "use your tab",
    "browser.read_tab": "read your tab",
    "grant.request": "open a site",
    "session.open": "open a page",
    "session.navigate": "go to a page",
    "signin.request": "sign in for you",
    "reading.search": "search what you've read",
    "worker.run": "run code",
}
_DOING_BY_PREFIX = (
    ("page.", "work on a page"),
    ("session.", "work on a page"),
    ("app.", "use one of your apps"),
    ("library.", "use your files"),
    ("workspace.", "use its files"),
    ("artifact.", "use its files"),
)


def doing(command):
    """What a tool does, in a few plain words."""
    if command in _DOING:
        return _DOING[command]
    return next(
        (words for prefix, words in _DOING_BY_PREFIX if command.startswith(prefix)),
        "do one thing it asked",
    )


# A reply stopped for asking the same thing again and again (the runaway
# guard): what it kept asking for, in words.
_KEPT_ASKING = {
    "action_out_of_scope": "to {doing} without the permission for it",
    "origin_out_of_scope": "to {doing} on a site it wasn't given",
    "invalid_scope": "access asked for in a way Steed can't grant",
    "invalid_request": "a request Steed couldn't make sense of",
    "invalid_app_scope": "an app tool that isn't set up",
    "access_blocked": "something your Agent permissions don't allow",
    "session_not_owned": "a page it no longer has",
    "approval_required": "to {doing} without asking you first",
    "agents_paused": "to {doing} while agents are paused",
    "user_control_active": "to {doing} while you have the tab",
}


def runaway_line(name, command, code):
    """The chat's line for a reply Steed stopped: "Codex kept asking for
    something Steed can't give (to work on a page without the permission for
    it), so Steed stopped its reply." """
    why = _KEPT_ASKING.get(code, "to {doing}").format(doing=doing(command))
    return (
        f"{name} kept asking for something Steed can't give ({why}), so Steed "
        "stopped its reply. Ask again, or say what to do instead."
    )


# Any other refusal: what is known for sure, calmly; for an app, where to see
# whether a change went through (no "Receipts" jargon).
_UNKNOWN = (
    "Steed didn't let the agent {doing}",
    "It was told why and can try another way. Nothing else is needed from you.",
    None,
)
_UNKNOWN_APP = (
    "Steed didn't let the agent {doing}",
    "It was told why and can try another way. If it was sending or changing "
    "something in one of your apps, See what it did shows whether it went "
    "through.",
    "receipts",
)


# Refusals the agent recovers from by itself (it looks at the page again or
# fixes its own request): nothing for you to do, so no card for them.
AGENT_RECOVERS = frozenset(
    {
        "stale_snapshot",
        "stale_capture",
        "page_not_ready",
        "invalid_request",
        "invalid_scope",
        "control_unsupported",
        "target_not_editable",
        "focus_unavailable",
        "value_format",
        # It holds the person's tabs and is told to work in them.
        "tabs_in_hand",
        # Its own wrong call: a page by an address this chat never had, or
        # one no longer open. It is told why and reads the tab instead.
        "page_not_shared",
        "page_not_open",
    }
)


# A tab you handed over is yours again: why, in plain words (the chat's panel
# says so, whatever ended it; round 8's banner went without a word).
AGAIN = " Give tab control… hands it over again."
GONE = "The agent no longer has your tab"
RETURNED = {
    "taken_back": ("Your tab is yours again", "You took it back." + AGAIN),
    "agent": ("The agent gave your tab back", "It finished with it." + AGAIN),
    "closed": (GONE, "The tab was closed."),
    "left_site": (
        GONE,
        "The tab went to a site it wasn't given, so it's yours again." + AGAIN,
    ),
    "paused": ("Your tabs are yours again", "Agents are paused: every tab came back."),
    "replaced": (
        GONE,
        "It was given other access, which ended its use of your tab." + AGAIN,
    ),
    "expired": (GONE, "Its time with your tab ran out." + AGAIN),
    "disconnected": (GONE, "The agent disconnected." + AGAIN),
    "revoked": (GONE, "You took back its access."),
    "operation_budget_exhausted": (
        GONE,
        "It used all the actions it was given for your tab." + AGAIN,
    ),
    "request_budget_exhausted": (
        GONE,
        "Your tab loaded more than it was given for it." + AGAIN,
    ),
}


def latest_failure(store, task_id, dismissed=0):
    """Read only bounded journal metadata; never expose exception/request values.

    Only a refusal you can do something about is reported; the newest one
    the agent recovers from by itself hides any card. A tab you handed over
    coming back to you is said too, with why."""
    row = store._db.execute(
        "SELECT sequence, kind, payload FROM events WHERE task_id=? AND sequence>? "
        "AND kind IN ('client.rejected','permission.denied','session.live_returned') "
        "ORDER BY sequence DESC LIMIT 1",
        (task_id, dismissed),
    ).fetchone()
    if row is None:
        return None
    payload = json.loads(row["payload"])
    if row["kind"] == "session.live_returned":
        said = RETURNED.get(payload.get("reason"))
        if said is None:
            return None
        return {
            "sequence": row["sequence"],
            "code": "tab_returned",
            "command": "Tab control",
            "title": said[0],
            "guidance": said[1],
            "action": None,
        }
    code = payload.get("code")
    command = payload.get("command")
    if not isinstance(code, str) or not isinstance(command, str):
        return None
    if code in AGENT_RECOVERS:
        return None
    title, guidance, action = _GUIDANCE.get(
        code, _UNKNOWN_APP if command.startswith("app.") else _UNKNOWN
    )
    title = title.format(doing=doing(command))
    return {
        "sequence": row["sequence"],
        "code": code if code in _GUIDANCE else "operation_failed",
        "command": command if command in _COMMANDS else "Agent operation",
        "title": title,
        "guidance": guidance,
        "action": action,
    }


def connection_state(status, connected, report, resume_until=None):
    if report and report["state"] == "connecting":
        return {"state": "connecting", "label": "Connecting", "tone": "neutral"}
    if connected and status in ACTIVE_STATUSES:
        return {"state": "connected", "label": "Connected", "tone": "success"}
    if status in ACTIVE_STATUSES and resume_until is not None:
        return {
            "state": "reconnecting",
            "label": "Waiting to reconnect until "
            + time.strftime("%H:%M", time.localtime(resume_until)),
            "tone": "warning",
        }
    if status in ACTIVE_STATUSES:
        return {"state": "disconnected", "label": "Disconnected", "tone": "warning"}
    return {"state": "ended", "label": "Task ended", "tone": "neutral"}


def delivery_label(message, read_sequence, *, active, provider=None, task_id=None):
    if message["role"] != "user":
        return ""
    if message["sequence"] <= read_sequence:
        return "Read by agent"
    if not active:
        return "Not read by agent"
    if provider is not None and hasattr(provider, "delivery"):
        label = provider.delivery(task_id, message["message_id"])
        if label:
            return label
    return "Waiting to be read"
