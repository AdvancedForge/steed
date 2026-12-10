"""Media controls: play/pause and mute from the toolbar, a Mini Player, and the
desktop's media keys and sound menu (MPRIS).

Qt WebEngine turns the web's picture-in-picture off, so the Mini Player moves
the playing tab into a small window that stays on top and shows only its video,
with play/pause, back to the tab and close when you point at it; it can be
dragged and resized, and selecting the tab in the strip brings it back too.
"""

import os

from PyQt6 import sip
from PyQt6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    pyqtClassInfo,
    pyqtProperty,
    pyqtSlot,
)
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from browser import webengine

# Steed's own script world: the page can neither see nor change these.
STATE = """(() => {
  const media = [...document.querySelectorAll('video, audio')];
  const playing = media.some(m => !m.paused && !m.ended);
  const meta = navigator.mediaSession && navigator.mediaSession.metadata;
  return JSON.stringify({
    has_media: media.length > 0, playing,
    title: meta ? meta.title : '', artist: meta ? meta.artist : '',
  });
})()"""
# Pause everything playing, or resume the media paused most recently.
TOGGLE = """(() => {
  const media = [...document.querySelectorAll('video, audio')];
  const playing = media.filter(m => !m.paused && !m.ended);
  if (playing.length) { playing.forEach(m => m.pause()); return 'paused'; }
  const paused = media.filter(m => m.paused && m.currentTime > 0)
    .concat(media.filter(m => m.paused));
  if (paused.length) { paused[0].play(); return 'playing'; }
  return 'none';
})()"""
# The Mini Player shows only the video: it fills the window, and the rest of the
# page (a site's header, its own controls) is hidden. Its ancestors lose what
# would hold a fixed video inside them (a transform, a filter, containment).
MINI_ON = """(() => {
  const videos = [...document.querySelectorAll('video')];
  const video = videos.find(v => !v.paused) ||
    videos.sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  if (!video) return false;
  video.setAttribute('data-steed-mini', '');
  for (let node = video.parentElement; node; node = node.parentElement) {
    node.setAttribute('data-steed-mini-path', '');
  }
  let style = document.getElementById('steed-mini-style');
  if (!style) {
    style = document.createElement('style'); style.id = 'steed-mini-style';
    style.textContent = '[data-steed-mini]{position:fixed!important;inset:0!important;' +
      'width:100vw!important;height:100vh!important;max-width:none!important;' +
      'max-height:none!important;z-index:2147483647!important;background:#000!important;' +
      'object-fit:contain!important;transform:none!important;' +
      'visibility:visible!important;opacity:1!important}' +
      ':root :not([data-steed-mini]){visibility:hidden!important}' +
      '[data-steed-mini-path]{transform:none!important;filter:none!important;' +
      'backdrop-filter:none!important;perspective:none!important;' +
      'contain:none!important;will-change:auto!important}' +
      'html,body{overflow:hidden!important;background:#000!important}';
    (document.head || document.documentElement).appendChild(style);
  }
  return true;
})()"""
MINI_OFF = """(() => {
  for (const name of ['data-steed-mini', 'data-steed-mini-path']) {
    document.querySelectorAll('[' + name + ']').forEach(n => n.removeAttribute(name));
  }
  const style = document.getElementById('steed-mini-style'); if (style) style.remove();
  return true;
})()"""
# Play or pause the Mini Player's video ('playing' or 'paused' after).
MINI_TOGGLE = """(() => {
  const video = document.querySelector('[data-steed-mini]');
  if (!video) return '';
  if (video.paused) { video.play(); return 'playing'; }
  video.pause(); return 'paused';
})()"""
MINI_STATE = """(() => {
  const video = document.querySelector('[data-steed-mini]');
  return video ? (video.paused ? 'paused' : 'playing') : '';
})()"""


