"""Containers in a window: what marks a tab's container (browser/profiles/containers.py).

A tab in a container wears its colour along its foot in the tab strip, says
its name to screen readers and on its hover card, and while it is in front the
address bar names it, as Firefox does.
"""

from PyQt6 import sip
from PyQt6.QtCore import QTimer, QUrl

from browser.i18n import tr
from browser.profiles.containers import color_hex

# Deleting a container waits for its closed tabs' pages to go (they close
# after their unload handlers run): this many tries, this far apart.
DELETE_TRIES = 25
DELETE_RETRY_MS = 200


def container_of(window, tab):
    """The container a tab is in ({id, name, color}), or None."""
    key = getattr(tab, "container", "")
    if not key:
        return None
    manager = window.profile_manager
    return manager.registry.containers.get(manager.current_profile_name, key)


def mark(window, tab):
    """Show the container a tab is in on its tab (or none)."""
    if tab not in window.tabs:
        return
    found = container_of(window, tab)
    window.tab_bar.set_tab_container(
        window.tabs.index(tab),
        found["name"] if found else "",
        color_hex(found["color"]) if found else "",
    )


def show_in_front(window):
    """The address bar names the container of the tab in front."""
    tab = window.tabs[window.current_tab_index] if window.tabs else None
    found = container_of(window, tab) if tab is not None else None
    window.address_bar.show_container(
        found["name"] if found else "", color_hex(found["color"]) if found else ""
    )


def refresh(window):
    """A container renamed, recoloured or deleted, or the window shows another
    profile: every tab and the menus show it now."""
    for tab in window.tabs:
        mark(window, tab)
    show_in_front(window)
    fill_menu(window)


def fill_menu(window):
    """Tabs → Containers: the containers' commands (the palette lists them
    too). Incognito windows have none."""
    menu = getattr(window, "containers_menu", None)
    if menu is None:
        return
    menu.clear()
    private = window.profile_manager.is_private()
    menu.menuAction().setVisible(not private)
    if private:
        return
    from browser.menus import commands

    # Steed's menu panel shows each container's colour dot (actions' own
    # icons show only in a menu that asks for them).
    menu.setProperty("steed_images", True)
    picker = getattr(window, "pick_container_action", None)
    if picker is not None:
        menu.addAction(commands.adopt(picker, "new_tab_in_container"))
        menu.addSeparator()
    # Each container by its name (yours, as you wrote it): a new tab in it.
    for item in containers(window):
        action = menu.addAction(item["name"])
        action.setProperty("steed_user_text", True)
        action.setStatusTip(f"New tab in {item['name']}")
        action.setIcon(dot(color_hex(item["color"])))
        action.triggered.connect(
            lambda _=False, key=item["id"]: window._new_tab(
                index=len(window.tabs), container=key
            )
        )
    menu.addSeparator()
    made = menu.addAction("New container…", lambda: new_container(window))
    commands.adopt(made, "new_container")
    listed = menu.addAction("Manage containers…", lambda: manage(window))
    commands.adopt(listed, "manage_containers")


def _no_containers(window):
    """Why an incognito or private profile window offers no containers."""
    if window.profile_manager.is_search_profile():
        return "Incognito windows have no containers: they keep nothing anyway."
    return "The private profile has no containers: it keeps nothing past quitting."


def containers(window):
    """This window's profile's containers ([] in incognito and the private
    profile)."""
    manager = window.profile_manager
    if manager.is_private():
        return []
    return manager.registry.containers.entries(manager.current_profile_name)


