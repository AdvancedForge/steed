"""The window's part for Steed's start pages: New Tab, the start page, Welcome,
and New Tab's errands."""

import json
from time import monotonic
from urllib.parse import parse_qsl

from PyQt6 import sip
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWidgets import QFileDialog

from browser import webengine
from browser.i18n import tr
from browser.newtab.start_pages import NEW_TAB, WELCOME, action_page, page_name

# New Tab's errands (each asks its questions in a dialog of its own).
ERRANDS = ("price", "tabs", "form")


class NewTabPart:
    """The start page, New Tab and Welcome (a part of BrowserWindow)."""

    def _startup_page(self):
        home = self.config.get("home_page", NEW_TAB) or NEW_TAB
        if (
            not self.profile_manager.is_private()
            and home in (NEW_TAB, "steed::newtab", "steed://newtab/")
            and not self.config.get("welcome_completed", False)
        ):
            return WELCOME
        return home

    def _closed_tabs_shown(self, profile):
        """Whether a Steed page lists recently closed tabs (the classic New
        Tab's Recent section): only then does closing a tab change a page."""
        try:
            settings = self.profile_manager.registry.start_pages.state(profile)[
                "settings"
            ]
        except (OSError, ValueError):
            return False
        return settings.get("layout") != "simple" and "recent" in settings.get(
            "modules", []
        )

    def _start_page_changed(self, profile):
        if self._closing:
            return
        if profile != self.profile_manager.current_profile_name:
            if profile == self._bookmarks_profile():
                # Incognito shows and saves to its bookmarks: the bar and star.
                self._refresh_bookmarks_bar()
                self._refresh_address_sources()
            return
        self._refresh_address_sources()
        self._refresh_bookmarks_bar()
        self.apply_dark_mode()
        # A burst of changes (a photo, its colours, a style) reloads Steed's
        # pages once; pages that start loading after it are already current.

        self._steed_changed_at = monotonic()
        timer = getattr(self, "_steed_pages_timer", None)
        if timer is None:
            timer = self._steed_pages_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(self._reload_steed_pages)
        timer.start()

    def _reload_steed_pages(self):
        if self._closing:
            return
        for tab in self.tabs:
            # Welcome on one of its #steps is still Welcome.
            if action_page(tab.url()) is None:
                continue
            if tab.isHidden():
                # Not shown: it shows the change when you go to it, instead
                # of every open New Tab reloading at once.
                tab.steed_page_stale = True
            else:
                self._reload_steed_page(tab, "start page changed")

    def _show_stale_steed_page(self, tab):
        """A New Tab or Welcome changed while out of sight: shown again now."""
        if tab is not None and getattr(tab, "steed_page_stale", False):
            tab.steed_page_stale = False
            if action_page(tab.url()) is not None:
                self._reload_steed_page(tab, "start page changed")

    def _newtab_photo_changed(self, first):
        """A new photo arrived: open New Tabs cross-fade to it in place, and
        the browser's colours follow it."""
        if self._closing:
            return
        self.apply_dark_mode()
        pages = self.profile_manager.registry.start_pages
        wanted = self.profile_manager.current_profile_name in pages.photo_wanted
        pages.photo_wanted.discard(self.profile_manager.current_profile_name)
        # In place on every open New Tab: nothing typed or open is lost.
        self._refresh_newtabs(force=wanted or first)

    def _show_site_icon(self, profile, site, data):
        """A top site's icon became known: open New Tabs show it on its tile
        in place (a letter until then)."""
        if self._closing or profile != self.profile_manager.current_profile_name:
            return
        script = (
            "(() => { const tiles = document.querySelectorAll("
            f"'.top-sites a.site[data-site=\"' + CSS.escape({json.dumps(site)})"
            " + '\"] .letter');"
            " for (const face of tiles) { const image = document.createElement('img');"
            f" image.src = {json.dumps(data)}; image.alt = '';"
            " face.classList.remove('initial'); face.replaceChildren(image); }"
            " return tiles.length; })()"
        )
        for tab in self.tabs:
            if page_name(tab.url()) == "newtab":
                webengine.run_script(tab.page(), script, world=webengine.STEED_WORLD)

    def _newtab_photo_failed(self, message):
        """New photo now could not reach the photo service."""
        if not self._closing and self.isVisible():
            self.status_bar.showMessage(message, 8000)

    def _refresh_newtabs(self, force=False):
        """A new picture (or its colours) on open New Tabs: changed in place,
        cross-fading, never reloaded, so what is typed or open stays.
        force: also when the tab is not the builtin page (it reloads)."""
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        try:
            css, credit, scrim = pages.live_parts(profile)
        except (OSError, ValueError):
            return
        script = (
            "(() => { const s = document.getElementById('steed-live');"
            " const c = document.getElementById('steed-credit');"
            " if (!s || !c) return false;"
            f" s.textContent = {json.dumps(css)}; c.innerHTML = {json.dumps(credit)};"
            f" document.body.classList.toggle('scrim', {json.dumps(bool(scrim))});"
            " return true; })()"
        )
        for tab in self.tabs:
            if page_name(tab.url()) != "newtab":
                continue
            webengine.run_script(
                tab.page(),
                script,
                lambda done, tab=tab: (
                    done is True or not force or self._show_new_photo(tab)
                ),
                world=webengine.STEED_WORLD,
            )

    def _show_new_photo(self, tab):
        if not self._closing and tab in self.tabs and page_name(tab.url()) == "newtab":
            self._reload_steed_page(tab, "photo")

    # Steed reloads its own pages (a layout or setting changed) at most this
    # often per tab without you doing anything in between; more is a loop,
    # which is stopped and logged.
    STEED_RELOADS = (4, 10.0)  # reloads, seconds

    def _reload_steed_page(self, tab, reason):
        """Show a Steed page again from scratch. A tab still loading waits
        for that load to end (reloading mid-load is what used to make New
        Tabs reload over and over), and a runaway is stopped."""
        from collections import deque

        from browser.window.browser_window import BrowserWindow

        if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
            return
        changed = getattr(self, "_steed_changed_at", 0.0)
        if (
            reason == "start page changed"
            and getattr(tab, "load_started_at", -1.0) >= changed
        ):
            return  # It began loading after the change: it shows it already.
        if getattr(tab, "is_loading", False):
            tab.reload_when_loaded = reason
            return
        recent = getattr(tab, "steed_reloads", None)
        if recent is None:
            recent = tab.steed_reloads = deque(maxlen=self.STEED_RELOADS[0])
        if recent and BrowserWindow.input_at > recent[-1]:
            # You did something since (Welcome's answers, a setting): these
            # reloads follow you, they are not a loop.
            recent.clear()
        now = monotonic()
        if len(recent) == recent.maxlen and now - recent[0] < self.STEED_RELOADS[1]:
            self._log_reload_loop(tab, reason)
            return
        recent.append(now)
        if tab.url().hasFragment():
            # The same address with a #place (Welcome's steps) only moves
            # within the page; it is not loading, so reload it.
            tab.reload()
            return
        # Not reload(): a reload during the tab's first load cancels it and
        # leaves nothing to reload. The same address replaces it.
        self.navigation.navigate(tab, tab.url())

    def _log_reload_loop(self, tab, reason):
        """Say once what kept reloading a Steed page, for fixing it."""
        if getattr(tab, "reload_loop_logged", False):
            return
        tab.reload_loop_logged = True
        import time
        import traceback

        self.status_bar.showMessage(
            "Steed stopped reloading this page repeatedly.", 6000
        )
        try:
            with open(self.config.config_dir / "reload_loops.log", "a") as log:
                log.write(
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')} {page_name(tab.url())}"
                    f" ({reason})\n" + "".join(traceback.format_stack(limit=12)) + "\n"
                )
        except OSError:
            pass

    def _newtab_photo_action(self, profile, action):
        """Your own photos, a folder, favourites and skipping online ones."""
        pages = self.profile_manager.registry.start_pages
        photos = pages.photos
        settings = pages.state(profile)["settings"]
        changes = None
        if action in ("newtab-add-photos", "newtab-folder"):
            pages.keep_more.add(profile)  # Chosen under More options.
        if action == "newtab-add-photos":
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Add photos",
                "",
                "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp)",
            )
            if not paths:
                return
            added = photos.add_photos(paths)
            self.status_bar.showMessage(f"Added {added} photo(s).", 5000)
            if added:
                changes = {"photo_source": "mine"}
        elif action == "newtab-folder":
            folder = QFileDialog.getExistingDirectory(
                self, "Folder of photos", settings["photo_folder"]
            )
            if not folder:
                return
            if not photos.local_photos(folder):
                self.status_bar.showMessage("That folder has no photos.", 6000)
                return
            changes = {"photo_source": "folder", "photo_folder": folder}
        elif action == "newtab-favourite":
            if photos.save_favourite() is not None:
                self.status_bar.showMessage("Saved to Favourites.", 4000)
                pages.keep_open.add(profile)
                self._refresh_newtabs(force=True)
            return
        elif action == "newtab-block":
            if photos.block_current():
                self.status_bar.showMessage("That photo won't show again.", 4000)
            pages.photo_wanted.add(profile)
            pages.keep_open.add(profile)
            pages.refresh_photo(settings, now=True)
            return
        if changes:
            try:
                pages.keep_open.add(profile)
                pages.photo_wanted.add(profile)
                settings = {**settings, **changes}
                pages.configure(profile, settings)
                pages.refresh_photo(settings, now=True)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 6000)

    def _choose_newtab_image(self, profile):
        from browser.newtab.start_pages import image_data

        path, _ = QFileDialog.getOpenFileName(
            self, "Background image", "", "Images (*.png *.jpg *.jpeg *.webp *.gif)"
        )
        if not path:
            return
        pages = self.profile_manager.registry.start_pages
        try:
            settings = pages.state(profile)["settings"]
            pages.keep_open.add(profile)
            pages.configure(
                profile, {**settings, "image": image_data(path), "background": "image"}
            )
        except (ValueError, OSError) as error:
            self.status_bar.showMessage(str(error), 6000)

    def _customize_new_tab(self):
        """☰ → Tools → Customize New Tab…: on Steed's own New Tab its
        Customize panel opens in place (its button shown or not); elsewhere,
        All New Tab settings."""
        tab = self._current_browser_tab() if self.tabs else None
        if (
            tab is not None
            and page_name(tab.url()) == "newtab"
            and not self.profile_manager.registry.start_pages.state(
                self.profile_manager.current_profile_name
            )["html"]
        ):
            webengine.run_script(
                tab.page(),
                "(() => { const panel = document.querySelector('details.customize');"
                " if (panel) panel.open = true; return !!panel; })()",
                world=webengine.STEED_WORLD,
            )
            return None
        return self._open_management("newtab-settings")

    def _start_news_changed(self, profile):
        if self._closing or profile != self.profile_manager.current_profile_name:
            return
        pages = self.profile_manager.registry.start_pages
        if pages.state(profile)["html"]:
            return
        body = json.dumps(pages.news_section(profile))
        for tab in self.tabs:
            if page_name(tab.url()) == "newtab":
                webengine.run_in(
                    tab.page(),
                    "{const card = document.getElementById('news'); if (card) card.outerHTML = "
                    + body
                    + ";}",
                )

    def _welcome_answer(self, question, answer):
        """Welcome's quick questions: the answer's settings, at once."""
        from browser.look.layout_preferences import (
            LayoutConflict,
            preferences_from_config,
        )
        from browser.newtab import welcome_questions

        try:
            errands, agents_first, _ = welcome_questions.apply(
                self.config, question, answer
            )
        except ValueError:
            return
        registry = self.profile_manager.registry
        profile = self.profile_manager.current_profile_name
        if errands is not None:
            # The answer chooses the errands; top sites stay on either way
            # (rarely or never turns them back on if you had hidden them).
            try:
                registry.start_pages.set_from_page(
                    profile,
                    [("errands", "1" if errands else "0")]
                    + ([] if errands else [("top_sites", "1")]),
                )
            except (ValueError, OSError):
                pass  # Already so.
        if agents_first is not None:
            saved = preferences_from_config(self.config)
            order = welcome_questions.menu_order(saved.menu_order, agents_first)
            if order != saved.menu_order:
                edited = saved.copy()
                edited.set_menu_order(order)
                try:
                    registry.commit_layout(edited, base=saved)
                except LayoutConflict:
                    pass
        if question == "ads":
            self.adblock.refresh_settings()
            if (question, answer) == welcome_questions.DOWNLOAD_LISTS:
                self.adblock.update()  # EasyList and EasyPrivacy, now.
        self._settings_applied()
        registry.start_pages.changed.emit(profile)  # The page shows the answer.

    def _welcome_agent(self, tab, agent):
        """Welcome's Connect: the agent for new chats, a chat with it in the
        sidebar that opens on a handshake and a first question, and Welcome
        done (New Tab in its place). Not set up after all: its setup."""
        self._show_agent_panel()
        sidebar = self.agent_sidebar
        if sidebar is None:
            return
        if agent not in dict(sidebar._agent_choices()):
            sidebar._assistant_chosen("coding", None)
            return
        sidebar.set_agent(agent)
        task = sidebar.start_chat(agent)
        if task is None:
            return
        sidebar.greet(task)
        if not self.profile_manager.is_private():
            self.config.set("welcome_completed", True)
        self._navigate_tab_to_url(tab, NEW_TAB)

    def _welcome_look(self, name):
        """Welcome's look: Steed's own or one of Style's four personalities,
        at once (the page, and Steed's other pages and bars, take it on)."""
        from browser.look import personality

        axes = personality.MIDDLE if name == "own" else personality.PRESETS.get(name)
        if axes is None:
            return
        registry = self.profile_manager.registry
        try:
            personality.apply(
                registry,
                self.config,
                self.profile_manager.current_profile_name,
                *axes,
            )
        except ValueError as error:
            self.status_bar.showMessage(str(error), 5000)

    def _start_page_action(self, tab, url):
        if self._closing or tab not in self.tabs or action_page(tab.url()) is None:
            return
        tip = getattr(self, "_tip", None)
        if tip is not None and not sip.isdeleted(tip) and tip.key == "customize":
            tip.dismiss()  # You found Customize.
        pages = self.profile_manager.registry.start_pages
        profile = self.profile_manager.current_profile_name
        if pages.state(profile)[
            "html" if action_page(tab.url()) == "newtab" else "welcome_html"
        ]:
            return
        if url.userInfo() or url.port() != -1 or url.hasFragment():
            return
        action = url.path().removeprefix("/")
        params = parse_qsl(
            url.query(QUrl.ComponentFormattingOption.FullyEncoded),
            keep_blank_values=True,
        )
        if action == "search" and len(params) == 1 and params[0][0] == "q":
            text = params[0][1].strip()
            if text and len(text) <= 4096:
                self._navigate_tab_to_url(tab, text)
        elif (
            action == "assistant"
            and len(params) == 1
            and params[0][0] == "kind"
            and params[0][1] in ("local", "key", "coding", "website", "cloud")
        ):
            # Welcome → Bring an assistant: straight into that setup.
            self._show_agent_panel()
            if self.agent_sidebar is not None:
                self.agent_sidebar._assistant_chosen(params[0][1], None)
        elif (
            action == "errand"
            and len(params) == 1
            and params[0][0] == "name"
            and params[0][1] in ERRANDS
        ):
            self.start_errand(params[0][1])
        elif action == "reopen" and len(params) == 1 and params[0][0] == "id":
            self._restore_closed_tab(params[0][1])
        elif action == "topsite-remove" and len(params) == 1 and params[0][0] == "site":
            try:
                pages.hide_site(profile, params[0][1])
            except (ValueError, OSError):
                return
            self.status_bar.showMessage(
                f"Removed {params[0][1]} from top sites. Your history keeps it.", 5000
            )
        elif action == "topsites-offer" and params in (
            [("show", "1")],
            [("show", "0")],
        ):
            # New Tab's one-time offer (profiles that saved its settings
            # while top sites were off by default).
            show = params[0][1] == "1"
            try:
                pages.answer_top_sites_offer(profile, show)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            if not show:
                self.status_bar.showMessage(
                    tr("Top sites stay off. Customize on New Tab turns them on."),
                    5000,
                )
        elif action in ("topsite-pin", "topsite-unpin") and params:
            # A tile's Pin keeps it on New Tab, first; Unpin lets it go back
            # to its place by your visits.
            values = dict(params)
            wanted = {"site", "address"} if action == "topsite-pin" else {"site"}
            if len(values) != len(params) or set(values) != wanted:
                return
            try:
                if action == "topsite-pin":
                    pages.pin_site(profile, values["site"], values["address"])
                else:
                    pages.unpin_site(profile, values["site"])
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            self.status_bar.showMessage(
                f"Pinned {values['site']} to New Tab."
                if action == "topsite-pin"
                else f"Unpinned {values['site']}: its place follows your visits.",
                5000,
            )
        elif (
            action == "welcome-answer"
            and action_page(tab.url()) == "welcome"
            and [key for key, _ in params] == ["q", "a"]
        ):
            self._welcome_answer(params[0][1], params[1][1])
        elif (
            action == "welcome-agent"
            and action_page(tab.url()) == "welcome"
            and len(params) == 1
            and params[0][0] == "name"
            and params[0][1] in ("codex", "claude")
        ):
            self._welcome_agent(tab, params[0][1])
        elif (
            action == "welcome-look"
            and action_page(tab.url()) == "welcome"
            and len(params) == 1
            and params[0][0] == "personality"
        ):
            self._welcome_look(params[0][1])
        elif action == "newtab-set" and params:
            if params in ([("glass", "1")], [("glass", "0")]):
                pages.keep_open.add(profile)
                self._set_bar("glass", params[0][1] == "1")
                return
            try:
                pages.set_from_page(profile, params)
            except (ValueError, OSError) as error:
                self.status_bar.showMessage(str(error), 5000)
        elif not params:
            if action == "customize":  # The panel's All New Tab settings…
                self._open_management("newtab-settings")
            elif action == "bookmark":
                self._edit_bookmark()
            elif action == "bookmarks":
                self._manage_bookmarks()
            elif action == "agents":
                self._show_agent_panel()
            elif action == "library":
                self._open_file_library()
            elif action == "import":
                self._open_import()
            elif action == "import-file":
                summary = self.import_bookmarks_file()
                if summary:
                    # Welcome has no line of its own for it: say it here.
                    from browser.desktop.notifications import show_toast

                    show_toast(
                        self,
                        "Bookmarks imported"
                        if summary.startswith("Imported")
                        else "Nothing was imported",
                        summary.removeprefix("Nothing was imported. "),
                    )
            elif action == "start":
                if not self.profile_manager.is_private():
                    self.config.set("welcome_completed", True)
                self._navigate_tab_to_url(tab, NEW_TAB)
            elif action == "newtab-photo":
                pages.photo_wanted.add(profile)
                pages.keep_open.add(profile)
                pages.refresh_photo(pages.state(profile)["settings"], now=True)
                self.status_bar.showMessage("Getting a new photo…", 4000)
            elif action in (
                "newtab-add-photos",
                "newtab-folder",
                "newtab-favourite",
                "newtab-block",
            ):
                self._newtab_photo_action(profile, action)
            elif action == "newtab-image":
                self._choose_newtab_image(profile)
            elif action == "refresh-news":
                pages.news.forget(profile)
                self._start_news_changed(profile)
