"""steed:memory: choose a memory/performance mode or tune each optimization."""

from secrets import token_hex

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget

from browser.engine import memory_modes
from browser.i18n import fill, number, tr, trn
from browser.surfaces.html_surface import HtmlSurface

REFRESH_MS = 3000
# After the tabs Free memory now unloads have gone, their processes end.
FREED_SETTLE_MS = 1500
# How often Free memory now looks whether its tabs are unloaded yet.
FREEING_CHECK_MS = 100
# A tab has unloaded: its process ends within moments, and the figures
# follow then rather than at the next refresh.
UNLOADED_SETTLE_MS = 500
# How long its message stays (it goes at the next action too): "Unloaded 22
# background tabs: …" stayed up for good (round 18's walk).
NOTICE_MS = 10000


def background_tabs(count):
    return fill(
        trn("{n} background tab", "{n} background tabs", count), n=number(count)
    )


def sharing(count):
    return fill(
        trn("sign-in sharing in {n} profile", "sign-in sharing in {n} profiles", count),
        n=number(count),
    )


class MemoryPage(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.config = window.config
        self.registry = window.profile_manager.registry
        self.context = token_hex(16)
        self.sequence = 0
        self.notice = self.error = ""
        self.disposed = False
        self.surface = HtmlSurface("memory", self, label="memory")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        self.registry.settings_changed.connect(self.publish)
        memory_modes.monitor().changed.connect(self.publish)
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.publish)
        self.timer.start()
        self.soon = QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.setInterval(UNLOADED_SETTLE_MS)
        self.soon.timeout.connect(self.publish)
        memory_modes.events().tab_unloaded.connect(self.soon.start)
        self.said = ""
        self.unsay = QTimer(self)
        self.unsay.setSingleShot(True)
        self.unsay.timeout.connect(self._unsay)
        self.publish()

    def _unsay(self):
        if not self.disposed:
            self.notice = ""
            self.publish()

    def showEvent(self, event):
        super().showEvent(event)
        # In the background it skips its refreshes (and a change to light or
        # dark): shown again, it is current at once, not at its next refresh.
        QTimer.singleShot(0, self.publish)

    def windows(self):
        from browser.window.browser_window import BrowserWindow

        return [
            widget
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, BrowserWindow)
            and not widget._closing
            and widget.profile_manager.registry is self.registry
        ]

    def publish(self):
        if not self.disposed and self.notice != self.said:
            self.said = self.notice
            if self.notice:
                self.unsay.start(NOTICE_MS)
        if (
            self.disposed
            or not self.isVisible()
            and (self.surface.ready or self.surface.asleep)
        ):
            return
        values = memory_modes.values(self.config)
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "mode": memory_modes.mode(self.config),
                "modes": [
                    {
                        "id": name,
                        "label": memory_modes.MODE_LABELS[name],
                        "about": memory_modes.short_schedule(
                            {**values, **memory_modes.preset(name)}
                        ),
                    }
                    for name in memory_modes.MODES
                ],
                "options": [
                    {
                        "key": key,
                        "label": spec["label"],
                        "intro": spec.get("intro", ""),
                        "help": spec["help"],
                        "value": values[key],
                        "choices": [
                            {"value": value, "label": label}
                            for value, label in spec["choices"]
                        ],
                        "presets": spec.get("presets"),
                    }
                    for key, spec in memory_modes.OPTIMIZATIONS.items()
                ],
                "usage": memory_modes.usage(self.windows()),
                "sharing": self._sharing(),
                "schedule": self._schedule(values),
                "pressure": {
                    "low": memory_modes.monitor().low,
                    "available": None
                    if memory_modes.monitor().share is None
                    else round(memory_modes.monitor().share * 100),
                    "saver_active": memory_modes.monitor().low and values["auto_saver"],
                },
                "dark": self.browser.profile_manager.registry.page_style.dark(
                    self.browser.profile_manager.current_profile_name
                ),
                "notice": self.notice,
                "error": self.error,
            },
            force=True,
        )

    def _schedule(self, values):
        """Which mode is in force and when it freezes and unloads background
        tabs, and how to keep one tab loaded when they go soon."""
        current = memory_modes.effective(self.config)
        if values["auto_saver"] and memory_modes.monitor().low:
            name = "Memory saver, while memory is low"
        else:
            name = memory_modes.MODE_LABELS[memory_modes.mode(self.config)]
        said = memory_modes.schedule(current)
        said = f"{name}: {said[0].lower()}{said[1:]}"
        if memory_modes.tabs_go_soon(current):
            said += (
                " To keep one tab running, right-click it and choose Keep this"
                " tab loaded."
            )
        return said

    def _sharing(self):
        """Whether sign-in sharing copies anything now: on (Global's sign-ins
        go to other profiles, or to sites chosen from the cookie list), and
        how many profiles besides Global there are. Its hidden helpers run
        for the cookie list too, so their count alone said "Copying Global's
        sign-ins" with sharing off and no other profile."""
        manager = self.browser.profile_manager
        registry = manager.registry
        sites = any(state.get("opt_in") for state in registry.sharing.states.values())
        others = [name for name in manager.list_profiles() if name != "global"]
        return {
            "on": bool(others) and (not registry.sharing_off() or sites),
            "mode_off": registry.sharing_off(),
            "profiles": len(others),
        }

    def _changed(self):
        """Every window and the process-wide policies follow the new values."""
        self.registry.settings_changed.emit()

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
        action = command.get("action")
        try:
            if action == "mode":
                memory_modes.apply_mode(self.config, command.get("mode"))
                self.notice = (
                    memory_modes.MODE_LABELS[command["mode"]] + " applied to Steed."
                )
                self._changed()
            elif action == "set":
                memory_modes.set_value(
                    self.config, command.get("key"), command.get("value")
                )
                self.notice = "Saved."
                self._changed()
            elif action == "free":
                windows = self.windows()
                before = memory_modes.usage(windows)["total_mb"]
                freed = memory_modes.free_now(windows)
                # What it did, and only that: "resting sign-in sharing in 0
                # profiles" was said too (round 18's walk).
                tabs, rested = freed["unloaded"], freed["inspectors"]
                if tabs:
                    self.notice = (
                        fill(
                            tr("Unloading {tabs} and resting {sharing}…"),
                            tabs=background_tabs(tabs),
                            sharing=sharing(rested),
                        )
                        if rested
                        else fill(tr("Unloading {tabs}…"), tabs=background_tabs(tabs))
                    )
                    # Each site saves its state first (a few seconds at most);
                    # what it freed is measured once every tab is unloaded.
                    self._freeing(before, freed)
                else:
                    self.notice = (
                        tr(
                            "Every background tab is unloaded already or has to "
                            "keep running (playing sound, shared with an agent, "
                            "loading or kept loaded)."
                        )
                        + " "
                        + (
                            fill(
                                tr(
                                    "Rested {sharing} and gave freed memory back "
                                    "to the system."
                                ),
                                sharing=sharing(rested),
                            )
                            if rested
                            else tr("Gave freed memory back to the system.")
                        )
                    )
            elif action == "unload":
                pid = command.get("pid")
                if type(pid) is not int or pid <= 0:
                    raise ValueError("Choose a tab from the list.")
                count = memory_modes.unload_tabs(self.windows(), pid=pid)
                self.notice = (
                    fill(
                        trn(
                            "Unloading {n} tab: it comes back when you select it.",
                            "Unloading {n} tabs: each comes back when you select it.",
                            count,
                        ),
                        n=number(count),
                    )
                    if count
                    else tr("That tab has to keep running, or is unloaded already.")
                )
            elif action != "refresh":
                raise ValueError("Unsupported memory request.")
        except ValueError as error:
            self.error = str(error)
        self.publish()

    def _freeing(self, before, freed):
        """Say what Free memory now freed as soon as the tabs it unloads are
        unloaded (their processes end within moments): "Unloading 26
        background tabs…" stayed 2.5 s after the rows said Unloaded, its
        result waiting as long as a site may take to save itself, and more,
        whatever the tabs took (round 18's walk)."""
        from time import monotonic

        from browser.engine.page_unload import DISCARD_TIMEOUT_MS

        latest = monotonic() + (DISCARD_TIMEOUT_MS + FREED_SETTLE_MS) / 1000

        def check():
            if self.disposed:
                return
            windows = self.windows()
            busy = any(
                getattr(tab, "unloading", False)
                for window in windows
                for tab in window.tabs
            )
            if busy and monotonic() < latest:
                QTimer.singleShot(FREEING_CHECK_MS, check)
                return
            QTimer.singleShot(UNLOADED_SETTLE_MS, lambda: self._freed(before, freed))

        QTimer.singleShot(FREEING_CHECK_MS, check)

    def _freed(self, before, freed):
        """Free memory now, done: how many tabs and how much memory."""
        if self.disposed:
            return
        # The tabs have gone now: what they held in Steed's own process goes
        # back to the system before it is measured (trimmed when you pressed
        # the button, it had not been freed yet).
        from browser.engine import memory_trim

        memory_trim.release_now()
        now = memory_modes.usage(self.windows())
        after = now["total_mb"]
        saved = before - after
        # What runs without a tab: the unloaded tabs' sites' workers have
        # ended with them (memory_modes.end_leftovers), but a closed site's
        # service worker keeps its process, and what its tab used, for up
        # to a minute, and an extension's runs while it is on: say so, or
        # the figure reads as all Steed will ever free.
        lingering = now.get("parts", {}).get("background", {}).get("mb", 0)
        tabs, rested = freed["unloaded"], freed["inspectors"]
        did = (
            fill(
                tr("Unloaded {tabs} and rested {sharing}:"),
                tabs=background_tabs(tabs),
                sharing=sharing(rested),
            )
            if tabs and rested
            else fill(tr("Unloaded {tabs}:"), tabs=background_tabs(tabs))
            if tabs
            else fill(tr("Rested {sharing}:"), sharing=sharing(rested))
            if rested
            else ""
        )
        figures = (
            fill(
                tr("{saved} MB freed, Steed now uses {after} MB."),
                saved=number(saved),
                after=number(after),
            )
            if saved > 0
            else fill(tr("Steed uses {after} MB."), after=number(after))
        )
        still = (
            fill(
                tr(
                    "Background work still uses {mb} MB: extensions', and sites "
                    "you closed, which end within a minute."
                ),
                mb=number(lingering),
            )
            if lingering
            else ""
        )
        self.notice = " ".join(part for part in (did, figures, still) if part)
        self.publish()

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        self.timer.stop()
        self.soon.stop()
        self.registry.settings_changed.disconnect(self.publish)
        memory_modes.monitor().changed.disconnect(self.publish)
        memory_modes.events().tab_unloaded.disconnect(self.soon.start)
        self.surface.dispose()
