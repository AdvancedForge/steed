"""Progress and explicit controls for shared downloads."""

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from browser.i18n import N_, fill, tr, trn
from browser.incognito import is_private
from browser.newtab.start_pages import profile_title
from browser.surfaces.html_dialog import HtmlSettingsDialog
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.surfaces.prompts import MessageBox as QMessageBox


def reveal_file(path):
    """Show a file selected in the file manager, or open its folder."""
    from PyQt6.QtCore import QUrl
    from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

    path = Path(path)
    if path.exists():
        # Nautilus, Nemo, Dolphin, Thunar and Caja answer this desktop standard.
        manager = QDBusInterface(
            "org.freedesktop.FileManager1",
            "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1",
            QDBusConnection.sessionBus(),
        )
        if manager.isValid():
            reply = manager.call(
                "ShowItems", [QUrl.fromLocalFile(str(path)).toString()], ""
            )
            if reply.type() != QDBusMessage.MessageType.ErrorMessage:
                return True
    folder = path.parent if path.parent.exists() else None
    return bool(folder) and QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def choose_download_destination(suggested, parent=None, config=None):
    """UI adapter; managers can instead receive a noninteractive destination.
    Files go straight to Downloads (a free name) unless Settings → General →
    "Ask where to save each download" is on."""
    from browser.downloads import download_manager

    if config is None or not config.get("ask_download_location", False):
        return download_manager.free_path(download_manager.download_folder(), suggested)
    directory = download_manager.download_folder()
    path, _ = QFileDialog.getSaveFileName(
        parent, tr("Save download"), str(directory / Path(suggested).name)
    )
    return path


def open_download_folder():
    """The folder downloads go to, in the file manager (download_folder
    makes it if it isn't there yet)."""
    from PyQt6.QtCore import QUrl

    from browser.downloads import download_manager

    folder = download_manager.download_folder()
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


_ICONS = {}  # One icon per kind of file, so each is drawn once.


def file_icon(path):
    """The desktop's icon for a kind of file (a PDF, a picture, an archive…)."""
    from PyQt6.QtCore import QFileInfo, QMimeDatabase
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QFileIconProvider

    kind = QMimeDatabase().mimeTypeForFile(
        str(path), QMimeDatabase.MatchMode.MatchExtension
    )
    icon = _ICONS.get(kind.name())
    if icon is None:
        icon = QIcon.fromTheme(kind.iconName(), QIcon.fromTheme(kind.genericIconName()))
        if icon.isNull():
            icon = QFileIconProvider().icon(QFileInfo(str(path)))
        if icon.isNull():  # No icon theme: a plain file.
            icon = QApplication.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        _ICONS[kind.name()] = icon
    return icon


def size(count):
    """A file size people read: 45 bytes, 812 KB, 1.2 MB."""
    count = int(count or 0)
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if count >= scale:
            value = count / scale
            return f"{value:.1f} {unit}" if value < 10 else f"{value:,.0f} {unit}"
    return fill(trn("{n} byte", "{n} bytes", count), n=count)


COLUMNS = ["Name", "Profile", "Progress", "Status", "Destination", "Problem"]
# The columns' headings, in the language Steed is shown in.
HEADINGS = {
    "Name": N_("Name"),
    "Profile": N_("Profile"),
    "Progress": N_("Progress"),
    "Status": N_("Status"),
    "Destination": N_("Destination"),
    "Problem": N_("Problem"),
}
# What can be done with a download, by the label people see.
ACTIONS = (
    (N_("Open"), "open"),
    (N_("Show in folder"), "reveal"),
    (N_("Pause"), "pause"),
    (N_("Resume"), "resume"),
    (N_("Cancel"), "cancel"),
    (N_("Retry"), "retry"),
    (N_("Copy path"), "copy_path"),
    (N_("Add to library…"), "library"),
)
# A download's state as its Status column says it.
STATES = {
    "Requested": N_("Requested"),
    "InProgress": N_("In progress"),
    "Completed": N_("Completed"),
    "Cancelled": N_("Cancelled"),
    "Interrupted": N_("Interrupted"),
}


