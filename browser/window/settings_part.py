"""The window's part for settings and Steed's management pages: opening
Settings and its sections, the workspace that shows them in a tab, dialogs
presented as pages, and applying changed settings."""

import sqlite3
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QDialog, QLabel, QVBoxLayout

from browser import webengine
from browser.incognito import mode as incognito_mode
from browser.newtab.start_pages import NEW_TAB, your_page_name
from browser.settings.settings_dialog import SettingsDialog
from browser.surfaces.prompts import MessageBox as QMessageBox


class SettingsPart:
    """Settings and management pages, the embedded workspace (a part of
    BrowserWindow)."""

    def _open_settings(self, section="general", *, intent="", _dialog_only=False):
        """Settings in its tab, from every menu (New Tab's ☰ and right-click
        menus too: one way everywhere, everyday review, round 10)."""
        if self._closing:
            return
        if not _dialog_only:
            self._new_tab(url="steed:settings")
            if self.settings_dialog is not None:
                self.settings_dialog.open_section(
                    section if isinstance(section, str) else "general", intent=intent
                )
            return self.settings_dialog
        if self.settings_dialog is None:
            try:
                dialog = SettingsDialog(
                    self.config,
                    self,
                    self.profile_manager.current_profile.httpUserAgent(),
                )
            except (OSError, ValueError, RuntimeError):
                QMessageBox.warning(
                    self, "Settings", "The settings workspace could not be opened."
                )
                return
            self.settings_dialog = dialog
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.applied.connect(self._settings_applied)
            dialog.finished.connect(lambda: setattr(self, "settings_dialog", None))
            dialog.finished.connect(lambda: self._workspace_finished(dialog))
        self.settings_dialog.open_section(
            section if isinstance(section, str) else "general", intent=intent
        )
        if _dialog_only:
            return self.settings_dialog

    def _open_page_style(self, section=None):
        """Style, in its tab from every menu; section: a part of it to open
        at ("layout")."""
        tab = self._new_tab(url="steed:style", return_tab=True)
        self._show_section(tab, section)
        return tab

    def _show_section(self, tab, section):
        """Show a part of Steed's page in tab (Style's Layout, Settings →
        Everything)."""
        if not section or tab is None:
            return
        if tab.workspace_name == "settings" and self.settings_dialog is not None:
            self.settings_dialog.open_section(section)
        elif tab.workspace_name == "style" and hasattr(
            tab.workspace_controller, "show_section"
        ):
            tab.workspace_controller.show_section(section)

    def _missing_steed_page(self, url):
        """url shows Steed's page for a steed:name that isn't one."""
        name = your_page_name(url)
        return (
            name is not None
            and self.profile_manager.registry.start_pages.your_page(
                self.profile_manager.current_profile_name, name
            )
            is None
        )

    def _present_dialog(self, dialog, *, modal=True, force_html=False):
        from browser.surfaces.html_dialog import HtmlDialog, HtmlPresentation

        if modal and webengine.answering():
            # Inside a page script's answer the engine runs nothing else, so
            # a modal dialog's own page would never load: it shows natively
            # (webengine.answering), and can always be answered.
            if isinstance(dialog, HtmlPresentation):
                return super(HtmlPresentation, dialog).exec()
            return dialog.exec()
        host = getattr(dialog, "_html_host", None)
        aside = []
        if host is None or sip.isdeleted(host) or host.closed:
            host = HtmlDialog(dialog, self, anchor=self._menu_anchor)
            dialog._html_host = host
            aside = self._step_aside(host)
            self._html_dialogs.append(host)
            host.finished.connect(
                lambda _: (
                    self._html_dialogs.remove(host)
                    if host in self._html_dialogs
                    else None
                )
            )
            host.finished.connect(host.deleteLater)
        if modal:
            try:
                return host.exec()
            finally:
                self._step_back(aside)
        if aside:
            host.finished.connect(lambda _: self._step_back(aside))
        # An agent's question that comes by itself (agent_asked) shows beside
        # your page without taking the window or the keyboard from what you
        # are doing, unless you are in its chat; a click on it gives it the
        # keyboard (round 22).
        host.quiet = bool(getattr(dialog, "agent_asked", False)) and not (
            self._in_agent_chat()
        )
        if host.quiet:
            host.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        host.hold_window()
        host.show()
        host.raise_()
        if not host.quiet:
            host.activateWindow()
        return host

    def _in_agent_chat(self):
        """Whether you are in this window's agent chat (the sidebar or the
        chats' tab), the keyboard there."""
        from PyQt6.QtWidgets import QApplication

        sidebar = getattr(self, "agent_sidebar", None)
        focus = QApplication.focusWidget()
        return (
            sidebar is not None
            and not sip.isdeleted(sidebar)
            and focus is not None
            and self.isActiveWindow()
            and (focus is sidebar or sidebar.isAncestorOf(focus))
        )

    def _step_aside(self, host):
        """Dialogs that step aside for one opened over them (Manage
        extensions: steps_aside) hide until it closes: a shorter one opened
        at the same top left their lower half showing beneath, with a second
        set of buttons that did nothing (round 20 and 21's walks)."""
        found = [
            other
            for other in self._html_dialogs
            if other is not host
            and not sip.isdeleted(other)
            and not other.closed
            and other.isWindow()
            and other.isVisible()
            and getattr(other.source, "steps_aside", False)
        ]
        for other in found:
            other.hide()
        return found

    def _step_back(self, hosts):
        """Those that stepped aside come back once the one over them closed."""
        if self._closing or sip.isdeleted(self):
            return
        for other in hosts:
            if not sip.isdeleted(other) and not other.closed:
                other.show()
                other.raise_()
                other.activateWindow()

    def _open_management(self, name):
        """One of Steed's pages (Downloads, History…) in its tab, as Ctrl+J
        opens Downloads, from every menu: from New Tab's ☰ Downloads was a
        popup over the page and from the toolbar a tab (everyday review,
        round 10)."""
        from browser.surfaces.management_pages import PAGES

        if self._closing or name not in PAGES:
            return
        return self._new_tab(url="steed:" + name, return_tab=True)

    def _embed_workspace(self, tab, name):
        if name == "settings":
            # Back to Settings (from a page it opened in its tab, or a website
            # it was left for) finds it at the section you left; opened
            # afresh, _open_settings says where.
            section = (
                getattr(self.settings_dialog, "_section", None)
                or tab.steed_sections.get("settings")
                or "general"
            )
            controller = self._open_settings(section, _dialog_only=True)
            if controller is None:
                return
            controller.hide()
            panel = controller.surface
        elif name == "style":
            from browser.look.style_page import StylePage

            # At the part it was at (Layout), coming back to it.
            controller = panel = StylePage(self, tab.steed_sections.get("style"))
        elif name == "memory":
            from browser.engine.memory_page import MemoryPage

            controller = panel = MemoryPage(self)
        elif name == "userscripts":
            from browser.custom.user_scripts_page import UserScriptsPage

            controller = panel = UserScriptsPage(self)
        elif name == "features":
            from browser.engine.features_page import FeaturesPage

            controller = panel = FeaturesPage(self)
        elif name == "access":
            from browser.agents.access.access_page import AccessPage

            controller = panel = AccessPage(self)
        elif name == "passwords":
            from browser.passwords.passwords_page import PasswordsPage

            controller = panel = PasswordsPage(self)
        elif name == "apps":
            from browser.custom.apps_page import AppsPage

            controller = panel = AppsPage(self)
        elif name == "config":
            from browser.settings.config_page import ConfigPage

            controller = panel = ConfigPage(self)
        else:
            from browser.surfaces.html_dialog import HtmlDialog, HtmlSettingsDialog
            from browser.surfaces.management_pages import (
                controller as create_controller,
            )

            try:
                source = create_controller(self, name, tab.agent_source)
            except (ValueError, OSError, sqlite3.Error) as error:
                source = HtmlSettingsDialog(self)
                source.page_unavailable = True
                source.setWindowTitle("Page unavailable")
                label = QLabel(str(error))
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                QVBoxLayout(source).addWidget(label)
            source.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            controller = panel = HtmlDialog(source, self, workspace=name)
            source._html_host = controller
            controller.finished.connect(lambda _: self._workspace_finished(controller))
        tab.workspace_name = name
        tab.workspace_controller = controller
        tab.native_panel = panel
        self._steed_page_took_over(tab)
        from browser.surfaces.html_surface import HtmlSurface

        surface = getattr(controller, "surface", None)
        from browser.surfaces.management_pages import PLACES

        if (
            name != "settings"
            and isinstance(surface, HtmlSurface)
            # History, Downloads and Bookmarks are places of their own: the
            # link only where it leads back (shown in the Settings tab).
            and (name not in PLACES or getattr(tab, "workspace_back", None))
        ):
            # Every Steed page is in Settings: a plain way back into it.
            surface.settings_requested.connect(
                lambda tab=tab: self._settings_from_page(tab)
            )
            surface.show_settings_link()
        panel.setParent(tab)
        panel.setGeometry(tab.rect())
        panel.show()
        panel.raise_()
        from browser.surfaces.management_pages import page_title

        self.tab_bar.set_tab_title(self.tabs.index(tab), page_title(name))
        # Its icon is Steed's own for this page.
        self.tab_bar.set_tab_state(self.tabs.index(tab), url="steed:" + name)
        self.address_bar.set_url("steed:" + name)
        self._update_page_actions()
        self._update_zoom()
        self._update_loading_indicator()
        self._update_history_buttons()
        from browser.engine import page_sleep

        # The empty page under it goes once it has loaded (a web page that
        # Back returns to stays).
        page_sleep.release_under(self, tab)

    def _settings_from_page(self, tab):
        """A Steed page's Settings link: Settings at the section that lists
        the page, in the Settings tab if there is one, else here in place of
        the page (Back returns to it)."""
        from browser.surfaces.management_pages import SETTINGS_SECTIONS

        if self._closing or tab not in self.tabs or not tab.workspace_name:
            return
        section = SETTINGS_SECTIONS.get(tab.workspace_name, "everything")
        home = self._settings_tab() or tab
        if home is not tab:
            self._switch_tab(self.tabs.index(home))
        self._show_workspace_in(home, "settings")
        if self.settings_dialog is not None:
            self.settings_dialog.open_section(section)
        self._focus_tab_content(home, field=True)

    def _detach_workspace(self, tab, keep_page=True):
        """keep_page: the tab's own page is needed again (False when another
        of Steed's pages takes this one's place, or the tab closes)."""
        controller = tab.workspace_controller
        name = tab.workspace_name
        if name is None:
            return
        if keep_page:
            from browser.engine import page_sleep

            page_sleep.keep_under(tab)
        if self.find_bar._page is controller.surface.page:
            self.find_bar.set_page(None)
        section = self._steed_section(tab)
        if section:
            # Where it was, for Back (or Reopen Closed Tab) to show it there.
            tab.steed_sections[name] = section
        tab.workspace_name = tab.workspace_controller = tab.native_panel = None
        if tab in self.tabs:
            self.tab_bar.set_tab_state(self.tabs.index(tab), url=tab.url().toString())
        if name == "settings":
            controller.layout().addWidget(controller.surface)
            controller.hide()
        else:
            controller.dispose()
            controller.hide()
            controller.deleteLater()

    def _settings_maybe_unused(self):
        """A tab closed, or left Steed's pages for a web page: Settings is
        kept for Back from a page shown in its tab (and, with its draft,
        across a profile switch), but once no tab leads back to it, it goes
        (hidden, it kept a page process of its own for the rest of the
        session)."""
        if self.settings_dialog is not None:
            QTimer.singleShot(0, self._drop_unused_settings)

    def _drop_unused_settings(self):
        dialog = self.settings_dialog
        if (
            dialog is None
            or self._closing
            or dialog.isVisible()
            or self._settings_tab() is not None
        ):
            return
        dialog.reject()  # Deleted on close; settings_dialog goes back to None.

    def _workspace_finished(self, controller):
        # closeEvent still needs the workspace address for its session snapshot.
        # The normal tab disposal detaches it after saving that snapshot.
        if self._closing:
            return
        from browser.surfaces.management_pages import SAVE_STAYS

        for tab in self.tabs:
            if tab.workspace_controller is controller:
                name = tab.workspace_name
                # Settings' own controller is the dialog: it has no source.
                source = getattr(controller, "source", None)
                saved = (
                    source is not None
                    and source.result() == QDialog.DialogCode.Accepted
                )
                return_to = tab.agent_source if name == "passwords" and saved else None
                self._detach_workspace(tab)
                if return_to in self.tabs:
                    self._switch_tab(self.tabs.index(return_to))
                token = uuid4().hex
                tab.workspace_exit_token = token
                if saved and name != "passwords":
                    # Save, or an action that opened nothing here (running a
                    # skill…), keeps the page, showing it as it is now; only
                    # Cancel and Close leave it.
                    def stay(tab=tab, token=token, name=name):
                        if (
                            not self._closing
                            and tab in self.tabs
                            and getattr(tab, "workspace_exit_token", None) == token
                        ):
                            tab.workspace_exit_token = None
                            self._embed_workspace(tab, name)
                            if name in SAVE_STAYS:
                                self.status_bar.showMessage("Saved.", 4000)

                    QTimer.singleShot(0, stay)
                    return

                def leave(tab=tab, token=token):
                    if (
                        not self._closing
                        and tab in self.tabs
                        and getattr(tab, "workspace_exit_token", None) == token
                    ):
                        back = list(getattr(tab, "workspace_back", ()))
                        if back:
                            # Shown in place of another of Steed's pages (from
                            # Settings): Close goes back there.
                            tab.workspace_exit_token = None
                            tab.workspace_back, tab.workspace_forward = back[:-1], []
                            self._embed_workspace(tab, back[-1])
                            self._focus_tab_content(tab, field=True)
                            self._schedule_tab_save()
                            return
                        self._navigate_tab_to_url(tab, NEW_TAB)

                QTimer.singleShot(0, leave)

    def _spellcheck_failed(self, why):
        if not self._closing and self.isActiveWindow():
            self.status_bar.showMessage(f"Spell check: {why}", 8000)

    def _spellcheck_ready(self, language):
        from browser.engine.spellcheck import LANGUAGES

        if not self._closing and self.isActiveWindow():
            self.status_bar.showMessage(
                f"Spell check is on ({LANGUAGES.get(language, language)}).", 5000
            )

    def _settings_applied(self):
        try:
            self.profile_manager.refresh_settings()
        except (OSError, RuntimeError, ValueError):
            QMessageBox.warning(
                self,
                "Settings saved",
                "Preferences were saved, but some engine settings could not be applied. Restart Steed to retry them.",
            )
        self.profile_manager.registry.settings_changed.emit()

    def _settings_changed(self):
        if not self._closing:
            from browser.engine import memory_modes
            from browser.surfaces.interface_mode import native

            self._memory = memory_modes.apply_process_policies(self.config)
            from browser.engine import page_unload

            page_unload.ENABLED = bool(self.config.get("save_before_closing", True))
            if self._palette is not None and self._palette.native != native():
                self._palette.dispose()
                self._palette.deleteLater()
                self._palette = None
            self._apply_memory_policies()
            self._refresh_address_sources()
            side = self.config.get("devtools_side", "right")
            if side != self.devtools.side:
                self.devtools.set_side(side)
            self.apply_dark_mode()
            registry = self.profile_manager.registry
            if self.config.get("spellcheck_language") or (
                getattr(registry, "_spellcheck", None) is not None
            ):
                spell = registry.spellcheck
                if not getattr(self, "_spell_hooked", False):
                    self._spell_hooked = True
                    spell.failed.connect(self._spellcheck_failed)
                    spell.ready.connect(self._spellcheck_ready)
                registry.apply_spellcheck()
            dark_pages = bool(self.config.get("dark_pages", False))
            for tab in self.tabs:
                webengine.set_options(tab.settings(), dark_pages=dark_pages)
            self._apply_agent_features()
            if incognito_mode(self.config) != getattr(self, "_incognito_mode", None):
                self._apply_incognito_mode()
            self._start_page_changed(self.profile_manager.current_profile_name)
