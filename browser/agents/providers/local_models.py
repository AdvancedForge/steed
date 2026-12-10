"""Models on this computer for Steed's quick jobs (round 15, "GPU hours").

Ollama, llama.cpp's server, LM Studio and vLLM each answer the OpenAI chat API
on this computer. Steed looks for one on its default port (127.0.0.1 only,
when Settings opens or you ask it to look again), lists the models it has, and
Settings → Agents → Quick jobs offers "On this computer: <model>"; or your own
endpoint and model (one on your network, or an https one). Steed never
downloads or starts a model: you start the server and get the model yourself.

A quick job on such a model sends its question there and nowhere else; when
its answer doesn't fit (or it doesn't answer), your sidebar agent answers
instead, unless you said not to (quick_job_fallback).
"""

import ipaddress
import json
import re
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

# Each server's default port on this computer, in the order they are listed.
SERVERS = (
    ("Ollama", 11434),
    ("LM Studio", 1234),
    ("llama.cpp", 8080),
    ("vLLM", 8000),
)
PROBE_MS = 1500
MOST_MODELS = 50
MODEL_NAME = re.compile(r"[\w.:/@+-]{1,200}")
# Models that embed or rank text rather than answer: not offered.
NOT_CHAT = re.compile(r"embed|rerank|\bbge\b|bge-|minilm", re.IGNORECASE)
LOOPBACK = ("localhost", "127.0.0.1", "::1")

# config: the quick jobs' assistant ("watch_agent") is "local:<model>@<address>"
# for one of these; the last one chosen stays offered ("quick_job_local").
PREFIX = "local:"
OWN = "local:own"  # Settings' "Your own endpoint…".
LAST = "quick_job_local"
# When its answer doesn't fit: your sidebar agent answers ("agent", the
# default), or the job says so and nothing leaves this computer ("off").
FALLBACK = "quick_job_fallback"
FALLBACKS = (
    ("agent", "Your sidebar agent answers instead"),
    ("off", "Say so: nothing leaves this computer"),
)

_found = []  # [{"server", "base_url", "models"}] the last time Steed looked.
_looked_at = None


def found():
    """What the last look found: [{"server", "base_url", "models"}]."""
    return [dict(server, models=list(server["models"])) for server in _found]


def looked():
    """Whether Steed has looked for models on this computer this run."""
    return _looked_at is not None


def remember(servers):
    global _found, _looked_at
    _found = [s for s in servers if s.get("models")]
    _looked_at = time.monotonic()


def where(base_url):
    """Where a server is: "computer" (this one), "network" (a private
    address on your network) or "remote" (anywhere else, over https)."""
    host = (urlsplit(base_url).hostname or "").lower()
    if host in LOOPBACK:
        return "computer"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return (
            "network" if host.endswith((".local", ".lan", ".home.arpa")) else "remote"
        )
    return (
        "computer"
        if address.is_loopback
        else "network"
        if address.is_private
        else "remote"
    )


