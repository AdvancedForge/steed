"""Which model each connected agent uses, chosen in Steed.

Codex lists its own models (model/list over its app-server, kept for a day);
Claude Code takes an alias (Fable, Opus, Sonnet, Haiku) or any full model
name; an ACP agent reports its models once a chat with it has started; and
every agent accepts a model you type yourself ("Other model…"). Your choice
per agent is remembered (config "agent_models") and used for new chats and
for the quick helpers (Help me write, Find a page, watches).
"""

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject, QProcess, QTimer, pyqtSignal

from browser.i18n import N_

VALID = re.compile(r"[A-Za-z0-9._\[\]-]{1,100}")
CLAUDE = (
    ("fable", "Fable"),
    ("opus", "Opus"),
    ("sonnet", "Sonnet"),
    ("haiku", "Haiku"),
)
# What a model is for, in Steed's own plain words, one set for every agent
# (round 12, ai: "GPT-6.1 Terra (default)", Astra, Fable said nothing of
# which is fast, cheap or careful).
LARGEST = N_("the largest: careful and slower, uses the most")
CAREFUL = N_("careful and slower, uses more")
EVERYDAY = N_("fast, for everyday questions")
LIGHT = N_("fast and light, uses the least")
QUICK = N_("quick and light")
BALANCED = N_("balanced between fast and careful")
# What each Claude Code alias is: Fable is Anthropic's most capable model,
# Haiku its fastest and lightest.
CLAUDE_HINTS = {
    "fable": LARGEST,
    "opus": CAREFUL,
    "sonnet": EVERYDAY,
    "haiku": LIGHT,
}
# The same words from what an agent says of its own models (Codex: "Our
# most capable model for complex coding…"), the first that fits.
PLAIN_HINTS = (
    (
        ("most capable", "frontier", "most demanding", "largest", "most intelligent"),
        LARGEST,
    ),
    (
        ("affordable", "easier", "simpler", "simple task", "lightweight", "smallest"),
        LIGHT,
    ),
    (("efficient",), QUICK),
    (("balanced",), BALANCED),
    (("complex", "demanding", "deep reasoning"), CAREFUL),
    (("everyday", "go-to", "general use"), EVERYDAY),
    (("fast",), EVERYDAY),
)
OLDER = ("legacy", "previous generation", "older")
HINT_CHARS = 60
LIST_AGE = 24 * 3600
MAX_EXTRA = 8
FETCH_MS = 20000


def valid(model):
    return isinstance(model, str) and VALID.fullmatch(model) is not None


def _section(config, key):
    found = config.get(key, {}) if config is not None else {}
    return dict(found) if isinstance(found, dict) else {}


def chosen(config, agent):
    """The model you chose for this agent, or None for its own default."""
    model = _section(config, "agent_models").get(agent)
    return model if valid(model) else None


def choose(config, agent, model):
    """Remember a model for this agent ("" or None: its own default)."""
    models = _section(config, "agent_models")
    if model:
        if not valid(model):
            raise ValueError("Model names are letters, digits, dots and dashes.")
        models[agent] = model
    else:
        models.pop(agent, None)
    config.set("agent_models", models)


def add_own(config, agent, model):
    """A model you typed: kept in this agent's list (the last few)."""
    if not valid(model):
        raise ValueError("Model names are letters, digits, dots and dashes.")
    extra = _section(config, "agent_model_extra")
    mine = [m for m in extra.get(agent, []) if valid(m) and m != model]
    extra[agent] = [model, *mine][:MAX_EXTRA]
    config.set("agent_model_extra", extra)
    choose(config, agent, model)


def display_name(label):
    """A model's name written one way: Codex lists "GPT-6.1 Terra" beside
    "GPT-6.2-Sol" and "GPT-6-Luna"; each reads "GPT-6.2 Sol" here. A name
    given as an id ("gpt-6.2-sol") stays as written."""
    return re.sub(r"(?<=\d)-(?=[A-Z])", " ", str(label))


