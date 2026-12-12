"""The window's part for what agents do for you outside the chat: skills and
automations and their menus, the App Panel, history topics, Help me write,
the page menu's Ask Agent items and margin notes, watched pages and their
alerts, and turning agent features on and off."""

import logging

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QApplication, QMenu

from browser import webengine
from browser.i18n import fill, tr
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.window.tab import placeholder

logger = logging.getLogger(__name__)

# Ask Agent ▸ in the page menu: ready-made requests, in the person's words.
# Round 11 (ai): "from what you know about me" promised details Steed keeps
# nowhere; the agent said it had none. It asks for them, all at once.
FILL_FORM = (
    "Fill in the form on this page for me, with any details I gave you here. "
    "Ask me for the rest it needs in one message, and don't send the form: "
    "I'll check it first."
)


EXTRACT_SELECTION = "Pull the key facts out of this into a short table I can copy."


# For a selection: what people ask about a word or a passage (Fill a Form
# there was beside the point: design review). Each waits in the message box
# with the words quoted, as Extract This does.
EXPLAIN_SELECTION = "Explain this in plain words."


DEFINE_SELECTION = "What does this mean? A short definition, and how it's used here."


TRANSLATE_SELECTION = "Translate this into {language}."


MORE_LIKE_SELECTION = "Find a few more pages about this on the web, with their links."


# A selection this short (words) is a term to define.
DEFINE_WORDS = 4


EXTRACT_PAGE = (
    "Pull the main facts and figures on this page into a short table I can copy."
)


# After Steed starts: what its watches found while it was closed is told.
WHILE_CLOSED_MS = 3000


