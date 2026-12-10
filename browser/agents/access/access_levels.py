"""Access levels: per-capability policies for agents and local pages.

Each capability is set to "never", "ask" or "always". The presets Nothing,
Ask and Everything set every capability in an area at once; any later single
change reports the area as "custom". Policies are stored in config.json.
"""

from browser.i18n import N_

POLICIES = ("never", "ask", "always")
POLICY_LABELS = {"never": "Never", "ask": "Ask", "always": "Always"}
PRESETS = {"nothing": "never", "ask": "ask", "everything": "always"}
PRESET_LABELS = {
    "nothing": "Nothing",
    "ask": "Ask",
    "everything": "Everything",
    "custom": "Custom",
}

AGENT_CAPABILITIES = {
    "browse": {
        "label": "Read and browse pages",
        "help": "Open approved sites, read their text and structure, scroll and "
        "watch the page.",
        "actions": {"read", "navigate", "inspect", "scroll", "attach"},
    },
    "interact": {
        "label": "Type, click and submit",
        "help": "Fill fields, press buttons, submit forms and use sites with "
        "their own scripts running (live pages). Can change data on sites.",
        "actions": {"edit", "submit", "live"},
    },
    "screen": {
        "label": "Screenshots and mouse/keyboard",
        "help": "See screenshots of pages and click or type anywhere on them.",
        "actions": {"visual", "computer"},
    },
    "files": {
        "label": "Files and downloads",
        "help": "Download and upload files and keep drafts and files for the task.",
        "actions": {"download", "upload", "artifact", "workspace"},
    },
    "code": {
        "label": "Run generated code",
        "help": "Run code the agent writes in Steed's isolated local worker.",
        "actions": {"worker"},
    },
    "apps": {
        "label": "Connected apps",
        "help": "Use app connections you set up, such as reading or sending mail.",
        "actions": {"connector", "app"},
    },
    "signin": {
        "label": "Sign in with your saved passwords",
        "help": "Steed fills and submits a saved login (and its one-time code) "
        "on the site's own sign-in page. Your agent never sees the password, "
        "the code or the username.",
        "actions": set(),
    },
    "reading": {
        "label": "Search what you've read",
        "help": "Search the text of pages you read (with Remember what I read "
        "on) and get the matching pages' text.",
        "actions": set(),
    },
    "customize": {
        "label": "See and change your customizations",
        "help": "Read your own pages, automations, skills, watches, user scripts "
        "and panel apps, and propose changes to them or to your settings. You "
        "review every change before it happens.",
        "actions": set(),
    },
    "profiles": {
        "label": "Your signed-in profiles",
        "help": "Work in your own profiles, with their cookies and sign-ins, "
        "instead of a private throwaway profile.",
        "actions": set(),
    },
}

PAGE_CAPABILITIES = {
    "web": {
        "label": "Load data from the web",
        "help": "Fetch web addresses (weather, news, feeds, APIs) for widgets. "
        "Requests carry no cookies.",
    },
    "tabs": {
        "label": "See open tabs",
        "help": "List the titles and addresses of this profile's open tabs.",
    },
    "history": {
        "label": "See browsing history",
        "help": "Read this profile's recent history.",
    },
    "bookmarks": {
        "label": "See bookmarks",
        "help": "Read this profile's bookmarks.",
    },
    "steed": {
        "label": "See your watches, automations and skills",
        "help": "Read the pages you watch (with what last changed), your "
        "automations and your skills, for dashboards.",
    },
    "automation": {
        "label": "Run your skills and automations, open tabs and notify you",
        "help": "Start a skill or an automation you made, open a web page in a new "
        "tab, or show a desktop notification. Anything an agent then does "
        "still asks you as usual.",
    },
}

AREAS = {
    "agents": ("agent_access", AGENT_CAPABILITIES, "ask"),
    "pages": ("page_access", PAGE_CAPABILITIES, "never"),
}


def _area(area):
    if area not in AREAS:
        raise ValueError("Unknown access area.")
    return AREAS[area]


def values(config, area):
    """Effective policy per capability; invalid stored values fall back."""
    key, capabilities, default = _area(area)
    stored = config.get(key, {})
    stored = stored if isinstance(stored, dict) else {}
    return {
        name: stored.get(name) if stored.get(name) in POLICIES else default
        for name in capabilities
    }


def preset_of(config, area):
    current = set(values(config, area).values())
    for name, policy in PRESETS.items():
        if current == {policy}:
            return name
    return "custom"


