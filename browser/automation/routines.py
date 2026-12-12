"""Routines: your agent does something on a schedule.

"Every weekday at 8:00, read my inbox and calendar and tell me what matters."
A routine has what to ask, when (daily at a time on chosen days, or every few
hours), and optionally pages to read first: Steed opens each in the
background with the profile's sign-ins and puts its text in the message, so
the agent needs no browser access for them. Anything more the agent wants to
do still asks for your permission.

A routine is kept and run as the automation it is (browser/automation/
automations.py: from_routine; kept in <config>/automations.json). This module
checks a routine (check), says when it runs (describe, last_due) and reads
what it reads (Gatherer, which automations' reading step uses too).
"""

from datetime import datetime, timedelta

from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

from browser import webengine
from browser.incognito import is_private

MAX_PAGES = 5
READ_TIMEOUT_MS = 45000
SETTLE_MS = 2500
EVERY_HOURS = (1, 2, 3, 4, 6, 8, 12)
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def check(routine):
    """A routine from what you entered; ValueError says what is wrong."""
    name = " ".join(str(routine.get("name", "")).split())[:80]
    ask = str(routine.get("ask", "")).strip()[:4000]
    if not ask and routine.get("tell") == "changes":
        ask = "Tell me what changed."
    if not name or not ask:
        raise ValueError("Give the routine a name and say what to ask.")
    kind = routine.get("kind", "daily")
    found = {"name": name, "ask": ask, "kind": kind}
    if kind == "daily":
        at = str(routine.get("at", "08:00"))
        try:
            hour, minute = (int(n) for n in at.split(":"))
            if not (0 <= hour < 24 and 0 <= minute < 60):
                raise ValueError
        except ValueError:
            raise ValueError("Write the time as hours:minutes, like 08:30.") from None
        try:
            raw = list(routine.get("days", range(7)))[:7]
            days = sorted({int(d) for d in raw if 0 <= int(d) < 7})
        except (TypeError, ValueError):
            raise ValueError(
                "Days are numbers from 0 (Monday) to 6 (Sunday)."
            ) from None
        if not days:
            raise ValueError("Choose at least one day.")
        found.update(at=f"{hour:02d}:{minute:02d}", days=days)
    elif kind == "hours":
        try:
            every = int(routine.get("every", 4))
        except (TypeError, ValueError):
            every = 0
        if every not in EVERY_HOURS:
            raise ValueError("Choose how many hours apart.")
        found["every"] = every
    else:
        raise ValueError("Choose when the routine runs.")
    pages = []
    listed = routine.get("pages", [])
    if not isinstance(listed, list):
        raise ValueError("Pages are a list of web addresses.")
    if len(listed) > MAX_PAGES:
        raise ValueError(f"A routine reads at most {MAX_PAGES} pages.")
    for page in listed:
        url = QUrl(str(page).strip())
        if url.scheme() in ("http", "https") and url.host():
            pages.append(url.toString())
        elif str(page).strip():
            raise ValueError(f"Not a web address: {page}")
    found["pages"] = pages
    from browser.automation.routine_steps import check_steps

    steps = check_steps(routine.get("steps"))
    if steps:
        found["steps"] = steps
    tell = routine.get("tell", "agent")
    if tell not in ("agent", "changes"):
        raise ValueError(
            "Choose whether your agent reads it or Steed tells you of changes."
        )
    if tell == "changes" and not (pages or any("read" in s for s in steps)):
        raise ValueError("To be told of changes, the routine has to read a page.")
    found["tell"] = tell
    if routine.get("signin"):
        found["signin"] = True
    if routine.get("brief"):
        found["brief"] = True
    return found


BRIEF_ASK = (
    "Give me a short brief for today: first what needs my attention, then "
    "anything else worth knowing, in a few lines. End with one line saying "
    "what you read (the pages and Steed's notes)."
)


