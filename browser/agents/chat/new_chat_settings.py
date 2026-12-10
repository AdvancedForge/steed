"""Settings → Agents → New chats: what a new chat starts with.

Round 14 (both design reviews): these were in the agent sidebar's "Settings
and tools", which read like a debug console. The sidebar is for the
conversation (its ⋯ menu has Settings…); here is their one home: the agent
and model new chats start with, what Claude Code and Codex bring to them, the
page you're on, and when an unused agent stops.
"""

from browser.agents.providers import agent_models
from browser.i18n import N_, fill, tr

# The agent new chats start with, as you last chose it (here, in the sidebar
# or another window).
NEW_CHAT_AGENT = "new_chat_agent"
# Other model…: any model name the agent knows.
OTHER_MODEL = "__other__"
# Your own list… of Claude Code's tools.
OWN_TOOLS = "__own"
# The page you are on, in the message box: offered (a chip to add it to your
# message), added (a chip you can remove), or neither.
PAGE_OFFER = "agent_page_offer"
PAGE_OFFERS = (
    ("offer", N_("Offer to add it")),
    ("attach", N_("Add it to my message")),
    ("off", N_("Don't offer it")),
)


def agent_choices(providers):
    """[(key, name)] of the agents a chat can start with."""
    choices = getattr(providers, "agent_choices", None)
    if choices is None:
        return [("codex", "Codex"), ("claude", "Claude Code")]
    return list(choices())


def new_agent(config, providers):
    """The agent new chats start with: yours, else the first set up."""
    choices = dict(agent_choices(providers))
    saved = config.get(NEW_CHAT_AGENT) if config is not None else None
    if saved in choices:
        return saved
    return next(iter(choices), None)


def page_offer(config):
    """How the page you are on comes to the message box (PAGE_OFFERS)."""
    value = config.get(PAGE_OFFER, "offer") if config is not None else "offer"
    return value if value in dict(PAGE_OFFERS) else "offer"


def rest_state(config):
    """Stop unused agents: the minutes chosen, and the choices (with one set
    in config.json, "(yours)")."""
    from browser.agents.providers.agent_providers import (
        REST_CHOICES,
        REST_DEFAULT,
        rest_minutes,
    )

    minutes = rest_minutes(config)
    shown = sorted({*REST_CHOICES, minutes} - {0}) + [0]

    def label(value):
        if not value:
            return tr("Never")
        words = (
            tr("After an hour")
            if value == 60
            else fill(tr("After {n} minutes"), n=f"{value:g}")
        )
        if value == REST_DEFAULT:
            words = fill(tr("{choice} (default)"), choice=words)
        if value not in REST_CHOICES:
            words = fill(tr("{choice} (yours)"), choice=words)
        return words

    return {
        "value": f"{minutes:g}",
        "choices": [[f"{value:g}", label(value)] for value in shown],
    }


def keep_ready_state(config, providers):
    """Keep one chat ready: on or off, and what it costs in memory (what the
    one ready now holds, when one is)."""
    from browser.agents.providers.agent_providers import (
        READY_MB,
        READY_ROOM_MB,
        keep_ready,
        rest_minutes,
    )

    on = keep_ready(config)
    minutes = rest_minutes(config)
    from browser.i18n import number

    stops = (
        fill(
            tr("Unused, it stops after {n} minutes; the next reply starts another."),
            n=f"{minutes:g}",
        )
        if minutes
        else tr("It waits until Steed closes (Stop unused agents: Never).")
    )
    held = getattr(providers, "ready_memory", lambda: None)() if on else None
    if held is not None:
        note = fill(
            tr("One chat is ready, holding {mb} MB of memory."), mb=number(held)
        )
        more = stops
    elif on:
        note = fill(
            tr(
                "Ready after your next reply, when there is room; it holds about {mb} MB."
            ),
            mb=number(READY_MB),
        )
        more = (
            fill(
                tr(
                    "There is room when fewer than two chats are going and {gb} GB "
                    "of memory is free."
                ),
                gb=READY_ROOM_MB // 1024,
            )
            + " "
            + stops
        )
    else:
        note = fill(
            tr(
                "A chat waits, connected, so the next one starts at once; it holds "
                "about {mb} MB."
            ),
            mb=number(READY_MB),
        )
        more = tr(
            "After a reply, one chat starts out of sight with the agent and model "
            "above, so your next new chat (Ask agent on another page) answers "
            "without a 1-3 second wait to connect. Unused, it stops like any chat."
        )
    return {"value": on, "note": note, "more": more}


