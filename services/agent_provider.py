"""Shared contract for external runtimes; providers never own browser authority."""

import json
import re

from PyQt6.QtCore import QObject, pyqtSignal

# How agents word a sign-in failure, where they give no structured sign:
# Claude Code's "Not logged in · Please run /login" or "Invalid API key", its
# model API's 401 ("API Error: 401 … authentication_error"), Codex's "401
# Unauthorized", an expired token. Merely mentioning authentication or 401
# is not one: a tool or MCP server can fail to sign in while the agent is.
SIGNIN_WORDS = re.compile(
    r"not logged in|please run /login|log ?in again|invalid api key|"
    r"\bunauthori[sz]ed\b|\bapi error: ?401\b|authentication_error|"
    r"token (?:has )?expired|not signed in|sign in again",
    re.IGNORECASE,
)


def signin_problem(text):
    """Whether an agent's error says it is not signed in."""
    return isinstance(text, str) and bool(SIGNIN_WORDS.search(text))


def steed_answer(text):
    """Whether a failed tool call's text is Steed's own answer (a JSON
    refusal it already shows); anything else never reached Steed."""
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return False
    return isinstance(value, dict) and "error" in value


def tools_note(agent, detail):
    """The chat's note when the agent's Steed tools failed to start."""
    detail = " ".join(str(detail or "").split())[:160]
    return (
        f"{agent} couldn't reach Steed's browser tools"
        + (f" ({detail})" if detail else "")
        + ". Nothing was done in the browser. If it keeps happening, start a "
        "new chat or try another agent."
    )


def count(value):
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


def usage(input_tokens=0, output_tokens=0, cached_tokens=0, cost_usd=None):
    """One turn's usage as Steed records it, or None when nothing was reported.
    Cost is only ever what the runtime itself reported, never an estimate."""
    report = {
        "input_tokens": count(input_tokens),
        "output_tokens": count(output_tokens),
        "cached_tokens": count(cached_tokens),
    }
    if isinstance(cost_usd, (int, float)) and 0 <= cost_usd < 10_000:
        report["cost_usd"] = round(float(cost_usd), 6)
    if not any(report.values()):
        return None
    return report


class AgentProvider(QObject):
    request_resolved = pyqtSignal(str)
    requested = pyqtSignal(str, object)
    ready = pyqtSignal()
    accepted = pyqtSignal(str)
    message = pyqtSignal(str, str, bool)
    activity = pyqtSignal(str)
    model_reported = pyqtSignal(object)
    # [(model id, name)] the agent can use and its current one (ACP agents).
    models_listed = pyqtSignal(object, object)
    # Tokens (and cost, when the runtime says) one turn used: see usage().
    usage_reported = pyqtSignal(object)
    # The tokens the turn under way has used so far (no cost: runtimes say
    # that at the end), so the chat's total grows as it works.
    usage_progress = pyqtSignal(object)
    turn_done = pyqtSignal()
    failed = pyqtSignal(str)
    # A short note for the chat about something the agent ran into that Steed
    # can see in its events (its Steed tools failing to start): tools_note().
    noted = pyqtSignal(str)
    # The agent looked something up with its own web tools, outside Steed:
    # {"tool": "search"|"fetch", "query"|"url"}, for Agent activity.
    looked_up = pyqtSignal(object)
    # Set before failed when the agent was not signed in (failed says how).
    signin_failed = False

    def start(self, discovery, binding_file):
        raise NotImplementedError

    def send(self, message_id, text):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def interrupt(self):
        """Stop the reply under way (Pause All Agents), keeping the chat:
        True once asked, False when nothing is under way or it can't."""
        return False

    def change_model(self, model, accepted=None):
        """Another model for this chat's next replies (None: the agent's own
        default); accepted() once the agent has taken it. Agents that can't
        change it in a chat raise ValueError."""
        raise ValueError("This agent's model can't be changed in a chat.")
