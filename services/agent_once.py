"""Ask the person's agent one question, from its command line.

For small judgments that need no browser access and no conversation: does
this page change match what was asked (watches), how should these tabs be
grouped (tab organizer). Any assistant works: a model you added (asked over its
chat API, with no tools), else Claude Code (`claude -p`) or Codex (`codex
exec`), whichever is installed. The "watch_agent" setting picks one ("claude",
"codex" or "model:<name>"). Only the prompt is sent; the reply is plain text.
"""

import json
import os
import shutil

from PyQt6.QtCore import (
    QByteArray,
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

TIMEOUT_MS = 120000
NAMES = {"claude": "Claude Code", "codex": "Codex"}
# A quick job sends only its prompt and wants text back: it needs none of an
# agent's tools, skills, MCP servers or memory, which every request carries
# (round 13, measured with Claude Code's /context: 22,176 tokens a request
# on a computer with Claude's apps, plugins and skills, 3,315 without; Codex's
# request 55,785 characters, 42,597 without). Both report what they used in
# their JSON output (Claude Code's stream-json, Codex's --json events).
QUICK_CLAUDE = [
    "--output-format",
    "stream-json",
    "--verbose",
    "--tools",
    "",
    "--disable-slash-commands",
    "--strict-mcp-config",
]
QUICK_CODEX = [
    "--json",
    *(
        part
        for override in (
            "skills.include_instructions=false",
            "features.tool_suggest=false",
            "features.goals=false",
            "features.image_generation=false",
            "features.shell_tool=false",
            "features.unified_exec=false",
            "features.view_image=false",
            "features.apps=false",
            "features.plugins=false",
            "features.sleep_tool=false",
            "include_permissions_instructions=false",
            "include_collaboration_mode_instructions=false",
        )
        for part in ("-c", override)
    ),
]
QUICK_ENVIRONMENT = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


def agent_commands():
    # One-off questions leave nothing in the person's own Claude Code or Codex
    # history (no saved session), and run in an empty folder of their own.
    return {
        "claude": ["claude", "-p", "--no-session-persistence", *QUICK_CLAUDE],
        "codex": ["codex", "exec", "--skip-git-repo-check", *QUICK_CODEX, "-"],
    }


def read_reply(kind, raw):
    """(the answer, what it used) from a quick job's output: Claude Code's
    stream-json lines ("claude"), Codex's --json events ("codex"), or text as
    it came (another command, or an older one), with no usage (None)."""
    from services.agent_provider import count, usage

    events = []
    for line in raw.splitlines():
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                events.append(value)
    if kind is None:  # Another name for it (a wrapper): what it printed says.
        types = {e.get("type") for e in events}
        kind = "claude" if "result" in types else "codex" if types else None
    if kind == "claude":
        result = next((e for e in reversed(events) if e.get("type") == "result"), None)
        if result is None or not isinstance(result.get("result"), str):
            return raw, None
        spent = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        cached = count(spent.get("cache_read_input_tokens"))
        report = usage(
            count(spent.get("input_tokens"))
            + count(spent.get("cache_creation_input_tokens"))
            + cached,
            spent.get("output_tokens"),
            cached,
            result.get("total_cost_usd"),
        )
        init = next(
            (
                e
                for e in events
                if e.get("type") == "system" and e.get("subtype") == "init"
            ),
            None,
        )
        if report is not None and init is not None:
            from services.claude_code_provider import claude_billing

            billing = claude_billing(init, os.environ.keys())
            report.update(billed("Claude Code", billing))
        return result["result"], report
    if kind == "codex":
        said = [
            e["item"]["text"]
            for e in events
            if e.get("type") == "item.completed"
            and isinstance(e.get("item"), dict)
            and e["item"].get("type") == "agent_message"
            and isinstance(e["item"].get("text"), str)
        ]
        if not said:
            return raw, None
        turns = [e for e in events if e.get("type") == "turn.completed"]
        spent = turns[-1].get("usage") if turns else None
        spent = spent if isinstance(spent, dict) else {}
        report = usage(
            spent.get("input_tokens"),
            spent.get("output_tokens"),
            spent.get("cached_input_tokens"),
        )
        if report is not None:
            # Codex says what its use comes out of only in a chat
            # (account/read): as it last said it there, else not reported.
            from services.agent_activity import known_billing

            report.update(known_billing("Codex"))
        return "\n\n".join(said), report
    return raw, None


def billed(agent, billing):
    """A quick job's billing as its agent said it, with the plan's name its
    chats last reported for that kind; {} when it didn't say."""
    from services.agent_activity import known_billing

    if not billing:
        return {}
    known = known_billing(agent)
    if known.get("billing") == billing and known.get("plan"):
        return {"billing": billing, "plan": known["plan"]}
    return {"billing": billing}


def without_saving(command):
    """Codex's command with --ephemeral when this Codex knows it (checked
    when a question is actually asked, never just to list assistants)."""
    if (
        command[:2] == ["codex", "exec"]
        and "--ephemeral" not in command
        and codex_ephemeral()
    ):
        return [*command[:-1], "--ephemeral", command[-1]]
    return command


_ephemeral = {}


def codex_ephemeral():
    """Whether this Codex can run without saving a session (asked once)."""
    path = shutil.which("codex")
    if path is None:
        return False
    if path not in _ephemeral:
        import subprocess

        try:
            help_text = subprocess.run(
                [path, "exec", "--help"], capture_output=True, text=True, timeout=10
            ).stdout
        except (OSError, subprocess.SubprocessError):
            help_text = ""
        _ephemeral[path] = "--ephemeral" in help_text
    return _ephemeral[path]


def helper_folder():
    """An empty folder for one-off questions: no project files, AGENTS.md or
    repository around them."""
    import tempfile
    from pathlib import Path

    folder = Path(tempfile.gettempdir()) / f"steed-helper-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    return str(folder)


def _models(config):
    from services.model_assistant import clean_model

    found = []
    for entry in (config.get("models", []) if config is not None else []) or []:
        try:
            found.append(clean_model(entry))
        except ValueError:
            continue
    return found


def agent_command(config):
    """What to ask: the helper you chose, else your agent in the sidebar (its
    agent for new chats), else a model you added (its settings, a dict), else
    the command line of the first installed coding agent; None when there
    is none."""
    choice = config.get("watch_agent", "") if config is not None else ""
    sidebar = config.get("new_chat_agent", "") if config is not None else ""
    models = _models(config)
    commands = agent_commands()
    for key in (choice, sidebar):
        if isinstance(key, str) and key.startswith("model:"):
            chosen = [m for m in models if "model:" + m["name"] == key]
            if chosen:
                return chosen[0]
        if key in commands and shutil.which(commands[key][0]):
            return with_effort(config, key, with_model(config, key, commands[key]))
    if models:
        return models[0]
    for name in _in_order(commands):
        if shutil.which(commands[name][0]):
            return with_effort(config, name, with_model(config, name, commands[name]))
    return None


# How hard quick jobs think (Settings → Agents → Quick jobs; config
# quick_job_effort): as each agent is set (the default), or an effort of
# their own. Lower costs less (thinking is billed as output) and may answer
# less well, so it is your choice, never the default.
QUICK_EFFORT = "quick_job_effort"
EFFORTS = (
    ("", "As each agent is set"),
    ("low", "Briefly (low effort, costs less)"),
    ("medium", "Medium effort"),
    ("high", "Hard (high effort, costs more)"),
)  # As services.agent_provider.EFFORTS (for chats).


def quick_effort(config):
    value = config.get(QUICK_EFFORT, "") if config is not None else ""
    return value if value in dict(EFFORTS) else ""


def with_effort(config, agent, command):
    """The command with the effort you chose for quick jobs, if any."""
    effort = quick_effort(config)
    if not effort:
        return command
    if agent == "codex":
        override = f'model_reasoning_effort="{effort}"'
        return [*command[:-1], "-c", override, command[-1]]  # "-" stays last.
    return [*command, "--effort", effort]


def _in_order(commands):
    """The agents' keys in the order a new chat picks them (Codex, then
    Claude Code: agent_providers.assistants), any others after."""
    first = [key for key in ("codex", "claude") if key in commands]
    return first + [key for key in commands if key not in first]


def with_model(config, agent, command):
    """The command with the model you chose for this agent in Steed (its own
    default otherwise)."""
    from services.agent_models import chosen

    model = chosen(config, agent) if config is not None else None
    if not model:
        return command
    if agent == "codex":
        return [*command[:-1], "-m", model, command[-1]]  # "-" (stdin) stays last.
    return [*command, "--model", model]


def helper_choices(config):
    """The assistants that can help: [(key, label)] for the "watch_agent"
    setting, models you added first, then coding agents installed here."""
    found = [("model:" + m["name"], m["name"]) for m in _models(config)]
    found += [(key, NAMES[key]) for key in installed_agents()]
    return found


def installed_agents():
    """The coding agents on this computer that can answer one question, in
    the order a new chat picks them."""
    commands = agent_commands()
    return [k for k in _in_order(commands) if shutil.which(commands[k][0])]


def sidebar_helper(config):
    """Your agent in the sidebar (its agent for new chats), when it can also
    be the helper; else None."""
    key = config.get("new_chat_agent", "") if config is not None else ""
    return key if key in dict(helper_choices(config)) else None


def quick_job_choices(config):
    """[(value, label)] for Settings → Agents → Quick jobs: your sidebar
    agent ("", the default: it follows the agent new chats use, with its
    model), then each assistant that can answer one question."""
    choices = helper_choices(config)
    following = sidebar_helper(config) or (choices[0][0] if choices else None)
    name = dict(choices).get(following)
    first = f"Your sidebar agent ({name})" if name else "Your sidebar agent"
    return [("", first), *choices]


def choose_quick_jobs(config, value):
    """Quick jobs use value ("" for your sidebar agent)."""
    if value not in dict(quick_job_choices(config)):
        raise ValueError("That assistant is not available.")
    config.set("watch_agent", value)


def helper_chosen(config):
    """The helper you chose, if it is still there; else None."""
    choice = config.get("watch_agent", "") if config is not None else ""
    return choice if choice in dict(helper_choices(config)) else None


def agent_name(command):
    if isinstance(command, dict):
        return command["name"]
    executable = (command or [""])[0]
    return next(
        (label for key, label in NAMES.items() if executable.endswith(key)),
        "your agent",
    )


class AgentOnce(QObject):
    """One question in flight: answered(text) or failed(reason)."""

    answered = pyqtSignal(str)
    failed = pyqtSignal(str)
    # What the agent reported using for it ({input_tokens, output_tokens,
    # cached_tokens, cost_usd?, billing?, plan?}), before answered.
    used = pyqtSignal(dict)

    def __init__(self, command, prompt, parent=None, timeout_ms=TIMEOUT_MS):
        super().__init__(parent)
        self.name = agent_name(command)
        self.title = self.name[:1].upper() + self.name[1:]  # Starts a sentence.
        self.output = bytearray()
        self.done = False
        self.process = None
        self.reply = None
        self.timer = QTimer(self, singleShot=True, interval=timeout_ms)
        self.timer.timeout.connect(self._timeout)
        if isinstance(command, dict):
            self._ask_model(command, prompt)
            return
        command = without_saving(list(command))
        self.kind = next(
            (key for key in NAMES if os.path.basename(command[0]) == key), None
        )
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        for name, value in QUICK_ENVIRONMENT.items():
            environment.insert(name, value)
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(helper_folder())
        self.process.setProgram(command[0])
        self.process.setArguments(command[1:])
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.process.start()
        self.process.write(prompt.encode())
        self.process.closeWriteChannel()
        self.timer.start()

    def _ask_model(self, entry, prompt):
        from services.model_assistant import api_key

        try:
            key = api_key(entry)
        except ValueError as error:
            reason = str(error)
            QTimer.singleShot(0, lambda: self._fail(reason))
            return
        request = QNetworkRequest(QUrl(entry["base_url"] + "/chat/completions"))
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json"
        )
        if key:
            request.setRawHeader(b"Authorization", f"Bearer {key}".encode())
        # The key goes to that address only: no redirects, no cookies.
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        for attribute in (
            QNetworkRequest.Attribute.CookieLoadControlAttribute,
            QNetworkRequest.Attribute.CookieSaveControlAttribute,
            QNetworkRequest.Attribute.AuthenticationReuseAttribute,
        ):
            request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
        body = {
            "model": entry["model"],
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        }
        self.network = QNetworkAccessManager(self)
        reply = self.reply = self.network.post(
            request, QByteArray(json.dumps(body).encode())
        )

        def finish():
            reply.deleteLater()
            if self.done:
                return
            data = bytes(reply.readAll()[: 4 * 1024 * 1024])
            try:
                if reply.error() != QNetworkReply.NetworkError.NoError:
                    raise ValueError
                text = json.loads(data)["choices"][0]["message"]["content"]
                if not isinstance(text, str):
                    raise ValueError
            except (ValueError, KeyError, TypeError, IndexError):
                status = reply.attribute(
                    QNetworkRequest.Attribute.HttpStatusCodeAttribute
                )
                why = f" (HTTP {status})" if status else ""
                self._fail(
                    f"{entry['name']} did not answer{why}. Check its address, "
                    "model and key in Agents → Add an Assistant…."
                )
                return
            self.done = True
            self.timer.stop()
            self.answered.emit(text)

        reply.finished.connect(finish)
        self.timer.start()

    def _fail(self, reason):
        if not self.done:
            self.done = True
            self.timer.stop()
            self.failed.emit(reason)

    @property
    def running(self):
        return not self.done

    def _read(self):
        self.output.extend(bytes(self.process.readAllStandardOutput()))

    def _finished(self, code, _status):
        if self.done:
            return
        self._read()
        self.done = True
        self.timer.stop()
        if code == 0:
            text, report = read_reply(
                getattr(self, "kind", None), self.output.decode("utf-8", "replace")
            )
            if report is not None:
                self.used.emit({"agent": self.title, **report})
            self.answered.emit(text)
        else:
            self.failed.emit(self._why_not(code))

    def _why_not(self, code):
        """Which assistant, what it said last, and what to try."""
        said = bytes(self.process.readAllStandardError()).decode("utf-8", "replace")
        lines = [line.strip() for line in said.splitlines() if line.strip()]
        detail = f": {lines[-1][:160]}" if lines else f" (it stopped with code {code})"
        return (
            f"{self.title} did not answer{detail}. Check that {self.name} works and "
            "is signed in, or choose another assistant in Agents → Add an "
            "Assistant…."
        )

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and not self.done:
            self.done = True
            self.timer.stop()
            self.failed.emit(
                f"{self.title} could not be started. Choose another assistant in "
                "Agents → Add an Assistant…."
            )

    def _timeout(self):
        if self.done:
            return
        if self.process is not None:
            self.process.kill()
        else:
            self._fail(f"{self.title} did not answer in time.")
            if self.reply is not None:
                self.reply.abort()

    def stop(self):
        self.done = True
        self.timer.stop()
        if self.reply is not None and not self.reply.isFinished():
            self.reply.abort()
        if self.process is None:
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
