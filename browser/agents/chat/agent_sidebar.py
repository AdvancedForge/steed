"""HTML agent conversations backed by the existing Python task authority."""

import re
import sqlite3
import time

from PyQt6 import sip
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QDockWidget

from browser.agents.approvals.task_dialog import TaskDialog
from browser.agents.chat.agent_request import AgentRequestDialog
from browser.agents.chat.conversation_health import (
    connection_state,
    delivery_label,
    latest_failure,
)

# Settings → Agents → New chats chooses what new chats start with: the agent
# (NEW_CHAT_AGENT), its model (OTHER_MODEL asks for any), the page you're on
# (PAGE_OFFERS), and more.
from browser.agents.chat.new_chat_settings import (
    NEW_CHAT_AGENT,
    OTHER_MODEL,
    PAGE_OFFER,
    PAGE_OFFERS,
)
from browser.agents.pages.page_inspector import PageInspectionError
from browser.agents.providers.agent_activity import (
    CHAT_COST_ASK,
    LONG_CHAT_TOKENS,
    billed_words,
    chat_cost_ask,
    chat_total,
    long_chat_note,
    tokens_text,
    usage_line,
    usage_parts,
)
from browser.agents.providers.agent_provider import plain_tool_names
from browser.agents.providers.agent_providers import BUSY_MESSAGE, LIMIT_MESSAGE
from browser.agents.tasks.task_messages import MESSAGE_BYTES
from browser.agents.tasks.task_store import ACTIVE_STATUSES
from browser.i18n import N_, fill, tr
from browser.menus.menu_layout import AGENT_PLACES
from browser.surfaces.html_surface import HtmlSurface

_ERRORS = (sqlite3.Error, OSError, RuntimeError, ValueError)
# Waiting chats offered to end for a new one (Steed runs two).
CHATS_OFFERED = 2
# The most of a conversation carried over to another agent (of a message's
# 8 KiB, leaving room for what you write and pages you attach).
EARLIER_BYTES = 4000
# A reply copied as shown (its HTML) up to this size (a command from the page
# stays under HtmlSurface's limit); longer, as text only.
COPY_HTML_LIMIT = 40000
# "Ask me before a chat passes": the amounts offered (0: don't ask).
COST_ASKS = (0.0, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)
# ...or an amount of your own (Other amount…), up to this.
OTHER_AMOUNT = "__other"
COST_ASK_MOST = 1000.0
# New Tab's errands, said beside the Agents menu's places in a new chat.
ERRANDS = (
    "Errands",
    "New Tab's one-click starts: watch a price, sum up your tabs, fill a form",
)
# Where an agent read pages out of sight, in its notes ("Codex read rei.com in
# its own window."), by its windows' kind (browser/agents/tasks/task_replay.
# with_sites) and whether there were several: its own, as Settings names it
# ("private" is incognito's and the private profile's word), or one it opened
# in a profile of yours.
WHERE_READ = {
    ("private", False): N_("its own window"),
    ("private", True): N_("its own windows"),
    ("own", False): N_("a window with your sign-ins"),
    ("own", True): N_("windows with your sign-ins"),
    ("both", True): N_("its own windows, some with your sign-ins"),
}
# What agents used so far (the chat list) is worked out again at most this
# often, or when a chat finishes a reply.
SPENT_SECONDS = 20
# The hidden sidebar's page (an engine process of its own) is freed after
# this long, as the command palette's is (round 11: memory held with no chat
# in view); shown again, it loads at once with the chat as it was. Memory
# settings that keep the palette loaded ("Preload and keep") keep it too.
PAGE_KEEP_MS = 60000


def dollars(value):
    """$1, or $0.25 for an amount with cents."""
    return f"${value:.0f}" if float(value).is_integer() else f"${value:.2f}"


_AGENT_MODELS = {
    "codex": (None, "gpt-5.4"),
    "claude": (None, "opus", "sonnet", "haiku"),
}


def ended_state(task_status, reason="", *, cut_off=False, can_continue=False):
    """How a chat that is no longer live reads: (title, hint). Only reasons
    Steed itself knows (an error, a closed conversation, Steed closing it);
    nothing is inferred about the agent, and nothing is ever replayed."""
    title = {
        "closed": "Chat closed",
        "failed": "Stopped after an error",
        "ended": "Chat ended",
    }.get(reason) or {
        "interrupted": "Chat interrupted",
        "cancelled": "Chat stopped",
        "failed": "Stopped after an error",
    }.get(task_status, "Chat ended")
    hint = "Steed closed this chat. " if reason == "closed" else ""
    hint += "The last reply was cut off. " if cut_off else ""
    hint += (
        "Continue this chat to pick up where it left off."
        if can_continue
        else "Messages are saved. Start a new chat to keep going."
    )
    return title, hint


def _after_first(text):
    """Text without its first sentence (said already, by a title)."""
    first, dot, rest = text.partition(". ")
    return rest if dot else text


def count(number, word):
    """ "1 message", "2 messages"."""
    return f"{number} {word}{'' if number == 1 else 's'}"


def continued_root(task_id, continued, limit=50):
    """The first chat of a chain of continuations."""
    earlier = {new: old for old, new in continued.items()}
    for _ in range(limit):
        if task_id not in earlier:
            break
        task_id = earlier[task_id]
    return task_id


# How Steed frames what it sends for you (browser_window.ask_agent): the
# page a question is about, a quote from it, and what goes along with the
# message (a "[Attached tab: …]" line and the page's text). A chat's title is
# the question itself, not the framing.
_FRAMING = re.compile(
    r"^(?:(?:About|From|On the page) “([^”\n]*)”(?: \([^)\n]*\))?:?"
    r"|On the page:?|About this link: \S+)$"
)
_ATTACHED = re.compile(
    r"\[(?:Attached tab|This page|Read by the skill's steps|From the automation"
    r"|Earlier conversation)(?::[^\]\n]*)?\]\n"
)
TITLE_CHARS = 60
# Marks a title doesn't start with: dashes, dots, colons, quotes' leftovers.
_LEADING_MARKS = re.compile(r"^[\s\-–—:;,.·•…=+/\\]+")


# How much of a page, in words: how far down it an agent has read.
SHARES = (
    (0.15, "a small part"),
    (0.3, "about a quarter"),
    (0.42, "about a third"),
    (0.58, "about half"),
    (0.72, "about two thirds"),
    (0.9, "about three quarters"),
)


def how_much(end, total):
    """'about half': how far into a page of total characters end is."""
    share = end / total if total else 1
    return next((words for limit, words in SHARES if share < limit), "nearly all")


# Words a reply quotes from a page this chat has (sent with a message, or
# read with Steed's page reader): "Highlight on page" lights them up there (round
# 14, both design reviews). Conservative: a quote block, or words in quotation
# marks, at least QUOTE_MIN characters, found word for word (spacing, case and
# curly quotes aside) in the page's text.
QUOTE_MIN = 24
_QUOTED = re.compile(r"[“\"]([^”\"\n]{24,600})[”\"]")  # QUOTE_MIN and up.
_QUOTE_BLOCK = re.compile(r"^[ \t]*>[ \t]?(.*)$", re.M)
_PAGE_PART = re.compile(
    r"\[(?:Attached tab|This page)(?::\s*([^\]\n]*))?\]\n(.*?)(?=\n\[(?:Attached tab|"
    r"This page|Read by the skill's steps|From the automation|Earlier "
    r"conversation)[:\]]|\Z)",
    re.S,
)


def plain_words(text):
    """Text as compared for quoting: curly quotes straight, spacing one
    space, lower case."""
    text = str(text or "").translate(
        {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0xA0: " "}
    )
    return " ".join(text.split()).lower()


def quote_fragments(reply):
    """The passages a reply quotes: its quote blocks and words in quotation
    marks, without Markdown marks, split at an ellipsis (each part is quoted
    word for word), each at least QUOTE_MIN characters."""
    found = []
    block = []
    for line in str(reply or "").splitlines() + [""]:
        quoted = _QUOTE_BLOCK.match(line)
        if quoted:
            block.append(quoted.group(1))
        elif block:
            found.append(" ".join(block))
            block = []
    found += [match.group(1) for match in _QUOTED.finditer(str(reply or ""))]
    fragments = []
    for passage in found:
        passage = re.sub(r"[*_`]+", "", passage)
        for part in re.split(r"…|\.\.\.|\[…\]", passage):
            part = part.strip(" \t\"'“”‘’,;:-—–()[]")
            if len(part) >= QUOTE_MIN and part not in fragments:
                fragments.append(part)
    return fragments


def page_quotes(reply, pages, limit=5):
    """[{text, address, title}] for each passage the reply quotes that is
    word for word in one of pages ([(address, title, text)])."""
    plain_pages = [
        (address, title, plain_words(text)) for address, title, text in pages
    ]
    found = []
    for fragment in quote_fragments(reply):
        wanted = plain_words(fragment)
        for address, title, text in plain_pages:
            if wanted and wanted in text:
                found.append({"text": fragment, "address": address, "title": title})
                break
        if len(found) >= limit:
            break
    return found