class AgentToolsPart:
    """Agents: skills, automations, help me write, margin notes, watches (a
    part of BrowserWindow)."""

    # ---------- Profile handling ----------
    def _fill_skills_menu(self):
        """Agents → Skills: one entry per skill, so each is in the palette."""
        menu = getattr(self, "skills_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        skills = self.profile_manager.registry.skills
        if not getattr(skills, "_menu_hooked", False):
            skills._menu_hooked = True
            skills.changed.connect(self._skills_changed)
        for skill in skills.list():
            action = menu.addAction(fill(tr("Skill: {name}"), name=skill["name"]))
            # By its id: its name is yours to change.
            action.setProperty("steed_command", "skill:" + skill["id"])
            action.triggered.connect(
                lambda _=False, identity=skill["id"]: self.run_skill(identity)
            )
        menu.addSeparator()
        menu.addAction(tr("Manage skills…")).triggered.connect(self.manage_skills)

    def _fill_automations_menu(self):
        menu = getattr(self, "automations_menu", None)
        if menu is None or getattr(self, "_closing", False):
            return
        menu.clear()
        automations = self.profile_manager.registry.automations
        if not getattr(automations, "_menu_hooked", False):
            automations._menu_hooked = True
            automations.changed.connect(self._automations_changed)
        for action in getattr(self, "_automation_shortcuts", ()):
            self.removeAction(action)
        self._automation_shortcuts = []
        profile = self.profile_manager.current_profile_name
        for item in automations.list():
            action = menu.addAction(
                fill(tr("Run automation: {name}"), name=item["name"])
            )
            action.setProperty("steed_command", "automation:" + item["id"])
            action.triggered.connect(
                lambda _=False, identity=item["id"]: automations.run(identity)
            )
            trigger = item["trigger"]
            if (
                trigger["kind"] == "shortcut"
                and not item["paused"]
                and item["profile"] == profile
            ):
                action.setShortcut(QKeySequence(trigger["keys"]))
                self.addAction(action)
                self._automation_shortcuts.append(action)
        if menu.actions():
            menu.addSeparator()
        else:
            placeholder(menu, tr("No automations yet"))
        menu.addAction(tr("Manage automations…")).triggered.connect(
            self.manage_automations
        )

    def _automations_changed(self):
        from browser.window.browser_window import BrowserWindow

        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window._fill_automations_menu()

    def manage_automations(self):
        """Agents → Automations: a steed:automations tab."""
        return self._open_management("automations")

    def _skills_changed(self):
        from browser.window.browser_window import BrowserWindow

        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window._fill_skills_menu()
                if window.agent_sidebar is not None:
                    window.agent_sidebar._publish()

    def manage_your_pages(self):
        """View → Your Pages: a steed:pages tab."""
        return self._open_management("pages")

    def manage_packs(self):
        """View → Packs: a steed:packs tab."""
        return self._open_management("packs")

    def manage_skills(self):
        """Agents → Skills → Manage Skills: a steed:skills tab."""
        return self._open_management("skills")

    def run_skill(self, skill_id, tabs=(), extra=""):
        """Run a skill: its saved steps first (by Steed, no model), then the
        ask, with this page if the skill looks at it, in the agent chat."""
        from browser.automation.skills import message

        if self.profile_manager.is_private():
            self.status_bar.showMessage(
                f"Skills are not available in {self._private_place()}.", 5000
            )
            return
        skill = self.profile_manager.registry.skills.get(skill_id)
        if skill is None:
            return
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        state = {"page": None, "read": [], "stopped": None, "waiting": 0}

        def deliver():
            if state["waiting"]:
                return
            text = message(skill, state["page"], state["read"], state["stopped"])
            if extra:  # From an automation: what its earlier steps found.
                text += "\n\n[From the automation]\n" + extra[:6000]
            self.agent_message(text, send=True)

        if (
            skill["context"] == "page"
            and tab is not None
            and tab.url().scheme() in ("http", "https", "file")
        ):
            state["waiting"] += 1

            about = (tab.title(), tab.url().toString())

            def read(text):
                # None: the tab did not answer in time, and the ask says so
                # (as it does when the page gave no text).
                body = UNREAD if text is None else " ".join(text.split())[:5000]
                body = body or NO_TEXT
                state["page"] = (*about, body)
                state["waiting"] -= 1
                deliver()

            from browser.reading.page_text import NO_TEXT, UNREAD, read_tab_text

            read_tab_text(tab, self.config, read)
        if skill.get("steps"):
            from browser.automation.routine_steps import StepRunner

            state["waiting"] += 1
            runner = StepRunner(
                self.profile_manager.current_profile, skill["steps"], self
            )

            def stepped(pages, stopped):
                state["read"] = [
                    (title, url, " ".join(text.split())[:3000])
                    for title, url, text in pages
                ]
                state["stopped"] = stopped
                runner.deleteLater()
                state["waiting"] -= 1
                deliver()

            runner.finished.connect(stepped)
            runner.start()
        deliver()

    def _ensure_app_panel(self):
        if self.app_panel is None:
            from browser.custom.app_panel import AppPanelDock

            self.app_panel = AppPanelDock(self)
            self.addDockWidget(self._sidebar_dock_area(), self.app_panel)
            self.app_panel.visibilityChanged.connect(self.app_panel_action.setChecked)
        return self.app_panel

    def _toggle_app_panel(self, visible):
        if self._closing:
            return
        if visible:
            panel = self._ensure_app_panel()
            panel.refresh()
            panel.show()
            panel.raise_()
        elif self.app_panel is not None:
            self.app_panel.hide()

    def _show_panel_app(self, identity):
        """Open a panel app in this window's App Panel."""
        if not self._closing:
            self._ensure_app_panel().show_app(identity)

    def _toggle_data_panels(self, visible):
        if self._closing or self.profile_manager.is_private():
            self.data_panels_action.setChecked(False)
            return
        if self.data_panels_dock is None and visible:
            from browser.agents.panels.data_panels_ui import DataPanelDock

            self.data_panels_dock = DataPanelDock(
                self.profile_manager.registry.tasks, self
            )
            self.addDockWidget(self._sidebar_dock_area(), self.data_panels_dock)
            self.data_panels_dock.visibilityChanged.connect(
                self.data_panels_action.setChecked
            )
            if (
                self.agent_sidebar is not None
                and self.agent_tab is None
                and not self.agent_sidebar.isFloating()
                and self.dockWidgetArea(self.agent_sidebar)
                == self.dockWidgetArea(self.data_panels_dock)
            ):
                self.tabifyDockWidget(self.agent_sidebar, self.data_panels_dock)
        if self.data_panels_dock is not None:
            self.data_panels_dock.refresh()
            self.data_panels_dock.setVisible(visible)
            if visible:
                self.data_panels_dock.raise_()

    def history_topics(self):
        """Your past week grouped into topics by your assistant, on request."""
        from browser.history.history_topics import HistoryTopicsDialog

        if self.profile_manager.is_private():
            self.status_bar.showMessage(f"Not in {self._private_place()}.", 4000)
            return
        from browser.agents.providers.assistant_choice import ensure

        def chosen(command):
            if self._closing:
                return
            if command is None:
                self.status_bar.showMessage(
                    "Add an assistant first (Agents → Add an assistant…).", 6000
                )
                return
            self._present_dialog(HistoryTopicsDialog(self, command), modal=False)

        ensure(self, chosen)

    def find_in_history(self):
        """Describe a page you saw; your assistant picks it out of history."""
        if self.profile_manager.is_private():
            self.status_bar.showMessage(f"Not in {self._private_place()}.", 4000)
            return
        from browser.agents.providers.assistant_choice import ensure
        from browser.history.history_find import FindInHistoryDialog

        if self.config.get("find_page_with", "assistant") == "embeddings":
            self._present_dialog(FindInHistoryDialog(self, None), modal=False)
            return

        def chosen(command):
            if self._closing:
                return
            # Without an assistant it still opens: it looks in pages you read
            # on this computer, or by meaning with your embeddings service,
            # and says how to add an assistant.
            self._present_dialog(FindInHistoryDialog(self, command), modal=False)

        ensure(self, chosen)

    def help_me_write(self, tab):
        """Your assistant rewrites the focused text field, shown first."""
        from browser.agents.providers.assistant_choice import ensure

        ensure(
            self,
            lambda command: (
                not self._closing
                and tab in self.tabs
                and self._help_me_write_with(tab, command)
            ),
        )

    def _help_me_write_with(self, tab, command):
        from browser.page_tools.writing_help import READ_FIELD, WritingHelpDialog

        if command is None:
            self.status_bar.showMessage(
                "Add an assistant first (Agents → Add an assistant…).", 6000
            )
            return

        def read(field):
            if not isinstance(field, dict) or tab not in self.tabs:
                return
            if field.get("error") == "sensitive":
                self.status_bar.showMessage(
                    "Password and card fields are yours to write.", 5000
                )
                return
            if "text" not in field:
                self.status_bar.showMessage("Click into a text field first.", 5000)
                return
            self._present_dialog(
                WritingHelpDialog(self, tab, field, command), modal=False
            )

        webengine.run_script(tab.page(), READ_FIELD, read, world=webengine.STEED_WORLD)

    def _add_ask_agent_item(self, menu, tab, request):
        """Ask Agent ▸ in the page menu: about the selection, link or page,
        its errands, automations and Watch, together under one entry after
        the browser's usual items (they had crowded those out: round 9)."""
        from browser.config import agent_features

        if self.profile_manager.is_private():
            return
        if not agent_features(self.config):
            return
        editable = getattr(request, "isContentEditable", None)
        if editable is not None and editable():
            first = menu.actions()[0] if menu.actions() else None
            write = QAction(tr("Help me write…"), menu)
            write.triggered.connect(lambda: self.help_me_write(tab))
            menu.insertAction(first, write)
        selection = (request.selectedText() or "").strip() if request else ""
        # A drag that stopped inside a word quotes the whole word: the page
        # says what the selection's ends cut off, by the time the menu is used.
        from browser.reading.page_text import WHOLE_WORDS, whole_words

        around = []
        if selection:
            webengine.run_script(
                tab.page(), WHOLE_WORDS, around.append, world=webengine.STEED_WORLD
            )

        def selected():
            return whole_words(selection, around[0] if around else None)

        link = request.linkUrl() if request else QUrl()
        if selection:
            label, kind, value = tr("About selection"), "selection", selection
        elif link.isValid() and link.scheme() in ("http", "https"):
            label, kind, value = tr("About this link"), "link", link.toString()
        else:
            label, kind, value = tr("About this page"), "page", ""
        # The agent's items come after the ordinary ones (Back, Reload, Save…),
        # just before View Page Source and Inspect (found by what they do).
        developer = [
            webengine.menu_action(tab.page(), name)
            for name in ("view_source", "inspect_element")
        ]
        first = next((a for a in menu.actions() if a in developer), None)
        if first is not None:
            index = menu.actions().index(first)
            if index and menu.actions()[index - 1].isSeparator():
                first = menu.actions()[index - 1]
        menu.insertSeparator(first)
        agent = QMenu(tr("Ask agent"), menu)
        action = agent.addAction(label)
        action.setStatusTip(
            tr("Opens your agent's chat with this attached, for your question")
        )
        action.triggered.connect(
            lambda: self.ask_agent(
                tab, **{kind: selected() if kind == "selection" else value}
            )
        )
        menu.insertMenu(first, agent)
        web = tab.url().scheme() in ("http", "https")
        in_field = editable is not None and editable()
        if selection and not in_field:
            # About a word or a passage: explain it, define a term, translate
            # it, find more like it.
            def ask(question, label=None):
                if label is None:
                    return lambda: self.ask_agent(
                        tab, selection=selected(), question=question
                    )
                # Answered beside the words (a margin note), where the page
                # can show one and the setting says so.
                return lambda: self.answer_beside(tab, selected(), question, label)

            agent.addAction(tr("Explain"), ask(EXPLAIN_SELECTION, tr("Explain")))
            if len(selection.split()) <= DEFINE_WORDS:
                agent.addAction(tr("Define"), ask(DEFINE_SELECTION, tr("Define")))
            from PyQt6.QtCore import QLocale

            from browser.reading.page_translation import target_language

            code = target_language(self.config)
            language = QLocale.languageToString(
                QLocale(code.replace("-", "_")).language()
            )
            into = fill(tr("Translate into {language}"), language=language)
            agent.addAction(
                into, ask(TRANSLATE_SELECTION.format(language=language), into)
            )
            if web:
                agent.addAction(tr("Find more like this"), ask(MORE_LIKE_SELECTION))
        if web:
            if not selection or in_field:
                agent.addAction(
                    tr("Fill this form")
                    if in_field
                    else tr("Fill a form on this page"),
                    lambda: self.ask_agent(tab, question=FILL_FORM),
                )
            # Like About This Page, its ask waits in the message box: you
            # may say what to pull out before it goes.
            agent.addAction(
                tr("Extract this"),
                lambda: self.ask_agent(
                    tab,
                    selection=selected() if selection else "",
                    question=EXTRACT_SELECTION if selection else EXTRACT_PAGE,
                ),
            )
            others = [
                t
                for t in self.tabs
                if t is not tab and t.url().scheme() in ("http", "https")
            ]
            if others and not selection:
                agent.addAction(tr("Compare with other tabs…"), self.compare_tabs)
        on_page = self.profile_manager.registry.automations.for_trigger(
            "page", self.profile_manager.current_profile_name
        )
        if on_page and tab.url().scheme() in ("http", "https"):
            runs = QMenu(tr("Run automation"), agent)
            for item in on_page:
                runs.addAction(item["name"]).triggered.connect(
                    lambda _=False, identity=item["id"]: self.run_automation_on_page(
                        tab, identity
                    )
                )
            agent.addMenu(runs)
        if tab.url().scheme() in ("http", "https"):
            agent.addSeparator()
            watch = QAction(
                tr("Watch this…") if selection else tr("Watch this page…"),
                agent,
            )
            watch.setStatusTip(
                tr(
                    "Steed checks the part you selected in the background and "
                    "tells you when it changes"
                )
                if selection
                else tr(
                    "Steed checks this page in the background and tells you "
                    "when it changes"
                )
            )
            watch.triggered.connect(lambda: self.watch_page(tab))
            agent.addAction(watch)

    @property
    def margin_notes(self):
        """This window's margin notes (browser/reading/margin_notes.py)."""
        notes = self.__dict__.get("_margin_notes")
        if notes is None:
            from browser.reading.margin_notes import MarginNotes

            notes = self._margin_notes = MarginNotes(self)
        return notes

    def answer_beside(self, tab, words, question, label):
        """Explain, Define, Translate: the answer as a note beside the words
        where the page can show one (and Settings → Agents says so), else in
        the sidebar, as Ask Agent's questions always went."""
        if self._closing or self.profile_manager.is_private():
            return
        if not self.margin_notes.ask(tab, words, question, label):
            self.ask_agent(tab, selection=words, question=question)

    def keep_note_in_chat(self, tab, note):
        """A margin note kept (Keep in chat): its question and answer in a
        chat about the page, in the sidebar, to carry on there. True once
        kept."""
        from browser.reading.page_text import quoted_selection

        about = tab.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
        task = self.agent_message("", about=about)
        keep = getattr(self.agent_sidebar, "keep_exchange", None)
        if task is None or keep is None:
            return False
        title = (note.title or tab.title() or "").strip()
        short = title if len(title) <= 60 else title[:59].rstrip() + "…"
        words, _ = quoted_selection(note.words)
        quoted = "\n".join("> " + line for line in words.splitlines())
        head = f"From “{short}”:" if short else "On the page:"
        return keep(
            task, f"{head}\n{quoted}\n\n{note.question}", note.answer, note.agent
        )

    def run_automation_on_page(self, tab, automation_id):
        """An automation started from the page menu: the page is its {last}."""
        if self._closing or self.profile_manager.is_private():
            return
        automations = self.profile_manager.registry.automations

        def read(text):
            if sip.isdeleted(tab) or self._closing:
                return
            body = " ".join(text.split())[:15000] if isinstance(text, str) else ""
            url = tab.url().toString()
            if automations.run(
                automation_id, start=f"### {tab.title() or url}\n{url}\n\n{body}"
            ):
                self.status_bar.showMessage(
                    "Running the automation on this page…", 4000
                )

        webengine.run_script(
            tab.page(),
            "document.body ? document.body.innerText : ''",
            read,
            world=webengine.STEED_WORLD,
        )

    def watch_page(self, tab):
        """Keep an eye on this page (or the selected part) for you."""
        from browser.watches.watches import SELECTION_PATH

        if self._closing or self.profile_manager.is_private():
            return
        if tab not in self.tabs or tab.url().scheme() not in ("http", "https"):
            return

        def located(found):
            if sip.isdeleted(tab) or self._closing:
                return
            from browser.watches.watch_dialog import WatchDialog

            part = found if isinstance(found, dict) else None
            text = part["text"] if part else None

            def page_text(value):
                if sip.isdeleted(tab) or self._closing:
                    return
                dialog = WatchDialog(
                    self.profile_manager.registry.watches,
                    tab.url().toString(),
                    self.profile_manager.current_profile_name,
                    tab.title(),
                    part["selector"] if part else None,
                    value if isinstance(value, str) else "",
                    selected=text,
                    parent=self,
                )

                def watched(watch):
                    from browser.agents.providers.assistant_choice import ensure
                    from browser.desktop.notifications import show_toast
                    from browser.watches.background_watches import mode
                    from browser.watches.watches import INTERVAL_LABELS

                    every = INTERVAL_LABELS.get(watch["every"], "").lower()
                    asked = watch["instruction"]
                    when = (
                        "while it's open"
                        if mode(self.config) == "off"
                        else "even while it's closed"
                    )
                    show_toast(
                        self,
                        f"Watching {watch['title'][:80]}",
                        f"Steed looks {every} {when} and tells you "
                        + (f"“{asked[:80]}”." if asked else "about any change.")
                        + " Click to see your watches.",
                        lambda: self._new_tab(url="steed:watches", return_tab=True),
                    )
                    # Watches ask the helper in the background: settle who, now.
                    ensure(self, lambda _command: None)

                dialog.watched.connect(watched)
                self._present_dialog(dialog, modal=False)

            if text is not None:
                page_text(text)
            else:
                webengine.run_script(
                    tab.page(),
                    "document.body ? document.body.innerText : ''",
                    page_text,
                    world=webengine.STEED_WORLD,
                )

        webengine.run_script(
            tab.page(), SELECTION_PATH, located, world=webengine.STEED_WORLD
        )

    def _watch_alerts(self):
        """One desktop notification per watch that fires, for all windows."""
        from browser.window.browser_window import last_used_window

        registry = self.profile_manager.registry
        if getattr(registry, "_watch_notifier", None) is not None:
            return
        from browser.desktop.notifications import notifications_for

        notifier = registry._watch_notifier = notifications_for(registry)

        def window_for(watch):
            return last_used_window(registry)

        def act(watch, summary):
            from browser.watches.watches import then_prompt

            window = window_for(watch)
            if window is not None:
                window.agent_message(then_prompt(watch, summary), send=True)
                window.raise_()
                window.activateWindow()

        def fired(watch, summary):
            def open_it():
                window = window_for(watch)
                if window is not None:
                    window._new_tab(url=watch["url"])
                    window.raise_()
                    window.activateWindow()

            if watch.get("while_closed"):
                # Found while Steed was closed, and told on the desktop then:
                # what waits for you now is its Then….
                if not watch.get("then"):
                    return
                summary = f"While Steed was closed: {summary}"
            if not watch.get("then"):
                notifier.notify(watch["title"], summary, on_click=open_it)
            elif watch.get("then_mode") == "now":
                act(watch, summary)
                notifier.notify(
                    watch["title"],
                    f"{summary} Your agent is on it: {watch['then']}",
                    on_click=open_it,
                )
            else:
                notifier.notify(
                    watch["title"],
                    f"{summary} Click to have your agent start on: {watch['then']}",
                    on_click=lambda: act(watch, summary),
                )

        registry.watches.fired.connect(fired)

        def found_while_closed(tries=5):
            """What the checks while Steed was closed found, once a window is
            up: each watch's Then… and automations as if it fired now, and a
            note of what changed (click: your watches)."""
            window = window_for(None)
            if window is None:
                if tries:
                    QTimer.singleShot(2000, lambda: found_while_closed(tries - 1))
                return
            fires = registry.watches.closed_fires()
            if not fires:
                return
            getattr(registry, "automations", None)  # Its watch triggers hear too.
            for watch, summary, _when in fires:
                registry.watches.fired.emit({**watch, "while_closed": True}, summary)
            from browser.desktop.notifications import settings, show_toast

            if settings(registry.config)[0] == "off":
                return
            if len(fires) == 1:
                watch, summary, _when = fires[0]
                said = f"{watch['title']}: {summary}"
            else:
                titles = [watch["title"] for watch, *_ in fires]
                more = f" and {len(titles) - 3} more" if len(titles) > 3 else ""
                said = f"{len(titles)} watches changed: {', '.join(titles[:3])}{more}."
            show_toast(
                window,
                "While Steed was closed",
                f"{said} Click to see your watches.",
                lambda: window._new_tab(url="steed:watches", return_tab=True),
            )

        QTimer.singleShot(WHILE_CLOSED_MS, found_while_closed)

        def signed_out(watch):
            def open_it():
                window = window_for(watch)
                if window is not None:
                    window._new_tab(url=watch["url"])
                    window.raise_()
                    window.activateWindow()

            notifier.notify(
                f"Sign in again to keep watching {watch['title']}",
                "The page now asks you to sign in. Steed keeps looking and picks "
                "up where it left off once you do.",
                on_click=open_it,
                kind="needs_me",
            )

        registry.watches.signed_out.connect(signed_out)

        def added(_watch):
            # The first watch: keep checking while Steed is closed? Asked
            # once, after the watch is saved (its form or an agent's).
            from browser.watches import keep_checking

            if keep_checking.should_ask(registry.config):
                window = window_for(None)
                if window is not None:
                    registry.config.set("watch_background_asked", True)
                    QTimer.singleShot(
                        0, lambda: keep_checking.ask(window, registry.config)
                    )

        registry.watches.added.connect(added)
        # As Steed starts: the timer (when on) still runs this checkout.
        from browser.watches import background_watches

        try:
            background_watches.refresh(registry.config)
        except (OSError, ValueError) as error:
            logger.warning("Could not update the watch timer: %s", error)

        def routine_ran(routine, text):
            window = window_for(routine)
            if window is None:
                return
            if window.agent_message(text, send=True, new_chat=True) is None:
                notifier.notify(
                    f"Routine “{routine['name']}” could not start",
                    "No agent is set up. Choose Agents → Add an assistant…",
                    kind="needs_me",
                )
                return
            notifier.notify(
                f"Routine “{routine['name']}” is running",
                "Your agent's answer will be in the agent sidebar.",
                on_click=lambda: (window.raise_(), window.activateWindow()),
            )

        registry.routines.ran.connect(routine_ran)

        automations = registry.automations

        def automation_chat(automation, text):
            window = window_for(automation)
            if window is None:
                return
            if window.agent_message(text, send=True, new_chat=True) is None:
                # As routines said before they ran as automations.
                notifier.notify(
                    f"Automation “{automation['name']}” could not start a chat",
                    "No agent is set up. Choose Agents → Add an assistant…",
                    kind="needs_me",
                )
                return
            notifier.notify(
                f"Automation “{automation['name']}” started a chat",
                "Your agent's answer will be in the agent sidebar.",
            )

        def automation_skill(automation, skill, text):
            window = window_for(automation)
            found = registry.skills.get(skill) or registry.skills.find(skill)
            if window is not None and found is not None:
                window.run_skill(found["id"], extra=text)

        def automation_open(url):
            window = window_for(None)
            if window is not None:
                window._new_tab(url=url)

        automations.chat.connect(automation_chat)
        automations.skill.connect(automation_skill)

        def automation_notified(automation, title, text):
            # A long result shows its start; clicking shows all of it.
            from browser.automation.automations import notification_body

            def show_all():
                window = window_for(automation)
                if window is not None:
                    from browser.automation.automations_dialog import show_history

                    window.showNormal()
                    window.raise_()
                    window.activateWindow()
                    show_history(window, automation["id"])

            notifier.notify(title, notification_body(text), on_click=show_all)

        automations.notified.connect(automation_notified)
        automations.open_page.connect(automation_open)

        def automation_needs_you(automation, url):
            # A page its reading step left out: what it gives on says Steed
            # told you (routines.SIGNED_OUT).
            def open_it():
                window = window_for(automation)
                if window is not None:
                    window._new_tab(url=url)
                    window.raise_()
                    window.activateWindow()

            notifier.notify(
                f"Automation “{automation['name']}” needs you to sign in",
                f"{QUrl(url).host()} asks you to sign in, so this run goes on "
                "without it. Sign in and the next run will read it.",
                on_click=open_it,
                kind="needs_me",
            )

        automations.needs_you.connect(automation_needs_you)

        def routine_needs_you(routine, url):
            def open_it():
                window = window_for(routine)
                if window is not None:
                    window._new_tab(url=url)
                    window.raise_()
                    window.activateWindow()

            notifier.notify(
                f"Routine “{routine['name']}” needs you to sign in",
                f"{QUrl(url).host()} asks you to sign in, so your agent gets the "
                "rest without it. Sign in and the next run will read it.",
                on_click=open_it,
                kind="needs_me",
            )

        registry.routines.needs_you.connect(routine_needs_you)

        def routine_noticed(routine, summary):
            notifier.notify(f"Routine “{routine['name']}”: something changed", summary)

        registry.routines.noticed.connect(routine_noticed)

    def agent_features_turned(self, on, also=None):
        """Settings → Agents → Agent features, switched: off pauses the
        watches and automations that use an agent, and offers to pause the
        others too (also: already answered, in Settings' own question); on
        resumes what it paused."""
        from browser.agents.providers import agent_switch

        registry = self.profile_manager.registry
        if on:
            count = agent_switch.resume(registry)
            if count:
                self.status_bar.showMessage(
                    f"Resumed {count} watch{'es' if count != 1 else ''} and "
                    "automations paused with agent features.",
                    6000,
                )
            return
        agent, others = agent_switch.running(registry)
        agent_switch.pause(registry, agent)
        if others and (
            also if also is not None else self._ask_also_pause(len(agent), others)
        ):
            agent_switch.pause(registry, others)

    def _ask_also_pause(self, paused, others):
        """Some watches or automations keep running without an agent: pause
        them too? True for Also pause these."""
        names = ", ".join(f"“{name[:60]}”" for _, _, name in others[:5]) + (
            f" and {len(others) - 5} more" if len(others) > 5 else ""
        )
        box = QMessageBox(self)
        box.setWindowTitle("Agent features are off")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            (
                f"{paused} watch or automation that uses an agent is paused until "
                "you turn agent features back on. "
                if paused == 1
                else f"{paused} watches and automations that use an agent are "
                "paused until you turn agent features back on. "
                if paused
                else ""
            )
            + f"{len(others)} don't use an agent and keep running: {names}."
        )
        also = box.addButton(
            f"Also pause these ({len(others)})", QMessageBox.ButtonRole.AcceptRole
        )
        keep = box.addButton("Keep them running", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        return clicked is also

    def _apply_agent_features(self):
        """Settings → Agents → Agent features. Off, Steed is a plain browser:
        no Agents menu, no Organize or Compare Tabs with Agent, no Ask Agent
        in the page menu, no New Tab errands or "@" questions, and no agent
        sidebar (Ctrl+Shift+A). Chats, watches and automations are kept."""
        from browser.config import agent_features

        shown = agent_features(self.config)
        menu = getattr(self, "_layout_menus", {}).get("agents")
        if menu is not None:
            menu.menuAction().setVisible(shown)
        for action in (*self._agent_tab_actions, self.agent_sidebar_action):
            action.setVisible(shown)
        sidebar = getattr(self, "agent_sidebar", None)
        if not shown and sidebar is not None and sidebar.isVisible():
            self._toggle_agent_sidebar(False)
        self.address_bar.ask_agents = shown
