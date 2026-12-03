"""Each chat's grants: several at once, each as narrow as what was asked.

Round 15. A chat used to hold one approved grant, so an agent holding your
tab had to give it back to read another site (the "stops using your tab"
popup, rounds 12-13). Now a chat holds several grants side by side, each
with its own sites, kind, actions and limits, and each revoked on its own:

- kinds: "tabs" (the tabs you handed over, one grant for them all), "profile"
  (pages in your signed-in profile the agent opens itself) and "private" (a
  private window, and the chat's files, apps and code);
- a request of the same kind for the same sites widens that grant (its pages
  go on under the wider scope, with fresh time); any other request adds a
  grant of its own, so no grant reaches beyond what was asked;
- an action uses the narrowest grant that covers it (a page, the grant it
  was opened under);
- a chat holds at most MAX_CHAT_GRANTS of them (the tabs you handed over
  aside): each keeps pages of its own open, which use memory.
"""

from collections.abc import MutableMapping
from dataclasses import replace
from datetime import datetime, timezone
from urllib.parse import urlsplit

TABS = "tabs"
PROFILE = "profile"
PRIVATE = "private"
KINDS = (PRIVATE, PROFILE, TABS)
# Grants one chat holds at once, besides the tabs you handed over.
MAX_CHAT_GRANTS = 6


def grant_slot(profile):
    """The kind of grant a profile selector asks for, unless it comes from
    handing tabs over: "private" or "profile" (your signed-in profile)."""
    return PRIVATE if profile == "private" else PROFILE


def site_key(scope):
    """What "the same sites" means for widening: the profile, the exact
    origins and whether they may reach your own network."""
    return (scope.profile, tuple(scope.origins), scope.allow_private_network)


def covers(held, asked):
    """Whether a grant's scope already allows everything asked (same sites,
    the actions, files and app tools asked, limits at least as high)."""
    return (
        site_key(held) == site_key(asked)
        and set(asked.actions) <= set(held.actions)
        and set(asked.download_destinations) <= set(held.download_destinations)
        and set(asked.upload_sources) <= set(held.upload_sources)
        and set(asked.upload_origins) <= set(held.upload_origins)
        and set(asked.connector_permissions) <= set(held.connector_permissions)
        and all(
            getattr(asked, name) <= getattr(held, name)
            for name in (
                "max_operations",
                "max_requests",
                "max_sessions",
                "max_download_bytes",
                "max_upload_bytes",
            )
        )
    )


def widened(held, asked):
    """One scope with all of both, for the same sites: what approving a
    request that widens a grant gives (TaskScope objects)."""
    return replace(
        held,
        actions=tuple(sorted(set(held.actions) | set(asked.actions))),
        download_destinations=tuple(
            sorted(set(held.download_destinations) | set(asked.download_destinations))
        ),
        upload_sources=tuple(
            sorted(set(held.upload_sources) | set(asked.upload_sources))
        ),
        upload_origins=tuple(
            sorted(set(held.upload_origins) | set(asked.upload_origins))
        ),
        connector_permissions=tuple(
            sorted(
                set(held.connector_permissions) | set(asked.connector_permissions),
                key=repr,
            )
        ),
        **{
            name: max(getattr(held, name), getattr(asked, name))
            for name in (
                "duration_seconds",
                "max_operations",
                "max_requests",
                "max_sessions",
                "max_download_bytes",
                "max_upload_bytes",
            )
        },
    )


def narrowness(scope):
    """Sort key: the narrowest grant first (fewest sites, then actions,
    then app tools, without your network, then the smallest budget)."""
    return (
        len(scope.origins),
        len(scope.actions),
        len(scope.connector_permissions),
        scope.allow_private_network,
        scope.max_operations,
    )


