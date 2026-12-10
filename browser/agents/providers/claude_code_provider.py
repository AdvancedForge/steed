"""Dedicated Claude Code child speaking its stream-json SDK protocol."""

import json
import os
import re
import shutil
import signal
import sys
import time
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QProcess, QProcessEnvironment, QTimer, pyqtSignal

from browser import paths
from browser.agents.gateway.command_broker import require_owner_thread
from browser.agents.pages.tab_reading import PAGE_RULE
from browser.agents.providers.agent_activity import plan_name, remember_billing
from browser.agents.providers.agent_provider import (
    CHAT_BASICS,
    PLAIN_WORDS,
    SHORT_REPLIES,
    AgentProvider,
    count,
    signin_problem,
    steed_answer,
    tools_note,
    usage,
    wrong_call,
)
from browser.agents.providers.codex_provider import NO_OWN_SEARCH, runtime_name
from browser.i18n import N_

LINE_LIMIT = 1024 * 1024
# Steed's connection in a chat (see ClaudeCodeProvider.server_name).
CHAT_SERVER = "steed_chat"
PREVIEW_LIMIT = 32 * 1024
# Steed captures assistant text itself and the chat task is already bound.
EXCLUDED_TOOLS = (
    "steed_task_start",
    "steed_task_resume",
    "steed_conversation_reply",
    "steed_conversation_wait",
)
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
# Its own web search and fetch, left out when you turn them off in Steed.
OWN_WEB_TOOLS = ("WebSearch", "WebFetch")
# What Claude Code brings to a Steed chat (Settings → Agents → New chats → Claude Code's
# tools; config claude_code_tools). Every one of its tools is described in
# every request a turn makes, and a page question makes several: its tools
# for files and the web are what a browser chat uses, not its skills,
# subagents, workflows and wake-ups (about 40% of what each request carried
# before Steed asked a thing), nor its shell: in a browser chat Bash only
# ever asked the person to allow a raw command line (round 9: jq and python
# over a page read Steed had sent whole). "all" keeps everything; a list is
# your own choice of its tool names (Bash among them if you like).
CLAUDE_TOOLS = "claude_code_tools"
BROWSING_TOOLS = (
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "NotebookEdit",
    "WebSearch",
    "WebFetch",
    "AskUserQuestion",
    "TodoWrite",
)
TOOL_SETS = (
    ("browsing", N_("What a browser chat needs (costs less)")),
    ("all", N_("All of Claude Code's (skills, subagents, your MCP servers)")),
)
# What else a browser chat leaves out of Claude Code's own setup with the
# default tools (round 13, measured with its /context): your other MCP
# servers, whose instructions and tools went in every request (4,786 tokens
# on a computer with Claude's apps and a few plugins connected), and its
# auto memory (864 tokens of instructions a request, and memory notes it
# might write; each Steed chat has a folder of its own, so it never recalls
# them in another chat anyway). "all" and your own list keep both.
LEAN_ARGUMENTS = ("--strict-mcp-config",)
LEAN_ENVIRONMENT = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
TOOL_NAME_RULE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
MOST_TOOLS = 60


def chosen_tools(config):
    """The tools Claude Code brings to new chats: "browsing" (the default),
    "all", or your own list of its tool names."""
    value = config.get(CLAUDE_TOOLS, "browsing") if config is not None else None
    if isinstance(value, list):
        names = [n for n in value if isinstance(n, str) and TOOL_NAME_RULE.fullmatch(n)]
        return names[:MOST_TOOLS] or "browsing"
    return value if value in dict(TOOL_SETS) else "browsing"


def tool_arguments(tools="browsing", own_web_search=True):
    """Claude Code's arguments for these tools: none for "all"; else
    --tools with them (and its tool search, always: without it Claude Code
    puts every Steed tool's description in each request) and, unless Skill
    is one of them, --disable-slash-commands (its skills' list goes too)."""
    if tools == "all":
        return []
    names = list(BROWSING_TOOLS if tools == "browsing" else tools)
    if not own_web_search:
        names = [n for n in names if n not in OWN_WEB_TOOLS]
    if "ToolSearch" not in names:
        names.append("ToolSearch")
    arguments = ["--tools", ",".join(names)]
    if "Skill" not in names:
        arguments.append("--disable-slash-commands")
    return arguments


