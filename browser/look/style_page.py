"""Style: how Steed looks and where its parts go. The shared stylesheet and
browser bars, and the layout (the address bar's buttons, the menus' order, the
agent sidebar, quick-action panels and saved layouts), which had a page of its
own until round 9."""

from copy import deepcopy
from secrets import token_hex
from uuid import uuid4

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from browser.incognito import PRIVATE_NAME, SEARCH_NAME, is_private
from browser.look.layout_components import (
    DEFAULT_PANEL_ACTIONS,
    MAX_PANEL_ACTIONS,
    MAX_PANELS,
    PANEL_ACTIONS,
    TEXT_SIZES,
    panel_id,
)
from browser.look.layout_preferences import (
    DEFAULT_DENSITY,
    DENSITIES,
    MENU_LABELS,
    SIDEBAR_SIDES,
    SIDEBAR_WIDTH_RANGE,
    TOOLBAR_FIXED,
    TOOLBAR_LABELS,
    LayoutConflict,
    default_appearance,
    preferences_from_config,
)
from browser.look.page_style import (
    ACCENTS,
    BROWSER_COLOURS,
    CHROME_FIELDS,
    DEFAULTS,
    style_guide,
)
from browser.look.tab_appearance import (
    CHOICES,
    FLAG_LABELS,
    LABELS,
    TAB_WIDTH_RANGE,
    VALUE_LABELS,
    default_tabs,
)
from browser.newtab.start_pages import (
    SCOPE_EVERY,
    SCOPE_THIS,
    profile_named,
    profile_title,
)
from browser.surfaces.html_surface import HtmlSurface

# The parts of the page a link can open at (steed:layout opens Layout).
SECTIONS = ("layout",)


LAYOUT_FIELDS = frozenset(
    ("tabs", "density", "text_size", "toolbar", "menus", "sidebar", "panels")
)