def clean_endpoint(address):
    """An OpenAI-compatible API address ("http://localhost:11434/v1"),
    checked; ValueError with a plain reason."""
    if not isinstance(address, str) or not address.strip():
        raise ValueError("Give the server's address, e.g. http://localhost:11434/v1")
    address = address.strip().rstrip("/")
    parts = urlsplit(address)
    if (
        len(address) > 512
        or parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Give the server's address, e.g. http://localhost:11434/v1")
    try:
        _ = parts.port
    except ValueError:
        raise ValueError("That address has a port Steed can't read.") from None
    if parts.scheme == "http" and where(address) == "remote":
        raise ValueError(
            "Use https for a server that is not on this computer or your network."
        )
    return address


def clean_name(model):
    """A model's name as its server knows it ("qwen3:4b"); ValueError."""
    model = model.strip() if isinstance(model, str) else ""
    if not MODEL_NAME.fullmatch(model):
        raise ValueError("Give the model's name as the server knows it, e.g. qwen3:4b")
    return model


def key(base_url, model):
    """The quick jobs' choice for a model at an address."""
    return f"{PREFIX}{model}@{base_url}"


def parse_key(value):
    """(address, model) from a choice made by key(), checked; else None."""
    if not isinstance(value, str) or not value.startswith(PREFIX) or value == OWN:
        return None
    model, at, base_url = value[len(PREFIX) :].rpartition("@")
    if not at:
        return None
    try:
        return clean_endpoint(base_url), clean_name(model)
    except ValueError:
        return None


def server_name(base_url):
    """The server a detected address is ("Ollama"), else None."""
    for server in _found:
        if server["base_url"] == base_url:
            return server["server"]
    parts = urlsplit(base_url)
    if where(base_url) == "computer":
        return next((name for name, port in SERVERS if port == parts.port), None)
    return None


def label(base_url, model, running=True, server=None):
    """How a choice reads: "On this computer: qwen3:4b (Ollama)"."""
    place = where(base_url)
    host = urlsplit(base_url).hostname
    if place == "computer":
        server = server_name(base_url) or server
        text = f"On this computer: {model}" + (f" ({server})" if server else "")
    elif place == "network":
        text = f"On your network: {model} ({host})"
    else:
        text = f"Your endpoint: {model} ({host})"
    return text + ("" if running else " — not running now")


def running(base_url, model):
    return any(s["base_url"] == base_url and model in s["models"] for s in _found)


def choices(config):
    """[(value, label)] of the models quick jobs can use: each one found on
    this computer, and the one last chosen (even when it isn't running)."""
    offered = [
        (key(server["base_url"], model), label(server["base_url"], model))
        for server in _found
        for model in server["models"]
    ]
    last = config.get(LAST) if config is not None else None
    if isinstance(last, dict):
        chosen = parse_key(key(str(last.get("base_url")), str(last.get("model"))))
        if chosen is not None and key(*chosen) not in dict(offered):
            up = not looked() or running(*chosen)
            server = last.get("server") if isinstance(last.get("server"), str) else None
            offered.append((key(*chosen), label(*chosen, up, server)))
    return offered


def choose(config, value):
    """Quick jobs use this model (a key()); it stays offered afterwards."""
    chosen = parse_key(value)
    if chosen is None:
        raise ValueError("Choose a model on this computer, or give its address.")
    server = server_name(chosen[0])
    config.set(
        LAST,
        {
            "base_url": chosen[0],
            "model": chosen[1],
            **({"server": server} if server else {}),
        },
    )
    config.set("watch_agent", key(*chosen))


def fallback(config):
    value = config.get(FALLBACK, "agent") if config is not None else "agent"
    return value if value in dict(FALLBACKS) else "agent"


def entry(value):
    """What AgentOnce asks for a local choice: {"name", "base_url", "model",
    "key": "none", "local"}; None for anything else."""
    chosen = parse_key(value)
    if chosen is None:
        return None
    base_url, model = chosen
    place = where(base_url)
    host = urlsplit(base_url).hostname
    name = f"{model} on this computer" if place == "computer" else f"{model} on {host}"
    return {
        "name": name,
        "base_url": base_url,
        "model": model,
        "key": "none",
        "local": place,
    }


def is_local(command):
    """Whether a quick job's assistant is a model of yours (this module's)."""
    return isinstance(command, dict) and bool(command.get("local"))


def billing(command):
    """What a local model's use comes out of, for its usage line."""
    return "local" if command.get("local") == "computer" else "own_server"


def models_in(data):
    """The chat models an OpenAI-compatible /models answer lists."""
    listed = data.get("data") if isinstance(data, dict) else None
    if not isinstance(listed, list):
        listed = data.get("models") if isinstance(data, dict) else None  # Ollama's own.
    names = []
    for item in listed if isinstance(listed, list) else []:
        name = item.get("id") or item.get("name") if isinstance(item, dict) else None
        if (
            isinstance(name, str)
            and MODEL_NAME.fullmatch(name)
            and not NOT_CHAT.search(name)
            and name not in names
        ):
            names.append(name)
    return sorted(names)[:MOST_MODELS]


def chat_body(entry_, prompt, schema=None, structured=True):
    """The chat request for one question: the prompt alone, and for a model
    of yours, steady answers (temperature 0) shaped by the job's JSON schema
    where the server supports it."""
    body = {
        "model": entry_["model"],
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    if entry_.get("local"):
        body["temperature"] = 0
        if schema is not None and structured:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": schema},
            }
    return body


THINKING = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def answer_text(value):
    """The answer in a chat completion, without a model's <think> notes."""
    content = value["choices"][0]["message"]["content"]
    if isinstance(content, list):  # Some servers send parts.
        content = "".join(
            str(p.get("text", "")) for p in content if isinstance(p, dict)
        )
    if not isinstance(content, str):
        raise ValueError("No answer")
    return THINKING.sub("", content).strip()


def usage_of(value):
    """(input tokens, output tokens) a chat completion reports, or None."""
    spent = value.get("usage") if isinstance(value, dict) else None
    if not isinstance(spent, dict):
        return None
    tokens = spent.get("prompt_tokens"), spent.get("completion_tokens")
    return tokens if all(isinstance(t, int) and t >= 0 for t in tokens) else None


def look_now(servers=None, timeout=PROBE_MS / 1000):
    """Look for models on this computer now, without Qt (scripts): the
    servers found, as found() lists them."""
    import urllib.request

    servers = SERVERS if servers is None else servers
    results = []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for name, port in servers:
        base_url = f"http://127.0.0.1:{port}/v1"
        try:
            with opener.open(base_url + "/models", timeout=timeout) as response:
                models = models_in(json.loads(response.read(1024 * 1024)))
        except (OSError, ValueError):
            continue
        if models:
            results.append({"server": name, "base_url": base_url, "models": models})
    remember(results)
    return found()


class Finder(QObject):
    """Looks for models on this computer without blocking: done() once each
    default port answered or gave up (PROBE_MS)."""

    done = pyqtSignal()

    def __init__(self, parent=None, servers=None):
        super().__init__(parent)
        self.servers = list(servers or SERVERS)
        self.network = QNetworkAccessManager(self)
        self.results = {}
        self.waiting = 0
        self.finished = False

    def look(self):
        self.results = {}
        self.waiting = len(self.servers)
        self.finished = False
        for name, port in self.servers:
            base_url = f"http://127.0.0.1:{port}/v1"
            request = QNetworkRequest(QUrl(base_url + "/models"))
            request.setTransferTimeout(PROBE_MS)
            request.setAttribute(
                QNetworkRequest.Attribute.RedirectPolicyAttribute,
                QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
            )
            for attribute in (
                QNetworkRequest.Attribute.CookieLoadControlAttribute,
                QNetworkRequest.Attribute.CookieSaveControlAttribute,
            ):
                request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
            reply = self.network.get(request)
            reply.finished.connect(
                lambda reply=reply, name=name, base_url=base_url: self._answered(
                    reply, name, base_url
                )
            )
        if not self.servers:
            self._end()

    def _answered(self, reply, name, base_url):
        try:
            if reply.error() == QNetworkReply.NetworkError.NoError:
                models = models_in(json.loads(bytes(reply.read(1024 * 1024))))
                if models:
                    self.results[base_url] = {
                        "server": name,
                        "base_url": base_url,
                        "models": models,
                    }
        except ValueError:
            pass
        reply.deleteLater()
        self.waiting -= 1
        if self.waiting <= 0:
            self._end()

    def _end(self):
        if self.finished:
            return
        self.finished = True
        remember(
            [
                self.results[f"http://127.0.0.1:{port}/v1"]
                for _, port in self.servers
                if f"http://127.0.0.1:{port}/v1" in self.results
            ]
        )
        self.done.emit()