def short_title(text, limit=TITLE_CHARS):
    """At most limit characters, ending on a whole word."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,.;:–—-") + "…"


def chat_title(opener):
    """A chat's name from its first message: the question you asked, short
    (not Steed's 'About “page” (page attached)' or the page sent with it);
    the page's title, or the words quoted, when you asked nothing more."""
    text = _ATTACHED.split(str(opener or ""), 1)[0]
    asked, page, quoted = [], "", []
    for line in text.splitlines():
        line = line.strip()
        framed = _FRAMING.match(line)
        if framed:
            page = page or (framed.group(1) or "")
        elif line.startswith(">"):
            quoted.append(line.lstrip("> "))
        elif line:
            asked.append(line)
    for found in (asked[:1], [page], quoted):
        # Markdown punctuation is not part of a title, nor is a dash or
        # other mark a question starts with ("— how long do horses live",
        # typed on after Steed's "About “page”" line).
        words = " ".join(re.sub(r"[|#*`>_~]+", " ", " ".join(found)).split())
        words = _LEADING_MARKS.sub("", words)
        if words:
            return short_title(words)
    return ""


def chat_choice(task, external, opener=None):
    """One row of the chat list: what it was about, which agent, when.
    empty: one of Steed's chats nothing was said in yet."""
    objective = " ".join(task.objective.split())
    agent, _, title = objective.partition(": ")
    if not title:
        agent, title = "", objective
    if title.endswith(" conversation"):
        agent, title = agent or title.removesuffix(" conversation"), "Untitled chat"
    empty = title == "Untitled chat" and not opener
    if opener and title in ("Untitled chat", "Untitled session"):
        title = chat_title(opener) or title
    live = external and task.status in ACTIVE_STATUSES
    if empty and task.status in ACTIVE_STATUSES:
        title = "New chat"  # Starting, or waiting for its first message.
    return {
        "id": task.task_id,
        "title": title[:80],
        "agent": agent,
        "when": task.updated_at,
        "live": live,
        "status": "" if live or task.status in ACTIVE_STATUSES else task.status,
        "empty": empty,
        # Kept for anything that still shows one line.
        "label": f"{title[:80]}{' · ' + agent if agent else ''}",
    }


def reported_at_text(connection):
    """When the agent last reported, without judging what it was doing."""
    reported_at = (connection or {}).get("reported_at")
    if isinstance(reported_at, bool) or not isinstance(reported_at, (int, float)):
        return ""
    try:
        return time.strftime("%H:%M:%S", time.localtime(reported_at))
    except (OverflowError, OSError, ValueError):
        return ""


class AgentSidebar(QDockWidget):
    """Share one HTML surface between the sidebar and the agent tab."""

    setup_requested = pyqtSignal()

    def __init__(self, service, parent=None, *, providers=None):
        super().__init__("Agents", parent)
        self.service = service
        self.browser_window = parent
        self.providers = providers
        self.setObjectName("externalAgentSidebar")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.setMinimumWidth(300)
        self._task_id = None
        self._messages = {}
        self._cursor = 0
        self._drafts = {}
        self._draft_versions = {}
        # task -> the draft version Steed put a draft in for you to finish:
        # until you type in it, Enter adds a line rather than sending it.
        self._prepared = {}
        self._private = False
        self._context = 0
        self._choices = []
        self._request_dialogs = {}
        self._recovery_dialog = None
        self._new_model = None
        self._new_agent = "codex"
        self._agent_picked = False
        self._saved_agent = None  # The last remembered agent this sidebar took.
        self._tab_tokens = {}
        self._attached = {}  # task -> tabs to send with its next message
        self._sent_pages = {}  # task -> addresses of pages sent in it here
        # task -> (agent, conversation) carried over from another agent's
        # chat, sent with your first message there.
        self._carried = {}
        # {task: (text, draft version)}: sent while the chat still connected
        # (_hold_send), to go once it is.
        self._held_sends = {}
        # Chats started from Welcome's Connect: a handshake, then a first
        # question, until something is said in them.
        self._greeted = set()
        self._switches_cancelled = 0
        # The agent the open chat may switch to, while Steed asks.
        self._switching = None
        self._send_result = {"context": -1, "version": -1, "sent": False}
        self._error = ""
        self._load_failed = False
        self._dismissed_failures = {}
        # A chat rested to make room for another: its title, kept by the new
        # chat (task -> title), which says so.
        self._set_aside = {}
        self._set_aside_now = None
        self._detached = False
        self._state = {}
        # Right-click copies (a reply, or what you selected) and pastes.
        self.surface = HtmlSurface("agents", self, edit_menu=True)
        self.surface.command.connect(self._on_command)
        self.surface.reloading.connect(self._reload_context)
        # Its inner edge: a grip to drag, or to reach with Tab and the arrow
        # keys (browser/agents/chat/sidebar_grip), beside the page; none while it is a tab.
        from PyQt6.QtWidgets import QHBoxLayout, QWidget

        from browser.agents.chat.sidebar_grip import SidebarGrip

        holder = QWidget(self)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.grip = SidebarGrip(self)
        row.addWidget(self.grip)
        row.addWidget(self.surface, 1)
        self.setWidget(holder)
        self.dockLocationChanged.connect(lambda _area: self.place_grip())
        self.service.changed.connect(self.refresh)
        opened = getattr(self.service, "page_opened", None)
        if opened is not None:
            # Show the agent's pages as tabs as it works (browser/agents/chat/agent_pages).
            opened.connect(self._agent_page_opened, Qt.ConnectionType.QueuedConnection)
        if self.providers is not None:
            self.providers.changed.connect(self.refresh)
            self.providers.requested.connect(self._request_added)
        self.refresh()

    def place_grip(self):
        """The grip on the sidebar's inner edge (its left when docked on the
        right), shown only while it is docked."""
        window = self.browser_window
        if window is None or sip.isdeleted(window) or sip.isdeleted(self):
            return
        area = window.dockWidgetArea(self)
        docked = area in (
            Qt.DockWidgetArea.LeftDockWidgetArea,
            Qt.DockWidgetArea.RightDockWidgetArea,
        )
        row = self.widget().layout()
        row.removeWidget(self.grip)
        row.insertWidget(
            1 if area == Qt.DockWidgetArea.LeftDockWidgetArea else 0, self.grip
        )
        self.grip.setVisible(docked and not self.isFloating())

    def _agent_name(self, task_id):
        names = getattr(self.providers, "agent_names", None) or {}
        return names.get(task_id) or "The agent"

    def show_access(self, task_id=None):
        """What this chat's agent may do now, each grant in plain words with
        its time left, pages and memory, and Revoke (browser/agents/access/chat_access); the
        chat goes on whatever is revoked."""
        from browser.agents.access.chat_access import ChatAccessDialog

        task_id = task_id or self._task_id
        if task_id is None:
            return None
        shown = getattr(self, "_access_dialog", None)
        if shown is not None and not sip.isdeleted(shown):
            if shown.task_id == task_id:
                shown.raise_()
                shown.activateWindow()
                return shown
            shown.close()
        dialog = ChatAccessDialog(
            self.service, task_id, self._agent_name(task_id), self.browser_window
        )
        self._access_dialog = dialog
        dialog.show()
        return dialog

    def watch_page(self, session_id):
        """A chat line's Show the page: the agent's page in its own window, as
        a tab here (browser/agents/chat/agent_pages), or its tab in front."""
        from browser.agents.chat import agent_pages

        task_id = self._task_id
        if (
            task_id is None
            or self.service._sessions.get(session_id) != task_id
            or agent_pages.show_choice(self._config()) == "off"
        ):
            return
        try:
            agent_pages.show(self.browser_window, task_id, session_id)
        except (ValueError, RuntimeError, KeyError, PageInspectionError) as error:
            self._error = "Its page can't show as a tab just now: " + str(
                getattr(error, "message", "") or "it is busy, try again."
            )
            self._publish()

    def _agent_page_opened(self, task_id, session_id):
        """Its agent opened its own window: with "Show them as tabs as it
        works" it joins its group here, behind the tab you are on."""
        from browser.agents.chat import agent_pages

        if (
            self._detached
            or self._private
            or task_id != self._task_id
            or self.service._sessions.get(session_id) != task_id
            or agent_pages.show_choice(self._config()) != "tabs"
            or getattr(self.browser_window, "_closing", True)
        ):
            return
        try:
            agent_pages.show(self.browser_window, task_id, session_id, background=True)
        except (ValueError, RuntimeError, KeyError, PageInspectionError):
            pass  # It stays out of sight; the chat's line still offers it.

    @property
    def state(self):
        """Presentation data only; authority remains in the task service."""
        return self._state

    @property
    def draft(self):
        return self._drafts.get(self._task_id, "")

    def draft_of(self, task_id):
        """The unsent draft this window keeps for a chat."""
        return self._drafts.get(task_id, "")

    def set_draft_for(self, task_id, text, *, prepared=False):
        """A chat's draft in this window, whether or not it is showing.
        prepared: Steed put it there for you to finish (set_draft)."""
        if task_id == self._task_id:
            return self.set_draft(text, prepared=prepared)
        if self._private or not isinstance(text, str):
            return False
        if text:
            self._drafts[task_id] = text
        else:
            self._drafts.pop(task_id, None)
        self._draft_versions[task_id] = self._draft_versions.get(task_id, 0) + 1
        if prepared:
            self._prepared[task_id] = self._draft_versions[task_id]
        return True

    @property
    def transcript_text(self):
        return "\n\n".join(
            f"{'You' if m['role'] == 'user' else 'Agent'}"
            f"{(' · ' + m['state']) if m['state'] != 'complete' else ''}\n{m['text']}"
            for m in sorted(
                self._messages.values(), key=lambda m: m["created_sequence"]
            )
            if m["state"] != "cleared"
        )

    def set_draft(self, text, *, version=None, prepared=False):
        """The shown chat's draft: what you typed (version from the page), or
        prepared: a draft Steed put in for you to finish, which Enter does
        not send until you have typed in it (you may be adding a line)."""
        if self._private or not isinstance(text, str) or len(text) > 32768:
            return False
        current = self._draft_versions.get(self._task_id, 0)
        if version is None:
            version = current + 1
        if type(version) is not int or not current < version <= 2**53 - 1:
            return False
        self._drafts[self._task_id] = text
        self._draft_versions[self._task_id] = version
        if prepared and text.strip():
            self._prepared[self._task_id] = version
        self._publish()
        return True

    def draft_prepared(self, task_id=None):
        """Whether the chat's draft is still one Steed put in, untouched."""
        task_id = self._task_id if task_id is None else task_id
        version = self._draft_versions.get(task_id)
        return bool(self.draft_of(task_id)) and self._prepared.get(task_id) == version

    def select_task(self, task_id):
        if self._private or task_id not in (None, *(t["id"] for t in self._choices)):
            return
        if task_id == self._task_id:
            return
        if self._recovery_dialog is not None:
            self._recovery_dialog.reject()
        self._task_id = task_id
        self._context += 1
        self._messages = {}
        self._cursor = 0
        self._error = ""
        self.refresh()
        self._chat_seen()

    def _chat_seen(self):
        """The chat shown is in view: a note that it replied is old news (one
        that it needs you stays until that is answered), and a question it
        asked that waits in the sidebar (Settings → Agents → When an agent
        asks for approval) opens beside your page."""
        queue = self._approvals()
        if queue is not None and self._task_id is not None and self.isVisible():
            queue.schedule()
        if (
            self._task_id is not None
            and self.isVisible()
            and self._requests_wait()
            and self._in_chat_of(self._task_id)
        ):
            # Its own requests that waited for you, too.
            self.open_requests(self._task_id)
        window = self.browser_window
        if (
            self._task_id is None
            or window is None
            or not getattr(window, "_toasts", None)
            or not self.isVisible()
        ):
            return
        from browser.desktop.notifications import dismiss_toasts

        dismiss_toasts(window, self._task_id, stays=False)

    def showEvent(self, event):
        super().showEvent(event)
        self.place_grip()  # Docked, or a tab now.
        timer = getattr(self, "_sleep_timer", None)
        if timer is not None:
            timer.stop()
        self._chat_seen()
        self._publish()  # The page you are on now, to offer.

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._detached:
            return
        memory = getattr(self.browser_window, "_memory", None) or {}
        keep = memory.get("palette_keep_seconds", 0)
        if isinstance(keep, (int, float)) and keep < 0:
            return  # Kept loaded, as the palette is.
        timer = getattr(self, "_sleep_timer", None)
        if timer is None:
            from PyQt6.QtCore import QTimer

            timer = self._sleep_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._sleep_page)
        timer.start(PAGE_KEEP_MS)

    def _sleep_page(self):
        """Free the hidden sidebar's page (HtmlSurface.sleep): its chats keep
        running, and it comes back as it was when shown."""
        if self._detached or self.isVisible() or self.surface.isVisible():
            return
        self.surface.sleep()

    def page_changed(self):
        """The page you are on changed (you went to another tab, or this one
        moved on): what the message box offers ("Attach this page") follows
        at once, not when you next point at the panel. A burst of changes (a
        page loading, renaming itself) is one update."""
        if self._detached or self._private:
            return
        timer = getattr(self, "_page_timer", None)
        if timer is None:
            from PyQt6.QtCore import QTimer

            timer = self._page_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(50)
            timer.timeout.connect(self._page_now)
        timer.start()

    def _page_now(self):
        # Hidden, it is brought up to date as it shows (showEvent). Only a
        # change the panel shows (the page offered, the tabs @ lists) is
        # published: a page renaming itself as it loads is no reason to draw
        # the chat again.
        if self._detached or self._private or not self.isVisible():
            return
        shown = (self._mention_tabs(), self._current_page())
        if shown != (self._state.get("mention_tabs"), self._state.get("current_page")):
            self._publish()

    def _profile(self):
        """The profile of this sidebar's window (None outside one)."""
        from browser.agents.providers.agent_providers import chat_profile_of

        return chat_profile_of(self)

    def owns(self, task_id):
        """Whether this window may show a chat: one of its profile's, or an
        outside agent's (which belongs to none)."""
        try:
            owner = self.service.store.chat_profile(task_id)
        except (*_ERRORS, KeyError):
            return False
        return owner in (None, self._profile())

    def _agent_choices(self):
        choices = getattr(self.providers, "agent_choices", None)
        if choices is None:
            return [("codex", "Codex"), ("claude", "Claude Code")]
        return choices()

    def _config(self):
        return getattr(self.browser_window, "config", None)

    def _model_options(self, agent, name):
        """[(id, label)] for this agent's model choice, and Other model…"""
        from browser.agents.providers import agent_models

        config = self._config()
        if config is None:
            return [
                (m or "", m.title() if m else f"{name} default")
                for m in _AGENT_MODELS.get(agent, (None,))
            ]
        found = agent_models.options(config, agent, name)
        return [*found, (OTHER_MODEL, "Other model…")] if found else []

    def _model_hints(self, agent):
        """{model: what it is for} (fast, cheap, most capable…) where Steed
        knows it."""
        from browser.agents.providers import agent_models

        config = self._config()
        return agent_models.hints(config, agent) if config is not None else {}

    def set_model(self, model):
        """A model for new chats with this agent, remembered for next time;
        Other model… asks for any model name."""
        from browser.agents.providers import agent_models

        config = self._config()
        if config is None:
            if model in _AGENT_MODELS.get(self._new_agent, (None,)):
                self._new_model = model
            self._publish()
            return
        try:
            if model == OTHER_MODEL:
                from browser.surfaces.prompts import InputDialog

                name = dict(self._agent_choices()).get(self._new_agent, "the agent")
                typed, ok = InputDialog.getText(
                    self.browser_window,
                    "Other model",
                    f"The model {name} should use (its exact name, as {name} "
                    "knows it):",
                )
                typed = typed.strip()
                if ok and typed:
                    agent_models.add_own(config, self._new_agent, typed)
                    self._new_model = typed
            elif (model or "") in {
                m for m, _ in agent_models.options(config, self._new_agent)
            }:
                agent_models.choose(config, self._new_agent, model)
                self._new_model = model or None
        except ValueError as error:
            self._error = str(error)
        self._publish()

    def set_agent(self, agent):
        """The agent for new chats, remembered for next time (and for the
        other windows)."""
        if agent not in dict(self._agent_choices()):
            return
        config = self._config()
        if config is not None and config.get(NEW_CHAT_AGENT) != agent:
            config.set(NEW_CHAT_AGENT, agent)
            self._saved_agent = agent
        if agent != self._new_agent:
            from browser.agents.providers import agent_models

            self._agent_picked = True
            self._new_agent = agent
            self._new_model = (
                agent_models.chosen(config, agent) if config is not None else None
            )
            self._publish()

    def chat_agent(self, task_id=None):
        """The agent (its key) of a live chat Steed runs, or None."""
        task_id = self._task_id if task_id is None else task_id
        chats = getattr(self.providers, "chats", None) or {}
        return (chats.get(task_id) or {}).get("agent_key")

    def _chat_models(self, task_id, active):
        """The open chat's model, by the message box, and the others its
        agent offers; none for a chat whose model can't change here. While
        the chat starts they show but can't be changed yet, so the message
        box doesn't move under your pointer once it is ready."""
        agent = self.chat_agent(task_id)
        model = getattr(self.providers, "chat_model", lambda _: None)(task_id)
        if agent is None or model is None:
            return {
                "chat_model": "",
                "chat_models": [],
                "chat_model_names": {},
                "chat_model_hints": {},
                "chat_model_ready": False,
            }
        return self._model_choice(agent, model, bool(active))

    def _switching_state(self):
        """While Steed asks whether to switch the open chat to another agent,
        the message box shows that agent and the model its new chat starts
        with, not yet to change (round 9: "Codex" beside "Sonnet")."""
        agent = self._switching
        if agent is None:
            return {}
        from browser.agents.providers import agent_models

        config = self._config()
        model = agent_models.chosen(config, agent) if config is not None else None
        return {"chat_agent": agent, **self._model_choice(agent, model or "", False)}

    def _model_choice(self, agent, model, ready):
        """The model chip by the message box: this agent's models, with
        model chosen."""
        name = dict(self._agent_choices()).get(agent, agent)
        found = [
            [key, label]
            for key, label in self._model_options(agent, name)
            if key != OTHER_MODEL
        ]
        if model and model not in {key for key, _ in found}:
            from browser.agents.providers import agent_models

            config = self._config()
            if config is not None and model == agent_models.default_model(
                config, agent
            ):
                # Back to the agent's default (Codex and ACP agents take it
                # by name): the default's own entry, listed once.
                model = ""
            else:
                found.append([model, model])
        return {
            "chat_model": model,
            "chat_models": found if len(found) > 1 else [],
            # Beside the agent's own name, its default reads "Default" (it
            # was "Claude Code's default", cut to "Claude Code'…"); one that
            # names its model ("GPT-6.1 Terra (default)") keeps it.
            "chat_model_names": {
                key: "Default"
                for key, label in found
                if not key and not label.endswith("(default)")
            },
            "chat_model_hints": self._model_hints(agent),
            "chat_model_ready": ready,
        }

    def set_chat_model(self, model):
        """Another model for the open chat's next replies; new chats keep
        the model chosen for them."""
        try:
            self.providers.set_chat_model(self._task_id, model or None)
            self._error = ""
        except (*_ERRORS, AttributeError) as error:
            self._error = str(error) or "The model couldn't be changed."
        self.refresh()

    def switch_agent(self, agent):
        """Another agent for the open chat: a new chat with it (also the
        agent for new chats), taking your unsent draft along, and the
        keyboard goes to its message box. Once something
        was said in the chat, Steed asks first: carry the conversation over
        to the new agent (it goes with your first message there), start
        fresh, or cancel. The chat you were in keeps going in the chat list,
        or closes if nothing was sent in it (or to make room for the new one,
        which the question says)."""
        previous = self._task_id
        if agent not in dict(self._agent_choices()) or self.chat_agent(previous) in (
            None,
            agent,
        ):
            return
        unused = getattr(self.providers, "unused", lambda _task: False)(previous)
        choice = "fresh"
        if not unused:
            self._switching = agent
            self._publish()
            try:
                choice = self._ask_switch(previous, agent)
            finally:
                self._switching = None
        if choice is None:
            # Cancelled: the list by the message box shows this chat's agent.
            self._switches_cancelled += 1
            self._publish()
            return
        # Your last question, if nothing answered it yet (round 11: Codex never
        # answered, and after switching it had to be typed again): it goes in
        # the new chat's message box, with the pages it had, to send again,
        # and the carried conversation leaves it out.
        unanswered = self._unanswered(previous) if choice == "carry" else None
        earlier = (
            self._earlier_conversation(
                previous, leave_out=unanswered["message_id"] if unanswered else None
            )
            if choice == "carry"
            else None
        )
        draft = self.draft
        self.set_agent(agent)
        # With as many chats going as Steed runs, the new one takes the place
        # of the one you are leaving (when it is waiting for you).
        task_id = self.start_chat(leaving=previous)
        if task_id is None or task_id == previous:
            return
        self.providers.close_unused(previous, self)
        if earlier:
            self._carried[task_id] = earlier
        if draft.strip():
            self._drafts.pop(previous, None)
            self.set_draft(draft)
        elif unanswered:
            self.set_draft(unanswered["text"])
            pages = [
                tab
                for tab in getattr(self.browser_window, "tabs", None) or []
                if self._page_address(tab) in unanswered["pages"]
                or tab.url().toString() in unanswered["pages"]
            ]
            if pages:
                self._attached[task_id] = pages[:5]
        self._publish()
        # Typing goes on in the new chat's message box, not in the agent list
        # the switch was made from (round 10: typed while Codex connected,
        # the words went to the list and were lost).
        self.focus_composer()

    def _ask_switch(self, previous, agent):
        """Ask before another agent takes over the open chat: "carry" (the
        default: Enter), "fresh", or None (Cancel, Escape)."""
        from browser.surfaces.prompts import MessageBox

        new = dict(self._agent_choices()).get(agent, agent)
        old = self.state.get("agent_name") or "the agent"
        full = getattr(self.providers, "full", None)
        full = full is not None and full(self)
        waiting = previous in getattr(self.providers, "idle", lambda _s: [])(self)
        unanswered = self._unanswered(previous)
        box = MessageBox(self.browser_window or self)
        box.setWindowTitle(f"Switch to {new}?")
        box.setText(
            f"{new} starts a new chat. "
            + (
                f"Continuing puts your question {old} hasn't answered in its "
                "message box, to send again. "
                if unanswered
                else ""
            )
            + f"Your chat with {old} "
            + (
                "closes to make room (it stays in Chats)."
                if full and waiting
                else "stops and closes to make room (it stays in Chats)."
                if full
                else "keeps going in Chats."
            )
        )
        carry = box.addButton(
            f"Continue this conversation with {new}", MessageBox.ButtonRole.AcceptRole
        )
        fresh = box.addButton("Start fresh", MessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Cancel", MessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(cancel)
        carry.setProperty("primary", True)
        box.setDefaultButton(carry)
        box.exec()
        return {carry: "carry", fresh: "fresh"}.get(box.clickedButton())

    def _unanswered(self, task_id):
        """The open chat's last question when nothing answered it yet (its
        agent went quiet, or you switch before it replies): {"text": what
        you asked, "pages": addresses of the pages sent with it,
        "message_id"}; else None."""
        if task_id != self._task_id:
            return None
        said = sorted(
            (
                m
                for m in self._messages.values()
                if m["state"] != "cleared" and m["text"].strip()
            ),
            key=lambda m: m["created_sequence"],
        )
        if not said or said[-1]["role"] != "user":
            return None
        last = said[-1]
        asked = _ATTACHED.split(last["text"], 1)[0].strip()
        if not asked:
            return None
        pages = re.findall(
            r"^\[(?:Attached tab|This page): .* — (\S+)\]$", last["text"], re.MULTILINE
        )
        return {"text": asked, "pages": pages, "message_id": last["message_id"]}

    def _earlier_conversation(self, task_id, budget=EARLIER_BYTES, leave_out=None):
        """The open chat's conversation, to carry over to another agent:
        (its agent's name, what was said as plain lines, the latest within
        budget bytes). Pages sent in it are named, not repeated. leave_out:
        a message that goes on its own (an unanswered question)."""
        from browser.agents.tasks.task_messages import PAGE_MARK

        name = self.state.get("agent_name") or "Agent"
        lines = []
        for m in sorted(self._messages.values(), key=lambda m: m["created_sequence"]):
            if (
                m["state"] == "cleared"
                or not m["text"].strip()
                or m["message_id"] == leave_out
            ):
                continue
            if m["role"] == "user":
                marks = len(PAGE_MARK.findall(m["text"]))
                first = PAGE_MARK.search(m["text"])
                typed = (m["text"][: first.start()] if first else m["text"]).strip()
                pages = f" ({count(marks, 'page')} sent with it)" if marks else ""
                lines.append(f"You: {typed}{pages}")
            else:
                lines.append(f"{name}: {m['text'].strip()}")
        text = "\n\n".join(lines)
        if not text:
            return None
        raw = text.encode()
        if len(raw) > budget:
            cut = raw[len(raw) - budget + 40 :].decode("utf-8", "ignore")
            text = "(the start is left out) … " + cut
        return name, text

    def _with_earlier(self, task_id, text):
        """Your message in a chat that carries on another agent's
        conversation: the conversation goes along with it, after your words
        (shown as a chip), within one message."""
        carried = self._carried.get(task_id)
        if not carried:
            return text
        name, earlier = carried
        head = f"\n\n[Earlier conversation: with {name}]\n"
        head += "(What was said before, for context: carry on from it.)\n"
        room = MESSAGE_BYTES - len(text.encode()) - len(head.encode())
        if room < 400:
            return text  # No room this time: it goes with the next message.
        raw = earlier.encode()
        if len(raw) > room:
            earlier = "… " + raw[len(raw) - room + 8 :].decode("utf-8", "ignore")
        return text + head + earlier

    def drop_carried(self):
        """× on the chip: the earlier conversation stays behind."""
        if self._carried.pop(self._task_id, None) is not None:
            self._publish()

    def _list_codex_models(self, choices):
        """Ask Codex for its models (once a day, in the background)."""
        from browser.agents.providers import agent_models

        config = self._config()
        if (
            config is None
            or not agent_models.listing_allowed()
            or "codex" not in dict(choices)
            or getattr(self, "_codex_asked", False)
        ):
            return
        self._codex_asked = True
        age = agent_models.list_age(config, "codex")
        if age is not None and age < agent_models.LIST_AGE:
            return
        agent_models.list_codex_models(config, self._publish)

    def _reload_context(self):
        if self._recovery_dialog is not None:
            self._recovery_dialog.reject()
        self._context += 1
        self.refresh()

    def _on_command(self, command):
        """Accept exact UI commands, pinned to the displayed conversation."""
        action = command.get("action")
        fields = {
            "draft": {"value", "version"},
            "send": {"value", "version", "attach"},
            "select": {"value"},
            "model": {"value"},
            "agent": {"value"},
            "switch_agent": {"value"},
            "chat_model": {"value"},
            "skill": {"value"},
            "cost_ask": {"value"},
            "copy": {"value", "html"},
            "page_offer": {"value"},
            "drop_attached": {"value"},
            "open_link": {"value"},
            "send_all": {"value", "title"},
            "save_note": {"value"},
            "highlight": {"value", "address"},
            # A margin note dropped on the sidebar (its pass).
            "keep_note": {"value"},
            # A line about a page read out of sight: show it as a tab.
            "watch_page": {"value"},
        }
        operations = {
            "new_chat": self.start_chat,
            "continue_session": self.continue_session,
            "continue_chat": self.continue_chat,
            "acp_agents": self.manage_acp_agents,
            "models": self.manage_models,
            "add_assistant": self.add_assistant,
            "pause_agents": lambda: self.set_agents_paused(True),
            "bridge": lambda: self.browser_window._open_bridge(),
            "resume_agents": lambda: self.set_agents_paused(False),
            "setup": self.setup_requested.emit,
            "requests": self.show_requests,
            "permissions": lambda: self.open_details("Permissions"),
            # Review N approvals, above the chat.
            "review": self.review_approvals,
            # A line about pages read out of sight: which ones, step by step.
            "steps": lambda: self.open_details("Steps"),
            "files": lambda: self.open_details("Files"),
            "receipts": lambda: self.open_details("Receipts"),
            "delegate": self.delegate_tabs,
            # Its ⋯ → What it may do…: each grant, with Revoke.
            "access": self.show_access,
            "cancel": self.cancel_task,
            "clear": self.clear_messages,
            "dismiss_failure": self.dismiss_failure,
            "switch_to": self.use_other_agent,
            "dismiss_note": self.dismiss_note,
            "keep_going": self.keep_going,
            # A reply that went quiet: ask again, or stop it (the chat stays).
            "retry_reply": lambda: self._reply_action("retry"),
            "stop_reply": lambda: self._reply_action("stop_reply"),
            # Ask me before it passes an amount…: the one place for both
            # spending amounts, Settings → Agents → Spending.
            "spending": lambda: self.browser_window._open_settings(
                "agents", intent="spending"
            ),
            # The ⋯'s Settings…: Settings → Agents, at New chats (round 14:
            # "Settings and tools" moved there out of the sidebar).
            "settings": lambda: self.browser_window._open_settings(
                "agents", intent="find:new_chat_agent"
            ),
            "recover": self.recover_conversation,
            "library": self.open_library,
            "open_tab": lambda: self.change_display("_open_agent_tab"),
            "show_sidebar": lambda: self.change_display("_toggle_agent_sidebar"),
            "hide_sidebar": self._hide_sidebar,
            # You came to type: the page you are on now, if it changed.
            "page_check": self._publish,
            "drop_carry": self.drop_carried,
            # Under the latest reply: ask it again.
            "retry_last": self.retry_last,
            "drop_quote": self.drop_quote,
        }
        if (
            action == "hide_sidebar"
            and set(command) == {"action", "context"}
            and command.get("context") == self._context
        ):
            # Its × closes it whatever it shows: in incognito and the private
            # profile too, where every other command is off (the walk after
            # round 20: there it did nothing but take the focus).
            self._hide_sidebar()
            return
        if (
            self._detached
            or self._private
            or self.service._closed
            or self.service.failure
            or type(command.get("context")) is not int
            or command["context"] != self._context
            or not isinstance(action, str)
            or action not in fields.keys() | operations.keys()
            or not (
                set(command) == {"action", "context"} | fields.get(action, set())
                or (
                    action == "send"
                    and set(command) == {"action", "context", "value", "version"}
                )
            )
        ):
            return
        if action in ("draft", "send"):
            kept = self.set_draft(command["value"], version=command["version"])
            if action == "send" and not kept:
                # Not sent: the page puts the message back in the box.
                version = command["version"]
                self._send_result = {
                    "context": self._context,
                    "version": version if type(version) is int else -1,
                    "sent": False,
                }
                self._publish()
            elif action == "send":
                attach = command.get("attach") or []
                if (
                    isinstance(attach, list)
                    and attach
                    and all(isinstance(t, str) for t in attach)
                ):
                    self.send_with_tabs(attach[:5])
                else:
                    self.send_message()
        elif action == "select" and isinstance(command["value"], str):
            self.select_task(command["value"] or None)
        elif action == "model" and isinstance(command["value"], str):
            self.set_model(command["value"] or None)
        elif action == "agent" and isinstance(command["value"], str):
            self.set_agent(command["value"])
        elif action == "switch_agent" and isinstance(command["value"], str):
            self.switch_agent(command["value"])
        elif action == "chat_model" and isinstance(command["value"], str):
            self.set_chat_model(command["value"])
        elif action == "cost_ask" and isinstance(command["value"], str):
            self.set_cost_ask(command["value"])
        elif action == "page_offer" and isinstance(command["value"], str):
            self.set_page_offer(command["value"])
        elif action == "drop_attached" and isinstance(command["value"], str):
            self.drop_attached(command["value"])
        elif action == "open_link" and isinstance(command["value"], str):
            self.open_link(command["value"])
        elif action == "save_note" and isinstance(command["value"], str):
            self.save_note(command["value"])
        elif action == "watch_page" and isinstance(command["value"], str):
            self.watch_page(command["value"])
        elif action == "highlight" and isinstance(command["value"], str):
            self.highlight_on_page(command["value"], command["address"])
        elif action == "keep_note" and isinstance(command["value"], str):
            self.keep_dropped_note(command["value"])
        elif (
            action == "send_all"
            and isinstance(command["value"], str)
            and isinstance(command["title"], str)
        ):
            self.send_all(command["value"], command["title"])
        elif (
            action == "copy"
            and isinstance(command["value"], str)
            and isinstance(command["html"], str)
        ):
            self.copy_message(command["value"], command["html"])
        elif action == "skill" and isinstance(command["value"], str):
            run = getattr(self.browser_window, "run_skill", None)
            if run is not None:
                run(command["value"])
        elif action in operations:
            operations[action]()

    def _base_state(self):
        available = (
            not self._private and not self.service._closed and not self.service.failure
        )
        return {
            "available": available,
            "private": self._private,
            "usable": False,
            "active": False,
            "has_provider": self.providers is not None,
            "yolo": self.service.auto_approve_requests,
            # How much agents ask first, by name ("Read public sites").
            "mode": self._mode_label(),
            "paused": getattr(self.service, "agents_paused", False),
            "bridge": self._bridge_state(),
            "tasks": self._choices if available else [],
            "task_id": self._task_id,
            "messages": [],
            "pending": 0,
            "requests": 0,
            "can_cancel": False,
            "can_delegate": False,
            "can_draft": False,
            "connection": {"state": "unavailable", "label": "", "tone": "neutral"},
            "delivery": "",
            "failure": None,
            "can_library": available
            and hasattr(self.browser_window, "_open_file_library"),
            "status": (
                "Agent conversations are disabled in incognito."
                if self._private
                else "Choose a conversation, or start a new chat."
            ),
            "summary": "",
            "activity": {"title": "", "hint": "", "model": "", "busy": False},
            # What the chat's agent reported using so far ("" if nothing).
            "usage": "",
            "usage_parts": {},
            # Whose account that comes out of, said plainly.
            "billed": "",
            # Past the amount you chose to be asked at: the chat waits for you.
            "cost_held": None,
            # A reply with no sign of life for a while: {"title", "text"}.
            "quiet": None,
            "ended": False,
            "can_continue": False,
            "agent_name": "",
            "chat_agent": "",
            # The open chat's model and the ones it can switch to.
            "chat_model": "",
            "chat_models": [],
            "chat_model_hints": {},
            "chat_model_ready": False,
            "others_live": 0,
            "set_aside": "",
            # What else agents do for you, and where (a new chat lists it):
            # the Agents menu's places, in its tooltips' words, and New Tab's
            # errands.
            "also": [[name, words] for _, name, words in AGENT_PLACES]
            + [list(ERRANDS)],
            "switch_to": None,
            "signin": False,
            "note": "",
            "earlier": [],
            # A reply is under way: Send becomes Stop (it stops the reply,
            # the chat stays).
            "replying": False,
        }

    def _publish(self):
        if self._detached:
            return
        choices = self._agent_choices()
        where = {
            key: place
            for key, _, place in getattr(self.providers, "assistants", list)()
        }
        config = self._config()
        saved = config.get(NEW_CHAT_AGENT) if config is not None else None
        if saved in dict(choices) and saved != self._saved_agent:
            # The agent you chose for new chats, here or in another window.
            from browser.agents.providers import agent_models

            self._saved_agent = saved
            self._agent_picked = True
            if saved != self._new_agent:
                self._new_agent = saved
                self._new_model = agent_models.chosen(config, saved)
        if choices and (not self._agent_picked or self._new_agent not in dict(choices)):
            # Until you pick one, new chats use the first: a model you added,
            # else Codex.
            if self._new_agent != choices[0][0]:
                from browser.agents.providers import agent_models

                config = self._config()
                self._new_agent = choices[0][0]
                self._new_model = (
                    agent_models.chosen(config, self._new_agent)
                    if config is not None
                    else None
                )
        if choices:
            # Your remembered model for the agent new chats start with (chosen
            # here, under Start, or in Settings → Agents → New chats).
            from browser.agents.providers import agent_models

            config = self._config()
            if config is not None:
                self._new_model = agent_models.chosen(config, self._new_agent)
            self._model_loaded = True
        self._list_codex_models(choices)
        self._state.update(
            context=self._context,
            draft=self.draft,
            draft_version=self._draft_versions.get(self._task_id, 0),
            draft_prepared=self.draft_prepared(),
            new_model=self._new_model,
            new_agent=self._new_agent,
            # None to choose in private browsing, where chats are off.
            agents=[]
            if self._private
            else [
                {
                    "id": key,
                    "name": name,
                    "models": [
                        [model, label]
                        for model, label in self._model_options(key, name)
                    ],
                    # A few words on what each model is for, where known.
                    "hints": self._model_hints(key),
                    "where": where.get(key, "Coding agents"),
                }
                for key, name in choices
            ],
            send_result=dict(self._send_result),
            # Started from Welcome: the agent meeting Steed, by name.
            handshake=self._handshake(),
            # A message waiting for this chat to connect, shown as sending.
            held=(self._held_sends.get(self._task_id) or (None,))[0],
            cost_ask=chat_cost_ask(self._config()),
            cost_asks=[
                [f"{amount:g}", dollars(amount) if amount else "Don't ask"]
                for amount in sorted({*COST_ASKS, chat_cost_ask(self._config())})
            ]
            + [[OTHER_AMOUNT, "Other amount…"]],
            mention_tabs=[] if self._private else self._mention_tabs(),
            # After mention_tabs, whose tokens it uses.
            current_page=None if self._private else self._current_page(),
            attached_pages=[
                token
                for token, tab in self._tab_tokens.items()
                if tab in self._attached.get(self._task_id, ())
            ],
            page_offer=self.page_offer(),
            # Another agent's conversation this chat carries on: it goes with
            # your next message (its agent's name, or None).
            carried=(self._carried.get(self._task_id) or (None,))[0],
            # What agents have used so far, today and this month (under the
            # chat list; per assistant when pointed at).
            spent=self._spent(),
            # Words you selected (Ask Agent About Selection), shown as a chip
            # above the empty message box; they go with your question.
            quote=self._quote_state(),
            # Switching agent cancelled: the list shows this chat's agent.
            switches_cancelled=self._switches_cancelled,
            skills=[] if self._private else self._skill_names(),
            docked=getattr(self.browser_window, "agent_tab", None) is None,
            # The Agent Sidebar command's shortcut now, for the close button.
            close_key=getattr(self.browser_window, "shortcut_keys", {}).get(
                "agents", ""
            ),
            error=self._error,
            dark=bool(
                getattr(
                    getattr(self.browser_window, "config", None), "dark_mode", False
                )
            ),
        )
        self.surface.publish({**self._state, **self._switching_state()})

    def _apply_style(self):
        self._publish()

    def set_private(self, private):
        if self._private == private:
            return
        self.surface.conceal()
        if self._recovery_dialog is not None:
            self._recovery_dialog.reject()
        self._private = private
        self._context += 1
        if private:
            self._drafts.clear()
            self._draft_versions.clear()
            self._carried.clear()
            self._dismissed_failures.clear()
            self._task_id = None
            self._messages = {}
            self._cursor = 0
            self._error = ""
        self.refresh()

    def refresh(self):
        if self._detached:
            return
        available = (
            not self._private and not self.service._closed and not self.service.failure
        )
        for key, dialog in list(self._request_dialogs.items()):
            pending = (
                self.providers.chats.get(key[0], {}).get("requests", {})
                if self.providers
                else {}
            )
            if key[1] not in pending:
                dialog.answered = True
                dialog.reject()
            elif not available:
                dialog.reject()
        try:
            records = self.service.store.list_tasks() if available else []
            records = [
                t
                for t in records
                if t.task_id in self.service.external_tasks
                or t.task_id == self._task_id
            ] + [
                t
                for t in records[-100:]
                if t.task_id not in self.service.external_tasks
                and t.task_id != self._task_id
            ]
            # A window shows only its own profile's chats (and outside agents'
            # tasks, which belong to none): a chat started in Work is not
            # Global's to see or carry on.
            owners = self.service.store.chat_profiles() if records else {}
            mine = self._profile()
            records = [t for t in records if owners.get(t.task_id) in (None, mine)]
            # A chat kept ready (Settings → Agents → New chats) is listed once
            # a window takes it as its new chat.
            spares = getattr(self.providers, "spares", None) or ()
            records = [
                t
                for t in records
                if t.task_id not in spares or t.task_id == self._task_id
            ]
            # A chat that was continued is shown as the newer one.
            continued = self.service.store.continuations() if records else {}
            records.sort(key=lambda t: t.updated_at, reverse=True)
            openers = self.service.messages.openers() if records else {}
            self._choices = [
                chat_choice(
                    task,
                    task.task_id in self.service.external_tasks,
                    openers.get(continued_root(task.task_id, continued))
                    or openers.get(task.task_id),
                )
                for task in records
                if task.task_id not in continued or task.task_id == self._task_id
            ]
            # A chat nothing was said in is not one to come back to: once it
            # has closed it leaves the list (unless it is the one shown). One
            # that could not start stays, to say why (not signed in…).
            signin = getattr(self.providers, "signin_needed", lambda _task: None)
            self._choices = [
                choice
                for choice in self._choices
                if not choice["empty"]
                or choice["status"] in ("", "failed")
                or choice["id"] == self._task_id
                or signin(choice["id"])
            ]
            # A green dot: the chat is open (connected, costing nothing until
            # you send a message) or working (its agent is replying now).
            chats = getattr(self.providers, "chats", None) or {}
            rested = getattr(self.providers, "rested", None) or {}
            for choice in self._choices:
                chat = chats.get(choice["id"]) or {}
                choice["working"] = bool(
                    choice["live"] and (chat.get("current") or chat.get("queue"))
                )
                # Paused to free memory or make room: it carries on with your
                # next message, so it isn't "closed" (round 13, ai: earlier
                # chats "quietly became closed").
                if choice["status"] == "interrupted" and choice["id"] in rested:
                    choice["status"] = "paused"
            if self._task_id not in (t["id"] for t in self._choices):
                if self._task_id is not None:
                    self._context += 1
                self._task_id = None
                self._messages = {}
                self._cursor = 0
            self._refresh_conversation()
            if self._load_failed:
                self._error = ""
                self._load_failed = False
        except _ERRORS:
            self._messages = {}
            self._cursor = 0
            self._load_failed = True
            self._state = self._base_state()
            self._state["status"] = "Conversation is unavailable."
            self._error = (
                "Conversation could not be loaded. Your browsing is still available."
            )
        if self._held_sends:
            self._send_held()
        full = getattr(self.providers, "full", None)
        if (
            self._error in (LIMIT_MESSAGE, BUSY_MESSAGE)
            and full is not None
            and not full()
        ):
            self._error = ""  # A chat stopped: there is room again.
        self._publish()

    def _refresh_conversation(self):
        state = self._base_state()
        task_id = self._task_id
        if task_id is None or not state["available"]:
            self._state = state
            return
        task = self.service.store.get(task_id)
        active = (
            task.status in ACTIVE_STATUSES
            and task_id in self.service.external_tasks
            and (self.providers is None or self.providers.can_send(task_id))
        )
        while True:
            page = self.service.messages.read(task_id, self._cursor)
            for message in page["messages"]:
                self._messages[message["message_id"]] = message
            self._cursor = page["cursor"]
            if not page["has_more"]:
                break
        # Each of its grants, in plain words (browser/agents/access/chat_access): "Codex may
        # read wikipedia.org in its own window · 10 min left".
        from browser.agents.access.chat_access import access_entries

        try:
            access = access_entries(self.service, task_id, self._agent_name(task_id))
        except (*_ERRORS, KeyError):
            access = []
        # Paused agents neither reply nor act; messages wait until you resume.
        paused = active and getattr(self.service, "agents_paused", False)
        reach = "Paused" if paused else "Connected"
        status = f"{reach if active else 'Read-only history · ' + task.status}\n" + (
            "\n".join(
                entry["words"] + (" · " + entry["details"] if entry["details"] else "")
                for entry in access
            )
            or "No access asked for yet"
        )
        if self.providers is not None and self.providers.status(task_id):
            line = self.providers.status(task_id)
            if paused and line.endswith(" ready"):
                line = line.removesuffix(" ready") + " paused"
            status = line + "\n" + status
        read = self.service.messages.read_sequence(task_id)
        waiting = sum(
            m["role"] == "user" and m["state"] != "cleared" and m["sequence"] > read
            for m in self._messages.values()
        )
        connection = (
            self.providers.connection(task_id)
            if self.providers is not None and hasattr(self.providers, "connection")
            else None
        )
        stopped = bool(connection and not connection["live"] and connection["reason"])
        if waiting:
            # Once the chat has stopped, nothing will read them: say so.
            status += (
                f"\n{count(waiting, 'unread message')}; this chat has stopped"
                if stopped
                else f"\n{count(waiting, 'message')} waiting for the agent to read"
            )
        elif any(
            m["role"] == "user" and m["state"] != "cleared"
            for m in self._messages.values()
        ):
            status += "\nAgent fetched your sent messages"
        counts = self.service.messages.summary(task_id)
        counts["pending"] = self._waiting(task_id, counts["pending"])
        used = chat_total(
            self.service.store,
            [task_id, *self._continued(task_id)],
            getattr(self.providers, "so_far", lambda _: None)(task_id),
        )
        ended = {}
        if task.status not in ACTIVE_STATUSES:
            closing = self.service.store.recent_events(
                task_id, limit=1, kinds=(f"task.{task.status}",)
            )
            ended = {
                "reason": closing[-1].payload.get("reason", "") if closing else "",
                "cut_off": any(
                    m["state"] == "interrupted" for m in self._messages.values()
                ),
                "can_continue": bool(
                    self.providers is not None
                    and hasattr(self.providers, "continuable")
                    and self.providers.continuable(task_id)
                ),
            }
        requests = (
            len(self.providers.chats.get(task_id, {}).get("requests", {}))
            if self.providers
            else 0
        )
        link = connection_state(
            task.status,
            task_id in self.service.external_tasks,
            self.providers.activity(task_id)
            if self.providers and hasattr(self.providers, "activity")
            else None,
            self.service.resumable.get(task_id),
        )
        if paused and link["state"] == "connected":
            link = {"state": "paused", "label": "Paused", "tone": "warning"}
        elif link["state"] == "connected" and self._signin_doubt(task_id):
            link = {**link, "label": "Check sign-in", "tone": "warning"}
        # An agent that was not signed in: offer another set up here.
        failed_agent = self._signin_needed(task_id)
        switch_to = None
        if failed_agent:
            signed_out = getattr(self.providers, "signed_out", {})
            switch_to = next(
                (
                    {"id": key, "name": name}
                    for key, name in self._agent_choices()
                    if key != failed_agent
                    and key not in signed_out
                    and not key.startswith("web:")
                ),
                None,
            )
        # The agent's notes on its way to an answer (written between its tool
        # calls) are a quiet line each, not replies.
        progress = self.service.messages.progress(task_id)
        state.update(
            usable=True,
            active=active,
            can_draft=True,
            connection=link,
            delivery=(
                f"{count(waiting, 'message')} waiting to be read"
                if waiting and active
                else f"{count(waiting, 'message')} not read before the agent went away"
                if waiting
                else ""
            ),
            failure=latest_failure(
                self.service.store, task_id, self._dismissed_failures.get(task_id, 0)
            ),
            messages=self._with_reads(
                task_id,
                [
                    {
                        "id": m["message_id"],
                        "role": "progress"
                        if m["message_id"] in progress
                        else m["role"],
                        # Steed's tool names in an agent's words: plain words.
                        "text": plain_tool_names(m["text"])
                        if m["role"] == "agent"
                        else m["text"],
                        "state": m["state"],
                        "delivery": delivery_label(
                            m,
                            read,
                            active=active,
                            provider=self.providers,
                            task_id=task_id,
                        ),
                        "sequence": m["created_sequence"],
                    }
                    for m in sorted(
                        self._messages.values(), key=lambda m: m["created_sequence"]
                    )
                    if m["state"] != "cleared"
                ],
            ),
            pending=counts["pending"],
            requests=requests,
            can_cancel=task.status in ACTIVE_STATUSES,
            can_delegate=active and hasattr(self.browser_window, "delegate_tabs"),
            status=status,
            summary=", ".join(
                (
                    count(counts["pending"], "pending approval"),
                    count(counts["files"], "file"),
                    count(counts["artifacts"], "draft"),
                    count(counts["receipts"], "app receipt"),
                )
            ),
            activity=self._activity(active, counts["pending"], task.status, ended),
            ended=task.status not in ACTIVE_STATUSES,
            agent_name=(
                self.providers.agent_name(task_id)
                if self.providers is not None and hasattr(self.providers, "agent_name")
                else None
            )
            or chat_choice(task, False)["agent"]
            or "Agent",
            can_continue=ended.get("can_continue", False),
            # Its agent stopped while unused: the message box stays, and your
            # next message starts it again.
            rested=ended.get("reason") == "rested",
            # Shown by the message box: this chat's agent, to switch to another.
            chat_agent=self.chat_agent(task_id) or "",
            **self._chat_models(task_id, active),
            switch_to=switch_to,
            signin=bool(failed_agent),
            note=getattr(self.providers, "note", lambda _: "")(task_id),
            others_live=sum(
                other != task_id for other in getattr(self.providers, "chats", {})
            ),
            # The chat that rested to make room for this one, by title.
            set_aside=short_title(self._set_aside.get(task_id, ""), 40),
            earlier=self._earlier_messages(task_id),
            usage=usage_line(used),
            # The same, apart: worded as tokens and the price list's cost.
            usage_parts=usage_parts(used),
            # The ring by the message box: how far this chat is toward the size
            # where Steed suggests a new chat (yours, else 250k tokens).
            usage_tokens=used.tokens if used.turns else 0,
            usage_scale=long_chat_note(self._config()) or LONG_CHAT_TOKENS,
            # What it comes out of, where the agent said (a Claude or ChatGPT
            # plan, with its name when it said it, or an API key); "" when it
            # didn't say, and the line says "plan not reported".
            billed=billed_words(used.billing, used.plan),
            cost_held=self._cost_held(task_id),
            replying=active and self._reply_under_way(task_id),
        )
        self._with_page_quotes(task_id, state["messages"])
        quiet = self._quiet(task_id, counts["pending"], state["agent_name"])
        if quiet is not None:
            state["activity"] = {**state["activity"], "title": quiet["title"]}
        state["quiet"] = quiet
        self._state = state

    def _page_texts(self, task_id):
        """[(address, title, text)] of the pages this chat has: sent with
        your messages, and read with Steed's page reader."""
        pages = []
        for message in self._messages.values():
            if message["role"] != "user" or message["state"] == "cleared":
                continue
            for part in _PAGE_PART.finditer(message["text"]):
                about = part.group(1) or ""
                title, dash, address = about.rpartition(" — ")
                if not dash:
                    title, address = about, ""
                pages.append((address.strip(), title.strip(), part.group(2)))
        reading = getattr(self.service, "tab_reading", None)
        for (task, address), text in list(getattr(reading, "texts", {}).items()):
            if task == task_id and isinstance(text, str):
                pages.append((address, "", text))
        return pages

    def _with_page_quotes(self, task_id, messages):
        """Each finished reply's passages quoted word for word from a page
        this chat has (page_quotes), for Highlight on page."""
        replies = [
            m for m in messages if m["role"] == "agent" and m["state"] == "complete"
        ]
        if not replies:
            return
        pages = self._page_texts(task_id)
        if not pages:
            return
        cache = self.__dict__.setdefault("_quote_cache", {})
        known = (len(pages), sum(len(text) for _, _, text in pages))
        for message in replies:
            key = (task_id, message["id"], len(message["text"]), known)
            if key not in cache:
                if len(cache) > 500:
                    cache.clear()
                cache[key] = page_quotes(message["text"], pages)
            if cache[key]:
                message["page_quotes"] = cache[key]

    # Highlight on page: the passage lit up where it is, in the agent's colour (a
    # soft glow that fades), and scrolled into view. Steed's own script world:
    # the page can neither see nor change it. It finds the words with spacing,
    # case and curly quotes aside, as page_quotes matched them.
    HIGHLIGHT_SCRIPT = r"""(quote => {
  const plain = c => c === '‘' || c === '’' ? "'" : c === '“' || c === '”' ? '"' : c.toLowerCase();
  const wanted = [...quote.replace(/\s+/g, ' ').trim()].map(plain).join('');
  if (!wanted || !document.body) return false;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {acceptNode: node =>
    node.parentElement && !/^(SCRIPT|STYLE|NOSCRIPT|TEXTAREA|TEMPLATE)$/.test(node.parentElement.tagName)
      ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
  let text = '', at = [], space = true;
  for (let node; (node = walker.nextNode());) {
    const value = node.nodeValue;
    for (let i = 0; i < value.length; i++) {
      if (/\s/.test(value[i])) { if (space) continue; space = true; text += ' '; at.push([node, i]); continue; }
      space = false;
      const c = plain(value[i]);
      if (c.length !== 1) continue;
      text += c; at.push([node, i]);
    }
  }
  const found = text.indexOf(wanted);
  if (found < 0) return false;
  const range = document.createRange();
  range.setStart(at[found][0], at[found][1]);
  const last = at[found + wanted.length - 1];
  range.setEnd(last[0], last[1] + 1);
  document.getElementById('steed-agent-highlight')?.remove();
  const layer = document.createElement('div');
  layer.id = 'steed-agent-highlight';
  layer.setAttribute('aria-hidden', 'true');
  layer.style.cssText = 'position:absolute;left:0;top:0;width:0;height:0;pointer-events:none;z-index:2147483646';
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  for (const box of range.getClientRects()) {
    if (box.width < 1 || box.height < 1) continue;
    const mark = document.createElement('div');
    mark.style.cssText = 'position:absolute;border-radius:4px;background:rgba(139,92,246,.22);'
      + 'box-shadow:0 0 0 2px rgba(139,92,246,.38),0 0 18px 4px rgba(139,92,246,.35);'
      + 'transition:opacity ' + (reduce ? '120ms' : '700ms') + ' ease-out;opacity:1';
    mark.style.left = (box.left + scrollX - 2) + 'px';
    mark.style.top = (box.top + scrollY - 1) + 'px';
    mark.style.width = (box.width + 4) + 'px';
    mark.style.height = (box.height + 2) + 'px';
    layer.append(mark);
  }
  document.documentElement.append(layer);
  const element = range.startContainer.parentElement;
  element?.scrollIntoView({block: 'center', behavior: reduce ? 'auto' : 'smooth'});
  setTimeout(() => { for (const mark of layer.children) mark.style.opacity = '0'; }, 3200);
  setTimeout(() => layer.remove(), 4200);
  return layer.children.length > 0;
})"""

    def highlight_on_page(self, text, address):
        """Highlight on page: the passage lit up in the tab showing that page in
        this window (the one you're on first), switched to; a page no longer
        open opens in a new tab and lights up once loaded. True once asked."""
        import json

        from PyQt6.QtCore import QUrl

        from browser.webengine import STEED_WORLD, run_in

        if not (isinstance(text, str) and 0 < len(text) <= 2000) or not isinstance(
            address, str
        ):
            return False
        want = QUrl(address).adjusted(QUrl.UrlFormattingOption.RemoveFragment)
        if want.scheme() not in ("http", "https"):
            return False
        window = self.browser_window
        tabs = list(getattr(window, "tabs", None) or [])
        current = getattr(window, "current_tab_index", -1)
        order = (
            [current] if isinstance(current, int) and 0 <= current < len(tabs) else []
        )
        order += [i for i in range(len(tabs)) if i not in order]
        index = next(
            (i for i in order if self._page_address(tabs[i]) == want.toString()), None
        )
        script = f"{self.HIGHLIGHT_SCRIPT}({json.dumps(text)})"

        def lit(found):
            if found is not True:
                self._error = (
                    "That passage isn't on the page now: it may have changed since."
                )
                self._publish()

        if index is None:
            tab = window._new_tab(url=want.toString(), return_tab=True)
            if tab is None:
                return False

            def loaded(ok, tab=tab):
                tab.loadFinished.disconnect(loaded)
                if ok:
                    run_in(tab.page(), script, STEED_WORLD, lit)

            tab.loadFinished.connect(loaded)
            return True
        if index != current:
            window._switch_tab(index)
        self._error = ""
        run_in(tabs[index].page(), script, STEED_WORLD, lit)
        return True

    def _with_reads(self, task_id, messages):
        """The chat's messages with a note where its agent read a page you
        have open (browser.read_tab): which page, and whether it got all of
        it or a part (how much of how much). Reads of one page in a row (its
        parts, one after another) share one note."""
        events = self.service.store.recent_events(
            task_id, limit=50, kinds=("tab_read.answered",)
        )
        name = (
            getattr(self.providers, "agent_name", lambda _: None)(task_id)
            or "The agent"
        )
        requests = getattr(getattr(self.service, "tab_reading", None), "requests", {})
        said = {m["sequence"] for m in messages}
        reads = []  # [first sequence, last sequence, title, total, start, end, parts]
        for event in events:
            read = event.payload
            offset, length, total = (
                read.get("offset", 0),
                read.get("length", 0),
                read.get("total", 0),
            )
            if not all(type(n) is int and n >= 0 for n in (offset, length, total)):
                continue
            title = (requests.get((task_id, read.get("request_id"))) or {}).get("title")
            last = reads[-1] if reads else None
            if (
                last is not None
                and (last[2], last[3]) == (title, total)
                and not any(last[1] < s < event.sequence for s in said)
            ):
                # The same page again, nothing said between: one note.
                last[1] = event.sequence
                last[4] = min(last[4], offset)
                last[5] = max(last[5], offset + length)
                last[6] += 1
                continue
            reads.append(
                [
                    event.sequence,
                    event.sequence,
                    title,
                    total,
                    offset,
                    offset + length,
                    1,
                ]
            )
        notes = []
        for first, _, title, total, start, end, _parts in reads:
            # In words, not characters (round 12, ai: "characters
            # 7,576–47,569 of 99,873; the page goes on" said nothing plain):
            # how far down the page it has read.
            page = f"“{title[:80]}”" if title else "the page"
            if start == 0 and end >= total:
                text = f"{name} read {page} (the whole page)."
            elif end >= total:
                text = f"{name} read the rest of {page}."
            elif start == 0:
                text = f"{name} read the start of {page} ({how_much(end, total)})."
            else:
                text = f"{name} read more of {page} ({how_much(end, total)} so far)."
            notes.append(
                {
                    "id": f"read-{first}",
                    "role": "note",
                    "text": text,
                    "state": "complete",
                    "delivery": "",
                    "sequence": first,
                }
            )
        notes += self._reads_out_of_sight(task_id, name, said)
        notes += self._stopped_replies(task_id, name)
        notes += self._long_chat_line(task_id)
        return [
            {key: value for key, value in m.items() if key != "sequence"}
            for m in sorted(messages + notes, key=lambda m: m["sequence"])
        ]

    def _stopped_replies(self, task_id, name):
        """A line where Steed stopped a reply whose agent kept being refused
        the same thing (the runaway guard): what it kept asking for. And one
        under a reply you stopped, which otherwise looked finished, cut off
        mid-word (round 18, ai)."""
        from browser.agents.chat.conversation_health import runaway_line
        from browser.agents.providers.agent_providers import (
            RUNAWAY_EVENT,
            STOPPED_EVENT,
        )

        events = self.service.store.recent_events(
            task_id, limit=20, kinds=(RUNAWAY_EVENT, STOPPED_EVENT)
        )
        return [
            {
                "id": f"you-stopped-{event.sequence}",
                "role": "note",
                "text": f"You stopped {name}'s reply.",
                "state": "complete",
                "delivery": "",
                "sequence": event.sequence,
            }
            if event.kind == STOPPED_EVENT
            else {
                "id": f"stopped-{event.sequence}",
                "role": "note",
                "text": runaway_line(
                    name,
                    str(event.payload.get("command", "")),
                    str(event.payload.get("code", "")),
                ),
                "state": "complete",
                "delivery": "",
                "sequence": event.sequence,
            }
            for event in events
        ]

    def _long_chat_line(self, task_id):
        """Once, where the chat passed the size you chose (250k tokens until
        you choose): a quiet line that long tasks read it all again at each
        step, with New chat beside it. Never a limit or a question."""
        from browser.agents.providers.agent_activity import (
            long_chat_note,
            long_chat_passed,
        )

        tokens = long_chat_note(self._config())
        try:
            passed = long_chat_passed(self.service.store, task_id, tokens)
        except _ERRORS:
            passed = None
        if passed is None:
            return []
        return [
            {
                "id": f"long-{passed}",
                "role": "note",
                "text": f"This chat has used {tokens_text(tokens)}. Long tasks "
                "re-read the whole chat each step; a new chat starts small.",
                "state": "complete",
                "delivery": "",
                "sequence": passed,
                "new_chat": True,
            }
        ]

    def _reads_out_of_sight(self, task_id, name, said):
        """Notes for pages the agent read in windows of its own, where you
        don't see them: "Codex read rei.com and gearjunkie.com in its own
        windows." (round 10: the page in front got its line, the three
        sites read out of sight none). Reads with nothing said between them
        share one note. Its own window is named as Settings names it, never
        "private" (incognito's and the private profile's word since round
        20); one opened in a profile of yours, "with your sign-ins"."""
        from urllib.parse import urlsplit

        from browser.agents.tasks.task_replay import SITE_KINDS, with_sites

        events = self.service.store.recent_events(
            task_id, limit=400, kinds=(*SITE_KINDS, "page.inspected")
        )
        # [first sequence, last sequence, [hosts], {windows}, {hosts read},
        # the last page it was on]
        groups = []
        for event, site, window in with_sites(events):
            if window not in ("private", "own") or event.kind not in (
                "page.inspected",
                "session.opened",
                "session.navigation_requested",
            ):
                continue
            host = (urlsplit(site).hostname or "").removeprefix("www.")
            if not host and event.kind != "session.opened":
                continue
            last = groups[-1] if groups else None
            if last is None or any(last[1] < s < event.sequence for s in said):
                last = [event.sequence, event.sequence, [], set(), set(), None]
                groups.append(last)
            last[1] = event.sequence
            last[3].add(window)
            if isinstance(event.payload.get("session_id"), str):
                last[5] = event.payload["session_id"]
            if host and host not in last[2]:
                last[2].append(host)
            if host and event.kind == "page.inspected":
                last[4].add(host)
        # The line comes as the agent starts, not only once it has read
        # (round 13, ai: Codex opened a search result out of sight and said
        # so only afterwards): "is reading … in its own window…"
        # while its reply is under way, "read …" once it has.
        working = self._reply_under_way(task_id)
        from browser.agents.chat import agent_pages

        offered = agent_pages.show_choice(self._config()) != "off"
        notes = []
        for index, (first, _, hosts, windows, read, session) in enumerate(groups):
            under_way = working and index == len(groups) - 1
            unread = [host for host in hosts if host not in read]
            if under_way and unread:
                shown = unread[-1:]
            elif read:
                shown = [host for host in hosts if host in read]
            else:
                shown = hosts
            sites = (
                shown[0]
                if len(shown) == 1
                else ", ".join(shown[:-1]) + " and " + shown[-1]
                if shown
                else ""
            )
            several = len(shown) > 1
            where = tr(
                WHERE_READ["private", several]
                if windows == {"private"}
                else WHERE_READ["own", several]
                if windows == {"own"}
                else WHERE_READ["both", True]
            )
            if under_way and not shown:
                text = fill(tr("{name} is opening {where}…"), name=name, where=where)
            elif under_way and unread:
                text = fill(
                    tr("{name} is reading {sites} in {where}…"),
                    name=name,
                    sites=sites,
                    where=where,
                )
            elif read:
                text = fill(
                    tr("{name} read {sites} in {where}."),
                    name=name,
                    sites=sites,
                    where=where,
                )
            elif shown:
                text = fill(
                    tr("{name} opened {sites} in {where}."),
                    name=name,
                    sites=sites,
                    where=where,
                )
            else:
                continue  # A window it opened and left blank: nothing to say.
            note = {
                "id": f"unseen-{first}",
                "role": "note",
                "text": text,
                "state": "complete",
                "delivery": "",
                "sequence": first,
                # Round 11 (ai): nothing showed which pages, or let you
                # check: the line leads to Approvals → Steps.
                "steps": True,
            }
            if (
                offered
                and windows <= {"private", "own"}
                and session is not None
                and self.service._sessions.get(session) == task_id
            ):
                # Round 15: its page, still open, as a tab you watch
                # (browser/agents/chat/agent_pages); "watching": it is one already.
                note["watch"] = session
                note["watching"] = agent_pages.shown(session) is not None
            notes.append(note)
        return notes

    def _continued(self, task_id, limit=10):
        """The chats this one carries on, newest first."""
        chain = []
        for _ in range(limit):
            link = self.service.store.recent_events(
                task_id, limit=1, kinds=("conversation.continues",)
            )
            if not link:
                break
            task_id = link[-1].payload.get("task_id")
            try:
                self.service.store.get(task_id)
            except (KeyError, ValueError):
                break
            chain.append(task_id)
        return chain

    def _earlier_messages(self, task_id, limit=10):
        """Messages of the chats this one continues, oldest first; shown
        above its own, read-only."""
        chain = self._continued(task_id, limit)
        earlier = []
        for previous in reversed(chain):
            rows, cursor = {}, 0
            while True:
                page = self.service.messages.read(previous, cursor)
                for m in page["messages"]:
                    rows[m["message_id"]] = m
                cursor = page["cursor"]
                if not page["has_more"]:
                    break
            earlier += [
                {
                    "id": f"{previous[:8]}-{m['message_id']}",
                    "role": m["role"],
                    "text": m["text"],
                    "state": m["state"],
                    "delivery": "",
                }
                for m in sorted(rows.values(), key=lambda m: m["created_sequence"])
                if m["state"] != "cleared"
            ]
        return earlier

    def _activity(self, active, pending=0, task_status="", ended=None):
        ended = ended or {}
        model = (
            self.providers.model_info(self._task_id)
            if self.providers is not None and hasattr(self.providers, "model_info")
            else None
        )
        if model:
            # As the model list names it ("GPT-6.1 Terra"), where it does.
            from browser.agents.providers import agent_models

            config = self._config()
            named = (
                dict(agent_models.listed(config, self.chat_agent() or ""))
                if config is not None
                else {}
            )
            text = "Model: " + named.get(model["model"], model["model"])
            if model.get("provider"):
                text += " · " + model["provider"]
            agent = model.get("agent", "the agent")
            text += "" if model["live"] else " (last reported)"
            if model["source"] == "rerouted":
                text += f"\n{agent} rerouted this turn from {model['from_model']}."
        else:
            text = ""
        report = (
            self.providers.activity(self._task_id)
            if self.providers is not None and hasattr(self.providers, "activity")
            else None
        )
        state = report["state"] if report else "external" if active else "history"
        name = (
            (report or {}).get("agent")
            or (
                self.providers.agent_name(self._task_id)
                if self.providers is not None and hasattr(self.providers, "agent_name")
                else None
            )
            or "The agent"
        )
        title, hint = {
            "connecting": (f"Connecting to {name}…", ""),
            "sending": ("Sending…", ""),
            "thinking": (f"{name} is thinking…", ""),
            "working": (
                f"{name} is working…",
                "You can keep browsing or queue a follow-up.",
            ),
            "replying": (f"{name} is replying…", ""),
            "waiting": (
                f"{name} needs your input",
                "Answer it with the button above the chat.",
            ),
            "ready": (f"{name} is ready", ""),
            "external": (
                "External agent connected",
                "Messages wait in Steed until it fetches them. Steed can't see what it is doing.",
            ),
            "history": (
                "Conversation ended",
                "Saved messages and drafts stay here. Carry on in another chat starts one with your next step.",
            ),
        }.get(
            state,
            (
                "Agent status unavailable",
                "Open Conversation & settings for connection details.",
            ),
        )
        doubt = self._signin_doubt(self._task_id)
        if (
            active
            and state in ("ready", "external")
            and getattr(self.service, "agents_paused", False)
        ):
            title = f"{name} is paused"
            hint = (
                "It doesn't reply or act until you resume agents; messages you "
                "send wait."
            )
        elif state == "ready" and doubt:
            # Its last chat could not sign in: no "ready" until it answers.
            title = f"{name} may not be signed in"
            hint = "It wasn't signed in a moment ago. " + _after_first(doubt)
        if report and report["queued"]:
            queued = count(report["queued"], "follow-up message")
            hint = f"{hint} {queued} queued.".strip()
        if pending and active and not (report and report["state"] == "waiting"):
            title = "Approval requested"
            hint = "Review it with the button above the chat. The agent may keep working meanwhile."
            state = "approval"
        resume_until = self.service.resumable.get(self._task_id)
        if not report and not active and task_status in ACTIVE_STATUSES:
            title = "Agent disconnected"
            hint = "Reconnect it from Connection setup. Your messages and draft are kept, and nothing is resent."
            if resume_until is not None:
                title = "Agent disconnected, waiting for it to return"
                hint = (
                    "Its access ended at the disconnect. The agent's next call reconnects and resumes this task until "
                    + time.strftime("%H:%M", time.localtime(resume_until))
                    + "; after that Steed cancels it. Your conversation is kept."
                )
        connection = (
            self.providers.connection(self._task_id)
            if self.providers is not None and hasattr(self.providers, "connection")
            else None
        )
        reason = (connection or {}).get("reason", "") or ended.get("reason", "")
        detail = (connection or {}).get("detail", "")
        if not report and not active and (reason or task_status not in ACTIVE_STATUSES):
            title, hint = ended_state(
                task_status,
                reason,
                cut_off=ended.get("cut_off", False),
                can_continue=ended.get("can_continue", False),
            )
            if reason == "failed" and detail:
                hint = f"{detail} {hint}"
            if reason == "failed" and self._signin_needed(self._task_id):
                title = f"{name} isn't signed in"
                hint = _after_first(hint)
            if reason == "rested":
                # Its agent stopped while unused, to free memory or to make
                # room for a new chat: the chat goes on with your next message
                # (AgentSidebar._wake_and_send). Said plainly: paused (round
                # 13, ai: "rests" and "closed" were unclear).
                title = f"{name} is paused"
                hint = (
                    "Steed pauses a chat you aren't using, to free memory and make "
                    "room for others. Your next message "
                    + (
                        "picks up where it left off."
                        if ended.get("can_continue")
                        else "starts it again, in a new chat."
                    )
                )
        stamp = reported_at_text(connection)
        if stamp:
            hint = (hint + " " if hint else "") + f"Last agent update {stamp}."
        return {
            "title": title,
            "hint": hint,
            "model": text,
            "busy": state
            in ("connecting", "sending", "thinking", "working", "replying"),
        }

    def _signin_needed(self, task_id):
        """The agent a chat ended for because it was not signed in, or None."""
        found = getattr(self.providers, "signin_needed", None)
        return found(task_id) if found is not None else None

    def _signin_doubt(self, task_id):
        found = getattr(self.providers, "signin_doubt", None)
        return found(task_id) if found is not None else ""

    def _cost_held(self, task_id):
        held = getattr(self.providers, "cost_hold", lambda _: None)(task_id)
        if not held:
            return None
        spent, limit = held
        return {"spent": dollars(spent), "limit": dollars(limit)}

    def _quiet(self, task_id, pending, name):
        """A reply with no sign of life from its agent for a while (round
        11: "Codex is thinking…" for 40+ seconds, nothing else said): what
        the chat says, plainly, with Retry and Stop; None otherwise (or
        while it waits for you to answer something)."""
        quiet = getattr(self.providers, "quiet", lambda _task: None)(task_id)
        if quiet is None or pending:
            return None
        requests = getattr(getattr(self.service, "tab_reading", None), "requests", {})
        if any(
            key[0] == task_id and (request or {}).get("state") == "awaiting_approval"
            for key, request in list(requests.items())
        ):
            return None  # It waits for you to say whether it may read a page.
        since = time.strftime("%H:%M:%S", time.localtime(time.time() - quiet))
        name = "the agent" if name in ("", "Agent") else name
        return {
            "title": f"{name[:1].upper()}{name[1:]} isn't answering",
            "text": (
                f"Nothing has come from {name} since {since}. It may still be "
                "working, or its service may be stuck. Retry asks again; Stop "
                "ends this reply and keeps the chat."
            ),
        }

    def _reply_action(self, action):
        """Retry or Stop on a reply that went quiet."""
        task_id = self._task_id
        act = getattr(self.providers, action, None)
        if task_id is None or act is None:
            return
        if not act(task_id):
            name = self.state.get("agent_name") or "The agent"
            self._error = (
                f"{name} couldn't be asked to stop this reply. Stop chat ends the "
                "chat; your messages stay."
            )
        else:
            self._error = ""
        self.refresh()

    def keep_going(self):
        """The chat past your cost amount carries on (until it has spent as
        much again)."""
        if self._task_id is not None and self.providers is not None:
            self.providers.keep_going(self._task_id)
        self.refresh()

    def set_cost_ask(self, value):
        """Ask me before a chat passes: one of COST_ASKS, 0 for never, or
        Other amount… (OTHER_AMOUNT) asks for yours."""
        config = self._config()
        if value == OTHER_AMOUNT:
            amount = self._own_cost_ask()
        else:
            try:
                amount = float(value)
            except ValueError:
                return
            amount = amount if amount in COST_ASKS else None
        if config is not None and amount is not None:
            config.set(CHAT_COST_ASK, amount)
        self._publish()

    def _own_cost_ask(self):
        """An amount you type (in US dollars, as agents report it), or None."""
        from browser.surfaces.prompts import InputDialog

        typed, ok = InputDialog.getText(
            self.browser_window,
            "Ask me before a chat passes",
            "Ask before a chat's reported cost passes this many US dollars "
            f"(up to {COST_ASK_MOST:g}):",
        )
        try:
            amount = round(float(typed.strip().lstrip("$")), 2) if ok else None
        except ValueError:
            amount = None
        if amount is None or not 0 < amount <= COST_ASK_MOST:
            if ok:
                self._error = (
                    f"Choose an amount above $0 and up to ${COST_ASK_MOST:g}, "
                    "such as 1.50."
                )
            return None
        self._error = ""
        return amount

    def dismiss_note(self):
        dismiss = getattr(self.providers, "dismiss_note", None)
        if dismiss is not None and self._task_id is not None:
            dismiss(self._task_id)

    def use_other_agent(self):
        """After a sign-in failure: a new chat with the agent offered."""
        other = self.state.get("switch_to")
        if other:
            self.set_agent(other["id"])
            self.start_chat()

    def dismiss_failure(self):
        failure = self.state.get("failure")
        if failure is not None:
            self._dismissed_failures[self._task_id] = failure["sequence"]
            self.refresh()

    def recover_conversation(self):
        if not self.state.get("usable") or self._private or self._detached:
            return
        if self._recovery_dialog is not None:
            self._recovery_dialog.raise_()
            return
        from browser.agents.chat.conversation_recovery import ConversationRecoveryDialog

        dialog = ConversationRecoveryDialog(self)
        self._recovery_dialog = dialog
        dialog.finished.connect(lambda *_: setattr(self, "_recovery_dialog", None))
        dialog.show()

    def _request_added(self, task_id, request_id, payload):
        """An agent asks you something of its own (a command, a question):
        it waits until you answer. Like Steed's own approvals (Settings →
        Agents → When an agent asks for approval), by default it opens at
        once only where you are in its chat, and otherwise waits there, with
        a notification (AgentChatPart._agent_alerts), until you open it; with
        Open beside your page at once it pops up whichever chat is showing
        (and with the sidebar closed). Either way beside your page, the
        keyboard left where you are typing (agent_asked)."""
        if self._private:
            return
        if self._requests_wait() and not self._in_chat_of(task_id):
            return  # In its chat, until you open it.
        self._show_request(task_id, request_id, payload, asked=True)

    def _requests_wait(self):
        """Whether agents' questions wait in their chat (Settings → Agents);
        a sidebar with no window of its own opens them at once."""
        from browser.agents.approvals.task_approval import waits_in_sidebar

        config = self._config()
        return config is not None and waits_in_sidebar(config)

    def _in_chat_of(self, task_id):
        """Whether this sidebar shows that chat in a window you use (the rule
        Steed's own approvals follow: task_approval.chat_window)."""
        from browser.agents.approvals.task_approval import chat_window

        registry = getattr(
            getattr(self.browser_window, "profile_manager", None), "registry", None
        )
        return registry is not None and chat_window(registry, task_id) is (
            self.browser_window
        )

    def open_requests(self, task_id, *, chosen=False):
        """A chat's own requests that wait for you open beside your page,
        each once, in whichever window opens it first (claim_request);
        chosen, or one whose notification you clicked, takes the keyboard."""
        if self._private or self.providers is None:
            return
        chat = self.providers.chats.get(task_id, {})
        for request_id, request in list(chat.get("requests", {}).items()):
            if not request.get("claimed") and request.get("payload") is not None:
                self._show_request(
                    task_id,
                    request_id,
                    request["payload"],
                    asked=not (chosen or request.get("chosen")),
                )

    def change_display(self, method):
        if self.browser_window is not None:
            if method == "_toggle_agent_sidebar":
                self.browser_window._toggle_agent_sidebar(True)
            else:
                self.browser_window._open_agent_tab()

    def open_library(self):
        if self.state.get("can_library"):
            self.browser_window._open_file_library()

    def show_requests(self):
        if self._private or self.providers is None:
            return
        chat = self.providers.chats.get(self._task_id, {})
        for request_id, request in list(chat.get("requests", {}).items()):
            self._show_request(self._task_id, request_id, request["payload"])

    def _show_request(self, task_id, request_id, payload, asked=False):
        if not self.providers.claim_request(task_id, request_id):
            return
        try:
            dialog = AgentRequestDialog(
                payload,
                lambda result: self.providers.respond(task_id, request_id, result),
                self,
            )
        except (ValueError, KeyError, TypeError):
            self._error = "This agent request could not be displayed. Cancel the task."
            self._publish()
            return
        agent = payload.get("agent", "Codex")
        dialog.setWindowTitle(f"{agent} asks")
        dialog.agent_asked = asked
        self._request_dialogs[(task_id, request_id)] = dialog
        dialog.finished.connect(
            lambda: self._request_dialogs.pop((task_id, request_id), None)
        )
        dialog.show()
        # You see it now: what said it waits goes.
        registry = getattr(
            getattr(self.browser_window, "profile_manager", None), "registry", None
        )
        notes = getattr(registry, "_agent_request_notes", None)
        if notes:
            from browser.agents.approvals.task_approval import take_down

            take_down(registry, notes.pop((task_id, request_id), None))

    def start_chat(self, agent=None, leaving=None, *, quiet=False):
        """A new chat with the agent for new chats (or agent, this once),
        shown and selected; the chat's task, or None when none could start.
        An open chat with that agent and model that nothing was sent in yet
        is that new chat. leaving: the chat it replaces (another agent for
        it), the first to end when there is no room. quiet: started out of
        your way (an automation, a watch's Then…: round 22): not selected,
        and nothing asks (no agent set up, or no room without asking, is
        None)."""
        if self._private or self.providers is None or not self.state.get("available"):
            return None
        if not self._agent_choices():
            # Nothing set up yet (no model, no Codex or Claude Code installed):
            # choosing one comes first, not a chat that fails.
            if not quiet:
                self.add_assistant()
            return None
        rule = getattr(self.browser_window, "workspace_agents", lambda: "allowed")()
        if rule == "never":
            self._error = (
                "Agents are not allowed in this workspace (Tabs → Workspaces → "
                "Agents in this workspace)."
            )
            self._publish()
            return None
        model = self._new_model
        if agent is None or agent not in dict(self._agent_choices()):
            agent = self._new_agent
        elif agent != self._new_agent:
            from browser.agents.providers import agent_models

            model = agent_models.chosen(self._config(), agent)
        if agent.startswith("web:"):
            if quiet:
                return None  # A website chat opens beside your pages: yours to open.
            site = next(
                (
                    s
                    for s in self.providers.website_chats()
                    if "web:" + s["name"] == agent
                ),
                None,
            )
            if site is not None:
                self.browser_window._open_website_assistant(site["url"])
            return None
        unused = getattr(self.providers, "unused_chat", None)
        task_id = unused(agent, model) if unused else None
        claim = getattr(self.providers, "claim", None)
        if task_id is not None and claim is not None:
            claim(task_id, self)  # A chat kept ready is this window's now.
        self._set_aside_now = None
        if task_id is None and not self._make_room(leaving, quiet=quiet):
            return None
        before = set(getattr(self.providers, "chats", None) or ())
        try:
            if task_id is None:
                task_id = self.providers.new_chat(
                    model=model, agent=agent, starter=self
                )
                self._note_set_aside(task_id)
            if rule == "ask":  # This workspace asks about everything.
                self.service.mark_always_ask(task_id)
            # An empty chat closed to make room hands on what you had typed.
            closed = before - set(getattr(self.providers, "chats", None) or ())
            carried = next(
                (t for t in closed if t != task_id and self.draft_of(t).strip()), None
            )
            self._error = ""
            self.refresh()
            if quiet:
                return task_id  # The chat you have open stays.
            self.select_task(task_id)
            if carried is not None and not self.draft.strip():
                self.set_draft(self._drafts.pop(carried))
            return task_id
        except _ERRORS as error:
            self._error = str(error)
            self._publish()
            return None

    def _make_room(self, leaving=None, *, quiet=False):
        """True when there is room for a new chat. With as many going as
        Steed runs, the chat waiting for you used longest ago rests (its next
        message starts it again where it left off), and the new chat says so;
        only when none can carry on like that does it ask which to close, or
        none (Cancel). leaving: the chat the new one replaces (another agent
        for it, which you already chose), closed for it when it is waiting.
        When all are busy, it says so."""
        full = getattr(self.providers, "full", None)
        if full is None or not full(self):
            return True
        waiting = self.providers.idle(self)
        if leaving in waiting:
            return self.providers.end_idle(leaving, self)
        replace = getattr(self.providers, "replace", None)
        if leaving is not None and leaving in self.providers.chats and replace:
            # The chat you switch from, even mid-reply: you chose to replace
            # it, and the question said it closes (no other chat to close).
            return replace(leaving, self)
        if not waiting:
            if not quiet:
                self._error = BUSY_MESSAGE
                self._publish()
            return False
        # The one used longest ago rests, without asking, when it can carry
        # on with its next message (round 12, ai: "Close a chat?" came over
        # Summarise my tabs, a dialog over a dialog, and a chat had to close).
        set_aside = getattr(self.providers, "set_aside", None)
        for task_id in waiting if set_aside else ():
            title = self._chat_title(task_id)
            if set_aside(task_id, self):
                self._set_aside_now = title
                return True
        if quiet:
            return False  # Which chat to close is yours to say, when you start one.
        chosen = self._choose_chat_to_end(waiting)
        return chosen is not None and self.providers.end_idle(chosen, self)

    def _note_set_aside(self, task_id):
        """The new chat says which chat rested to make room for it."""
        if self._set_aside_now:
            self._set_aside[task_id] = self._set_aside_now
        self._set_aside_now = None

    def _chat_title(self, task_id):
        """A chat's title as the chat list shows it, else from its opener."""
        found = next((c["title"] for c in self._choices if c["id"] == task_id), None)
        if found:
            return found
        try:
            task = self.service.store.get(task_id)
            opener = self.service.messages.openers().get(task_id)
        except (*_ERRORS, KeyError):
            return "Untitled chat"
        return chat_choice(task, True, opener)["title"] or "Untitled chat"

    def _choose_chat_to_end(self, waiting):
        """Ask which waiting chat to close for the new one, by name: Enter
        (or a click) on the one used longest ago, or another; Cancel (Escape)
        to keep them all. None for none."""
        from browser.surfaces.prompts import MessageBox

        titles = {choice["id"]: choice["title"] for choice in self._choices}
        box = MessageBox(self.browser_window or self)
        box.setWindowTitle("Close a chat?")
        for task_id in waiting:
            if task_id not in titles:
                # Another profile's chat (the limit counts them all): named,
                # with its profile.
                try:
                    task = self.service.store.get(task_id)
                    opener = self.service.messages.openers().get(task_id)
                    profile = self.service.store.chat_profile(task_id)
                except (*_ERRORS, KeyError):
                    continue
                title = chat_choice(task, True, opener)["title"]
                titles[task_id] = f"{title} ({profile})" if profile else title
        box.setText(
            "Steed runs two chats at once. Close one that is waiting for you to "
            "start this one? It stays in Chats."
        )
        buttons = {}
        for task_id in waiting[:CHATS_OFFERED]:
            # The chat's title, as the chat list shows it, cut at a word.
            title = short_title(titles.get(task_id) or "Untitled chat", 40)
            button = box.addButton(f"Close “{title}”", MessageBox.ButtonRole.AcceptRole)
            buttons[button] = task_id
        cancel = box.addButton("Cancel", MessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(cancel)
        first = next(iter(buttons))
        first.setProperty("primary", True)
        box.setDefaultButton(first)
        box.exec()
        return buttons.get(box.clickedButton())

    def continue_chat(self):
        """Carry on a closed chat whose Claude Code conversation was saved."""
        if (
            self._private
            or self.providers is None
            or not self.state.get("can_continue")
            or self._task_id is None
            or not self._make_room()
        ):
            return
        try:
            task_id = self.providers.new_chat(continues=self._task_id, starter=self)
            self._note_set_aside(task_id)
            self.refresh()
            self.select_task(task_id)
        except _ERRORS as error:
            self._error = str(error)
            self._publish()

    def continue_session(self):
        """Pick a saved Claude Code session and go on with it here."""
        if self._private or self.providers is None or not self.state.get("available"):
            return
        from browser.agents.chat.agent_sessions import ClaudeSessionsDialog

        dialog = ClaudeSessionsDialog(self.providers, self.browser_window)
        dialog.started.connect(
            lambda task_id: (self.refresh(), self.select_task(task_id))
        )
        present = getattr(self.browser_window, "_present_dialog", None)
        if present is not None:
            present(dialog, modal=False)
        else:
            dialog.show()

    def _mode_label(self):
        from browser.agents.access import access_levels

        config = getattr(getattr(self.service, "profiles", None), "config", None)
        return access_levels.MODES[access_levels.agent_mode(config)][0]

    def _bridge_state(self):
        registry = getattr(
            getattr(self.browser_window, "profile_manager", None), "registry", None
        )
        bridge = getattr(registry, "agent_bridge_link", None)
        return bool(bridge is not None and bridge.state in ("starting", "on"))

    def _hide_sidebar(self):
        hide = getattr(self.browser_window, "_toggle_agent_sidebar", None)
        if hide is not None and self.state.get("docked"):
            hide(False)

    def set_agents_paused(self, paused):
        try:
            self.service.set_agents_paused(paused)
        except _ERRORS as error:
            self._error = str(error)
        self.refresh()

    def greet(self, task_id):
        """A chat started from Welcome's Connect: it opens on a short
        handshake (the agent and Steed meeting), then a first question."""
        self._greeted.add(task_id)
        self._publish()

    def _handshake(self):
        """The open chat's agent by name, while it greets you; else None."""
        if self._task_id not in self._greeted:
            return None
        return dict(self._agent_choices()).get(self.chat_agent(self._task_id))

    def add_assistant(self):
        from browser.agents.chat.add_assistant import AddAssistantDialog

        dialog = AddAssistantDialog(self.browser_window)
        dialog.chosen.connect(self._assistant_chosen)
        self._show_agent_dialog(dialog)

    def _assistant_chosen(self, kind, detail):
        from browser.agents.chat.agent_sessions import ModelsDialog

        config = self.browser_window.config
        if kind == "local":
            self._show_agent_dialog(
                ModelsDialog(config, self.browser_window, start="local", address=detail)
            )
        elif kind == "key":
            self._show_agent_dialog(
                ModelsDialog(config, self.browser_window, start="key")
            )
        elif kind == "coding":
            self.choose_coding_agent()
        elif kind == "website":
            self.browser_window._choose_website_assistant()
        elif kind == "cloud":
            self.browser_window._open_bridge()

    def manage_models(self):
        from browser.agents.chat.agent_sessions import ModelsDialog

        self._show_agent_dialog(
            ModelsDialog(self.browser_window.config, self.browser_window)
        )

    def choose_coding_agent(self):
        """Codex or Claude Code for new chats, whichever is here: asked only
        when both are (or neither); another agent is a link in that dialog."""
        from browser.agents.chat.coding_agent import CodingAgentDialog

        installed = [
            (key, name)
            for key, name in self._agent_choices()
            if key in ("codex", "claude")
        ]
        if len(installed) == 1:
            self.set_agent(installed[0][0])
            return None
        dialog = CodingAgentDialog(installed, self.browser_window)
        dialog.chosen.connect(self.set_agent)
        dialog.other.connect(self.manage_acp_agents)
        self._show_agent_dialog(dialog)
        return dialog

    def manage_acp_agents(self):
        from browser.agents.chat.agent_sessions import AcpAgentsDialog

        self._show_agent_dialog(
            AcpAgentsDialog(self.browser_window.config, self.browser_window)
        )

    def _show_agent_dialog(self, dialog):
        dialog.finished.connect(lambda _: self._publish())
        present = getattr(self.browser_window, "_present_dialog", None)
        if present is not None:
            host = present(dialog, modal=False)
            # The list of agents for new chats follows what was added.
            host.finished.connect(lambda _: self._publish())
        else:
            dialog.show()

    def delegate_tabs(self):
        from browser.agents.access.tab_control import TabControlDialog

        if not self.state.get("can_delegate"):
            return
        dialog = TabControlDialog(
            self.browser_window,
            self._task_id,
            self.state.get("agent_name") or "the agent",
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._error = ""
        # One prompt at a time: an agent's open question steps aside for it.
        queue = getattr(
            getattr(self.browser_window.profile_manager, "registry", None),
            "task_approvals",
            None,
        )
        if queue is not None:
            queue.step_aside(dialog)
        self._show_agent_dialog(dialog)
        return dialog

    def _skill_names(self):
        registry = getattr(
            getattr(self.browser_window, "profile_manager", None), "registry", None
        )
        if registry is None:
            return []
        return [
            {"id": s["id"], "name": s["name"], "steps": bool(s.get("steps"))}
            for s in registry.skills.list()
        ]

    def _mention_tabs(self):
        """The window's web tabs, to @-mention in a message: [{id, title, host}]."""
        window = self.browser_window
        tabs = [
            tab
            for tab in getattr(window, "tabs", [])
            if tab.url().scheme() in ("http", "https")
        ][:30]
        self._tab_tokens = {f"tab-{id(tab)}": tab for tab in tabs}
        return [
            {
                "id": token,
                "title": (tab.title() or tab.url().host())[:80],
                "host": tab.url().host(),
            }
            for token, tab in self._tab_tokens.items()
        ]

    def page_offer(self):
        """How the page you are on comes to the message box (PAGE_OFFERS)."""
        config = self._config()
        value = config.get(PAGE_OFFER, "offer") if config is not None else "offer"
        return value if value in dict(PAGE_OFFERS) else "offer"

    def _spent(self):
        """spent_words for today, worked out at most every SPENT_SECONDS
        (it reads a month of the journal; turns ending say so sooner)."""
        from datetime import date

        from browser.agents.providers.agent_activity import spent_words

        if self._private:
            return {}
        now = time.monotonic()
        cached = getattr(self, "_spent_cache", None)
        turns = self._replying()
        if cached is not None and cached[0] > now and cached[1] == turns:
            return cached[2]
        try:
            words = spent_words(self.service.store, date.today())
        except _ERRORS:
            words = {}
        self._spent_cache = (now + SPENT_SECONDS, turns, words)
        return words

    def _reply_under_way(self, task_id):
        """Whether this chat's agent is replying now."""
        chat = (getattr(self.providers, "chats", None) or {}).get(task_id) or {}
        return chat.get("current") is not None

    def _replying(self):
        """Which open chats are replying now: when one finishes (its usage
        is in), the totals are worked out again."""
        return tuple(
            sorted(
                (task, bool(chat.get("current")))
                for task, chat in (getattr(self.providers, "chats", None) or {}).items()
            )
        )

    def set_page_offer(self, value):
        """How the page you are on comes to the message box (Settings →
        Agents → New chats chooses it; PAGE_OFFERS)."""
        from browser.agents.chat import new_chat_settings

        config = self._config()
        if config is not None and value in dict(PAGE_OFFERS):
            new_chat_settings.choose(config, self.providers, "page_offer", value)
        self._publish()

    @staticmethod
    def _page_address(tab):
        """Which page a tab shows, as a chat remembers it (no #part)."""
        from PyQt6.QtCore import QUrl

        return tab.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()

    def _current_page(self):
        """The web page you are on in this window (the one you came from, when
        the chats are in a tab), to offer to the open chat: {id, title, host,
        address, sent}, sent once this chat has had it; None for none."""
        window = self.browser_window
        tabs = getattr(window, "tabs", None) or []
        index = getattr(window, "current_tab_index", -1)
        if not isinstance(index, int) or not 0 <= index < len(tabs):
            return None
        tab = tabs[index]
        if getattr(tab, "agent_panel", False):
            tab = getattr(tab, "agent_source", None)
        token = next((t for t, found in self._tab_tokens.items() if found is tab), None)
        if token is None:
            return None
        address = self._page_address(tab)
        chats = getattr(self.providers, "chats", None) or {}
        sent = address in (chats.get(self._task_id) or {}).get(
            "pages", ()
        ) or address in self._sent_pages.get(self._task_id, ())
        return {
            "id": token,
            "title": (tab.title() or tab.url().host())[:80],
            "host": tab.url().host(),
            "address": address,
            "sent": sent,
        }

    def _pages_sent(self, task_id, tabs):
        """This chat has had these pages: they are not offered to it again
        (and a page you ask about from the page menu goes to it)."""
        addresses = {
            self._page_address(tab)
            for tab in tabs
            if tab in getattr(self.browser_window, "tabs", [])
        }
        self._sent_pages.setdefault(task_id, set()).update(addresses)
        chat = (getattr(self.providers, "chats", None) or {}).get(task_id)
        if chat is not None:
            chat.setdefault("pages", set()).update(addresses)

    def send_with_tabs(self, tokens):
        """Send the draft with the @-mentioned tabs' title, address and text,
        sharing the room an 8 KiB message has (browser.reading.page_text.attached_pages)."""

        tabs = [
            self._tab_tokens.get(token)
            for token in tokens
            if self._tab_tokens.get(token) in getattr(self.browser_window, "tabs", [])
        ]
        # A page you asked about (Ask Agent About This Page) goes along too.
        attached = getattr(self, "_attached", {}).pop(self._task_id, [])
        for tab in attached:
            if tab in getattr(self.browser_window, "tabs", []) and tab not in tabs:
                tabs.append(tab)
        if not tabs:
            self._send_now()
            return
        texts = {}
        task_id, typed_draft = self._task_id, self.draft
        # The words you selected go first, then what you typed.
        draft = self._with_quote(task_id, typed_draft)
        version = self._draft_versions.get(task_id, 0)
        # Kept now: a tab may close while it is read.
        about = [(tab.title(), tab.url().toString()) for tab in tabs]

        from browser.reading.page_text import attached_pages, read_tab_text

        def read(index, value):
            # None: the tab did not answer in time; the message says so.
            texts[index] = value
            if len(texts) < len(tabs):
                return
            message = attached_pages(
                draft,
                [(*about[i], texts[i]) for i in range(len(tabs))],
                # Room kept for a conversation carried over from another agent.
                limit=MESSAGE_BYTES - (2000 if self._carried.get(task_id) else 0),
            )
            shown = self._task_id == task_id
            sent = shown and self._send_now(message, version=version)
            if sent:
                self._pages_sent(task_id, tabs)
            if not sent and attached:
                # Not sent: the page you asked about waits for the next try.
                self._attached.setdefault(task_id, attached)
            if not shown and self.draft_of(task_id) != typed_draft:
                # You went to another chat meanwhile: the message waits in
                # its box again, before anything you typed there since (the
                # words you selected stay on their chip).
                typed = self.draft_of(task_id).strip()
                self.set_draft_for(
                    task_id, typed_draft + (f"\n\n{typed}" if typed else "")
                )

        # A sleeping tab is woken to be read, and none holds the message up
        # for long (browser.reading.page_text.READ_WAIT_MS).
        for index, tab in enumerate(tabs):
            read_tab_text(
                tab,
                getattr(self.browser_window, "config", None),
                lambda value, index=index: read(index, value),
            )

    def focus_composer(self):
        """The keyboard goes to the message box, at the end of the draft."""
        if not self._private and not self._detached:
            self.surface.focus_content(field=True)

    def attach_quote(self, task_id, quote, words=""):
        """Send these quoted words (Steed's "From “page”:" line and the
        quote) with the next message in that chat, before what you type:
        a chip above an empty message box, not text in it. words: the
        selection as you made it, for the chip."""
        if not hasattr(self, "_quotes"):
            self._quotes = {}
        self._quotes[task_id] = (quote, " ".join(str(words or "").split()))
        self._publish()

    def drop_quote(self):
        """× on the quote's chip: the selection stays behind."""
        if getattr(self, "_quotes", {}).pop(self._task_id, None) is not None:
            self._publish()

    def _quote_state(self):
        """The open chat's quote chip: {"words", "full"}, or None."""
        quote = getattr(self, "_quotes", {}).get(self._task_id)
        if quote is None:
            return None
        text, words = quote
        return {"words": words or text, "full": text}

    def _with_quote(self, task_id, text):
        """Your message with the words you selected before it (the framing
        chat_title knows), or as it is when there are none."""
        quote = getattr(self, "_quotes", {}).get(task_id)
        if quote is None:
            return text
        return quote[0].rstrip() + ("\n\n" + text.strip() if text.strip() else "")

    def keep_dropped_note(self, value):
        """A margin note dragged here from the page: kept as its Keep in chat
        keeps it. The drag carries only the note's pass, never its answer.
        True once kept."""
        notes = getattr(self.browser_window, "__dict__", {}).get("_margin_notes")
        return bool(
            notes is not None
            and isinstance(value, str)
            and len(value) <= 64
            and notes.kept_by_pass(value)
        )

    def keep_exchange(self, task_id, asked, answer, agent):
        """A margin note kept in this chat (browser/reading/margin_notes.py, Keep in
        chat): your question and its answer shown in the conversation, and
        carried with your next message so the agent knows them (it never
        saw them). True once kept."""
        from uuid import uuid4

        messages = self.service.messages
        try:
            sent = messages.post_user(task_id, asked)
            # Answered already: not one for the agent to read and answer.
            messages.acknowledge(task_id, {"messages": [sent]})
            messages.post_agent(task_id, "note-" + uuid4().hex[:24], answer)
        except (*_ERRORS, KeyError) as error:
            self._error = f"The note couldn't be kept in this chat ({error})."
            self._publish()
            return False
        self._carried[task_id] = (
            f"{agent} (a note beside the page)",
            f"Me: {asked}\n\n{agent}: {answer}",
        )
        self.service.changed.emit()
        self.refresh()
        return True

    def attach_tab(self, task_id, tab):
        """Send this tab's title, address and text with the next message in
        that chat (the draft says so)."""
        if not hasattr(self, "_attached"):
            self._attached = {}
        self._attached[task_id] = [tab]

    def attach_tabs(self, task_id, tabs):
        """Send these tabs' titles, addresses and text with the next message
        in that chat, shown as chips by the message box (Compare with Other
        Tabs); × leaves one out."""
        if not hasattr(self, "_attached"):
            self._attached = {}
        self._attached[task_id] = list(tabs)
        self._publish()

    def drop_attached(self, token):
        """× on a page Steed attached (Ask Agent About …): it stays behind."""
        tab = self._tab_tokens.get(token)
        pages = self._attached.get(self._task_id, [])
        if tab in pages:
            pages.remove(tab)
            if not pages:
                self._attached.pop(self._task_id, None)
            self._publish()

    def send_message(self):
        if getattr(self, "_attached", {}).get(self._task_id):
            self.send_with_tabs([])
            return
        self._send_now()

    def _send_now(self, text=None, version=None):
        """Send the draft, or text made from it (with pages attached); True
        once sent. version: the draft version it was made from. The message
        box was emptied as you sent (agents.js): once sent, the draft goes
        unless you have typed a new one since; a message that isn't sent goes
        back in the box (agents.js, from send_result)."""
        if self._private or self._detached:
            return False
        if self.state.get("rested"):
            if self._wake_and_send(text):
                return True
            # Not started again: the page puts the message back in the box.
            self._send_result = {
                "context": self._context,
                "version": self._draft_versions.get(self._task_id, 0),
                "sent": False,
            }
            self._publish()
            return False
        current = self._draft_versions.get(self._task_id, 0)
        if not self.state.get("active") and self._hold_send(text, version):
            return True
        if not self.state.get("active"):
            # The page puts it back in the box.
            self._send_result = {
                "context": self._context,
                "version": current,
                "sent": False,
            }
            self._publish()
            return False
        text = self._with_quote(self._task_id, self.draft) if text is None else text
        # A chat carrying on another agent's conversation: it goes along.
        carried = self._with_earlier(self._task_id, text)
        sent = False
        try:
            self.service.send_message(self._task_id, carried)
        except _ERRORS:
            if not text.strip():
                self._error = "Enter a message before sending."
            elif len(text.encode("utf-8", errors="replace")) > 8192:
                self._error = "Message exceeds 8 KiB of UTF-8 text. Shorten it; your draft is kept."
            elif self._task_id not in self.service.external_tasks:
                self._error = "Agent disconnected. Your draft is kept; use Connection setup before sending."
            elif not self.state.get("can_cancel"):
                self._error = "This task has ended. Your draft is kept; prepare a continuation for another chat."
            else:
                self._error = "Message could not be queued. Your draft is kept; check conversation limits and connection details."
        else:
            if version is None or version == current:
                self._drafts.pop(self._task_id, None)
            if carried != text:
                self._carried.pop(self._task_id, None)
            # The words you selected went with it.
            getattr(self, "_quotes", {}).pop(self._task_id, None)
            self._error = ""
            sent = True
        self._send_result = {
            "context": self._context,
            "version": current,
            "sent": sent,
        }
        self._publish()
        return sent

    def _wake_and_send(self, text=None):
        """A message in a chat whose agent stopped while unused: the agent
        starts again (carrying on the saved conversation, else in a new chat
        with the same agent) and the message goes once it is connected,
        shown as sending meanwhile. True once under way."""
        old = self._task_id
        text = self._with_quote(old, self.draft_of(old)) if text is None else text
        if not text.strip() or self.providers is None:
            return False
        agent = getattr(self.providers, "rested", {}).get(old)
        try:
            if self.state.get("can_continue"):
                self._set_aside_now = None
                task_id = (
                    self.providers.new_chat(continues=old, starter=self)
                    if self._make_room()
                    else None
                )
                if task_id is not None:
                    self._note_set_aside(task_id)
                    self.refresh()
                    self.select_task(task_id)
            else:
                task_id = self.start_chat(agent)
        except _ERRORS as error:
            self._error = str(error)
            self._publish()
            return False
        if task_id is None:
            return False
        self._drafts.pop(old, None)
        getattr(self, "_quotes", {}).pop(old, None)
        getattr(self.providers, "hold", lambda _task: None)(task_id)
        self._held_sends[task_id] = (text, self._draft_versions.get(task_id, 0))
        self._error = ""
        self._publish()
        return True

    def hold_message(self, task_id, text):
        """A message for a chat still connecting (Ask Agent, "@" in the
        address bar, a routine): shown at once as yours, sending, and sent
        once the chat is connected; the message box keeps what you typed."""
        if not isinstance(text, str) or not text.strip():
            return False
        self._held_sends[task_id] = (text, -1)
        self._publish()
        if task_id in self.service.external_tasks:
            self.refresh()  # Connected already: it goes now.
        return True

    def _hold_send(self, text, version):
        """A message sent while its chat still connects (a new chat, another
        agent just chosen) waits, shown as sending, and goes once the chat is
        connected (round 10: typed straight away, it was lost). True when
        held."""
        task_id = self._task_id
        if (self.state.get("connection") or {}).get("state") != "connecting":
            return False
        text = self._with_quote(task_id, self.draft) if text is None else text
        if not text.strip():
            return False
        current = self._draft_versions.get(task_id, 0)
        self._held_sends[task_id] = (text, current if version is None else version)
        if version is None or version == current:
            self._drafts.pop(task_id, None)
        # The words you selected went with it.
        getattr(self, "_quotes", {}).pop(task_id, None)
        self._error = ""
        self._publish()
        return True

    def _send_held(self):
        """Send what waited for its chat to connect, once it has; a chat that
        ended instead drops it (the page puts it back in the box)."""
        live = getattr(self.providers, "chats", None)
        for task_id, (text, version) in list(self._held_sends.items()):
            connected = task_id in self.service.external_tasks and (
                self.providers is None or self.providers.can_send(task_id)
            )
            if task_id == self._task_id:
                link = (self.state.get("connection") or {}).get("state")
                if self.state.get("active"):
                    del self._held_sends[task_id]
                    # A draft typed since stays yours (version).
                    self._send_now(text, version=version)
                elif link != "connecting":
                    del self._held_sends[task_id]
                    if version == -1 and not self.draft_of(task_id).strip():
                        # Held for you (hold_message): back in the box.
                        self.set_draft_for(task_id, text)
            elif connected:
                del self._held_sends[task_id]
                try:
                    self.service.send_message(
                        task_id, self._with_earlier(task_id, text)
                    )
                    self._carried.pop(task_id, None)
                except _ERRORS:
                    self.set_draft_for(task_id, text)  # Yours to send again.
            elif live is not None and task_id not in live:
                del self._held_sends[task_id]
                self.set_draft_for(task_id, text)

    def copy_message(self, message_id, html=""):
        """A message of the open chat on the clipboard: its words as the agent
        wrote them (Markdown), and as shown (html: the page's drawing of it,
        so a table pastes as a table into a document or spreadsheet). True
        once copied."""
        if self._private or self._detached:
            return False
        text = next(
            (
                m["text"]
                for m in (
                    *self.state.get("messages", ()),
                    *self.state.get("earlier", ()),
                )
                if m["id"] == message_id and m["state"] != "cleared"
            ),
            None,
        )
        if text is None:
            return False
        from PyQt6.QtCore import QMimeData
        from PyQt6.QtWidgets import QApplication

        data = QMimeData()
        data.setText(text)
        if html and len(html) <= COPY_HTML_LIMIT:
            data.setHtml(html)
        QApplication.clipboard().setMimeData(data)
        return True

    # Retry under the latest reply: a message of yours asking again (the chat
    # keeps what was said; nothing is replayed behind your back).
    RETRY_TEXT = "Try that again: answer my last message afresh."
    # Save as note: replies kept in the file library's Notes folder.
    NOTES_FOLDER = "Notes"

    def retry_last(self):
        """Retry under the latest reply: asks again in the chat (round 14,
        design: Copy was the only action under a reply). True once sent."""
        if self._task_id is None or self.state.get("replying"):
            return False
        replies = [m for m in self.state.get("messages", ()) if m["role"] == "agent"]
        if not replies:
            return False
        return self._send_now(self.RETRY_TEXT, version=-1)

    def save_note(self, message_id):
        """Save as note: a reply, as Markdown, in the file library's Notes
        folder, named after the chat and the day (never overwriting). True
        once saved."""
        from datetime import datetime

        text = next(
            (
                m["text"]
                for m in self.state.get("messages", ())
                if m["id"] == message_id and m["role"] == "agent"
            ),
            None,
        )
        library = getattr(self.service, "library", None)
        if text is None or library is None or self._private:
            return False
        title = self._chat_title(self._task_id) if self._task_id else "Chat"
        title = re.sub(r'[\\/:*?"<>|\n]+', " ", title).strip()[:60] or "Chat"
        name = f"{title} {datetime.now().strftime('%Y-%m-%d %H-%M')}.md"
        agent = self.state.get("agent_name") or "Agent"
        body = f"# {title}\n\n{text}\n\n— {agent}, saved from Steed\n"
        try:
            folder = next(
                (f["id"] for f in library.folders() if f["name"] == self.NOTES_FOLDER),
                None,
            ) or library.create_folder(self.NOTES_FOLDER)
            path = library.available_path(folder, name)
            library.import_files(folder, [(path, body.encode("utf-8"))])
        except (*_ERRORS, KeyError) as error:
            self._error = f"The note couldn't be saved ({error})."
            self._publish()
            return False
        self._error = ""
        self._publish()
        return True

    def send_all(self, address, title=""):
        """Send all of a page only part of which went with a message: the
        agent reads the rest with Steed's page reader (a page sent in this
        chat reads on without asking, up to 40,000 characters a part) and
        answers again. A message of yours says so, as if you had typed it;
        what you are typing stays. True once sent."""
        from urllib.parse import urlsplit

        if not (
            isinstance(address, str)
            and urlsplit(address).scheme in ("http", "https")
            and len(address) <= 2048
            and self._task_id is not None
        ):
            return False
        title = " ".join(str(title or "").split())[:120]
        page = f"“{title}” ({address})" if title else address
        text = (
            f"Read all of {page}, not only the start I sent, and answer my "
            "question again with all of it."
        )
        return self._send_now(text, version=-1)

    def open_link(self, address):
        """A link in a reply: a new tab beside the one you are on, as a link
        a page opens in a new tab. Web addresses only (the page asking is
        Steed's, but what it shows is the agent's). True once opened."""
        from PyQt6.QtCore import QUrl

        url = QUrl(address)
        opener = getattr(self.browser_window, "_new_tab", None)
        if (
            opener is None
            or len(address) > 4096
            or not url.isValid()
            or url.scheme() not in ("http", "https")
            or not url.host()
        ):
            return False
        opener(url=url.toString())
        return True

    def cancel_task(self):
        if self.state.get("can_cancel"):
            self._perform(self.service.cancel_task)

    def clear_messages(self):
        self._perform(self.service.clear_messages)

    def _perform(self, operation):
        if self._task_id is None or self._private or not self.state.get("usable"):
            return
        try:
            operation(self._task_id)
        except _ERRORS:
            self._error = "Task operation could not be completed."
            self._publish()

    def _approvals(self):
        """Steed's queue of agents' questions (TaskApprovalQueue), or None."""
        return getattr(getattr(self.service, "profiles", None), "task_approvals", None)

    def review_approvals(self):
        """Review N approvals: with questions waiting in the sidebar
        (Settings → Agents), the one waiting opens beside your page, as it
        would have by itself; else, or with none left to open, Approvals at
        this chat's permissions."""
        from browser.agents.approvals.task_approval import waits_in_sidebar

        if self._task_id is None or self._private or not self.state.get("usable"):
            return
        queue = self._approvals()
        if (
            queue is not None
            and waits_in_sidebar(self._config())
            and queue.open_request(self._task_id, bring=False)
        ):
            return
        self.open_details("Permissions")

    def _waiting(self, task_id, counted):
        """How many approvals this chat waits for: with questions waiting in
        the sidebar (Settings → Agents), also those Steed keeps in memory
        (reading your tab, signing in, a settings change…), which wait here
        until you open them."""
        from browser.agents.approvals.task_approval import waits_in_sidebar

        queue = self._approvals()
        if queue is None or not waits_in_sidebar(self._config()):
            return counted
        try:
            return max(counted, len(queue.items(task_id)))
        except (sqlite3.Error, OSError, ValueError, KeyError):
            return counted

    def open_details(self, panel):
        if self._task_id is None or self._private or not self.state.get("usable"):
            return
        try:
            dialog = TaskDialog(self.service, self)
        except _ERRORS:
            self._error = "Task details could not be opened."
            self._publish()
            return
        for row, (task, _) in enumerate(dialog._rows):
            if task.task_id == self._task_id:
                dialog.table.selectRow(row)
                break
        dialog.show_panel(panel)
        dialog.setModal(False)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def detach(self):
        if self._detached:
            return
        self._detached = True
        if self._recovery_dialog is not None:
            self._recovery_dialog.reject()
        for key, dialog in list(self._request_dialogs.items()):
            dialog.reject()
            if self.providers and key[0] in self.providers.chats:
                request = self.providers.chats[key[0]]["requests"].get(key[1])
                if request:
                    request["claimed"] = False
        self.service.changed.disconnect(self.refresh)
        if self.providers is not None:
            self.providers.changed.disconnect(self.refresh)
            self.providers.requested.disconnect(self._request_added)
        self._drafts.clear()
        self._messages.clear()
        self.surface.dispose()
