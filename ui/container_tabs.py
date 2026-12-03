"""Containers in a window: what marks a tab's container (browser/containers.py).

A tab in a container wears its colour along its foot in the tab strip, says
its name to screen readers and on its hover card, and while it is in front the
address bar names it, as Firefox does.
"""

from browser.containers import color_hex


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
    """A container renamed, recoloured or deleted: every tab shows it now."""
    for tab in window.tabs:
        mark(window, tab)
    show_in_front(window)