def dot(color):
    """A small round icon of a container's colour."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap

    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(6, 6, 20, 20)
    painter.end()
    return QIcon(pixmap)


def add_choices(window, menu, act, *, skip=None, none=None):
    """A row per container in menu (a dot of its colour), act(id) when one
    is chosen; none: a first row for no container (act("")); then New
    container…, which makes one and acts on it. Steed's menu panel shows
    the dots (steed_images), and a ring and a + for the other two rows (a
    panel shows icons on every row or on none)."""
    menu.setProperty("steed_images", True)
    if none is not None:
        menu.addAction(none, lambda: act("")).setProperty("steed_icon", "ring")
    for item in containers(window):
        if item["id"] == skip:
            continue
        action = menu.addAction(item["name"])
        action.setIcon(dot(color_hex(item["color"])))
        action.triggered.connect(lambda _=False, key=item["id"]: act(key))
    menu.addSeparator()

    def made():
        found = new_container(window, open_tab=False)
        if found is not None:
            act(found["id"])

    menu.addAction("New container…", made).setProperty("steed_icon", "plus")
    return menu


def open_beside(window, url, key, opener=None):
    """A link opened in container key in a new tab beside opener (the tab in
    front stays in front, as Open link in new tab does)."""
    current = window.tabs[window.current_tab_index] if window.tabs else None
    opener = opener if opener in window.tabs else current
    tab = window._new_tab(
        url=url,
        return_tab=True,
        index=window._background_tab_index(opener),
        container=key,
    )
    if current in window.tabs:
        window._switch_tab(window.tabs.index(current))
    if tab is not None and opener is not None:
        window._remember_opened(opener, tab)
    found = window.profile_manager.registry.containers.get(
        window.profile_manager.current_profile_name, key
    )
    if found is not None:
        window.status_bar.showMessage(f"Opened in {found['name']}.", 3000)
    return tab


def reopen_in(window, tab, key):
    """Reopen a tab's page in container key ("" for none) in its place, as
    Firefox's Reopen in container: a new tab there, the old one closed."""
    if tab not in window.tabs or tab.container == key:
        return None
    index = window.tabs.index(tab)
    url = window._tab_url(tab)
    group, pinned = tab.group, tab.pinned
    opened = window._new_tab(
        url=url, title=tab.title(), index=index + 1, return_tab=True, container=key
    )
    if opened is None:
        return None
    if pinned:
        window._set_pinned(opened, True)
    elif group:
        window._set_tab_group_existing(window.tabs.index(opened), group)
    if tab in window.tabs:
        window._close_tab(window.tabs.index(tab), remember=False)
    if opened in window.tabs:
        window._switch_tab(window.tabs.index(opened))
    return opened


def pick(window):
    """New tab in container… (Ctrl+.): the containers in a menu at the tab
    strip; type a name's first letter and Enter, or click one."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QMenu

    if window.profile_manager.is_private():
        window.status_bar.showMessage(_no_containers(window), 5000)
        return None
    menu = QMenu("New tab in container", window)
    add_choices(
        window,
        menu,
        lambda key: window._new_tab(index=len(window.tabs), container=key),
    )
    strip = window.tab_bar
    window._show_html_menu(
        menu, strip.mapToGlobal(QPoint(0, strip.height())), context=True
    )
    return menu


def add_tab_menu(window, menu, tab, index):
    """The tab menu's Containers ▸ (one row, so Close tab stays in reach): a
    new tab beside in one, and this tab's page reopened in another."""
    if window.profile_manager.is_private():
        return None
    holder = menu.addMenu("Containers")
    beside = holder.addMenu("New tab in container")
    add_choices(
        window, beside, lambda key: window._new_tab(index=index + 1, container=key)
    )
    if tab.url().scheme() in ("http", "https") and not tab.workspace_name:
        reopen = holder.addMenu("Reopen in container")
        add_choices(
            window,
            reopen,
            lambda key: reopen_in(window, tab, key),
            skip=tab.container,
            none="No container" if tab.container else None,
        )
    holder.addSeparator()
    holder.addAction("Manage containers…", lambda: manage(window))
    return holder


def link_menu(window, menu, tab, link):
    """Open link in container ▸, for the page menu over a link."""
    if window.profile_manager.is_private() or link.scheme() not in (
        "http",
        "https",
    ):
        return None
    from PyQt6.QtWidgets import QMenu

    address = link.toString()
    choices = QMenu(tr("Open link in container"), menu)
    add_choices(window, choices, lambda key: open_beside(window, address, key, tab))
    return choices