class ChatGrants(MutableMapping):
    """Each chat's live grants, task_id -> [(grant_id, LiveGrant)] in the
    order they were approved, with each one's kind.

    As a mapping it gives a chat's main grant, (grant_id, LiveGrant): its
    latest private one (its files, apps and code belong there), else its
    latest. Code about a page or a tab asks for that page's grant
    (TaskServices.session_grant) or the tabs' (slot(task, TABS))."""

    def __init__(self):
        self._held = {}
        self._kinds = {}

    def __getitem__(self, task_id):
        held = self._held[task_id]
        private = [e for e in held if self._kinds.get(e[0]) == PRIVATE]
        return (private or held)[-1]

    def __setitem__(self, task_id, value):
        grant_id, grant = value
        held = self._held.setdefault(task_id, [])
        for index, entry in enumerate(held):
            if entry[0] == grant_id:
                held[index] = (grant_id, grant)
                return
        self.add(task_id, grant_id, grant, grant_slot(grant.scope.profile))

    def __delitem__(self, task_id):
        for grant_id, _ in self._held.pop(task_id):
            self._kinds.pop(grant_id, None)

    def __iter__(self):
        return iter(list(self._held))

    def __len__(self):
        return len(self._held)

    def add(self, task_id, grant_id, grant, kind):
        self._held.setdefault(task_id, []).append((grant_id, grant))
        self._kinds[grant_id] = kind

    def kind(self, grant_id):
        return self._kinds.get(grant_id, PRIVATE)

    def rekey(self, task_id, old_id, new_id):
        """A widened grant goes on under its new approval's ID."""
        held = self._held.get(task_id, [])
        for index, (grant_id, grant) in enumerate(held):
            if grant_id == old_id:
                held[index] = (new_id, grant)
                self._kinds[new_id] = self._kinds.pop(old_id, PRIVATE)
                return

    def slot(self, task_id, kind):
        """The chat's latest grant of a kind, (grant_id, LiveGrant), or None."""
        found = self.of_kind(task_id, kind)
        return found[-1] if found else None

    def of_kind(self, task_id, kind):
        return [e for e in self.all(task_id) if self._kinds.get(e[0]) == kind]

    def all(self, task_id):
        """Every live grant of a chat, oldest first."""
        return list(self._held.get(task_id, []))

    def find(self, task_id, grant_id):
        """The chat's live grant with this ID, or None."""
        return next((e for e in self.all(task_id) if e[0] == grant_id), None)

    def remove(self, task_id, grant_id):
        """Forget one live grant of a chat; returns it, or None."""
        held = self._held.get(task_id, [])
        for index, entry in enumerate(held):
            if entry[0] == grant_id:
                del held[index]
                self._kinds.pop(grant_id, None)
                if not held:
                    del self._held[task_id]
                return entry
        return None

    def pop_all(self, task_id):
        """Forget every live grant of a chat; returns them."""
        held = self._held.pop(task_id, [])
        for grant_id, _ in held:
            self._kinds.pop(grant_id, None)
        return held

    def every(self):
        """(task_id, grant_id, LiveGrant) for every chat's every grant."""
        return [
            (task_id, grant_id, grant)
            for task_id in list(self._held)
            for grant_id, grant in self.all(task_id)
        ]


# ----- In plain words ----------------------------------------------------------


def sites_words(origins, most=3):
    """ "wikipedia.org", "rei.com and gearjunkie.com", "a.com, b.com and 2 more"."""
    hosts = []
    for origin in origins:
        host = (urlsplit(origin).hostname or origin).removeprefix("www.")
        if host not in hosts:
            hosts.append(host)
    if len(hosts) > most:
        return ", ".join(hosts[:most]) + f" and {len(hosts) - most} more"
    if len(hosts) > 1:
        return ", ".join(hosts[:-1]) + " and " + hosts[-1]
    return hosts[0] if hosts else ""


def grant_words(scope, kind, name="The agent"):
    """A grant in one plain sentence: "Codex may read wikipedia.org in a
    private window". scope: the grant's scope (a dict, as the store keeps
    it, or a TaskScope)."""
    get = (
        scope.get
        if isinstance(scope, dict)
        else lambda key, d=None: getattr(scope, key, d)
    )
    actions = set(get("actions", ()) or ())
    sites = sites_words(get("origins", ()) or ())
    profile = str(get("profile", "private") or "private")
    if sites:
        if kind == TABS:
            verb = "use your tabs on"
        elif "submit" in actions or "computer" in actions:
            verb = "send forms on"
        elif "edit" in actions:
            verb = "fill in forms on"
        elif "read" in actions:
            verb = "read"
        else:
            verb = "open"
        where = (
            " in a private window"
            if profile == "private"
            else ""
            if kind == TABS
            else f" with your sign-ins ({profile.removeprefix('existing:')})"
        )
        if kind == TABS and not ({"submit", "computer"} & actions):
            where = " (you press buttons and send forms)"
        return f"{name} may {verb} {sites}{where}"
    things = []
    if get("connector_permissions"):
        things.append("use the app tools you allowed")
    if "workspace" in actions:
        things.append("work with files for this chat")
    if "artifact" in actions:
        things.append("save notes and drafts")
    if "worker" in actions:
        things.append("ask to run its own code")
    if "download" in actions:
        things.append("save the downloads you allowed")
    if not things:
        things.append("use what this chat was given")
    # In your signed-in profile: which one (the chat's grant stays there).
    where = (
        ""
        if profile == "private"
        else f" in your {profile.removeprefix('existing:')} profile"
    )
    if len(things) > 1:
        return f"{name} may " + ", ".join(things[:-1]) + " and " + things[-1] + where
    return f"{name} may {things[0]}{where}"


def time_left(expires_at, now=None):
    """ "10 min left", "1 h 5 min left", "less than a minute left", or ""."""
    try:
        end = datetime.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return ""
    now = now or datetime.now(timezone.utc)
    seconds = (end - now).total_seconds()
    if seconds <= 0:
        return "time's up"
    if seconds < 60:
        return "less than a minute left"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min left"
    return f"{minutes // 60} h {minutes % 60} min left"
