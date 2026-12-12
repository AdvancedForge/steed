"""Reader view: an article's text in a clean, quiet page over the tab (F9,
or the shortcut you gave Reader View).

A script in Steed's own script world (the page cannot see or change it) picks
the element with the most paragraph text and returns the article as plain
text blocks. Steed never takes the page's HTML: the reader page shows the text
with strict content rules and no network, so nothing from the site runs there.
"""

import base64
from pathlib import Path
from secrets import token_hex

from PyQt6 import sip
from PyQt6.QtCore import QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from browser.surfaces.html_surface import HtmlSurface

MAX_IMAGES = 30
IMAGE_LIMIT = 2_000_000  # bytes per image
IMAGES_TOTAL = 12_000_000  # bytes per article
IMAGE_TIMEOUT_MS = 15000
# Only these formats, recognised by their first bytes (never SVG).
IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
# "photo": colours from the New Tab photo, over a soft blur of it (default).
THEMES = ("photo", "light", "sepia", "dark")
FONT_SIZES = range(14, 31)
# A book face (the default) or Steed's own; your own serif: Style's CSS
# (--steed-serif-font).
FONTS = ("serif", "sans")
# The bar's line lengths, in characters: Narrow, Medium (the default), Wide.
# Any other from 45 to 100 in steed:config (reader_width).
WIDTHS = (60, 68, 80)
WIDTH_RANGE = range(45, 101)


def image_type(data: bytes) -> str | None:
    """The image format from its first bytes; None for anything else."""
    for signature, kind in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


