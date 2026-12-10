"""Agent features off (Settings → Agents): watches and automations that use
an agent pause with it, and come back when it is turned on again; those that
don't use an agent keep running unless you pause them too ("Also pause
these"). Steed remembers which it paused, so it never resumes one you had
paused yourself."""

# Automation steps that ask an agent (the rest read, notify, save, open…).
AGENT_STEPS = frozenset({"ask", "chat", "skill", "decide"})
PAUSED_KEY = "paused_with_agent_features"


def uses_agent(kind, item):
    """A watch uses an agent when it judges a change (what to tell you
    about) or acts on it; an automation when a step asks one."""
    if kind == "watch":
        return bool(item.get("instruction") or item.get("then"))
    return any(step.get("do") in AGENT_STEPS for step in item.get("steps", ()))


def running(registry):
    """([(kind, id, name)] that use an agent, [(kind, id, name)] that don't),
    of the watches and automations not paused."""
    found = [
        ("watch", w["id"], w.get("title") or w.get("url", ""), w)
        for w in registry.watches.list()
        if not w.get("paused")
    ] + [
        ("automation", a["id"], a.get("name") or "Automation", a)
        for a in registry.automations.list()
        if not a.get("paused")
    ]
    agent = [
        (kind, key, name) for kind, key, name, item in found if uses_agent(kind, item)
    ]
    others = [
        (kind, key, name)
        for kind, key, name, item in found
        if not uses_agent(kind, item)
    ]
    return agent, others


def pause(registry, items):
    """Pause these, remembering them to resume with agent features."""
    remembered = paused_by_switch(registry.config)
    for kind, key, _ in items:
        if kind == "watch":
            registry.watches.pause(key, True)
        else:
            registry.automations.pause(key, True)
        if [kind, key] not in remembered:
            remembered.append([kind, key])
    registry.config.set(PAUSED_KEY, remembered)


def paused_by_switch(config):
    stored = config.get(PAUSED_KEY, [])
    return [
        list(entry)
        for entry in (stored if isinstance(stored, list) else [])
        if isinstance(entry, (list, tuple))
        and len(entry) == 2
        and entry[0] in ("watch", "automation")
        and isinstance(entry[1], str)
    ]


def resume(registry):
    """Resume what agent features off paused; how many."""
    entries = paused_by_switch(registry.config)
    watches = {w["id"] for w in registry.watches.list()}
    automations = {a["id"] for a in registry.automations.list()}
    count = 0
    for kind, key in entries:
        if kind == "watch" and key in watches:
            registry.watches.pause(key, False)
            count += 1
        elif kind == "automation" and key in automations:
            registry.automations.pause(key, False)
            count += 1
    registry.config.set(PAUSED_KEY, [])
    return count
