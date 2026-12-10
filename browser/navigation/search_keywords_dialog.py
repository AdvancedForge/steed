"""Settings → General → Search keywords (also Tools → Customize → Search
Keywords…): built-in and your own address bar keywords, to add, change or
remove."""

from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.i18n import fill, tr
from browser.navigation import search_keywords
from browser.surfaces.html_dialog import HtmlSettingsDialog
from browser.surfaces.prompts import MessageBox


class SearchKeywordsDialog(HtmlSettingsDialog):
    def __init__(self, config, parent=None, on_change=None):
        super().__init__(parent)
        self.config = config
        # Called after each change (Settings lists the keywords too).
        self.on_change = on_change
        self.setWindowTitle(tr("Search keywords"))
        self.resize(720, 460)
        layout = QVBoxLayout(self)
        notice = QLabel(
            tr(
                "Type a keyword, a space and your search in the address bar: “w steed”"
                " searches Wikipedia. Select one to change it; add your own search"
                " with {q} where the words go."
            )
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            [tr("Keyword"), tr("Searches"), tr("Address")]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setProperty("empty", tr("No keywords: add one below"))
        self.table.itemSelectionChanged.connect(self.edit_selected)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.keyword = QLineEdit(placeholderText=tr("Keyword, e.g. mdn"))
        self.name = QLineEdit(placeholderText=tr("Name, e.g. MDN"))
        self.url = QLineEdit(
            placeholderText="https://developer.mozilla.org/search?q={q}"
        )
        self.save_button = QPushButton(tr("Save keyword"))
        # Enter in any of the three fields saves it.
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self.add)
        for widget, stretch in ((self.keyword, 1), (self.name, 1), (self.url, 3)):
            row.addWidget(widget, stretch)
        self.url.returnPressed.connect(self.add)
        row.addWidget(self.save_button)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        self.remove_button = QPushButton(tr("Remove"))
        self.remove_button.clicked.connect(self.remove)
        self.restore_button = QPushButton(tr("Bring back Steed's keywords"))
        self.restore_button.clicked.connect(self.restore)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        buttons.addWidget(self.remove_button)
        buttons.addWidget(self.restore_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.refresh()

    def custom(self):
        value = self.config.get("search_keywords", {})
        return dict(value) if isinstance(value, dict) else {}

    def _changed(self):
        self.refresh()
        if self.on_change is not None:
            self.on_change()

    def refresh(self):
        found = search_keywords.listed(self.config)
        self.table.setRowCount(len(found))
        for row, (keyword, name, url, yours) in enumerate(found):
            label = name if yours else fill(tr("{name} (built in)"), name=name)
            for column, value in enumerate((keyword, label, url)):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.restore_button.setVisible(bool(search_keywords.removed(self.config)))

    def selected(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        return item.text() if item is not None else None

    def edit_selected(self):
        """The selected keyword in the fields below, to change and save."""
        keyword = self.selected()
        found = search_keywords.keywords(self.config).get(keyword)
        if found is None:
            return
        self.keyword.setText(keyword)
        self.name.setText(found[0])
        self.url.setText(found[1])

    def add(self):
        try:
            keyword, name, url = search_keywords.clean(
                self.keyword.text(), self.name.text(), self.url.text()
            )
        except ValueError as error:
            MessageBox.warning(self, tr("Search keywords"), str(error))
            return
        custom = self.custom()
        if keyword not in custom and len(custom) >= search_keywords.MAX_CUSTOM:
            MessageBox.warning(
                self, tr("Search keywords"), tr("Remove a keyword first.")
            )
            return
        builtin = search_keywords.BUILT_IN.get(keyword)
        if builtin == (name, url):
            # Steed's own again: no copy of yours needed.
            custom.pop(keyword, None)
        else:
            custom[keyword] = [name, url]
        self.config.set("search_keywords", custom)
        off = search_keywords.removed(self.config) - {keyword}
        self.config.set("search_keywords_off", sorted(off))
        for field in (self.keyword, self.name, self.url):
            field.clear()
        self._changed()

    def remove(self):
        keyword = self.selected()
        if keyword is None:
            MessageBox.information(
                self, tr("Search keywords"), tr("Select a keyword to remove.")
            )
            return
        custom = self.custom()
        custom.pop(keyword, None)
        self.config.set("search_keywords", custom)
        if keyword in search_keywords.BUILT_IN:
            # A built-in one stays off until you bring Steed's keywords back.
            off = search_keywords.removed(self.config) | {keyword}
            self.config.set("search_keywords_off", sorted(off))
        for field in (self.keyword, self.name, self.url):
            field.clear()
        self._changed()

    def restore(self):
        """Steed's built-in keywords you removed come back (yours stay)."""
        self.config.set("search_keywords_off", [])
        self._changed()