def media_name(media_title, page_title):
    """What plays, as the media button and the desktop name it: the page's
    media title when the page's own title agrees (a video's title is in its
    page's), else the page's title. During a YouTube ad the media title is
    the ad's ("RogersWGY26 Poc…", everyday review, r11), which no page title
    has; the second ad's was "The Dreamer / 30 / …"."""
    media = " ".join(str(media_title or "").split())
    page = " ".join(str(page_title or "").split())
    if media and (not page or media.casefold() in page.casefold()):
        return media
    return page or media


def run(tab, source, callback=None):
    if tab is not None and not sip.isdeleted(tab):
        webengine.run_script(
            tab.page(),
            source,
            callback or (lambda _: None),
            world=webengine.STEED_WORLD,
        )


# Where the video is (the one the Mini Player shows: playing, else the
# largest) and how big the page is, in its own pixels: the player opens at
# the video's shape with its picture already in it.
VIDEO_BOX = """(() => {
  const videos = [...document.querySelectorAll('video')];
  const video = videos.find(v => !v.paused) ||
    videos.sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  if (!video) return null;
  const box = video.getBoundingClientRect();
  return [box.left, box.top, box.width, box.height, innerWidth, innerHeight,
          video.videoWidth, video.videoHeight];
})()"""
# The Mini Player's width when it opens, and its smallest size.
WIDTH = 400
SMALLEST = (200, 112)


def signature(image):
    """A tiny average of a picture (8 × 8 grey levels), to tell pictures apart."""
    small = image.scaled(8, 8).convertToFormat(QImage.Format.Format_Grayscale8)
    return [small.pixelColor(x, y).value() for y in range(8) for x in range(8)]


def alike(one, other):
    return sum(abs(a - b) for a, b in zip(one, other, strict=True)) / 64 < 40


