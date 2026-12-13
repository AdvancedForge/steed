"""An agent's own pages as tabs you can watch (round 15).

Agents read sites in windows of their own, out of sight (round 13, ai: Codex
opened a search result in one without a heads-up).
Those pages can show as tabs in your window: in a group of the agent's own
("Codex's pages", in the agent's colour), read-only to you until you take
over with a click, live while it works. They stay its pages, shown and never
moved into your profile: its own window, with none of your sign-ins, and
nothing of them goes into your history, your saved session or Recently
closed. A tab closes when the agent closes its page, its access ends or the
chat ends; a chat shows a few at most (memory), the oldest making room.

Settings → Agents → New chats → The agent's pages (config agent_pages):

- "offer" (the default): the chat's line "Codex is reading hikeseeker.com in
  its own window…" has Show the page. The least surprising: nothing joins
  your tab strip unless you ask, as in Chrome and Firefox, where work done
  out of sight adds no tabs, and the page is one click away when you want it.
- "tabs": each page in its own window shows as a tab as the agent opens it,
  in the background (the tab you are on stays in front).
- "off": neither.

agent_pages_most: how many of a chat's pages show at once (3; your own number
from 1 to 10 in steed:config).
"""

import weakref
from time import monotonic

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from browser.i18n import N_, fill, tr

SHOW = "agent_pages"
SHOW_CHOICES = (
    ("offer", N_("Offer them in the chat")),
    ("tabs", N_("Show them as tabs as it works")),
    ("off", N_("Don't offer them")),
)
MOST = "agent_pages_most"
MOST_DEFAULT = 3
MOST_CHOICES = (1, 3, 5)
# The agent's own colour among the tab groups' (its sidebar's is --agent).
GROUP_COLOR = "purple"

# Each page shown as a tab, by its session: one tab a page, in any window.
_PANELS = weakref.WeakValueDictionary()


def show_choice(config):
    """How the agent's pages come to you (SHOW_CHOICES)."""
    value = config.get(SHOW, "offer") if config is not None else "offer"
    return value if value in dict(SHOW_CHOICES) else "offer"


def most(config):
    """How many of a chat's pages show as tabs at once."""
    value = config.get(MOST, MOST_DEFAULT) if config is not None else MOST_DEFAULT
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10:
        return MOST_DEFAULT
    return value


def most_state(config):
    """The choices for agent_pages_most, with one set in steed:config
    shown as "(yours)"."""
    chosen = most(config)

    def label(value):
        words = tr("One at a time") if value == 1 else fill(tr("Up to {n}"), n=value)
        if value == MOST_DEFAULT:
            words = fill(tr("{choice} (default)"), choice=words)
        if value not in MOST_CHOICES:
            words = fill(tr("{choice} (yours)"), choice=words)
        return words

    return {
        "value": str(chosen),
        "choices": [[str(v), label(v)] for v in sorted({*MOST_CHOICES, chosen})],
    }


def shown(session_id):
    """The panel showing this page as a tab, or None."""
    panel = _PANELS.get(session_id)
    if panel is None or sip.isdeleted(panel):
        return None
    return panel


def agent_name(window, task_id):
    providers = getattr(window.profile_manager.registry, "_agent_providers", None)
    names = getattr(providers, "agent_names", {}) if providers is not None else {}
    return names.get(task_id) or "The agent"


def group_name(name):
    return "The agent's pages" if name == "The agent" else f"{name}'s pages"


