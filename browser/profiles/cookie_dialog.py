"""Cookie viewer/editor dialog."""

from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.profiles.cookie_manager import CookieInfo, CookieManager
from browser.surfaces.html_dialog import HtmlSettingsDialog, needs_rows, needs_selection
from browser.surfaces.prompts import MessageBox as QMessageBox


class CookieDialog(HtmlSettingsDialog):
    """Dialog for viewing and managing cookies."""

    def __init__(self, manager: CookieManager, parent=None, protect_deletion=None):
        super().__init__(parent)
        self.manager = manager
        self.protect_deletion = protect_deletion or (lambda cookies: None)
        self.cookies = manager.get_all_cookies()
        self.displayed_cookies = []
        self.setup_ui()
        self.populate_table()
        manager.cookies_loaded.connect(self.update_cookies)
        self.finished.connect(
            lambda: manager.cookies_loaded.disconnect(self.update_cookies)
        )
        manager.load_all_cookies()

    def update_cookies(self, cookies):
        unchanged = len(cookies) == len(self.cookies) and all(
            before.cookie == after.cookie
            for before, after in zip(self.cookies, cookies, strict=True)
        )
        self.cookies = cookies
        self.status.setText(self.manager.status)
        # Repeated enumeration must not replace row identities during a click.
        if not unchanged:
            self.filter_cookies(self.filter_input.text())

    def setup_ui(self) -> None:
        """Set up the UI."""
        self.setWindowTitle("Cookies")
        self.setMinimumSize(800, 600)

        layout = QVBoxLayout(self)
        self.status = QLabel(self.manager.status)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        # Filter
        filter_layout = QHBoxLayout()
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText("Filter by domain or name...")
        self.filter_input.textChanged.connect(self.filter_cookies)
        filter_layout.addWidget(self.filter_input)
        layout.addLayout(filter_layout)
        self.filter_input.setFocus()  # Opening Cookies lands here.

        # Cookie table
        self.table = QTableWidget()
        self.table.setProperty("empty", "No cookies stored for this profile.")
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["Domain", "Name", "Value", "Path", "Expires", "Secure"]
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

        # Buttons
        button_layout = QHBoxLayout()

        self.delete_btn = QPushButton("Delete selected")
        self.delete_btn.clicked.connect(self.delete_selected)

        self.clear_all_btn = QPushButton("Clear all")
        self.clear_all_btn.clicked.connect(self.clear_all)
        self.delete_site_btn = QPushButton("Delete selected sites")
        self.delete_site_btn.clicked.connect(self.delete_sites)

        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)

        button_layout.addWidget(self.delete_btn)
        button_layout.addWidget(self.delete_site_btn)
        button_layout.addWidget(self.clear_all_btn)
        needs_selection(self.table, [self.delete_btn, self.delete_site_btn])
        needs_rows(self.table, [self.clear_all_btn])
        button_layout.addStretch()
        button_layout.addWidget(self.close_btn)
        layout.addLayout(button_layout)

    def populate_table(self, cookies: list[CookieInfo] | None = None) -> None:
        """Populate the table with cookies."""
        if cookies is None:
            cookies = self.cookies
        self.displayed_cookies = list(cookies)

        self.table.clearSelection()
        self.table.setRowCount(len(cookies))

        for row, cookie_info in enumerate(cookies):
            self.table.setItem(row, 0, QTableWidgetItem(cookie_info.domain))
            self.table.setItem(row, 1, QTableWidgetItem(cookie_info.name))

            # Truncate long values
            value = cookie_info.value
            if len(value) > 50:
                value = value[:47] + "..."
            self.table.setItem(row, 2, QTableWidgetItem(value))

            self.table.setItem(row, 3, QTableWidgetItem(cookie_info.path))

            expires = (
                cookie_info.expiration_date.toString()
                if cookie_info.expiration_date.isValid()
                else "Session"
            )
            self.table.setItem(row, 4, QTableWidgetItem(expires))

            self.table.setItem(
                row, 5, QTableWidgetItem("Yes" if cookie_info.is_secure else "No")
            )

        self.table.resizeColumnsToContents()

    def filter_cookies(self, text: str) -> None:
        """Filter cookies by domain or name."""
        text = text.lower()
        if not text:
            self.populate_table()
            return

        filtered = [
            c
            for c in self.cookies
            if text in c.domain.lower() or text in c.name.lower()
        ]
        self.populate_table(filtered)

    def delete_selected(self) -> None:
        """Delete selected cookies."""
        selected_rows = set()
        for item in self.table.selectedItems():
            selected_rows.add(item.row())

        if not selected_rows:
            return

        # Confirmations run a nested event loop. Capture objects before live
        # cookie updates have an opportunity to reorder the displayed rows.
        cookies = [self.displayed_cookies[row] for row in sorted(selected_rows)]

        reply = QMessageBox.question(
            self,
            "Delete cookies",
            f"Delete {len(selected_rows)} cookie(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.protect_deletion([cookie.cookie for cookie in cookies])
            for cookie in cookies:
                self.manager.delete_cookie(cookie)

    def delete_sites(self):
        rows = {item.row() for item in self.table.selectedItems()}
        # Capture the cookie objects before the confirmation runs a nested event
        # loop that may reorder the displayed rows.
        cookies = [
            self.displayed_cookies[row]
            for row in sorted(rows)
            if 0 <= row < len(self.displayed_cookies)
        ]
        if not cookies:
            return
        sites = sorted({cookie.domain.lstrip(".").lower() for cookie in cookies})
        # Site deletion deliberately spans the whole store, including rows the
        # current filter hides; say so instead of silently widening the action.
        extra = [
            cookie
            for cookie in self.manager.get_all_cookies()
            if any(
                cookie.domain.lower().lstrip(".").endswith("." + site)
                or cookie.domain.lower().lstrip(".") == site
                for site in sites
            )
            and cookie not in cookies
        ]
        reply = QMessageBox.question(
            self,
            "Delete site cookies",
            "Delete all cookies for these domains and their subdomains"
            + (
                f" ({len(cookies) + len(extra)} cookies, including filtered rows)?"
                if extra
                else "?"
            )
            + "\n"
            + "\n".join(sites),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            cookies += extra
            self.protect_deletion([cookie.cookie for cookie in cookies])
            for cookie in cookies:
                self.manager.delete_cookie(cookie)

    def clear_all(self) -> None:
        """Clear all cookies."""
        reply = QMessageBox.question(
            self,
            "Clear all cookies",
            "Delete all cookies?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.protect_deletion(None)
            self.manager.clear_all_cookies()
