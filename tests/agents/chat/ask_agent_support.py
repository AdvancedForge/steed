"""A stand-in sidebar and request for tests that ask an agent about a page."""

from PyQt6.QtCore import QUrl


class FakeSidebar:
    def __init__(self):
        self._task_id = None
        self.drafts = []
        self.started = 0
        self.attached = []
        self.quotes = []
        self.focused = 0

    def select_task(self, task):
        self._task_id = task

    def set_draft(self, text, version=None, prepared=False):
        self.drafts.append(text)
        self.prepared = prepared
        return True

    def draft_of(self, task):
        return self.drafts[-1] if self.drafts else ""

    def set_draft_for(self, task, text, prepared=False):
        return self.set_draft(text, prepared=prepared)

    def start_chat(self, agent=None):
        self.started += 1
        self._task_id = "new-task"
        return self._task_id

    def focus_composer(self):
        self.focused += 1

    def isVisible(self):
        return True

    def refresh(self):
        pass

    def attach_tab(self, task_id, tab):
        self.attached.append((task_id, tab))

    def attach_quote(self, task_id, quote, words=""):
        self.quotes.append((task_id, quote, words))

    def attach_tabs(self, task_id, tabs):
        self.attached.append((task_id, list(tabs)))


class Request:
    def __init__(self, selection="", link="", editable=None):
        self.selection, self.link = selection, link
        if editable is not None:
            self.isContentEditable = lambda: editable

    def selectedText(self):
        return self.selection

    def linkUrl(self):
        return QUrl(self.link)