def label_menu(window):
    """The address bar's container label: this tab's container, and the rest."""
    from PyQt6.QtWidgets import QMenu

    tab = window.tabs[window.current_tab_index] if window.tabs else None
    if tab is None:
        return None
    menu = QMenu(window)
    reopen = menu.addMenu("Reopen in container")
    add_choices(
        window,
        reopen,
        lambda key: reopen_in(window, tab, key),
        skip=tab.container,
        none="No container",
    )
    found = container_of(window, tab)
    host = tab.url().host()
    if found is not None and tab.url().scheme() in ("http", "https") and host:
        manager = window.profile_manager
        store, profile = manager.registry.containers, manager.current_profile_name
        site = host.removeprefix("www.")
        always = menu.addAction(f"Always open {site} in {found['name']}")
        always.setCheckable(True)
        always.setChecked(store.site_container(profile, host) == tab.container)
        always.toggled.connect(
            lambda on: store.set_site_container(
                profile, host, tab.container if on else None
            )
        )
    menu.addSeparator()
    menu.addAction("Manage containers…", lambda: manage(window))
    button = window.address_bar.container_btn
    window._show_html_menu(
        menu, button.mapToGlobal(button.rect().bottomLeft()), context=True
    )
    return menu


def windows_of(window):
    """Every open window of this window's profile, this one first."""
    manager = window.profile_manager
    found = [window]
    for owner in manager.registry.owners:
        other = owner.parent()
        if (
            other is not None
            and other is not window
            and owner.current_profile_name == manager.current_profile_name
            and hasattr(other, "tabs")
            and not getattr(other, "_closing", False)
        ):
            found.append(other)
    return found


def tabs_in(window, key):
    """The tabs of this profile's windows in container key."""
    return [t for w in windows_of(window) for t in w.tabs if t.container == key]


def delete(window, key, done=None):
    """Close container key's tabs in every window of this profile, then delete
    it: its cookies and site data go once its pages have. done(deleted)."""
    manager = window.profile_manager
    store, profile = manager.registry.containers, manager.current_profile_name
    for other in windows_of(window):
        closing = [t for t in other.tabs if t.container == key]
        if closing and len(closing) == len(other.tabs):
            other._new_tab()  # The window keeps a tab of its own.
        for tab in closing:
            if tab in other.tabs:
                other._close_tab(other.tabs.index(tab), remember=False)

    def attempt(remaining):
        if sip.isdeleted(store):
            return  # Steed quit meanwhile.
        if store.delete(profile, key):
            deleted = True
        elif remaining > 1:
            QTimer.singleShot(DELETE_RETRY_MS, lambda: attempt(remaining - 1))
            return
        else:
            deleted = False
        if done is not None:
            done(deleted)

    attempt(DELETE_TRIES)


def confirm_delete(window, key, parent=None):
    """Ask, then delete container key (Firefox asks too: its tabs close)."""
    from browser.surfaces.prompts import MessageBox

    store = window.profile_manager.registry.containers
    found = store.get(window.profile_manager.current_profile_name, key)
    if found is None:
        return False
    count = len(tabs_in(window, key))
    tabs = f" Its {count} open tab{'s' * (count != 1)} close." if count else ""
    answer = MessageBox.question(
        parent or window,
        "Delete container",
        f"Delete the {found['name']} container? Its cookies and site data go, "
        f"so you are signed out of the sites you used in it.{tabs}",
        MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
    )
    if answer != MessageBox.StandardButton.Yes:
        return False
    delete(
        window,
        key,
        lambda deleted: (
            None
            if deleted
            else window.status_bar.showMessage(
                f"Could not delete {found['name']}: one of its tabs is still open.",
                6000,
            )
        ),
    )
    return True


def manage(window):
    """The profile's containers, to make, rename, recolour and delete."""
    if window.profile_manager.is_private():
        window.status_bar.showMessage(_no_containers(window), 5000)
        return None
    from browser.profiles.containers_dialog import ContainersDialog

    return window._present_dialog(ContainersDialog(window), modal=False)