class Grip(QWidget):
    """Over the whole player: drag it to move the player, or its edges and
    corners to resize it (the player has no frame of its own, as in other
    browsers)."""

    EDGE = 8

    def __init__(self, player):
        super().__init__(player)
        self.player = player
        self.setMouseTracking(True)
        self.start = None

    def edges(self, pos):
        found = Qt.Edge(0)
        if pos.x() < self.EDGE:
            found |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - self.EDGE:
            found |= Qt.Edge.RightEdge
        if pos.y() < self.EDGE:
            found |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - self.EDGE:
            found |= Qt.Edge.BottomEdge
        return found

    def cursor_for(self, edges):
        left, right = Qt.Edge.LeftEdge, Qt.Edge.RightEdge
        top, bottom = Qt.Edge.TopEdge, Qt.Edge.BottomEdge
        if edges in (left | top, right | bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in (right | top, left | bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if edges & (left | right):
            return Qt.CursorShape.SizeHorCursor
        if edges & (top | bottom):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.OpenHandCursor

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        edges = self.edges(event.position().toPoint())
        handle = self.player.windowHandle()
        # The desktop moves or resizes it (Wayland allows nothing else);
        # where it can't, Steed does.
        if handle is not None and (
            handle.startSystemResize(edges) if edges else handle.startSystemMove()
        ):
            return
        self.start = (
            event.globalPosition().toPoint(),
            self.player.geometry(),
            edges,
        )

    def mouseMoveEvent(self, event):
        if self.start is None:
            self.setCursor(self.cursor_for(self.edges(event.position().toPoint())))
            return
        origin, geometry, edges = self.start
        delta = event.globalPosition().toPoint() - origin
        if not edges:
            self.player.move(geometry.topLeft() + delta)
            return
        left, top = geometry.left(), geometry.top()
        right, bottom = geometry.right(), geometry.bottom()
        width, height = SMALLEST
        if edges & Qt.Edge.LeftEdge:
            left = min(left + delta.x(), right - width)
        if edges & Qt.Edge.RightEdge:
            right = max(right + delta.x(), left + width)
        if edges & Qt.Edge.TopEdge:
            top = min(top + delta.y(), bottom - height)
        if edges & Qt.Edge.BottomEdge:
            bottom = max(bottom + delta.y(), top + height)
        self.player.setGeometry(QRect(QPoint(left, top), QPoint(right, bottom)))

    def mouseReleaseEvent(self, event):
        self.start = None
        super().mouseReleaseEvent(event)


class Placeholder(QWidget):
    """Where the tab was, while it plays in the Mini Player and is still the
    tab you are on: the page as it was, dimmed, saying so."""

    def __init__(self, container, picture, back):
        super().__init__(container)
        self.picture = picture
        self.note = QLabel("Playing in the mini player", self)
        self.button = QPushButton("Back to tab", self)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(back)
        self.setStyleSheet(
            "QLabel { color: white; font-size: 15px; font-weight: 600;"
            " background: transparent; }"
            " QPushButton { color: white; background: rgba(255, 255, 255, 40);"
            " border: 1px solid rgba(255, 255, 255, 110); border-radius: 15px;"
            " padding: 6px 16px; }"
            " QPushButton:hover { background: rgba(255, 255, 255, 70); }"
        )
        container.installEventFilter(self)
        self.setGeometry(container.rect())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and watched is self.parentWidget():
            self.setGeometry(watched.rect())
        return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.note.adjustSize()
        self.button.adjustSize()
        middle = self.height() // 2
        self.note.move((self.width() - self.note.width()) // 2, middle - 40)
        self.button.move((self.width() - self.button.width()) // 2, middle)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101216"))
        if not self.picture.isNull():
            painter.setOpacity(0.35)
            painter.drawPixmap(
                self.rect(),
                self.picture,
                QRect(0, 0, self.picture.width(), self.picture.height()),
            )
        painter.end()


class MiniPlayer(QWidget):
    """A small window that stays on top holding one tab's view, showing only
    its video, as other browsers' picture-in-picture: it opens at once with
    the video's picture, the tab you are on stays the one you are on, it
    can be dragged and resized, and pointing at it shows play/pause, back to
    the tab and close (the video keeps playing; pause it with its button)."""

    def __init__(self, window, tab):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint,
        )
        self.browser = window
        self.tab = tab
        self.setWindowTitle(f"Mini player · {tab.title() or 'Steed'}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet("MiniPlayer { background: #000; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tab.mini_player = self
        self.placeholder = None
        # The video's picture, over the page until the page shows the video.
        self.poster = QLabel(self)
        self.poster.setScaledContents(True)
        self.poster.hide()
        self.grip = Grip(self)
        self._build_controls()
        self.resize(480, 270)
        self._tries = 0
        self._poster_signature = None
        self.floated = False

    def start(self):
        """Ask the page where its video is, then float the tab (without its
        picture if the page doesn't answer soon)."""
        run(self.tab, VIDEO_BOX, self._float)
        QTimer.singleShot(3000, lambda: sip.isdeleted(self) or self._float(None))

    def _float(self, box):
        tab, window = self.tab, self.browser
        if sip.isdeleted(self) or self.floated:
            return
        self.floated = True
        if (
            tab is None
            or sip.isdeleted(tab)
            or window._closing
            or tab not in window.tabs
        ):
            self.close()
            return
        valid = (
            isinstance(box, list)
            and len(box) == 8
            and all(isinstance(v, (int, float)) for v in box)
            and box[2] > 0
            and box[3] > 0
            and box[4] > 0
        )
        poster = QPixmap()
        size = QSize(480, 270)
        if valid:
            x, y, w, h, inner_width, _, video_width, video_height = box
            scale = tab.width() / inner_width
            area = QRect(
                round(x * scale), round(y * scale), round(w * scale), round(h * scale)
            ).intersected(tab.rect())
            if area.width() > 8 and area.height() > 8 and tab.isVisible():
                poster = tab.grab(area)
            ratio = (
                video_width / video_height if video_width and video_height else w / h
            )
            ratio = max(0.5, min(ratio, 3.0))
            size = QSize(WIDTH, max(SMALLEST[1], round(WIDTH / ratio)))
        # The tab you are on stays so: its place shows it is playing here.
        current = window.tabs[window.current_tab_index] is tab
        if current:
            self.placeholder = Placeholder(
                window.tab_container,
                tab.grab() if tab.isVisible() else QPixmap(),
                self.back_to_tab,
            )
        window.tab_layout.removeWidget(tab)
        tab.setParent(self)
        self.layout().addWidget(tab)
        tab.show()
        if current:
            self.placeholder.show()
            self.placeholder.raise_()
        self.resize(size)
        screen = window.screen().availableGeometry()
        self.move(
            screen.right() - size.width() - 24, screen.bottom() - size.height() - 24
        )
        if not poster.isNull():
            self.poster.setPixmap(poster)
            self._poster_signature = signature(poster.toImage())
            self.poster.show()
        self._stack()
        self.show()
        run(tab, MINI_ON, lambda _: self._watch())

    def _stack(self):
        self.poster.setGeometry(self.rect())
        self.grip.setGeometry(self.rect())
        self.poster.raise_()
        self.grip.raise_()
        self._place_controls()

    def _watch(self):
        """The poster goes once the page shows the video (not a stale part of
        the whole page, or black while the engine catches up)."""
        if sip.isdeleted(self) or self.tab is None or self.poster.isHidden():
            return
        self._tries += 1
        shown = signature(self.tab.grab().toImage())
        if self._tries >= 30 or (
            self._poster_signature is not None and alike(shown, self._poster_signature)
        ):
            self.poster.hide()
            return
        QTimer.singleShot(120, self._watch)

    def _build_controls(self):
        self.controls = QWidget(self)
        self.controls.setObjectName("MiniControls")
        self.controls.setStyleSheet(
            "#MiniControls { background: rgba(0, 0, 0, 150); border-radius: 18px; }"
            " QToolButton { color: white; background: transparent; border: none;"
            " padding: 6px 10px; font-size: 13px; }"
            " QToolButton:hover { background: rgba(255, 255, 255, 40);"
            " border-radius: 14px; }"
        )
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(2)

        def button(text, tip, slot):
            made = QToolButton(self.controls)
            made.setText(text)
            made.setToolTip(tip)
            made.setAccessibleName(tip)
            made.setCursor(Qt.CursorShape.PointingHandCursor)
            made.clicked.connect(slot)
            row.addWidget(made)
            return made

        self.toggle_button = button("⏸ Pause", "Pause", self.toggle)
        self.back_button = button("↩ Back to tab", "Back to tab", self.back_to_tab)
        self.close_button = button(
            "✕", "Close the mini player (the video keeps playing in its tab)", self.stop
        )
        self.controls.hide()

    def _place_controls(self):
        self.controls.adjustSize()
        size = self.controls.size()
        self.controls.move(
            (self.width() - size.width()) // 2, self.height() - size.height() - 10
        )
        self.controls.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._stack()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._place_controls()
        self.controls.show()
        run(self.tab, MINI_STATE, self._show_state)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.controls.hide()

    def _show_state(self, state):
        """The play/pause button says what it will do."""
        if sip.isdeleted(self) or self.tab is None or not state:
            return
        playing = state == "playing"
        self.toggle_button.setText("⏸ Pause" if playing else "▶ Play")
        self.toggle_button.setToolTip("Pause" if playing else "Play")

    def toggle(self):
        def answered(state):
            self._show_state(state)
            controller().refresh()

        run(self.tab, MINI_TOGGLE, answered)

    def back_to_tab(self):
        """Back in its window, selected; it keeps playing."""
        tab, window = self.tab, self.browser
        if tab is not None and not window._closing and tab in window.tabs:
            if window.tabs[window.current_tab_index] is tab:
                self.close()
            else:
                window._switch_tab(window.tabs.index(tab))  # Closes this player.
            window.raise_()
            window.activateWindow()
        else:
            self.close()

    def stop(self):
        """Closed from its own button: the video goes back to its tab and
        keeps playing, as in other browsers (pause it with Pause)."""
        self.close()

    def release(self):
        """Give the tab back to its window."""
        tab, self.tab = self.tab, None
        placeholder, self.placeholder = self.placeholder, None
        if placeholder is not None and not sip.isdeleted(placeholder):
            placeholder.hide()
            placeholder.deleteLater()
        if tab is None or sip.isdeleted(tab):
            return None
        tab.mini_player = None
        run(tab, MINI_OFF)
        if not self.browser._closing and tab in self.browser.tabs:
            if tab.parent() is self:
                self.layout().removeWidget(tab)
                tab.setParent(self.browser.tab_container)
                self.browser.tab_layout.addWidget(tab)
            current = self.browser.tabs[self.browser.current_tab_index]
            tab.setVisible(tab is current)
        return tab

    def leave_place(self):
        """You went to another tab: the placeholder for this one goes."""
        placeholder, self.placeholder = self.placeholder, None
        if placeholder is not None and not sip.isdeleted(placeholder):
            placeholder.hide()
            placeholder.deleteLater()

    def closeEvent(self, event):
        self.release()
        super().closeEvent(event)


def mpris_available():
    try:
        from PyQt6.QtDBus import QDBusConnection

        return QDBusConnection.sessionBus().isConnected()
    except ImportError:
        return False


def make_mpris(controller):
    """Register Steed as a desktop media player; returns the object or None.

    controller provides status() -> (playback, title, artist), toggle(),
    play(), pause() and show().
    """
    from PyQt6.QtDBus import (
        QDBusAbstractAdaptor,
        QDBusConnection,
        QDBusMessage,
        QDBusObjectPath,
    )

    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return None

    @pyqtClassInfo("D-Bus Interface", "org.mpris.MediaPlayer2")
    class Root(QDBusAbstractAdaptor):
        @pyqtProperty(str)
        def Identity(self):
            return "Steed"

        @pyqtProperty(str)
        def DesktopEntry(self):
            return "steed"

        @pyqtProperty(bool)
        def CanQuit(self):
            return False

        @pyqtProperty(bool)
        def CanRaise(self):
            return True

        @pyqtProperty(bool)
        def HasTrackList(self):
            return False

        @pyqtProperty("QStringList")
        def SupportedUriSchemes(self):
            return []

        @pyqtProperty("QStringList")
        def SupportedMimeTypes(self):
            return []

        @pyqtSlot()
        def Raise(self):
            controller.show()

        @pyqtSlot()
        def Quit(self):
            pass

    @pyqtClassInfo("D-Bus Interface", "org.mpris.MediaPlayer2.Player")
    class Player(QDBusAbstractAdaptor):
        @pyqtProperty(str)
        def PlaybackStatus(self):
            return controller.status()[0]

        @pyqtProperty("QVariantMap")
        def Metadata(self):
            return owner.metadata()

        @pyqtProperty(bool)
        def CanPlay(self):
            return True

        @pyqtProperty(bool)
        def CanPause(self):
            return True

        @pyqtProperty(bool)
        def CanControl(self):
            return True

        @pyqtProperty(bool)
        def CanGoNext(self):
            return False

        @pyqtProperty(bool)
        def CanGoPrevious(self):
            return False

        @pyqtProperty(bool)
        def CanSeek(self):
            return False

        @pyqtSlot()
        def PlayPause(self):
            controller.toggle()

        @pyqtSlot()
        def Play(self):
            controller.play()

        @pyqtSlot()
        def Pause(self):
            controller.pause()

        @pyqtSlot()
        def Stop(self):
            controller.pause()

        @pyqtSlot()
        def Next(self):
            pass

        @pyqtSlot()
        def Previous(self):
            pass

    class Mpris(QObject):
        PATH = "/org/mpris/MediaPlayer2"

        def __init__(self):
            super().__init__()
            self.root = Root(self)
            self.player = Player(self)
            # One name per process (the MPRIS way for several instances).
            self.service = f"org.mpris.MediaPlayer2.steed.instance{os.getpid()}"
            self.registered = bus.registerObject(
                self.PATH, self
            ) and bus.registerService(self.service)

        def metadata(self):
            _, title, artist = controller.status()
            data = {
                "mpris:trackid": QDBusObjectPath("/org/steed/track/current"),
                "xesam:title": title or "Steed",
            }
            if artist:
                data["xesam:artist"] = [artist]
            return data

        def changed(self):
            """Tell the desktop that the status or title changed."""
            if not self.registered:
                return
            message = QDBusMessage.createSignal(
                self.PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged"
            )
            message.setArguments(
                [
                    "org.mpris.MediaPlayer2.Player",
                    {
                        "PlaybackStatus": controller.status()[0],
                        "Metadata": self.metadata(),
                    },
                    [],
                ]
            )
            bus.send(message)

        def close(self):
            if self.registered:
                bus.unregisterService(self.service)
                bus.unregisterObject(self.PATH)
                self.registered = False

    owner = Mpris()
    return owner


class MediaController(QObject):
    """The one tab whose media the toolbar, keys and sound menu control."""

    def __init__(self):
        super().__init__()
        self.window = None
        self.tab = None
        self.playing = False
        # When its media was paused (time.monotonic()), None while playing.
        self.paused_since = None
        self.title = ""
        self.artist = ""
        self.mpris = None

    def start_desktop(self):
        if self.mpris is None:
            try:
                self.mpris = make_mpris(self)
            except Exception:  # A desktop without a session bus.
                self.mpris = None

    def alive(self):
        return (
            self.tab is not None
            and not sip.isdeleted(self.tab)
            and self.window is not None
            and not sip.isdeleted(self.window)
            and not self.window._closing
            and self.tab in self.window.tabs
        )

    def update(self, window, tab, state):
        """state: the page's STATE answer (or None when it has no media)."""
        if not state or not state.get("has_media"):
            if tab is self.tab:
                self.forget()
            return
        previous, before = self.window, self.tab
        self.window, self.tab = window, tab
        if (
            previous is not None
            and previous is not window
            and not sip.isdeleted(previous)
        ):
            previous._media_changed()
        playing = bool(state.get("playing"))
        if playing:
            self.paused_since = None
        elif self.playing or self.paused_since is None or before is not tab:
            from time import monotonic

            self.paused_since = monotonic()
        self.playing = playing
        title = media_name(state.get("title"), tab.title())
        # Its artist goes with the media title only (not with an ad's).
        own = bool(title) and title == media_name(state.get("title"), "")
        self.title = title[:200]
        self.artist = str(state.get("artist") or "")[:200] if own else ""
        self.changed()

    def forget(self, window=None):
        if window is not None and window is not self.window:
            return
        old = self.window
        self.window = self.tab = None
        self.playing = False
        self.paused_since = None
        self.title = self.artist = ""
        if old is not None and not sip.isdeleted(old):
            old._media_changed()
        if self.mpris is not None:
            self.mpris.changed()

    def changed(self):
        if self.window is not None and not sip.isdeleted(self.window):
            self.window._media_changed()
        if self.mpris is not None:
            self.mpris.changed()

    def status(self):
        if not self.alive():
            return "Stopped", "", ""
        return ("Playing" if self.playing else "Paused"), self.title, self.artist

    def refresh_tab(self, window, tab):
        """Ask a tab what it is playing; it becomes the controlled tab."""
        import json

        def answered(raw):
            try:
                state = json.loads(raw) if isinstance(raw, str) else None
            except ValueError:
                state = None
            self.update(window, tab, state)

        run(tab, STATE, answered)

    def refresh(self):
        import json

        if not self.alive():
            return
        window, tab = self.window, self.tab

        def answered(raw):
            try:
                state = json.loads(raw) if isinstance(raw, str) else None
            except ValueError:
                state = None
            self.update(window, tab, state)

        run(tab, STATE, answered)

    def toggle(self):
        if self.alive():
            run(self.tab, TOGGLE, lambda _: self.refresh())

    def play(self):
        if self.alive() and not self.playing:
            self.toggle()

    def pause(self):
        if self.alive() and self.playing:
            self.toggle()

    def show(self):
        if self.alive():
            window = self.window
            window._switch_tab(window.tabs.index(self.tab))
            window.raise_()
            window.activateWindow()


_CONTROLLER = None


def controller():
    global _CONTROLLER
    if _CONTROLLER is None:
        _CONTROLLER = MediaController()
    return _CONTROLLER
