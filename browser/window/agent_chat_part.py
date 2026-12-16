"""The window's part for talking with agents: asking from the page or the
address bar, the agent sidebar and its conversations, agent modes and
auto-approval, website chats, live control of tabs, and the tab tools that
hand tabs to your agent."""

import sqlite3

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QTimer, QUrl
from PyQt6.QtWidgets import QApplication, QWidget

from browser.i18n import fill, tr
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.agent_tools_part import FILL_FORM

AGENT_CONNECT_MS = 60000  # A new chat's text waits this long to be sent.


def bring_up_chat(registry, task):
    """A chat you chose to go to (its notification): the window you used
    last (of the chat's own profile: another's doesn't show it), in front,
    with your agent chats open on it. The window, or None."""
    from browser.window.browser_window import BrowserWindow, last_used_window

    window = last_used_window(registry)
    try:
        profile = registry.tasks.store.chat_profile(task)
    except (KeyError, ValueError, sqlite3.Error):
        profile = None
    if profile and (
        window is None or window.profile_manager.current_profile_name != profile
    ):
        window = next(
            (
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, BrowserWindow)
                and not w._closing
                and w.profile_manager.current_profile_name == profile
            ),
            window,
        )
    if window is None:
        return None
    window.showNormal()
    window.raise_()
    window.activateWindow()
    window._show_agent_panel()
    if window.agent_sidebar is not None:
        window.agent_sidebar.refresh()
        window.agent_sidebar.select_task(task)
    return window