def claude_tools_state(config):
    """What Claude Code brings to new chats: TOOL_SETS, or your own list."""
    from browser.agents.providers.claude_code_provider import TOOL_SETS, chosen_tools

    chosen = chosen_tools(config)
    offered = [[value, tr(label)] for value, label in TOOL_SETS]
    if isinstance(chosen, list):
        shown = ", ".join(chosen[:4]) + ("…" if len(chosen) > 4 else "")
        offered.append(["own", fill(tr("Yours: {names}"), names=shown)])
    offered.append([OWN_TOOLS, tr("Your own list…")])
    return {"value": "own" if isinstance(chosen, list) else chosen, "choices": offered}


def codex_extras_state(config):
    """What Codex brings to new chats besides its tools (EXTRAS)."""
    from browser.agents.providers.codex_provider import EXTRAS, chosen_extras

    return {
        "value": chosen_extras(config),
        "choices": [[value, tr(label)] for value, label in EXTRAS],
    }


def state(config, providers):
    """Everything Settings → Agents → New chats shows, in the language Steed
    is shown in."""
    choices = agent_choices(providers)
    agent = new_agent(config, providers)
    name = dict(choices).get(agent, "the agent")
    models = agent_models.options(config, agent, name) if agent else []
    hints = agent_models.hints(config, agent) if agent else {}
    return {
        "agent": {"value": agent or "", "choices": [list(c) for c in choices]},
        "model": {
            "value": agent_models.chosen(config, agent) or "" if agent else "",
            "choices": [[model or "", model_words(label)] for model, label in models]
            + ([[OTHER_MODEL, tr("Other model…")]] if models else []),
            # What each is for, where Steed knows ("fastest, uses the least").
            "hints": {model: tr(hint) for model, hint in hints.items()},
        },
        "claude_tools": claude_tools_state(config)
        if "claude" in dict(choices)
        else None,
        "codex_extras": codex_extras_state(config)
        if "codex" in dict(choices)
        else None,
        "page_offer": {
            "value": page_offer(config),
            "choices": [[value, tr(label)] for value, label in PAGE_OFFERS],
        },
        "rest": rest_state(config),
        "keep_ready": keep_ready_state(config, providers),
        # The agent's pages in private windows, as tabs you watch.
        "agent_pages": agent_pages_state(config),
        "agent_pages_most": agent_pages_most_state(config),
    }


def agent_pages_state(config):
    from browser.agents.chat import agent_pages

    return {
        "value": agent_pages.show_choice(config),
        "choices": [[value, tr(label)] for value, label in agent_pages.SHOW_CHOICES],
    }


def agent_pages_most_state(config):
    from browser.agents.chat import agent_pages

    return agent_pages.most_state(config)


def own_claude_tools(config, parent):
    """Claude Code tool names you type (None when cancelled); ValueError for
    names it doesn't use."""
    from browser.agents.providers.claude_code_provider import (
        BROWSING_TOOLS,
        MOST_TOOLS,
        TOOL_NAME_RULE,
        chosen_tools,
    )
    from browser.surfaces.prompts import InputDialog

    now = chosen_tools(config)
    typed, ok = InputDialog.getText(
        parent,
        "Claude Code's tools",
        "The Claude Code tools new chats bring, by name, separated by commas "
        "(add Skill for your skills, Agent for subagents):",
        text=", ".join(now if isinstance(now, list) else BROWSING_TOOLS),
    )
    if not ok:
        return None
    names = [n.strip() for n in typed.replace("\n", ",").split(",") if n.strip()]
    if (
        not names
        or len(names) > MOST_TOOLS
        or not all(TOOL_NAME_RULE.fullmatch(n) for n in names)
    ):
        raise ValueError(
            "Name Claude Code's tools as it does, such as Bash, Read, Edit, "
            "separated by commas."
        )
    return list(dict.fromkeys(names))


