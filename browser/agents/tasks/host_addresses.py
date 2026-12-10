"""The addresses a site's name resolves to, checked before an agent's page
reaches it (DNS rebinding).

Qt WebEngine resolves names inside Chromium's network service and offers no
hook between resolving a name and connecting, so the request checks of
agents' task pages see names, not addresses: a public name that resolves (at
once, or later: DNS rebinding) to an address on your network or on this
computer would pass them. Steed therefore resolves each name itself, on a
background thread, and keeps the answer for a minute, about as long as
Chromium keeps the system resolver's. A task page's request is allowed only on
a fresh answer (browser/agents/pages/browser_backend.py), and refused when a public name
resolves to a private or loopback address the person did not allow
(task_policy.address_reason).

Chromium still resolves the name again for its own connection, so a name whose
answer changes between the two lookups can slip past; only a check where the
connection is made (Chrome's Local Network Access) closes that.
"""

import ipaddress
import socket
import threading
import time
from concurrent.futures import Future

# How long an answer is trusted, and when a name in use is looked up again
# in the background so it stays fresh.
FRESH_SECONDS = 60.0
REFRESH_SECONDS = 40.0
# Names kept at most (oldest dropped first).
MOST = 1024


def system_resolve(host):
    """Every address the system's resolver gives a name; () when none."""
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return ()
    return tuple(sorted({info[4][0].split("%", 1)[0] for info in found}))


def local(address):
    """An address on this computer or your network, or no address at all
    anyone should reach (anything that is not a public address)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


class HostAddresses:
    """Names resolved off the Qt thread; read from any thread."""

    def __init__(self, resolver=system_resolve, *, clock=time.monotonic):
        self.resolver = resolver
        self.clock = clock
        self._answers = {}  # host -> (when, addresses)
        self._pending = {}  # host -> Future of addresses
        self._lock = threading.Lock()

    def fresh(self, host):
        """The addresses of a fresh answer, or None (then look it up). A name
        in use is looked up again in the background before its answer ages."""
        with self._lock:
            answer = self._answers.get(host)
        if answer is None:
            return None
        age = self.clock() - answer[0]
        if age >= FRESH_SECONDS:
            return None
        if age >= REFRESH_SECONDS:
            self.lookup(host, again=True)
        return answer[1]

    def lookup(self, host, *, again=False):
        """A Future of the name's addresses: done at once with a fresh
        answer, else resolved on a background thread."""
        with self._lock:
            pending = self._pending.get(host)
            if pending is not None:
                return pending
            answer = self._answers.get(host)
            if (
                not again
                and answer is not None
                and self.clock() - answer[0] < FRESH_SECONDS
            ):
                done = Future()
                done.set_result(answer[1])
                return done
            pending = self._pending[host] = Future()
        threading.Thread(
            target=self._resolve, args=(host, pending), daemon=True
        ).start()
        return pending

    def _resolve(self, host, pending):
        try:
            addresses = tuple(self.resolver(host))
        except Exception:
            addresses = ()
        with self._lock:
            self._answers.pop(host, None)
            self._answers[host] = (self.clock(), addresses)
            while len(self._answers) > MOST:
                self._answers.pop(next(iter(self._answers)))
            self._pending.pop(host, None)
        pending.set_result(addresses)
