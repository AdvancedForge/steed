"""steed:config: every setting Steed keeps in config.json, by name (Steed's
about:config), for advanced use; Settings is the normal place. Each row has
the setting's value, default and type, a line on what it does, Reset, and a
link to where else it is changed. A change is checked as Settings checks it
and applied as Settings applies it (settings_changed)."""

from secrets import token_hex

from PyQt6.QtWidgets import QVBoxLayout, QWidget

from browser.settings import config_settings
from browser.surfaces.html_surface import HtmlSurface

# Steed's own pages a row or the page's notes lead to (steed:<name>).
PAGES = frozenset(
    (
        "settings",
        "memory",
        "passwords",
        "adblock",
        "access",
        "style",
        "layout",
        "newtab-settings",
        "permissions",
    )
)
# Windows' dialogs a row leads to, by the window's method that opens each.
DIALOGS = {
    "read-aloud": "open_read_aloud_settings",
    "dictation": "open_dictation_settings",
    "shortcuts": "edit_shortcuts",
    "search_keywords": "_open_search_keywords",
    "clear-data": "_open_clear_data",
    "sync": "_open_sync",
    "agents": "_open_agent_tab",
    "extensions": "_open_extensions",
}


class ConfigPage(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.registry = window.profile_manager.registry
        self.config = window.config
        self.context = token_hex(16)
        self.sequence = 0
        self.notice = ""
        self.errors = {}  # key -> why its last change was refused
        self.disposed = False
        self.surface = HtmlSurface("config", self, label="config")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        # What Settings, steed:memory or an agent's reviewed proposal
        # changed shows here too.
        self.registry.settings_changed.connect(self.publish)
        self.registry.layout_changed.connect(self.publish)
        self.registry.page_style.changed.connect(self.publish)
        self.publish()

    def state(self):
        manager = self.browser.profile_manager
        return {
            "context": self.context,
            "ack": self.sequence,
            "rows": config_settings.rows(self.config),
            "records": config_settings.records(self.config),
            "left_out": config_settings.left_out(self.config),
            "notice": self.notice,
            "errors": dict(self.errors),
            "dark": self.registry.page_style.dark(manager.current_profile_name),
        }

    def publish(self, *_):
        if not self.disposed:
            self.surface.publish(self.state(), force=True)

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
        self.notice = ""
        action, key = command.get("action"), command.get("key")
        try:
            if action == "set":
                self.change(key, command.get("value"))
            elif action == "reset":
                setting = config_settings.described(key)
                if setting is None:
                    raise ValueError("That is not one of Steed's settings.")
                self.change(key, config_settings.default(setting), reset=True)
            elif action == "open":
                self.open(key)
            elif action == "open_page":
                self.open_page(command.get("page"))
        except ValueError as error:
            if isinstance(key, str) and config_settings.described(key):
                self.errors[key] = str(error)
            else:
                self.notice = str(error)
        except (OSError, RuntimeError):
            # As Settings says it: config.json couldn't be written, or the
            # engine refused part of the change.
            self.notice = (
                "The change could not be completed. Saved settings are kept; "
                "if it was saved, restart Steed to apply the rest."
            )
        self.publish()

    def change(self, key, value, *, reset=False):
        """Check a value as Settings would, then save and apply it."""
        cleaned = config_settings.validate(self.config, {key: value})
        self.errors.pop(key, None)
        config_settings.apply(self.registry, cleaned, self.browser)
        setting = config_settings.described(key)
        self.notice = (
            f"{key} is back to its default."
            if reset
            else f"Saved {key}."
            + (f" {setting.restart}" if setting is not None and setting.restart else "")
        )

    def open(self, key):
        """Where else a setting is changed: its switch in Settings, its page
        or its dialog."""
        setting = config_settings.described(key)
        found = config_settings.link(setting) if setting is not None else None
        if found is None:
            raise ValueError("That setting is changed only here.")
        if found["kind"] == "settings":
            section, element = found["target"].split(":", 1)
            self.browser._open_settings(section, intent="find:" + element)
        else:
            self.open_page(found["target"])

    def open_page(self, page):
        if page in DIALOGS:
            getattr(self.browser, DIALOGS[page])()
        elif page in PAGES:
            self.browser._new_tab(url="steed:" + page)
        else:
            raise ValueError("That is not one of Steed's pages.")

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.registry.settings_changed.disconnect(self.publish)
        self.registry.layout_changed.disconnect(self.publish)
        self.registry.page_style.changed.disconnect(self.publish)
        self.surface.dispose()
