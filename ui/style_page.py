"""Maintained HTML editor for the shared Steed stylesheet and browser bars."""

from secrets import token_hex

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from browser.layout_components import TEXT_SIZES
from browser.layout_preferences import (
    DEFAULT_DENSITY,
    DENSITIES,
    LayoutConflict,
    preferences_from_config,
)
from browser.tab_appearance import (
    CHOICES,
    FLAG_LABELS,
    LABELS,
    TAB_WIDTH_RANGE,
    VALUE_LABELS,
    default_tabs,
)
from services.page_style import CHROME_FIELDS, DEFAULTS, palette, style_guide
from services.start_pages import profile_title
from ui.html_surface import HtmlSurface


class StylePage(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.manager = window.profile_manager
        self.styles = self.manager.registry.page_style
        self.layout_base = preferences_from_config(window.config)
        self.context = token_hex(16)
        self.sequence = 0
        self.base = self.styles.get(self.manager.current_profile_name)
        self.error = ""
        self.notice = ""
        self.disposed = False
        self.surface = HtmlSurface("style", self, label="appearance")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.reloading.connect(self.reset)
        self.manager.profile_changed.connect(self.reset)
        self.styles.changed.connect(self.publish)
        self.manager.registry.layout_changed.connect(self._layout_changed)
        # The automatic browser colours follow the New Tab photo too.
        pages = self.manager.registry.start_pages
        pages.photos.changed.connect(self._colors_changed)
        pages.changed.connect(self._colors_changed)
        self.publish()

    def _colors_changed(self, *_):
        # After the window has worked out its new colours.
        QTimer.singleShot(0, self.publish)

    def _automatic_colors(self):
        colors = getattr(self.window, "automatic_colors", None) or {}
        return {
            key: colors[key]
            for key in CHROME_FIELDS
            if isinstance(colors.get(key), str)
        }

    def _layout_changed(self, *_):
        self.layout_base = preferences_from_config(self.window.config)
        self.publish()

    def _layout_state(self):
        layout = self.layout_base
        return {
            "values": {
                "tabs": layout.tabs,
                "density": layout.density,
                "text_size": layout.text_size,
            },
            # What Reset form puts back.
            "defaults": {
                "tabs": default_tabs(),
                "density": DEFAULT_DENSITY,
                "text_size": TEXT_SIZES[0],
            },
            "choices": {
                key: [
                    [value, VALUE_LABELS.get(value, value.title())] for value in values
                ]
                for key, (values, _) in CHOICES.items()
            },
            "labels": {**LABELS, **FLAG_LABELS},
            "flags": list(FLAG_LABELS),
            "width": list(TAB_WIDTH_RANGE),
            "densities": list(DENSITIES),
            "text_sizes": list(TEXT_SIZES),
        }

    def reset(self, *_):
        self.context = token_hex(16)
        self.sequence = 0
        self.base = self.styles.get(self.manager.current_profile_name)
        self.layout_base = preferences_from_config(self.window.config)
        self.error = self.notice = ""
        self.publish()

    def publish(self):
        if self.disposed:
            return
        from browser.shortcuts import keys_by_label

        profile = self.manager.current_profile_name
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "values": self.base,
                "defaults": DEFAULTS,
                "guide": style_guide(),
                "palettes": {"light": palette(), "dark": palette(True)},
                "chrome_fields": CHROME_FIELDS,
                "chrome_auto": self._automatic_colors(),
                "profile": "Incognito · temporary for this session"
                if profile == "search"
                else profile_title(profile),
                "scope": self._scope(profile),
                "private": profile == "search",
                "dark": self.styles.dark(profile),
                "error": self.error,
                "notice": self.notice,
                "external_changes": self.styles.get(profile) != self.base,
                "layout": self._layout_state(),
                "keys": keys_by_label(
                    self.window, ("Compact Mode", "Show Top Menu Bar")
                ),
            }
        )

    def _scope(self, profile):
        """Which profiles what you change here applies to: your colours, CSS
        and bars are this profile's own (the power reviewer could not tell
        whether the accent was every profile's or this one's)."""
        if profile == "search":
            return (
                "Styling incognito windows until this incognito session ends. "
                "Light or dark and Tabs & toolbar apply to every profile."
            )
        title = profile_title(profile)
        return (
            f"Styling the {title} profile: colours, your CSS, bars and the page "
            f"look apply to {title} only, or to every profile with the box at the "
            "bottom. Light or dark and Tabs & toolbar apply to every profile."
        )

    def command(self, command):
        if self.disposed or command.get("context") != self.context:
            return
        sequence = command.get("sequence")
        if type(sequence) is not int or sequence <= self.sequence:
            return
        self.sequence = sequence
        self.error = self.notice = ""
        try:
            action = command.get("action")
            if action == "reload":
                self.reset()
                return
            if action == "theme":
                self._save_theme(command)
                self.publish()
                return
            if action == "open":
                # The other appearance pages: Settings → View and Layout.
                opener = {
                    "settings_view": lambda: self.window._open_settings("view"),
                    "layout": self.window._open_layout_settings,
                    # Styles for websites, which your own CSS here doesn't touch.
                    "userscripts": lambda: self.window._new_tab(
                        url="steed:userscripts"
                    ),
                }.get(command.get("destination"))
                if opener is None or set(command) != {
                    "context",
                    "sequence",
                    "action",
                    "destination",
                }:
                    raise ValueError("Unsupported appearance request.")
                # After this command's turn: opening a page can replace this
                # one (in the Settings tab, when this page is shown there).
                tab = next(
                    (t for t in self.window.tabs if t.workspace_controller is self),
                    None,
                )
                QTimer.singleShot(0, lambda: self.window._open_from(tab, opener))
                self.publish()
                return
            fields = {"context", "sequence", "action", "values", "all_profiles"}
            if action != "save" or set(command) - {"layout"} != fields:
                raise ValueError("Unsupported appearance request.")
            # One Apply for the whole page: tabs and toolbar too.
            layout = (
                self._edited_layout(command["layout"]) if "layout" in command else None
            )
            self.styles.save(
                self.manager.current_profile_name,
                command["values"],
                all_profiles=command["all_profiles"],
                expected=self.base,
            )
            self.base = self.styles.get(self.manager.current_profile_name)
            self.notice = (
                "Applied to all your profiles, and to new ones."
                if command["all_profiles"]
                else "Applied to this profile."
            )
            if layout is not None:
                self._commit_layout(layout)
        except ValueError as error:
            self.error = str(error)
        except (OSError, RuntimeError):
            self.error = (
                "Appearance could not be saved. Your current settings are preserved."
            )
        self.publish()

    def _save_theme(self, command):
        """Light or dark, applied at once like other browsers' theme
        switches: the same setting as Settings → View → Dark appearance."""
        value = command.get("value")
        if set(command) != {"context", "sequence", "action", "value"} or value not in (
            "light",
            "dark",
        ):
            raise ValueError("Choose light or dark.")
        if self.manager.current_profile_name == "search":
            raise ValueError("Incognito windows are always dark.")
        self.styles.set_dark(value == "dark")
        self.base = self.styles.get(self.manager.current_profile_name)
        self.notice = {
            "light": "Steed is light, in every window.",
            "dark": "Steed is dark, in every window.",
        }[value]

    def _edited_layout(self, values):
        """Tabs, spacing and text size as edited, or None when unchanged."""
        if not (
            isinstance(values, dict)
            and set(values) == {"tabs", "density", "text_size"}
            and isinstance(values["tabs"], dict)
        ):
            raise ValueError("Unsupported appearance request.")
        if values["density"] not in DENSITIES or values["text_size"] not in TEXT_SIZES:
            raise ValueError("Choose a listed spacing and text size.")
        edited = self.layout_base.copy()
        edited.set_tabs(values["tabs"])
        edited.set_density(values["density"])
        edited.set_text_size(values["text_size"])
        return None if edited.to_dict() == self.layout_base.to_dict() else edited

    def _commit_layout(self, edited):
        """Tabs, spacing and text size are browser-wide: every window follows."""
        try:
            self.manager.registry.commit_layout(edited, base=self.layout_base)
        except LayoutConflict:
            self.error = (
                "Another window changed the tab and toolbar style. Reload saved "
                "settings and apply again."
            )
            return
        self.layout_base = preferences_from_config(self.window.config)
        self.notice += " Tabs and toolbar changed in every window."

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.manager.registry.layout_changed.disconnect(self._layout_changed)
        self.manager.profile_changed.disconnect(self.reset)
        self.styles.changed.disconnect(self.publish)
        self.surface.dispose()