def listed(config, agent):
    """[(id, label)] an agent reported (Codex's list, an ACP agent's)."""
    entry = _section(config, "agent_model_lists").get(agent)
    if not isinstance(entry, dict):
        return []
    return [
        (item[0], display_name(item[1]))
        for item in entry.get("models", [])
        if isinstance(item, list) and len(item) >= 2 and valid(item[0])
    ]


def short_hint(text):
    """What a model is for, in a few words (an agent's own description of
    it, cut at a word): "Fast and affordable model for easier tasks"."""
    text = " ".join(str(text or "").split()).rstrip(".")
    if len(text) <= HINT_CHARS:
        return text
    cut = text[: HINT_CHARS - 1]
    return cut[: cut.rfind(" ")].rstrip(" ,;:") + "…" if " " in cut else cut + "…"


def plain_hint(text):
    """What an agent says of a model, in Steed's plain words: "Our most
    capable model for complex coding" is "the largest: careful and slower,
    uses the most"; an older one says so. Its own words, cut short, when
    none fit."""
    words = " ".join(str(text or "").split()).lower()
    older = any(word in words for word in OLDER)
    plain = next(
        (said for keys, said in PLAIN_HINTS if any(key in words for key in keys)),
        None,
    )
    if plain is None:
        return "an older model" if older else short_hint(text)
    return f"older; {plain}" if older else plain


def remember_list(config, agent, models, default=None):
    """Keep the models an agent reported: [(id, label)] or [(id, label,
    what it says the model is for)], with its default."""
    lists = _section(config, "agent_model_lists")
    lists[agent] = {
        "time": time.time(),
        "default": default if valid(default) else None,
        "models": [
            [m, str(label)[:80], short_hint(rest[0] if rest else "")]
            for m, label, *rest in models
            if valid(m)
        ][:60],
    }
    config.set("agent_model_lists", lists)


def hints(config, agent):
    """{model: a few plain words on what it is for}, where Steed knows:
    Claude Code's aliases, and what Codex (or an ACP agent) says of its own
    models, in the same words (plain_hint).
    The default entry ("") has its model's, when that is known."""
    found = dict(CLAUDE_HINTS) if agent == "claude" else {}
    entry = _section(config, "agent_model_lists").get(agent)
    for item in entry.get("models", []) if isinstance(entry, dict) else []:
        if isinstance(item, list) and len(item) >= 3 and valid(item[0]) and item[2]:
            found[item[0]] = plain_hint(item[2])
    default = default_model(config, agent) if agent != "claude" else None
    if default in found:
        found[""] = found[default]
    return found


def listing_allowed():
    """Off while STEED_NO_MODEL_LISTING is set (the tests set it, so they
    never start a real Codex)."""
    return not os.environ.get("STEED_NO_MODEL_LISTING")


def list_age(config, agent):
    entry = _section(config, "agent_model_lists").get(agent)
    return time.time() - entry.get("time", 0) if isinstance(entry, dict) else None


_codex_config = (None, None)  # (which file, as it was), the model it set


def codex_configured_model():
    """The model your Codex config sets (config.toml's top-level model), which
    is what Codex runs when Steed names none; None when it sets none. The
    file is read again only once it has changed (the agent panel asks on
    every keystroke)."""
    global _codex_config
    home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    path = Path(home) / "config.toml"
    try:
        info = path.stat()
        seen = (str(path), info.st_ino, info.st_mtime_ns, info.st_size)
        if _codex_config[0] == seen:
            return _codex_config[1]
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    model = None
    for line in lines:
        line = line.strip()
        if line.startswith("["):
            break  # Past the top level: profiles and tables set their own.
        found = re.fullmatch(r"""model\s*=\s*["']([^"']*)["']\s*(#.*)?""", line)
        if found:
            model = found.group(1) if valid(found.group(1)) else None
            break
    _codex_config = (seen, model)
    return model


def default_model(config, agent):
    """The model an agent runs when none is named, when it is known: Codex's
    from your Codex config or its own list, an ACP agent's as it reported."""
    if agent == "codex" and codex_configured_model():
        return codex_configured_model()
    entry = _section(config, "agent_model_lists").get(agent)
    default = entry.get("default") if isinstance(entry, dict) else None
    return default if valid(default) else None


