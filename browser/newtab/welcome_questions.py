"""Welcome's four quick questions: how often you use AI (never: a plain
browser, with agent features off), more features or a lighter Steed, how you
like notifications, and how much to block ads. Each is optional and has a
screen of its own; each answer is a card that says in a few words what it
sets (CAPTIONS), and in full under the cards once chosen, so nothing is
hidden; all of them can be changed later in Settings. The answers are kept
in config.json as welcome_answers. Their words are marked for translation
(N_) and shown with tr().
"""

from browser.i18n import N_

QUESTIONS = (
    (
        "ai",
        N_("How often do you use AI?"),
        (
            ("daily", N_("Every day")),
            ("sometimes", N_("Now and then")),
            ("rarely", N_("Rarely")),
            ("never", N_("Never: a plain browser")),
        ),
    ),
    (
        "weight",
        N_("More features, or lighter on memory?"),
        (
            ("full", N_("Everything on")),
            ("balanced", N_("Balanced")),
            ("light", N_("Light on memory")),
        ),
    ),
    (
        "notify",
        N_("How should Steed tell you things?"),
        (
            ("desktop", N_("On my desktop")),
            ("steed", N_("Only inside Steed")),
            ("needs_me", N_("Only when it needs me")),
            ("off", N_("Not at all")),
        ),
    ),
    (
        "ads",
        N_("Block ads and trackers?"),
        (
            ("lists", N_("Block most")),
            ("starter", N_("Only the main networks")),
            ("off", N_("Don't block")),
        ),
    ),
)

# What each answer sets, in a few words, on its card (the whole of it shows
# under the cards once chosen).
CAPTIONS = {
    "ai": {
        "daily": N_("Agents first, errands on New Tab"),
        "sometimes": N_("Agents there when you want them"),
        "rarely": N_("No errands, no agent notifications"),
        "never": N_("No agent features at all"),
    },
    "weight": {
        "full": N_("Tabs stay loaded, every effect on"),
        "balanced": N_("Tabs unused for 4 hours unload"),
        "light": N_("Tabs sleep sooner, fewer effects"),
    },
    "notify": {
        "desktop": N_("Desktop notifications"),
        "steed": N_("A note in Steed's corner"),
        "needs_me": N_("Only what needs you"),
        "off": N_("No notifications"),
    },
    "ads": {
        "lists": N_("EasyList, EasyPrivacy and uBlock Origin's"),
        "starter": N_("Steed's short list, on now"),
        "off": N_("Ads and trackers load"),
    },
}

# question -> answer -> (settings, New Tab errands, Agents menu first,
# memory mode, what the page says it set).
EFFECTS = {
    "ai": {
        "daily": (
            {"agent_features": True, "agent_notifications": True},
            True,
            True,
            None,
            N_(
                "The Agents menu comes first, New Tab offers errands for your "
                "assistant, and agents tell you when they reply."
            ),
        ),
        "sometimes": (
            {"agent_features": True, "agent_notifications": True},
            True,
            False,
            None,
            N_(
                "Agents stay in their menu, New Tab offers a few errands, and agents "
                "tell you when they reply."
            ),
        ),
        "rarely": (
            {"agent_features": True, "agent_notifications": False},
            False,
            False,
            None,
            N_(
                "New Tab shows your most visited sites without errands, and no "
                "agent notifications. Steed works fully without an assistant."
            ),
        ),
        # A plain browser: Settings → Agents → Agent features, off.
        "never": (
            {"agent_features": False, "agent_notifications": False},
            False,
            False,
            None,
            N_(
                "Agent features are hidden: no Agents menu, agent sidebar or "
                "errands. Settings → Agents → Agent features brings them back."
            ),
        ),
    },
    "weight": {
        "full": (
            {"visual_effects": "full", "tab_previews": True},
            None,
            None,
            "performance",
            N_("Tabs stay loaded and every effect is on (Memory: Performance)."),
        ),
        "balanced": (
            {"visual_effects": "full", "tab_previews": True},
            None,
            None,
            "balanced",
            N_(
                "Tabs you haven't used for 4 hours are unloaded; effects stay on "
                "(Memory: Balanced)."
            ),
        ),
        "light": (
            {"visual_effects": "minimal", "tab_previews": False},
            None,
            None,
            "saver",
            N_(
                "Background tabs pause after 2 minutes and unload after 15, with "
                "fewer effects and no tab previews (Memory: Memory saver)."
            ),
        ),
    },
    "notify": {
        "desktop": (
            {"notifications_where": "desktop", "notifications_often": "every"},
            None,
            None,
            None,
            N_("Notifications on your desktop, every time."),
        ),
        "steed": (
            {"notifications_where": "steed", "notifications_often": "every"},
            None,
            None,
            None,
            N_("A note in the corner of the window instead of the desktop."),
        ),
        "needs_me": (
            {"notifications_where": "desktop", "notifications_often": "needs_me"},
            None,
            None,
            None,
            N_("Only approvals and pages that need you, on your desktop."),
        ),
        "off": (
            {"notifications_where": "off", "notifications_often": "every"},
            None,
            None,
            None,
            N_("No notifications. Steed's own bars still show what needs you."),
        ),
    },
    # Blocking is on from the start with Steed's starter list; asking says so,
    # and offers the full lists (or none). Your own rules: Tools → Ad Blocking.
    "ads": {
        "lists": (
            {"adblock_enabled": True},
            None,
            None,
            None,
            N_(
                "Steed downloads EasyList, EasyPrivacy and uBlock Origin's lists "
                "now, and they update by themselves every few days. They block "
                "YouTube's video ads too, while they keep up with YouTube."
            ),
        ),
        "starter": (
            {"adblock_enabled": True},
            None,
            None,
            None,
            N_(
                "Steed's short starter list blocks the big ad and tracker networks "
                "(on from the start). Tools → Ad blocking downloads fuller lists or "
                "takes rules of your own."
            ),
        ),
        "off": (
            {"adblock_enabled": False},
            None,
            None,
            None,
            N_("No ad blocking. Tools → Ad blocking turns it on again."),
        ),
    },
}

# Answers that also start something: the full ad-blocking lists download.
DOWNLOAD_LISTS = ("ads", "lists")


def answers(config):
    """The answers given so far: question -> answer."""
    found = config.get("welcome_answers", {})
    if not isinstance(found, dict):
        return {}
    return {q: a for q, a in found.items() if a in EFFECTS.get(q, {})}


def effect(question, answer):
    """(settings, errands, agents first, memory mode, said), or ValueError."""
    try:
        return EFFECTS[question][answer]
    except KeyError:
        raise ValueError("Not one of Welcome's answers.") from None


def menu_order(order, agents_first):
    """The menu order with Agents first, or back at the end."""
    rest = [name for name in order if name != "agents"]
    return ["agents", *rest] if agents_first else [*rest, "agents"]


def apply(config, question, answer):
    """Record the answer and set its settings; returns (errands, agents
    first, memory mode) for the window to apply."""
    settings, errands, agents_first, memory, _ = effect(question, answer)
    for key, value in settings.items():
        config.set(key, value)
    if memory is not None:
        from browser.engine import memory_modes

        memory_modes.apply_mode(config, memory)
    config.set("welcome_answers", {**answers(config), question: answer})
    return errands, agents_first, memory
