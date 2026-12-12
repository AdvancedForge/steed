"""The window's part for extensions: the Extensions menu and toolbar pins,
shortcuts and popups, installing and managing extensions."""

from PyQt6 import sip
from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence

from browser.i18n import fill, tr
from browser.incognito import PRIVATE_NAME
from browser.menus.shortcuts import shown as shown_keys
from browser.window.tab import placeholder, yours


class ExtensionsPart:
    """Extensions (a part of BrowserWindow)."""

    def _fill_extensions_menu(self, menu=None):
        """Switched-on extensions (popups open), then managing and finding more."""
        from browser.extensions.extensions import STORE, icon_from

        menu = menu or self.extensions_menu
        menu.clear()
        # Steed's menus show each extension's own icon beside its name.
        menu.setProperty("steed_images", True)
        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name):
            placeholder(
                menu,
                tr("No extensions in the private profile")
                if name == PRIVATE_NAME
                else tr("Incognito windows have no extensions"),
            )
            if name == PRIVATE_NAME:
                menu.addAction(
                    tr("Bring in extensions from your profiles…")
                ).triggered.connect(self.open_private_extensions)
            return
        from browser.newtab.start_pages import profile_title

        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            action = yours(menu.addAction(entry["name"]))
            if entry.get("from"):
                # Brought in from another profile: a small note says whose.
                said = fill(tr("from {profile}"), profile=profile_title(entry["from"]))
                action.setProperty("steed_detail", said)
                action.setStatusTip(said)
            details = extensions.details(entry)
            if details is not None:
                action.setIcon(icon_from(details["icon"]))
            if entry["popup"] or entry["action"]:
                # After the menu has closed, or closing it closes the popup too.
                action.triggered.connect(
                    lambda _=False, e=entry: QTimer.singleShot(
                        0, lambda: self.open_extension_popup(e)
                    )
                )
            else:
                action.setEnabled(False)  # It works in pages; no toolbar action.
        clickable = extensions.clickable(name)
        if clickable:
            # Each one's button on the toolbar, or not (as Chrome's pins).
            pins = menu.addMenu(tr("Pin to toolbar"))
            for entry in clickable:
                action = yours(pins.addAction(entry["name"]))
                action.setCheckable(True)
                action.setChecked(entry["pinned"])
                action.toggled.connect(
                    lambda on, e=entry: extensions.set_pinned(name, e["id"], on)
                )
        if not extensions.listed(name):
            # Each profile has its own (one added in Work was missing here).
            empty = placeholder(
                menu,
                fill(
                    tr("No extensions in {profile}: each profile has its own"),
                    profile=profile_title(name),
                ),
            )
            if name == "global":
                # Which profile Global is (it puzzled people: round 11).
                from browser.newtab.start_pages import GLOBAL_EXPLAINED

                empty.setStatusTip(tr(GLOBAL_EXPLAINED))
                empty.setToolTip(empty.statusTip())
            from browser.extensions import extensions_from

            # Your other profiles' extensions, when they have some (it said
            # only "No extensions in Work": round 20's walk).
            if extensions_from.anything_to_bring(self.profile_manager.registry, name):
                menu.addAction(
                    tr("Bring in extensions from your profiles…")
                ).triggered.connect(
                    lambda: QTimer.singleShot(
                        0, lambda: self.open_extensions_from(name)
                    )
                )
        if menu.actions():
            menu.addSeparator()
        if name == PRIVATE_NAME:
            # Nothing is installed here: only what you bring in.
            menu.addAction(
                tr("Bring in extensions from your profiles…")
            ).triggered.connect(self.open_private_extensions)
            menu.addAction(tr("Manage extensions…")).triggered.connect(
                self._open_extensions
            )
            return
        menu.addAction(tr("Manage extensions…")).triggered.connect(
            self._open_extensions
        )
        menu.addAction(tr("Browse Chrome Web Store")).triggered.connect(
            lambda: self._new_tab(url=STORE)
        )
        menu.addAction(tr("Add from Chrome Web Store link…")).triggered.connect(
            self._add_extension_link
        )

    def _show_extensions_menu(self):
        """The puzzle button's menu, in Steed's own menu look as ☰ and the site
        menu are (a plain system menu looked unstyled beside them: power,
        round 11), under the button."""
        from PyQt6.QtWidgets import QMenu

        from browser.surfaces.html_menu import WIDTH

        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.setTitle(tr("Extensions"))
        menu.setProperty("steed_plain", True)  # No "Open in Settings".
        self._fill_extensions_menu(menu)
        self.extensions_popup_menu = menu
        button = self.address_bar.extensions_btn
        corner = button.rect().bottomLeft()
        from browser.surfaces.interface_mode import native

        if (
            not native()
            and button.mapTo(self, button.rect().center()).x() > self.width() // 2
        ):
            # At the toolbar's right end: the menu's right edge on the button's.
            corner = button.rect().bottomRight() - QPoint(WIDTH - 1, 0)
        popup = self._show_html_menu(menu, button.mapToGlobal(corner), trigger=button)
        if popup is not None and popup is not menu:
            # Made for this showing: it goes when the menu closes (unless it
            # went first: closed, it deletes itself).
            popup.finished.connect(lambda _: sip.isdeleted(menu) or menu.deleteLater())

    def _add_extension_link(self):
        from browser.surfaces.prompts import InputDialog

        text, accepted = InputDialog.getText(
            self,
            "Add from Chrome Web Store",
            "Address of the extension's Chrome Web Store page:",
        )
        if accepted and text.strip():
            self.extension_installer.add_store(text)

    def _extensions_changed(self, profile):
        if not self._closing and profile == self.profile_manager.current_profile_name:
            # The private profile's button, once something is brought in.
            self.address_bar.show_extensions(self._extensions_here())
            self._refresh_extension_pins()
            self._refresh_extension_shortcuts()

    def open_private_extensions(self):
        """Bring in extensions from your profiles… for the private profile
        (Settings → Privacy & security → Incognito and the private profile):
        your profiles' extensions, a switch each. Incognito windows never run
        any."""
        return self.open_extensions_from(PRIVATE_NAME)

    def open_extensions_from(self, name):
        """Profile name's switches for the extensions of your other
        profiles (browser/extensions/extensions_from.py)."""
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        dialog = ExtensionsFromDialog(self, name)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()
        return dialog

    def _current_browser_tab(self):
        if self.tabs and 0 <= self.current_tab_index < len(self.tabs):
            return self.tabs[self.current_tab_index]
        return None

    def _current_tab_do(self, action):
        """Run a tab menu action (Duplicate, Pin…) on the current tab."""
        tab = self._current_browser_tab()
        if tab is not None and not self._closing:
            action(tab)
        self._sync_tab_commands()

    def _move_tab_to_new_window(self, tab):
        if len(self.tabs) <= 1:
            self.status_bar.showMessage("This is the window's only tab.", 4000)
            return
        self._move_tab(tab)

    def _sync_tab_commands(self):
        """Pin Tab and Mute Tab are ticked when the current tab is."""
        tab = self._current_browser_tab()
        if self._closing or not hasattr(self, "pin_tab_action"):
            return
        self.pin_tab_action.setChecked(bool(tab is not None and tab.pinned))
        self.mute_tab_action.setChecked(
            bool(tab is not None and tab.page().isAudioMuted())
        )

    def _refresh_extension_shortcuts(self):
        """Alt+Shift+1–9 for pinned extensions; extensions' own shortcuts."""
        from PyQt6.QtGui import QShortcut

        for shortcut in getattr(self, "_extension_shortcuts", []):
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._extension_shortcuts = []
        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name):
            return
        taken = {
            action.shortcut().toString()
            for action in self.findChildren(QAction)
            if not action.shortcut().isEmpty()
        }

        def bind(keys, run):
            sequence = QKeySequence(keys)
            if sequence.isEmpty() or sequence.toString() in taken:
                return
            taken.add(sequence.toString())
            shortcut = QShortcut(sequence, self)
            shortcut.activated.connect(run)
            self._extension_shortcuts.append(shortcut)

        for index, entry in enumerate(extensions.pinned(name)[:9], start=1):
            bind(f"Alt+Shift+{index}", lambda e=entry: self._open_pinned(e))
        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            for command, spec in entry["commands"].items():
                keys = spec.get("suggested_key") if isinstance(spec, dict) else None
                if isinstance(keys, dict):
                    keys = keys.get("linux") or keys.get("default")
                if not isinstance(keys, str):
                    continue
                keys = keys.replace("MacCtrl", "Meta").replace("Command", "Ctrl")
                bind(
                    keys,
                    lambda e=entry, c=command: self._extension_command(e, c),
                )

    def _extension_command(self, entry, command):
        if command == "_execute_action":
            self.open_extension_popup(entry)
            return
        self.profile_manager.registry.extensions.bridges.command(
            self.profile_manager.current_profile_name,
            entry["id"],
            command,
            self._current_browser_tab(),
        )

    def _add_extension_menu_items(self, menu, tab, request):
        """Extensions' context menu items for what was right-clicked."""
        from browser.extensions.extension_bridge import matches
        from browser.extensions.extensions import icon_from

        name = self.profile_manager.current_profile_name
        extensions = self.profile_manager.registry.extensions
        if not extensions.available(name) or request is None:
            return
        page_url = tab.url().toString()
        link = request.linkUrl().toString()
        source = request.mediaUrl().toString()
        selection = request.selectedText()
        media = {
            request.MediaType.MediaTypeImage: "image",
            request.MediaType.MediaTypeVideo: "video",
            request.MediaType.MediaTypeAudio: "audio",
        }.get(request.mediaType(), "")
        kinds = {"all"}
        if selection:
            kinds.add("selection")
        if link:
            kinds.add("link")
        if media:
            kinds.add(media)
        if request.isContentEditable():
            kinds.add("editable")
        if kinds == {"all"}:
            kinds.add("page")
        context = {
            "pageUrl": page_url,
            "frameUrl": page_url,
            "editable": request.isContentEditable(),
        }
        if link:
            context["linkUrl"] = link
        if source:
            context["srcUrl"] = source
            context["mediaType"] = media
        if selection:
            context["selectionText"] = selection
        bridges = extensions.bridges

        def shown(item):
            if item.get("visible") is False:
                return False
            contexts = item.get("contexts") or ["page"]
            if not kinds & set(contexts):
                return False
            pages = item.get("documentUrlPatterns")
            if pages and not matches(pages, page_url):
                return False
            targets = item.get("targetUrlPatterns")
            return not (targets and (link or source)) or matches(
                targets, link or source
            )

        added = False
        for entry in extensions.listed(name):
            if not entry["enabled"]:
                continue
            items = [i for i in bridges.menus(name, entry["id"]) if shown(i)]
            if not items:
                continue
            if not added:
                menu.addSeparator()
                added = True
            top = [i for i in items if i.get("parentId") is None]
            target = menu
            if len(top) > 1:
                target = menu.addMenu(entry["name"])
                details = extensions.details(entry)
                if details is not None:
                    target.setIcon(icon_from(details["icon"]))
            self._extension_menu_level(
                target, items, None, entry, context, tab, selection
            )

    def _extension_menu_level(
        self, menu, items, parent, entry, context, tab, selection
    ):
        name = self.profile_manager.current_profile_name
        bridges = self.profile_manager.registry.extensions.bridges
        for item in [i for i in items if i.get("parentId") == parent]:
            if item.get("type") == "separator":
                menu.addSeparator()
                continue
            title = str(item.get("title") or entry["name"]).replace("%s", selection)
            children = [i for i in items if i.get("parentId") == item["id"]]
            if children:
                self._extension_menu_level(
                    menu.addMenu(title),
                    items,
                    item["id"],
                    entry,
                    context,
                    tab,
                    selection,
                )
                continue
            action = menu.addAction(title)
            action.setEnabled(item.get("enabled") is not False)
            if item.get("type") in ("checkbox", "radio"):
                action.setCheckable(True)
                action.setChecked(bool(item.get("checked")))
            action.triggered.connect(
                lambda _=False, i=item: bridges.click(
                    name, entry["id"], i, context, tab
                )
            )

    def _refresh_extension_pins(self):
        from browser.extensions.extension_popup import badged
        from browser.extensions.extensions import icon_from

        extensions = self.profile_manager.registry.extensions
        name = self.profile_manager.current_profile_name
        tab = self._current_browser_tab()
        pins = []
        for index, entry in enumerate(extensions.pinned(name), start=1):
            details = extensions.details(entry) or {}
            badge = extensions.bridges.badge(name, entry["id"], tab)
            title = badge.get("title") or entry["name"]
            if index <= 9:
                title += f" ({shown_keys(f'Alt+Shift+{index}')})"
            pins.append(
                (
                    badged(icon_from(details.get("icon")), badge),
                    title,
                    lambda _=False, e=entry: self._open_pinned(e),
                )
            )
        self.address_bar.set_extension_pins(pins)

    def _open_pinned(self, entry):
        index = [
            e["id"]
            for e in self.profile_manager.registry.extensions.pinned(
                self.profile_manager.current_profile_name
            )
        ].index(entry["id"])
        return self.open_extension_popup(
            entry, anchor=self.address_bar.extension_pins[index]
        )

    def open_extension_popup(self, entry, anchor=None):
        """The extension's popup, or (without one) a click on its button."""
        from browser.extensions.extension_popup import ExtensionPopup

        bridges = self.profile_manager.registry.extensions.bridges
        profile = self.profile_manager.current_profile_name
        bridges.show_tab(profile, entry["id"], self._current_browser_tab())
        if not entry["popup"]:
            bridges.command(
                profile, entry["id"], "_execute_action", self._current_browser_tab()
            )
            return None

        from browser.extensions import container_extensions

        # From a tab in a container that runs its own copy: that copy's popup
        # (its settings and sign-ins), as the container's pages use it.
        engine = container_extensions.engine_for(
            self.profile_manager.registry,
            profile,
            getattr(self._current_browser_tab(), "container", ""),
            entry["id"],
        )
        popup = ExtensionPopup(
            engine or self.profile_manager.current_profile,
            entry["popup"],
            entry["name"],
            self,
        )
        button = anchor or self.address_bar.extensions_btn
        if button.isVisible():
            corner = button.mapToGlobal(button.rect().bottomRight())
        else:
            corner = self.mapToGlobal(self.rect().topRight())
            corner.setY(corner.y() + 60)
        popup.move(corner.x() - popup.width(), corner.y())
        popup.show()
        return popup

    def _open_extensions(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog

        dialog = ExtensionsDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)