def brief_notes(watches, since):
    """What Steed itself knows for a brief: watches that changed lately."""
    changed = [
        w for w in watches if w.get("last_change", 0) > since and w.get("last_summary")
    ][:10]
    if not changed:
        return "### From Steed\nNo watched page changed since the last brief."
    lines = [
        f"- {w['title'][:120]} ({w['url'][:200]}): {w['last_summary'][:300]}"
        for w in changed
    ]
    return "### From Steed: watched pages that changed\n" + "\n".join(lines)


def last_due(routine, now: datetime):
    """The latest time at or before now the routine was meant to run."""
    if routine["kind"] == "hours":
        created = datetime.fromtimestamp(routine.get("created", now.timestamp()))
        period = timedelta(hours=routine["every"])
        steps = (now - created) // period
        return created + steps * period if steps >= 1 else None
    hour, minute = (int(n) for n in routine["at"].split(":"))
    for back in range(8):
        day = (now - timedelta(days=back)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if day <= now and day.weekday() in routine["days"]:
            return day
    return None


def describe(routine):
    if routine["kind"] == "hours":
        return f"Every {routine['every']} hour{'s' * (routine['every'] != 1)}"
    days = routine["days"]
    which = (
        "Every day"
        if len(days) == 7
        else "Weekdays"
        if days == [0, 1, 2, 3, 4]
        else ", ".join(DAYS[d] for d in days)
    )
    return f"{which} at {routine['at']}"


# The page's text, and whether it asks for a sign-in instead.
READ_SCRIPT = """(() => ({
  text: document.body ? document.body.innerText : "",
  url: location.href,
  password: [...document.querySelectorAll("input[type=password]")]
    .some(field => field.getClientRects().length > 0),
}))()"""
SIGNED_OUT = (
    "(this page asked you to sign in; Steed told you, so say nothing more about it)"
)


def asks_to_sign_in(url, found):
    """Sent to a sign-in address, or showing a password field."""
    from browser.watches.watches import SIGN_IN

    landed = QUrl(found.get("url") or "")
    asked = QUrl(url)
    moved = landed.isValid() and (
        landed.host() != asked.host() or landed.path() != asked.path()
    )
    return bool(found.get("password")) or (
        moved and bool(SIGN_IN.search(landed.host() + landed.path()))
    )


def REASONS_NOTE(stopped):  # noqa: N802
    """Where saved steps stopped, in words for an agent."""
    from browser.automation.routine_steps import REASONS, describe_step

    number, step, reason = stopped
    return (
        f"(The saved steps stopped at step {number}, “{describe_step(step)}”: "
        f"{REASONS.get(reason, reason)}. Do this part yourself if you can.)"
    )


class Gatherer(QObject):
    """Reads what a routine or automation reads: its saved steps first (by
    Steed, no model), then its pages, signing in with your saved login when
    allowed. finished(read, stopped): [(title, url, text)] and where saved
    steps stopped, or None."""

    finished = pyqtSignal(list, object)
    needs_you = pyqtSignal(str)  # a page that wants a sign-in
    signed_in = pyqtSignal(str, str)  # site, outcome

    def __init__(
        self, registry, profile, pages=(), steps=(), signin=False, parent=None
    ):
        super().__init__(parent)
        self.registry, self.profile = registry, profile
        self.pending, self.steps, self.signin = list(pages), list(steps), signin
        self.read, self.stopped = [], None
        self.current = None  # A runner or page in progress.
        self.closed = False

    def start(self):
        if self.steps:
            self._run_steps()
        else:
            self._next_page()

    def close(self):
        self.closed = True
        current, self.current = self.current, None
        if current is not None and not sip.isdeleted(current):
            sip.delete(current)

    def _profile(self):
        return self.registry.get(self.profile)

    def _run_steps(self):
        from browser.automation.routine_steps import StepRunner

        try:
            profile = self._profile()
        except (ValueError, OSError):
            self.stopped = (1, self.steps[0], "not_loaded")
            self._next_page()
            return
        runner = StepRunner(profile, self.steps, self)
        self.current = runner

        def finished(pages, stopped):
            if self.closed:
                return
            self.current = None
            self.read.extend(pages)
            self.stopped = stopped
            runner.deleteLater()
            self._next_page()

        runner.finished.connect(finished)
        runner.start()

    def _next_page(self):
        if self.closed:
            return
        if not self.pending:
            self.finished.emit(list(self.read), self.stopped)
            return
        url = self.pending.pop(0)
        try:
            profile = self._profile()
        except (ValueError, OSError):
            self.read.append((url, url, ""))
            self._next_page()
            return
        page = webengine.background_page(profile, self)
        self.current = page
        done = []
        tried = []  # Signed in once on this page already.
        signing = []  # While signing in, its own page loads are not reads.

        def finish(found):
            if done or signing or self.closed:
                return
            title = page.title() if not sip.isdeleted(page) else url
            found = found if isinstance(found, dict) else {}
            text = found.get("text") if isinstance(found.get("text"), str) else ""
            if asks_to_sign_in(url, found):
                if self.signin and not tried and self._sign_in(page, signed_in):
                    tried.append(True)
                    signing.append(True)
                    return
                # Hand it to you rather than the agent: it can't sign in here.
                text = SIGNED_OUT
                self.needs_you.emit(url)
            done.append(True)
            self.read.append((title, url, text))
            if not sip.isdeleted(page):
                page.deleteLater()
            self.current = None
            self._next_page()

        def signed_in(ok):
            signing.clear()
            if done or self.closed or sip.isdeleted(page):
                return
            if ok:  # Back to the page it reads, now signed in.
                page.load(QUrl(url))
            else:
                finish({"password": True})

        def loaded(ok):
            if not ok:
                finish({})
                return
            QTimer.singleShot(
                SETTLE_MS,
                lambda: (
                    not sip.isdeleted(page)
                    and webengine.run_script(
                        page, READ_SCRIPT, finish, world=webengine.STEED_WORLD
                    )
                ),
            )

        page.loadFinished.connect(loaded)
        QTimer.singleShot(READ_TIMEOUT_MS, lambda: finish({}))
        page.load(QUrl(url))

    def _sign_in(self, page, then):
        """Sign in on page with the profile's saved login, if there is one."""
        from browser.automation.page_signin import PageSignin
        from browser.passwords.bitwarden import Logins
        from browser.passwords.password_service import login_origin

        origin = login_origin(page.url())
        passwords = getattr(self.registry, "passwords", None)
        try:
            vault = passwords.vault(self.profile) if passwords else None
        except (ValueError, OSError):
            vault = None
        if vault is not None and not vault.unlocked:
            vault = None
        bitwarden = getattr(self.registry, "bitwarden", None)
        if bitwarden is not None and not bitwarden.unlocked:
            bitwarden = None
        logins = Logins(vault, bitwarden).logins(origin) if origin else []
        if not logins:
            return False
        signer = PageSignin(page, origin, logins[0], self)

        def finished(outcome):
            signer.deleteLater()
            self.signed_in.emit(origin, outcome)
            then(outcome == "signed_in")

        signer.finished.connect(finished)
        signer.start()
        return True


class Routines:
    """Adds a routine (yours, or an agent's you reviewed) as the automation it
    is; the registry's routines (ProfileRegistry.routines)."""

    def __init__(self, registry):
        self.registry = registry

    def add(self, routine, profile="global"):
        """A routine, kept as the automation it is."""
        from browser.automation.automations import from_routine

        if is_private(profile):
            raise ValueError("Routines do not run in incognito or the private profile.")
        found = check(routine)
        automation = self.registry.automations.add(from_routine(found), profile)
        return {**found, "id": automation["id"], "profile": profile}