def new_container(window, open_tab=True):
    """Ask for a name and colour, make the container, and open a tab in it."""
    from browser.profiles.containers_dialog import ask

    answer = ask(window)
    if not answer or not answer[0]:
        return None
    manager = window.profile_manager
    try:
        made = manager.registry.containers.create(manager.current_profile_name, *answer)
    except ValueError as error:
        window.status_bar.showMessage(str(error), 6000)
        return None
    if open_tab:
        window._new_tab(index=len(window.tabs), container=made["id"])
    return made


# ---------- Sites that always open in a container ----------


def follow_rule(window, tab, url):
    """A site that always opens in a container, opened in a tab of another (or
    of none): it opens in a tab of its own container beside, as in Firefox,
    and a tab that showed nothing yet (New Tab, a blank one) closes. True
    when it went there."""
    manager = window.profile_manager
    if (
        manager.is_private()
        or window.app_url
        or tab not in window.tabs
        or tab.workspace_name
        or getattr(tab, "agent_panel", False)
        or getattr(tab, "agent_page", None) is not None
    ):
        return False
    store, profile = manager.registry.containers, manager.current_profile_name
    key = store.site_container(profile, url.host())
    found = store.get(profile, key)
    if found is None or key == tab.container:
        return False
    # What the tab shows now: its address already names where it is going.
    item = tab.history().currentItem()
    shown = item.url().scheme() if item.isValid() else ""
    blank = shown not in ("http", "https", "file")
    index = window.tabs.index(tab)
    window._new_tab(url=url.toString(), index=index + 1, container=key)
    site = url.host().removeprefix("www.")

    def settle():
        # After the engine's call: the tab it asked about may close now.
        if window._closing:
            return
        if blank and tab in window.tabs and len(window.tabs) > 1:
            window._close_tab(window.tabs.index(tab), remember=False)
        window.status_bar.showMessage(
            f"Opened in {found['name']}: {site} always opens there.", 5000
        )

    QTimer.singleShot(0, settle)
    return True


def add_site_rules(window, menu, host):
    """The site menu's Always open in container ▸ (No rule, or one)."""
    if window.profile_manager.is_private() or not host:
        return None
    manager = window.profile_manager
    store, profile = manager.registry.containers, manager.current_profile_name
    chosen = store.site_container(profile, host) or ""
    rules = menu.addMenu("Always open in container")
    rules.setProperty("steed_images", True)
    for item in [{"id": "", "name": "No rule"}, *containers(window)]:
        action = rules.addAction(item["name"])
        if item["id"]:
            action.setIcon(dot(color_hex(item["color"])))
        else:
            action.setProperty("steed_icon", "ring")
        action.setCheckable(True)
        action.setChecked(chosen == item["id"])
        action.triggered.connect(
            lambda _=False, key=item["id"]: store.set_site_container(
                profile, host, key or None
            )
        )
    return rules


# ---------- Clearing browsing data ----------


def clearing_containers(window, since, kinds, done):
    """Clear browsing data reaches the profile's containers too: done is
    wrapped so that, before it says what was cleared, each container that
    keeps anything has its cache and its cookies and site data (of the sites
    visited since then; all of its cookies for all time) cleared as well."""
    if not {"cache", "cookies"} & set(kinds):
        return done

    def finish(summary):
        engines = _engines_with_data(window)
        if not engines:
            done(summary)
            return
        count = len(engines)
        note = f" (and in {count} container{'s' * (count != 1)})"

        def said():
            if summary.startswith("Cleared") and summary.count(".") >= 1:
                first, _, rest = summary.partition(".")
                done(first + note + "." + rest)
            else:
                done(summary)

        _clear_engines(window, engines, since, kinds, said)

    return finish


def keys_with_data(window):
    """The ids of this profile's containers that keep anything (in use now,
    or with a folder from before); none in incognito."""
    from browser.profiles.containers import FOLDER

    manager = window.profile_manager
    store, profile = manager.registry.containers, manager.current_profile_name
    folder = store.folder(profile)
    if folder is None:
        return []
    return [
        item["id"]
        for item in store.entries(profile)
        if (profile, item["id"]) in store.engines
        or (folder / FOLDER / item["id"]).exists()
    ]