class StylePage(QWidget):
    def __init__(self, window, section=None):
        super().__init__(window)
        self.section = section if section in SECTIONS else None
        self.section_token = 1 if self.section else 0
        self.browser = window
        self.manager = window.profile_manager
        self.styles = self.manager.registry.page_style
        self.layout_base = preferences_from_config(window.config)
        self.context = token_hex(16)
        self.sequence = 0
        self.base = self.styles.get(self.manager.current_profile_name)
        self.error = ""
        self.notice = ""
        self.disposed = False
        # A personality's one undo: what was saved before it began, and how
        # many times it has changed the look (the page refills its fields).
        self.personality_undo = None
        self.personality_revision = 0
        # Describe a look: your agent's changes, applied as it goes.
        from browser.look.style_talk import StyleTalk

        self.talk = StyleTalk(self)
        self.talk.changed.connect(self.publish)
        self.surface = HtmlSurface("style", self, label="appearance")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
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
        colors = getattr(self.browser, "automatic_colors", None) or {}
        return {
            key: colors[key]
            for key in CHROME_FIELDS
            if isinstance(colors.get(key), str)
        }

    def _layout_changed(self, *_):
        self.layout_base = preferences_from_config(self.browser.config)
        self.publish()

    def show_section(self, section):
        """Scroll to a part of the page (Layout, for steed:layout)."""
        if section in SECTIONS:
            self.section = section
            self.section_token += 1
            self.publish()

    def _layout_state(self):
        layout = self.layout_base
        today = default_appearance()
        return {
            "values": {
                "tabs": layout.tabs,
                "density": layout.density,
                "text_size": layout.text_size,
                "toolbar": {
                    "order": layout.toolbar_order,
                    "hidden": layout.hidden_toolbar,
                },
                "menus": layout.menu_order,
                "sidebar": {"side": layout.sidebar_side, "width": layout.sidebar_width},
                "panels": layout.panels,
            },
            # What Steed's defaults puts back.
            "defaults": {
                "tabs": default_tabs(),
                "density": DEFAULT_DENSITY,
                "text_size": TEXT_SIZES[0],
                "toolbar": today["toolbar"],
                "menus": today["menus"]["order"],
                "sidebar": today["sidebar"],
                "panels": [],
            },
            "toolbar_labels": TOOLBAR_LABELS,
            "fixed": list(TOOLBAR_FIXED),
            "menu_labels": MENU_LABELS,
            "sidebar_range": list(SIDEBAR_WIDTH_RANGE),
            "panel_actions": PANEL_ACTIONS,
            "panel_defaults": DEFAULT_PANEL_ACTIONS,
            "max_panels": MAX_PANELS,
            "max_actions": MAX_PANEL_ACTIONS,
            "named": layout.named_layouts,
            "active": layout.active_layout,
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
        self.layout_base = preferences_from_config(self.browser.config)
        self.error = self.notice = ""
        self.publish()

    def publish(self):
        if self.disposed:
            return
        from browser.menus.shortcuts import keys_by_label

        profile = self.manager.current_profile_name
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "values": self.base,
                "defaults": DEFAULTS,
                "guide": style_guide(),
                # The colours in use, the browser's (the photo's) among them.
                "palettes": {
                    "light": self.styles.base_palette(profile, False),
                    "dark": self.styles.base_palette(profile, True),
                },
                "chrome_fields": CHROME_FIELDS,
                "chrome_auto": self._automatic_colors(),
                "profile": "Incognito · temporary for this session"
                if profile == SEARCH_NAME
                else "Private profile · until Steed quits"
                if profile == PRIVATE_NAME
                else profile_title(profile),
                "scope": self._scope(profile),
                "private": is_private(profile),
                "dark": self.styles.dark(profile),
                "colours": self._colours(profile),
                "error": self.error,
                "notice": self.notice,
                "external_changes": self.styles.get(profile) != self.base,
                "layout": self._layout_state(),
                "section": self.section,
                "section_token": self.section_token,
                "keys": keys_by_label(
                    self.browser, ("Compact mode", "Show top menu bar")
                ),
                "personality": self._personality_state(),
                # Describe a look (not in incognito, nor with agents off).
                "talk": self.talk.published(),
                "talk_offered": self._talk_offered(profile),
                # Each setting's badge: which profiles it applies to.
                "scopes": {"this": SCOPE_THIS, "every": SCOPE_EVERY},
                # Browser colours' and Accent colour's choices, in Settings →
                # View's words (one home per setting, the other a mirror).
                "browser_colours": [list(choice) for choice in BROWSER_COLOURS],
                "accents": [list(choice) for choice in ACCENTS],
            }
        )

    def _talk_offered(self, profile):
        from browser.config import agent_features

        return not is_private(profile) and agent_features(self.browser.config)

    def _describe(self, command):
        """Describe a look: the words go to your agent (browser/look/style_talk.py)."""
        text, every = command.get("text"), command.get("all_profiles")
        if (
            set(command) != {"context", "sequence", "action", "text", "all_profiles"}
            or not isinstance(text, str)
            or type(every) is not bool
        ):
            raise ValueError("Describe the look you want.")
        if not self._talk_offered(self.manager.current_profile_name):
            raise ValueError("Agents are off here.")
        self.talk.ask(text, all_profiles=every)

    def _personality_state(self):
        from browser.look import personality

        chosen = self.base.get("personality") or {}
        boldness, airiness = personality.MIDDLE
        return {
            "boldness": chosen.get("boldness", boldness),
            "airiness": chosen.get("airiness", airiness),
            "presets": {name: list(axes) for name, axes in personality.PRESETS.items()},
            "undo": self.personality_undo is not None,
            "revision": self.personality_revision,
        }

    def _personality(self, command):
        """Calm ↔ Bold and Dense ↔ Airy set the page card's light, shadow,
        space and corners (Style's own fields), the density (Settings →
        View's), and the tokens of the accent, lines, glass and motion, at
        once; the first change of a run keeps what was there for one undo."""
        from browser.look import personality

        boldness, airiness = command.get("boldness"), command.get("airiness")
        if (
            set(command)
            != {"context", "sequence", "action", "boldness", "airiness", "all_profiles"}
            or type(boldness) is not int
            or type(airiness) is not int
            or not (0 <= boldness <= 100 and 0 <= airiness <= 100)
            or type(command["all_profiles"]) is not bool
        ):
            raise ValueError("Choose a personality.")
        profile = self.manager.current_profile_name
        if self.personality_undo is None:
            self.personality_undo = {
                "page_style": deepcopy(self.browser.config.get("page_style")),
                "private": deepcopy(self.styles.private),
                "layout": self.layout_base.copy(),
            }
        values = dict(self.base)
        values["lumen"] = {**self.base["lumen"], **personality.card(boldness, airiness)}
        values["personality"] = (
            {}
            if (boldness, airiness) == personality.MIDDLE
            else {"boldness": boldness, "airiness": airiness}
        )
        self.styles.save(
            profile, values, all_profiles=command["all_profiles"], expected=self.base
        )
        self.base = self.styles.get(profile)
        self.notice = "Personality set. Undo puts back the look you had."
        density = personality.density(airiness)
        if density != self.layout_base.density:
            edited = self.layout_base.copy()
            edited.set_density(density)
            self._commit_layout((self.layout_base, edited))
        self.personality_revision += 1

    def _personality_undone(self):
        """The one undo: every value as it was before the personality."""
        from browser.look.layout_preferences import LayoutConflict

        saved = self.personality_undo
        if saved is None:
            raise ValueError("Nothing to undo.")
        self.personality_undo = None
        self.browser.config.set("page_style", saved["page_style"])
        self.styles.private = saved["private"]
        if saved["layout"].to_dict() != self.layout_base.to_dict():
            try:
                self.manager.registry.commit_layout(
                    saved["layout"], base=self.layout_base
                )
            except LayoutConflict:
                pass  # Another window's layout since: it stays.
        self.layout_base = preferences_from_config(self.browser.config)
        self.styles.changed.emit()
        self.base = self.styles.get(self.manager.current_profile_name)
        self.personality_revision += 1
        self.notice = "The look you had is back."

    def _colours(self, profile):
        """Where the browser's colours come from: the New Tab photo (warm
        with the desert, blue with the sea), or neutral greys whatever the
        photo (dark was "very brown" with no neutral choice: power, round 9).
        The New Tab's Browser colours is the same setting."""
        if is_private(profile):
            return "neutral"  # Incognito's own purple, no photo.
        pages = self.manager.registry.start_pages
        try:
            matched = pages.state(profile)["settings"]["match_theme"]
        except (KeyError, ValueError, OSError):
            matched = True
        return "photo" if matched else "neutral"

    def _save_colours(self, command):
        value = command.get("value")
        if set(command) != {"context", "sequence", "action", "value"} or value not in (
            "photo",
            "neutral",
        ):
            raise ValueError("Choose the photo's colours or neutral greys.")
        profile = self.manager.current_profile_name
        if is_private(profile):
            raise ValueError("Incognito windows keep their own colours.")
        self.manager.registry.start_pages.set_from_page(
            profile, [("match_theme", "1" if value == "photo" else "0")]
        )
        self.notice = {
            "photo": "Browser colours from the background.",
            "neutral": "Neutral greys, whatever the background.",
        }[value]

    def _scope(self, profile):
        """Which profile "This profile only" is, said when you point at the
        scope control at the top (the power reviewer could not tell whether
        the accent was every profile's or this one's); each setting's badge
        says which profiles it applies to."""
        if profile == SEARCH_NAME:
            return "Incognito windows only, until they close."
        if profile == PRIVATE_NAME:
            return "The private profile only, until Steed quits."
        return f"{SCOPE_THIS}: {profile_named(profile)}."

    def _page_restarted(self):
        """Its page started afresh (HtmlSurface.restarted): its commands
        count from 1 again."""
        self.sequence = 0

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
            if action == "colours":
                self._save_colours(command)
                self.publish()
                return
            if action == "named":
                self._named(command)
                self.publish()
                return
            if action == "personality":
                self._personality(command)
                self.publish()
                return
            if action == "personality_undo":
                self._personality_undone()
                self.publish()
                return
            if action == "describe":
                try:
                    self._describe(command)
                except ValueError as error:
                    self.talk.refuse(str(error))
                self.publish()
                return
            if action == "describe_undo":
                self.talk.undo()
                self.publish()
                return
            if action == "open":
                # Settings → View, and styles for websites, which your own
                # CSS here doesn't touch; a layout to or from a file.
                opener = {
                    "settings_view": lambda: self.browser._open_settings("view"),
                    "userscripts": lambda: self.browser._new_tab(
                        url="steed:userscripts"
                    ),
                    "import_layout": self.browser._import_layout,
                    "export_layout": self.browser._export_layout,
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
                    (t for t in self.browser.tabs if t.workspace_controller is self),
                    None,
                )
                QTimer.singleShot(0, lambda: self.browser._open_from(tab, opener))
                self.publish()
                return
            fields = {"context", "sequence", "action", "values", "all_profiles"}
            if action != "save" or set(command) - {"layout", "layout_from"} != fields:
                raise ValueError("Unsupported appearance request.")
            # One Save for the whole page: tabs and layout too.
            layout = (
                self._edited_layout(command["layout"], command.get("layout_from"))
                if "layout" in command
                else None
            )
            self.styles.save(
                self.manager.current_profile_name,
                command["values"],
                all_profiles=command["all_profiles"],
                expected=self.base,
            )
            self.base = self.styles.get(self.manager.current_profile_name)
            self.notice = (
                "Saved for all your profiles, and for new ones."
                if command["all_profiles"]
                else "Saved for this profile."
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
        if self.manager.is_private():
            raise ValueError("Incognito windows are always dark.")
        self.styles.set_dark(value == "dark")
        self.base = self.styles.get(self.manager.current_profile_name)
        self.notice = {
            "light": "Steed is light, in every window.",
            "dark": "Steed is dark, in every window.",
        }[value]

    def _edited_layout(self, values, shown=None):
        """The layout as edited: tabs, spacing and text size, the address
        bar's buttons, menus, sidebar and panels; None when unchanged. shown:
        the saved values the form showed, so only what you changed is saved
        over another window's changes (and a change to the same setting is a
        conflict, not lost)."""
        base = self.layout_base.copy()
        if shown is not None:
            self._apply_layout(base, shown)
        edited = base.copy()
        self._apply_layout(edited, values)
        return None if edited.to_dict() == base.to_dict() else (base, edited)

    def _apply_layout(self, edited, values):
        required = {"tabs", "density", "text_size"}
        if not (
            isinstance(values, dict)
            and required <= set(values) <= LAYOUT_FIELDS
            and isinstance(values["tabs"], dict)
        ):
            raise ValueError("Unsupported appearance request.")
        if values["density"] not in DENSITIES or values["text_size"] not in TEXT_SIZES:
            raise ValueError("Choose a listed spacing and text size.")
        edited.set_tabs(values["tabs"])
        edited.set_density(values["density"])
        edited.set_text_size(values["text_size"])
        if "toolbar" in values:
            toolbar = values["toolbar"]
            if not (
                isinstance(toolbar, dict)
                and isinstance(toolbar.get("order"), list)
                and isinstance(toolbar.get("hidden"), list)
            ):
                raise ValueError("Unsupported appearance request.")
            edited.set_toolbar(toolbar["order"], toolbar["hidden"])
        if "menus" in values:
            if not isinstance(values["menus"], list):
                raise ValueError("Unsupported appearance request.")
            edited.set_menu_order(values["menus"])
        if "sidebar" in values:
            sidebar = values["sidebar"]
            low, high = SIDEBAR_WIDTH_RANGE
            if (
                not isinstance(sidebar, dict)
                or sidebar.get("side") not in SIDEBAR_SIDES
                or type(sidebar.get("width")) is not int
                or not low <= sidebar["width"] <= high
            ):
                raise ValueError(
                    f"Choose a side, and a sidebar width from {low} to {high} pixels."
                )
            edited.set_sidebar(sidebar["side"], sidebar["width"])
        if "panels" in values:
            edited.set_panels(self._panels(values["panels"]))

    @staticmethod
    def _panels(panels):
        """Quick-action panels as edited: a new one gets its id here."""
        if not isinstance(panels, list) or len(panels) > MAX_PANELS:
            raise ValueError(f"Keep at most {MAX_PANELS} quick-action panels.")
        result = []
        for panel in panels:
            if not isinstance(panel, dict):
                raise ValueError("Unsupported appearance request.")
            actions = panel.get("actions")
            if (
                not isinstance(actions, list)
                or not 1 <= len(actions) <= MAX_PANEL_ACTIONS
                or any(name not in PANEL_ACTIONS for name in actions)
            ):
                raise ValueError(
                    f"Give each panel one to {MAX_PANEL_ACTIONS} of the listed actions."
                )
            result.append(
                {
                    **panel,
                    "kind": "quick_actions",
                    "id": panel["id"] if panel_id(panel.get("id")) else uuid4().hex,
                    "title": panel.get("title") or "Quick actions",
                }
            )
        return result

    def _named(self, command):
        """Saved layouts: remember what is saved now under a name, use one
        (at once, every window), or forget one."""
        operation, name = command.get("op"), command.get("name")
        if set(command) != {
            "context",
            "sequence",
            "action",
            "op",
            "name",
        } or operation not in ("save", "use", "delete"):
            raise ValueError("Unsupported appearance request.")
        base = preferences_from_config(self.browser.config)
        edited = base.copy()
        done = {
            "save": edited.save_named,
            "use": edited.apply_named,
            "delete": edited.delete_named,
        }[operation](name if isinstance(name, str) else "")
        if not done:
            raise ValueError(
                "Choose a saved layout."
                if operation != "save"
                else "That name can't be used: choose another, or delete a saved "
                "layout first."
            )
        try:
            self.manager.registry.commit_layout(edited, base=base)
        except LayoutConflict:
            self.error = "Another window changed the layout. Try again."
            return
        self.layout_base = preferences_from_config(self.browser.config)
        self.notice = {
            "save": f"Saved the layout as {name.strip()}.",
            "use": f"Using {name.strip()}, in every window.",
            "delete": f"Deleted {name.strip()}.",
        }[operation]

    def _commit_layout(self, change):
        """Tabs and the layout are browser-wide: every window follows."""
        base, edited = change
        try:
            self.manager.registry.commit_layout(edited, base=base)
        except LayoutConflict:
            self.error = (
                "Another window changed the tabs or layout at the same time. Undo "
                "CSS changes shows what is saved now; then make your change again."
            )
            return
        self.layout_base = preferences_from_config(self.browser.config)
        self.notice += " Tabs and layout changed in every window."

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.talk.stop()
        self.manager.registry.layout_changed.disconnect(self._layout_changed)
        self.manager.profile_changed.disconnect(self.reset)
        self.styles.changed.disconnect(self.publish)
        self.surface.dispose()
