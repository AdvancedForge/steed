"""Style by talking: on the Style page, "Describe a look" ("calmer and
denser", "warmer, rounder, less glass") goes to your agent with Style's values
as they are now; its answer is a settings proposal (the document
settings.propose takes) that may change only the look: Style's own values,
View's appearance settings and the tabs' look, density and browser text
(browser/look/look.py). Steed applies it at once, one change after another, each
control it moves lit on the page, with one Undo for the whole change. No
popup: it is the person's own request, made on the Style page, and anything
outside the look is refused rather than reviewed.

The agent is the one quick jobs use (Settings → Agents → Quick jobs: your
sidebar agent unless you chose another, such as a model you added). It gets
only the request and the look's values, and answers with text: no tools, no
browser access.
"""

import json
import re

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from browser.look import look
from browser.settings import config_settings

MOST_WORDS = 300
# Between one change and the next, so each can be seen as it moves.
STEP_MS = 450

PROMPT = """Restyle the Steed web browser as its user asks: "{request}"

Change only these appearance settings, each within what it can be. Each line:
name = value now (what it can be: what it does).
{values}

Each value shows in both the light and the dark theme: pick colours that read on
both, and change together the values that go together. Leave dark_mode as it is
unless light or dark was asked for.

Reply with one JSON object and nothing else, naming only the values to change
(the fewest that do what was asked, at most 12), for example:
{{"summary": "Calmer and denser", "style": {{"personality": {{"boldness": 25, \
"airiness": 20}}, "lumen": {{"light": 60}}}}, "preferences": {{"visual_effects": \
"balanced"}}, "layout": {{"density": "compact"}}}}
style, preferences and layout each take only names listed above. If nothing
here can do what was asked, reply {{"summary": "<why, in one sentence>"}}."""


def _described(kind, spec, about=""):
    if kind == "int":
        words = f"whole number {spec[0]} to {spec[1]}"
    elif kind == "bool":
        words = "true or false"
    elif kind == "choice":
        words = "one of " + ", ".join(json.dumps(value) for value in spec)
    elif kind == "accent":
        words = 'hex colour like "#ea580c", or "" for automatic'
    else:
        words = 'hex colour like "#355ed6"'
    return words + (f": {about}" if about else "")


def look_now(page):
    """{name: value} for everything the look covers, as it is now."""
    from browser.look.layout_preferences import preferences_from_config

    registry = page.manager.registry
    profile = page.manager.current_profile_name
    found = {
        "style." + ".".join(path): value
        for path, value in look.now(registry, profile).items()
    }
    for key in look.APPEARANCE:
        setting = config_settings.described(key)
        found["preferences." + key] = config_settings.current(
            page.browser.config, setting
        )
    layout = preferences_from_config(page.browser.config)
    for path in look.LAYOUT:
        value = layout.tabs[path[1]] if path[0] == "tabs" else getattr(layout, path[0])
        found["layout." + ".".join(path)] = value
    return found


def prompt(request, now):
    """What the agent is asked: the request and every value it may change."""
    lines = []
    choices = look.layout_choices()
    for name, value in now.items():
        area, _, rest = name.partition(".")
        if area == "style":
            field = look.STYLE[tuple(rest.split("."))]
            what = _described(field.kind, field.spec, field.about)
        elif area == "preferences":
            setting = config_settings.described(rest)
            spec = tuple(v for v, _ in config_settings.choices(setting))
            what = _described(setting.kind, spec, setting.about)
        else:
            path = tuple(rest.split("."))
            spec = choices[path]
            what = _described(
                "bool" if path == ("tabs", "favicons") else "choice", spec
            )
        lines.append(f"{name} = {json.dumps(value)} ({what})")
    return PROMPT.format(request=request, values="\n".join(lines))