def options(config, agent, name="the agent"):
    """[(id, label)] for an agent's model choice: its default first ("")."""
    if agent.startswith(("model:", "web:")):
        return []  # One model, set up as such; a chatbot website picks its own.
    reported = listed(config, agent)
    if agent == "claude":
        found = [("", "Claude Code's default"), *CLAUDE]
    else:
        entry = _section(config, "agent_model_lists").get(agent)
        entry = entry if isinstance(entry, dict) else {}
        default_id = entry.get("default")
        default = dict(reported).get(default_id)
        if agent == "codex":
            # What Codex really runs: your config's model, before its own.
            configured = codex_configured_model()
            if configured:
                default_id = configured
                default = dict(reported).get(configured, configured)
        # Named first, short enough to share the message box's row with
        # the agent's name.
        found = [("", f"{default} (default)" if default else f"{name}'s default")]
        # One entry per model: the default is that first one, not listed again
        # under its own name (round 9: "GPT-6.1 Terra (default)", then
        # "GPT-6.1 Terra"), unless you chose it by name.
        mine = chosen(config, agent)
        found += [
            (model, label)
            for model, label in reported
            if model != default_id or model == mine
        ]
    known = {model for model, _ in found}
    for model in _section(config, "agent_model_extra").get(agent, []):
        if valid(model) and model not in known:
            found.append((model, model))
            known.add(model)
    current = chosen(config, agent)
    if current and current not in known:
        found.append((current, current))
    return found


class CodexModelList(QObject):
    """Asks Codex for its models (its app-server's model/list) and keeps
    them; done() when finished, whether or not it answered."""

    done = pyqtSignal()

    def __init__(self, config, parent=None, *, program="codex"):
        super().__init__(parent)
        self.config = config
        self.program = shutil.which(program) or ""
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.started.connect(self._initialize)
        self.process.finished.connect(self._ended)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._finish)
        self.buffer = b""
        self.finished = False
        self.folder = None

    def start(self):
        if not self.program:
            self._finish()
            return
        self.folder = tempfile.TemporaryDirectory(prefix="steed-codex-models-")
        self.process.setWorkingDirectory(self.folder.name)
        self.process.setProgram(self.program)
        self.process.setArguments(["--no-daemon", "app-server", "--listen", "stdio://"])
        self.timer.start(FETCH_MS)
        self.process.start()

    def _write(self, payload):
        self.process.write(json.dumps(payload).encode() + b"\n")

    def _initialize(self):
        self._write(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "steed",
                        "title": "Steed",
                        "version": "0.1.0",
                    },
                    "capabilities": {"experimentalApi": True},
                },
            }
        )

    def _read(self):
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("id") == 1:
                self._write({"method": "initialized", "params": {}})
                self._write({"id": 2, "method": "model/list", "params": {}})
            elif message.get("id") == 2:
                self._listed(message.get("result") or {})
                self._finish()

    def _listed(self, result):
        models, default = [], None
        for item in result.get("data", []) if isinstance(result, dict) else []:
            if not isinstance(item, dict) or item.get("hidden"):
                continue
            model = item.get("model") or item.get("id")
            if not valid(model):
                continue
            models.append(
                (model, item.get("displayName") or model, item.get("description"))
            )
            if item.get("isDefault"):
                default = model
        if models:
            remember_list(self.config, "codex", models, default)

    def _ended(self, *_):
        self._finish()

    def _finish(self):
        if sip.isdeleted(self) or self.finished:
            return
        self.finished = True
        self.timer.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.done.emit()


_running = None


def list_codex_models(config, then):
    """Ask Codex for its models in the background; then() when done. The
    listing belongs to the application, not to whoever asked: a window
    closed in the meantime just isn't told."""
    global _running
    if _running is not None and not sip.isdeleted(_running) and not _running.finished:
        _running.done.connect(then)
        return _running
    app = QCoreApplication.instance()
    listing = _running = CodexModelList(config, app)
    listing.done.connect(then)
    listing.done.connect(listing.deleteLater)
    app.aboutToQuit.connect(listing._finish)
    listing.start()
    return listing