def apply_preset(config, area, preset):
    if preset not in PRESETS:
        raise ValueError("Choose Nothing, Ask or Everything.")
    key, capabilities, _ = _area(area)
    config.set(key, {name: PRESETS[preset] for name in capabilities})


def set_policy(config, area, capability, policy):
    key, capabilities, _ = _area(area)
    if capability not in capabilities:
        raise ValueError("Unknown capability.")
    if policy not in POLICIES:
        raise ValueError("Choose Never, Ask or Always.")
    config.set(key, {**values(config, area), capability: policy})


# How much agents ask first: one choice for all of them (Settings → Agents,
# Agent permissions). The capabilities above say Never for what agents may
# never do; this says what they may do without a popup. A site's own rule
# (below) goes before it, and a capability set to Never stays off in every
# mode.
MODE_KEY = "agent_mode"
MODES = {
    "ask": (N_("Always ask"), N_("A popup before every site, tab, button and form.")),
    "public": (
        N_("Read public sites"),
        N_(
            "Reading public sites in an agent's own window doesn't ask; your "
            "tabs, buttons and forms ask."
        ),
    ),
    "read": (
        N_("Read everything"),
        N_(
            "Reading doesn't ask, your open tabs too; buttons, forms, sign-ins and "
            "downloads ask."
        ),
    ),
    "yolo": (
        "YOLO",
        N_(
            "Nothing asks. The tab banner with Take back tab stays; saved passwords "
            "are never handed over."
        ),
    ),
}
DEFAULT_MODE = "public"
# Round 8's choice, read once: "Ask every time" is Always ask now.
LEGACY_KEY = "agent_public_sites"


def agent_mode(config):
    """ "ask", "public" (the default), "read" or "yolo"."""
    if config is None:
        return DEFAULT_MODE
    value = config.get(MODE_KEY, None)
    if value in MODES:
        return value
    return "ask" if config.get(LEGACY_KEY, None) == "ask" else DEFAULT_MODE


def set_agent_mode(config, mode):
    if mode not in MODES:
        raise ValueError(
            "Choose Always ask, Read public sites, Read everything or YOLO."
        )
    config.set(MODE_KEY, mode)


def mode_summary(config):
    """What the chosen mode means, in one line: "Read public sites: …"."""
    label, text = MODES[agent_mode(config)]
    return f"{label}: {text}"


# A site's own rule, over the mode: "ask" (a popup every time, even in
# YOLO), "allow" (trusted: no popup, even in Always ask) or "never" (agents
# can't open or read it, in any mode). A site is a host and its subdomains
# ("example.com"), or a word in the host ("*bank*").
SITES_KEY = "agent_sites"
SITE_RULES = {
    "mode": "Follow the mode",
    "ask": "Ask every time",
    "allow": "Don't ask",
    "never": "Never",
}
# Where a wrong click costs most, asked about until you remove them: banking,
# payments, health, email, passwords and accounts (the words Steed already
# keeps such pages out of history topics and describe-it search with).
STARTER_SITES = (
    "*bank*",
    "*paypal*",
    "*health*",
    "*medical*",
    "*patient*",
    "*doctor*",
    "*clinic*",
    "*tax*",
    "*payroll*",
    "*login*",
    "*signin*",
    "*account*",
    "*password*",
    "stripe.com",
    "venmo.com",
    "wise.com",
    "revolut.com",
    "klarna.com",
    "mail.google.com",
    "outlook.live.com",
    "outlook.office.com",
    "mail.yahoo.com",
    "proton.me",
    "1password.com",
    "bitwarden.com",
    "lastpass.com",
    "dashlane.com",
)


def clean_site(text):
    """A site as typed ("https://www.Example.com/x", "*bank*") as stored, or
    raise ValueError."""
    if not isinstance(text, str):
        raise ValueError("Type a site, such as example.com.")
    site = text.strip().lower()
    if site.startswith("*") and site.endswith("*") and len(site) > 2:
        word = site.strip("*")
        if word.replace("-", "").isalnum():
            return f"*{word}*"
        raise ValueError("A word in a site's name has only letters and digits.")
    if "://" in site:
        site = site.split("://", 1)[1]
    site = site.split("/", 1)[0].split(":", 1)[0].removeprefix("www.")
    if (
        not site
        or len(site) > 253
        or "." not in site
        or not all(part and part.replace("-", "").isalnum() for part in site.split("."))
    ):
        raise ValueError("Type a site, such as example.com.")
    return site