class AgentChatPart:
    """Agents: ask and agent messages, the sidebar, website chats, live
    control, tab tools (a part of BrowserWindow)."""

    def _suggestion_agents(self):
        """[(token, name)] for "@" in the address bar: the chat's agent
        first, else the agent for new chats (the one chosen in setup), then
        every other one set up (none in incognito). Round 11: a new profile's
        window, with no chat open, listed Codex first, and Enter asked Codex
        though Claude Code was chosen."""
        self._agent_keys = []
        if self._closing or self.profile_manager.is_private():
            return []
        from browser.navigation.address_bar import agent_token

        providers = self.profile_manager.registry.agent_providers
        try:
            choices = [
                (key, name)
                for key, name in providers.agent_choices()
                if not key.startswith("web:")
            ]
        except (OSError, ValueError, RuntimeError):
            choices = []
        sidebar = self.agent_sidebar
        shown = getattr(sidebar, "_task_id", None)
        current = providers.chats.get(shown, {}).get("agent_key")
        chosen = self.config.get("new_chat_agent")
        choices.sort(key=lambda choice: (choice[0] != current, choice[0] != chosen))
        found = []
        for key, name in choices:
            token = agent_token(name)
            if token and token not in dict(found):
                found.append((token, name))
                self._agent_keys.append((token, key))
        return found

    def ask_agent(
        self,
        tab,
        *,
        selection="",
        link="",
        page="",
        question="",
        send=False,
        agent=None,
        follow_up=False,
        tabs=(),
    ):
        """Bring your agent in on what you are looking at: a selection or link
        if given, else the page itself, whose text goes with your message so
        the agent need not ask for the tab (tabs: the ones a typed question
        named, sent instead). Drafts the message in the sidebar
        for you to finish and send; with send (a typed "@" question) it goes
        at once. It goes to the chat shown when that chat is about this page
        (or nothing was sent in it yet), else to a new chat; follow_up (an
        "@" question): to the chat shown, whatever it is about."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        from browser.window import tips

        # The agent tip teaches this ("choose Ask Agent"): used, it has
        # nothing left to say, so it neither shows now nor later.
        tips.seen(self.config, "agent")
        shown = getattr(self, "_tip", None)
        if shown is not None and not sip.isdeleted(shown) and shown.key == "agent":
            shown.dismiss()
        title = (tab.title() or "").strip() if tab in self.tabs else ""
        address = tab.url().toString() if tab in self.tabs else ""
        # Which page a chat is about (its address, without a #part). An "@"
        # question follows on in the chat you are in (its sidebar open on
        # it); with the sidebar closed, a question about the page in front is
        # one like any other: a chat about another page is left to itself
        # and a new chat starts (round 12, everyday: "@ summarise this page"
        # on a BBC article went into the earlier headphones chat).
        about = (
            None
            if tab not in self.tabs
            or (follow_up and (self._in_chat() or not self.asks_with_page(tab)))
            else tab.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
        )
        parts = [question] if question else []
        quote, words = None, ""
        source = f"On the page “{title}”" if title else "On the page"
        if address and not address.startswith("steed:"):
            source += f" ({address})"
        web = self.asks_with_page(tab)
        if selection:
            # A short quote under the page's title, not its whole address:
            # the page goes along (attached), so the agent has it all.
            short = title if len(title) <= 60 else title[:59].rstrip() + "…"
            from browser.reading.page_text import quoted_selection

            words, shortened = quoted_selection(selection)
            quoted = "\n".join("> " + line for line in words.splitlines())
            head = (
                f"From “{short}” (page attached)"
                if web
                else f"On the page “{short}”"
                if title
                else "On the page"
            )
            # The quote is a chip above the message box (the page's is
            # beside it), not text in it: the box is empty for your question,
            # and the words go before it when you send.
            quote = f"{head}:\n{quoted}"
            if shortened:
                quote += (
                    f"\n\n(Your selection was shortened to its first "
                    f"{len(words) - 2:,} of {len(selection):,} characters"
                    + ("; the whole page is attached.)" if web else ".)")
                )
        elif link:
            parts.append(f"About this link: {link}\n{source}")
        elif send and (web or tabs):
            # A typed "@" question: send it with the page's text at once (or
            # the tabs it named, the page in front labelled as such).
            sources = [t for t in tabs if t in self.tabs] or [tab]
            pages = {}

            def got(index, body):
                if self._closing or index in pages:
                    return
                page = sources[index]
                pages[index] = (
                    (page.title() or "").strip() if page in self.tabs else "",
                    page.url().toString() if page in self.tabs else "",
                    body,
                    "This page" if page is tab else "Attached tab",
                )
                if len(pages) < len(sources):
                    return
                # Cut to fit one message, so it can always be sent; a page
                # that could not be read in time goes with a note (body None).
                message = attached_pages(
                    "\n\n".join(parts), [pages[i] for i in range(len(sources))]
                )
                self.agent_message(message, send=True, agent=agent, about=about)

            from browser.reading.page_text import attached_pages, read_tab_text

            for index, page in enumerate(sources):
                read_tab_text(
                    page, self.config, lambda body, index=index: got(index, body)
                )
            return None
        elif web:
            parts.append(f"About “{title}” (page attached)" if title else source)
        elif not (
            (follow_up or (question and send))
            and tab.url().scheme() in ("steed", "about", "")
        ):
            # A question typed with "@" on New Tab (or another of Steed's
            # pages), or "@" alone there, isn't about that page: it goes as
            # you wrote it.
            parts.append(source)
        # Nothing to say yet ("@" alone on New Tab): an empty message box.
        text = "\n\n".join(parts) + ("" if send or not parts else "\n\n")
        task = self.agent_message(text, send=send, agent=agent, about=about)
        if task is not None and web and not link:
            # The page goes with the message, as for Ask Agent About This
            # Page: a question about a selection needs the rest of it.
            self.agent_sidebar.attach_tab(task, tab)
        if task is not None and quote is not None:
            self.agent_sidebar.attach_quote(task, quote, words)
        return task

    def _in_chat(self):
        """Whether you are in a chat: the agent sidebar is open on one."""
        sidebar = self.agent_sidebar
        return bool(
            sidebar is not None
            and getattr(sidebar, "_task_id", None) is not None
            and sidebar.isVisible()
        )

    def asks_with_page(self, tab):
        """Whether a question asked on this tab takes its page along: a web
        page does; New Tab and Steed's other pages have none to send."""
        return (
            tab in self.tabs
            and not getattr(tab, "workspace_name", None)
            and not getattr(tab, "agent_panel", False)
            and tab.url().scheme() in ("http", "https")
        )

    def named_tabs(self, question, tab):
        """The open web tabs an "@" question names, instead of the page in
        front (tab): "Using my RTINGS tab…" sends that tab (round 10: the
        Guardian in front went instead). The one in front goes too, first,
        when it is named as well or the question says "this" or "here". []
        when the question names no other tab."""
        from browser.reading.page_text import named_tabs

        pages = [t for t in self.tabs if self.asks_with_page(t)]
        keys = named_tabs(
            question,
            [(index, t.title(), t.url().toString()) for index, t in enumerate(pages)],
            pages.index(tab) if tab in pages else None,
        )
        return [pages[key] for key in keys]

    def named_pages_words(self, question):
        """What goes with an "@" question, in words for its suggestion
        ("your rtings.com tab", "this page and your bbc.com tab"), or "" when
        it is the page in front, as always."""
        from browser.navigation.address_bar import site_of

        tab = self.tabs[self.current_tab_index] if self.tabs else None
        named = self.named_tabs(question, tab)
        if not named:
            return ""
        others = [
            site_of(t.url().toString()) or "another" for t in named if t is not tab
        ]
        sites = " and ".join(dict.fromkeys(others)) if len(others) < 3 else ""
        words = (
            f"your {sites} tab{'s' if len(others) > 1 else ''}"
            if sites
            else f"{len(others)} of your tabs"
        )
        return ("this page and " if tab in named else "") + words

    def ask_typed(self, tab, text):
        """An "@" question typed in the address bar or the command palette:
        "@question" asks your agent about this page (or about the tabs it
        names: named_tabs), "@codex question" asks Codex, and "@" alone
        starts a draft."""
        from browser.navigation.address_bar import ask_rows

        agent, question = None, text[1:].strip()
        named = ask_rows(text, self._suggestion_agents())
        typed = text[1:].lower()
        if (
            len(named) == 1
            and named[0][0]
            # Named in what you typed, not just the only one set up.
            and (typed == named[0][0] or typed.startswith(named[0][0] + " "))
        ):
            token, _, question = named[0]
            agent = dict(self._agent_keys).get(token)
        if question:
            return self.ask_agent(
                tab,
                question=question,
                send=True,
                agent=agent,
                follow_up=True,
                tabs=self.named_tabs(question, tab),
            )
        return self.ask_agent(tab, page="", agent=agent, follow_up=True)

    def agent_message(
        self, text, *, send=False, new_chat=False, agent=None, about=None, quiet=False
    ):
        """Open the agent sidebar on a conversation (the one shown, else any
        connected one, else a new chat; new_chat: always a new one) with
        text: as a draft for you to finish (the message box takes the
        keyboard), or sent. A new chat is still starting, so the text waits
        there as a draft and is sent once the agent is connected. agent: only
        a chat with that agent (key), or a new one with it. about: the page
        the text is about; a chat about another one is left to itself and a
        new chat starts. quiet: work started out of your way
        (_agent_message_quietly)."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        if quiet:
            return self._agent_message_quietly(text, new_chat=new_chat, agent=agent)
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return None
        providers = self.profile_manager.registry.agent_providers
        service = self.profile_manager.registry.tasks

        def wanted(task):
            if agent is None:
                return True
            return providers.chats.get(task, {}).get("agent_key") == agent

        task = None if new_chat else sidebar._task_id
        if not new_chat and (task not in service.external_tasks or not wanted(task)):
            # Only this window's profile's chats: another profile's is not
            # this window's to bring a page into.
            owns = getattr(sidebar, "owns", lambda _task: True)
            task = next(
                (
                    t
                    for t in providers.chats
                    if t in service.external_tasks and wanted(t) and owns(t)
                ),
                None,
            )
        if task is not None and about and not self._chat_about(task, about):
            task = None
        if task is None:
            # The agent for new chats, unless the question named another.
            task = sidebar.start_chat(agent) if agent else sidebar.start_chat()
            if task is None:
                return None  # No agent could start a chat.
            # What you had typed in an empty chat it replaced came along: it
            # stays yours, after this text or back once this text is sent.
            carried = getattr(sidebar, "draft", "")
            hold = getattr(sidebar, "hold_message", None)
            if send and hold is not None:
                # Shown at once as your message, sending, while the chat
                # connects, and sent once it has (round 13, ai: the question
                # sat in the message box under "Connecting to Codex…", as if
                # nothing had happened); what you had typed stays in the box.
                self._chat_now_about(task, about)
                providers.hold(task)
                hold(task, text)
                return task
            # Sent once the chat connects; meanwhile the message box shows
            # your words, never the pages attached (their raw text: power
            # review, round 11).
            from browser.reading.page_text import request_part

            shown = request_part(text) if send else text
            # A draft for you to finish: Enter adds to it until you type.
            if send or not carried.strip():
                sidebar.set_draft(shown, prepared=not send)
            elif text.strip():
                sidebar.set_draft(f"{text.rstrip()}\n\n{carried}", prepared=True)
            self._chat_now_about(task, about)
            if send:
                # Taken from now on: no other new chat reuses it meanwhile.
                providers.hold(task)
                self._send_when_ready(task, text, keep=carried, shown=shown)
            else:
                self._type_in_chat(sidebar)
            return task
        sidebar.select_task(task)
        self._chat_now_about(task, about)
        if send:
            try:
                service.send_message(task, text)
                return task
            except (ValueError, OSError, RuntimeError) as error:
                self.status_bar.showMessage(str(error), 5000)
        if text.strip():  # Nothing to add: what you had typed stays.
            sidebar.set_draft(text, prepared=True)
        self._type_in_chat(sidebar)
        return task

    def _agent_message_quietly(self, text, *, new_chat=False, agent=None):
        """A message sent for work started out of your way (an automation, a
        watch's Then… at once): the chat starts or the message goes, but the
        sidebar doesn't open, the chats' tab doesn't come forward, the chat
        you have open stays and nothing asks or takes the keyboard (round
        22). Its reply notifies you as replies do. The chat's task, or None
        when none could start (no agent set up, no room without asking)."""
        sidebar = self._agent_sidebar_out_of_sight()
        if sidebar is None:
            return None
        providers = self.profile_manager.registry.agent_providers
        service = self.profile_manager.registry.tasks

        def wanted(task):
            if agent is None:
                return True
            return providers.chats.get(task, {}).get("agent_key") == agent

        task = None
        if not new_chat:
            shown = sidebar._task_id
            owns = getattr(sidebar, "owns", lambda _task: True)
            task = next(
                (
                    t
                    for t in (shown, *providers.chats)
                    if t in service.external_tasks and wanted(t) and owns(t)
                ),
                None,
            )
        if task is None:
            task = sidebar.start_chat(agent, quiet=True)
            if task is None:
                return None
            providers.hold(task)
            sidebar.hold_message(task, text)  # Sent once it has connected.
            return task
        try:
            service.send_message(task, text)
        except (ValueError, OSError, RuntimeError) as error:
            self.status_bar.showMessage(str(error), 5000)
            return None
        return task

    def _agent_sidebar_out_of_sight(self):
        """The agent sidebar, made if need be but not shown: left as it is
        (docked, hidden or in its tab)."""
        if self.agent_sidebar is None:
            self._toggle_agent_sidebar(True, quietly=True)
        return self.agent_sidebar

    def _chat_about(self, task, about):
        """Whether to bring a page into this chat rather than a new one: it
        was about that page, nothing was sent in it yet, Steed doesn't run
        it (an outside agent's, which only that agent can start), or there is
        no room for another chat (all going and busy: one waiting for you
        rests or closes to make room)."""
        providers = self.profile_manager.registry.agent_providers
        chat = providers.chats.get(task)
        return (
            chat is None
            or providers.unused(task)
            or about in chat.get("pages", ())
            or (
                providers.full(self.agent_sidebar)
                and not providers.idle(self.agent_sidebar)
            )
        )

    def _chat_now_about(self, task, about):
        chat = self.profile_manager.registry.agent_providers.chats.get(task)
        if chat is not None and about:
            chat.setdefault("pages", set()).add(about)

    def _type_in_chat(self, sidebar):
        """The keyboard goes to the message box with the draft just put there."""
        focus = getattr(sidebar, "focus_composer", None)
        if focus is not None:
            focus()

    def _send_when_ready(self, task, text, waited=0, keep="", shown=None):
        """Send text to a chat that is still connecting (up to a minute);
        meanwhile the chat's draft is shown (text without its attached
        pages), which stays if it never connects. Once sent, the chat's
        draft is keep (what you had typed there). A draft you changed
        meanwhile is yours: it waits for you to send it, so nothing goes
        twice or before you are done."""
        if self._closing:
            return
        shown = text if shown is None else shown
        service = self.profile_manager.registry.tasks
        sidebar = self.agent_sidebar
        if sidebar is not None and sidebar.draft_of(task) != shown:
            return
        if task not in service.external_tasks:
            if waited < AGENT_CONNECT_MS:
                QTimer.singleShot(
                    250,
                    lambda: self._send_when_ready(
                        task, text, waited + 250, keep, shown
                    ),
                )
            return
        try:
            service.send_message(task, text)
        except (ValueError, OSError, RuntimeError) as error:
            self.status_bar.showMessage(str(error), 5000)
            return
        # Sent: the text it was held as goes from the chat's draft, shown or
        # not.
        if sidebar is not None:
            sidebar.set_draft_for(task, keep)

    def _agent_alerts(self):
        """One desktop notifier for every window: an agent replied or needs
        you while Steed is not in front (or that conversation is not shown)."""
        from browser.window.browser_window import BrowserWindow

        registry = self.profile_manager.registry
        if getattr(registry, "_agent_notifier", None) is not None:
            return
        from browser.desktop.notifications import (
            notifications_for,
            plain_text,
            settings,
        )

        notifier = registry._agent_notifier = notifications_for(registry)
        providers = registry.agent_providers

        def showing(task):
            """Whether you can see the chat already: a window's sidebar shows
            it. A note inside Steed would sit over that window, so it counts
            whenever the window is on screen; on the desktop, while you are
            in that window (or a dialog of its own in front of it)."""
            inside = settings(self.config)[0] == "steed"
            front = QApplication.activeWindow()
            for window in QApplication.topLevelWidgets():
                in_front = front is not None and (
                    front is window
                    or (
                        front.parentWidget() is not None
                        and front.parentWidget().window() is window
                    )
                )
                if (
                    isinstance(window, BrowserWindow)
                    and not window._closing
                    and window.isVisible()
                    and not window.isMinimized()
                    and (inside or in_front)
                    and window.agent_sidebar is not None
                    and window.agent_sidebar.isVisible()
                    and window.agent_sidebar._task_id == task
                ):
                    return True
            return False

        def bring_up(task):
            bring_up_chat(registry, task)

        def alert(task, title, body, kind="news"):
            if self.config.get("agent_notifications", True) and not showing(task):
                notifier.notify(
                    title,
                    body,
                    on_click=lambda: bring_up(task),
                    kind=kind,
                    about=task,
                )

        def replied(task):
            name = providers.agent_label_for(task)
            try:
                messages = registry.tasks.messages.read(task)["messages"]
            except (KeyError, ValueError, OSError, sqlite3.Error):
                messages = []
            last = next(
                (m["text"] for m in reversed(messages) if m.get("role") == "agent"), ""
            )
            # Plain words first: its Markdown marks go before lines are joined.
            alert(task, f"{name} replied", " ".join(plain_text(last).split())[:200])

        # What told you that a chat's own request waits (Settings → Agents →
        # When an agent asks for approval), by (task, request): taken down
        # once it is answered, or opened (AgentSidebar._show_request).
        request_notes = registry._agent_request_notes = {}

        def open_request(task, request):
            """Its notification, clicked: the chat comes up and the request
            opens beside it, taking the keyboard (you chose it)."""
            waiting = providers.chats.get(task, {}).get("requests", {})
            if request in waiting:
                waiting[request]["chosen"] = True
            window = bring_up_chat(registry, task)
            sidebar = getattr(window, "agent_sidebar", None)
            if isinstance(sidebar, QObject) and not sip.isdeleted(sidebar):
                sidebar.open_requests(task, chosen=True)

        def requested(task, request, payload):
            from browser.agents.approvals.task_approval import (
                chat_window,
                note_waiting,
                waits_in_sidebar,
            )

            name = (payload or {}).get("agent") or providers.agent_label_for(task)
            if not waits_in_sidebar(self.config):
                alert(
                    task,
                    f"{name} needs your approval",
                    "Open Steed to allow or deny it.",
                    "needs_me",
                )
                return
            from browser.agents.chat.agent_request import request_words

            question, words = request_words(payload or {})
            summary = fill(
                tr("{agent} needs your input")
                if question
                else tr("{agent} needs your approval"),
                agent=name,
            )
            if not words.endswith((".", "!", "?", "…")):
                words += "."
            body = fill(tr("{question} Click to review it."), question=words)
            if chat_window(registry, task) is not None:
                # It opens in its chat at once: said only if you aren't
                # looking (Steed not in front), as before.
                alert(task, summary, body, "needs_me")
                return
            # It waits in its chat until you open it: said once, whatever
            # is in front, a note inside Steed if notifications are off.
            shown = note_waiting(
                registry, task, summary, body, lambda: open_request(task, request)
            )
            if isinstance(shown, QObject):
                shown.agent_request = request
            request_notes[task, request] = shown

        providers.replied.connect(replied)
        providers.requested.connect(requested)

        def answered():
            from browser.agents.approvals.task_approval import take_down

            for task, request in list(request_notes):
                if request not in providers.chats.get(task, {}).get("requests", {}):
                    take_down(registry, request_notes.pop((task, request)))
            # A note that an agent needs you goes once nothing is waiting.
            # (A note that a Steed approval waits goes with it: TaskApprovalQueue;
            # one that its own request waits, with that request: above.)
            for window in QApplication.topLevelWidgets():
                for toast in list(getattr(window, "_toasts", None) or ()):
                    if (
                        toast.stays
                        and toast.about is not None
                        and not getattr(toast, "approval", None)
                        and not getattr(toast, "agent_request", None)
                        and not providers.chats.get(toast.about, {}).get("requests")
                    ):
                        toast.dismiss()

        providers.changed.connect(answered)

        def over_budget(spent, limit):
            # Always shown: you asked for it, whatever else is in front.
            notifier.notify(
                "Agents passed today's cost limit",
                f"Reported today: ${spent:.2f} (your limit: ${limit:.0f}). "
                "Agents keep working; Pause all agents stops them.",
                on_click=lambda: self._new_tab(url="steed:activity"),
                kind="needs_me",
            )
            for window in QApplication.topLevelWidgets():
                if isinstance(window, BrowserWindow) and not window._closing:
                    window.status_bar.showMessage(
                        f"Agents have reported ${spent:.2f} today, past your "
                        f"${limit:.0f} limit.",
                        10000,
                    )

        providers.cost_alert.connect(over_budget)

        def cost_held(task, spent, limit):
            # It waits for your word: always said, whatever is in front.
            name = providers.agent_label_for(task)
            notifier.notify(
                f"Your {name} chat waits for you",
                f"It has used ${spent:.2f}, past the ${limit:g} you chose to be "
                "asked at. Open it to keep going or stop it.",
                on_click=lambda: bring_up(task),
                kind="needs_me",
            )

        providers.cost_held.connect(cost_held)

    def _show_agent_panel(self):
        """Bring your agent chats up where you keep them: their tab when
        they are open in one (it is not closed for the sidebar), else the
        sidebar."""
        if self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return
        self._toggle_agent_sidebar(True)

    def _toggle_agent_sidebar(self, visible, *, quietly=False):
        """Show or hide the agent sidebar (made the first time). quietly:
        only made, hidden, for work started out of your way
        (_agent_sidebar_out_of_sight); nothing shown, moved or asked."""
        if visible and not quietly:
            from browser.window import tips

            QTimer.singleShot(
                800,
                lambda: (
                    not self._closing
                    and tips.offer(self, "agent", getattr(self, "agent_sidebar", None))
                ),
            )
        if self.agent_tab is not None and visible and not quietly:
            # Asked for the sidebar: the chats leave their tab for it.
            tab = self.agent_tab
            self._return_agent_sidebar(tab)
            if len(self.tabs) > 1:
                self._close_tab(self.tabs.index(tab))
            self.status_bar.showMessage(
                "Your agent chats moved from their tab to the sidebar.", 5000
            )
        if self.agent_sidebar is None and visible:
            from browser.agents.chat.agent_sidebar import AgentSidebar

            try:
                self.agent_sidebar = AgentSidebar(
                    self.profile_manager.registry.tasks,
                    self,
                    providers=self.profile_manager.registry.agent_providers,
                )
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                from browser.agents.tasks.task_store import plain_failure

                self.agent_sidebar_action.setChecked(False)
                if quietly:
                    return
                QMessageBox.warning(
                    self,
                    "Agents",
                    plain_failure(error, "The agent sidebar could not be opened."),
                )
                return
            self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
            if quietly:
                self.agent_sidebar.hide()  # Docked hidden: the page keeps its room.
            self.addDockWidget(self._sidebar_dock_area(), self.agent_sidebar)
            self._agent_alerts()
            if (
                not quietly
                and self.data_panels_dock is not None
                and not self.data_panels_dock.isFloating()
                and self.dockWidgetArea(self.agent_sidebar)
                == self.dockWidgetArea(self.data_panels_dock)
            ):
                self.tabifyDockWidget(self.data_panels_dock, self.agent_sidebar)
            preferences = getattr(self, "layout_preferences", None)
            if preferences is not None:
                self.resizeDocks(
                    [self.agent_sidebar],
                    [preferences.sidebar_width],
                    Qt.Orientation.Horizontal,
                )
            self.agent_sidebar.setup_requested.connect(self._open_agent_setup)
            self.agent_sidebar.visibilityChanged.connect(
                lambda shown: self.agent_sidebar_action.setChecked(
                    shown and self.agent_tab is None
                )
            )
        if self.agent_sidebar is not None:
            self.agent_sidebar.set_private(self.profile_manager.is_private())
            if quietly:
                return
            self.agent_sidebar.setVisible(visible)
            if visible:
                self.agent_sidebar.raise_()

    def _status_bar_wanted(self):
        """The bar setting, or always while unsafe auto-approval is on."""
        service = self.profile_manager.registry._tasks
        if service is not None and service.auto_approve_requests:
            return True
        styles = self.profile_manager.registry.page_style
        return bool(styles.get(self.profile_manager.current_profile_name)["status_bar"])

    def _toggle_agents_paused(self, paused):
        service = self.profile_manager.registry.tasks
        try:
            service.set_agents_paused(paused)
        except (RuntimeError, ValueError, OSError) as error:
            self.status_bar.showMessage(
                f"Could not change the agent pause: {error}", 6000
            )
        self._refresh_auto_approval()

    def _refresh_auto_approval(self):
        service = self.profile_manager.registry._tasks
        paused = bool(service and service.agents_paused)
        self.pause_agents_action.blockSignals(True)
        self.pause_agents_action.setChecked(paused)
        self.pause_agents_action.blockSignals(False)
        enabled = bool(service and service.auto_approve_requests)
        self.auto_approval_action.blockSignals(True)
        self.auto_approval_action.setChecked(enabled)
        self.auto_approval_action.blockSignals(False)
        self.auto_approval_notice.setVisible(enabled)
        # The warning must be seen: the status bar shows while it is on,
        # whatever the bar setting.
        if hasattr(self, "status_bar") and not self.isFullScreen():
            self.status_bar.setVisible(self._status_bar_wanted())
        if hasattr(self, "address_bar"):
            # Paused: its own pill beside the menu says so, with Resume.
            self.address_bar.show_paused(paused)
            self.address_bar.set_menu_badge("⚠ YOLO" if enabled else "")
            self.address_bar.menu_btn.setToolTip(
                "Browser menu · YOLO: agents don't ask first"
                if enabled
                else "Browser menu"
            )

    def _toggle_auto_approval(self, enabled):
        """Approve All Agent Requests (palette): YOLO on, or back to the mode
        you had before it."""
        if enabled:
            self.set_agent_mode("yolo")
        else:
            from browser.agents.access import access_levels

            before = self.config.get("agent_mode_before_yolo", "")
            self.set_agent_mode(
                before
                if before in access_levels.MODES and before != "yolo"
                else "public"
            )

    def _confirm_yolo(self):
        """YOLO, said once in plain words before it is on: "on", "clear" (on,
        and the starter list of sites that ask is removed) or None."""
        from browser.agents.access import access_levels

        asking = [
            r for r in access_levels.site_rules(self.config) if r["rule"] == "ask"
        ]
        starters = [r for r in asking if r["starter"]]
        box = QMessageBox(self)
        box.setWindowTitle("Let agents do everything without asking?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            "In YOLO, nothing asks: agents may use your tabs, press buttons, send "
            "forms, sign in and download files, in every chat. Websites and what "
            "agents read can contain harmful instructions, so turn it on only for "
            "agents you trust.\n\n"
            "The banner over a tab an agent uses stays, with Take back tab, and "
            "Pause all agents stops everything. Your saved passwords are never handed to "
            "agents: Steed types them in itself.\n\n"
            "Your site rules still apply: sites set to Never stay off, and "
            + (
                f"{len(asking)} sites set to Ask every time still ask"
                + (
                    f" ({len(starters)} from the starter list: banking, payments, "
                    "health, email and password sites)"
                    if starters
                    else ""
                )
                + "."
                if asking
                else "none are set to Ask every time."
            )
        )
        on = box.addButton("Turn on YOLO", QMessageBox.ButtonRole.AcceptRole)
        clear = (
            box.addButton(
                "Turn on and remove the starter list",
                QMessageBox.ButtonRole.DestructiveRole,
            )
            if starters
            else None
        )
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        # The safe choice is the highlighted one, and Enter presses it.
        cancel.setProperty("primary", True)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked is None:
            return None
        return "on" if clicked is on else "clear" if clicked is clear else None

    def set_agent_mode(self, mode):
        """Settings → Agents and Agent permissions: how much agents ask
        first. YOLO is confirmed once in plain words. True once set."""
        from browser.agents.access import access_levels

        if mode not in access_levels.MODES:
            raise ValueError(
                "Choose Always ask, Read public sites, Read everything or YOLO."
            )
        current = access_levels.agent_mode(self.config)
        if mode == "yolo" and current != "yolo":
            answer = self._confirm_yolo()
            if answer is None:
                self._refresh_auto_approval()
                return False
            if answer == "clear":
                access_levels.clear_starters(self.config)
            self.config.set("agent_mode_before_yolo", current)
        access_levels.set_agent_mode(self.config, mode)
        registry = self.profile_manager.registry
        try:
            registry.tasks.set_auto_approval(mode == "yolo")
        except (RuntimeError, ValueError, sqlite3.Error, OSError):
            QMessageBox.warning(
                self,
                "Agent permissions",
                "The mode was saved, but running chats couldn't be told; check "
                "Approvals.",
            )
        registry.settings_changed.emit()
        self._refresh_auto_approval()
        return True

    def _open_agent_tab(self):
        if self.agent_tab in self.tabs:
            self._switch_tab(self.tabs.index(self.agent_tab))
            return self.agent_tab
        return self._new_tab(url="steed:agents", title="Agents", return_tab=True)

    def _embed_agent_sidebar(self, tab):
        self._toggle_agent_sidebar(True)
        if self.agent_sidebar is None:
            return
        self.removeDockWidget(self.agent_sidebar)
        tab.agent_panel = True
        self._steed_page_took_over(tab)
        self.agent_tab = tab
        # The web view owns its internal layout; overlay the native panel
        # without replacing or deleting that engine-owned layout.
        self.agent_sidebar.setParent(tab)
        tab.native_panel = self.agent_sidebar
        self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
        self.agent_sidebar.setGeometry(tab.rect())
        self.agent_sidebar.show()
        self.agent_sidebar.raise_()
        surface = getattr(self.agent_sidebar, "surface", None)
        if surface is not None:
            QTimer.singleShot(0, surface.fit)
        self._update_page_actions()
        self.agent_sidebar_action.setChecked(False)
        self.tab_bar.set_tab_title(self.tabs.index(tab), "Agents")
        self.address_bar.set_url("steed:agents")
        self.agent_sidebar._publish()  # Now a tab: no sidebar close button.

    def _return_agent_sidebar(self, tab):
        if tab is not self.agent_tab:
            return
        self.agent_tab = None
        tab.agent_panel = False
        tab.native_panel = None
        self.agent_sidebar.setParent(self)
        # Its own header carries the title and close; no Qt title bar.
        self.agent_sidebar.setTitleBarWidget(QWidget(self.agent_sidebar))
        self.addDockWidget(self._sidebar_dock_area(), self.agent_sidebar)
        self.agent_sidebar._publish()
        preferences = getattr(self, "layout_preferences", None)
        if preferences is not None:
            self.resizeDocks(
                [self.agent_sidebar],
                [preferences.sidebar_width],
                Qt.Orientation.Horizontal,
            )
        self.agent_sidebar.hide()
        self._update_page_actions()

    def _give_tab_control(self):
        """Agents → Give Tab Control… (and the palette): the agent sidebar's
        Give tab control… for the tab in front, starting a chat when none is
        open."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        tab = self._current_browser_tab()
        if tab is not None and tab.container:
            # Its sign-ins stay apart from agents (browser/profiles/containers.py).
            self.status_bar.showMessage(
                "Tabs in a container are not handed to agents. To hand this one "
                "over, right-click its tab: Containers → Reopen in container → "
                "No container.",
                8000,
            )
            return None
        if tab is None or tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Open a website first: Give tab control hands the tab in front to "
                "your agent.",
                5000,
            )
            return None
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return None
        if sidebar.state.get("can_delegate"):
            return sidebar.delegate_tabs()
        task = sidebar.start_chat()
        if task is not None:
            # A new chat connects first: the popup comes once it can take a
            # tab (walk r11a: from the palette with no chat open, a chat
            # started and nothing asked).
            self._delegate_when_ready(task)
        return None

    def _delegate_when_ready(self, task, waited=0):
        """Give tab control… in a chat still connecting, once it is
        connected (up to a minute), unless you went to another chat."""
        sidebar = self.agent_sidebar
        if self._closing or sidebar is None or sidebar._task_id != task:
            return
        if sidebar.state.get("can_delegate"):
            sidebar.delegate_tabs()
        elif waited < AGENT_CONNECT_MS:
            QTimer.singleShot(
                250, lambda: self._delegate_when_ready(task, waited + 250)
            )

    def _ask_about_current_page(self):
        """Agents → Ask About This Page: the page goes with your question, as
        from the page's own menu."""
        tab = self._current_browser_tab()
        if tab is None or tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Open a website first: Ask about this page asks about the page in "
                "front.",
                5000,
            )
            return
        self.ask_agent(tab, page="")

    def _add_assistant(self):
        """Agents → Add an Assistant…: the gallery, from the agent sidebar."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        self._show_agent_panel()
        if self.agent_sidebar is not None:
            self.agent_sidebar.add_assistant()

    def _open_bitwarden(self):
        from browser.passwords.bitwarden_dialog import BitwardenDialog

        dialog = BitwardenDialog(self.profile_manager.registry, self)
        self._present_dialog(dialog, modal=False)

    def agent_bridge(self):
        """The one pairing link for cloud agents, shared by every window."""
        registry = self.profile_manager.registry
        bridge = getattr(registry, "agent_bridge_link", None)
        if bridge is None:
            from PyQt6.QtCore import QCoreApplication

            from browser.agents.gateway.agent_bridge import AgentBridge

            bridge = registry.agent_bridge_link = AgentBridge(registry, registry)
            QCoreApplication.instance().aboutToQuit.connect(bridge.stop)
            registry.agent_access_changed.connect(
                lambda on: on or bridge.stop("Agent access was turned off.")
            )
            tasks = registry._tasks
            bridge.changed.connect(lambda: tasks is not None and tasks.changed.emit())
        return bridge

    def _open_bridge(self):
        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.agents.gateway.bridge_dialog import BridgeDialog

        dialog = BridgeDialog(self.agent_bridge(), self)
        present = getattr(self, "_present_dialog", None)
        if present is not None:
            present(dialog, modal=False)
        else:
            dialog.show()

    def _choose_website_assistant(self):
        """Add a chatbot website as an assistant, and open it in the sidebar."""
        from browser.agents.chat.website_chats import WEB_CHATS, clean_website_chat

        other = "Another chat website…"
        choice, ok = QInputDialog.getItem(
            self,
            "Add a chatbot website",
            "Which chat website? You sign in to it as usual.",
            [*WEB_CHATS, other],
            0,
            False,
        )
        if not ok:
            return
        if choice == other:
            url, ok = QInputDialog.getText(
                self, "Add a chatbot website", "Its address (https://…):"
            )
            if not ok:
                return
            name = QUrl(url.strip()).host().removeprefix("www.") or url
        else:
            name, url = choice, WEB_CHATS[choice]
        try:
            site = clean_website_chat({"name": name[:40], "url": url.strip()})
        except ValueError as error:
            QMessageBox.information(self, "Add a chatbot website", str(error))
            return
        sites = [
            s
            for s in self.config.get("website_chats", []) or []
            if isinstance(s, dict) and s.get("name") != site["name"]
        ]
        self.config.set("website_chats", (sites + [site])[-12:])
        if self.agent_sidebar is not None:
            self.agent_sidebar.set_agent("web:" + site["name"])
            self.agent_sidebar._publish()
        self._open_website_assistant(site["url"])

    def _open_website_assistant(self, url):
        """A chatbot website in the sidebar's place, beside the agent chat.
        The tab you were on stays in front."""
        here = self.tabs[self.current_tab_index] if self.tabs else None
        view = self._new_tab(url=url, return_tab=True)
        self._dock_web_chat(view, keep=here)
        if self.web_chat_dock is not None and self.agent_sidebar is not None:
            if self.agent_sidebar.isVisible():
                self.tabifyDockWidget(self.agent_sidebar, self.web_chat_dock)
            self.web_chat_dock.show()
            self.web_chat_dock.raise_()

    def _dock_web_chat(self, view=None, keep=None):
        """A tab's website chat in the sidebar. The tab in front stays (keep:
        the one you were on before the chat's tab opened); when the chat's
        own tab was in front, the tab you used before it takes its place,
        not the first tab (round 9: opening ChatGPT pulled the window back
        to it)."""
        from browser.agents.chat.web_chat import WebChatDock

        if not self.tabs:
            return
        chosen = view is not None
        view = view or self.tabs[self.current_tab_index]
        if getattr(view, "agent_panel", False) or (
            not chosen and view.url().scheme() != "https"
        ):
            QMessageBox.information(
                self, "Website chat", "Open an HTTPS chat website first."
            )
            return
        if self.web_chat_dock is None:
            self.web_chat_dock = WebChatDock(self)
            self.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea, self.web_chat_dock
            )
        current = self.tabs[self.current_tab_index]
        others = [t for t in self.tabs if t is not view]
        if not others:
            others = [self._new_tab(url="about:blank", return_tab=True)]
        self.web_chat_dock.adopt(view)
        # Beside the pages at the sidebar's width, not across them: with the
        # agent sidebar closed it took the whole width and hid the page.
        preferences = getattr(self, "layout_preferences", None)
        if preferences is not None:
            self.resizeDocks(
                [self.web_chat_dock],
                [preferences.sidebar_width],
                Qt.Orientation.Horizontal,
            )
        if keep not in others:
            keep = (
                current
                if current in others
                else max(others, key=lambda t: getattr(t, "last_active", 0))
            )
        self._switch_tab(self.tabs.index(keep))

    def _choose_web_chat(self):
        from browser.agents.chat.website_chats import WEB_CHATS

        hosts = {QUrl(url).host() for url in WEB_CHATS.values()}
        choices = [
            t
            for t in self.tabs
            if t.url().scheme() == "https" and t.url().host() in hosts
        ]
        if (
            self.web_chat_dock
            and self.web_chat_dock.view not in choices
            and self.web_chat_dock.view
        ):
            choices.append(self.web_chat_dock.view)
        if not choices:
            QMessageBox.information(
                self, "Website chat", "Open a chat from View → Website chats first."
            )
            return
        labels = [
            f"{i + 1}. {t.url().host()} — {t.title()[:80]}"
            for i, t in enumerate(choices)
        ]
        label, ok = QInputDialog.getItem(
            self, "Share instructions", "Choose destination chat:", labels, 0, False
        )
        if ok:
            self._share_web_chat(choices[labels.index(label)])

    def _share_web_chat(self, view):
        from browser.agents.chat.web_chat import WebChatPromptDialog

        dialog = WebChatPromptDialog(self, view)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def _open_chatbot_relay(self, target=None):
        from browser.agents.gateway.chatbot_relay_ui import ChatbotRelayDialog

        if self.chatbot_relay_dialog is None:
            dialog = ChatbotRelayDialog(self, target)
            self.chatbot_relay_dialog = dialog
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.finished.connect(lambda: setattr(self, "chatbot_relay_dialog", None))
        self.chatbot_relay_dialog.show()
        return self.chatbot_relay_dialog

    def _open_agent_setup(self):
        return self._open_management("agent-setup")

    def _open_file_library(self):
        return self._open_management("library")

    def _bind_live_tasks(self, service):
        if self._live_tasks is service:
            return
        self._live_tasks = service
        service.changed.connect(self._refresh_live_control)
        self._refresh_live_control()

    def _follow_agent_replies(self):
        """The banner says when the agent is done, and again when it works:
        it follows the chats' replies as well as their access."""
        providers = self.profile_manager.registry._agent_providers
        if providers is not None and getattr(self, "_banner_providers", None) is not (
            providers
        ):
            self._banner_providers = providers
            providers.changed.connect(self._refresh_live_control)
            providers.replied.connect(self._agent_replied)

    def _agent_replied(self, task_id):
        if not self._closing:
            self._agents_done.add(task_id)
            self._refresh_live_control()

    def _refresh_live_control(self):
        if self._closing:
            return
        self._follow_agent_replies()
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        service = self._live_tasks
        session_id = (
            service.backend.live_session(tab)
            if service is not None and tab is not None
            else None
        )
        self.live_bar.setVisible(session_id is not None and not self._closing)
        action = getattr(self, "take_back_action", None)
        if action is not None:
            action.setVisible(session_id is not None)
        if session_id is not None:
            snapshot = service.backend.inspect(session_id)
            self.live_label.setText(self._live_control_text(service, snapshot.task_id))
            self._place_live_bar()

    def _live_control_text(self, service, task_id):
        """Who is using the tab, in words: "Codex is using this tab…", or once
        its reply is done (control stays until Take back tab): "Codex is done
        · Take back tab, or ask it something else"."""
        providers = self.profile_manager.registry._agent_providers
        name = providers.agent_names.get(task_id) if providers is not None else None
        activity = providers.activity(task_id) if providers is not None else None
        if activity is None or activity["state"] != "ready" or activity["queued"]:
            self._agents_done.discard(task_id)  # Working again.
        elif name and task_id in self._agents_done:
            from browser.agents.access.tab_control import TAKE_BACK

            return f"{name} is done · {TAKE_BACK}, or ask it something else"
        if name:
            who = f"{name} is using this tab"
        else:
            # An agent connected from elsewhere: say what it set out to do.
            try:
                objective = " ".join(service.store.get(task_id).objective.split())
            except KeyError:
                objective = ""
            who = "An agent is using this tab" + (
                f" for “{objective[:80]}”" if objective else ""
            )
        from browser.agents.access.chat_grants import TABS

        live = service._grants.slot(task_id, TABS)
        if live is not None and "submit" not in live[1].scope.actions:
            from browser.agents.access.tab_control import YOU_PRESS

            # The same words as the choice you made giving it the tab.
            return f"{who}. {YOU_PRESS}."
        return who + ". You can keep browsing."

    def _take_back_tab(self, tab, reason="taken_back"):
        if self._live_tasks is not None:
            self._live_tasks.live_tabs.release_id(tab.agent_tab_id, tab, reason)

    def _show_tab_agent_access(self):
        """The banner's What it may do: the access of the chat using the tab
        in front, in its compact view (browser/agents/access/chat_access)."""
        service = self._live_tasks
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        session = (
            service.backend.live_session(tab)
            if service is not None and tab is not None
            else None
        )
        if session is None:
            return None
        task_id = service.backend.inspect(session).task_id
        sidebar = self.agent_sidebar
        if sidebar is not None:
            return sidebar.show_access(task_id)
        from browser.agents.access.chat_access import ChatAccessDialog

        providers = self.profile_manager.registry._agent_providers
        names = getattr(providers, "agent_names", None) or {}
        dialog = ChatAccessDialog(
            service, task_id, names.get(task_id) or "The agent", self
        )
        dialog.show()
        return dialog

    def _take_back_current_tab(self):
        if self.tabs:
            tab = self.tabs[self.current_tab_index]
            self._take_back_tab(tab)
            tab.setFocus()

    def delegate_tabs(
        self, task_id, *, whole_profile=False, send_forms=True, tab=None, tabs=None
    ):
        """Hand tabs to a task: tabs (those you ticked), tab (else the one in
        front), or all the profile's website tabs."""
        if self.workspace_agents() == "never":
            raise ValueError("Agents are not allowed in this workspace.")
        service = self.profile_manager.registry.tasks
        # Handed over anew: "using this tab" until its next reply is done.
        self._agents_done.discard(task_id)
        if tabs is not None:
            tabs = list(tabs)
        elif whole_profile:
            from browser.agents.access.tab_control import website_tabs
            from browser.agents.tasks.task_policy import MAX_SHARED_TABS

            # Every one, the most recently used first, up to the safety cap.
            tabs = website_tabs(self)[:MAX_SHARED_TABS]
        elif tab is not None:
            tabs = [tab] if tab in self.tabs else []
        else:
            tabs = [self.tabs[self.current_tab_index]] if self.tabs else []
            if tabs and tabs[0].workspace_name:
                raise ValueError("Select a browsing tab before delegating it")
            if tabs and getattr(tabs[0], "agent_panel", False):
                source = tabs[0].agent_source
                if source not in self.tabs:
                    raise ValueError("Select a browsing tab before delegating it")
                tabs = [source]
        return service.live_tabs.request(task_id, tabs, send_forms=send_forms)

    def _show_agent_access(self, _on=None):
        """Local agent access's menu item says what choosing it does: Enable
        local agent access while it is off, Turn off local agent access while
        it is on (round 18, ai: it said Enable while on, and turned it off;
        the palette showed no tick)."""
        from browser.menus import commands

        on = self.profile_manager.registry.outside_agent_access
        self.agent_access_action.setText(
            tr("Turn off local agent access")
            if on
            else commands.text("enable_local_agent_access")
        )

    def _set_agent_access(self, enabled):
        try:
            self.profile_manager.registry.set_agent_access(enabled)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            from browser.agents.tasks.task_store import plain_failure

            self._show_agent_access()
            QMessageBox.warning(
                self,
                "Agent access",
                plain_failure(error, "Local agent access could not be started."),
            )
            return
        self.status_bar.showMessage(
            "Local agent access enabled; tasks still require approval."
            if enabled
            # The sidebar's chats are Steed's own: they keep going. Short
            # enough to be read whole in the note over the page (round 18
            # check: "…Chats in the agent sidebar keep g…").
            else "Local agent access off: outside agents stopped, sidebar chats go on.",
            8000,
        )

    def _open_tasks(self):
        return self._open_management("tasks")

    def _open_app_connections(self):
        return self._open_management("connections")

    def organize_tabs(self):
        """Your agent proposes groups and spots duplicates; you apply it."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.tabs.tab_organizer import OrganizeDialog

        tabs = [t for t in self.tabs if t.url().scheme() in ("http", "https")]
        if len(tabs) < 2:
            self.status_bar.showMessage("Open a few web pages to organize.", 5000)
            return
        from browser.agents.providers.assistant_choice import ensure

        # Quick jobs use your sidebar agent (Settings → Agents → Quick jobs).
        ensure(
            self,
            lambda _command: (
                not self._closing
                and self._present_dialog(OrganizeDialog(self, tabs), modal=False)
            ),
        )

    def start_errand(self, name):
        """New Tab's errands: the tabs to summarise, or a few questions in
        order (which page, then the rest) before your assistant starts."""
        if name == "tabs":
            self.compare_tabs(summarise=True)
            return None
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return None
        from browser.newtab.errands import ErrandDialog

        dialog = ErrandDialog(self, name, FILL_FORM)
        self._present_dialog(dialog, modal=False)
        return dialog

    def compare_tabs(self, summarise=False):
        """The text of the tabs you pick, in a message to your agent."""
        if self._closing or self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Agents are not available in {self._private_place()}.", 5000
            )
            return
        from browser.tabs.compare_tabs import CompareDialog

        pages = sum(t.url().scheme() in ("http", "https") for t in self.tabs)
        if pages < (1 if summarise else 2):
            self.status_bar.showMessage(
                "Open a web page first."
                if summarise
                else "Open two or more web pages to compare.",
                5000,
            )
            return
        self._present_dialog(
            CompareDialog(self, summarise=summarise is True), modal=False
        )
