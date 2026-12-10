"""The window's part for clearing browsing data: the Clear browsing data
dialog, what each kind clears, and clearing on exit."""

from PyQt6.QtCore import Qt, QTimer, QUrl

from browser import webengine
from browser.i18n import fill, tr, trn
from browser.incognito import is_private
from browser.surfaces.prompts import MessageBox as QMessageBox


class ClearingPart:
    """Clear browsing data (a part of BrowserWindow)."""

    # -- clearing browsing data

    CLEAR_KINDS = {
        "history": "Browsing history",
        "downloads": "Download list (not the files)",
        "cookies": "Cookies and site data",
        "cache": "Cached images and files",
        "closed": "Recently closed tabs",
        "crashes": "Crash log",
    }

    def clear_browsing_data(self, since, kinds, done=None):
        """Clear kinds of this profile's data from since on (0: all of it).

        Cookies and site data for a time range are those of the sites visited
        in it; for all time, of every site in history or with cookies. The
        cache can only be cleared whole. done(summary) is called at the end."""
        from browser.navigation import crash_log
        from browser.profiles import site_data

        name = self.profile_manager.current_profile_name
        profile = self.profile_manager.current_profile
        done = done or (lambda summary: self.status_bar.showMessage(summary, 8000))
        if is_private(name):
            done(self._nothing_to_clear())
            return None
        from browser.profiles import container_tabs

        # The profile's containers too (browser/profiles/containers.py).
        done = container_tabs.clearing_containers(self, since, kinds, done)
        cleared = []
        entries = self.history.entries() if self.history is not None else []
        recent = {QUrl(e.url).host() for e in entries if since <= 0 or e.time >= since}
        if "history" in kinds and self.history is not None:
            gone = self.history.remove_since(since)
            cleared.append(f"{len(gone)} page(s) of history")
        if "downloads" in kinds:
            count = self.download_manager.forget_since(since, name)
            cleared.append(f"{count} download(s) from the list")
        if "closed" in kinds:
            self.closed_tabs.clear(name)
            self._closed_tabs_changed()
            cleared.append("recently closed tabs")
        if "crashes" in kinds:
            crash_log.clear(self.config.config_dir)
            cleared.append("the crash log")
        if "cache" in kinds:
            profile.clearHttpCache()
            cleared.append("the cache")
        if "cookies" not in kinds:
            done(
                "Cleared " + ", ".join(cleared) + "."
                if cleared
                else "Nothing to clear."
            )
            return None
        hosts = set(recent)
        if self.cookie_manager is None and since <= 0:
            webengine.cookie_store(profile).deleteAllCookies()
        if self.cookie_manager is not None:
            if since <= 0:
                hosts |= {
                    c.domain.lstrip(".") for c in self.cookie_manager.get_all_cookies()
                }
                self.cookie_manager.clear_all_cookies()
            else:
                for host in recent:
                    self.cookie_manager.delete_cookies_for_domain(host)
        origins = site_data.origins_for(hosts) + self._origins_seen(
            lambda host: host in hosts
        )
        from browser.privacy import privacy

        # A range: the cookies the visited sites keep for their whole domain
        # too (clearing an origin leaves them), from the store itself.
        job = site_data.SiteDataJob(
            profile,
            origins,
            clear=True,
            cookie_sites={privacy.site_of(host) for host in recent}
            if since > 0
            else (),
            parent=self,
        )
        sites = len(hosts)

        def finished(_usage, errors):
            cleared.append(f"cookies and data of {sites} site(s)")
            done(
                "Cleared "
                + ", ".join(cleared)
                + "."
                + (f" {len(errors)} site(s) could not be cleared." if errors else "")
            )
            job.deleteLater()

        job.finished.connect(finished)
        job.failed.connect(lambda text: (done(text), job.deleteLater()))
        job.start()
        return job

    def _origins_seen(self, wanted):
        """Exact origins (with ports) of history and open tabs on hosts
        wanted(host) accepts, besides the plain http/https ones of a host."""
        urls = [QUrl(e.url) for e in (self.history.entries() if self.history else [])]
        for window in [self, *self._same_profile_windows()]:
            urls += [tab.url() for tab in window.tabs]
        origins = []
        for url in urls:
            if url.scheme() in ("http", "https") and wanted(url.host()):
                origin = f"{url.scheme()}://{url.host()}" + (
                    f":{url.port()}" if url.port() != -1 else ""
                )
                if origin not in origins:
                    origins.append(origin)
        return origins

    def _open_clear_data(self):
        from browser.profiles.clear_data_dialog import ClearDataDialog

        if self.profile_manager.is_private():
            self.status_bar.showMessage(self._nothing_to_clear(), 5000)
            return None
        dialog = ClearDataDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def clear_site_data(self, host, ask=True):
        """Everything one site stores (asking first, with how much), in the
        profile's containers too, as Firefox clears a site in every
        container (browser/profiles/container_tabs.clear_site)."""
        from browser.i18n import number
        from browser.privacy import privacy
        from browser.profiles import container_tabs, site_data

        site = privacy.site_of(host)
        profile = self.profile_manager.current_profile
        origins = site_data.origins_for([site]) + self._origins_seen(
            lambda other: privacy.site_of(other) == site
        )
        measure = site_data.SiteDataJob(profile, origins, parent=self)

        def measured(usage, _errors):
            measure.deleteLater()
            here = sum(usage.values())
            size = site_data.human_size(here)
            if ask:
                question = (
                    tr(
                        "{site} stores {size} here, besides its cookies. Clear "
                        "its cookies and stored data, in your containers too? "
                        "You will be signed out of it."
                    )
                    if container_tabs.keys_with_data(self)
                    else tr(
                        "{site} stores {size} here, besides its cookies. Clear "
                        "its cookies and stored data? You will be signed out of it."
                    )
                )
                reply = QMessageBox.question(
                    self, tr("Clear site data"), fill(question, site=site, size=size)
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            if self.cookie_manager is not None:
                self.cookie_manager.delete_cookies_for_domain(site)
            # Its cookies by the store too: the cookie list reads the store a
            # moment after it changes (later still in Memory saver), and
            # clearing an origin leaves cookies set for the whole domain.
            clear = site_data.SiteDataJob(
                profile, origins, clear=True, cookie_sites=[site], parent=self
            )

            def said(count, stored):
                text = (
                    trn(
                        "Cleared {site} ({size}), in {n} container too.",
                        "Cleared {site} ({size}), in {n} containers too.",
                        count,
                    )
                    if count
                    else tr("Cleared {site} ({size}).")
                )
                self.status_bar.showMessage(
                    fill(
                        text,
                        site=site,
                        size=site_data.human_size(here + stored),
                        n=number(count),
                    ),
                    6000,
                )

            def cleared(*_):
                clear.deleteLater()
                container_tabs.clear_site(self, site, origins, said)

            clear.finished.connect(cleared)
            clear.failed.connect(cleared)
            clear.start()

        measure.finished.connect(measured)
        measure.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        measure.start()
        return measure

    def _clear_on_exit(self):
        """Settings chose kinds to clear when Steed closes: clear them now,
        waiting briefly for site data (the profile goes next)."""
        from PyQt6.QtCore import QEventLoop

        chosen = self.config.get("clear_on_exit", []) or []
        kinds = [k for k in chosen if k in self.CLEAR_KINDS]
        if not kinds or self.profile_manager.is_private():
            return
        others = [
            owner
            for owner in self.profile_manager.registry.owners
            if owner is not self.profile_manager
            and owner.current_profile_name == self.profile_manager.current_profile_name
        ]
        if others:
            return  # Another window of this profile is still open.
        loop = QEventLoop()
        finished = []
        job = self.clear_browsing_data(
            0, kinds, lambda summary: (finished.append(summary), loop.quit())
        )
        if job is not None and not finished:
            QTimer.singleShot(5000, loop.quit)
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            if not finished:
                job.dispose()

    def _site_left(self, host, closing=False, container=""):
        """A site set to be forgotten has no tabs left in the profile's own
        tabs, or in container: delete its cookies and data there (each
        container keeps its own while the site has tabs in it)."""
        from browser.privacy import privacy
        from browser.profiles.site_settings import site_key

        key = site_key(QUrl(f"https://{host}/")) if host else None
        if key is None or self.cookie_manager is None:
            return
        if self._site_settings().get(key).get("forget") != "forget":
            return
        site = privacy.site_of(key)
        for window in [self, *self._same_profile_windows()]:
            # A closing window's tabs no longer count.
            if (window is self and closing) or (
                window is not self and getattr(window, "_closing", False)
            ):
                continue
            for other in window.tabs:
                if (
                    privacy.site_of(other.url().host()) == site
                    and getattr(other, "container", "") == container
                ):
                    return
        if container:
            from browser.profiles import container_tabs

            container_tabs.forget_site(self, site, container, closing)
            return
        self.cookie_manager.delete_cookies_for_domain(site)
        if closing:
            return  # The window is going: cookies only, at once.
        from browser.profiles import site_data

        job = site_data.SiteDataJob(
            self.profile_manager.current_profile,
            site_data.origins_for([site])
            + self._origins_seen(lambda other: privacy.site_of(other) == site),
            clear=True,
            cookie_sites=[site],  # As in clear_site_data.
            parent=self,
        )
        job.finished.connect(lambda *_: job.deleteLater())
        job.failed.connect(lambda *_: job.deleteLater())
        job.start()
        self.status_bar.showMessage(
            f"Forgot {site}: its cookies and data are cleared.", 5000
        )

    def _view_cookies(self):
        return self._open_management("cookies")

    def _clear_all_cookies(self):
        if not self.cookie_manager:
            return
        reply = QMessageBox.question(
            self,
            "Clear cookies",
            "Delete all cookies for this profile?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.profile_manager.protect_cookie_deletion()
            self.cookie_manager.clear_all_cookies()