def choose(config, providers, key, value, parent=None):
    """Set one of them (key: agent, model, claude_tools, codex_extras,
    page_offer, agent_pages, agent_pages_most, rest_minutes or keep_ready: "on"
    or "off"); Other model… and Your own list… ask, over parent. ValueError for
    anything not offered."""
    if not isinstance(value, str):
        raise ValueError("Choose one of the offered answers.")
    if key == "agent":
        if value not in dict(agent_choices(providers)):
            raise ValueError("Choose one of your assistants.")
        config.set(NEW_CHAT_AGENT, value)
    elif key == "model":
        agent = new_agent(config, providers)
        if agent is None:
            raise ValueError("Add an assistant first.")
        if value == OTHER_MODEL:
            from browser.surfaces.prompts import InputDialog

            name = dict(agent_choices(providers)).get(agent, "the agent")
            typed, ok = InputDialog.getText(
                parent,
                "Other model",
                f"The model {name} should use (its exact name, as {name} knows it):",
            )
            typed = typed.strip()
            if ok and typed:
                agent_models.add_own(config, agent, typed)
                agent_models.choose(config, agent, typed)
        elif value in {m or "" for m, _ in agent_models.options(config, agent)}:
            agent_models.choose(config, agent, value)
        else:
            raise ValueError("Choose one of the offered models.")
    elif key == "claude_tools":
        from browser.agents.providers.claude_code_provider import (
            CLAUDE_TOOLS,
            TOOL_SETS,
        )

        if value in dict(TOOL_SETS):
            config.set(CLAUDE_TOOLS, value)
        elif value == OWN_TOOLS:
            names = own_claude_tools(config, parent)
            if names is not None:
                config.set(CLAUDE_TOOLS, names)
        elif value != "own":
            raise ValueError("Choose what Claude Code brings.")
    elif key == "codex_extras":
        from browser.agents.providers.codex_provider import CODEX_EXTRAS, EXTRAS

        if value not in dict(EXTRAS):
            raise ValueError("Choose what Codex brings.")
        config.set(CODEX_EXTRAS, value)
    elif key == "page_offer":
        if value not in dict(PAGE_OFFERS):
            raise ValueError("Choose how the page you're on is offered.")
        config.set(PAGE_OFFER, value)
    elif key == "agent_pages":
        from browser.agents.chat import agent_pages

        if value not in dict(agent_pages.SHOW_CHOICES):
            raise ValueError("Choose how the agent's pages come to you.")
        config.set("agent_pages", value)
    elif key == "agent_pages_most":
        from browser.agents.chat import agent_pages

        offered = {c for c, _ in agent_pages.most_state(config)["choices"]}
        if value not in offered:
            raise ValueError("Choose how many of its pages show at once.")
        config.set("agent_pages_most", int(value))
    elif key == "rest_minutes":
        from browser.agents.providers.agent_providers import REST_CHOICES, REST_MINUTES

        try:
            minutes = int(value)
        except ValueError:
            raise ValueError("Choose when an unused agent stops.") from None
        if minutes not in REST_CHOICES:
            raise ValueError("Choose when an unused agent stops.")
        config.set(REST_MINUTES, minutes)
    elif key == "keep_ready":
        if value not in ("on", "off"):
            raise ValueError("Keep one chat ready: on or off.")
        config.set("agent_keep_ready", value == "on")
    else:
        raise ValueError("Choose a setting for new chats.")


def model_words(label):
    """A model choice's label (agent_models.options) in the language Steed is
    shown in: its default's words; a model's own name stays as it is."""
    if label == "Claude Code's default":
        return tr("Claude Code's default")
    if label.endswith(" (default)"):
        return fill(tr("{choice} (default)"), choice=label.removesuffix(" (default)"))
    if label.endswith("'s default"):
        return fill(tr("{name}'s default"), name=label.removesuffix("'s default"))
    return label
