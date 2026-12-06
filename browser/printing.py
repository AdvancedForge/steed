"""Printing a page on a printer: the engine's own PDF, handed to the print
system (CUPS), as Chrome and Firefox do on Linux.

Qt WebEngine's own way (QWebEngineView.print) draws every page as a picture
at the printer's resolution, 1200 dpi through CUPS: about half a gigabyte of
memory a page, and a job of pictures where the page had text. Steed asks the
engine for the page's PDF instead, as Print to File does, and gives it to
CUPS's ``lp`` with what the print dialog chose: the printer, copies and
collation, two-sided, paper and orientation, black and white, and the
dialog's own CUPS options (pages per sheet, odd or even pages, banners, the
printer's Properties), the options Qt itself sends with its pictures.

config ``print_with``: "pdf" (the default; Qt's way, at 300 dpi, when the
computer has no ``lp``), "pictures" (Qt's way at 300 dpi, for a printer that
mis-prints PDFs) or "command" (your own command, ``print_command``, given
the PDF).
"""

import os
import shlex
import shutil
import tempfile

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal

LP = "lp"  # CUPS's print command (tests point it at a stand-in).
PICTURE_DPI = 300  # Pictures, when pages are drawn: sharp, about 35 MB an A4 page.
WAYS = {
    "pdf": "The page's PDF to the print system (lp)",
    "pictures": "Pages drawn as pictures at 300 dpi",
    "command": "Your own command",
}
PLACEHOLDERS = ("{file}", "{printer}", "{copies}", "{title}")
CUPS_OPTIONS = 0xFE00  # Qt's PPK_CupsOptions: the CUPS options the dialog chose.
COMMAND_SECONDS = 120  # A print command that hasn't ended by then is stopped.


def way(config, printer):
    """How this printer gets the page: "pdf", "command" or "pictures"."""
    from PyQt6.QtPrintSupport import QPrinter

    if printer.outputFormat() != QPrinter.OutputFormat.NativeFormat:
        return "pictures"
    chosen = config.get("print_with", "pdf")
    if chosen == "command":
        return "command" if str(config.get("print_command", "")).strip() else "pdf"
    if chosen == "pictures":
        return "pictures"
    return "pdf" if shutil.which(LP) else "pictures"


def dialog_options(printer):
    """The CUPS options the print dialog chose that QPrinter has no call for
    (pages per sheet, odd or even pages, banner pages, the printer's
    Properties): Qt keeps them on the printer's engine as name, value…"""
    from PyQt6.QtPrintSupport import QPrintEngine

    engine = printer.printEngine()
    if engine is None:
        return []
    try:
        found = engine.property(QPrintEngine.PrintEnginePropertyKey(CUPS_OPTIONS))
    except (TypeError, ValueError):
        return []
    if not isinstance(found, (list, tuple)):
        return []
    found = [str(item) for item in found]
    return [(found[i], found[i + 1]) for i in range(0, len(found) - 1, 2) if found[i]]


def job_options(printer):
    """The CUPS options for this job, as Qt's own CUPS printing sends them
    (QCupsPrintEngine), plus black and white: the engine's PDF is in colour."""
    from PyQt6.QtGui import QPageLayout
    from PyQt6.QtPrintSupport import QPrinter

    layout = printer.pageLayout()
    options = {}
    key = layout.pageSize().key()
    if key:
        options["media"] = key
    copies = max(1, printer.copyCount())
    if copies > 1:
        options["copies"] = str(copies)
        if printer.collateCopies():
            options["Collate"] = "True"
    landscape = layout.orientation() == QPageLayout.Orientation.Landscape
    duplex = printer.duplex()
    Duplex = QPrinter.DuplexMode
    if duplex == Duplex.DuplexNone:
        options["sides"] = "one-sided"
    elif duplex == Duplex.DuplexShortSide or (
        duplex == Duplex.DuplexAuto and landscape
    ):
        options["sides"] = "two-sided-short-edge"
    else:
        options["sides"] = "two-sided-long-edge"
    if landscape:
        options["landscape"] = ""
    gray = printer.colorMode() == QPrinter.ColorMode.GrayScale
    options["print-color-mode"] = "monochrome" if gray else "color"
    for name, value in dialog_options(printer):
        options[name] = value  # The dialog's own choice wins.
    return list(options.items())


def _title(text):
    title = "".join(c if c.isprintable() else " " for c in str(text or "")).strip()
    return title[:200] or "Page"


def destination(printer):
    """The printer's name as CUPS knows it: "name/instance" is Qt's way of
    naming a saved set of its options, which the dialog has applied."""
    return printer.printerName().split("/")[0]


def command(chosen, config, printer, title, path):
    """The command that prints the PDF at path: lp with the dialog's choices,
    or your own (print_command: {file}, {printer}, {copies} and {title} are
    filled in; without {file}, the file goes last). None if it can't run."""
    title = _title(title)
    if chosen == "command":
        try:
            words = shlex.split(str(config.get("print_command", "")))
        except ValueError:
            return None
        if not words:
            return None
        values = {
            "{file}": path,
            "{printer}": destination(printer),
            "{copies}": str(max(1, printer.copyCount())),
            "{title}": title,
        }
        filled = []
        for word in words:
            for name, value in values.items():
                word = word.replace(name, value)
            filled.append(word)
        if not any("{file}" in word for word in words):
            filled.append(path)
        return filled
    program = shutil.which(LP)
    if program is None:
        return None
    argv = [program, "-d", destination(printer), "-t", title]
    for name, value in job_options(printer):
        argv += ["-o", f"{name}={value}" if value else name]
    return [*argv, path]


class PrintJob(QObject):
    """Runs a print command on the page's PDF, then removes the PDF. done:
    (ok, the command's own words when it failed)."""

    done = pyqtSignal(bool, str)

    def __init__(self, argv, folder, parent=None):
        super().__init__(parent)
        self.argv, self.folder = argv, folder
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.limit = QTimer(self, singleShot=True, interval=COMMAND_SECONDS * 1000)
        self.limit.timeout.connect(self.process.kill)
        self.ended = False

    def start(self):
        self.limit.start()
        self.process.start(self.argv[0], self.argv[1:])

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._end(False, f"{os.path.basename(self.argv[0])} could not start")

    def _finished(self, code, status):
        said = bytes(self.process.readAll()).decode("utf-8", "replace").strip()
        ok = status == QProcess.ExitStatus.NormalExit and code == 0
        self._end(ok, said.splitlines()[0][:300] if said and not ok else "")

    def _end(self, ok, said):
        if self.ended:
            return
        self.ended = True
        self.limit.stop()
        remove_folder(self.folder)
        self.done.emit(ok, said)
        self.deleteLater()


def pdf_name(title):
    """A file name for a page's PDF: its title, with what a file name can't
    hold (on any system) as "_", as Chrome's Save as PDF names it."""
    name = "".join(
        "_" if c in '/\\:*?"<>|' or not c.isprintable() else c for c in str(title or "")
    )
    name = name.strip(" .")[:120].rstrip(" .")
    return f"{name or 'page'}.pdf"


def new_folder():
    """A private folder for the page's PDF while it prints."""
    return tempfile.mkdtemp(prefix="steed-print-")


def remove_folder(folder):
    shutil.rmtree(folder, ignore_errors=True)