def site_rules(config):
    """[{"site", "rule", "starter"}]: yours, then the starter list's (until
    you change the list, the starter list alone)."""
    stored = config.get(SITES_KEY, None) if config is not None else None
    if not isinstance(stored, list):
        return [{"site": s, "rule": "ask", "starter": True} for s in STARTER_SITES]
    rules = []
    for entry in stored:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("site"), str)
            and entry.get("rule") in SITE_RULES
        ):
            rules.append(
                {
                    "site": entry["site"],
                    "rule": entry["rule"],
                    "starter": entry.get("starter") is True,
                }
            )
    return rules


def set_site_rule(config, site, rule):
    """Add or change a site's rule ("ask", "allow", "never", or "mode": it
    follows the mode, whatever a word on the list says)."""
    if rule not in SITE_RULES:
        raise ValueError("Choose Follow the mode, Ask every time, Don't ask or Never.")
    site = clean_site(site)
    rules = [r for r in site_rules(config) if r["site"] != site]
    config.set(SITES_KEY, [{"site": site, "rule": rule, "starter": False}, *rules])


def remove_site(config, site):
    config.set(SITES_KEY, [r for r in site_rules(config) if r["site"] != site])


def clear_starters(config):
    """Remove the starter list's sites, keeping your own."""
    config.set(SITES_KEY, [r for r in site_rules(config) if not r["starter"]])


def _matches(site, host):
    if site.startswith("*"):
        return site.strip("*") in host
    return host == site or host.endswith("." + site)


def site_entry(config, host):
    """The list entry deciding a host ({"site", "rule", "starter"}), or None.
    Your own exact site goes before a word from the list; a longer site
    before a shorter one."""
    host = (host or "").lower().rstrip(".").removeprefix("www.")
    found = [r for r in site_rules(config) if host and _matches(r["site"], host)]
    if not found:
        return None
    return max(found, key=lambda r: (not r["site"].startswith("*"), len(r["site"])))


def site_rule(config, host):
    """The rule for a host, or None (the mode decides)."""
    entry = site_entry(config, host)
    return None if entry is None or entry["rule"] == "mode" else entry["rule"]


def sites_rule(config, hosts):
    """The rule for a request touching these hosts: "never" if any is,
    then "ask" if any is, "allow" only when every one is, else None."""
    rules = [site_rule(config, host) for host in hosts]
    if "never" in rules:
        return "never"
    if "ask" in rules:
        return "ask"
    if rules and all(rule == "allow" for rule in rules):
        return "allow"
    return None


# Codex and Claude Code search the web with their own tools, outside Steed
# (on by default). Off: the agents Steed starts don't get those tools, so
# they look things up through Steed, which follows the setting above.
OWN_SEARCH_KEY = "agent_own_web_search"
OWN_SEARCH = {
    "on": "On: their own search",
    "off": "Off: through Steed",
}
OWN_SEARCH_TEXT = (
    "Agents' own web search",
    "Codex and Claude Code can search the web and read pages with their own "
    "tools, outside Steed, without your sign-ins. Off: the chats Steed starts "
    "don't get those tools, so lookups go through Steed and follow the mode "
    "above.",
)


def own_web_search(config):
    """ "on" (the default) or "off", for the agents Steed starts."""
    value = config.get(OWN_SEARCH_KEY, "on") if config is not None else "on"
    return value if value in OWN_SEARCH else "on"


def set_own_web_search(config, value):
    if value not in OWN_SEARCH:
        raise ValueError("Choose On or Off.")
    config.set(OWN_SEARCH_KEY, value)


def agent_decision(config, actions, *, named_profile):
    """ "deny", "approve" or "ask" for an agent's requested actions."""
    policies = values(config, "agents")
    needed = {
        name
        for name, spec in AGENT_CAPABILITIES.items()
        if spec["actions"] & set(actions)
    }
    if named_profile:
        needed.add("profiles")
    if not needed:
        return "ask"
    chosen = {policies[name] for name in needed}
    if "never" in chosen:
        return "deny"
    if chosen == {"always"}:
        return "approve"
    return "ask"


def blocked_capabilities(config, actions, *, named_profile):
    """Labels of the capabilities set to Never that a request needs."""
    policies = values(config, "agents")
    names = [
        name
        for name, spec in AGENT_CAPABILITIES.items()
        if spec["actions"] & set(actions) and policies[name] == "never"
    ]
    if named_profile and policies["profiles"] == "never":
        names.append("profiles")
    return [AGENT_CAPABILITIES[name]["label"] for name in names]