SESSION_ID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
# "Allow all commands for this chat": Claude Code's own session rule for Bash.
ALL_COMMANDS = [
    {
        "type": "addRules",
        "rules": [{"toolName": "Bash"}],
        "behavior": "allow",
        "destination": "session",
    }
]
# Its own instructions from Steed (the Steed connection's say which tool
# is for what; Claude Code has both in every request).
INSTRUCTIONS = CHAT_BASICS + PAGE_RULE + PLAIN_WORDS


# What to do when Claude Code is not signed in (its own words are "Not
# logged in · Please run /login", a command for its terminal, not Steed).
SIGNIN_HELP = (
    "Claude Code isn't signed in. To sign in, open a terminal, run claude and "
    "follow its steps (or type /login there)."
)


# Where Claude Code's credential came from (its init's apiKeySource): an
# Anthropic API key (from the environment, a helper, or made by /login with a
# Console account), or none: signed in with claude.ai (a Claude plan), unless
# it is set to use another backend or a bearer token instead.
API_KEY_SOURCES = frozenset({"ANTHROPIC_API_KEY", "apiKeyHelper", "/login managed key"})
OTHER_BACKENDS = (
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_USE_ANTHROPIC_AWS",
    "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
    "CLAUDE_CODE_USE_MANTLE",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
)


def claude_billing(init, environment=()):
    """What Claude Code's use comes out of, from its init message: "claude_plan"
    (no API key: signed in with claude.ai), "anthropic_api" (an API key), or
    None when it can't be told (another backend, a bearer token, an older
    Claude Code that doesn't say). Only the kind, never the key or account.
    environment: the names set where it runs."""
    source = init.get("apiKeySource")
    if init.get("apiProvider") not in (None, "firstParty"):
        return None
    if source in API_KEY_SOURCES:
        return "anthropic_api"
    if source == "none" and not any(name in environment for name in OTHER_BACKENDS):
        return "claude_plan"
    return None


