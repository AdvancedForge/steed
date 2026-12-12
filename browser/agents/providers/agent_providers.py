"""Application-owned chat lifecycle across windows, independent of provider choice."""

import importlib.util
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import deque
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from browser.agents.gateway.command_broker import require_owner_thread
from browser.agents.providers.claude_code_provider import ClaudeCodeProvider
from browser.agents.providers.codex_provider import CodexProvider
from browser.agents.tasks.task_messages import (
    MESSAGE_BYTES,
    TASK_BYTES,
    without_repeated_pages,
)
from browser.agents.tasks.task_store import ACTIVE_STATUSES
from browser.incognito import is_private
from browser.utils import save_json

# Retained per conversation so the UI can say when the agent last reported.
REPORTED_LIMIT = 256
# A reply with no sign of life from its agent (nothing it wrote, no step in
# the journal) for this long: the chat says so plainly, with Retry and Stop
# (round 11: "Codex is thinking…" for 40+ seconds, the stream from its
# service silent, and nothing said).
QUIET_SECONDS = 45
# Retry stops the reply and sends it again; a reply that hasn't stopped by
# then closes the chat instead (its conversation is kept to continue).
RETRY_SECONDS = 15
# An idle chat's agent (Claude Code or Codex, with its Steed tools) stops
# after this many minutes unused, to free its memory (round 11: 526 MB held
# with no chat open); the chat's next message starts it again, where it left
# off. 0: never. Any number of minutes works in config.json.
REST_MINUTES = "agent_rest_minutes"
REST_DEFAULT = 10
REST_CHOICES = (5, 10, 30, 60, 0)


def rest_minutes(config):
    """Minutes an idle chat's agent keeps running (0: until the chat ends)."""
    value = config.get(REST_MINUTES, REST_DEFAULT) if config is not None else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return REST_DEFAULT
    return value


# Settings → Agents → New chats → Keep one chat ready (off unless you turn it
# on; round 14's recommendation): after a reply, when there is room, one
# hidden chat with the agent and model for new chats starts, so the next new
# chat (Ask Agent on another page) doesn't wait 1-3 s for its agent to
# connect. Nothing is sent in it until a window takes it; unused, it stops
# after the idle time above (rest_minutes), and leaves no chat behind.
KEEP_READY = "agent_keep_ready"
# Room for it: this much memory free besides it (an idle agent with its
# Steed tools held 526 MB in round 11, which READY_MB rounds).
READY_ROOM_MB = 2048
READY_MB = 500


def keep_ready(config):
    """Whether one chat is kept ready (KEEP_READY)."""
    return bool(config.get(KEEP_READY, False)) if config is not None else False


def memory_free_mb():
    """The memory this computer has available, in MB (None: unknown)."""
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def tree_mb(pid):
    """The memory a process and the processes it started hold, in MB."""
    children = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", encoding="utf-8") as stat:
                parent = int(stat.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        children.setdefault(parent, []).append(int(entry))
    total, waiting = 0, [pid]
    while waiting:
        current = waiting.pop()
        try:
            with open(f"/proc/{current}/status", encoding="utf-8") as status:
                for line in status:
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1])
        except (OSError, ValueError, IndexError):
            pass
        waiting.extend(children.get(current, ()))
    return total // 1024


# A runaway guard, not a spending limit: the same Steed call refused this
# many times in a row within one reply stops the reply, with a line in the
# chat (round 12, ai: Codex was refused page.inspect again and again, and the
# chat went from 214k to 970k tokens with no answer).
RUNAWAY_REFUSALS = 3
# Refusals that pass by themselves (a page still loading or changed, another
# call still under way): not counted.
PASSING_REFUSALS = frozenset(
    {
        "stale_snapshot",
        "stale_capture",
        "page_not_ready",
        "request_in_progress",
        "request_queue_full",
        "request_queue_timeout",
        "native_input_timeout",
    }
)
# The journal's record of a reply stopped by the guard: {"command", "code"}.
RUNAWAY_EVENT = "reply.stopped_refused"
# And of one you stopped (Stop beside the message box), once it has stopped.
STOPPED_EVENT = "reply.stopped"

# Chats Steed runs at once. One nothing was sent in yet does not hold a place.
CHAT_LIMIT = 2
LIMIT_MESSAGE = (
    "You already have two chats going, the most Steed runs at once. Open one "
    "from Chats and choose Stop chat, then start the new one."
)
# Both chats are busy, so none can be ended for you (AgentSidebar.start_chat
# offers to end one that is waiting).
BUSY_MESSAGE = (
    "You already have two chats going and both are busy, the most Steed runs "
    "at once. Wait for one to finish, or open it from Chats and choose Stop "
    "chat."
)


def provider_callback(method):
    """Keep runtime/storage failures from escaping Qt signal delivery."""

    @wraps(method)
    def guarded(self, task_id, *args):
        try:
            return method(self, task_id, *args)
        except sqlite3.Error:
            self.service._fatal()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            self._failed(
                task_id,
                "Chat storage or delivery failed; existing work will not be retried.",
            )

    return guarded


AGENT_NAMES = {"codex": "Codex", "claude": "Claude Code"}


def chat_profile_of(sidebar):
    """The profile of the window a sidebar is in, or None."""
    window = getattr(sidebar, "browser_window", None)
    manager = getattr(window, "profile_manager", None)
    name = getattr(manager, "current_profile_name", None)
    return name if isinstance(name, str) else None


_SAVED_THREADS = set()


def codex_thread_saved(thread_id):
    """Whether Codex still has this thread saved (its rollout file under
    $CODEX_HOME/sessions, ~/.codex by default)."""
    if not isinstance(thread_id, str) or not re.fullmatch(
        r"[A-Za-z0-9-]{1,128}", thread_id
    ):
        return False
    if thread_id in _SAVED_THREADS:
        return True
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        found = any((home / "sessions").rglob(f"rollout-*{thread_id}.jsonl"))
    except OSError:
        return False
    if found:
        _SAVED_THREADS.add(thread_id)
    return found


def own_lookup(payload):
    """An agent's own web search, or its fetch of a public web page, as a
    permission request (Claude Code's WebSearch and WebFetch): {"tool",
    "query" or "url"}, else None."""
    from urllib.parse import urlsplit

    from browser.agents.tasks.task_policy import everyday_origin

    if not isinstance(payload, dict):
        return None
    if payload.get("method") != "item/permissions/requestApproval":
        return None
    permissions = (payload.get("params") or {}).get("permissions")
    if not isinstance(permissions, dict):
        return None
    tool, data = permissions.get("tool"), permissions.get("input")
    if not isinstance(data, dict):
        return None
    if tool == "WebSearch" and isinstance(data.get("query"), str):
        return {"tool": "search", "query": data["query"][:200]}
    url = data.get("url")
    if tool == "WebFetch" and isinstance(url, str):
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and everyday_origin(
            f"{parts.scheme}://{parts.netloc}"
        ):
            return {"tool": "fetch", "url": url[:300]}
    return None


