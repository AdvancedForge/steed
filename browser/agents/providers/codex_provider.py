"""Dedicated Codex App Server child with bounded, owner-thread JSON-RPC."""

import json
import os
import re
import shutil
import signal
import sys
import time
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QProcess, QTimer, pyqtSignal

from browser import paths
from browser.agents.gateway.agent_tools import TOOLS
from browser.agents.gateway.command_broker import require_owner_thread
from browser.agents.pages.tab_reading import PAGE_RULE
from browser.agents.providers.agent_activity import plan_name, remember_billing
from browser.agents.providers.agent_provider import (
    CHAT_BASICS,
    PLAIN_WORDS,
    SHORT_REPLIES,
    STEED_ROUTES,
    AgentProvider,
    signin_problem,
    steed_answer,
    tools_note,
    usage,
    wrong_call,
)
from browser.i18n import N_

# What Codex is told about Steed (its developer instructions).
# Codex sees the Steed connection's instructions only in the descriptions of
# the tools it looks up, so which tool is for what is said here too.
INSTRUCTIONS = CHAT_BASICS + STEED_ROUTES + PAGE_RULE + PLAIN_WORDS

LINE_LIMIT = 1024 * 1024
# Steed's connection in a chat (see CodexProvider.server_name).
CHAT_SERVER = "steed_chat"


def runtime_name(value):
    """Accept bounded identifiers, never arbitrary configuration or markup."""
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", value):
        return value
    return None


