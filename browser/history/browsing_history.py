"""Bounded, profile-local browsing history for address suggestions."""

import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

from browser.utils import load_json, save_json

logger = logging.getLogger(__name__)
HISTORY_LIMIT = 10000  # Months of browsing; one entry per page.


@dataclass(frozen=True)
class HistoryEntry:
    url: str
    title: str
    # When it was last visited (0: before Steed kept times).
    time: float = 0.0
    # How many times it was visited (1 before Steed counted).
    visits: int = 1


class BrowsingHistory(QObject):
    """Shared by windows using the same profile; private history has no path."""

    changed = pyqtSignal()
    # Pages you deleted (their addresses), as you delete them: history sync
    # dates each deletion then (browser.settings.sync). Not what sync removes.
    deleted = pyqtSignal(list)

    def __init__(self, path: Path | None, parent=None, limit=HISTORY_LIMIT):
        super().__init__(parent)
        self.path = path
        self.limit = limit
        self._entries: dict[str, HistoryEntry] = {}
        self._dirty = False
        self._closed = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(750)
        self._save_timer.timeout.connect(self.flush)
        from browser.history.page_memory import PageMemory

        # What pages said (browser.history.page_memory), forgotten with the history.
        self.memory = PageMemory(
            path.with_name("read_pages.sqlite") if path is not None else None
        )
        raw = load_json(path, []) if path is not None else []
        if isinstance(raw, list):
            for item in reversed(raw[:limit]):
                if not isinstance(item, dict):
                    continue
                entry = self._entry(
                    item.get("url"),
                    item.get("title", ""),
                    item.get("time", 0.0),
                    item.get("visits", 1),
                )
                if entry is not None:
                    self._entries[entry.url] = entry

    @staticmethod
    def _entry(url_text, title, when=0.0, visits=1) -> HistoryEntry | None:
        if not isinstance(url_text, str):
            return None
        from browser.privacy.link_cleaning import without_challenge

        # A bot check's one-time tokens (Reddit's ?solution=…) are no part of
        # the page you visited.
        url = QUrl(without_challenge(url_text))
        if (
            not url.isValid()
            or url.scheme() not in ("http", "https")
            or not url.host()
            or url.userName()
            or url.password()
        ):
            return None
        title = " ".join(title.split())[:200] if isinstance(title, str) else ""
        when = float(when) if isinstance(when, (int, float)) else 0.0
        visits = visits if type(visits) is int and visits > 0 else 1
        return HistoryEntry(url.toString(), title or url.host(), when, visits)

    def entries(self) -> list[HistoryEntry]:
        return list(reversed(self._entries.values()))

    def record(self, url: str, title: str = "") -> None:
        if self._closed:
            return
        entry = self._entry(url, title, time.time())
        if entry is None:
            return
        again = not self._entries or next(reversed(self._entries)) != entry.url
        if not again:
            last = self._entries[entry.url]
            if (last.url, last.title) == (entry.url, entry.title):
                return
        old = self._entries.pop(entry.url, None)
        if old is not None:  # One more visit, unless it is the same one again.
            entry = HistoryEntry(entry.url, entry.title, entry.time, old.visits + again)
        self._entries[entry.url] = entry
        while len(self._entries) > self.limit:
            del self._entries[next(iter(self._entries))]
        self._changed()

    def retitle(self, url: str, title: str) -> None:
        """A visited page's newer title, in place: single-page sites set it
        after changing the address."""
        if self._closed or not isinstance(title, str) or not title.strip():
            return
        entry = self._entry(url, title)
        old = self._entries.get(entry.url) if entry is not None else None
        if old is None or old.title == entry.title:
            return
        self._entries[entry.url] = HistoryEntry(
            entry.url, entry.title, old.time, old.visits
        )
        self._changed()

    def clear(self) -> None:
        if self._closed:
            return
        gone = list(self._entries)
        self._entries.clear()
        self.memory.forget(0)
        self._changed()
        self.flush()
        if gone:
            self.deleted.emit(gone)

    def remove(self, url: str) -> bool:
        """Forget one page (and any text remembered from it)."""
        if self._closed or url not in self._entries:
            return False
        del self._entries[url]
        forget = getattr(self.memory, "forget_url", None)
        if forget is not None:
            forget(url)
        self._changed()
        self.flush()
        self.deleted.emit([url])
        return True

    def remove_since(self, since: float) -> list[str]:
        """Forget pages visited at or after since (0: everything); their URLs."""
        if self._closed:
            return []
        self.memory.forget(since)
        gone = [u for u, e in self._entries.items() if since <= 0 or e.time >= since]
        for url in gone:
            del self._entries[url]
        if gone:
            self._changed()
            self.flush()
            self.deleted.emit(gone)
        return gone

    def remove_between(self, start: float, end: float) -> list[str]:
        """Forget pages last visited from start to end (seconds); their URLs."""
        if self._closed:
            return []
        gone = [u for u, e in self._entries.items() if start <= e.time <= end]
        forget = getattr(self.memory, "forget_url", None)
        for url in gone:
            del self._entries[url]
            if forget is not None:
                forget(url)
        if gone:
            self._changed()
            self.flush()
            self.deleted.emit(gone)
        return gone

    def merge_synced(self, visits, removed=()) -> None:
        """What your other computers' history brings (browser.settings.sync): pages
        visited there later than here ({url: (time, title)}), and pages
        deleted there after their last visit here (removed, as remove()
        does). One entry per page still, in the order of their visits."""
        if self._closed:
            return
        forget = getattr(self.memory, "forget_url", None)
        for url in removed:
            if self._entries.pop(url, None) is not None and forget is not None:
                forget(url)
        for url, (when, title) in visits.items():
            entry = self._entry(url, title, when)
            if entry is None or entry.url != url:
                continue
            old = self._entries.pop(url, None)
            visits_now = old.visits + 1 if old is not None else 1
            self._entries[url] = HistoryEntry(url, entry.title, entry.time, visits_now)
        self._entries = dict(
            sorted(self._entries.items(), key=lambda item: item[1].time)
        )
        while len(self._entries) > self.limit:
            del self._entries[next(iter(self._entries))]
        self._changed()
        self.flush()

    def _changed(self) -> None:
        if self.path is not None:
            self._dirty = True
            self._save_timer.start()
        self.changed.emit()

    def flush(self) -> None:
        self._save_timer.stop()
        if self.path is None or not self._dirty:
            return
        try:
            save_json(self.path, [asdict(entry) for entry in self.entries()])
        except OSError:
            logger.warning("Could not save browsing history to %s", self.path)
        else:
            self._dirty = False

    def close(self) -> None:
        self.flush()
        self.memory.close()
        self._closed = True