class ReaderPanel(QWidget):
    """The reader page, laid over its tab until closed or the tab navigates."""

    closed = pyqtSignal()

    def __init__(self, window, tab, content, url, notes_url=None):
        super().__init__(tab)
        self.browser = window
        self.tab = tab
        # Highlights belong to the article's address (also when read offline).
        self.notes_url = (notes_url or url.toString()) if url is not None else ""
        from browser.reading.reader_notes import ReaderNotes

        manager = window.tab_manager
        self.notes = ReaderNotes(manager.profile_dir if manager else Path())
        self.url = url
        self.content = content
        self.context = token_hex(16)
        self.sequence = 0
        self.disposed = False
        self.surface = HtmlSurface("reader", self, label="reader")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.surface)
        self.surface.command.connect(self.command)
        self.surface.restarted.connect(self._page_restarted)
        self.images = {}  # block index -> data: URL
        self.image_bytes = 0
        self.network = None
        self.replies = []
        self.flush = QTimer(self, singleShot=True, interval=300)
        self.flush.timeout.connect(self.publish)
        self.setGeometry(tab.rect())
        self.show()
        self.raise_()
        self.publish()
        if self.browser.config.get("reader_images", True):
            self.fetch_images()

    def fetch_images(self):
        """Download the article's images without cookies, within size limits."""
        if self.network is None:
            # Its own empty cookie jar: these requests never carry sign-ins.
            self.network = QNetworkAccessManager(self)
        for index, block in enumerate(self.content["blocks"]):
            if block["type"] != "img" or index in self.images:
                continue
            request = QNetworkRequest(QUrl(block["src"]))
            request.setTransferTimeout(IMAGE_TIMEOUT_MS)
            for attribute in (
                QNetworkRequest.Attribute.CookieLoadControlAttribute,
                QNetworkRequest.Attribute.CookieSaveControlAttribute,
            ):
                request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
            reply = self.network.get(request)
            reply.downloadProgress.connect(
                lambda received, _total, reply=reply: (
                    received > IMAGE_LIMIT and reply.abort()
                )
            )
            reply.finished.connect(
                lambda reply=reply, index=index: self._image(reply, index)
            )
            self.replies.append(reply)

    def _image(self, reply, index):
        data = bytes(reply.read(IMAGE_LIMIT + 1) or b"")
        ok = reply.error() == reply.NetworkError.NoError
        if reply in self.replies:
            self.replies.remove(reply)
        reply.deleteLater()
        kind = image_type(data) if ok and len(data) <= IMAGE_LIMIT else None
        if self.disposed or kind is None or self.image_bytes + len(data) > IMAGES_TOTAL:
            return
        self.image_bytes += len(data)
        self.images[index] = f"data:{kind};base64," + base64.b64encode(data).decode()
        # Images arrive together: one update for each burst, not each image.
        self.flush.start()

    def options(self):
        config = self.browser.config
        theme = config.get("reader_theme", "photo")
        size = config.get("reader_font_size", 19)
        return (
            theme if theme in THEMES else "photo",
            size if type(size) is int and size in FONT_SIZES else 19,
        )

    def type_choices(self):
        """The typeface and the line length (in characters). (Not layout():
        that is QWidget's, and the panel has one.)"""
        config = self.browser.config
        font, width = config.get("reader_font", "serif"), config.get("reader_width", 68)
        return (
            font if font in FONTS else "serif",
            width if type(width) is int and width in WIDTH_RANGE else 68,
        )

    def _dark(self):
        manager = self.browser.profile_manager
        return manager.registry.page_style.dark(manager.current_profile_name)

    def photo_look(self):
        """The Photo theme: reading colours from the New Tab photo's colour,
        and a soft blur of the photo behind the text (cached per photo)."""
        from browser.look.chrome_style import mix

        manager = self.browser.profile_manager
        profile = manager.current_profile_name
        pages = manager.registry.start_pages
        dark = self._dark()
        tint = pages.theme_tint(profile) or ("#4a5568" if dark else "#c8ccd4")
        base, ink = ("#0e1014", "#e4e8ef") if dark else ("#ffffff", "#1b2130")
        background = mix(tint, base, 0.86 if dark else 0.9)
        palette = {
            "bg": background,
            "ink": ink,
            "muted": mix(ink, background, 0.42),
            "rule": mix(tint, background, 0.6),
            "accent": mix(tint, ink, 0.25),
        }
        found = pages.background_image(profile)
        key = (found[0] if found else None, dark)
        if getattr(self, "_backdrop", (None, None))[0] != key:
            self._backdrop = (key, self._blurred(found[1]) if found else "")
        return {"palette": palette, "backdrop": self._backdrop[1]}

    @staticmethod
    def _blurred(image):
        """A small, heavily blurred JPEG of the photo (a data URL)."""
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt

        smooth = Qt.TransformationMode.SmoothTransformation
        keep = Qt.AspectRatioMode.KeepAspectRatioByExpanding
        small = image.scaled(48, 27, keep, smooth).scaled(640, 360, keep, smooth)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        small.save(buffer, "JPEG", 70)
        return "data:image/jpeg;base64," + base64.b64encode(bytes(data)).decode()

    def publish(self):
        if self.disposed:
            return
        theme, size = self.options()
        font, width = self.type_choices()
        show = bool(self.browser.config.get("reader_images", True))
        self.surface.publish(
            {
                "context": self.context,
                "ack": self.sequence,
                "article": self.content,
                "images": {str(i): url for i, url in self.images.items()}
                if show
                else {},
                "show_images": show,
                "theme": theme,
                "size": size,
                "font": font,
                "width": width,
                "dark": theme == "dark" or (theme == "photo" and self._dark()),
                **(self.photo_look() if theme == "photo" else {}),
                "highlights": self.notes.highlights(self.notes_url),
                # Reader View's shortcut now (it may have been changed).
                "exit_key": getattr(self.browser, "shortcut_keys", {}).get(
                    "reader", ""
                ),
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
        action = command.get("action")
        config = self.browser.config
        if action == "close":
            self.close_reader()
            return
        if action == "images":
            show = command.get("show") is True
            config.set("reader_images", show)
            if show:
                self.fetch_images()
        elif action == "theme" and command.get("theme") in THEMES:
            config.set("reader_theme", command["theme"])
        elif action == "font" and command.get("font") in FONTS:
            config.set("reader_font", command["font"])
        elif (
            action == "width"
            and type(command.get("width")) is int
            and command["width"] in WIDTHS
        ):
            config.set("reader_width", command["width"])
        elif action == "highlight":
            try:
                block, start, end = (
                    int(command.get(k)) for k in ("block", "start", "end")
                )
                blocks = self.content.get("blocks", [])
                text = (
                    blocks[block]["text"][start:end] if 0 <= block < len(blocks) else ""
                )
                if not text.strip():
                    raise ValueError
                self.notes.add(self.notes_url, block, start, end, text)
            except (TypeError, ValueError, KeyError, IndexError):
                pass  # A selection that is not text of one block: nothing to mark.
        elif action == "note":
            self.notes.note(
                self.notes_url, str(command.get("id")), command.get("text", "")
            )
        elif action == "unhighlight":
            self.notes.remove(self.notes_url, str(command.get("id")))
        elif action == "size":
            size = self.options()[1] + (1 if command.get("step") == 1 else -1)
            if size in FONT_SIZES:
                config.set("reader_font_size", size)
        self.publish()

    def close_reader(self):
        if self.disposed:
            return
        self.disposed = True
        self.flush.stop()
        for reply in list(self.replies):
            if not sip.isdeleted(reply):
                reply.abort()
        self.replies.clear()
        self.surface.dispose()
        self.hide()
        self.deleteLater()
        self.closed.emit()