class AgentProviders(QObject):
    changed = pyqtSignal()
    requested = pyqtSignal(str, str, object)
    replied = pyqtSignal(str)  # task id: its agent finished a reply
    # Today's reported cost passed the limit in Agent activity (cost, limit).
    cost_alert = pyqtSignal(float, float)
    # A chat passed the amount you asked to be asked at: it waits for you
    # (task id, its cost, the amount).
    cost_held = pyqtSignal(str, float, float)

    def __init__(self, registry, parent=None, *, factory=CodexProvider, factories=None):
        super().__init__(parent)
        self.registry = registry
        self.service = registry.tasks
        self.factories = {"codex": factory, "claude": ClaudeCodeProvider}
        self.factories.update(factories or {})
        self.chats = {}
        self.states = {}
        self.stopped = {}
        self.reported = {}
        self.model_reports = {}
        self.agent_names = {}
        # Chats that ended because their agent was not signed in (task ->
        # agent), and agents whose last chat did, with what to do (this run).
        self.signin = {}
        self.signed_out = {}
        # The latest note for a chat (its Steed tools failing to start).
        self.notes = {}
        # The tokens a reply under way has used so far (task -> usage report).
        self.spent_so_far = {}
        self.service.user_message_sent.connect(self._send)
        self.service.conversation_cleared.connect(self._clear)
        self.service.changed.connect(self._check_tasks)
        answered = getattr(self.service, "call_answered", None)
        if answered is not None:
            answered.connect(self._call_answered)
        paused = getattr(self.service, "agents_paused_changed", None)
        if paused is not None:
            paused.connect(self._agents_paused)
        self.flush_timer = QTimer(self)
        self.flush_timer.setInterval(100)
        self.flush_timer.timeout.connect(self._flush)
        # While a reply is under way: whether one has gone quiet (or a retry
        # didn't stop it), said as soon as it happens.
        self.quiet_timer = QTimer(self)
        self.quiet_timer.setInterval(5000)
        self.quiet_timer.timeout.connect(self._check_quiet)
        self._quiet_shown = frozenset()
        # Chats whose agent stopped while unused (task -> agent key): the
        # next message there starts it again.
        self.rested = {}
        # Chats kept ready (keep_ready) that no window has taken yet: not
        # listed anywhere until one does (claim).
        self.spares = set()
        self.rest_timer = QTimer(self)
        self.rest_timer.setInterval(30000)
        self.rest_timer.timeout.connect(self._rest_idle)

    def acp_agents(self):
        """ACP agents set up in Agents → ACP Agents (config "acp_agents")."""
        from browser.agents.providers.acp_provider import clean_agent

        config = getattr(self.registry, "config", None)
        found = []
        for entry in (config.get("acp_agents", []) if config else []) or []:
            try:
                found.append(clean_agent(entry))
            except ValueError:
                continue
        return found

    def _acp_factory(self, agent):
        if not isinstance(agent, str) or not agent.startswith("acp:"):
            return None
        entry = next(
            (a for a in self.acp_agents() if "acp:" + a["name"] == agent), None
        )
        if entry is None:
            return None
        from browser.agents.providers.acp_provider import AcpProvider

        return lambda parent: AcpProvider(
            parent, name=entry["name"], command=entry["command"]
        )

    def models(self):
        """Models Steed runs itself, set up in Agents → Models (config "models")."""
        from browser.agents.providers.model_assistant import clean_model

        config = getattr(self.registry, "config", None)
        found = []
        for entry in (config.get("models", []) if config else []) or []:
            try:
                found.append(clean_model(entry))
            except ValueError:
                continue
        return found

    def _model_factory(self, agent):
        if not isinstance(agent, str) or not agent.startswith("model:"):
            return None
        entry = next((m for m in self.models() if "model:" + m["name"] == agent), None)
        if entry is None:
            return None
        from browser.agents.providers.model_assistant import ModelAssistant

        return lambda parent: ModelAssistant(parent, entry=entry)

    def agent_choices(self):
        """[(key, name)] of every agent a new chat can use: your models first,
        then Codex and Claude Code (when installed) and any ACP agents."""
        return [(key, name) for key, name, _ in self.assistants()]

    def _installed(self, key):
        default = {"codex": CodexProvider, "claude": ClaudeCodeProvider}[key]
        if self.factories.get(key) is not default:
            return True  # Supplied by the caller (tests, embedders).
        return shutil.which("codex" if key == "codex" else "claude") is not None

    def assistants(self):
        """[(key, name, where)]: every assistant set up, and where it runs."""
        found = []
        for entry in self.models():
            host = urlsplit(entry["base_url"]).hostname
            where = (
                "On this computer"
                if host in ("localhost", "127.0.0.1", "::1")
                else "With your API key"
            )
            found.append(("model:" + entry["name"], entry["name"], where))
        found += [
            (key, AGENT_NAMES[key], "Coding agents")
            for key in ("codex", "claude")
            if self._installed(key)
        ]
        found += [
            ("acp:" + a["name"], a["name"], "Coding agents") for a in self.acp_agents()
        ]
        found += [
            ("web:" + site["name"], site["name"], "Chatbot websites")
            for site in self.website_chats()
        ]
        return found

    def website_chats(self):
        """Chatbot websites you added (config "website_chats"): opened in the
        sidebar, signed in as you; they reach Steed only through the relay."""
        from browser.agents.chat.website_chats import clean_website_chat

        config = getattr(self.registry, "config", None)
        found = []
        for entry in (config.get("website_chats", []) if config else []) or []:
            try:
                found.append(clean_website_chat(entry))
            except ValueError:
                continue
        return found

    def agent_label_for(self, task_id):
        """The agent's name for a chat's task."""
        return self.agent_names.get(task_id, "Your agent")

    def agent_label(self, agent):
        """The name shown for an agent key (built-in or an ACP agent)."""
        if agent in AGENT_NAMES:
            return AGENT_NAMES[agent]
        return agent.removeprefix("acp:").removeprefix("model:")

    @property
    def factory(self):
        """The Codex runtime factory, kept for callers that replace it."""
        return self.factories["codex"]

    @factory.setter
    def factory(self, value):
        self.factories["codex"] = value

    def keeps_chats(self):
        """Settings → Agents: new Claude Code and Codex chats are saved so
        they can continue after Steed closes (on unless turned off)."""
        config = getattr(self.registry, "config", None)
        return bool(
            config is not None
            and getattr(config, "config_dir", None)
            and config.get("keep_agent_chats", True)
        )

    def saved_session(self, task_id):
        """The saved conversation a chat was kept under, if any:
        {"agent", "session_id", "cwd"} (a Claude Code session or Codex thread)."""
        events = self.service.store.recent_events(
            task_id, limit=1, kinds=("agent.session",)
        )
        payload = events[-1].payload if events else {}
        return payload if payload.get("session_id") else None

    def continuable(self, task_id):
        """A closed chat whose saved conversation can carry on: its
        session (with the model the chat ran, when that was recorded), or
        None. A chat continues once; later it is the newer one."""
        try:
            task = self.service.store.get(task_id)
        except (KeyError, ValueError):
            return None
        if (
            task.status in ACTIVE_STATUSES
            or task_id in self.chats
            or task_id in self.service.store.continuations()
        ):
            return None
        saved = self.saved_session(task_id)
        if saved is None:
            return None
        model = {"model": saved["model"]} if "model" in saved else {}
        if saved.get("agent") == "codex":
            folder = saved.get("cwd")
            if not (folder and Path(folder).is_dir()) or not codex_thread_saved(
                saved["session_id"]
            ):
                return None
            return {
                "id": saved["session_id"],
                "cwd": folder,
                "agent": "codex",
                **model,
            }
        from browser.agents.providers.claude_sessions import find_session

        found = find_session(saved["session_id"])
        if found is None or found["cwd"] != saved.get("cwd"):
            return None
        return {**found, "agent": "claude", **model}

    def new_chat(
        self,
        model=None,
        agent="codex",
        resume=None,
        continues=None,
        starter=None,
        profile=None,
        spare=False,
    ):
        """Start a chat. resume: a Claude Code session id to continue as a
        copy; continues: a closed Steed chat whose saved conversation (Claude
        Code session or Codex thread) carries on; starter: the sidebar
        starting it, which takes along what it had typed in a chat closed to
        make room. profile: the profile the chat belongs to (else starter's
        window's, or the chat it continues'): only that profile's windows
        show it, and what it reads of your tabs is that profile's. spare: a
        chat kept ready, hidden until a window takes it (claim)."""
        require_owner_thread(self)
        self.service._usable()
        session = None
        if continues is not None:
            session = self.continuable(continues)
            if session is None:
                raise ValueError("This chat can no longer be continued.")
            agent = session["agent"]
        factory = (
            self.factories.get(agent)
            or self._acp_factory(agent)
            or self._model_factory(agent)
        )
        if factory is None:
            raise ValueError("Choose a supported agent")
        name = self.agent_label(agent)
        if continues is None and resume is not None:
            from browser.agents.providers.claude_sessions import find_session

            session = find_session(resume) if agent == "claude" else None
            if session is None:
                raise ValueError("That Claude Code session is no longer available.")
        if session is not None and model is None:
            # A conversation carried on runs the model it ran before, else
            # the one you chose for its agent (not the agent's own default).
            from browser.agents.providers.agent_models import chosen

            model = session.get("model") if "model" in session else None
            if "model" not in session:
                model = chosen(getattr(self.registry, "config", None), agent)
        if model is not None and (
            not isinstance(model, str)
            or re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,100}", model) is None
        ):
            raise ValueError(f"Choose a valid {name} model")
        if importlib.util.find_spec("mcp") is None:
            raise RuntimeError(
                "Install requirements/mcp.txt in Steed's environment first."
            )
        if self.full(starter):
            raise ValueError(LIMIT_MESSAGE)
        if len(self.chats) >= CHAT_LIMIT:
            # A chat nothing was sent in yet makes room for this one.
            self.close_unused(self.spare(starter), starter)
        # Chats connect with credentials of their own: outside agents stay
        # off unless you turned them on.
        self.registry.set_agent_access(True, outside=False)
        if continues is not None:
            objective = self.service.store.get(continues).objective
        elif session:
            objective = f"{name}: {session['title']}"[:200]
        else:
            objective = f"{name} conversation"
        task = self.service._create(objective)
        if continues is not None:
            self.service.store.record_event(
                task.task_id, "conversation.continues", {"task_id": continues}
            )
        profile = profile or chat_profile_of(starter)
        if profile is None and continues is not None:
            profile = self.service.store.chat_profile(continues)
        if profile and not is_private(profile):
            self.service.store.record_event(
                task.task_id, "chat.profile", {"profile": profile}
            )
        directory = tempfile.TemporaryDirectory(prefix="steed-agent-chat-")
        gateway = self.registry.agent_gateway
        token = None
        try:
            token = gateway.bind_task(task.task_id)
            binding = Path(directory.name) / "task-binding.json"
            # The chat's own credential, never the shared token: the agent's
            # own shell can read this file.
            save_json(
                binding,
                {"version": 2, "socket": gateway.socket_path, "chat": token},
            )
            driver = factory(self)
            driver.model = model
            if hasattr(driver, "own_web_search"):
                from browser.agents.access import access_levels

                driver.own_web_search = (
                    access_levels.own_web_search(getattr(self.registry, "config", None))
                    == "on"
                )
            if hasattr(driver, "tool_set"):
                from browser.agents.providers.claude_code_provider import chosen_tools

                driver.tool_set = chosen_tools(getattr(self.registry, "config", None))
            if hasattr(driver, "extras"):
                from browser.agents.providers.codex_provider import chosen_extras

                driver.extras = chosen_extras(getattr(self.registry, "config", None))
            if hasattr(driver, "effort"):
                from browser.agents.providers.agent_provider import (
                    chat_effort,
                    short_replies,
                )

                driver.effort = chat_effort(getattr(self.registry, "config", None))
                driver.short_replies = short_replies(
                    getattr(self.registry, "config", None)
                )
            driver.expected_task_id = task.task_id
            if session is not None and agent == "codex":
                driver.resume_thread = session["id"]
                driver.workdir = Path(session["cwd"])
                driver.keep = True
            elif session is not None:
                driver.resume = (session["id"], session["cwd"], continues is None)
            elif agent in ("claude", "codex") and self.keeps_chats():
                folder = Path(self.registry.config.config_dir) / "agent_chats"
                driver.workdir = folder / task.task_id
                driver.workdir.mkdir(mode=0o700, parents=True, exist_ok=True)
                driver.keep = True
            if hasattr(driver, "session_reported"):
                driver.session_reported.connect(
                    lambda sid: self._session_saved(task.task_id, sid)
                )
            chat = {
                "driver": driver,
                "directory": directory,
                "binding": token,
                "binding_file": binding,
                "gateway": gateway,
                "queue": deque(),
                "seen": set(),
                "current": None,
                "ready": False,
                "items": {},
                "bytes": 0,
                "discard_reply": False,
                "requests": {},
                "activity": "connecting",
                "agent": name,
                "agent_key": agent,
                # The model it runs; one chosen in the chat once accepted.
                "model": model,
                # A new conversation, not one carried on from before.
                "fresh": session is None,
                # A message waits to be sent in it once it connects.
                "held": False,
            }
            self.chats[task.task_id] = chat
            if spare:
                self.spares.add(task.task_id)
                self.service.store.record_event(task.task_id, "chat.spare", {})
            self.agent_names[task.task_id] = name
            self.states[task.task_id] = f"Starting {name}…"
            driver.request_resolved.connect(
                lambda request: self._resolve_request(task.task_id, request)
            )
            driver.requested.connect(
                lambda request, payload: self._request(task.task_id, request, payload)
            )
            driver.ready.connect(lambda: self._ready(task.task_id))
            driver.accepted.connect(
                lambda message: self._accepted(task.task_id, message)
            )
            driver.message.connect(
                lambda item, text, final: self._message(task.task_id, item, text, final)
            )
            driver.interim.connect(lambda items: self._interim(task.task_id, items))
            driver.activity.connect(lambda state: self._activity(task.task_id, state))
            driver.model_reported.connect(
                lambda report: self._model_reported(task.task_id, report)
            )
            driver.models_listed.connect(
                lambda models, current, agent=agent: self._models_listed(
                    agent, models, current
                )
            )
            driver.usage_reported.connect(
                lambda report: self._usage(task.task_id, report)
            )
            driver.usage_progress.connect(
                lambda report: self._progress(task.task_id, report)
            )
            driver.turn_done.connect(lambda: self._done(task.task_id))
            driver.alive.connect(lambda: self._alive(task.task_id))
            driver.noted.connect(lambda text: self._noted(task.task_id, text))
            driver.looked_up.connect(
                lambda lookup: self._looked_up(task.task_id, lookup)
            )
            driver.failed.connect(lambda error: self._failed(task.task_id, error))
            self.changed.emit()
            driver.start(gateway.discovery, binding)
        except Exception:
            if task.task_id in self.chats:
                self._failed(task.task_id, f"{name} could not be started.")
            else:
                if token is not None:
                    gateway.revoke_binding(token)
                directory.cleanup()
                self.service.cancel_task(task.task_id)
            raise
        return task.task_id

    def chat_model(self, task_id):
        """The model chosen for a live chat ("" for its agent's own
        default), or None for a chat Steed doesn't run."""
        chat = self.chats.get(task_id)
        if chat is None:
            return None
        return getattr(chat["driver"], "model", None) or ""

    def set_chat_model(self, task_id, model):
        """Another model for a live chat's next replies ("" or None: its
        agent's own default). Kept with its saved conversation, so the chat
        carries on with it after Steed closes."""
        require_owner_thread(self)
        from browser.agents.providers import agent_models

        chat = self.chats.get(task_id)
        if chat is None:
            raise ValueError("This chat has ended; start a new one.")
        if model and not agent_models.valid(model):
            raise ValueError("Model names are letters, digits, dots and dashes.")
        agent = chat["agent_key"]
        if not model and agent != "claude":
            # Only Claude Code goes back to its default by itself.
            model = agent_models.default_model(
                getattr(self.registry, "config", None), agent
            )
            if not model:
                raise ValueError(
                    f"{chat['agent']} didn't say which model is its default; "
                    "choose one by name."
                )
        chat["driver"].change_model(
            model or None, lambda: self._model_accepted(task_id, model or None)
        )
        self.changed.emit()

    def _model_accepted(self, task_id, model):
        """The agent took the model chosen in the chat: kept with its saved
        conversation (one it refused never is)."""
        chat = self.chats.get(task_id)
        if chat is None or self.service._closed or self.service.failure:
            return
        chat["model"] = model
        saved = self.saved_session(task_id)
        if saved is not None and saved.get("model") != model:
            try:
                self.service.store.record_event(
                    task_id, "agent.session", {**saved, "model": model}
                )
            except sqlite3.Error:
                self.service._fatal()
        self.changed.emit()

    def unused(self, task_id):
        """A live new chat nothing was sent in yet (nor waits to be)."""
        chat = self.chats.get(task_id)
        return bool(
            chat is not None
            and chat.get("fresh")
            and not chat["held"]
            and not chat["seen"]
            and not chat["requests"]
        )

    def hold(self, task_id):
        """A message waits to be sent in this chat once it connects: it is
        in use, so no other new chat takes it over or closes it to make room."""
        chat = self.chats.get(task_id)
        if chat is not None:
            chat["held"] = True

    def unused_chat(self, agent, model=None):
        """A live unused chat with this agent and model, to use for a new
        chat rather than starting another."""
        return next(
            (
                task_id
                for task_id, chat in self.chats.items()
                if self.unused(task_id)
                and chat["agent_key"] == agent
                and getattr(chat["driver"], "model", None) == model
            ),
            None,
        )

    def _new_chat_choice(self):
        """(agent, model) a new chat starts with: the agent chosen for new
        chats (else the first set up) and the model chosen for it."""
        from browser.agents.providers import agent_models

        config = getattr(self.registry, "config", None)
        choices = [key for key, _ in self.agent_choices()]
        saved = config.get("new_chat_agent") if config is not None else None
        agent = saved if saved in choices else next(iter(choices), None)
        if agent is None:
            return None, None
        return agent, agent_models.chosen(config, agent) if config is not None else None

    def ready(self):
        """The chat kept ready that is running now, or None."""
        return next((t for t in self.spares if t in self.chats), None)

    def _keep_one_ready(self):
        """After a reply: with Keep one chat ready on, start one hidden chat
        with the agent and model for new chats, when there is room (another
        chat may start and READY_ROOM_MB are free) and none is ready yet."""
        config = getattr(self.registry, "config", None)
        if (
            not keep_ready(config)
            or self.service._closed
            or self.service.failure
            or self.paused()
            or self.ready() is not None
            or len(self.chats) >= CHAT_LIMIT
        ):
            return
        agent, model = self._new_chat_choice()
        if agent is None or agent.startswith("web:"):
            return
        if self.unused_chat(agent, model) is not None:
            return  # One nothing was sent in is ready already.
        free = memory_free_mb()
        if free is not None and free < READY_ROOM_MB:
            return
        try:
            self.new_chat(model=model, agent=agent, spare=True)
        except (ValueError, RuntimeError, OSError, sqlite3.Error):
            return

    def claim(self, task_id, starter=None):
        """A window takes a chat kept ready as its new chat: it is listed from
        now on, and belongs to that window's profile."""
        if task_id not in self.spares:
            return
        self.spares.discard(task_id)
        profile = chat_profile_of(starter)
        if profile and not is_private(profile):
            try:
                self.service.store.record_event(
                    task_id, "chat.profile", {"profile": profile}
                )
            except sqlite3.Error:
                self.service._fatal()

    def ready_memory(self):
        """The memory the chat kept ready holds now, in MB (None: none)."""
        task_id = self.ready()
        process = (
            getattr(self.chats[task_id]["driver"], "process", None) if task_id else None
        )
        pid = process.processId() if process is not None else 0
        return tree_mb(pid) if pid else None

    def _discard_spare(self, task_id):
        """A chat kept ready that nobody took stops after the idle time; it
        leaves nothing listed (it was never yours)."""
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self.states[task_id] = f"{chat['agent']} kept ready, unused: stopped"
        self.stopped[task_id] = "closed"
        self._stop(task_id)
        self._end_chat(task_id, False)
        if not self.chats:
            self.rest_timer.stop()
        self.changed.emit()

    def _agents_paused(self, paused):
        """Pause All Agents is a kill switch: a reply under way stops (the
        chat stays), and messages wait until you resume; resuming sends
        them."""
        for task_id, chat in list(self.chats.items()):
            if not paused:
                self._next(task_id)
                continue
            if chat["current"] is None:
                continue
            try:
                stopping = chat["driver"].interrupt()
            except (RuntimeError, ValueError, OSError):
                stopping = False
            if stopping:
                self._noted(
                    task_id,
                    f"You paused agents: {chat['agent']} stopped its reply. "
                    "Messages you send wait until you resume.",
                )
        self.changed.emit()

    def paused(self):
        """Whether Pause All Agents holds the chats."""
        return bool(getattr(self.service, "agents_paused", False))

    def _noted(self, task_id, text):
        if task_id in self.chats and isinstance(text, str) and text:
            self.notes[task_id] = text[:400]
            self.changed.emit()

    def note(self, task_id):
        """The chat's latest note, until dismissed."""
        return self.notes.get(task_id, "")

    def dismiss_note(self, task_id):
        if self.notes.pop(task_id, None) is not None:
            self.changed.emit()

    def signin_needed(self, task_id):
        """The agent (its key) a chat ended for because it was not signed
        in, or None."""
        return self.signin.get(task_id)

    def signin_doubt(self, task_id):
        """For a live chat whose agent was not signed in last time (and has
        not answered since): what to do about it, else ""."""
        chat = self.chats.get(task_id)
        return self.signed_out.get(chat["agent_key"], "") if chat else ""

    def _typed_in(self, task_id, but=None):
        """Whether a window's sidebar (other than but) has an unsent draft
        for this chat: drafts are kept per window."""
        for owner in list(getattr(self.registry, "owners", ()) or ()):
            sidebar = getattr(owner.parent(), "agent_sidebar", None)
            if (
                sidebar is not None
                and sidebar is not but
                and sidebar.draft_of(task_id).strip()
            ):
                return True
        return False

    def spare(self, starter=None):
        """The chat to close to make room for a new one: one with nothing
        sent or typed in it (in any window) first, else one only starter (the
        sidebar starting the new chat) has typed in, as it takes that along.
        None when there is none: a chat typed in elsewhere stays."""
        free = [
            t for t in self.chats if self.unused(t) and not self._typed_in(t, starter)
        ]
        return next((t for t in free if not self._typed_in(t)), next(iter(free), None))

    def close_unused(self, task_id, starter=None):
        """Close a chat nothing was sent in (it stays listed, stopped), unless
        another window than starter's has something typed in it."""
        if not self.unused(task_id) or self._typed_in(task_id, starter):
            return
        self.states[task_id] = f"{self.chats[task_id]['agent']} chat closed unused"
        self.stopped[task_id] = "closed"
        self._stop(task_id)
        # Closed for the chat starting, not because Steed closed (round 10:
        # Approvals said "Stopped when Steed closed" though it never did).
        self._end_chat(task_id, False, "room")
        self.changed.emit()

    def full(self, starter=None):
        """No room for another chat: as many going as Steed runs, each in use
        (or typed in, in a window other than starter's)."""
        return len(self.chats) >= CHAT_LIMIT and self.spare(starter) is None

    def idle(self, starter=None):
        """Chats waiting for you, the one used longest ago first: connected,
        no reply under way, nothing queued or asked, and nothing typed in
        them in a window other than starter's. One can end to make room for
        a new chat (end_idle)."""

        def used(task_id):
            try:
                return self.service.store.get(task_id).updated_at
            except (sqlite3.Error, KeyError, ValueError):
                return ""

        waiting = [
            task_id
            for task_id, chat in self.chats.items()
            if chat["ready"]
            and chat["current"] is None
            and not chat["queue"]
            and not chat["requests"]
            and not self._typed_in(task_id, starter)
        ]
        return sorted(waiting, key=used)

    def end_idle(self, task_id, starter=None):
        """End a chat that is waiting for you, to make room for a new one. It
        stays in the chat list, closed, and can carry on later where its
        agent saved it. True once ended."""
        require_owner_thread(self)
        if task_id not in self.idle(starter):
            return False
        self.states[task_id] = f"{self.chats[task_id]['agent']} chat closed for room"
        self.stopped[task_id] = "closed"
        self._stop(task_id)
        self._end_chat(task_id, False, "room")
        self.changed.emit()
        return True

    def _rest_idle(self):
        """Stop the agents of chats left unused for rest_minutes: nothing
        under way, queued, asked or typed, no tab handed over. A chat whose
        conversation was saved carries on from it with your next message;
        one nothing was said in starts afresh. A chat whose conversation
        can't carry on keeps its agent."""
        minutes = rest_minutes(getattr(self.registry, "config", None))
        if not minutes or self.service._closed or self.service.failure:
            return
        now = time.time()
        live_tabs = getattr(self.service, "live_tabs", None)
        for task_id, chat in list(self.chats.items()):
            last = max(chat.get("used_at", now), self.reported.get(task_id, 0.0))
            if (
                now - last < minutes * 60
                or not chat["ready"]
                or chat["current"] is not None
                or chat["queue"]
                or chat["requests"]
                or chat["held"]
                or chat.get("cost_held")
                or self._typed_in(task_id)
                or (live_tabs is not None and live_tabs.controlled(task_id))
            ):
                continue
            if task_id in self.spares:
                self._discard_spare(task_id)
            elif self.unused(task_id) or self.saved_session(task_id):
                self.rest(task_id)

    def rest(self, task_id):
        """Stop a chat's agent to free its memory (it was unused a while):
        the chat stays, closed as "rested", and its next message starts the
        agent again (AgentSidebar). True once stopped."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        if chat is None or chat["current"] is not None:
            return False
        self.states[task_id] = f"{chat['agent']} stopped to free memory"
        self.stopped[task_id] = "rested"
        self.rested[task_id] = chat["agent_key"]
        self._stop(task_id)
        self._end_chat(task_id, False, "rested")
        if not self.chats:
            self.rest_timer.stop()
        self.changed.emit()
        return True

    def set_aside(self, task_id, starter=None):
        """Rest a chat waiting for you, to make room for a new one, when it
        can carry on: its conversation was saved (or nothing was sent in it),
        so its next message starts it again where it left off. Not one
        holding tabs you handed it, or a message or answer waiting. True once
        rested (round 12, ai: "Close a chat?" came over Summarise my tabs, a
        dialog over a dialog, and a chat had to close)."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        live_tabs = getattr(self.service, "live_tabs", None)
        if (
            chat is None
            or task_id not in self.idle(starter)
            or chat["held"]
            or chat.get("cost_held")
            or (live_tabs is not None and live_tabs.controlled(task_id))
            or not (self.unused(task_id) or self.saved_session(task_id))
            or not self.rest(task_id)
        ):
            return False
        self.states[task_id] = f"{chat['agent']} paused to make room for another chat"
        return True

    def replace(self, task_id, starter=None):
        """Close a chat that another agent's chat replaces (you chose to
        switch, and were told it closes), even mid-reply, to make room: it
        stays in the chat list, closed, and can carry on later where its
        agent saved it (round 11: switching from a Codex chat that never
        answered made you close another chat first). True once closed."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        if chat is None:
            return False
        self.states[task_id] = f"{chat['agent']} chat closed for room"
        self.stopped[task_id] = "closed"
        busy = chat["current"] is not None
        self._stop(task_id)
        self._end_chat(task_id, busy, "room")
        self.changed.emit()
        return True

    def _session_saved(self, task_id, session_id):
        chat = self.chats.get(task_id)
        if chat is None or self.service._closed or self.service.failure:
            return
        try:
            self.service.store.record_event(
                task_id,
                "agent.session",
                {
                    "agent": chat["agent_key"],
                    "session_id": session_id,
                    "cwd": str(chat["driver"].cwd),
                    # What it runs (as last accepted), so a continued chat
                    # runs the same.
                    "model": chat.get("model"),
                },
            )
        except sqlite3.Error:
            self.service._fatal()

    @provider_callback
    def _request(self, task_id, request_id, payload):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self._report(task_id)
        lookup = own_lookup(payload)
        method = payload.get("method", "") if isinstance(payload, dict) else ""
        if task_id in getattr(self.service, "denied_chats", ()) and str(
            method
        ).endswith("/requestApproval"):
            # Deny everything from this chat: what its agent asks for itself
            # (its own web search or fetch, a command) is refused too, at
            # once, without a popup, until a new chat.
            chat["driver"].respond(
                request_id,
                {"permissions": {}, "scope": "turn"}
                if method == "item/permissions/requestApproval"
                else {"decision": "decline"},
            )
            try:
                self.service.store.record_event(
                    task_id,
                    "agent.request_refused",
                    {"agent": chat["agent"], "reason": "denied_for_chat"},
                )
            except sqlite3.Error:
                self.service._fatal()
                return
            self.changed.emit()
            return
        if lookup is not None and self._public_lookups(task_id, lookup):
            # The agent's own web search, or its fetch of a public page: no
            # sign-ins go with it, so it is reading public sites (your mode
            # and site rules decide, as for an agent's own window in Steed).
            chat["driver"].respond(
                request_id, {"permissions": payload["params"]["permissions"]}
            )
            try:
                self.service.store.record_event(
                    task_id, "agent.web_lookup", {"agent": chat["agent"], **lookup}
                )
            except sqlite3.Error:
                self.service._fatal()
                return
            self.changed.emit()
            return
        chat["requests"][request_id] = {"payload": payload, "claimed": False}
        self.states[task_id] = f"{chat['agent']} needs your input"
        self.requested.emit(task_id, request_id, payload)
        self.changed.emit()

    def _public_lookups(self, task_id, lookup):
        """Whether the agent's own search or fetch of a public page goes
        without a popup: as reading public sites in its own window (your
        mode and site rules decide)."""
        from urllib.parse import urlsplit

        from browser.agents.access import access_levels

        config = getattr(self.registry, "config", None)
        always_asks = getattr(self.service, "always_asks", None)
        if task_id in getattr(self.service, "denied_chats", ()) or (
            always_asks is not None and always_asks(task_id)
        ):
            return False
        host = urlsplit(lookup["url"]).hostname if "url" in lookup else None
        site = access_levels.sites_rule(config, [host]) if host and config else None
        if site in ("never", "ask"):
            return False
        return (
            site == "allow"
            or access_levels.agent_mode(config) != "ask"
            or bool(getattr(self.service, "auto_approve_requests", False))
        )

    def _resolve_request(self, task_id, request_id):
        chat = self.chats.get(task_id)
        if chat is not None:
            self._report(task_id)
            chat["requests"].pop(request_id, None)
            self.changed.emit()

    def claim_request(self, task_id, request_id):
        chat = self.chats.get(task_id)
        request = chat["requests"].get(request_id) if chat else None
        if request is None or request["claimed"]:
            return False
        request["claimed"] = True
        return True

    def respond(self, task_id, request_id, result):
        chat = self.chats.get(task_id)
        if chat is None or request_id not in chat["requests"]:
            raise ValueError("Agent request is no longer active")
        chat["driver"].respond(request_id, result)
        chat["requests"].pop(request_id)
        name = chat["agent"]
        self.states[task_id] = (
            f"{name} replying…" if chat["current"] else f"{name} ready"
        )
        self.changed.emit()

    def status(self, task_id):
        return self.states.get(task_id, "")

    def connection(self, task_id):
        """Why a conversation is reachable, without inferring any model state."""
        chat = self.chats.get(task_id)
        return {
            "live": chat is not None,
            "reason": "" if chat is not None else self.stopped.get(task_id, ""),
            "detail": self.states.get(task_id, ""),
            "reported_at": self.reported.get(task_id),
            "queued": len(chat["queue"]) if chat is not None else 0,
            "requests": len(chat["requests"]) if chat is not None else 0,
        }

    def _alive(self, task_id):
        """Its agent said something: a quiet reply is quiet no longer."""
        if task_id in self.chats:
            self._report(task_id)
            if task_id in self._quiet_shown:
                self._check_quiet()

    def quiet(self, task_id):
        """How many seconds the reply under way has gone with no sign of life
        from its agent (nothing it wrote, no step in the task's journal), once
        that is QUIET_SECONDS or more; else None: no reply under way, it waits
        for you (a question, Pause All Agents, the cost you chose), it is
        being retried, or it spoke lately."""
        chat = self.chats.get(task_id)
        if (
            chat is None
            or chat["current"] is None
            or chat["requests"]
            or chat.get("cost_held")
            or chat.get("retry") is not None
            or self.paused()
        ):
            return None
        last = max(self.reported.get(task_id, 0.0), chat.get("sent_at", 0.0))
        try:
            events = self.service.store.recent_events(task_id, limit=1)
        except (sqlite3.Error, KeyError, ValueError):
            events = []
        if events:
            from datetime import datetime

            try:
                last = max(
                    last, datetime.fromisoformat(events[-1].created_at).timestamp()
                )
            except (TypeError, ValueError):
                pass
        gone = time.time() - last
        return int(gone) if gone >= QUIET_SECONDS else None

    def _check_quiet(self):
        """Every few seconds while replies are under way: a reply that went
        quiet (or spoke again) is redrawn; one a retry didn't stop in time
        closes, its conversation kept to continue."""
        now = time.time()
        for task_id, chat in list(self.chats.items()):
            started = chat.get("retry_at")
            if (
                chat.get("retry") is not None
                and started is not None
                and now - started > RETRY_SECONDS
            ):
                self._failed(
                    task_id,
                    f"{chat['agent']} didn't answer, nor stop when asked, so Steed "
                    "closed this chat.",
                )
        shown = frozenset(t for t in self.chats if self.quiet(t) is not None)
        if shown != self._quiet_shown:
            self._quiet_shown = shown
            self.changed.emit()
        if not any(chat["current"] for chat in self.chats.values()):
            self.quiet_timer.stop()

    def stop_reply(self, task_id, *, by_you=True):
        """Trusted UI only: stop the reply under way, keeping the chat (its
        turn ends as interrupted, as Pause All Agents stops it). True once
        asked. by_you: you pressed Stop, and the chat says so under what it
        had said (round 18, ai: a stopped reply, cut off mid-word, looked
        finished); the runaway guard and Retry say why in words of their
        own."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        if chat is None or chat["current"] is None:
            return False
        try:
            asked = bool(chat["driver"].interrupt())
        except (RuntimeError, ValueError, OSError):
            return False
        if asked and by_you:
            chat["stopped_by_you"] = True
        return asked

    def _call_answered(self, task_id, command, code):
        """A Steed call of a chat's agent was answered (code "": done). The
        same call refused RUNAWAY_REFUSALS times in a row in one reply stops
        the reply, with a line in the chat saying what it kept asking for."""
        chat = self.chats.get(task_id)
        if chat is None or chat["current"] is None or code in PASSING_REFUSALS:
            return
        refused = chat.setdefault("refused", {})
        if not code:
            refused.pop(command, None)
            return
        refused[command] = refused.get(command, 0) + 1
        if refused[command] < RUNAWAY_REFUSALS or chat.get("runaway"):
            return
        chat["runaway"] = True
        try:
            self.service.store.record_event(
                task_id, RUNAWAY_EVENT, {"command": command[:64], "code": code[:64]}
            )
        except (sqlite3.Error, KeyError, ValueError):
            pass
        self.stop_reply(task_id, by_you=False)
        self.service.changed.emit()
        self.changed.emit()

    def retry(self, task_id):
        """Trusted UI only: stop a reply that went quiet and send its message
        again once it has stopped. A reply that doesn't stop within
        RETRY_SECONDS closes the chat (its conversation is kept to continue).
        True once asked."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        if chat is None or chat["current"] is None or chat.get("retry") is not None:
            return False
        chat["retry"], chat["retry_at"] = chat["current"], time.time()
        if not self.stop_reply(task_id, by_you=False):
            chat["retry"] = chat["retry_at"] = None
            return False
        self._noted(
            task_id,
            f"Asking {chat['agent']} again: it stops the reply that went quiet, "
            "then gets your message once more.",
        )
        self.changed.emit()
        return True

    def _report(self, task_id):
        """Note that the runtime reported something for this conversation."""
        self.reported.pop(task_id, None)
        self.reported[task_id] = time.time()
        while len(self.reported) > REPORTED_LIMIT:
            self.reported.pop(next(iter(self.reported)))

    def can_send(self, task_id):
        return task_id not in self.states or bool(
            self.chats.get(task_id, {}).get("ready")
        )

    def activity(self, task_id):
        """Transient UI state; never infer another client's execution from reads."""
        chat = self.chats.get(task_id)
        if chat is None:
            return None
        state = "waiting" if chat["requests"] else chat["activity"]
        return {"state": state, "queued": len(chat["queue"]), "agent": chat["agent"]}

    def model_info(self, task_id):
        """Only runtime reports count; the requested/default selection is no proof."""
        report = self.model_reports.get(task_id)
        if report is None:
            return None
        return {
            **report,
            "live": task_id in self.chats,
            "agent": self.agent_names.get(task_id, "the agent"),
        }

    def agent_name(self, task_id):
        return self.agent_names.get(task_id)

    def delivery(self, task_id, message_id):
        chat = self.chats.get(task_id)
        if chat is None:
            return None
        current = chat["current"]
        if current is not None and current["message_id"] == message_id:
            return "Awaiting acceptance"
        if any(message["message_id"] == message_id for message in chat["queue"]):
            # Past the cost you chose to be asked at, it waits for you.
            return (
                "Waits for you to keep going"
                if chat.get("cost_held")
                else ("Queued for agent")
            )
        return None

    def _progress(self, task_id, report):
        """A reply under way used more: the chat's total grows as it works."""
        if task_id in self.chats and isinstance(report, dict):
            self.spent_so_far[task_id] = report
            self.changed.emit()

    def so_far(self, task_id):
        """The tokens the reply under way has used so far, or None (no reply
        under way: what it used is in the journal, as Agent activity counts)."""
        chat = self.chats.get(task_id)
        if chat is None or chat["current"] is None:
            return None
        return self.spent_so_far.get(task_id)

    def _looked_up(self, task_id, lookup):
        """The agent's own web search or fetch, outside Steed: kept in the
        journal so Agent activity lists it."""
        chat = self.chats.get(task_id)
        if chat is None or not isinstance(lookup, dict) or self.service._closed:
            return
        try:
            self.service.store.record_event(
                task_id, "agent.web_lookup", {"agent": chat["agent"], **lookup}
            )
        except sqlite3.Error:
            self.service._fatal()
            return
        self.changed.emit()

    def _usage(self, task_id, report):
        """Keep what a turn used in the task's journal (for Agent activity)."""
        self.spent_so_far.pop(task_id, None)
        chat = self.chats.get(task_id)
        if chat is None or self.service._closed or self.service.failure:
            return
        model = (self.model_reports.get(task_id) or {}).get("model")
        try:
            self.service.store.record_event(
                task_id,
                "agent.usage",
                {
                    **report,
                    "agent": chat["agent"],
                    **({"model": str(model)[:80]} if model else {}),
                },
            )
        except sqlite3.Error:
            self.service._fatal()
            return
        if "cost_usd" in report:
            self._check_cost()
            self._check_chat_cost(task_id)

    def _check_chat_cost(self, task_id):
        """Past the amount you asked to be asked at (Agent activity): the
        chat waits, whatever you send it, until you say to keep going."""
        from browser.agents.providers.agent_activity import chat_cost, chat_cost_ask

        chat = self.chats.get(task_id)
        limit = chat_cost_ask(getattr(self.registry, "config", None))
        if chat is None or limit <= 0:
            return
        try:
            spent = chat_cost(self.service.store, task_id)
        except (sqlite3.Error, RuntimeError):
            return
        if spent >= max(limit, chat.get("cost_allowed", 0.0)):
            chat["cost_held"] = (spent, limit)
            self.changed.emit()
            self.cost_held.emit(task_id, spent, limit)

    def cost_hold(self, task_id):
        """(cost, amount) while a chat waits for you over its cost, or None."""
        return (self.chats.get(task_id) or {}).get("cost_held")

    def keep_going(self, task_id):
        """Trusted UI only: the chat may carry on, until it has spent as much
        again (the amount you chose) and asks once more."""
        require_owner_thread(self)
        chat = self.chats.get(task_id)
        held = chat and chat.get("cost_held")
        if not held:
            return
        spent, limit = held
        chat["cost_allowed"] = spent + limit
        chat["cost_held"] = None
        self.changed.emit()
        self._next(task_id)

    def _check_cost(self):
        """Once a day: say so when today's reported cost passes the limit."""
        from datetime import date

        from browser.agents.providers.agent_activity import cost_alert, cost_on

        limit = cost_alert(getattr(self.registry, "config", None))
        today = date.today()
        if limit <= 0 or getattr(self, "_cost_alerted", None) == (today, limit):
            return
        try:
            spent = cost_on(self.service.store, today)
        except (sqlite3.Error, RuntimeError):
            return
        if spent >= limit:
            self._cost_alerted = (today, limit)
            self.cost_alert.emit(spent, limit)

    def _models_listed(self, agent, models, current):
        """Kept for the model choice of this agent's next chats."""
        config = getattr(self.registry, "config", None)
        if config is None or not hasattr(config, "set"):
            return
        from browser.agents.providers.agent_models import remember_list

        remember_list(config, agent, models, current)
        self.changed.emit()

    def _model_reported(self, task_id, report):
        if task_id not in self.chats:
            return
        self._report(task_id)
        if report is None:
            self.model_reports.pop(task_id, None)
        else:
            self.model_reports[task_id] = dict(report)
        self.changed.emit()

    def _activity(self, task_id, state):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self._report(task_id)
        if (
            chat["current"]
            and state
            in (
                "thinking",
                "working",
                "replying",
            )
            and chat["activity"] != state
        ):
            chat["activity"] = state
            self.changed.emit()

    @provider_callback
    def _ready(self, task_id, attempt=0):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        bound = getattr(chat["driver"], "bound_task_id", None) == task_id
        attempts = getattr(chat["driver"], "connect_attempts", 20)
        if bound and task_id not in self.service.external_tasks and attempt < attempts:
            # The runtime can report its MCP server before the gateway's Qt
            # callback records the connection; wait briefly, never assume it.
            QTimer.singleShot(100, lambda: self._ready(task_id, attempt + 1))
            return
        if not bound or task_id not in self.service.external_tasks:
            self._failed(task_id, f"{chat['agent']} connected to an unexpected task.")
            return
        self._report(task_id)
        chat["ready"] = True
        chat["activity"] = "ready"
        chat["used_at"] = time.time()
        if not self.rest_timer.isActive():
            self.rest_timer.start()
        chat["binding_file"].unlink(missing_ok=True)
        self.states[task_id] = f"{chat['agent']} ready"
        self.changed.emit()
        self._next(task_id)

    @provider_callback
    def _send(self, task_id, message):
        chat = self.chats.get(task_id)
        if chat is None or message["message_id"] in chat["seen"]:
            return
        # Messages can arrive between the gateway connection and the agent's
        # handshake; _ready drains them in order.
        chat["seen"].add(message["message_id"])
        chat["queue"].append(message)
        self._next(task_id)
        self.changed.emit()

    @provider_callback
    def _next(self, task_id):
        chat = self.chats.get(task_id)
        if (
            chat is None
            or not chat["ready"]
            or chat["current"]
            or not chat["queue"]
            or chat.get("cost_held")
            # Pause All Agents: your messages wait until you resume.
            or self.paused()
        ):
            return
        message = chat["queue"].popleft()
        # Clearing a queued message removes it from future model input as well.
        row = self.service.store._db.execute(
            "SELECT state FROM task_messages WHERE task_id=? AND message_id=?",
            (task_id, message["message_id"]),
        ).fetchone()
        if row is None or row[0] == "cleared":
            QTimer.singleShot(0, lambda: self._next(task_id))
            return
        chat["current"] = message
        # Each reply starts with no refusals counted (the runaway guard).
        chat["refused"], chat["runaway"] = {}, False
        chat["sent_at"] = chat["used_at"] = time.time()
        if not self.quiet_timer.isActive():
            self.quiet_timer.start()
        chat["activity"] = "sending"
        self.states[task_id] = f"{chat['agent']} replying… (follow-up messages queue)"
        self.changed.emit()
        text = message["text"]
        live_tabs = getattr(self.service, "live_tabs", None)
        if live_tabs is not None and not str(chat.get("agent_key", "")).startswith(
            ("model:", "web:")
        ):
            # Tabs the person handed over (or took back) since its last
            # message: said first, so it works in them (agents with tools).
            note = live_tabs.handover_note(task_id, chat.setdefault("told_tabs", set()))
            if note:
                text = note + "\n\n" + text
        try:
            # A page this chat already had, word for word, goes as a note
            # rather than its text again.
            text = without_repeated_pages(text, chat.setdefault("page_texts", {}))
            chat["driver"].send(message["message_id"], text)
        except (RuntimeError, ValueError, OSError):
            self._failed(
                task_id,
                f"{chat['agent']} could not accept this message; it will not be retried.",
            )

    @provider_callback
    def _accepted(self, task_id, message_id):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self._report(task_id)
        if chat["current"] is None or chat["current"]["message_id"] != message_id:
            self._failed(
                task_id, "Unexpected agent turn; messages will not be retried."
            )
            return
        chat["activity"] = "thinking"
        self.service.messages.acknowledge(task_id, {"messages": [chat["current"]]})
        self.service.changed.emit()

    def _message(self, task_id, item_id, text, final):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self._report(task_id)
        if chat["discard_reply"]:
            return
        try:
            if (
                not chat["current"]
                or not isinstance(item_id, str)
                or not 1 <= len(item_id) <= 128
                or not isinstance(text, str)
            ):
                raise ValueError("Unexpected reply")
            key = (chat["current"]["message_id"], item_id)
            if key not in chat["items"] and len(chat["items"]) >= 256:
                raise ValueError("Reply item limit")
            item = chat["items"].setdefault(
                key, {"text": "", "final": False, "chunks": []}
            )
            previous = item["text"]
            combined = text if final else previous + text
            if not combined.startswith(previous) or (
                item["final"] and combined != previous
            ):
                raise ValueError("Reply changed after streaming")
            chat["bytes"] += len(combined.encode()) - len(previous.encode())
            if chat["bytes"] > TASK_BYTES:
                raise ValueError("Reply budget exceeded")
            item.update(text=combined, final=final)
            if final:
                self._flush_task(task_id)
            else:
                if not self.flush_timer.isActive():
                    self.flush_timer.start()
        except (ValueError, RuntimeError, sqlite3.Error):
            self._failed(
                task_id,
                "The reply exceeded chat limits or changed unexpectedly; no work will be retried.",
            )

    def _interim(self, task_id, items):
        """Text the agent wrote before a tool call in the same turn: its
        working notes, which the chat shows as a quiet line, not a reply."""
        chat = self.chats.get(task_id)
        if chat is None or not chat["current"] or chat["discard_reply"]:
            return
        try:
            self._flush_task(task_id)
            ids = [
                chunk["id"]
                for item in (items if isinstance(items, list) else [])
                for chunk in (
                    chat["items"].get((chat["current"]["message_id"], item)) or {}
                ).get("chunks", [])
            ]
            if ids:
                self.service.messages.mark_progress(task_id, ids)
                self.service.changed.emit()
        except (ValueError, RuntimeError, sqlite3.Error):
            pass  # Shown as a reply, as before.

    def _flush(self):
        for task_id in tuple(self.chats):
            try:
                self._flush_task(task_id)
            except (ValueError, RuntimeError, sqlite3.Error):
                self._failed(
                    task_id, "Chat storage is unavailable; no work will be retried."
                )

    def _clear(self, task_id):
        chat = self.chats.get(task_id)
        if chat is not None:
            chat["queue"].clear()
            chat["items"].clear()
            chat["discard_reply"] = chat["current"] is not None

    def _flush_task(self, task_id):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        changed = False
        for item in chat["items"].values():
            raw = item["text"].encode()
            parts = []
            while raw:
                end = min(MESSAGE_BYTES, len(raw))
                while end < len(raw) and raw[end] & 0xC0 == 0x80:
                    end -= 1
                parts.append(raw[:end].decode())
                raw = raw[end:]
            for index, part in enumerate(parts):
                state = (
                    "complete"
                    if item["final"] or index < len(parts) - 1
                    else "streaming"
                )
                if index == len(item["chunks"]):
                    item["chunks"].append(
                        {
                            "id": "agent_" + uuid4().hex,
                            "revision": -1,
                            "text": "",
                            "state": "streaming",
                        }
                    )
                chunk = item["chunks"][index]
                if chunk["text"] == part and chunk["state"] == state:
                    continue
                revision = chunk["revision"] + 1
                self.service.messages.post_agent(
                    task_id, chunk["id"], part, revision, state
                )
                chunk.update(revision=revision, text=part, state=state)
                changed = True
        if changed:
            self.service.changed.emit()

    def _done(self, task_id):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        self._report(task_id)
        try:
            for item in chat["items"].values():
                item["final"] = True
            self._flush_task(task_id)
            if chat.pop("stopped_by_you", False):
                # After what it said: the chat's line comes under it.
                self.service.store.record_event(task_id, STOPPED_EVENT, {})
            chat["current"] = None
            chat["activity"] = "ready"
            chat["discard_reply"] = False
            chat["items"].clear()
            chat["used_at"] = time.time()
            again, chat["retry"], chat["retry_at"] = chat.get("retry"), None, None
            if again is not None:
                # Retry: the reply that went quiet stopped; its message goes
                # again, before anything queued after it.
                chat["queue"].appendleft(again)
                self.notes.pop(task_id, None)
            self.signed_out.pop(chat["agent_key"], None)  # It answered: signed in.
            self.states[task_id] = f"{chat['agent']} ready"
            self.changed.emit()
            self.replied.emit(task_id)
            # Let the provider consume the rest of its notification batch first.
            QTimer.singleShot(0, lambda: self._next(task_id))
            # Keep one chat ready: the next new chat connects at once.
            QTimer.singleShot(0, self._keep_one_ready)
        except (ValueError, RuntimeError, sqlite3.Error):
            self._failed(
                task_id, "Chat storage is unavailable; no work will be retried."
            )

    def _failed(self, task_id, error):
        chat = self.chats.get(task_id)
        if chat is None:
            return
        if getattr(chat["driver"], "signin_failed", False):
            self.signin[task_id] = chat["agent_key"]
            self.signed_out[chat["agent_key"]] = error
        self.stopped[task_id] = "failed"
        self.states[task_id] = error
        self._stop(task_id)
        self._end_chat(task_id, chat["current"] is not None)
        self.changed.emit()

    def _end_chat(self, task_id, interrupted, reason=""):
        """A turn cut off mid-flight, or a chat Steed closed, is an
        interruption, never a cancellation the person did not ask for."""
        if self.service._closed or self.service.failure:
            return
        try:
            if self.service.store.get(task_id).status not in ACTIVE_STATUSES:
                return
            if interrupted or reason:
                self.service.interrupt_task(task_id, reason)
            else:
                self.service.cancel_task(task_id)
        except sqlite3.Error:
            self.service._fatal()

    def _stop(self, task_id):
        chat = self.chats.pop(task_id, None)
        if chat is None:
            return
        chat["gateway"].revoke_binding(chat["binding"])
        chat["gateway"].end_chat(task_id)
        chat["driver"].stop()
        chat["driver"].deleteLater()
        chat["directory"].cleanup()
        if not self.chats:
            self.flush_timer.stop()

    def _check_tasks(self):
        try:
            for task_id in tuple(self.chats):
                if (
                    self.service._closed
                    or self.service.failure
                    or self.service.store.get(task_id).status not in ACTIVE_STATUSES
                ):
                    self.stopped[task_id] = "ended"
                    self.states[task_id] = f"{self.chats[task_id]['agent']} chat ended"
                    self._stop(task_id)
                    self.changed.emit()
        except sqlite3.Error:
            self.service._fatal()

    def close(self):
        require_owner_thread(self)
        for task_id in tuple(self.chats):
            self.stopped[task_id] = "closed"
            self.states[task_id] = f"{self.chats[task_id]['agent']} disconnected"
            chat = self.chats.get(task_id)
            self._stop(task_id)
            self._end_chat(
                task_id, chat is not None and chat["current"] is not None, "closed"
            )
        self.changed.emit()