def _engines_with_data(window):
    """The engine profiles of this profile's containers that keep anything."""
    manager = window.profile_manager
    store, profile = manager.registry.containers, manager.current_profile_name
    engines = (store.engine(profile, key) for key in keys_with_data(window))
    return [engine for engine in engines if engine is not None]


def _clear_engines(window, engines, since, kinds, then):
    from browser import webengine
    from browser.privacy import privacy
    from browser.profiles import site_data

    for engine in engines:
        if "cache" in kinds:
            engine.clearHttpCache()
        if "cookies" in kinds and since <= 0:
            webengine.cookie_store(engine).deleteAllCookies()
    if "cookies" not in kinds or window._closing:
        # Closing (Clear on exit): cookies and cache only, at once; no
        # hidden pages while the window and its profiles go.
        then()
        return
    history = window.history.entries() if window.history is not None else []
    hosts = {QUrl(e.url).host() for e in history if since <= 0 or e.time >= since} - {
        ""
    }
    origins = site_data.origins_for(hosts) + window._origins_seen(
        lambda host: host in hosts
    )
    pending = list(engines)

    def next_job():
        # One at a time: each job briefly runs a hidden page of its own.
        if not pending or window._closing:
            then()
            return
        job = site_data.SiteDataJob(
            pending.pop(0),
            origins,
            clear=True,
            # A range: their cookies for the whole domain too (as the
            # profile's own); all time deleted every cookie already.
            cookie_sites={privacy.site_of(host) for host in hosts} if since > 0 else (),
            parent=window,
        )

        def ended(*_):
            job.deleteLater()
            next_job()

        job.finished.connect(ended)
        job.failed.connect(ended)
        job.start()

    next_job()


# ---------- One site's data ----------


def clear_site(window, site, origins, done):
    """Clear data for this site reaches the containers, as Firefox clears a
    site in every container: the site's cookies (wherever they were set
    from) and stored data in each container of the profile that keeps
    anything, one at a time (each job briefly runs a hidden page);
    done(count, stored) at the end: how many containers, and how many bytes
    the site stored in them."""
    from browser.profiles import site_data

    engines = _engines_with_data(window)
    pending, stored = list(engines), [0]

    def next_job():
        if not pending or window._closing:
            done(len(engines), stored[0])
            return
        job = site_data.SiteDataJob(
            pending.pop(0), origins, clear=True, cookie_sites=[site], parent=window
        )

        def ended(usage=None, _errors=None):
            if isinstance(usage, dict):
                stored[0] += sum(usage.values())
            job.deleteLater()
            next_job()

        job.finished.connect(ended)
        job.failed.connect(lambda _text: ended())
        job.start()

    next_job()


def forget_site(window, site, key, closing=False):
    """Forget site when tabs close, in container key: the site's last tab
    there went, so its cookies (wherever they were set from) and data there
    go; the profile's own tabs and other containers keep theirs while the
    site has tabs in them. As a window closes: only the cookies the site set
    while Steed was open, at once, as for the profile's own tabs (no hidden
    pages run while windows close)."""
    from browser.i18n import fill
    from browser.privacy import privacy
    from browser.profiles import site_data

    manager = window.profile_manager
    store, profile = manager.registry.containers, manager.current_profile_name
    engine = store.engines.get((profile, key))
    if engine is None:
        return None  # Not in use: none of its tabs was open.
    tracked = store.tracked(profile, key)
    if tracked is not None:
        tracked.delete_cookies_for_domain(site)
    if closing:
        return None
    origins = site_data.origins_for([site]) + window._origins_seen(
        lambda host: privacy.site_of(host) == site
    )
    job = site_data.SiteDataJob(
        engine, origins, clear=True, cookie_sites=[site], parent=window
    )
    job.finished.connect(lambda *_: job.deleteLater())
    job.failed.connect(lambda *_: job.deleteLater())
    job.start()
    found = store.get(profile, key)
    window.status_bar.showMessage(
        fill(
            tr("Forgot {site} in {container}: its cookies and data there are cleared."),
            site=site,
            container=found["name"] if found else "",
        ),
        5000,
    )
    return job
