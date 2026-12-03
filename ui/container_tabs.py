"""Containers in a window: what marks a tab's container (browser/containers.py).

A tab in a container wears its colour along its foot in the tab strip, says
its name to screen readers and on its hover card, and while it is in front the
address bar names it, as Firefox does.
"""

from PyQt6 import sip
from PyQt6.QtCore import QTimer

from browser.containers import color_hex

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
    private = window.profile_manager.is_search_profile()
    menu.menuAction().setVisible(not private)
    if private:
        return
    menu.addAction("New container…", lambda: new_container(window))
    menu.addAction("Manage containers…", lambda: manage(window))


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
    from ui.prompts import MessageBox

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
    if window.profile_manager.is_search_profile():
        window.status_bar.showMessage(
            "Incognito windows have no containers: they keep nothing anyway.", 5000
        )
        return None
    from ui.containers_dialog import ContainersDialog

    return window._present_dialog(ContainersDialog(window), modal=False)


def new_container(window, open_tab=True):
    """Ask for a name and colour, make the container, and open a tab in it."""
    from ui.containers_dialog import ask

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
