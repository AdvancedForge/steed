"""steed:access: what agents and local pages may do, by capability or preset."""

from secrets import token_hex

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from browser.agents.access import access_levels
from browser.surfaces.html_surface import HtmlSurface

AREA_TEXT = {
    "agents": (
        "What each kind of thing may do",
        "Never: agents can't, in any mode. Ask: the mode above decides. Always: "
        "no popup (only for public sites and your Downloads folder). Applies to "
        "new requests; access already approved stays until the chat ends.",
    ),
    "pages": (
        "Local pages",
        "Your custom New Tab and Welcome pages. They can ask Steed for data with "
        'fetch("steed://newtab/api/fetch?url=…"), /api/tabs, /api/history and '
        "/api/bookmarks. Ask shows a question the first time in a session.",
    ),
}


class AccessPage(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.config = window.config
        self.registry = window.profile_manager.registry
        self.context = token_hex(16)
        self.sequence = 0
        self.notice = self.error = ""
        self.disposed = False
        self.surface = HtmlSurface("access", self, label="access")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        self.registry.settings_changed.connect(self.publish)
        self.publish()

    def publish(self):
        if self.disposed:
            return
        areas = []
        for area, (_, capabilities, _default) in access_levels.AREAS.items():
            title, text = AREA_TEXT[area]
            current = access_levels.values(self.config, area)
            areas.append(
                {
                    "id": area,
                    "title": title,
                    "text": text,
                    "own_search": {
                        "label": access_levels.OWN_SEARCH_TEXT[0],
                        "help": access_levels.OWN_SEARCH_TEXT[1],
                        "value": access_levels.own_web_search(self.config),
                        "choices": [
                            {"id": key, "label": label}
                            for key, label in access_levels.OWN_SEARCH.items()
                        ],
                    }
                    if area == "agents"
                    else None,
                    "preset": access_levels.preset_of(self.config, area),
                    "capabilities": [
                        {
                            "id": name,
                            "label": spec["label"],
                            "help": spec["help"],
                            "policy": current[name],
                        }
                        for name, spec in capabilities.items()
                    ],
                }
            )
        tasks = self.registry._tasks
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "areas": areas,
                "presets": [
                    {"id": name, "label": access_levels.PRESET_LABELS[name]}
                    for name in access_levels.PRESETS
                ],
                "policies": [
                    {"id": name, "label": access_levels.POLICY_LABELS[name]}
                    for name in access_levels.POLICIES
                ],
                "yolo": bool(tasks is not None and tasks.auto_approve_requests),
                # How much agents ask first, and sites with their own rule.
                "mode": access_levels.agent_mode(self.config),
                "modes": [
                    {"id": key, "label": label, "help": text}
                    for key, (label, text) in access_levels.MODES.items()
                ],
                "sites": access_levels.site_rules(self.config),
                "site_rules": [
                    {"id": key, "label": label}
                    for key, label in access_levels.SITE_RULES.items()
                ],
                "dark": self.registry.page_style.dark(
                    self.browser.profile_manager.current_profile_name
                ),
                "notice": self.notice,
                "error": self.error,
            },
            force=True,
        )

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
        self.notice = self.error = ""
        area = command.get("area")
        try:
            if command.get("action") == "preset":
                access_levels.apply_preset(self.config, area, command.get("preset"))
                self.notice = (
                    f"{AREA_TEXT[area][0]}: "
                    f"{access_levels.PRESET_LABELS[command['preset']]} applied."
                )
            elif command.get("action") == "set":
                access_levels.set_policy(
                    self.config, area, command.get("capability"), command.get("policy")
                )
                self.notice = "Saved."
            elif command.get("action") == "mode":
                # After this command returns: YOLO asks you first.
                mode = command.get("value")
                if mode not in access_levels.MODES:
                    raise ValueError("Choose one of the four modes.")
                QTimer.singleShot(0, lambda: self.set_mode(mode))
                self.publish()
                return
            elif command.get("action") == "site_rule":
                access_levels.set_site_rule(
                    self.config, command.get("site"), command.get("rule")
                )
                self.notice = "Saved."
            elif command.get("action") == "site_remove":
                access_levels.remove_site(self.config, command.get("site"))
                self.notice = "Removed."
            elif command.get("action") == "clear_starters":
                access_levels.clear_starters(self.config)
                self.notice = "The starter list is removed; your own sites stay."
            elif command.get("action") == "own_search":
                access_levels.set_own_web_search(self.config, command.get("value"))
                self.notice = "Saved. Chats you start from now on use it."
            else:
                raise ValueError("Unsupported access request.")
            self.registry.settings_changed.emit()
        except (ValueError, KeyError) as error:
            self.error = str(error).strip("'") or "That change could not be saved."
        self.publish()

    def set_mode(self, mode):
        if self.disposed:
            return
        if self.browser.set_agent_mode(mode):
            self.notice = "Saved: " + access_levels.MODES[mode][0] + "."
        self.publish()

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.registry.settings_changed.disconnect(self.publish)
        self.surface.dispose()