class AgentPagePanel(QWidget):
    """What a tab of the agent's page shows: its page, live, with a pill
    over the foot (as over a tab you handed over) saying whose it is, and
    Take over / Give back. Its view is shielded: the page is read-only to you
    until you take over. It is the session's watcher (TaskServices._watchers):
    take over, Give back and a request for your help (browser.ask_person)
    happen here."""

    # While its tab is behind another, the agent looking at its page draws it
    # in its own window, out of sight (browser/agents/pages/out_of_sight); the
    # page comes back here when you go to its tab.
    lends_view = True

    def __init__(self, window, service, task_id, session_id, name):
        super().__init__()
        self.browser_window, self.service = window, service
        self.task_id, self.session_id, self.name = task_id, session_id, name
        # Inside a sentence: "Give back to Codex", "Give back to the agent".
        self.who = "the agent" if name == "The agent" else name
        self.control_key = ""
        self.handoff_text = ""
        self.opened_at = monotonic()
        self.tab = None
        self._ended = False
        self.setObjectName("AgentPage")
        # "private", or the signed-in profile it is in ("work").
        self.profile = service.page_profile(task_id, session_id)
        self.view = service.watch_view(task_id, session_id)
        self.view.setParent(self)
        self.view.show()
        self.pill = QFrame(self)
        self.pill.setObjectName("AgentControlBar")
        row = QHBoxLayout(self.pill)
        row.setContentsMargins(14, 5, 6, 5)
        row.setSpacing(10)
        self.label = QLabel()
        self.label.setObjectName("AgentPageLabel")
        row.addWidget(self.label, 1)
        self.take_button = QPushButton("Take over")
        self.take_button.setToolTip(
            "Use the page yourself; the agent waits until you give it back"
        )
        self.take_button.clicked.connect(self.take_over)
        row.addWidget(self.take_button)
        self.give_button = QPushButton(f"Give back to {self.who}")
        self.give_button.setProperty("primary", True)
        self.give_button.clicked.connect(self.give_back)
        row.addWidget(self.give_button)
        page = self.view.page()
        for signal in (
            page.titleChanged,
            page.urlChanged,
            page.iconChanged,
            page.loadStarted,
            page.loadFinished,
        ):
            signal.connect(self._page_changed)
        holder = {"key": "", "panel": self}
        self._holder = holder
        if service._watchers.get(session_id) is None:
            service._watchers[session_id] = self
            # Shown while the agent waits for you there: yours to use now.
            prompt = getattr(window.profile_manager.registry, "handoff_prompt", None)
            if prompt is not None:
                prompt.hand_waiting(self)
        _PANELS[session_id] = self
        service.changed.connect(self.refresh_state)

        def destroyed(*_):
            # Its tab closed: the page stays the agent's, back in its hands.
            if sip.isdeleted(service) or service._closed:
                return
            if holder["key"]:
                service.close_watch(task_id, session_id, holder["key"])
            if service._watchers.get(session_id) is holder["panel"]:
                service._watchers.pop(session_id, None)

        self.destroyed.connect(destroyed)
        self.refresh_state()

    # What the tab shows of the page ------------------------------------------------

    def page_url(self):
        if sip.isdeleted(self.view) or self.view.page() is None:
            return ""
        return self.view.page().url().toString()

    def page_title(self):
        if sip.isdeleted(self.view) or self.view.page() is None:
            return group_name(self.name)
        page = self.view.page()
        return page.title() or QUrl(page.url()).host() or "New page"

    def page_icon(self):
        if sip.isdeleted(self.view) or self.view.page() is None:
            return None
        return self.view.page().icon()

    def loading(self):
        return bool(getattr(self.view.page(), "isLoading", lambda: False)())

    def _page_changed(self, *_):
        if not self._ended:
            update_tab(self)

    # Watching and taking over ------------------------------------------------------

    def live(self):
        try:
            return self.service.backend.inspect(self.session_id).mode == "live"
        except (KeyError, RuntimeError):
            return False

    def owns_control(self):
        return bool(self.control_key) and (
            self.service._controls.get(self.session_id) == self.control_key
        )

    def refresh_state(self):
        if self._ended or sip.isdeleted(self) or sip.isdeleted(self.label):
            return
        if self.session_id not in self.service._sessions:
            self.session_ended()
            return
        owned = self.owns_control()
        if owned:
            # Given by Take over, or by the agent asking for your help.
            self._holder["key"] = self.control_key
        if owned and self.handoff_text:
            words = self.handoff_text + f" Give it back to {self.who} when you're done."
        elif owned:
            words = f"You have {self.who}'s page · it waits until you give it back"
        elif self.profile == "private":
            words = fill(
                tr("{name}'s page · its own window, none of your sign-ins"),
                name=self.name,
            )
        else:
            words = (
                f"{self.name}'s page · your {self.profile} profile, with your "
                "sign-ins" + ("" if self.live() else " · its scripts are off")
            )
        self.label.setText(words)
        mine = self.service._watchers.get(self.session_id) is self
        self.take_button.setVisible(not owned and mine and self.live())
        self.give_button.setVisible(owned)
        sheet = self.browser_window.live_bar.styleSheet()
        if self.pill.styleSheet() != sheet:
            self.pill.setStyleSheet(sheet)
        self._place_pill()

    def take_over(self):
        from uuid import uuid4

        key = uuid4().hex
        old = self.control_key
        self.control_key = key
        try:
            self.service.take_control(self.task_id, self.session_id, key)
        except Exception as error:
            self.control_key = old
            self.label.setText(
                "Wait a moment: the page is busy, then take over again."
                if getattr(error, "code", "") == "session_busy"
                else f"{self.name}'s page can't be taken over now."
            )
            return
        self._holder["key"] = key
        self.refresh_state()
        self.view.setFocus()

    def give_back(self):
        try:
            self.service.return_control(self.task_id, self.session_id, self.control_key)
        except Exception:
            self.label.setText("Wait a moment: the page is busy, then give it back.")
            return
        self._holder["key"] = ""
        self.handoff_text = ""
        self.refresh_state()

    def reveal(self):
        """Its tab, in front (the agent's session.watch, or its request for
        your help)."""
        window = self.browser_window
        if self.tab is None or window._closing or self.tab not in window.tabs:
            return
        window._switch_tab(window.tabs.index(self.tab))
        window.show()
        window.raise_()
        window.activateWindow()

    def session_ended(self):
        """The agent closed its page, or its access or the chat ended: the
        tab goes (the page is no longer there)."""
        if self._ended:
            return
        self._ended = True
        QTimer.singleShot(0, self.close_tab)

    def close_tab(self):
        window, tab = self.browser_window, self.tab
        if tab is None or sip.isdeleted(window) or window._closing:
            return
        if tab not in window.tabs:
            return
        if len(window.tabs) == 1:
            window._new_tab()  # Not the window's last tab: it would close it.
        window._close_tab(window.tabs.index(tab), remember=False)

    def showEvent(self, event):
        super().showEvent(event)
        view = self.view
        if self._ended or sip.isdeleted(view) or view.parentWidget() is self:
            return
        place = view.parentWidget()
        if place is not None and not place.testAttribute(
            Qt.WidgetAttribute.WA_DontShowOnScreen
        ):
            return  # Shown somewhere else you chose: it stays there.
        # Its page was drawing out of sight for the agent: here again.
        view.setParent(self)
        view.setGeometry(self.rect())
        view.show()
        self.pill.raise_()
        if not sip.isdeleted(self.service):
            self.service.backend.view_moved(self.session_id)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not sip.isdeleted(self.view) and self.view.parentWidget() is self:
            self.view.setGeometry(self.rect())
        self._place_pill()

    def _place_pill(self):
        pill = self.pill
        if sip.isdeleted(pill):
            return
        room = max(200, min(560, self.width() - 24))
        width = min(room, max(pill.sizeHint().width(), 200))
        height = pill.sizeHint().height()
        pill.resize(width, height)
        pill.move((self.width() - width) // 2, max(0, self.height() - height - 16))
        pill.raise_()


def update_tab(panel):
    """The tab's title, icon, loading and address follow the agent's page."""
    window, tab = panel.browser_window, panel.tab
    if tab is None or window._closing or tab not in window.tabs:
        return
    index = window.tabs.index(tab)
    title = panel.page_title()
    window.tab_bar.set_tab_title(
        index, title[:27] + "..." if len(title) > 30 else title
    )
    icon = panel.page_icon()
    if icon is not None and not icon.isNull():
        window.tab_bar.set_tab_icon(index, icon)
    window.tab_bar.set_tab_state(index, url=panel.page_url(), loading=panel.loading())
    if index == window.current_tab_index:
        from browser.newtab.start_pages import display_url

        window.address_bar.set_url(display_url(QUrl(panel.page_url())))


def show(window, task_id, session_id, *, background=False):
    """Show an agent's page as a tab in window: in its group, after
    the group's other tabs, in front unless background (the tab you are on
    stays). The tab already showing it comes to the front instead. Returns
    the tab, or None when it can't be shown (ValueError: not a page of this
    chat)."""
    panel = shown(session_id)
    if (
        panel is not None
        and panel.tab is not None
        and panel.tab in panel.browser_window.tabs
    ):
        if not background:
            panel.reveal()
        return panel.tab
    service = window.profile_manager.registry.tasks
    profile = service.page_profile(task_id, session_id)
    if profile not in ("private", window.profile_manager.current_profile_name):
        # A page in your signed-in profile shows only among that profile's
        # tabs, never in another profile's window.
        raise ValueError(
            f"Its page is in your {profile} profile: show it from a {profile} window."
        )
    watcher = service._watchers.get(session_id)
    if watcher is not None and not sip.isdeleted(watcher):
        # Its watch window is open (session.watch): that, not a second view.
        if not background:
            watcher.show()
            watcher.raise_()
            watcher.activateWindow()
        return None
    name = agent_name(window, task_id)
    panel = AgentPagePanel(window, service, task_id, session_id, name)
    previous = window.tabs[window.current_tab_index] if window.tabs else None
    group = window.tab_manager.ensure_group(group_name(name))
    if not group.color:
        window.set_group_color(group.group_id, GROUP_COLOR)
    members = [i for i, t in enumerate(window.tabs) if t.group_id == group.group_id]
    index = members[-1] + 1 if members else len(window.tabs)
    tab = window._new_tab(url="about:blank", return_tab=True, index=index)
    tab.group, tab.group_id = group.name, group.group_id
    tab.agent_page = panel
    panel.tab = tab
    tab.native_panel = panel
    panel.setParent(tab)
    panel.setGeometry(tab.rect())
    panel.show()
    panel.raise_()
    window._sync_tab_group_labels()
    update_tab(panel)
    if background and previous is not None and previous in window.tabs:
        window._switch_tab(window.tabs.index(previous))
    make_room(window.profile_manager.registry.config, task_id)
    return tab


def make_room(config, task_id):
    """A chat shows at most most(config) of its pages as tabs: the oldest
    goes (its page stays the agent's)."""
    panels = sorted(
        (p for p in list(_PANELS.values()) if not sip.isdeleted(p)),
        key=lambda p: p.opened_at,
    )
    mine = [p for p in panels if p.task_id == task_id and not p._ended]
    for panel in mine[: max(0, len(mine) - most(config))]:
        panel._ended = True
        panel.close_tab()
