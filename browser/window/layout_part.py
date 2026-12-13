"""The window's part for its layout: docked panels and the dock host, where the
find box and the live bar sit, dragging the sidebar, focus, and page actions
and panes."""

import json
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog

from browser import webengine
from browser.look.layout_preferences import LayoutPreferences, preferences_from_config
from browser.surfaces.prompts import MessageBox as QMessageBox

# The floating find box's widest, about Chrome's.
FIND_BOX_WIDTH = 400


# The agent's banner at the foot of the page: at most this wide, so it stays
# a small pill (its words wrap rather than spread across the page).
LIVE_BAR_WIDTH = 640


class LayoutPart:
    """Layout, docks, find and live bar placement, sidebar and panes (a part
    of BrowserWindow)."""

    # ---------- Manual layout ----------

    # Docked panels live in the dock host beside the pages (see setup_ui), so
    # the tab strip and toolbar above keep the whole width; these keep the
    # window's own dock calls working there.
    def _docks(self):
        host = getattr(self, "dock_host", None)
        return host if host is not None and not sip.isdeleted(host) else None

    def addDockWidget(self, area, dock, *args):
        host = self._docks()
        if host is None:
            return super().addDockWidget(area, dock, *args)
        return host.addDockWidget(area, dock, *args)

    def removeDockWidget(self, dock):
        host = self._docks()
        return (host or super()).removeDockWidget(dock)

    def dockWidgetArea(self, dock):
        host = self._docks()
        return (host or super()).dockWidgetArea(dock)

    def tabifyDockWidget(self, first, second):
        host = self._docks()
        return (host or super()).tabifyDockWidget(first, second)

    def tabifiedDockWidgets(self, dock):
        host = self._docks()
        return (host or super()).tabifiedDockWidgets(dock)

    def resizeDocks(self, docks, sizes, orientation):
        host = self._docks()
        return (host or super()).resizeDocks(docks, sizes, orientation)

    def page_area(self):
        """The pages' area, beside any docked panel (for placing popups)."""
        area = getattr(self, "content_area", None)
        return area if area is not None and not sip.isdeleted(area) else None

    def _page_block(self):
        """What holds the pages in the browser column (with their docks)."""
        return self._docks() or self.content_area

    def _sidebar_dock_area(self):
        """Return the dock area the saved layout asks for."""
        preferences = getattr(self, "layout_preferences", None)
        side = preferences.sidebar_side if preferences else "right"
        return (
            Qt.DockWidgetArea.LeftDockWidgetArea
            if side == "left"
            else Qt.DockWidgetArea.RightDockWidgetArea
        )

    def _apply_sidebar_layout(self) -> None:
        """Move and resize the docked agent sidebar to match the layout.

        The sidebar may not exist yet, and while it is embedded in an agent
        tab it belongs to that tab rather than the window; in both cases the
        saved layout is applied when the sidebar returns to the dock.
        """
        sidebar = getattr(self, "agent_sidebar", None)
        preferences = getattr(self, "layout_preferences", None)
        if sidebar is None or preferences is None or self.agent_tab is not None:
            return
        if sidebar.parent() not in (self, getattr(self, "dock_host", None)):
            return
        self.addDockWidget(self._sidebar_dock_area(), sidebar)
        self.resizeDocks(
            [sidebar], [preferences.sidebar_width], Qt.Orientation.Horizontal
        )

    def apply_layout(self, preferences: LayoutPreferences) -> None:
        """Show a layout in this window without saving it."""
        from browser.look.layout_panel import chrome_font

        self.layout_preferences = preferences
        self.setFont(chrome_font(preferences.text_size))
        self._apply_menu_order(preferences.menu_order)
        self.address_bar.apply_toolbar(
            preferences.toolbar_order, preferences.hidden_toolbar
        )
        self.address_bar.apply_density(preferences.density)
        self.tab_bar.apply_density(preferences.density)
        if getattr(self, "_shown_density", None) not in (None, preferences.density):
            # Steed's pages take the new density (root.css's tokens) at once.
            from browser.surfaces.html_surface import HtmlSurface

            for surface in self.findChildren(HtmlSurface):
                # Not a page made ahead (a menu's): it has nothing to show.
                if surface.ready and not surface.disposed and not surface.held:
                    surface.publish(surface._state, force=True)
        self._shown_density = preferences.density
        self.tab_bar.apply_appearance(preferences.tabs)
        self._place_tab_strip(preferences.tabs["position"])
        self._apply_sidebar_layout()
        self._apply_layout_panels()
        self._apply_layout_text()

    def _place_tab_strip(self, position):
        """Move the tab strip to an edge without recreating it."""
        tip = getattr(self, "_tip", None)
        if (
            position in ("left", "right")
            and tip is not None
            and not sip.isdeleted(tip)
            and tip.key == "side_tabs"
        ):
            tip.dismiss()  # Tabs on the side another way: its offer is answered.
        for layout in (self.chrome_layout, self.chrome_row):
            if layout.indexOf(self.tab_bar) >= 0:
                layout.removeWidget(self.tab_bar)
        if position in ("left", "right"):
            self.tab_bar.setParent(self.centralWidget())
            index = 0 if position == "left" else self.chrome_row.count()
            self.chrome_row.insertWidget(index, self.tab_bar)
        else:
            self.tab_bar.setParent(self.chrome_column)
            index = (
                0
                if position == "top"
                else self.chrome_layout.indexOf(
                    getattr(self, "dock_host", None) or self.content_area
                )
                + 1
            )
            self.chrome_layout.insertWidget(index, self.tab_bar)
        if not getattr(self, "_was_fullscreen", False) and not getattr(
            self, "app_url", None
        ):
            self.tab_bar.show()
        compact = getattr(self, "compact", None)
        if compact is not None and compact.active and not compact.moving:
            compact.resync()

    def _apply_layout_text(self):
        from browser.look.layout_panel import apply_chrome_font

        roots = [self.menuBar(), self.address_bar, self.tab_bar]
        roots.extend(getattr(self, name, None) for name in ("find_bar", "status_bar"))
        roots.extend(getattr(self, "_layout_panels", []))
        roots.append(getattr(self, "data_panels_dock", None))
        for root in roots:
            if root is not None:
                apply_chrome_font(root, self.layout_preferences.text_size)

    def _apply_layout_panels(self):
        from browser.look.layout_panel import QuickActionsPanel

        if not hasattr(self, "tab_container"):
            return
        layout = self.chrome_layout
        for panel in getattr(self, "_layout_panels", []):
            layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        self._layout_panels = []
        for placement in ("top", "bottom"):
            position = (
                layout.indexOf(self.address_bar) + 1
                if placement == "top"
                else layout.indexOf(
                    getattr(self, "dock_host", None) or self.content_area
                )
                + 1
            )
            for definition in self.layout_preferences.panels:
                if definition["placement"] != placement:
                    continue
                panel = QuickActionsPanel(
                    definition, self._native_layout_actions, self.chrome_column
                )
                self._layout_panels.append(panel)
                layout.insertWidget(position, panel)
                position += 1

    def _open_layout_settings(self):
        """Layout (the address bar's buttons, menus, sidebar, panels) is part
        of Style: open Style there."""
        return self._open_page_style(section="layout")

    def _layout_committed(self, preferences) -> None:
        self.apply_layout(preferences.copy())

    def reset_layout(self) -> None:
        """Restore today's appearance and keep the saved layout files."""
        preferences = preferences_from_config(self.config)
        preferences.reset()
        self.profile_manager.registry.commit_layout(preferences)

    def _import_layout(self):
        from browser.look.layout_format import MAX_LAYOUT_BYTES, parse_layout
        from browser.look.layout_review import LayoutReviewDialog

        filename, _ = QFileDialog.getOpenFileName(
            self, "Import browser layout", "", "Layout JSON (*.json)"
        )
        if not filename:
            return
        try:
            with Path(filename).open("rb") as handle:
                source = handle.read(MAX_LAYOUT_BYTES + 1).decode("utf-8")
            definition = parse_layout(source)
            dialog = LayoutReviewDialog(self.profile_manager.registry, definition, self)
            dialog.exec()
            dialog.deleteLater()
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Import layout",
                "Choose a valid Steed layout JSON file of at most 16 KiB.",
            )

    def _export_layout(self):
        from browser.look.layout_format import export_layout

        filename, _ = QFileDialog.getSaveFileName(
            self, "Export browser layout", "steed-layout.json", "Layout JSON (*.json)"
        )
        if not filename:
            return
        try:
            source = export_layout(preferences_from_config(self.config))
            with Path(filename).open("x", encoding="utf-8") as handle:
                handle.write(source)
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                "Export layout",
                "The layout could not be exported. Choose a new filename; existing files are preserved.",
            )

    def _recover_layout(self):
        from browser.look.layout_preferences import LAYOUT_VERSION

        previous = self.config.get("layout_previous")
        if (
            not isinstance(previous, dict)
            or type(previous.get("version")) is not int
            or previous["version"] not in (1, LAYOUT_VERSION)
        ):
            QMessageBox.information(
                self, "Previous layout", "There is no previous saved layout to recover."
            )
            return
        current = preferences_from_config(self.config)
        recovered = current.to_dict()
        recovered["layout"] = LayoutPreferences(previous).to_dict()["layout"]
        recovered["active"] = None
        self.profile_manager.registry.commit_layout(LayoutPreferences(recovered))

    def _update_history_buttons(self):
        """Back/forward follow the current tab's history after every navigation."""
        if self._closing or not (0 <= self.current_tab_index < len(self.tabs)):
            return
        tab = self.tabs[self.current_tab_index]
        # Steed's pages shown in place in a tab (Settings → Watches) step
        # among themselves; then the tab's own history, where a Steed page
        # left for a website is found again (never the empty page under it).
        shown = bool(tab.workspace_name)
        back = (shown and bool(getattr(tab, "workspace_back", None))) or (
            self._history_step(tab, -1) is not None
        )
        forward = (shown and bool(getattr(tab, "workspace_forward", None))) or (
            self._history_step(tab, 1) is not None
        )
        # Only the buttons show availability. The shortcuts stay enabled: a
        # disabled one would swallow a key press made before history updates.
        self.address_bar.set_back_enabled(back)
        self.address_bar.set_forward_enabled(forward)

    def _update_page_actions(self):
        tab = (
            self.tabs[self.current_tab_index]
            if 0 <= self.current_tab_index < len(self.tabs)
            else None
        )
        page_available = tab is not None and not getattr(tab, "agent_panel", False)
        for action in (
            self.reload_action,
            self.find_action,
            self.zoom_in_action,
            self.zoom_out_action,
            self.zoom_reset_action,
        ):
            action.setEnabled(page_available)
        self.address_bar.reload_btn.setEnabled(page_available)
        self.address_bar.zoom_btn.setEnabled(page_available)
        if not getattr(self, "_closing", False):
            self.find_bar.set_page(self._visible_page(tab) if page_available else None)

    @staticmethod
    def _visible_page(tab):
        return (
            tab.workspace_controller.surface.page if tab.workspace_name else tab.page()
        )

    def _panes(self):
        """The parts of the window F6 moves between, in order, each as
        (what holds it, what gives it the keyboard): the address bar, the
        page, the agent sidebar (when open beside it) and the tabs."""
        panes = [(self.address_bar, self.address_bar.focus_address)]
        if self.tabs and not self._closing:
            tab = self.tabs[self.current_tab_index]
            controller = tab.workspace_controller if tab.workspace_name else None
            if controller is not None and getattr(controller, "surface", None):
                panes.append((tab, controller.surface.focus_content))
            else:
                panes.append((tab, tab.setFocus))
        sidebar = self.agent_sidebar
        if sidebar is not None and sidebar.isVisible() and not self._agent_in_tab():
            panes.append((sidebar, sidebar.focus_composer))
        strip = self.tab_bar
        if strip.isVisible():
            surface = getattr(strip, "surface", None)
            panes.append(
                (strip, lambda: surface.focus_content(field=True))
                if surface is not None
                else (strip, strip.setFocus)
            )
        return panes

    def _agent_in_tab(self):
        return self.agent_tab is not None and self.agent_tab in self.tabs

    def _cycle_pane(self, step=1):
        """F6: the keyboard to the window's next part (Shift+F6: the one
        before), from wherever it is now."""
        panes = self._panes()
        focused = QApplication.focusWidget()
        here = next(
            (
                index
                for index, (holder, _) in enumerate(panes)
                if focused is not None
                and (focused is holder or holder.isAncestorOf(focused))
            ),
            None,
        )
        if here is None:
            here = -1 if step > 0 else 0
        panes[(here + step) % len(panes)][1]()

    def _set_find_bar_across(self, across):
        """View → Find Bar Across the Page, for every window."""
        from browser.window.browser_window import BrowserWindow

        self.config.set("find_bar", "bar" if across else "floating")
        for window in QApplication.topLevelWidgets():
            if isinstance(window, BrowserWindow) and not window._closing:
                window.find_bar_across_action.setChecked(across)
                window._arrange_find_bar()

    def _arrange_find_bar(self):
        """The find bar as chosen: by default a small box floating over the
        page's top right, as in Chrome (the page stays where it is); or a
        bar across the window above the page, as in Firefox."""
        bar, layout = self.find_bar, self.chrome_layout
        floating = self.config.get("find_bar", "floating") != "bar"
        shown = bar.isVisible()
        if floating and layout.indexOf(bar) >= 0:
            layout.removeWidget(bar)
            bar.setParent(self)
        elif not floating and layout.indexOf(bar) < 0:
            layout.insertWidget(layout.indexOf(self.loading_indicator) + 1, bar)
        bar.set_floating(floating)
        bar.setVisible(shown)
        self._place_find_box()

    def _place_find_box(self):
        """The floating find box: at the top right of the pages, above them."""
        bar = getattr(self, "find_bar", None)
        area = getattr(self, "tab_container", None)
        if bar is None or area is None or not bar.floating or bar.isHidden():
            return
        # About Chrome's size (it was 460 px and covered the top of the page).
        width = max(240, min(FIND_BOX_WIDTH, area.width() - 24))
        bar.resize(width, bar.sizeHint().height())
        x = 14 if self._find_box_left else max(0, area.width() - width - 14)
        bar.move(area.mapTo(self, QPoint(x, 10)))
        bar.raise_()

    def _place_live_bar(self):
        """The banner of the agent using this tab: a pill over the foot of
        the pages, in the middle, as wide as its words need up to
        LIVE_BAR_WIDTH (the page under it stays where it is)."""
        bar = getattr(self, "live_bar", None)
        area = getattr(self, "tab_container", None)
        if bar is None or area is None or bar.isHidden():
            return
        room = max(200, min(LIVE_BAR_WIDTH, area.width() - 24))
        layout = bar.layout()
        margins = layout.contentsMargins()
        button = self.take_back_button.sizeHint().width()
        access = getattr(self, "access_button", None)
        if access is not None:
            button += access.sizeHint().width() + layout.spacing()
        words = self.live_label.fontMetrics().horizontalAdvance(self.live_label.text())
        width = min(
            room,
            words + button + layout.spacing() + margins.left() + margins.right() + 4,
        )
        height = (
            layout.totalHeightForWidth(width)
            if layout.hasHeightForWidth()
            else bar.sizeHint().height()
        )
        height = max(height, bar.minimumSizeHint().height())
        bar.resize(width, height)
        bar.move(
            area.mapTo(
                self, QPoint((area.width() - width) // 2, area.height() - height - 12)
            )
        )
        bar.raise_()
        overlay = getattr(self, "status_overlay", None)
        if overlay is not None:
            overlay._place()  # Its notes go above the pill.

    def _keep_find_box_off_match(self, page, text, case, active, total):
        """As Chrome's find box does, move out of the way of the match you
        are on when it is under the box (to the left of the page), and back
        to the top right once it is not. The engine does not say where its
        match is: Steed finds the same words in the page's text, and moves
        only when it counts as many matches as the engine."""
        bar = self.find_bar
        if not bar.floating or bar.isHidden() or sip.isdeleted(page):
            return
        view = webengine.view_for(page)
        if view is None:
            return
        script = (
            "((query, sensitive, which) => {"
            " const fold = s => sensitive ? s : s.toLocaleLowerCase();"
            " const needle = fold(query), rects = [];"
            " const walker = document.createTreeWalker(document.body || document,"
            "  NodeFilter.SHOW_TEXT, {acceptNode: n => n.parentElement"
            "  && n.parentElement.closest('script, style, noscript, template')"
            "  ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});"
            " const range = document.createRange();"
            " for (let node; (node = walker.nextNode());) {"
            "  const text = fold(node.data);"
            "  for (let at = text.indexOf(needle); at >= 0 && needle;"
            "   at = text.indexOf(needle, at + needle.length)) {"
            "   range.setStart(node, at); range.setEnd(node, at + query.length);"
            "   const box = range.getBoundingClientRect();"
            "   if (box.width || box.height)"
            "    rects.push([box.left, box.top, box.right, box.bottom]); } }"
            " return JSON.stringify({count: rects.length, rect: rects[which - 1]"
            "  || null}); })"
            f"({json.dumps(text)}, {json.dumps(bool(case))}, {int(active)})"
        )

        def placed(raw):
            if self._closing or sip.isdeleted(view) or bar.isHidden():
                return
            try:
                found = json.loads(raw) if isinstance(raw, str) else {}
            except ValueError:
                return
            rect = found.get("rect")
            if found.get("count") != total or not isinstance(rect, list):
                return
            zoom = view.zoomFactor()
            left, top = (
                view.mapTo(self, QPoint(0, 0)).x(),
                view.mapTo(self, QPoint(0, 0)).y(),
            )
            match = QRect(
                QPoint(int(left + rect[0] * zoom), int(top + rect[1] * zoom)),
                QPoint(int(left + rect[2] * zoom), int(top + rect[3] * zoom)),
            ).adjusted(-6, -6, 6, 6)
            # Where the box would be at the top right.
            self._find_box_left = False
            self._place_find_box()
            if bar.geometry().intersects(match):
                self._find_box_left = True
                self._place_find_box()

        webengine.run_script(page, script, placed, world=webengine.STEED_WORLD)

    def _open_find(self):
        if not self._closing and self.tabs:
            self._find_box_left = False
            self.find_bar.set_page(
                self._visible_page(self.tabs[self.current_tab_index])
            )
            self.find_bar.open_find()

    def _sidebar_dragged(self):
        """The agent sidebar's edge (or a chatbot website's beside it) was
        dragged: its width is remembered."""
        preferences = getattr(self, "layout_preferences", None)
        if self._closing or preferences is None:
            return
        for dock in (
            getattr(self, "agent_sidebar", None),
            getattr(self, "web_chat_dock", None),
        ):
            if (
                dock is not None
                and not sip.isdeleted(dock)
                and dock.isVisible()
                and not dock.isFloating()
                and self.dockWidgetArea(dock)
                in (
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    Qt.DockWidgetArea.RightDockWidgetArea,
                )
                and dock.width() != preferences.sidebar_width
            ):
                self.remember_sidebar_width(dock.width())
                return

    def remember_sidebar_width(self, width):
        """The width you gave the agent sidebar, kept in the layout (Style →
        Layout's sidebar width, 300 to 800 px): every window opens it so wide,
        now and after a restart, as Chrome keeps its side panel's. Saved
        without laying the windows out again; each takes it the next time it
        docks the sidebar."""
        from browser.look.layout_preferences import (
            clean_width,
            preferences_from_config,
            save_preferences,
        )

        width = clean_width(int(width))
        saved = preferences_from_config(self.config)
        if saved.sidebar_width != width:
            saved.set_sidebar(saved.sidebar_side, width)
            save_preferences(self.config, saved)
        for owner in self.profile_manager.registry.owners:
            window = owner.parent()
            preferences = getattr(window, "layout_preferences", None)
            if preferences is not None and preferences.sidebar_width != width:
                preferences.set_sidebar(preferences.sidebar_side, width)

    def _frame_changed(self):
        """Moved, resized or maximized: saved with its tabs (a moment later,
        once), so it comes back there even after a crash."""
        if (
            getattr(self, "_tab_save_pending", None) is not False
            or self.tab_manager is None
            or self._closing
        ):
            return
        frame = self._current_frame()
        if frame is not None and frame != self.tab_manager.frame():
            self._schedule_tab_save()

    def _focus_page(self):
        if not self._closing and self.tabs:
            self._focus_tab_content(self.tabs[self.current_tab_index])

    def _focus_clicked_tab(self, index):
        """A tab clicked with the mouse: the keyboard goes to its page, as in
        other browsers (choosing a tab from the keyboard keeps it in the
        strip). After the click has been handled, once the tab is shown."""
        if not 0 <= index < len(self.tabs):
            return
        tab = self.tabs[index]
        QTimer.singleShot(
            0,
            lambda: (
                not self._closing
                and tab in self.tabs
                and tab is self.tabs[self.current_tab_index]
                and self._focus_tab_content(tab)
            ),
        )

    def _focus_tab_content(self, tab, field=False):
        """Give the keyboard to what the tab shows: Steed's page (with field,
        on the field it opens on, such as History's search box), a reader or
        agents panel, or the website."""
        if self._closing or tab not in self.tabs:
            return
        if tab.workspace_name:
            surface = tab.workspace_controller.surface
        else:
            panel = tab.native_panel or tab.reader_panel
            surface = getattr(panel, "surface", None)
        if hasattr(surface, "focus_content"):
            surface.focus_content(field)
        else:
            tab.setFocus()

    def _focus_changed(self, old, new):
        """Clicking into the other side makes it the current tab."""
        # Connected while the window is still being built.
        if sip.isdeleted(self) or getattr(self, "_closing", True) or new is None:
            return
        if new is self.address_bar.address_input:
            from browser.window import tips

            tips.offer(self, "address", self.address_bar)
        split = getattr(self, "split_tab", None)
        if (
            split is not None
            and split in self.tabs
            and split.parentWidget() is self.tab_container  # Not the Mini Player.
            and split.isAncestorOf(new)
        ):
            self._switch_tab(self.tabs.index(split))