def _clip(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= PREVIEW_LIMIT else text[:PREVIEW_LIMIT] + "\n…"


class ClaudeCodeProvider(AgentProvider):
    agent_name = "Claude Code"
    # Claude Code saved this conversation under the id (kept chats only).
    session_reported = pyqtSignal(str)

    def __init__(self, parent=None, *, command=None, environment=None, model=None):
        super().__init__(parent)
        require_owner_thread(self)
        self.command = command
        self.environment = environment
        self.model = model
        # (session id, folder, fork) to continue a saved Claude Code session;
        # fork makes a copy, so a session open in a terminal is left alone.
        self.resume = None
        # Kept chats are saved in Claude Code's history, in their own folder,
        # so they can continue after Steed closes; others leave no history.
        self.keep = False
        self.workdir = None
        # Claude Code's own web search (Agent permissions; on by default).
        self.own_web_search = True
        # The tools it brings to the chat (chosen_tools).
        self.tool_set = "browsing"
        # How hard it thinks ("": its own setting) and whether replies are
        # kept short (Settings → Agents → Chats).
        self.effort = ""
        self.short_replies = False
        # Its reply was stopped on purpose (Pause All Agents).
        self.interrupting = False
        self.session_id = None
        self.model_info = None
        # What its use comes out of, as its init says (claude_billing), and
        # its plan's name, as its account says ("Max"; plan_name).
        self.billing = None
        self.plan = None
        self.process = QProcess(self)
        self.process.setReadChannel(QProcess.ProcessChannel.StandardOutput)
        parameters = QProcess.UnixProcessParameters()
        parameters.flags = QProcess.UnixProcessFlag(
            QProcess.UnixProcessFlag.CreateNewSession.value
            | QProcess.UnixProcessFlag.ResetSignalHandlers.value
            | QProcess.UnixProcessFlag.DisableCoreDumps.value
        )
        self.process.setUnixProcessParameters(parameters)
        self.process.started.connect(self._initialize)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.errorOccurred.connect(
            lambda _: self._fail("Claude Code could not be started.")
        )
        self.process.finished.connect(self._finished)
        self.buffer = bytearray()
        self.pending = {}
        self.requests = {}
        self.blocks = {}
        self.streamed = set()
        self.steed_calls = set()  # This turn's calls to Steed's tools.
        self.turn_calls = {}  # This turn's model calls: id -> (input, output, cached).
        # This turn's text items since its last tool call (see _working_notes).
        self.turn_texts = []
        self.ready_sent = False
        self.turn_active = False
        self.signin_error = False
        self.status_deadline = 0
        self.stopped = False
        self.started = False
        self.expected_task_id = None
        self.bound_task_id = None
        # The same in every chat, so its tool names are too: the tools come
        # first in each request, and a chat's first request reads the prompt
        # cache other chats wrote (round 12: 5,890 tokens read, not written,
        # when another chat had run within the hour). Only Steed's server
        # loads in browsing chats; "all" keeps yours, whose names differ.
        self.server_name = CHAT_SERVER
        self.deadline = QTimer(self)
        self.deadline.setInterval(1000)
        self.deadline.timeout.connect(self._timeouts)

    def start(self, discovery, binding_file):
        require_owner_thread(self)
        if self.started or self.stopped:
            raise RuntimeError("Provider already started")
        self.started = True
        executable = shutil.which("claude") if self.command is None else self.command[0]
        if not executable:
            self._fail(
                "Install Claude Code and sign in by running claude once, then "
                "start a new chat."
            )
            return
        self.cwd = str(Path(binding_file).parent)
        if self.resume is not None:
            # A saved session is found by its folder, so it continues there.
            self.cwd = str(self.resume[1])
        elif self.keep and self.workdir is not None:
            self.cwd = str(self.workdir)
        server = {
            "type": "stdio",
            "command": sys.executable,
            "args": [
                str(paths.AGENT_MCP),
                "--discovery",
                str(discovery),
                "--task-binding-file",
                str(binding_file),
            ],
        }
        prefix = f"mcp__{self.server_name}"
        arguments = [] if self.command is None else list(self.command[1:])
        arguments += [
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            *(
                ["--resume", self.resume[0]]
                + (["--fork-session"] if self.resume[2] else [])
                if self.resume is not None
                else []
                if self.keep
                else ["--no-session-persistence"]
            ),
            "--permission-prompt-tool",
            "stdio",
            "--mcp-config",
            json.dumps({"mcpServers": {self.server_name: server}}),
            # This admits the transport only. Steed still authorizes every
            # capability, so Claude Code must not add a second approval prompt.
            "--allowedTools",
            prefix,
            "--disallowedTools",
            *(f"{prefix}__{name}" for name in EXCLUDED_TOOLS),
            *(() if self.own_web_search else OWN_WEB_TOOLS),
            *tool_arguments(self.tool_set, self.own_web_search),
            *(LEAN_ARGUMENTS if self.tool_set == "browsing" else ()),
            "--append-system-prompt",
            INSTRUCTIONS
            + ("" if self.own_web_search else NO_OWN_SEARCH)
            + (SHORT_REPLIES if self.short_replies else ""),
            *(["--effort", self.effort] if self.effort else []),
        ]
        if self.model:
            arguments += ["--model", self.model]
        environment = (
            self.environment
            if self.environment is not None
            else QProcessEnvironment.systemEnvironment()
        )
        # Cover bounded queue admission (35s) plus a dispatched reply (35s).
        environment.insert("MCP_TOOL_TIMEOUT", "75000")
        environment.insert("MCP_TIMEOUT", "30000")
        if self.tool_set == "browsing":
            for name, value in LEAN_ENVIRONMENT.items():
                environment.insert(name, value)
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(self.cwd)
        self.process.setProgram(executable)
        self.process.setArguments(arguments)
        self.deadline.start()
        self.process.start()

    def _write(self, payload):
        if self.stopped:
            return
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode() + b"\n"
        if len(raw) > LINE_LIMIT or self.process.bytesToWrite() > LINE_LIMIT:
            raise ValueError("Provider request limit")
        if self.process.write(raw) < 0:
            raise RuntimeError("Provider pipe closed")

    def _control(self, subtype, callback):
        request_id = "steed_" + uuid4().hex
        self.pending[request_id] = (callback, time.monotonic() + 60)
        self._write(
            {
                "type": "control_request",
                "request_id": request_id,
                "request": {"subtype": subtype},
            }
        )

    def _initialize(self):
        self._control("initialize", self._initialized)

    def interrupt(self):
        """Pause All Agents: stop the reply under way (Claude Code's interrupt
        control request); the chat stays, and its turn ends with a result."""
        require_owner_thread(self)
        if self.stopped or not self.turn_active:
            return False
        self.interrupting = True
        request_id = "steed_" + uuid4().hex
        # Refused (the turn had just ended): nothing to stop, the chat goes on.
        self.pending[request_id] = (
            lambda _result: None,
            time.monotonic() + 60,
            lambda _response: None,
        )
        self._write(
            {
                "type": "control_request",
                "request_id": request_id,
                "request": {"subtype": "interrupt"},
            }
        )
        return True

    def change_model(self, model, accepted=None):
        """Claude Code's set_model: the next replies use model (None: its own
        default), and accepted() once it says so. A model it doesn't know
        leaves the chat as it was, with a note."""
        require_owner_thread(self)
        if self.stopped or not self.ready_sent:
            raise RuntimeError("Provider is not ready for a model change")
        previous, self.model = self.model, model
        request_id = "steed_" + uuid4().hex

        def refused(_response):
            self.model = previous
            self.noted.emit(
                "Claude Code kept its model: it didn't accept the one you chose."
            )

        def changed(result):
            self._model_changed(result)
            if accepted is not None:
                accepted()

        self.pending[request_id] = (changed, time.monotonic() + 60, refused)
        self._write(
            {
                "type": "control_request",
                "request_id": request_id,
                "request": {
                    "subtype": "set_model",
                    **({"model": model} if model else {}),
                },
            }
        )

    def _model_changed(self, result):
        model = runtime_name(result.get("model")) if isinstance(result, dict) else None
        self._report_model(
            {
                "model": model,
                "provider": "Anthropic",
                "source": "thread",
                "from_model": None,
            }
            if model
            else None
        )

    def _initialized(self, result):
        if not isinstance(result, dict) or not isinstance(result.get("commands"), list):
            raise ValueError("Unsupported Claude Code protocol")
        # Its account names the plan ("Claude Max"): only that name is kept,
        # never the e-mail or organization beside it.
        account = result.get("account")
        if isinstance(account, dict):
            self.plan = plan_name("claude_plan", account.get("subscriptionType"))
        self.status_deadline = time.monotonic() + 30
        self._control("mcp_status", self._status)

    def _status(self, result):
        servers = result.get("mcpServers")
        if not isinstance(servers, list) or len(servers) > 256:
            raise ValueError("Unexpected MCP status")
        ours = [s for s in servers if s.get("name") == self.server_name]
        if len(ours) != 1:
            raise ValueError("Claude Code did not load the bound Steed connection")
        status = ours[0].get("status")
        if status == "connected":
            # The server binds its gateway connection before it answers MCP
            # initialize, so the manager can confirm the task binding now.
            self.bound_task_id = self.expected_task_id
            self.ready_sent = True
            self.ready.emit()
        elif status == "pending" and time.monotonic() < self.status_deadline:
            QTimer.singleShot(250, lambda: self._poll_status())
        else:
            self._fail("Claude Code could not connect to Steed. Start a new chat.")

    def _poll_status(self):
        if not self.stopped:
            try:
                self._control("mcp_status", self._status)
            except (ValueError, RuntimeError):
                self._fail("Claude Code could not connect to Steed. Start a new chat.")

    def send(self, message_id, text):
        require_owner_thread(self)
        if self.stopped or not self.ready_sent or self.turn_active:
            raise RuntimeError("Provider is not ready for a message")
        self._write(
            {
                "type": "user",
                "message": {"role": "user", "content": text},
                "parent_tool_use_id": None,
                "session_id": "",
            }
        )
        self.turn_active = True
        self.signin_error = False
        self.blocks.clear()
        self.streamed.clear()
        self.steed_calls.clear()
        self.turn_calls.clear()
        self.turn_texts.clear()
        # Claude Code queues stdin turns in order; a written turn is accepted.
        QTimer.singleShot(0, lambda: self.stopped or self.accepted.emit(message_id))

    def _report_model(self, report):
        if report != self.model_info:
            self.model_info = dict(report) if report else None
            self.model_reported.emit(self.model_info)

    def _event(self, value):
        kind = value.get("type")
        # Subagent traffic carries its parent tool call; it is not this reply.
        if value.get("parent_tool_use_id") is not None:
            if kind in ("assistant", "stream_event") and self.turn_active:
                self.activity.emit("working")
            return
        if kind == "system" and value.get("subtype") == "init":
            session = value.get("session_id")
            if (
                (self.keep or self.resume is not None)
                and isinstance(session, str)
                and SESSION_ID.fullmatch(session)
                and session != self.session_id
            ):
                self.session_id = session
                self.session_reported.emit(session)
            self.billing = claude_billing(
                value, self.process.processEnvironment().keys()
            )
            model = runtime_name(value.get("model"))
            self._report_model(
                {
                    "model": model,
                    "provider": "Anthropic",
                    "source": "thread",
                    "from_model": None,
                }
                if model
                else None
            )
        elif kind == "stream_event" and self.turn_active:
            self._stream(value.get("api_message_id"), value["event"])
        elif kind == "assistant" and self.turn_active:
            message = value["message"]
            if value.get("error") == "authentication_failed":
                # Its "Not logged in" note is not a reply; the turn's end
                # says what to do instead.
                self.signin_error = True
                return
            for block in message.get("content", []):
                self._tool_call(block)
            self._progress(message)
            streamed = message["id"] in self.streamed
            # Without partial events, the complete message still becomes text.
            for index, block in enumerate(message.get("content", [])):
                if block.get("type") in ("tool_use", "server_tool_use"):
                    self._working_notes()
                elif (
                    not streamed
                    and block.get("type") == "text"
                    and isinstance(block.get("text"), str)
                ):
                    item = f"{message['id']}:{index}"
                    self.message.emit(item, block["text"], True)
                    self._note_text(item)
        elif kind == "user" and self.turn_active:
            content = (value.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                self._tool_result(block)
        elif kind == "result":
            if not self.turn_active:
                raise ValueError("Unexpected turn result")
            self.turn_active = False
            stopped, self.interrupting = self.interrupting, False
            if not stopped and (
                value.get("subtype") != "success" or value.get("is_error")
            ):
                detail = value.get("result")
                detail = detail[:300] if isinstance(detail, str) else ""
                if self.signin_error or signin_problem(detail):
                    self.signin_failed = True
                    self._fail(SIGNIN_HELP)
                    return
                self._fail(
                    "Claude Code stopped before completing its reply"
                    + (f" ({detail})" if detail else "")
                    + ". Effects may be unknown; check Receipts before trying again."
                )
                return
            spent = value.get("usage")
            spent = spent if isinstance(spent, dict) else {}
            cached = count(spent.get("cache_read_input_tokens"))
            # Input includes what was written to and read from the prompt cache.
            report = usage(
                count(spent.get("input_tokens"))
                + count(spent.get("cache_creation_input_tokens"))
                + cached,
                spent.get("output_tokens"),
                cached,
                value.get("total_cost_usd"),
            )
            if report is not None:
                self.usage_reported.emit({**report, **self._billed()})
            self.turn_done.emit()

    def _progress(self, message):
        """The turn's tokens so far: each model call says what it used (one
        call can come as several messages with the same id)."""
        spent = message.get("usage")
        if not isinstance(spent, dict) or not isinstance(message.get("id"), str):
            return
        cached = count(spent.get("cache_read_input_tokens"))
        self.turn_calls[message["id"]] = (
            count(spent.get("input_tokens"))
            + count(spent.get("cache_creation_input_tokens"))
            + cached,
            count(spent.get("output_tokens")),
            cached,
        )
        so_far = usage(
            *(sum(call[i] for call in self.turn_calls.values()) for i in range(3))
        )
        if so_far is not None:
            self.usage_progress.emit({**so_far, **self._billed()})

    def _billed(self):
        """What a usage report says its tokens come out of, when known, with
        the plan's name when it is on one."""
        if not self.billing:
            return {}
        plan = self.plan if self.billing == "claude_plan" else None
        remember_billing(self.agent_name, self.billing, plan)
        return {"billing": self.billing, **({"plan": plan} if plan else {})}

    def _note_text(self, item):
        if item not in self.turn_texts and len(self.turn_texts) < 256:
            self.turn_texts.append(item)

    def _working_notes(self):
        """A tool call follows text the agent wrote in this turn: that text
        was a note on its way ("Let me open the page…"), not the answer,
        which comes after its last tool call."""
        if self.turn_texts:
            self.interim.emit(list(self.turn_texts))
            self.turn_texts.clear()

    def _tool_call(self, block):
        """Remember a call to Steed's own tools, to notice if it fails."""
        if (
            isinstance(block, dict)
            and block.get("type") == "tool_use"
            and str(block.get("name", "")).startswith(f"mcp__{self.server_name}__")
            and len(self.steed_calls) < 256
        ):
            self.steed_calls.add(block.get("id"))

    def _tool_result(self, block):
        """A call to Steed's tools that failed before Steed answered (its
        own refusals are shown already) gets a note in the chat."""
        if (
            not isinstance(block, dict)
            or block.get("type") != "tool_result"
            or not block.get("is_error")
            or block.get("tool_use_id") not in self.steed_calls
        ):
            return
        content = block.get("content")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        if not steed_answer(content) and not wrong_call(content):
            self.noted.emit(tools_note(self.agent_name, content))

    def _stream(self, message_id, event):
        kind = event.get("type")
        if kind == "message_start":
            message_id = event["message"]["id"]
            self.current_message = message_id
            return
        message_id = message_id or getattr(self, "current_message", None)
        if not isinstance(message_id, str) or not 1 <= len(message_id) <= 100:
            raise ValueError("Invalid provider message")
        key = (message_id, event.get("index"))
        if kind == "content_block_start":
            block = event["content_block"].get("type")
            if block in ("thinking", "redacted_thinking"):
                self.activity.emit("thinking")
            elif block in ("tool_use", "server_tool_use"):
                self._tool_call(event["content_block"])
                self._working_notes()
                self.activity.emit("working")
            elif block == "text":
                if len(self.blocks) >= 256:
                    raise ValueError("Reply item limit")
                self.blocks[key] = ""
                self.streamed.add(message_id)
                self._note_text(f"{message_id}:{key[1]}")
        elif kind == "content_block_delta" and key in self.blocks:
            delta = event["delta"]
            if delta.get("type") == "text_delta":
                self.blocks[key] += delta["text"]
                self.activity.emit("replying")
                self.message.emit(f"{message_id}:{key[1]}", delta["text"], False)
        elif kind == "content_block_stop" and key in self.blocks:
            self.message.emit(f"{message_id}:{key[1]}", self.blocks.pop(key), True)

    def _permission(self, request_id, request):
        if (
            not isinstance(request_id, str)
            or not 1 <= len(request_id) <= 128
            or request_id in self.requests
            or len(self.requests) >= 8
        ):
            raise ValueError("Unexpected provider request")
        name, data = request.get("tool_name"), request.get("input")
        if not isinstance(name, str) or not isinstance(data, dict):
            raise ValueError("Invalid permission request")
        suggestions = request.get("permission_suggestions") or []
        reason = request.get("decision_reason") or request.get("description")
        decisions = ["accept", "acceptForSession", "decline"]
        if not suggestions:
            decisions.remove("acceptForSession")
        if name == "Bash":
            decisions.insert(-1, "acceptAllCommands")
        payload = {"agent": self.agent_name}
        if name == "AskUserQuestion":
            questions = data.get("questions")
            if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
                raise ValueError("Unsupported agent question count")
            payload.update(
                method="tool/requestUserInput",
                params={
                    "questions": [
                        {
                            "id": str(index),
                            "question": str(q.get("question", "")),
                            "options": [
                                {
                                    "label": str(o.get("label", "")),
                                    "description": str(o.get("description", "")),
                                }
                                for o in q.get("options") or []
                            ],
                        }
                        for index, q in enumerate(questions)
                    ]
                },
            )
        elif name == "Bash":
            payload.update(
                method="item/commandExecution/requestApproval",
                params={
                    "command": _clip(data.get("command", "")),
                    "cwd": self.cwd,
                    "availableDecisions": decisions,
                },
            )
        elif name in FILE_TOOLS:
            path = data.get("file_path") or data.get("notebook_path") or ""
            if "content" in data:
                diff = "+ " + _clip(data["content"]).replace("\n", "\n+ ")
            else:
                edits = data.get("edits") or [data]
                diff = "\n\n".join(
                    "- "
                    + _clip(edit.get("old_string", "")).replace("\n", "\n- ")
                    + "\n+ "
                    + _clip(edit.get("new_string", "")).replace("\n", "\n+ ")
                    for edit in edits[:32]
                )
            payload.update(
                method="item/fileChange/requestApproval",
                params={"availableDecisions": decisions},
                item={"changes": [{"path": str(path), "diff": _clip(diff)}]},
            )
        else:
            payload.update(
                method="item/permissions/requestApproval",
                params={
                    "permissions": {
                        "tool": str(request.get("display_name") or name),
                        "input": data
                        if len(json.dumps(data)) <= PREVIEW_LIMIT
                        else _clip(data),
                    },
                    "availableDecisions": decisions,
                },
            )
        if isinstance(reason, str) and reason:
            payload["params"]["reason"] = reason[:2000]
        if len(json.dumps(payload).encode()) > 128 * 1024:
            raise ValueError("Provider request preview limit exceeded")
        self.requests[request_id] = (name, data, suggestions)
        self.requested.emit(request_id, payload)

    def respond(self, request_id, result):
        require_owner_thread(self)
        if request_id not in self.requests or self.stopped:
            raise ValueError("Provider request is no longer active")
        name, data, suggestions = self.requests.pop(request_id)
        if name == "AskUserQuestion":
            answers = {
                str(question.get("question", "")): result["answers"][str(index)][
                    "answers"
                ][0]
                for index, question in enumerate(data["questions"])
                if result.get("answers", {}).get(str(index), {}).get("answers")
            }
            allowed = len(answers) == len(data["questions"])
            response = (
                {"behavior": "allow", "updatedInput": {**data, "answers": answers}}
                if allowed
                else {"behavior": "deny", "message": "The user did not answer."}
            )
        else:
            if "permissions" in result:
                allowed = bool(result["permissions"])
                session = result.get("scope") == "session"
            else:
                allowed = result.get("decision") in (
                    "accept",
                    "acceptForSession",
                    "acceptAllCommands",
                )
                session = result.get("decision") == "acceptForSession"
            response = (
                {"behavior": "allow", "updatedInput": data}
                if allowed
                else {"behavior": "deny", "message": "The user denied this in Steed."}
            )
            if allowed and session and suggestions:
                response["updatedPermissions"] = suggestions
            if name == "Bash" and result.get("decision") == "acceptAllCommands":
                response["updatedPermissions"] = ALL_COMMANDS
        self._write(
            {
                "type": "control_response",
                "response": {
                    "subtype": "success",
                    "request_id": request_id,
                    "response": response,
                },
            }
        )

    def _host_request(self, value):
        request_id, request = value.get("request_id"), value.get("request")
        if not isinstance(request, dict):
            raise ValueError("Invalid host request")
        if request.get("subtype") == "can_use_tool":
            self._permission(request_id, request)
            return
        if not isinstance(request_id, str) or len(request_id) > 128:
            raise ValueError("Invalid unsupported request")
        # Optional/new host requests get an error, never silent approval.
        self._write(
            {
                "type": "control_response",
                "response": {
                    "subtype": "error",
                    "request_id": request_id,
                    "error": "Steed does not implement this Claude Code request.",
                },
            }
        )

    def _read(self):
        self.buffer.extend(bytes(self.process.read(LINE_LIMIT + 1)))
        if self.buffer and not self.stopped:
            self.alive.emit()  # Claude Code said something: not stuck.
        context = "message"
        try:
            while b"\n" in self.buffer and not self.stopped:
                raw, _, rest = self.buffer.partition(b"\n")
                self.buffer = bytearray(rest)
                if len(raw) > LINE_LIMIT:
                    raise ValueError("Provider output limit")
                if not raw.strip():
                    continue
                value = json.loads(
                    raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError())
                )
                if not isinstance(value, dict):
                    raise ValueError("Invalid provider envelope")
                kind = value.get("type")
                context = str(kind)[:40]
                if kind == "control_request":
                    self._host_request(value)
                elif kind == "control_response":
                    response = value["response"]
                    entry = self.pending.pop(response.get("request_id"), None)
                    if (
                        entry is not None
                        and len(entry) > 2
                        and response.get("subtype") != "success"
                    ):
                        entry[2](response)  # Refused without ending the chat.
                        continue
                    if entry is None or response.get("subtype") != "success":
                        raise ValueError("Provider request failed")
                    entry[0](response.get("response") or {})
                elif kind == "control_cancel_request":
                    request_id = value.get("request_id")
                    if self.requests.pop(request_id, None) is not None:
                        self.request_resolved.emit(request_id)
                else:
                    self._event(value)
            if len(self.buffer) > LINE_LIMIT:
                raise ValueError("Provider output limit")
            if self.process.bytesAvailable() and not self.stopped:
                QTimer.singleShot(0, self._read)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            UnicodeError,
            RuntimeError,
            RecursionError,
        ) as error:
            self._fail(
                f"Claude Code connection failed while handling {context} "
                f"({type(error).__name__}). Start a new chat; existing work will "
                "not be retried."
            )

    def _timeouts(self):
        if any(entry[1] < time.monotonic() for entry in self.pending.values()):
            self._fail(
                "Claude Code did not respond in time. Existing work will not be retried."
            )

    def _fail(self, text):
        if not self.stopped:
            self.stop()
            self.failed.emit(text)

    def _finished(self, *_):
        if not self.stopped:
            self._fail(
                "Claude Code disconnected. Check Receipts before starting another chat."
            )

    def stop(self):
        require_owner_thread(self)
        if self.stopped:
            return
        self.stopped = True
        self.deadline.stop()
        self.pending.clear()
        self.requests.clear()
        pid = self.process.processId()
        if not pid and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)
        if pid:
            # The child owns this process group, including its MCP servers.
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            if not self.process.waitForFinished(500):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.kill()
                self.process.waitForFinished(500)
