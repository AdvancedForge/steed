"""The window's part for its look: dark mode, the page style, the Lumen card
and glass bars, and painting the window."""

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QDockWidget

from browser import webengine
from browser.incognito import PRIVATE_NAME, is_private
from browser.look.chrome_style import (
    bar_stylesheet,
    browser_colors,
    menu_stylesheet,
    more_contrast,
    scrollbar_stylesheet,
)
from browser.surfaces.prompts import MessageBox as QMessageBox


class LookPart:
    """The window's look (a part of BrowserWindow)."""

    def apply_dark_mode(self):
        self._style_bookmarks_bar()
        self._apply_dark_mode()

    def _page_base_color(self):
        """The colour under Steed's own pages (root.css's --bg, or the page
        background you chose in Style), in this window's theme."""
        from PyQt6.QtGui import QColor

        from browser.look.page_style import palette

        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        dark = styles.dark(profile)
        try:
            # As the pages wear them now: the New Tab photo's, then yours.
            colors = {
                **styles.base_palette(profile, dark),
                **styles.own_colors(profile),
            }
        except (OSError, ValueError, KeyError):
            colors = palette(dark)
        color = QColor(colors.get("bg", ""))
        return color if color.isValid() else QColor("white")

    def _paint_page_base(self, tab, url):
        """What a tab shows before its page draws, and under a page that
        draws no background: Steed's colour for New Tab and Steed's pages,
        the engine's white for websites (which expect it, as in Chrome)."""
        from PyQt6.QtGui import QColor

        page = tab.page()
        if page is None or sip.isdeleted(page):
            return
        steed = (
            url.isEmpty()
            or url.scheme() == "steed"
            or getattr(tab, "workspace_name", None)
            or getattr(tab, "agent_panel", False)
        )
        color = self._page_base_color() if steed else QColor("white")
        if page.backgroundColor() != color:
            page.setBackgroundColor(color)

    def _apply_dark_mode(self):
        for tab in getattr(self, "tabs", ()):
            self._paint_page_base(tab, tab.url())
        styles = self.profile_manager.registry.page_style
        # The palette's fields and your own CSS's :root colours: the frame,
        # tabs and toolbar follow them as Steed's pages do (an accent alone
        # in your CSS changes only the accent: the photo's colours stay).
        own = styles.own_colors(self.profile_manager.current_profile_name)
        fields = styles.get(self.profile_manager.current_profile_name)["colors"]
        colors = own if fields or "bg" in own else {}
        if colors:
            from browser.look.page_style import palette

            chosen = {
                **palette(styles.dark(self.profile_manager.current_profile_name)),
                **colors,
            }
            self.setStyleSheet(
                "QWidget {background:" + chosen["bg"] + ";color:" + chosen["ink"] + ";}"
                "QLineEdit, QComboBox, QPushButton {background:"
                + chosen["surface"]
                + ";color:"
                + chosen["ink"]
                + ";border:1px solid "
                + chosen["border"]
                + ";padding:4px 8px;}"
                "QPushButton:hover {background:" + chosen["soft"] + ";}"
                "QMenu::item:selected {background:" + chosen["soft"] + ";}"
                "QMenu {menu-scrollable: 1;}"
            )
        elif self.profile_manager.registry.page_style.dark(
            self.profile_manager.current_profile_name
        ):
            self.setStyleSheet("""
                QMainWindow {background-color:#1e1e1e;color:#fff;}
                QWidget {background-color:#1e1e1e;color:#fff;}
                QLineEdit {background:#2d2d2d;color:#fff;border:1px solid #3d3d3d;padding:4px;}
                QPushButton {background:#2d2d2d;color:#fff;border:1px solid #3d3d3d;padding:4px 8px;}
                QPushButton:hover {background:#3d3d3d;}
                QPushButton:pressed {background:#1d1d1d;}
                QMenuBar {background:#1e1e1e;color:#fff;}
                QMenu {background:#2d2d2d;color:#fff;menu-scrollable:1;}
                QMenu::item:selected {background:#3d3d3d;}
                QStatusBar {background:#1e1e1e;color:#fff;}
            """)
        else:
            self.setStyleSheet("")

        sidebar = getattr(self, "agent_sidebar", None)
        if sidebar is not None:
            sidebar._apply_style()
        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        dark = styles.dark(profile)
        accent = None
        tint = (
            None
            if colors
            else self.profile_manager.registry.start_pages.theme_tint(profile)
        )
        if colors:
            from browser.look.contrast import is_dark

            toolbar = chosen["bg"]
            accent = colors.get("accent")
            # Light text on a dark background you chose, whatever the theme.
            dark = is_dark(toolbar)
        elif tint:  # Colours from the new tab's photo.
            from browser.look.chrome_style import tint_colors

            toolbar, accent = tint_colors(tint, dark)
        elif dark:
            toolbar = "#1e1e1e"
        else:
            toolbar = QApplication.palette().color(QPalette.ColorRole.Window).name()
        accent = own.get("accent", accent)
        style = styles.get(profile)
        glass, chosen = style["glass"], style["chrome"]
        # What the theme or photo gives (shown in Style), then the user's own.
        self.automatic_colors = browser_colors(toolbar, dark, accent, glass)
        colors = browser_colors(toolbar, dark, accent, glass, chosen)
        # Lumen, Steed's look, unless liquid glass (the photo) is chosen.
        # Lumen: the page as a card; with liquid glass it floats over the
        # frosted photo instead of the light.
        colors["lumen"] = True
        from browser.look import lumen

        # More contrast (Settings → View → Contrast, or the desktop's) for
        # the toolbar, the address field and the tab strip, as for the pages.
        if lumen.contrast(self.config) == "more":
            colors = more_contrast(colors)
        # Text size, for the sizes the bars' stylesheets give in pixels.
        colors["text_scale"] = lumen.text_scale(self.config)
        # And the toolbar's buttons and icons, with a size chosen.
        colors["icon_scale"] = lumen.icon_scale(self.config)
        colors["glide"] = not glass and lumen.level(self.config) != "minimal"
        if glass and not {"toolbar", "strip"} & set(chosen):
            colors.update(self._frost(profile, colors, dark))
        self.tab_bar.set_chrome(
            colors["toolbar"], dark, glass, colors["accent"], colors, sorted(chosen)
        )
        # Settings → View → Text size: the tab strip's titles and rows too.
        apply_text_scale = getattr(self.tab_bar, "apply_text_scale", None)
        if apply_text_scale is not None:
            apply_text_scale(
                lumen.text_scale(self.config), lumen.icon_scale(self.config)
            )
        # Incognito's New Tabs wear its mask in the tab strip.
        set_private = getattr(self.tab_bar, "set_private", None)
        if set_private is not None:
            name = self.profile_manager.current_profile_name
            set_private(
                ("private" if name == PRIVATE_NAME else "incognito")
                if is_private(name)
                else False
            )
        previous = getattr(self, "_shown_colors", None)
        self._shown_colors = colors
        fade = (
            previous is not None
            and self.isVisible()
            and previous.get("glass") == colors.get("glass")
            and (previous["toolbar"], previous["accent"])
            != (colors["toolbar"], colors["accent"])
        )
        if fade:  # A new photo's colours: ease into them.
            self._fade_colors(previous, colors)
        else:
            self._fade_stop()
            self.address_bar.apply_style(colors)
        if getattr(self, "find_bar", None) is not None:
            self.find_bar.apply_style(colors)
        self._style_page_bars(colors)
        bars = bar_stylesheet(colors)
        # Scroll bars in dialogs and panels match the web pages' ones.
        self.setStyleSheet(self.styleSheet() + scrollbar_stylesheet(colors))
        menus = menu_stylesheet(colors)
        for menu in (
            getattr(self, "browser_menu", None),
            *getattr(self, "_layout_menus", {}).values(),
        ):
            if menu is not None:
                menu.setStyleSheet(menus)
        self.menuBar().setStyleSheet(bars)
        self.status_bar.setStyleSheet(bars)
        self._apply_lumen(colors)
        self._restyle_surfaces()
        if hasattr(self, "layout_preferences"):
            self._apply_layout_text()

    def _restyle_surfaces(self):
        """Steed's open HTML parts (pages in tabs, the agent sidebar, dialogs,
        Settings) take new colours, style and motion now, not when reopened.
        (Each publishes only if something changed.)"""
        if getattr(self, "_closing", False):
            return
        for tab in getattr(self, "tabs", ()):
            controller = getattr(tab, "workspace_controller", None)
            if tab.workspace_name and controller is not None:
                # Settings names it _publish; the other pages publish.
                update = getattr(controller, "publish", None) or getattr(
                    controller, "_publish", None
                )
                if update is not None:
                    update()
        for host in getattr(self, "_html_dialogs", ()):
            if not sip.isdeleted(host) and not host.closed:
                host.publish()
        sidebar = getattr(self, "agent_sidebar", None)
        if sidebar is not None and not sip.isdeleted(sidebar):
            sidebar._publish()

    # ---------- Lumen: the page as a card in the light ----------

    def _apply_lumen(self, colors):
        from browser.look import lumen

        on = bool(colors.get("lumen"))
        self._lumen = on
        if on:
            self.setStyleSheet(self.styleSheet() + lumen.WINDOW_STYLE)
        from browser.look.page_style import lumen_settings

        styles = self.profile_manager.registry.page_style
        self._lumen_style = lumen_settings(
            styles.get(self.profile_manager.current_profile_name)["lumen"]
        )
        lumen.apply_font(QApplication.instance(), self._lumen_style["font"])
        # Settings → View → Text size, chosen: the window's Qt parts too.
        lumen.apply_text_size(QApplication.instance(), self.config)
        if not hasattr(self, "_card_corners"):
            self._card_corners = []
            self._light_animator = lumen.LightAnimator(self)
        # Compact mode is all page (the bars float over it): no card there.
        compact = getattr(getattr(self, "compact", None), "active", False)
        self._card_shown(
            on and not compact and not getattr(self, "_was_fullscreen", False)
        )
        if not on:
            self.light = None
            self.tab_bar.set_light(None)
            self.update()
            return
        if colors.get("glass"):
            # The frosted picture is the backdrop; the tab strip has its own.
            self._light_animator.goal = None
            self.light = lumen.Light.flat(colors)
            self.tab_bar.set_light(None)
            self.update()
            return
        self._refresh_light(animate=False)

    def _card_shown(self, shown):
        """The page as a floating card (Lumen), or edge to edge."""
        from browser.look import lumen

        style = getattr(self, "_lumen_style", {})
        margin = style.get("card_margin", lumen.CARD_MARGIN) if shown else 0
        self._card_margin = margin
        self.content_area.setContentsMargins(margin, 0, margin, margin)
        # Split view: the gap between its sides is as wide.
        divider = getattr(self, "split_divider", None)
        if divider is not None:
            divider.setFixedWidth(max(8, margin))
        # Docked panels (the agent sidebar…) are cards in the light too.
        for dock in self.findChildren(QDockWidget):
            self._card_dock(dock, shown)
        self._cards_on = shown and style.get("card_radius", lumen.CARD_RADIUS) > 0
        self._place_card_corners()

    def _card_dock(self, dock, shown):
        content = dock.widget()
        if content is None or sip.isdeleted(dock):
            return
        margin = getattr(self, "_card_margin", 0) if shown else 0
        left = self.dockWidgetArea(dock) == Qt.DockWidgetArea.LeftDockWidgetArea
        content.setContentsMargins(
            margin if left else 0, 0, 0 if left else margin, margin
        )
        if dock.property("lumenCard") != bool(shown):
            dock.setProperty("lumenCard", bool(shown))
            dock.style().unpolish(dock)
            dock.style().polish(dock)
            content.style().unpolish(content)
            content.style().polish(content)

    def _refresh_light(self, animate=True):
        """Light the window in the current site's colour (its icon's), or the
        browser's accent; it flows there unless motion is off."""
        if (
            not getattr(self, "_lumen", False)
            or getattr(self, "_closing", False)
            or self._shown_colors.get("glass")
        ):
            return
        from browser.look import lumen

        colors = self._shown_colors
        effects = lumen.level(self.config)
        if effects == "minimal":
            target = lumen.Light.flat(colors, getattr(self, "_lumen_style", {}))
        else:
            tab = self._current_browser_tab()
            site = None
            if tab is not None and tab.url().scheme() in ("http", "https"):
                # The colour the site declares for itself, else its icon's.
                site = getattr(tab, "theme_color", None) or lumen.site_color(tab.icon())
            style = getattr(self, "_lumen_style", {})
            target = lumen.Light.of(
                colors, site if style.get("follow_site", True) else None, style
            )
        if not target.same(self._light_animator.goal):
            self._light_animator.go(
                target, animate=animate and effects != "minimal" and self.isVisible()
            )
        self.tab_bar.set_light(
            {
                **target.css(),
                "origin": [self.tab_bar.x(), self.tab_bar.mapTo(self, QPoint()).y()],
                "size": [self.width(), self.height()],
                "motion": effects != "minimal",
            }
        )

    def _read_theme_color(self, tab):
        """A site's own colour (<meta name="theme-color">, the one for the
        current theme if it gives two) for the light around its page."""
        tab.theme_color = None
        if tab.url().scheme() not in ("http", "https"):
            return
        from browser.look import lumen

        def found(value):
            if sip.isdeleted(tab) or self._closing:
                return
            tab.theme_color = lumen.theme_color(value)
            if tab is self._current_browser_tab():
                self._refresh_light()

        webengine.run_script(
            tab.page(),
            "(() => { for (const m of document.querySelectorAll('meta[name=theme-color]')) {"
            " if (!m.media || matchMedia(m.media).matches) return m.content; } return null; })()",
            found,
            world=webengine.STEED_WORLD,
        )

    def light_changed(self):
        """The light moved on a step: repaint everything outside the page."""
        from PyQt6.QtGui import QRegion

        card = self._card_rect()
        self.update(
            QRegion(self.rect()).subtracted(QRegion(card.adjusted(16, 16, -16, -16)))
        )
        for corner in getattr(self, "_card_corners", ()):
            corner.update()

    def _card_rect(self):
        area = self.content_area
        inner = area.contentsRect()
        return QRect(area.mapTo(self, inner.topLeft()), inner.size())

    @property
    def card_radius(self):
        from browser.look.lumen import CARD_RADIUS

        return getattr(self, "_lumen_style", {}).get("card_radius", CARD_RADIUS)

    def _cards(self):
        """The cards floating in the light, in window coordinates: the page
        (each side of split view) and docked panels."""
        if not getattr(self, "_lumen", False) or getattr(
            self, "_was_fullscreen", False
        ):
            return []
        cards = []
        if self.split_tab is not None:
            for tab in self.tabs:
                if tab.isVisible() and tab.parentWidget() is self.tab_container:
                    cards.append(QRect(tab.mapTo(self, QPoint()), tab.size()))
        if not cards:
            cards.append(self._card_rect())
        for dock in self.findChildren(QDockWidget):
            content = dock.widget()
            if (
                dock.isVisible()
                and not dock.isFloating()
                and content is not None
                and dock.property("lumenCard")
            ):
                inner = content.contentsRect()
                cards.append(QRect(content.mapTo(self, inner.topLeft()), inner.size()))
        return [card for card in cards if card.width() > 0 and card.height() > 0]

    def _place_card_corners(self):
        from browser.look.lumen_widgets import CardCorner

        cards = self._cards() if getattr(self, "_cards_on", False) else []
        radius = self.card_radius
        corners = self._card_corners
        while len(corners) < 4 * len(cards):
            corners.append(CardCorner(self, ("tl", "tr", "bl", "br")[len(corners) % 4]))
        for index, corner in enumerate(corners):
            if index >= 4 * len(cards):
                corner.hide()
                continue
            card = cards[index // 4]
            corner.resize(radius, radius)
            x = card.left() if "l" in corner.corner else card.right() + 1 - radius
            y = card.top() if "t" in corner.corner else card.bottom() + 1 - radius
            corner.move(x, y)
            corner.show()
            corner.raise_()
            corner.update()

    def paintEvent(self, event):
        light = getattr(self, "light", None)
        if light is None or not getattr(self, "_lumen", False):
            return super().paintEvent(event)
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QPainter

        painter = QPainter(self)
        self.paint_backdrop(painter, QRectF(event.rect()))
        painter.end()

    def paint_backdrop(self, painter, rect, origin=None):
        """The light, and the page card's shadow and rim, into rect; the
        painter's (0, 0) is `origin` in the window (corner pieces paint
        their bit of the same picture)."""
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen

        origin = origin or QPointF(0, 0)
        radius = self.card_radius
        shadow = getattr(self, "_lumen_style", {}).get("card_shadow", 100) / 100
        frosted = getattr(self, "_glass_backdrop", None)
        if self._shown_colors.get("glass") and frosted is not None:
            painter.fillRect(rect, QColor(self._shown_colors["toolbar"]))
            painter.drawImage(rect, frosted, rect.translated(origin))
        else:
            self.light.paint(painter, rect, self.size(), origin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(rect)
        painter.translate(-origin)
        dark = bool(self._shown_colors.get("dark"))
        for card in map(QRectF, self._cards()):
            for step, alpha in enumerate(
                (46, 30, 19, 11, 6, 3) if dark else (22, 14, 8, 4, 2)
            ):
                shade = QPainterPath()
                grown = card.adjusted(-step, -step + 1, step, step + 2)
                shade.addRoundedRect(grown, radius + step, radius + step)
                painter.setPen(
                    QPen(QColor(0, 0, 0, min(255, round(alpha * shadow))), 1.2)
                )
                painter.drawPath(shade)
            rim = QPainterPath()
            rim.addRoundedRect(
                card.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 0.5, radius + 0.5
            )
            painter.setPen(
                QPen(QColor(255, 255, 255, 26) if dark else QColor(20, 30, 50, 30), 1)
            )
            painter.drawPath(rim)
        focused = self._focused_card()
        if focused is not None:
            # Split view: the side you are on glows in the accent.
            accent = QColor(self._shown_colors.get("accent") or "#8caaff")
            # Lit: a muted accent (a photo's) would vanish in the dark gap.
            hue, saturation, value, _ = accent.getHsvF()
            accent = QColor.fromHsvF(
                max(hue, 0.0),
                max(saturation, 0.5),
                max(value, 0.95) if dark else min(value, 0.75),
            )
            for step, alpha in enumerate((235, 120, 60, 28, 12)):
                glow = QPainterPath()
                grown = focused.adjusted(
                    -step - 0.5, -step - 0.5, step + 0.5, step + 0.5
                )
                glow.addRoundedRect(grown, radius + step + 0.5, radius + step + 0.5)
                accent.setAlpha(alpha)
                painter.setPen(QPen(accent, 1.6 if step == 0 else 1.2))
                painter.drawPath(glow)
        painter.restore()

    def _focused_card(self):
        """In split view with cards, the current side's card (window
        coordinates), else None."""
        from PyQt6.QtCore import QRectF

        if self.split_tab is None or not getattr(self, "_cards_on", False):
            return None
        if not 0 <= self.current_tab_index < len(self.tabs):
            return None
        tab = self.tabs[self.current_tab_index]
        if not tab.isVisible() or tab.parentWidget() is not self.tab_container:
            return None
        return QRectF(QRect(tab.mapTo(self, QPoint()), tab.size()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Glass bars show the picture at the window's size: redo them once
        # the resizing stops.
        if getattr(self, "_frost_cache", None) is not None:
            timer = getattr(self, "_frost_timer", None)
            if timer is None:
                timer = self._frost_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(250)
                timer.timeout.connect(self._resized)
            timer.start()

    def _resized(self):
        if self._closing:
            return
        self._canvas_moved = False
        self.apply_dark_mode()
        if self._canvas_moved:
            self._refresh_newtabs()

    def _fade_colors(self, old, new, duration=420):
        """Change the toolbar's colours smoothly from old to new (the tab
        strip eases along with a CSS transition)."""
        from PyQt6.QtCore import QEasingCurve, QVariantAnimation

        from browser.look.chrome_style import mix

        self._fade_stop()

        def blend(amount):
            mixed = dict(new)
            for key, value in new.items():
                before = old.get(key)
                if (
                    isinstance(value, str)
                    and isinstance(before, str)
                    and value.startswith("#")
                    and before.startswith("#")
                    and len(value) == len(before) == 7
                ):
                    mixed[key] = mix(before, value, amount)
            return mixed

        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def step(amount):
            if not self._closing:
                colors = blend(float(amount))
                self.address_bar.apply_style(colors)
                self.address_bar.colors = new  # The colours it is heading for.
                bars = bar_stylesheet(colors)
                self.menuBar().setStyleSheet(bars)
                self.status_bar.setStyleSheet(bars)

        def finished():
            step(1.0)
            if getattr(self, "_fade", None) is animation:
                self._fade = None
            animation.deleteLater()

        animation.valueChanged.connect(step)
        animation.finished.connect(finished)
        self._fade = animation
        self.address_bar.colors = new  # Readable at once; painting catches up.
        animation.start()

    def _style_page_bars(self, colors):
        from browser.look.chrome_style import page_bar_stylesheet

        sheet = page_bar_stylesheet(colors)
        assistant = getattr(self, "password_assistant", None)
        tip = getattr(self, "_tip", None)  # A tip shown as a bar (TipBar).
        if tip is not None and (sip.isdeleted(tip) or not getattr(tip, "bar", False)):
            tip = None
        for bar in (
            getattr(assistant, "bar", None),
            getattr(self, "passkey_bar", None),
            getattr(self, "store_bar", None),
            getattr(self, "page_access_bar", None),
            getattr(self, "keyword_bar", None),
            tip,
        ):
            if bar is not None:
                bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
                bar.setStyleSheet(sheet)
        live = getattr(self, "live_bar", None)
        if live is not None:
            # The agent's banner over the page: the same colours, as a
            # rounded card edged in the accent, so it reads as Steed's.
            live.setStyleSheet(
                sheet.replace("QFrame#PasswordBar", "QFrame#AgentControlBar")
                + "QFrame#AgentControlBar { border: 1px solid "
                + colors["accent"]
                + "; border-radius: 16px; }"
            )

    def _fade_stop(self):
        animation = getattr(self, "_fade", None)
        if animation is not None:
            animation.stop()
            animation.deleteLater()
            self._fade = None

    def _frost(self, profile, colors, dark):
        """The New Tab picture as the background of the whole window: the
        bars (above the page, beside it, or over it in compact mode) show it
        frosted, the New Tab page the rest, lined up. {"frost_menu",
        "frost_toolbar": file paths, "frost_strip": a data URL}, or {}
        without a picture."""
        import base64
        import hashlib

        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRect

        from browser.look.chrome_style import glass_canvas

        pages = self.profile_manager.registry.start_pages
        found = pages.background_image(profile)
        if found is None:
            return {}

        def place(widget, shown=True):
            if not shown or widget.isHidden() or widget.width() < 1:
                return None
            return QRect(widget.mapTo(self, QPoint(0, 0)), widget.size())

        content = self.tab_container.mapTo(self, QPoint(0, 0))
        width = max(self.width(), 1)
        # The whole window: tabs on the side reach below the page (its
        # card's margin), and a picture ending at the page left them a black
        # band there.
        height = max(
            self.height(), content.y() + self.tab_container.height(), content.y() + 1
        )
        regions = {
            "menu": place(self.menuBar(), self.menuBar().isVisible()),
            "strip": place(self.tab_bar),
            "toolbar": place(self.address_bar),
        }
        regions = {name: rect for name, rect in regions.items() if rect is not None}
        # Lumen: the whole window behind the page card (its margins and
        # corners show the same frosted picture as the bars).
        regions["window"] = QRect(0, 0, width, height)
        # The New Tab page shifts its picture by where it starts.
        canvas = (content.x(), content.y(), width, height)
        if pages.canvas != canvas:
            # Pages render with it from now on (style changes reload them);
            # after a resize, _resized shows open ones again.
            pages.canvas = canvas
            self._canvas_moved = True
        key = (
            found[0],
            canvas,
            tuple((name, rect.getRect()) for name, rect in regions.items()),
            dark,
        )
        if getattr(self, "_frost_cache", (None,))[0] == key:
            self._glass_backdrop = self._frost_cache[2]
            return self._frost_cache[1]
        pieces = glass_canvas(found[1], width, height, regions, dark, ("toolbar",))
        self._glass_backdrop = pieces.get("window")
        folder = self.config.config_dir / "frost"
        folder.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha1(repr(key).encode()).hexdigest()[:16]
        result = {}
        for part in ("menu", "toolbar"):
            if part in pieces:
                path = folder / f"{part}-{name}.png"
                pieces[part].save(str(path))
                result["frost_" + part] = path.as_posix()
        if "strip" in pieces:
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            pieces["strip"].save(buffer, "JPEG", 85)
            result["frost_strip"] = "data:image/jpeg;base64," + base64.b64encode(
                bytes(data)
            ).decode("ascii")
        # Earlier slices: no longer shown (stylesheets name the new files).
        for old in folder.glob("*.png"):
            if name not in old.name:
                old.unlink(missing_ok=True)
        self._frost_cache = (key, result, self._glass_backdrop)
        return result

    def _desktop_contrast_changed(self):
        """The desktop's high contrast, text size or font, changed: Steed's
        pages and its own Qt parts follow them (unless Settings → View →
        Contrast or Text size, or Style's font, says otherwise)."""
        from browser.look.lumen import (
            desktop_contrast,
            desktop_text_scale,
            follow_desktop_font,
        )

        if sip.isdeleted(self) or self._closing:
            return
        # First the font: the text size is read from it.
        font = follow_desktop_font(QApplication.instance())
        contrast, text = desktop_contrast(), desktop_text_scale()
        follows = (
            (
                contrast != self._desktop_contrast
                and self.config.get("contrast", "auto") == "auto"
            )
            or (
                text != getattr(self, "_desktop_text", text)
                and self.config.get("text_size", "auto") == "auto"
            )
            # Its typeface or size: the window's Qt parts take it as at start.
            or font != getattr(self, "_desktop_font", font)
        )
        self._desktop_contrast, self._desktop_text = contrast, text
        self._desktop_font = font
        if follows:
            self.apply_dark_mode()
            self._start_page_changed(self.profile_manager.current_profile_name)

    def _set_bar(self, name, visible):
        styles = self.profile_manager.registry.page_style
        profile = self.profile_manager.current_profile_name
        value = styles.get(profile)
        value[name] = visible
        try:
            styles.save(profile, value)
        except (OSError, ValueError):
            QMessageBox.warning(self, "Appearance", "Appearance could not be saved.")
            self._apply_page_style()

    def _reset_page_style(self):
        from PyQt6.QtWidgets import QMessageBox as NativeMessageBox

        from browser.look.page_style import DEFAULTS

        previous = self.styleSheet()
        self.setStyleSheet("")
        try:
            decision = NativeMessageBox.question(
                self,
                "Reset page style?",
                "Reset the root CSS, theme, bar visibility and loading indicator for this profile? Custom page HTML and images are preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
        finally:
            self.setStyleSheet(previous)
        if decision != QMessageBox.StandardButton.Yes:
            return
        try:
            self.profile_manager.registry.page_style.save(
                self.profile_manager.current_profile_name, DEFAULTS
            )
        except (OSError, ValueError):
            QMessageBox.warning(self, "Appearance", "Page style could not be reset.")

    def _apply_page_style(self):
        if self._closing:
            return
        value = self.profile_manager.registry.page_style.get(
            self.profile_manager.current_profile_name
        )
        self.menu_bar_action.setChecked(value["menu_bar"])
        self.status_bar_action.setChecked(value["status_bar"])
        self.glass_action.setChecked(value["glass"])
        self.compact_action.setChecked(value["compact"])
        if getattr(self, "compact", None) is None:
            from browser.window.compact_mode import CompactChrome

            self.compact = CompactChrome(self)
        if self.compact.active != value["compact"]:
            self.compact.enable(value["compact"])
            self._fit_bookmarks_bar()
            self._update_loading_indicator()
            # The page now starts higher or lower: redo the glass picture.
            QTimer.singleShot(0, self._resized)
        if not self.isFullScreen():
            self.menuBar().setVisible(value["menu_bar"])
            self.status_bar.setVisible(self._status_bar_wanted())
        indicator = self.loading_indicator
        indicator.setTextVisible(value["loading_percent"])
        indicator.setFormat("%p%")
        indicator.setFixedHeight(
            max(18 if value["loading_percent"] else 1, value["loading_height"])
        )
        indicator.setStyleSheet(
            "QProgressBar { border: 0; border-radius: 0; background: transparent; text-align: center; }"
            "QProgressBar::chunk { border-radius: 0; background: "
            + value["loading_color"]
            + "; }"
        )
        self._update_loading_indicator()

    def _appearance_changed(self):
        if self._closing:
            return
        self.apply_dark_mode()
        self._apply_page_style()
        if self.settings_dialog is not None:
            self.settings_dialog.refresh()
        for tab in self.tabs:
            if tab.workspace_name and tab.workspace_name != "settings":
                tab.workspace_controller.publish()
        self._start_page_changed(self.profile_manager.current_profile_name)