class DownloadDialog(HtmlSettingsDialog):
    def __init__(
        self,
        manager,
        parent=None,
        *,
        tasks=None,
        page_for=None,
        profiles=None,
        engine=None,
    ):
        super().__init__(parent)
        self.manager = manager
        # The engine profile of the window it is for: an incognito window
        # lists its own downloads, and no other window lists them.
        self.engine = engine
        # Returns the profiles there are: with more than one, each download
        # says which it came from.
        self.profiles = profiles or (lambda: ["global"])
        # Returns a page of a profile, for trying a download again.
        self.page_for = page_for
        # Returns the task service that owns the agent file library, if any.
        self.tasks = tasks
        self.setWindowTitle(tr("Downloads"))
        self.resize(850, 420)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            tr("Search filenames, profiles and destinations")
        )
        self.search.setAccessibleName(tr("Search downloads"))
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.search.setFocus()  # Opening Downloads lands here.
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setProperty("empty_title", tr("Nothing downloaded yet"))
        self.table.setProperty("empty", tr("Files you download appear here."))
        self.table.setProperty("empty_icon", "downloads")
        self.table.setProperty("empty_action", tr("Open Downloads folder"))
        self.table.empty_action = open_download_folder
        self.table.setProperty("row_icons", True)  # Each file's kind.
        self.table.setHorizontalHeaderLabels([tr(HEADINGS[c]) for c in COLUMNS])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        # Double-click opens a finished file; right-click offers the rest.
        self.table.itemDoubleClicked.connect(lambda _: self.open_chosen())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.row_menu)
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        self.action_buttons = {}
        for label, action in ACTIONS:
            if action == "library" and tasks is None:
                continue
            button = QPushButton(tr(label))
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, a=action: self.perform(a))
            buttons.addWidget(button)
            self.action_buttons[action] = button
        close = QPushButton(tr("Close"))
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        manager.changed.connect(self.refresh)
        self.finished.connect(lambda: manager.changed.disconnect(self.refresh))
        self.search.textChanged.connect(self.refresh)
        self.table.itemSelectionChanged.connect(self._fit_buttons)
        self.refresh()

    def selected_key(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self):
        selected = self.selected_key()
        query = self.search.text().casefold().strip()
        records = [
            (key, record)
            for key, record in reversed(list(self.manager.records.items()))
            if (self.engine is None or self.manager.shown_in(key, self.engine))
            and (
                not query
                or query
                in "\n".join((record.name, record.profile, record.path)).casefold()
            )
        ]
        # Drop old row indices before restoring selection by download identity.
        self.table.setRowCount(0)
        self.table.setRowCount(len(records))
        for row, (key, record) in enumerate(records):
            progress = (
                size(record.total or record.received)
                if record.state == "DownloadCompleted"
                else fill(
                    tr("{done} of {total}"),
                    done=size(record.received),
                    total=size(record.total),
                )
                if record.total > 0
                else fill(tr("{done} (size unknown)"), done=size(record.received))
            )
            state = record.state.removeprefix("Download")
            values = (
                record.name,
                profile_title(record.profile),
                progress,
                tr("Paused") if record.paused else tr(STATES.get(state, state)),
                record.path,
                record.error,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, key)
            self.table.item(row, 0).setIcon(file_icon(record.path or record.name))
            if key == selected:
                self.table.selectRow(row)
        if self.table.currentRow() < 0 and records:
            # The newest download is chosen, so what it can do shows at once.
            self.table.selectRow(0)
        # What went wrong, only when something did.
        self.table.setColumnHidden(
            COLUMNS.index("Problem"), not any(r.error for _, r in records)
        )
        # Which profile, only when there is more than one to mean.
        self.table.setColumnHidden(
            COLUMNS.index("Profile"),
            len(self.profiles()) < 2 and len({r.profile for _, r in records}) < 2,
        )
        self.table.resizeColumnsToContents()
        self._fit_buttons()

    def _fit_buttons(self):
        """Only what this download can do now: pause a running one, open a
        finished one, retry one that failed."""
        record = self.manager.records.get(self.selected_key())
        state = record.state if record is not None else None
        running = state in ("DownloadInProgress", "DownloadRequested")
        paused = running and bool(record.paused)
        done = state == "DownloadCompleted"
        failed = state in ("DownloadInterrupted", "DownloadCancelled")
        show = {
            "pause": running and not paused,
            "resume": paused,
            "cancel": running,
            "retry": failed,
            "open": done,
            "reveal": done,
            "copy_path": record is not None,
            "library": done,
        }
        for action, button in self.action_buttons.items():
            button.setVisible(show.get(action, True))

    def available(self):
        """The actions the chosen download offers now, in ACTIONS order."""
        return [
            action
            for _, action in ACTIONS
            if action in self.action_buttons
            and not self.action_buttons[action].isHidden()
        ]

    def open_chosen(self):
        if "open" in self.available():
            self.perform("open")

    def row_menu(self, pos=None):
        """Right-click a download: what its buttons offer, beside it."""
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QMenu

        labels = dict((action, label) for label, action in ACTIONS)
        menu = QMenu(self)
        for action in self.available():
            menu.addAction(tr(labels[action]), lambda a=action: self.perform(a))
        if menu.isEmpty():
            return
        from browser.surfaces.html_menu import show_context_menu

        self.menu = menu
        show_context_menu(
            menu,
            self,
            self.table.viewport().mapToGlobal(pos)
            if pos is not None
            else QCursor.pos(),
        )

    def perform(self, action):
        key = self.selected_key()
        record = self.manager.records.get(key)
        if record is None:
            return
        if action == "copy_path":
            QApplication.clipboard().setText(record.path)
            return
        if action == "library":
            self.add_to_library(record)
            return
        if action == "retry":
            page = self.page_for(record.profile) if self.page_for else None
            if not self.manager.can_retry(key) or page is None:
                QMessageBox.information(
                    self,
                    tr("Download"),
                    tr(
                        "Only failed or cancelled web downloads from a profile that is "
                        "open can be tried again."
                    ),
                )
                return
            self.manager.retry(key, page)
            return
        if action in ("open", "reveal"):
            if not Path(record.path).exists() or (
                action == "open" and record.state != "DownloadCompleted"
            ):
                QMessageBox.warning(
                    self, tr("Download"), tr("The completed file is not available.")
                )
                return
            if action == "reveal":
                reveal_file(record.path)
            else:
                QDesktopServices.openUrl(self.manager.file_url(record))
        else:
            self.manager.control(key, action)

    def add_to_library(self, record):
        """Copy a finished download into a chosen agent file library folder."""
        from browser.agents.tasks.file_library import read_import

        path = Path(record.path)
        private = is_private(record.profile) or any(
            self.manager.records.get(key) is record for key in self.manager.private
        )
        if private:
            QMessageBox.warning(
                self,
                tr("Add to library"),
                tr(
                    "Downloads from incognito and private profile windows are not "
                    "added to the library."
                ),
            )
            return
        if record.state != "DownloadCompleted" or not path.is_file():
            QMessageBox.warning(
                self, tr("Add to library"), tr("The completed file is not available.")
            )
            return
        library = self.tasks().library
        folders = library.folders()
        if not folders:
            QMessageBox.information(
                self,
                tr("Add to library"),
                tr("Create a folder in the agent File Library first."),
            )
            return
        labels = [
            folder["name"] + ("" if folder["enabled"] else " (agent access off)")
            for folder in folders
        ]
        label, accepted = QInputDialog.getItem(
            self,
            tr("Add to library"),
            tr("Copy into library folder:"),
            labels,
            0,
            False,
        )
        if not accepted or label not in labels:
            return
        folder = folders[labels.index(label)]
        try:
            ((name, data),) = read_import([path])
            name = library.available_path(folder["id"], name)
            library.import_files(folder["id"], [(name, data)])
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Add to library"), str(error))
            return
        QMessageBox.information(
            self,
            tr("Add to library"),
            fill(tr("Copied to {path}."), path=f"{folder['name']}/{name}")
            + (
                ""
                if folder["enabled"]
                else " "
                + tr("Agents can use it once that folder's access is turned on.")
            ),
        )
