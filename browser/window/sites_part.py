"""The window's part for the site you're on: the site menu, security and
certificates, permissions and storage access, zoom and site settings."""

import logging
import secrets
import time
from datetime import date
from urllib.parse import parse_qsl

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtWidgets import QDialog

from browser import i18n, webengine
from browser.i18n import fill, tr
from browser.newtab.start_pages import NEW_TAB
from browser.profiles.media_dialog import DesktopMediaDialog
from browser.profiles.permission_service import PermissionService
from browser.profiles.site_permissions import FEATURES
from browser.profiles.site_settings import site_key
from browser.surfaces.prompts import MessageBox as QMessageBox

logger = logging.getLogger(__name__)


class SitesPart:
    """The site menu, permissions, zoom and site settings (a part of
    BrowserWindow)."""

    def _zoom(self, direction=0):
        from browser.tabs.tab_map import focus_in

        if direction < 0 and not self._closing and focus_in(self.tab_bar):
            # Ctrl+− on the tab strip zooms out to the tab map.
            self.show_tab_map()
            return
        if not self._closing and self.tabs:
            tab = self.tabs[self.current_tab_index]
            tab.zoom_offer = None  # Your own zoom answers the offer.
            factor = self.navigation.zoom(self._visible_page(tab), direction)
            host = site_key(tab.url())
            if host and not tab.workspace_name:
                if direction == 0 and getattr(tab, "auto_zoomed", None):
                    # Resetting an automatic zoom turns it off for the site.
                    self._site_settings().set(host, "auto_zoom", "block")
                tab.auto_zoomed = None
                # Remembered for the site, as other browsers do.
                self._site_settings().set(host, "zoom", factor)
            self._update_zoom()

    def _site_settings(self):
        return self.profile_manager.registry.site_settings(
            self.profile_manager.current_profile_name,
            self.profile_manager.current_profile,
        )

    def _apply_site_settings(self, page, url):
        """JavaScript, autoplay and pop-ups for the site a page is going to."""
        if self._closing or sip.isdeleted(page):
            return
        host = site_key(url)
        values = self._site_settings().get(host)
        webengine.set_options(
            page.settings(),
            javascript=values["javascript"] == "allow",
            media_needs_gesture=values["autoplay"] == "block",
            # Off, Chromium's pop-up blocker stops windows opened without a click.
            scripts_open_windows=values["popups"] == "allow",
        )
        page.site_host = host

    def _apply_site_zoom(self, tab):
        """Each site keeps its zoom; a tab moving to another site takes that one."""
        host = site_key(tab.url())
        if host is None or tab.workspace_name or getattr(tab, "zoom_host", "") == host:
            return
        tab.zoom_host = host
        tab.auto_zoomed = tab.zoom_offer = None
        tab.setZoomFactor(self._site_settings().get(host)["zoom"])
        if self.tabs and tab is self.tabs[self.current_tab_index]:
            self._update_zoom()

    def _show_site_menu(self):
        """The site icon's menu: this site's zoom, JavaScript, autoplay, pop-ups."""
        from PyQt6.QtWidgets import QMenu

        from browser.profiles import site_settings

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        host = site_key(tab.url())
        if host is None or tab.workspace_name:
            return
        store = self._site_settings()
        values = store.get(host)
        menu = QMenu(self)
        secure = tab.url().scheme() == "https"
        name = tab.url().host() or host
        menu.setTitle(name)
        menu.setProperty("steed_plain", True)
        # First: whether anyone can listen in, then how this page is
        # protected (as Firefox's shield says it): a header block of status
        # lines with their icons, at full strength (as greyed-out rows they
        # read as disabled: design review), then the switches.
        heading = menu.addAction(
            "Connection is secure" if secure else "Connection is not secure"
        )
        heading.setEnabled(False)
        heading.setProperty("steed_header", True)
        heading.setProperty("steed_icon", "lock" if secure else "unlocked")
        heading.setProperty("steed_tone", "good" if secure else "warn")
        blocker = self.adblock
        for line in self._protection_lines(tab):
            status = menu.addAction(line)
            status.setEnabled(False)
            status.setProperty("steed_header", True)
            status.setProperty("steed_icon", "shield")
            if line[:1].isdigit() or line.startswith("Fingerprinting"):
                status.setProperty("steed_tone", "good")
        menu.addSeparator()
        if secure:
            menu.addAction("Certificate…").triggered.connect(
                lambda: self._show_certificate(name, tab.url().port(443))
            )
        # The protection's switch: ad blocking on this site, on or off (the
        # page loads again).
        if blocker.applies_now():
            here = menu.addAction("Block ads and trackers here")
            here.setCheckable(True)
            here.setChecked(not blocker.host_excluded(tab.url().host().lower()))
            here.setStatusTip(
                "Off: nothing is blocked on this site's pages, for a site that "
                "doesn't work with blocking. The page loads again."
            )
            here.toggled.connect(lambda on: self._set_site_adblock(tab, on))
        menu.addSeparator()
        for key, label in site_settings.LABELS.items():
            text = (
                label
                if label.startswith("JavaScript")
                else label[:1].lower() + label[1:]
            )
            action = menu.addAction(f"Allow {text}")
            action.setCheckable(True)
            action.setChecked(values[key] == "allow")
            action.toggled.connect(
                lambda allowed, key=key: self._set_site_setting(
                    tab, host, key, "allow" if allowed else "block"
                )
            )
        # Embedded sign-ins, videos and comments that need their cookies.
        cookies = menu.addAction("Allow third-party cookies")
        cookies.setCheckable(True)
        if self.config.get("block_third_party_cookies", False):
            cookies.setChecked(values["third_party_cookies"] == "allow")
            cookies.setStatusTip(
                "Let other sites' content in this site's pages, such as a "
                "sign-in or video, keep its cookies"
            )
            cookies.toggled.connect(
                lambda allowed: self._set_site_setting(
                    tab, host, "third_party_cookies", "allow" if allowed else "block"
                )
            )
        else:
            cookies.setChecked(True)
            cookies.setEnabled(False)
            cookies.setStatusTip(
                "Allowed on every site: Block third-party cookies is off in "
                "Settings → Privacy & security"
            )
        grants = site_settings.grants_on(store.sites, host)
        if self.config.get("block_third_party_cookies", False) and grants:
            # Sites you let use their cookies on this site when they asked
            # (Storage Access): one item each, by its name alone (a long one
            # fits), and until when (30 days from then), to take it back.
            frames = menu.addMenu(tr("Frames allowed their cookies"))
            for where, embedded, until in grants:
                ends = i18n.date(date.fromtimestamp(until))
                granted = frames.addAction(embedded)
                granted.setProperty("steed_user_text", True)
                granted.setProperty("steed_detail", fill(tr("Until {date}"), date=ends))
                granted.setCheckable(True)
                granted.setChecked(True)
                granted.setStatusTip(
                    fill(
                        tr(
                            "{site}'s frames may use its cookies on this site until "
                            "{date}: you allowed it when it asked. Uncheck to take "
                            "it back"
                        ),
                        site=embedded,
                        date=ends,
                    )
                )
                granted.toggled.connect(
                    lambda on, where=where, embedded=embedded: self._set_storage_access(
                        tab, where, embedded, on
                    )
                )
        zoom = round(values["zoom"] * 100)
        reset = menu.addAction(f"Reset zoom ({zoom}%)")
        reset.setEnabled(zoom != 100)
        reset.triggered.connect(lambda: store.set(host, "zoom", 1.0))
        menu.addSeparator()
        rules = menu.addMenu("Always open in profile")
        chosen = self.site_profile(host)
        for name_ in [None, *[p for p in self.profile_manager.list_profiles()]]:
            action = rules.addAction(name_ or "No rule")
            action.setCheckable(True)
            action.setChecked(chosen == name_)
            action.triggered.connect(
                lambda _=False, name_=name_: self.set_site_profile(host, name_)
            )
        from browser.profiles import container_tabs

        container_tabs.add_site_rules(self, menu, host)
        if not self.profile_manager.is_private():
            self._add_agent_site_menu(menu, tab.url().host() or host)
        # Short enough for the menu's width (the longer name was cut off).
        forget = menu.addAction("Forget site when tabs close")
        forget.setStatusTip(
            "Delete this site's cookies and site data when its last tab closes"
        )
        forget.setCheckable(True)
        forget.setChecked(values["forget"] == "forget")
        forget.toggled.connect(
            lambda on: store.set(host, "forget", "forget" if on else "keep")
        )
        menu.addAction("Clear data for this site…").triggered.connect(
            lambda: self.clear_site_data(host)
        )
        clear = menu.addAction("Reset settings for this site")
        clear.setEnabled(bool(store.changed_keys(host)))
        clear.triggered.connect(lambda: self._clear_site_settings(tab, host))
        menu.addAction("Website permissions…").triggered.connect(
            lambda: self._open_management("permissions")
        )
        self.site_menu = menu
        field = self.address_bar.address_input
        self._show_html_menu(menu, field.mapToGlobal(field.rect().bottomLeft()))

    def _set_site_adblock(self, tab, on):
        """The site menu's switch: blocking on this site's pages, or the site
        on the list of sites to leave alone (Settings → Ad blocking shows
        it); the page loads again with it."""
        from browser.privacy.privacy import site_of

        host = tab.url().host().lower()
        if not host:
            return
        sites = [
            site
            for site in self.config.get("adblock_exceptions", []) or []
            if isinstance(site, str) and site.strip()
        ]
        if on:
            # Whatever entry covered it (the site, or a parent domain).
            sites = [site for site in sites if not self._covers(site, host)]
        elif not any(self._covers(site, host) for site in sites):
            sites.append(site_of(host))
        self.config.set("adblock_exceptions", sorted(set(sites)))
        self.adblock.refresh_settings()
        if not sip.isdeleted(tab) and tab in self.tabs:
            tab.reload()

    @staticmethod
    def _covers(site, host):
        site = site.strip().lower().lstrip(".")
        return host == site or host.endswith("." + site)

    def _protection_lines(self, tab):
        """The site menu's protection lines: ads and trackers blocked on the
        page (or why none are), and fingerprinting protection when it is on."""
        blocker = self.adblock
        if not blocker.applies_now():
            lines = ["Ad blocking is off"]
        elif blocker.host_excluded(tab.url().host().lower()):
            lines = ["Ad blocking is off for this site"]
        else:
            count = blocker.blocked_on(tab.url()) or 0
            lines = [
                "Nothing blocked on this page"
                if not count
                else "1 ad or tracker blocked"
                if count == 1
                else f"{count:,} ads and trackers blocked"
            ]
        if self.config.get("resist_fingerprinting", False):
            lines.append("Fingerprinting protection on")
        return lines

    def _add_agent_site_menu(self, menu, host):
        """The site icon's Agents on This Site: Follow the mode, Ask every
        time, Don't ask or Never (a site rule over your mode, as Agent
        permissions lists them)."""
        from browser.agents.access import access_levels

        try:
            site = access_levels.clean_site(host)
        except ValueError:
            return
        entry = access_levels.site_entry(self.config, site)
        chosen = entry["rule"] if entry is not None else "mode"
        mode = access_levels.MODES[access_levels.agent_mode(self.config)][0]
        agents = menu.addMenu("Agents on this site")
        for rule, label in access_levels.SITE_RULES.items():
            text = f"{label} ({mode})" if rule == "mode" else label
            if rule == chosen and entry is not None and entry["site"] != site:
                text += " · from your list"
            action = agents.addAction(text)
            action.setCheckable(True)
            action.setChecked(rule == chosen)
            action.triggered.connect(
                lambda _=False, rule=rule: self._set_agent_site_rule(site, rule)
            )

    def _set_agent_site_rule(self, site, rule):
        from browser.agents.access import access_levels

        if rule == "mode":
            access_levels.remove_site(self.config, site)
            if access_levels.site_entry(self.config, site) is not None:
                # A word on the list (*bank*) still speaks for it: this site
                # gets its own rule, to follow the mode.
                access_levels.set_site_rule(self.config, site, "mode")
        else:
            access_levels.set_site_rule(self.config, site, rule)
        self.profile_manager.registry.settings_changed.emit()

    def _show_certificate(self, host, port=443):
        """The site's certificate: who it was issued to and by, and when it
        expires (Steed asks the server for it again, as the page did)."""
        from PyQt6.QtCore import QCryptographicHash
        from PyQt6.QtNetwork import QSslCertificate, QSslSocket

        socket = QSslSocket(self)
        self._certificate_socket = socket
        info = QSslCertificate.SubjectInfo
        answered = []

        def who(certificate, issuer=False):
            read = certificate.issuerInfo if issuer else certificate.subjectInfo
            name = ", ".join(read(info.CommonName)) or "(no name)"
            group = ", ".join(read(info.Organization))
            return f"{name} ({group})" if group else name

        def shown():
            answered.append(True)
            chain = socket.peerCertificateChain()
            problems = [e.errorString() for e in socket.sslHandshakeErrors()]
            socket.abort()
            if not chain:
                QMessageBox.information(
                    self, f"Certificate for {host}", "The site sent no certificate."
                )
                return
            first = chain[0]
            fingerprint = (
                bytes(first.digest(QCryptographicHash.Algorithm.Sha256).toHex(b":"))
                .decode()
                .upper()
            )
            lines = [
                f"Issued to: {who(first)}",
                f"Issued by: {who(first, issuer=True)}",
                "Valid from "
                + first.effectiveDate().toString("d MMM yyyy")
                + " to "
                + first.expiryDate().toString("d MMM yyyy"),
                f"Certificates in the chain: {len(chain)}",
                f"SHA-256 fingerprint: {fingerprint}",
            ]
            if problems:
                lines.append("Problems: " + "; ".join(problems))
            else:
                lines.append("Verified: the certificate is valid for this site.")
            QMessageBox.information(self, f"Certificate for {host}", "\n".join(lines))

        def failed(*_):
            if answered:
                return  # Closed after it answered: nothing went wrong.
            answered.append(False)
            QMessageBox.information(
                self,
                f"Certificate for {host}",
                f"The certificate could not be fetched: {socket.errorString()}",
            )

        socket.encrypted.connect(shown)
        socket.errorOccurred.connect(failed)
        socket.ignoreSslErrors()  # Shown below as problems, not refused.
        socket.connectToHostEncrypted(host, port)

    def _set_site_setting(self, tab, host, key, value):
        self._site_settings().set(host, key, value)
        # The page loaded with the old setting; reload so it takes effect.
        if tab in self.tabs and site_key(tab.url()) == host:
            tab.reload()

    def _clear_site_settings(self, tab, host):
        reload = any(key != "zoom" for key in self._site_settings().changed_keys(host))
        self._site_settings().clear(host)
        if reload and tab in self.tabs and site_key(tab.url()) == host:
            tab.reload()

    # Typical text smaller than this is enlarged toward READABLE_TEXT_PX.
    SMALL_TEXT_PX = 13

    READABLE_TEXT_PX = 15

    MAX_AUTO_ZOOM = 1.5

    TEXT_SIZE = """(() => {
      const sizes = [];
      for (const node of document.querySelectorAll('p, li, td, dd, blockquote, article, main')) {
        const text = (node.innerText || '').trim();
        if (text.length < 40 || !node.getClientRects().length) continue;
        sizes.push(parseFloat(getComputedStyle(node).fontSize));
        if (sizes.length >= 200) break;
      }
      if (sizes.length < 3) return 0;
      sizes.sort((a, b) => a - b);
      return sizes[Math.floor(sizes.length / 2)];
    })()"""

    def _auto_zoom_small_text(self, tab):
        """Offer to enlarge a page whose typical text is tiny, unless the site
        has a zoom: the toolbar's zoom button offers it, and nothing moves
        until you take it."""
        from browser.navigation.navigation_service import ZOOM_LEVELS

        url = tab.url()
        host = site_key(url)
        had_offer = getattr(tab, "zoom_offer", None)
        tab.zoom_offer = None  # Each page is measured for itself.
        if had_offer and tab is self.tabs[self.current_tab_index]:
            self._update_zoom()
        if (
            host is None
            or tab.workspace_name
            or not self.config.get("auto_zoom_small_text", True)
        ):
            return
        values = self._site_settings().get(host)
        if values["auto_zoom"] == "block" or values["zoom"] != 1.0:
            return

        def measured(size):
            if (
                self._closing
                or sip.isdeleted(tab)
                or tab.url() != url
                or not isinstance(size, (int, float))
                or not 0 < size < self.SMALL_TEXT_PX
            ):
                return
            wanted = min(self.MAX_AUTO_ZOOM, self.READABLE_TEXT_PX / size)
            zoom = next((z for z in ZOOM_LEVELS if z >= wanted - 0.001), wanted)
            zoom = min(zoom, self.MAX_AUTO_ZOOM)
            if zoom <= tab.zoomFactor() + 0.001:
                return
            tab.zoom_offer = zoom
            if tab is self.tabs[self.current_tab_index]:
                self._update_zoom()

        webengine.run_script(
            tab.page(), self.TEXT_SIZE, measured, world=webengine.STEED_WORLD
        )

    def _site_settings_changed(self, host):
        """Another window or the site menu changed a site: update its tabs."""
        for tab in self.tabs:
            if site_key(tab.url()) == host and not tab.workspace_name:
                tab.zoom_host = ""
                self._apply_site_zoom(tab)
                self._apply_site_settings(tab.page(), tab.url())

    def _accept_zoom_offer(self):
        """The toolbar's offer taken: the page zooms in, and the site keeps
        the zoom (Ctrl+0 then stops the offers for the site)."""
        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        zoom, tab.zoom_offer = getattr(tab, "zoom_offer", None), None
        host = site_key(tab.url())
        if zoom and host and not tab.workspace_name:
            self._site_settings().set(host, "zoom", zoom)  # Its tabs follow.
            tab.setZoomFactor(zoom)
            tab.auto_zoomed = zoom
        self._update_zoom()

    def _update_zoom(self):
        if not self._closing and self.tabs:
            tab = self.tabs[self.current_tab_index]
            percent = round(self._visible_page(tab).zoomFactor() * 100)
            offer = getattr(tab, "zoom_offer", None)
            self.address_bar.show_zoom(percent, round(offer * 100) if offer else 0)
            self.zoom_reset_action.setText(
                fill(tr("Reset zoom ({percent}%)"), percent=percent)
            )

    def _storage_access_asked(self, tab, message):
        """A frame from another site asked for its cookies (the Storage
        Access API) after a click in it, and Block third-party cookies kept
        them from it: offer to let that site's frames use them on the page's
        site, and no other's, as Chrome asks "Allow ... to use cookies on
        ...?" and grants the pair. Clicking the note allows it and loads the
        page again; the site menu lists it, to take it back."""
        from browser.desktop.notifications import dismiss_toasts, show_toast
        from browser.privacy.privacy import storage_access_asked

        site = storage_access_asked(message)
        if self._closing or site is None or sip.isdeleted(tab) or tab not in self.tabs:
            return
        host = site_key(tab.url())
        if host is None or site == host:
            return
        # Both by site (registrable domain), as Chrome grants: the provider's
        # other hosts, on any page of this site. A frame of this site is no
        # other site's.
        grant = webengine.registrable_domain(site)
        page_site = webengine.registrable_domain(host)
        if grant == page_site:
            return
        # Only a site with a frame in the page, whatever the message says.
        frames = webengine.frames(tab.page())[1:]
        if not any(frame.url().host().lower() == site for frame in frames):
            return
        from browser.profiles.site_settings import grants_on

        store = self._site_settings()
        if (
            not self.config.get("block_third_party_cookies", False)
            or store.get(host)["third_party_cookies"] == "allow"
            or any(embedded == grant for _, embedded, _ in grants_on(store.sites, host))
        ):
            return
        dismiss_toasts(self, "storage-access")
        show_toast(
            self,
            fill(tr("{site} asks to use its cookies here"), site=site),
            fill(
                tr(
                    "It may need them to sign you in on {host}. Click to let it "
                    "use them here for 30 days: only {site}, only on {page_site}. "
                    "The site menu takes it back."
                ),
                site=grant,
                host=host,
                page_site=page_site,
            ),
            on_click=lambda: self._set_storage_access(tab, host, grant, True),
            about="storage-access",
        )

    def _set_storage_access(self, tab, host, site, allowed):
        """Let site's frames use their cookies on host's site for 30 days
        (allowed), or no longer; the page loads again."""
        from browser.profiles.site_settings import GRANT_SECONDS

        sites = dict(self._site_settings().get(host)["storage_access"])
        if allowed:
            sites[site] = time.time() + GRANT_SECONDS
        else:
            sites.pop(site, None)
        self._site_settings().set(host, "storage_access", sites)
        # The page loaded with the old setting; reload so it takes effect.
        url = site_key(tab.url()) if tab in self.tabs else None
        if url is not None and webengine.registrable_domain(
            url
        ) == webengine.registrable_domain(host):
            tab.reload()

    def _page_closed_itself(self, tab):
        """window.close() from a page the engine lets close: one a script
        opened, such as a "Sign in with…" pop-up that has answered the page
        that opened it. Its tab closes, as in Chrome (the tab beside it, the
        one that opened it, is in front again). It isn't kept in Recently
        closed: you didn't close it. A moment later, out of the engine's
        call."""
        QTimer.singleShot(0, lambda: self._close_closed_page(tab))

    def _close_closed_page(self, tab):
        if not self._closing and not sip.isdeleted(tab) and tab in self.tabs:
            self._close_tab(self.tabs.index(tab), remember=False)

    def _security_key(self, request):
        """A site asks to use a security key (WebAuthn)."""
        if self._closing:
            request.cancel()
            return
        if getattr(self, "web_auth", None) is None:
            from browser.passwords.web_auth import WebAuthPrompts

            self.web_auth = WebAuthPrompts(self)
        self.passkey_bar.key_answered()  # Its own steps from here.
        self.web_auth.handle(request)

    # ---------- Permission & Download ----------
    def _connect_page_signals(self, page):
        PermissionService.connect_page(
            page,
            lambda permission: self._on_permission_requested(permission, page),
            self._on_desktop_media_requested,
        )
        page.fullScreenRequested.connect(
            lambda request: self._on_fullscreen_requested(request, page)
        )

    # The engine waits inside these callbacks and cannot load any page until
    # they return, including Steed's own HTML dialogs. A question asked here
    # would never appear (the window hung on "Opening settings interface…"),
    # so each answer is worked out a moment later; requests stay valid until
    # answered.
    def _on_permission_requested(self, permission, page=None):
        # The signal's object is only valid during the call; keep a copy.
        permission = webengine.keep_permission(permission)
        QTimer.singleShot(0, lambda: self._resolve_permission(permission, page))

    def _resolve_permission(self, permission, page=None):
        PermissionService.respond(
            permission,
            lambda origin, feature, answer: self._ask_permission(
                origin, feature, page, answer
            ),
            lambda: self._closing,
        )

    def _extension_name(self, origin):
        """ "Name (extension)" for an extension's pages, else None."""
        if origin.scheme() != "chrome-extension":
            return None
        try:
            installed = self.profile_manager.registry.extensions.listed(
                self.profile_manager.current_profile_name
            )
        except (AttributeError, ValueError, OSError):
            return None
        name = next(
            (e.get("name") for e in installed if e.get("id") == origin.host()), None
        )
        return f"{name} (extension)" if name else None

    def _ask_permission(self, origin, feature, page=None, answer=None):
        """Whether a site may use something (a QWebEnginePermission's type).
        True or False when that is settled at once: a choice you
        saved, a closing window. Otherwise the site is asked in a bubble under
        the address bar that never blocks the window or takes the keyboard:
        None is returned, and answer(allowed) is called once you choose (or
        the question goes, refused this time: its tab moved on or closed)."""
        feature = feature.name
        if (
            self._closing
            or feature not in FEATURES
            or (page is not None and sip.isdeleted(page))
        ):
            return False
        registry = self.profile_manager.registry
        profile = (
            page.profile() if page is not None else self.profile_manager.current_profile
        )
        try:
            context = registry.site_permission_context(profile)
            store = registry.site_permissions
            saved = {"key": context["key"], "private": context["private"]}
            if store.blocked(origin.toString(), feature, **saved):
                return False  # You blocked it: the site is not asked again.
            if store.allowed(origin.toString(), feature, **saved):
                return True
        except (OSError, ValueError):
            self._permission_unsafe()
            return False
        if answer is None:
            return False  # Nobody to tell later: refused.
        self.permission_bubbles.ask(
            origin, feature, page, answer, profile=profile, context=context
        )
        return None

    def _permission_chosen(self, question, choice):
        """You answered a site's bubble ("block", "once" or "always"), or it
        went unanswered (None): save what is to be kept, then answer the site.
        Nothing is saved or allowed once the window, the page or its profile
        has gone, or the profile's identity changed meanwhile."""
        registry = self.profile_manager.registry
        profile, page, context = question.profile, question.page, question.context
        current = (
            choice is not None
            and not self._closing
            and not sip.isdeleted(profile)
            and (page is None or not sip.isdeleted(page))
        )
        allowed = False
        try:
            if current and registry.site_permission_context(profile) == context:
                if choice in ("block", "always"):
                    registry.site_permissions.remember(
                        question.origin.toString(),
                        question.feature,
                        "profile",
                        decision="block" if choice == "block" else "allow",
                        **context,
                    )
                allowed = choice in ("once", "always")
        except (OSError, ValueError):
            self._permission_unsafe()
            allowed = False
        for answer in question.answers:
            answer(allowed)

    def _permission_unsafe(self):
        if not self._closing:
            QMessageBox.warning(
                self,
                "Website permission",
                "Could not safely read or save this permission. Access was denied.",
            )

    def _present_bubble(self, dialog):
        """A small window over this one that never takes the keyboard or
        the window from you (a website's question)."""
        from browser.surfaces.html_dialog import HtmlDialog
        from browser.surfaces.interface_mode import native

        if native():
            dialog.setWindowFlags(
                Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
            )
            if dialog.popup_anchor is not None:
                dialog.move(dialog.popup_anchor)
            QDialog.show(dialog)
            return dialog
        host = dialog.presentation_host()
        if host is None:
            host = HtmlDialog(dialog, self, anchor=dialog.popup_anchor)
            dialog._html_host = host
            host.finished.connect(host.deleteLater)
        host.show()
        return host

    # ---------- Tab Group UI ----------
    def _asked_address(self, tab, url) -> str:
        """The address the page showing url was asked for, before its site
        redirected; "" while url is still on its way (not yet the page shown)."""
        item = tab.history().currentItem()
        return item.originalUrl().toString() if item.url() == url else ""

    def _tab_url(self, tab):
        if getattr(tab, "agent_panel", False):
            return "steed:agents"
        if tab.workspace_name:
            return "steed:" + tab.workspace_name
        return tab.url().toString() or tab.page().requestedUrl().toString()

    def _show_safety_warning(self, tab, url, danger):
        from browser.privacy.safe_browsing import warning_page

        if self._closing or tab not in self.tabs:
            return
        token = secrets.token_hex(16)
        tab.safety = (token, url)
        tab.setHtml(warning_page(url, danger, token), QUrl("steed://safety/warning"))

    def _safety_action(self, tab, url):
        if self._closing or tab not in self.tabs:
            return
        query = dict(parse_qsl(url.query(QUrl.ComponentFormattingOption.FullyEncoded)))
        if url.path() == "/back":
            if tab.history().canGoBack():
                tab.back()
            else:
                tab.setUrl(QUrl(self.config.get("new_tab_page", NEW_TAB) or NEW_TAB))
        elif url.path() == "/proceed":
            token, target = getattr(tab, "safety", (None, None))
            # Only the warning shown in this tab can let its own site through.
            if token is None or query.get("token") != token:
                return
            tab.safety = (None, None)
            self.profile_manager.registry.safe_browsing.allow(target)
            tab.setUrl(target)

    def _updates_known(self):
        notice = self.profile_manager.registry.updates.notice()
        if notice and not self._closing and self.isActiveWindow():
            told = getattr(self.profile_manager.registry, "_updates_told", "")
            if told != notice:
                self.profile_manager.registry._updates_told = notice
                self.status_bar.showMessage(notice, 15000)

    def _download_blocked(self, name, danger):
        from browser.privacy.safe_browsing import REASONS

        if not self._closing and self.isActiveWindow():
            QMessageBox.warning(
                self,
                "Download stopped",
                f"Steed did not download “{name}”: the site is listed as "
                f"{REASONS.get(danger, 'dangerous')}.",
            )

    def _on_desktop_media_requested(self, request):
        # One picker can be open at a time. A second request while it is up must
        # be declined explicitly, or it would silently overwrite the slot and
        # hang until Chromium timed it out.
        if self._pending_desktop_request is not None:
            logger.warning("Declining overlapping desktop media request")
            request.cancel()
            return
        self._pending_desktop_request = request
        # As with permissions, the picker must open outside this callback.
        QTimer.singleShot(0, lambda: self._show_desktop_picker(request))

    def _show_desktop_picker(self, request):
        try:
            self._pick_desktop_media(request)
        except Exception:
            # Never let an error escape into the event loop.
            logger.exception("Screen share picker failed")

    def _pick_desktop_media(self, request):
        self._pending_desktop_request = request
        dialog = None
        try:
            dialog = DesktopMediaDialog(request, self)
            dialog.exec()
        finally:
            # Resolve escaping, closing, constructor errors, and execution errors.
            if dialog is not None:
                dialog.cancel_pending()
                dialog.deleteLater()
            else:
                request.cancel()
            self._pending_desktop_request = None