def toml_value(value):
    """Serialize the limited launch configuration without invoking a shell."""
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(f"{json.dumps(k)}={toml_value(v)}" for k, v in value.items())
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(toml_value(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


# Said to an agent whose own web search Steed turned off.
NO_OWN_SEARCH = (
    " Your own web search is turned off in Steed: to look something up, open "
    "public sites through Steed (session.open with profile='private')."
)


def calling_steed(server):
    """How Codex calls Steed's tools in this chat, said once in its
    instructions. Without it Codex spent a whole model call on every page
    question that read on, listing its tools to find read_tab (round 9:
    18,079 of a turn's 59,358 input tokens, and 20,702 of 68,391). And it
    printed a tool's whole answer (text(r)), which escapes Steed's answer a
    second time: a page's rest read 13,220 characters for 6,576 of answer."""
    name = f"tools.mcp__{server}__steed_"
    # Round 13 (ai): Codex guessed the arguments of the tools it was not
    # shown (6 refused calls in two turns, 3 with a request_id the tool
    # doesn't take) and listed all of them once (23,889 bytes, carried in
    # the next requests): about 110k of 333k tokens and 25 s. Their exact
    # shapes cost about 170 tokens a request.
    return (
        f" Steed's tools are {name}<name, dots as underscores>: call them"
        " directly, without looking them up, with these arguments (only"
        " read_tab, request_control and their status take request_id):"
        f" {name}browser_read_tab({{request_id: <a new id>, url: <its address>,"
        " offset: <the offset you were given>, limit: <fewer characters>}) (url"
        ' and offset to read on; find: "words" for just the places that mention'
        " them);"
        " browser_request_control({request_id}), browser_control_status"
        "({request_id}), browser_tabs({}), session_adopt({tab_id});"
        " grant_request({scope}), session_open({profile}), session_navigate"
        "({session_id, url, then}), page_inspect({session_id, find}), page_navigate"
        "({session_id, target_id, then}), page_act({session_id,"
        " snapshot_id, target_id, operation}), page_fill({session_id,"
        " snapshot_id, fields}); then: {} (or {find}) adds the page after it."
        " Print an answer as text(r.content[0].text): the whole result is twice"
        " the size."
    )


# What Codex brings to a Steed chat besides its tools for files, commands,
# the web and your apps (Settings → Agents → New chats → Codex's extras; config
# codex_extras). Each is described in every request a chat makes, and a
# browser chat uses none of them (round 13, measured in round 12's sessions):
# its skills' list (5,865 characters), plugins to install (1,773), goals that
# carry on by themselves (2,975) and image making, whose pictures a Steed
# chat doesn't show (2,548): about 2,700 tokens a request in all. "all" keeps
# them. Only these launch overrides: your own config files are never touched.
CODEX_EXTRAS = "codex_extras"
EXTRAS = (
    ("browsing", N_("What a browser chat needs (costs less)")),
    ("all", N_("All of Codex's (skills, goals, image making, plugin tips)")),
)
LEAN_SETTINGS = {
    "skills.include_instructions": False,
    "features.tool_suggest": False,
    "features.goals": False,
    "features.image_generation": False,
}


def chosen_extras(config):
    """What Codex brings to new chats besides its tools: "browsing" (the
    default) or "all"."""
    value = config.get(CODEX_EXTRAS, "browsing") if config is not None else None
    return value if value in dict(EXTRAS) else "browsing"


def launch_settings(own_web_search=True, extras="all"):
    # Steed is a communication/tool provider. Preserve the user's native Codex
    # sandbox, approvals, tools, connectors and runtime settings, except its
    # own web search when you turned that off in Agent permissions, and the
    # extras a browser chat doesn't use (LEAN_SETTINGS) unless you keep them.
    settings = {"features.code_mode_host": True}
    if not own_web_search:
        settings["web_search"] = "disabled"
    if extras != "all":
        settings.update(LEAN_SETTINGS)
    return settings


SIGNIN_HELP = "Codex isn't signed in. To sign in, open a terminal and run codex login."


def signin_error(error):
    """Whether a Codex turn error (its message and kind) says it is not
    signed in: kind "unauthorized", an HTTP 401, or words to that effect."""
    if not isinstance(error, dict):
        return False
    kind = error.get("codexErrorInfo")
    if kind == "unauthorized" or (isinstance(kind, dict) and "unauthorized" in kind):
        return True
    if isinstance(kind, dict) and any(
        isinstance(value, dict) and value.get("httpStatusCode") == 401
        for value in kind.values()
    ):
        return True
    return signin_problem(error.get("message"))


class CodexProvider(AgentProvider):
    agent_name = "Codex"
    # Codex saved this conversation as the thread (kept chats only).
    session_reported = pyqtSignal(str)

    def __init__(self, parent=None, *, command=None, environment=None, model=None):
        super().__init__(parent)
        require_owner_thread(self)
        self.turn_usage = {}  # This turn's tokens so far (thread/tokenUsage).
        # This turn's text items since its last tool call whose phase Codex
        # didn't say (see _working_notes).
        self.turn_texts = []
        # What its use comes out of (account/read's kind): "chatgpt_plan",
        # "openai_api", or None when Codex didn't say; and its plan's name.
        self.billing = None
        self.plan = None
        self.command = command
        self.environment = environment
        self.model = model
        # Kept chats are saved by Codex, in their own folder; resume_thread
        # carries on a saved thread there.
        self.keep = False
        self.workdir = None
        # Codex's own web search (Agent permissions; on by default).
        self.own_web_search = True
        # What it brings besides its tools (chosen_extras).
        self.extras = "browsing"
        # How hard it thinks ("": its own setting) and whether replies are
        # kept short (Settings → Agents → Chats).
        self.effort = ""
        self.short_replies = False
        # Its reply was stopped on purpose (Pause All Agents).
        self.interrupting = False
        self.resume_thread = None
        # A model chosen in the chat, sent with each turn from then on.
        self.turn_model = None
        self.model_accepted = None
        self.model_info = None
        self.thread_model_info = None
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
            lambda _: self._fail("Codex could not be started.")
        )
        self.process.finished.connect(self._finished)
        self.buffer = bytearray()
        self.pending = {}
        self.sequence = 0
        self.requests = {}
        self.items = {}
        self.thread_id = self.turn_id = None
        self.sending = None
        self.early_events = []
        self.early_bytes = 0
        self.stopped = False
        self.started = False
        # Keep flattened MCP tool names below the provider's 64-character limit.
        # The same in every chat unless your own Codex config has a server
        # of that name: Steed's instructions name it, and the same words in
        # every chat let a new one read the prompt cache others wrote.
        self.server_name = CHAT_SERVER
        self.deadline = QTimer(self)
        self.deadline.setInterval(1000)
        self.deadline.timeout.connect(self._timeouts)

    def start(self, discovery, binding_file):
        require_owner_thread(self)
        if self.started or self.stopped:
            raise RuntimeError("Provider already started")
        self.started = True
        executable = shutil.which("codex") if self.command is None else self.command[0]
        if not executable:
            self._fail(
                "Install Codex CLI and sign in with codex login, then start a new chat."
            )
            return
        self.discovery, self.binding_file = str(discovery), str(binding_file)
        self.cwd = str(
            self.workdir
            if self.keep and self.workdir is not None
            else Path(binding_file).parent
        )
        settings = launch_settings(self.own_web_search, self.extras)
        if self.effort:
            settings["model_reasoning_effort"] = self.effort
        if self.short_replies:
            settings["model_verbosity"] = "low"
        arguments = [] if self.command is None else list(self.command[1:])
        arguments.append("--no-daemon")
        for key, value in settings.items():
            arguments.extend(("-c", key + "=" + toml_value(value)))
        arguments.extend(("app-server", "--listen", "stdio://"))
        self.process.setWorkingDirectory(self.cwd)
        if self.environment is not None:
            self.process.setProcessEnvironment(self.environment)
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

    def _request(self, method, params, callback):
        self.sequence += 1
        self.pending[self.sequence] = (callback, time.monotonic() + 60)
        self._write({"id": self.sequence, "method": method, "params": params})

    def _initialize(self):
        self._request(
            "initialize",
            {
                "clientInfo": {"name": "steed", "title": "Steed", "version": "0.1.0"},
                "capabilities": {"experimentalApi": True},
            },
            self._initialized,
        )

    def _initialized(self, result):
        if not isinstance(result.get("userAgent"), str):
            raise ValueError("Unsupported Codex protocol")
        self._write({"method": "initialized", "params": {}})
        self._request("account/read", {"refreshToken": False}, self._account)

    def _account(self, result):
        if result.get("requiresOpenaiAuth", True) and result.get("account") is None:
            self.signin_failed = True
            self._fail(SIGNIN_HELP)
            return
        # Only what its use comes out of (a ChatGPT plan, or an API key), so
        # the chat can say so beside the tokens Codex reports; never who.
        account = result.get("account")
        kind = account.get("type") if isinstance(account, dict) else None
        self.billing = {"chatgpt": "chatgpt_plan", "apiKey": "openai_api"}.get(kind)
        # And the plan's name ("plus": Plus), never the e-mail beside it.
        self.plan = (
            plan_name("chatgpt_plan", account.get("planType"))
            if self.billing == "chatgpt_plan"
            else None
        )
        self._request("config/read", {"includeLayers": False}, self._config)

    def _billed(self):
        """What a usage report says its tokens come out of, when known, with
        the plan's name when it is on one."""
        if not self.billing:
            return {}
        remember_billing(self.agent_name, self.billing, self.plan)
        return {"billing": self.billing, **({"plan": self.plan} if self.plan else {})}

    def _config(self, result):
        # Inspect names only. Never log or persist account/configuration contents.
        inherited = result["config"].get("mcp_servers", {})
        if not isinstance(inherited, dict) or len(inherited) > 256:
            raise ValueError("Invalid Codex configuration")
        if self.server_name in inherited:
            # Yours has the name: this chat's own, as before.
            self.server_name = "steed_" + uuid4().hex[:12]
        config = launch_settings()
        servers = {}
        servers[self.server_name] = {
            "command": sys.executable,
            "args": [
                str(paths.AGENT_MCP),
                "--discovery",
                self.discovery,
                "--task-binding-file",
                self.binding_file,
            ],
            "required": True,
            "startup_timeout_sec": 30,
            # Cover bounded queue admission (35s) plus a dispatched reply (35s).
            "tool_timeout_sec": 75,
            # This grants transport access only. Steed still owns every grant,
            # payload review and receipt; Codex must not add a second approval UI.
            # "auto" follows tool hints and still rejects non-read-only calls
            # under a native never-ask policy. "approve" admits this connection
            # to Steed, where every actual capability is separately authorized.
            "default_tools_approval_mode": "approve",
            "enabled_tools": [
                tool.name
                for tool in TOOLS
                if tool.command
                not in (
                    "task.start",
                    "task.resume",
                    "conversation.reply",
                    "conversation.wait",
                )
            ],
        }
        config["mcp_servers"] = servers
        # Kept chats are saved by Codex so they can continue after Steed
        # closes; a continued one resumes its saved thread.
        params = {
            "cwd": self.cwd,
            "config": config,
            "model": self.model,
            "developerInstructions": INSTRUCTIONS
            + calling_steed(self.server_name)
            + ("" if self.own_web_search else NO_OWN_SEARCH)
            + (SHORT_REPLIES if self.short_replies else ""),
        }
        if self.resume_thread is not None:
            self._request(
                "thread/resume",
                {"threadId": self.resume_thread, **params},
                self._thread,
            )
        else:
            self._request(
                "thread/start", {**params, "ephemeral": not self.keep}, self._thread
            )

    def _report_model(self, report):
        if report != self.model_info:
            self.model_info = dict(report) if report else None
            self.model_reported.emit(self.model_info)

    def _thread(self, result):
        self.thread_id = result["thread"]["id"]
        if not isinstance(self.thread_id, str) or not 1 <= len(self.thread_id) <= 128:
            raise ValueError("Invalid provider thread")
        if self.keep or self.resume_thread is not None:
            self.session_reported.emit(self.thread_id)
        model = runtime_name(result.get("model"))
        if model:
            self.thread_model_info = {
                "model": model,
                "provider": runtime_name(result.get("modelProvider")),
                "source": "thread",
                "from_model": None,
            }
            self._report_model(self.thread_model_info)
        self._request(
            "mcpServerStatus/list",
            # Codex's all-server inventory can create fresh discovery clients.
            # Naming the server reuses this thread's single bound connection.
            {"limit": 100, "threadId": self.thread_id, "serverName": self.server_name},
            self._servers,
        )

    def _servers(self, result):
        servers = result["data"]
        if result.get("nextCursor") is not None or not isinstance(servers, list):
            raise ValueError("Unexpected MCP configuration")
        if len(servers) == 1 and servers[0].get("toolsError"):
            # Steed's tools did not start in Codex: say so, not a protocol error.
            self._fail(tools_note(self.agent_name, servers[0]["toolsError"]))
            return
        if len(servers) != 1 or servers[0].get("name") != self.server_name:
            raise ValueError("Codex did not expose the bound Steed connection")
        self._request(
            "mcpServer/tool/call",
            {
                "threadId": self.thread_id,
                "server": self.server_name,
                "tool": "steed_task_status",
                "arguments": {},
            },
            self._bound,
        )

    def _bound(self, result):
        value = result.get("structuredContent", {}).get("result", {})
        if result.get("isError") or not isinstance(value.get("task_id"), str):
            raise ValueError("Codex could not connect to the chat task")
        self.bound_task_id = value["task_id"]
        self.ready.emit()

    def send(self, message_id, text):
        require_owner_thread(self)
        if self.stopped or self.thread_id is None or self.turn_id or self.sending:
            raise RuntimeError("Provider is not ready for a message")
        self.sending = message_id
        self.turn_texts = []
        # Rerouting is reported for a specific turn. A new turn starts with the
        # thread's resolved model until Codex reports another reroute.
        self._report_model(self.thread_model_info)
        self.early_events = []
        self.early_bytes = 0
        self._request(
            "turn/start",
            {
                "threadId": self.thread_id,
                "clientUserMessageId": message_id,
                "input": [{"type": "text", "text": text, "text_elements": []}],
                # A model chosen in the chat: this turn and the ones after.
                **({"model": self.turn_model} if self.turn_model else {}),
            },
            self._turn,
        )

    def change_model(self, model, accepted=None):
        """Codex's per-turn override: the next message on runs model, which
        must be named (Codex keeps an override until another is given);
        accepted() once Codex has started a turn with it."""
        require_owner_thread(self)
        if self.stopped or not model:
            raise ValueError("Choose a Codex model by name.")
        self.model = self.turn_model = model
        self.model_accepted = accepted
        # What served the thread so far is no longer known to be current.
        self.thread_model_info = None
        self._report_model(None)

    def _turn(self, result):
        turn_id = result["turn"]["id"]
        if not isinstance(turn_id, str) or not 1 <= len(turn_id) <= 128:
            raise ValueError("Invalid provider turn")
        if self.turn_id is not None and self.turn_id != turn_id:
            raise ValueError("Unexpected turn identity")
        self.turn_id = turn_id
        message_id, self.sending = self.sending, None
        accepted, self.model_accepted = self.model_accepted, None
        if accepted is not None:
            accepted()  # Codex took the turn with the model chosen in the chat.
        self.accepted.emit(message_id)
        events, self.early_events = self.early_events, []
        for method, params in events:
            if self.stopped:
                break
            self._event(method, params)

    def _event(self, method, params):
        # App Server can publish child/background thread notifications on this
        # transport. They must neither become this chat's text nor end its task.
        thread = params.get("threadId")
        if isinstance(thread, str) and self.thread_id and thread != self.thread_id:
            return
        if (
            method == "serverRequest/resolved"
            and params.get("threadId") == self.thread_id
        ):
            request_id = params.get("requestId")
            self.requests.pop(request_id, None)
            self.request_resolved.emit(str(request_id))
            return
        if method == "__host_request":
            self._host_request(params)
            return
        if method == "thread/tokenUsage/updated":
            # Each model call in a turn reports its own ("last") usage.
            last = (params.get("tokenUsage") or {}).get("last")
            if (
                params.get("threadId") == self.thread_id
                and isinstance(last, dict)
                and self.turn_id is None
                and not self.sending
            ):
                # The last call's usage, reported after its turn ended: it
                # belongs to that turn, so it is kept now, not left as a
                # reply "under way" that the chat shows and the journal
                # never gets.
                late = usage(
                    last.get("inputTokens"),
                    last.get("outputTokens"),
                    last.get("cachedInputTokens"),
                )
                if late is not None:
                    self.usage_reported.emit(
                        {**late, **self._billed(), "addendum": True}
                    )
                return
            if params.get("threadId") == self.thread_id and isinstance(last, dict):
                for name in ("inputTokens", "cachedInputTokens", "outputTokens"):
                    value = last.get(name)
                    if isinstance(value, int) and value > 0:
                        self.turn_usage[name] = self.turn_usage.get(name, 0) + value
                so_far = usage(
                    self.turn_usage.get("inputTokens"),
                    self.turn_usage.get("outputTokens"),
                    self.turn_usage.get("cachedInputTokens"),
                )
                if so_far is not None:
                    self.usage_progress.emit({**so_far, **self._billed()})
            return
        if method == "item/started" and params.get("threadId") == self.thread_id:
            item = params.get("item", {})
            if item.get("type") in ("fileChange", "commandExecution"):
                if len(self.items) >= 128:
                    self.items.clear()
                self.items[item["id"]] = item
        if self.sending and method in (
            "turn/started",
            "item/agentMessage/delta",
            "item/completed",
            "turn/completed",
            "model/rerouted",
        ):
            self.early_bytes += len(json.dumps(params).encode())
            if len(self.early_events) >= 256 or self.early_bytes > LINE_LIMIT:
                raise ValueError("Early event limit exceeded")
            self.early_events.append((method, params))
            return
        if method == "model/rerouted":
            if params.get("threadId") != self.thread_id or not self.turn_id:
                return
            if params.get("turnId") != self.turn_id:
                raise ValueError("Unexpected model reroute turn")
            model = runtime_name(params.get("toModel"))
            previous = runtime_name(params.get("fromModel"))
            if model and previous:
                self._report_model(
                    {
                        "model": model,
                        "provider": (self.thread_model_info or {}).get("provider"),
                        "source": "rerouted",
                        "from_model": previous,
                    }
                )
            else:
                # A reroute with unusable metadata cannot establish that the
                # thread's earlier model is still the one serving this turn.
                self._report_model(None)
            return
        if method == "item/started" and self.turn_id:
            if params.get("turnId") != self.turn_id:
                raise ValueError("Unexpected activity turn")
            kind = params.get("item", {}).get("type")
            if kind == "reasoning":
                self.activity.emit("thinking")
            elif kind in (
                "commandExecution",
                "fileChange",
                "mcpToolCall",
                "dynamicToolCall",
                "webSearch",
                "imageGeneration",
                "collabAgentToolCall",
                "subAgentActivity",
                "imageView",
                "contextCompaction",
            ):
                self.activity.emit("working")
                if kind != "contextCompaction":
                    self._working_notes()
        if method == "turn/started":
            if (
                params.get("threadId") != self.thread_id
                or params["turn"]["id"] != self.turn_id
            ):
                raise ValueError("Unexpected provider turn")
        elif method in ("item/agentMessage/delta", "item/completed", "turn/completed"):
            turn = params.get("turnId") or params.get("turn", {}).get("id")
            if params.get("threadId") != self.thread_id or turn != self.turn_id:
                raise ValueError("Unexpected provider message")
            if method == "item/agentMessage/delta":
                self.activity.emit("replying")
                self.message.emit(params["itemId"], params["delta"], False)
            elif (
                method == "item/completed"
                and params["item"].get("type") == "agentMessage"
            ):
                item = params["item"]
                self.message.emit(item["id"], item["text"], True)
                self._note_text(item)
            elif (
                method == "item/completed"
                and params["item"].get("type") == "mcpToolCall"
            ):
                self._tool_call(params["item"])
            elif (
                method == "item/completed" and params["item"].get("type") == "webSearch"
            ):
                self._web_search(params["item"])
            elif method == "turn/completed":
                status = params["turn"].get("status")
                stopped, self.interrupting = self.interrupting, False
                if status != "completed" and not (stopped and status == "interrupted"):
                    if signin_error(params["turn"].get("error")):
                        self.signin_failed = True
                        self._fail(SIGNIN_HELP)
                        return
                    self._fail(
                        "Codex stopped before completing its reply. Effects may be unknown; check Receipts before trying again."
                    )
                    return
                self.turn_id = None
                self.turn_texts = []
                spent, self.turn_usage = self.turn_usage, {}
                report = usage(
                    spent.get("inputTokens"),
                    spent.get("outputTokens"),
                    spent.get("cachedInputTokens"),
                )
                if report is not None:
                    self.usage_reported.emit({**report, **self._billed()})
                self.turn_done.emit()
        elif method == "error" and not params.get("willRetry", False):
            if signin_error(params.get("error")):
                self.signin_failed = True
                self._fail(SIGNIN_HELP)
                return
            self._fail(
                "Codex could not complete this turn. Check Receipts before starting another chat."
            )

    def _note_text(self, item):
        """Codex says which text is a note on its way ("commentary": "Let me
        open the page…") and which is the answer; where it doesn't (older
        models), text a tool call follows in the same turn was a note."""
        phase = item.get("phase")
        if phase == "commentary":
            self.interim.emit([item["id"]])
        elif phase is None and len(self.turn_texts) < 256:
            self.turn_texts.append(item["id"])

    def _working_notes(self):
        if self.turn_texts:
            self.interim.emit(list(self.turn_texts))
            self.turn_texts.clear()

    def _web_search(self, item):
        """Codex looked something up with its own web search (outside Steed):
        noted for Agent activity, with what it searched for or opened."""
        action = item.get("action") if isinstance(item.get("action"), dict) else {}
        query = item.get("query") or action.get("query")
        url = action.get("url")
        if isinstance(query, str) and query:
            self.looked_up.emit({"tool": "search", "query": query[:200]})
        elif isinstance(url, str) and url.startswith(("http://", "https://")):
            self.looked_up.emit({"tool": "fetch", "url": url[:300]})

    def _tool_call(self, item):
        """A call to Steed's tools that failed before Steed answered (Codex
        reports it as an error, not a result; Steed's own refusals are shown
        already) gets a note in the chat."""
        error = item.get("error")
        if (
            item.get("server") == self.server_name
            and item.get("status") == "failed"
            and isinstance(error, dict)
            and not steed_answer(error.get("message"))
            and not wrong_call(error.get("message"))
        ):
            self.noted.emit(tools_note(self.agent_name, error.get("message")))

    def _host_request(self, value):
        # The clock request is independent of a model turn, including just after
        # its reply. The current installed CLI schema specifies whole Unix seconds.
        if value.get("method") == "currentTime/read":
            request_id, params = value.get("id"), value.get("params", {})
            if (
                type(request_id) not in (str, int)
                or len(str(request_id)) > 128
                or not isinstance(params, dict)
                or not isinstance(params.get("threadId"), str)
                or not 1 <= len(params["threadId"]) <= 128
            ):
                raise ValueError("Unexpected clock request")
            self._write(
                {"id": request_id, "result": {"currentTimeAt": int(time.time())}}
            )
            return
        request_id, method, params = (
            value["id"],
            value["method"],
            value.get("params", {}),
        )
        supported = {
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
            "tool/requestUserInput",
            "item/tool/requestUserInput",
            "item/permissions/requestApproval",
        }
        if method not in supported:
            if (
                type(request_id) not in (str, int)
                or len(str(request_id)) > 128
                or not isinstance(method, str)
                or len(method) > 128
                or not isinstance(params, dict)
            ):
                raise ValueError("Invalid unsupported request")
            # Optional/new host RPCs get a protocol error, never silent approval
            # or a dead transport. Codex can report/recover the unsupported step.
            self._write(
                {
                    "id": request_id,
                    "error": {
                        "code": -32601,
                        "message": "Steed does not implement this Codex client request.",
                    },
                }
            )
            return
        if self.sending:
            params = value.get("params", {})
            self.early_bytes += len(json.dumps(value).encode())
            if (
                not isinstance(params, dict)
                or params.get("threadId") != self.thread_id
                or not isinstance(params.get("turnId"), str)
                or len(self.early_events) >= 256
                or self.early_bytes > LINE_LIMIT
            ):
                raise ValueError("Early request limit exceeded")
            self.early_events.append(("__host_request", value))
            return
        if (
            type(request_id) not in (str, int)
            or len(str(request_id)) > 128
            or request_id in self.requests
            or len(self.requests) >= 8
            or not isinstance(params, dict)
            or params.get("threadId") != self.thread_id
            or self.turn_id is None
            or params.get("turnId") != self.turn_id
        ):
            raise ValueError("Unexpected provider request")
        payload = {"method": method, "params": params}
        if params.get("itemId") in self.items:
            payload["item"] = self.items[params["itemId"]]
        if len(json.dumps(payload).encode()) > 65536:
            raise ValueError("Provider request preview limit exceeded")
        self.requests[request_id] = (method, params)
        self.requested.emit(str(request_id), payload)

    def respond(self, request_id, result):
        require_owner_thread(self)
        native_id = next((key for key in self.requests if str(key) == request_id), None)
        if native_id is None or self.stopped:
            raise ValueError("Provider request is no longer active")
        self.requests.pop(native_id)
        self._write({"id": native_id, "result": result})

    def _read(self):
        self.buffer.extend(bytes(self.process.read(LINE_LIMIT + 1)))
        if self.buffer and not self.stopped:
            self.alive.emit()  # Codex said something: not stuck.
        context = "notification"
        try:
            while b"\n" in self.buffer and not self.stopped:
                raw, _, rest = self.buffer.partition(b"\n")
                self.buffer = bytearray(rest)
                if len(raw) > LINE_LIMIT:
                    raise ValueError("Provider output limit")
                value = json.loads(
                    raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError())
                )
                if not isinstance(value, dict):
                    raise ValueError("Invalid provider envelope")
                if "id" in value and "method" in value:
                    context = (
                        value["method"]
                        if value["method"]
                        in {
                            "currentTime/read",
                            "item/tool/requestUserInput",
                            "tool/requestUserInput",
                            "item/commandExecution/requestApproval",
                            "item/fileChange/requestApproval",
                            "item/permissions/requestApproval",
                        }
                        else "unsupported host request"
                    )
                    self._host_request(value)
                    continue
                if "id" in value:
                    request_id = value["id"]
                    if (
                        request_id in self.pending
                        and "error" in value
                        and self.pending[request_id][0].__name__ == "_interrupted"
                    ):
                        # The turn ended before the interrupt arrived: fine.
                        self.pending.pop(request_id)
                        continue
                    if (
                        type(request_id) is not int
                        or request_id not in self.pending
                        or "error" in value
                    ):
                        raise ValueError("Provider request failed")
                    callback, _ = self.pending.pop(request_id)
                    context = callback.__name__
                    callback(value["result"])
                else:
                    context = (
                        value["method"]
                        if value["method"]
                        in {
                            "turn/started",
                            "turn/completed",
                            "item/started",
                            "item/completed",
                            "item/agentMessage/delta",
                        }
                        else "notification"
                    )
                    self._event(value["method"], value.get("params", {}))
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
                f"Codex connection failed while handling {context} ({type(error).__name__}). "
                "Start a new chat; existing work will not be retried. "
                "Report this event name if it happens again."
            )

    def _timeouts(self):
        if any(deadline < time.monotonic() for _, deadline in self.pending.values()):
            self._fail(
                "Codex did not respond in time. Existing work will not be retried."
            )

    def _fail(self, text):
        if not self.stopped:
            self.stop()
            self.failed.emit(text)

    def _finished(self, *_):
        if not self.stopped:
            self._fail(
                "Codex disconnected. Check Receipts before starting another chat."
            )

    def interrupt(self):
        """Pause All Agents: stop the reply under way (turn/interrupt); the
        chat stays, and its turn ends as interrupted."""
        require_owner_thread(self)
        if self.stopped or not self.turn_id or not self.thread_id:
            return False
        self.interrupting = True
        self._request(
            "turn/interrupt",
            {"threadId": self.thread_id, "turnId": self.turn_id},
            self._interrupted,
        )
        return True

    def _interrupted(self, _result):
        """turn/interrupt was accepted; turn/completed follows."""

    def stop(self):
        require_owner_thread(self)
        if self.stopped:
            return
        self.stopped = True
        self.deadline.stop()
        self.pending.clear()
        self.requests.clear()
        self.items.clear()
        pid = self.process.processId()
        if not pid and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)
        if pid:
            # The child owns this process group. Kill its MCP children as well;
            # never touch another Codex instance or a shared app-server daemon.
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