def parse(reply):
    """The proposal an answer holds, checked as settings.propose checks one
    and kept to the look: {"summary", "style": {path: value}, "preferences",
    "layout": {path: value}}; ValueError saying why not."""
    from browser.agents.proposals import settings_proposals

    text = (reply or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Your agent didn't answer with changes Steed can use.")
    try:
        document = json.loads(text[start : end + 1])
    except ValueError:
        raise ValueError(
            "Your agent didn't answer with changes Steed can use."
        ) from None
    if not isinstance(document, dict):
        raise ValueError("Your agent didn't answer with changes Steed can use.")
    summary = " ".join(str(document.get("summary", "")).split())[:300]
    areas = ("style", "preferences", "layout", "shortcuts", "search_keywords")
    areas += ("blocking", "sites")
    document = {key: document[key] for key in areas if document.get(key)}
    if not document:
        raise LookUnchanged(summary or "Your agent suggested no changes.")
    try:
        cleaned = settings_proposals.check({"summary": summary, **document})
        look.appearance_only(cleaned)
    except ValueError as error:
        raise ValueError(f"{error} Nothing changed.") from None
    return {
        "summary": cleaned["summary"],
        "style": look.flat(cleaned["style"]),
        "preferences": cleaned["preferences"],
        "layout": look.flat(cleaned["layout"]),
    }


class LookUnchanged(ValueError):
    """The agent's answer changes nothing: what it said instead."""


class StyleTalk(QObject):
    """One request on a Style page at a time: asked, then applied step by
    step (changed() after each), then undoable as one."""

    changed = pyqtSignal()

    def __init__(self, page, *, ask=None, timer_ms=STEP_MS):
        super().__init__(page)
        self.page = page
        # How to ask: (command, prompt, parent) -> an AgentOnce (tests).
        self._ask = ask
        self.asking = None
        self.timer = QTimer(self, singleShot=True, interval=timer_ms)
        self.timer.timeout.connect(self._step)
        self.state = ""
        self.request = ""
        self.summary = ""
        self.error = ""
        self.used = ""
        self.agent = ""
        # What the change moved: {name: {"before", "after"}}, in order.
        self.moved = {}
        self.lit = []
        self.steps = []
        self.all_profiles = False
        self.batch = 0
        self.revision = 0

    # ----- Asking -----------------------------------------------------

    def ask(self, request, all_profiles=False):
        from browser.agents.providers import agent_once

        request = " ".join(str(request or "").split())
        if not request:
            raise ValueError("Describe the look you want first.")
        if len(request) > MOST_WORDS:
            raise ValueError(f"Describe it in at most {MOST_WORDS} characters.")
        if self.state in ("thinking", "applying"):
            raise ValueError("Your agent is still on the last one.")
        config = self.page.browser.config
        command = agent_once.agent_command(config)
        if command is None:
            raise ValueError(
                "No agent to ask: add one in Agents → Add an assistant…, or "
                "choose who answers in Settings → Agents → Quick jobs."
            )
        self.stop()
        self.request, self.all_profiles = request, bool(all_profiles)
        self.summary = self.error = self.used = ""
        self.agent = agent_once.agent_name(command)
        self.agent = self.agent[:1].upper() + self.agent[1:]
        self.state = "thinking"
        ask = self._ask or agent_once.AgentOnce
        self.asking = ask(command, prompt(request, look_now(self.page)), self)
        self.asking.answered.connect(self._answered)
        self.asking.failed.connect(self._failed)
        self.asking.used.connect(self._used)
        self._changed()

    def refuse(self, reason):
        """The request couldn't be asked (empty, too long, no agent)."""
        if self.state in ("thinking", "applying", "undoing"):
            return
        self.state, self.error = "failed", reason
        self._changed()

    def _used(self, report):
        from browser.agents.providers.agent_activity import once_words

        self.used = once_words(report)

    def _failed(self, reason):
        self.asking = None
        self.state, self.error = "failed", str(reason)
        self._changed()

    def _answered(self, reply):
        self.asking = None
        try:
            proposal = _new_only(parse(reply), look_now(self.page))
        except LookUnchanged as said:
            self.state, self.summary = "unchanged", str(said)
            self._changed()
            return
        except ValueError as error:
            self.state, self.error = "failed", str(error)
            self._changed()
            return
        self.summary = proposal["summary"]
        self._start(_steps(proposal))

    # ----- Applying, one change at a time ------------------------------

    def _start(self, steps):
        self.batch += 1
        self.moved, self.lit = {}, []
        self.steps = list(steps)
        self.state = "applying"
        self._step()

    def _step(self):
        # A change that moved nothing (already so) takes no time.
        lit = len(self.lit)
        while self.steps and len(self.lit) == lit:
            self._make(*self.steps.pop(0))
        if len(self.lit) == lit:
            self.state = "done"
            self._changed()
            return
        self._changed()
        self.timer.start()

    def _make(self, area, changes):
        """One change, and what it moved: each value's first "before" and
        latest "after" (a personality moves the page card and the density
        too), the control lit for each."""
        before = look_now(self.page)
        try:
            self._apply(area, changes)
        except (ValueError, OSError, RuntimeError) as error:
            self.error = f"{error}"
        for name, value in look_now(self.page).items():
            if value == before.get(name):
                continue
            first = self.moved.get(name, {"before": before.get(name)})["before"]
            self.moved[name] = {"before": first, "after": value}
            if first == value:  # Back where it was: nothing moved.
                del self.moved[name]
            control = _moved(name, first, value)["control"]
            if control:
                self.lit.append(control)

    def _apply(self, area, changes):
        page = self.page
        registry = page.manager.registry
        profile = page.manager.current_profile_name
        if area == "style":
            look.apply(registry, profile, changes, all_profiles=self.all_profiles)
            page.base = page.styles.get(profile)
        elif area == "preferences":
            config_settings.apply(registry, changes, page.browser)
        else:
            from browser.look.layout_preferences import preferences_from_config

            base = preferences_from_config(page.browser.config)
            edited = base.copy()
            for path, value in changes.items():
                if path == ("density",):
                    edited.set_density(value)
                elif path == ("text_size",):
                    edited.set_text_size(value)
                else:
                    edited.set_tabs({**edited.tabs, path[1]: value})
            registry.commit_layout(edited, base=base)
            page.layout_base = preferences_from_config(page.browser.config)

    def undo(self):
        """Every value the change moved back as it was, at once, each
        control lit again as it goes back."""
        if self.state != "done" or not self.moved:
            raise ValueError("Nothing to undo.")
        back = {"style": {}, "preferences": {}, "layout": {}}
        for name, moved in self.moved.items():
            area, _, rest = name.partition(".")
            key = rest if area == "preferences" else tuple(rest.split("."))
            back[area][key] = moved["before"]
        steps = _steps(
            {
                "style": back["style"],
                "preferences": back["preferences"],
                "layout": back["layout"],
            }
        )
        self.error = ""
        self.batch += 1
        self.moved, self.lit = {}, []
        for step in steps:
            self._make(*step)
        self.state = "undone"
        self._changed()

    # ----- What the page shows ----------------------------------------

    def _changed(self):
        self.revision += 1
        self.changed.emit()

    def published(self):
        return {
            "state": self.state,
            "request": self.request,
            "agent": self.agent,
            "summary": self.summary,
            "error": self.error,
            "used": self.used,
            "moved": [
                _moved(name, moved["before"], moved["after"])
                for name, moved in self.moved.items()
            ],
            # The controls lit so far, in order (the page lights the new).
            "lit": list(self.lit),
            "undo": self.state == "done" and bool(self.moved),
            "batch": self.batch,
            "revision": self.revision,
        }

    def stop(self):
        """Stop asking (the page closes, or a new request): what was applied
        stays; what wasn't yet is left."""
        if self.asking is not None:
            self.asking.stop()
            self.asking = None
        self.timer.stop()
        if self.state == "applying":
            self.steps = []
            self.state = "done"
        elif self.state == "thinking":
            self.state = ""


# What a personality sets besides itself (browser/look/personality.py: the page card
# and the density): named with one, they are kept even when already so, as
# the personality moves them first.
PERSONALITY_SETS = {
    "style.lumen.light",
    "style.lumen.card_shadow",
    "style.lumen.card_margin",
    "style.lumen.card_radius",
    "layout.density",
}


def _new_only(proposal, now):
    """The proposal without what is already so; LookUnchanged when that is
    everything ("it already looks like that")."""
    moves = any(
        now.get("style." + ".".join(p)) != v
        for p, v in proposal["style"].items()
        if p[0] == "personality"
    )

    def wanted(name, value):
        return now.get(name) != value or (moves and name in PERSONALITY_SETS)

    found = {
        "summary": proposal["summary"],
        "style": {
            p: v
            for p, v in proposal["style"].items()
            if wanted("style." + ".".join(p), v)
        },
        "preferences": {
            k: v
            for k, v in proposal["preferences"].items()
            if wanted("preferences." + k, v)
        },
        "layout": {
            p: v
            for p, v in proposal["layout"].items()
            if wanted("layout." + ".".join(p), v)
        },
    }
    if not (found["style"] or found["preferences"] or found["layout"]):
        said = proposal["summary"].rstrip(".")
        raise LookUnchanged(
            (said + ": it" if said else "It") + " already looks like that."
        )
    return found


def _steps(proposal):
    """The changes in the order they are made: a personality first (it
    sets the page card and the density), then each of Style's values, View's
    settings and the layout's, one at a time."""
    style = proposal["style"]
    steps = []
    personality = {p: v for p, v in style.items() if p[0] == "personality"}
    if personality:
        steps.append(("style", personality))
    steps += [("style", {p: v}) for p, v in style.items() if p[0] != "personality"]
    steps += [("preferences", {k: v}) for k, v in proposal["preferences"].items()]
    steps += [("layout", {p: v}) for p, v in proposal["layout"].items()]
    return steps


def _capital(words):
    return words[:1].upper() + words[1:]


def _moved(name, before, after):
    """A value that moved: its control on the page, its name and both values
    as people read them."""
    from browser.agents.proposals import settings_proposals

    area, _, rest = name.partition(".")
    if area == "style":
        path = tuple(rest.split("."))
        field = look.STYLE[path]
        label, control = field.label, field.control
        shown = (look.shown(path, before), look.shown(path, after))
    elif area == "preferences":
        setting = config_settings.described(rest)
        label = config_settings.label(setting) or rest
        control = look.APPEARANCE.get(rest, "")
        shown = (
            config_settings.shown(setting, before),
            config_settings.shown(setting, after),
        )
    else:
        path = tuple(rest.split("."))
        label = settings_proposals._layout_label(path)
        control = look.LAYOUT[path]
        shown = tuple(
            _capital(settings_proposals._layout_value(path, value))
            for value in (before, after)
        )
    return {
        "name": name,
        "control": control,
        "label": label,
        "before": shown[0],
        "after": shown[1],
    }
