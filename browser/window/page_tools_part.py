"""The window's part for tools on the page: printing and PDF, DevTools, tab
previews, the command palette and tab map, dictation and web speech, reader
view, the reading list, translate, screenshots and media, and small commands
(link hints, read aloud, view source, quit, full screen)."""

from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt, QUrl
from PyQt6.QtWidgets import QApplication

from browser import webengine
from browser.i18n import fill, tr
from browser.page_tools import media_controls
from browser.page_tools.devtools import DevToolsUnavailable
from browser.surfaces.prompts import MessageBox as QMessageBox

# Media paused this long (seconds) shows its play icon alone in the toolbar.
MEDIA_PAUSED_QUIET = 120


class PageToolsPart:
    """Tools on the page (a part of BrowserWindow)."""

    def link_hints(self, new_tab=False):
        """Letters on the links you can see; typing one follows it."""
        from browser.navigation.link_hints import script

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        tab.setFocus()

        def shown(count):
            if not count:
                self.status_bar.showMessage("No links to follow here.", 3000)

        webengine.run_script(
            tab.page(), script(new_tab), shown, world=webengine.STEED_WORLD
        )

    def open_in_background(self, tab, url):
        """A new tab beside tab, leaving tab in front."""
        if self._closing:
            return
        index = self.tabs.index(tab) + 1 if tab in self.tabs else None
        current = self.tabs[self.current_tab_index] if self.tabs else None
        self._new_tab(url=url, index=index)
        if current in self.tabs:
            self._switch_tab(self.tabs.index(current))

    def read_aloud(self):
        """Read the selection or the article aloud; again stops it."""
        reader = self.read_aloud_reader()
        if reader.active:
            reader.stop()
        elif self.tabs:
            reader.start(self.tabs[self.current_tab_index])

    def read_aloud_reader(self):
        from browser.reading.read_aloud import ReadAloud

        if getattr(self, "_read_aloud", None) is None:
            self._read_aloud = ReadAloud(self)
        return self._read_aloud

    def open_read_aloud_settings(self):
        """View → Media → Read Aloud Voice…: the desktop's voices or your own service."""
        from browser.reading.read_aloud_dialog import ReadAloudVoiceDialog

        reader = getattr(self, "_read_aloud", None)
        dialog = ReadAloudVoiceDialog(self, getattr(reader, "engine_name", None))
        host = self._present_dialog(dialog, modal=False)
        if host is not None:
            host.finished.connect(lambda _: dialog.deleteLater())
        return host

    def search_what_you_read(self):
        from browser.history.read_search_dialog import ReadSearchDialog

        self._present_dialog(ReadSearchDialog(self), modal=False)

    def manage_routines(self):
        """Routines are automations now."""
        self.manage_automations()

    def show_shortcut_keys(self):
        """Tooltips and labels that name a shortcut show the one its command
        has now (Keyboard Shortcuts can change any of them)."""
        from browser.menus.shortcuts import keys_text

        self.shortcut_keys = {
            name: keys_text(action)
            for name, action in getattr(self, "_keyed_actions", {}).items()
        }
        if getattr(self, "bookmarks_bar", None) is None:
            return  # Still being built: shown once the bars are.
        self.address_bar.show_keys(self.shortcut_keys)
        self.tab_bar.show_keys(self.shortcut_keys)
        self.bookmarks_bar.show_keys(self.shortcut_keys)
        for tab in getattr(self, "tabs", []):
            if getattr(tab, "reader_panel", None) is not None:
                tab.reader_panel.publish()
        if getattr(self, "agent_sidebar", None) is not None:
            self.agent_sidebar._publish()  # Its close button's tip.

    def edit_shortcuts(self):
        from browser.menus.shortcuts_dialog import ShortcutsDialog

        self._present_dialog(ShortcutsDialog(self), modal=False)

    def manage_site_apps(self):
        from browser.desktop.site_apps_dialog import SiteAppsDialog

        self._present_dialog(SiteAppsDialog(self), modal=False)

    def new_window(self):
        """A new window of this profile, starting with a New Tab."""
        return self._open_window(self.profile_manager.current_profile_name, states=[])

    def quit_steed(self):
        """Close every window; all of them come back at the next start."""
        from browser.window.browser_window import BrowserWindow

        windows = [
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, BrowserWindow) and not w._closing
        ]
        for window in windows:
            window._keep_session = True
        for window in windows:
            window.close()

    def toggle_full_screen(self, *_):
        if self._was_fullscreen:  # A video in full screen: F11 leaves it.
            self._leave_fullscreen()
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self.full_screen_action.setChecked(self.isFullScreen())

    def view_source(self):
        tab = self.tabs[self.current_tab_index] if self.tabs else None
        if tab is None or tab.url().scheme() not in ("http", "https", "file"):
            return
        source = self._new_tab(return_tab=True, index=self.tabs.index(tab) + 1)
        if source is not None:
            source.setUrl(QUrl("view-source:" + tab.url().toString()))

    def print_page(self, tab):
        """The system print dialog for a tab (Ctrl+P, or the page's own
        Print button)."""
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter

        if self._closing or tab not in self.tabs:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(tab.title() or tab.url().host())
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(f"Print {tab.title() or 'page'}")
        self._offer_pdf_file(dialog, tab)
        if dialog.exec() != QPrintDialog.DialogCode.Accepted or tab not in self.tabs:
            return
        if (
            printer.outputFormat() == QPrinter.OutputFormat.PdfFormat
            and printer.outputFileName()
        ):
            # Print to File (PDF): the engine's own PDF, as Chrome's Save as
            # PDF writes it (text stays text, pictures go in as they came).
            # Through the printer every page became a 1200 dpi picture: an
            # 83 MB PDF of a long recipe, and about half a gigabyte of memory
            # a page while it was made (everyday walk, round 18).
            self._print_to_pdf_file(tab, printer)
            return
        from browser.page_tools import printing

        chosen = printing.way(self.config, printer)
        if chosen != "pictures":
            # A printer: the engine's own PDF, handed to the print system
            # with the dialog's choices, as Chrome and Firefox print. Drawn
            # by the engine, each page was a 1200 dpi picture: about half a
            # gigabyte of memory a page (everyday walk, round 18).
            self._print_through_system(tab, printer, chosen)
            return
        # Drawn as pictures (chosen, or no print command): at 300 dpi, sharp
        # on paper, not the printer's 1200 (0.5 GB an A4 page).
        printer.setResolution(printing.PICTURE_DPI)
        # The printer must outlive the job, which finishes later.
        tab._printer = printer

        def finished(ok):
            tab.printFinished.disconnect(finished)
            tab._printer = None
            if not ok:
                self.status_bar.showMessage(tr("The page could not be printed."), 5000)

        tab.printFinished.connect(finished)
        tab.print(printer)

    def _print_through_system(self, tab, printer, chosen):
        """The page's PDF, with the paper, margins, orientation and pages
        chosen in the print dialog, to the printer through its command (lp,
        or your own); the PDF goes once the command has ended."""
        from browser.page_tools import printing

        title = tab.title() or tab.url().toString()
        name = printing.destination(printer)

        printing_text = fill(tr("Printing “{title}”…"), title=title[:60])

        def said(ok, words=""):
            if self._closing or sip.isdeleted(self):
                return
            if ok:
                text = fill(
                    tr("Sent “{title}” to {printer}."), title=title[:60], printer=name
                )
            elif words:
                text = fill(tr("The page could not be printed: {reason}"), reason=words)
            else:
                text = tr("The page could not be printed.")
            # Said once, in a note: not in the status line too, whose own
            # note at the window's foot said it a second time (round 19);
            # "Printing …" there is done with now.
            from browser.desktop.notifications import show_toast

            if self.status_bar.currentMessage() == printing_text:
                self.status_bar.clearMessage()
            show_toast(self, text)

        # Everything the dialog chose is read now, while it is the dialog's.
        folder = printing.new_folder()
        path = str(Path(folder) / "page.pdf")
        argv = printing.command(chosen, self.config, printer, title, path)
        if argv is None:
            printing.remove_folder(folder)
            said(False, tr("the print command could not be read"))
            return

        def made(data):
            pdf = bytes(data) if data is not None else b""
            if not pdf:
                printing.remove_folder(folder)
                said(False)
                return
            Path(path).write_bytes(pdf)
            # The job outlives this window: closing it mid-job must not stop
            # the command that is handing the pages to the printer.
            job = printing.PrintJob(argv, folder, QApplication.instance())
            job.done.connect(said)
            job.start()

        self.status_bar.showMessage(printing_text, 4000)
        tab.page().printToPdf(made, printer.pageLayout(), printer.pageRanges())

    def _offer_pdf_file(self, dialog, tab):
        """Print to File's file, as Chrome's Save as PDF names it: the page's
        title in Downloads, never over a file there. Qt's own was the home
        folder with no file name (sandbox walk, round 19), or, on X11,
        print.pdf in whatever folder Steed was started from."""
        from PyQt6.QtWidgets import QLineEdit

        from browser.downloads import download_manager
        from browser.page_tools import printing

        field = dialog.findChild(QLineEdit, "filename")  # Qt's Output file.
        if field is None:
            return
        name = printing.pdf_name(tab.title() or tab.url().host())
        try:
            folder = download_manager.download_folder()
        except OSError:
            return
        field.setText(download_manager.free_path(folder, name))

    def _print_to_pdf_file(self, tab, printer):
        """The page as a PDF file, with the paper, margins, orientation and
        pages chosen in the print dialog; a note says where it went (the
        status bar is hidden unless asked for)."""
        from browser.desktop.notifications import show_toast

        path = printer.outputFileName()

        def finished(_path, ok):
            if self._closing or sip.isdeleted(self):
                return
            # Said once, in a note that says where (and shows it): not in the
            # status line too, whose own note at the window's foot said
            # "Saved …" a second time (round 19's walk).
            if not ok:
                text = fill(tr("“{name}” could not be saved."), name=Path(path).name)
                show_toast(self, text, tr("Check that its folder exists and is yours."))
                return

            def reveal():
                from browser.downloads.download_dialog import reveal_file

                reveal_file(path)

            show_toast(
                self,
                fill(tr("Saved “{name}”"), name=Path(path).name),
                fill(
                    tr("In {folder}. Click to show it in its folder."),
                    folder=str(Path(path).parent),
                ),
                on_click=reveal,
            )

        page = tab.page()
        page.pdfPrintingFinished.connect(
            finished, Qt.ConnectionType.SingleShotConnection
        )
        page.printToPdf(path, printer.pageLayout(), printer.pageRanges())

    def _dictation_key(self, event):
        """Ctrl+Shift+Space: tap to start/finish, or hold while talking; Esc
        cancels. True when the key was dictation's."""
        key = event.key()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        controller = self._dictation
        if key == Qt.Key.Key_Space:
            if event.type() == QEvent.Type.KeyRelease:
                if controller is None or controller.pressed_at is None:
                    return False
                controller.key_released(event.isAutoRepeat())
                return True
            wanted = (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
            )
            if modifiers != wanted:
                return False
            # Accepting the override turns the shortcut into a key press here.
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self.dictation.key_pressed(event.isAutoRepeat())
            return True
        if (
            key == Qt.Key.Key_Escape
            and event.type() == QEvent.Type.KeyPress
            and controller is not None
            and controller.busy
        ):
            controller.cancel()
            return True
        speech = self._web_speech
        if (
            key == Qt.Key.Key_Escape
            and event.type() == QEvent.Type.KeyPress
            and speech is not None
            and speech.active
        ):
            speech.abort()
            return True
        return False

    @property
    def web_speech(self):
        """Websites' speech recognition in this window's tabs."""
        if self._web_speech is None:
            from browser.dictation.web_speech_ui import WebSpeech

            self._web_speech = WebSpeech(self)
        return self._web_speech

    @property
    def dictation(self):
        if self._dictation is None:
            from browser.dictation.dictation_ui import WindowDictation

            self._dictation = WindowDictation(self)
        return self._dictation

    def open_dictation_settings(self, note=""):
        from browser.dictation.dictation_dialog import DictationDialog

        dialog = self._dictation_dialog
        host = None
        if dialog is not None and not sip.isdeleted(dialog):
            host = getattr(dialog, "_html_host", None)
        if host is not None and not sip.isdeleted(host) and not host.closed:
            dialog.note.setText(note)
            dialog.note.setVisible(bool(note))
            host.raise_()
            host.activateWindow()
            return host
        dialog = DictationDialog(self.config, self, note)
        self._dictation_dialog = dialog
        host = self._present_dialog(dialog, modal=False)
        host.finished.connect(lambda _: dialog.deleteLater())
        return host

    def _check_readable(self, tab):
        """Whether the page reads as an article (Reader View's button shows
        in the address bar), as Firefox decides it."""
        from browser.reading.reader_article import READERABLE

        if (
            self._closing
            or sip.isdeleted(tab)
            or tab not in self.tabs
            or tab.workspace_name
            or tab.url().scheme() not in ("http", "https")
        ):
            return
        url = tab.url()

        def found(result):
            if self._closing or sip.isdeleted(tab) or tab not in self.tabs:
                return
            if tab.url() != url:
                return
            tab.readable, tab.readable_url = result is True, url
            if tab is self._current_browser_tab():
                self._update_reader_button()

        webengine.run_script(tab.page(), READERABLE, found, world=webengine.STEED_WORLD)

    def _update_reader_button(self):
        """Reader View's button for the current tab: shown on a readable page,
        lit while the page is open in Reader View."""
        tab = self._current_browser_tab()
        if self._closing or tab is None:
            return
        steed = tab.workspace_name or getattr(tab, "agent_panel", False)
        self.address_bar.set_reader(
            not steed and getattr(tab, "readable", False),
            not steed and tab.reader_panel is not None,
        )

    def _toggle_reader(self):
        """Show the current page's article in reader view, or leave it (F9)."""
        from browser.reading.reader_article import article
        from browser.reading.reader_engines import extract_script
        from browser.reading.reader_view import ReaderPanel

        if self._closing or not self.tabs:
            return
        tab = self.tabs[self.current_tab_index]
        if tab.reader_panel is not None:
            tab.reader_panel.close_reader()
            return
        url = tab.url()
        if tab.workspace_name or url.scheme() not in ("http", "https", "file"):
            self.status_bar.showMessage("Reader view works on web pages.", 4000)
            return

        def extracted(raw):
            if (
                self._closing
                or sip.isdeleted(tab)
                or tab not in self.tabs
                or tab.url() != url
                or tab.reader_panel is not None
            ):
                return
            content = article(raw)
            if content is None:
                self.status_bar.showMessage(
                    "Reader view found no article on this page.", 5000
                )
                return
            panel = ReaderPanel(self, tab, content, url)
            tab.reader_panel = panel
            self._update_reader_button()
            # A link left focused (Find's Escape does that) loses its focus:
            # the page gets the keyboard back when reader view closes, and a
            # site's preview of a focused link (Wikipedia's) opened then and
            # stayed (power review, round 9).
            webengine.run_script(
                tab.page(),
                "(a => a && a.matches && a.matches('a, area, [role=link]')"
                " && a.blur())(document.activeElement)",
                world=webengine.STEED_WORLD,
            )

            def closed():
                if not sip.isdeleted(tab):
                    tab.reader_panel = None
                    if tab in self.tabs and tab is self.tabs[self.current_tab_index]:
                        tab.setFocus()
                    self._update_reader_button()

            panel.closed.connect(closed)
            panel.surface.setFocus()

        webengine.run_script(
            tab.page(),
            extract_script(self.config),
            extracted,
            world=webengine.STEED_WORLD,
        )

    def _show_tab_preview(self, index, point):
        """The hover card: title, site and state, with a snapshot of background
        tabs when previews are on."""
        if self._closing or not 0 <= index < len(self.tabs):
            return
        from browser.tabs.tab_preview import TabPreview

        tab = self.tabs[index]
        notes = []
        state = tab.lifecycle() if tab.page() is not None else None
        # Which setting did it, and how to keep a tab running.
        if state == webengine.FROZEN:
            notes.append(
                "Frozen by Memory & performance; resumes when selected. "
                "Right-click: Keep this tab loaded"
            )
        elif state == webengine.UNLOADED:
            notes.append(
                "Unloaded by Memory & performance; reloads when selected. "
                "Right-click: Keep this tab loaded"
            )
        if getattr(tab, "keep_loaded", False):
            notes.append("Kept loaded")
        if getattr(tab, "pinned", False):
            notes.append("Pinned")
        from browser.profiles import container_tabs

        found = container_tabs.container_of(self, tab)
        if found is not None:
            notes.insert(0, f"In the {found['name']} container")
        snapshot = self.config.get("tab_previews", True) and not tab.workspace_name
        live = None
        if snapshot and index == self.current_tab_index:
            from browser.tabs.tab_preview import snapshot as take

            live = take(tab)  # The tab you are on, as it is now.
        if getattr(self, "tab_preview", None) is None:
            self.tab_preview = TabPreview(self)
        self.tab_preview.apply_style(self.address_bar.colors)
        self.tab_preview.show_for(
            tab,
            point,
            notes=notes,
            snapshot=snapshot,
            fixed_width=self.config.get("tab_card_fixed_width", True),
            live=live,
        )

    def _refresh_preview(self, tab):
        if not self._closing and tab in self.tabs and tab.isVisible():
            from browser.tabs.tab_preview import snapshot

            tab.preview = snapshot(tab) or getattr(tab, "preview", None)

    def _hide_tab_preview(self):
        preview = getattr(self, "tab_preview", None)
        if preview is not None and not sip.isdeleted(preview):
            preview.hide()

    def _reading_list(self):
        from browser.bookmarks.reading_list import ReadingList

        return ReadingList(self.tab_manager.profile_dir if self.tab_manager else Path())

    def save_to_reading_list(self, tab=None):
        """Keep a page to read later, with its article text when there is one."""
        from browser.reading.reader_article import article
        from browser.reading.reader_engines import extract_script

        tab = tab or (self.tabs[self.current_tab_index] if self.tabs else None)
        if (
            tab is None
            or tab.workspace_name
            or tab.url().scheme() not in ("http", "https")
        ):
            self.status_bar.showMessage("Only web pages can be saved for later.", 4000)
            return
        store = self._reading_list()
        if store.private:
            self.status_bar.showMessage(
                f"{self._private_windows()} keep no reading list.", 4000
            )
            return
        url, title = tab.url().toString(), tab.title()

        def extracted(raw):
            content = article(raw)
            try:
                store.add(url, title, content)
            except ValueError as error:
                self.status_bar.showMessage(str(error), 5000)
                return
            note = " (readable offline)" if content else ""
            self.status_bar.showMessage(f"Saved to reading list{note}", 5000)

        webengine.run_script(
            tab.page(),
            extract_script(self.config),
            extracted,
            world=webengine.STEED_WORLD,
        )

    def _open_reading_list(self):
        from browser.bookmarks.reading_list_dialog import ReadingListDialog

        if self._reading_list().private:
            QMessageBox.information(
                self, "Reading list", f"{self._private_windows()} keep no reading list."
            )
            return None
        dialog = ReadingListDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return self._present_dialog(dialog, modal=False)

    def read_offline(self, entry):
        """Show a saved article in reader view, without loading the page."""
        from browser.reading.reader_view import ReaderPanel

        tab = self._new_tab(url="about:blank", title=entry["title"], return_tab=True)
        if tab is None:
            return None
        panel = ReaderPanel(
            self, tab, entry["article"], QUrl("about:blank"), notes_url=entry["url"]
        )
        tab.reader_panel = panel

        def closed():
            if not sip.isdeleted(tab):
                tab.reader_panel = None

        panel.closed.connect(closed)
        return panel

    def translate_page(self):
        """Translate the current page, or show it in its own language again."""
        from browser.reading import page_translation

        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]
        if tab.workspace_name or tab.url().scheme() not in ("http", "https", "file"):
            self.status_bar.showMessage("Translation works on web pages.", 4000)
            return None
        if getattr(tab, "translated", False):
            page_translation.restore(tab.page())
            tab.translated = False
            self.status_bar.showMessage("Showing the original text.", 4000)
            return None
        language = page_translation.target_language(self.config)
        service = str(self.config.get("translate_service", "") or "").strip()
        if not service:
            if tab.url().scheme() == "file":
                self.status_bar.showMessage(
                    "Set a translation service in Settings to translate local files.",
                    6000,
                )
                return None
            reply = QMessageBox.question(
                self,
                "Translate page",
                "No translation service is set (Settings → Translation). Open this "
                "page in Google Translate instead? That sends Google the page's "
                "address; Google loads the page itself, without your sign-ins.",
            )
            if reply == QMessageBox.StandardButton.Yes:
                url = page_translation.google_proxy_url(tab.url(), language)
                return self._new_tab(url=url.toString(), return_tab=True)
            return None
        job = page_translation.PageTranslation(tab.page(), service, language, self)
        url = tab.url()

        def progress(done, total):
            if tab in self.tabs and tab.url() == url:
                tab.translated = True
                self.status_bar.showMessage(
                    f"Translating… {round(done * 100 / total)}%"
                )

        job.progress.connect(progress)
        job.finished.connect(
            lambda: self.status_bar.showMessage(
                "Translated. View → Translate page shows the original.", 6000
            )
        )
        job.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        job.finished.connect(job.deleteLater)
        job.failed.connect(lambda _: job.deleteLater())
        self.status_bar.showMessage("Translating…")
        job.start()
        self.translation_job = job
        return job

    def take_screenshot(self, whole_page=False, copy=False, path=None):
        """Save the current tab as PNG, or copy it; the whole page or what shows."""
        from browser.page_tools import page_screenshot

        if self._closing or not self.tabs:
            return None
        tab = self.tabs[self.current_tab_index]

        def deliver(image, cut=False):
            if image.isNull():
                self.status_bar.showMessage("Nothing to capture.", 4000)
                return
            note = " (cut at 16,384 pixels)" if cut else ""
            if copy == "edit":
                from browser.page_tools.screenshot_editor import ScreenshotEditor

                editor = ScreenshotEditor(image, self)
                editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                editor.copied.connect(
                    lambda edited: (
                        QApplication.clipboard().setImage(edited),
                        self.status_bar.showMessage("Screenshot copied", 5000),
                    )
                )
                editor.saved.connect(lambda edited: save(edited, note))
                self.screenshot_editor = editor
                editor.show()
                return
            if copy:
                QApplication.clipboard().setImage(image)
                self.status_bar.showMessage(f"Screenshot copied{note}", 5000)
                return
            save(image, note)

        def save(image, note=""):
            target = path or self._screenshot_path(tab)
            if target and image.save(str(target), "PNG"):
                self.status_bar.showMessage(f"Saved {Path(target).name}{note}", 6000)
            elif target:
                QMessageBox.warning(self, "Screenshot", "The file could not be saved.")

        if (
            not whole_page
            or tab.workspace_name
            or tab.url().scheme()
            not in (
                "http",
                "https",
                "file",
            )
        ):
            deliver(page_screenshot.visible_area(tab))
            return None
        capture = page_screenshot.FullPageCapture(tab.page(), self)
        capture.finished.connect(lambda image, cut: deliver(image, cut))
        capture.failed.connect(lambda text: self.status_bar.showMessage(text, 6000))
        capture.finished.connect(lambda *_: capture.deleteLater())
        capture.failed.connect(lambda *_: capture.deleteLater())
        self.status_bar.showMessage("Capturing the page…")
        capture.start()
        self.screenshot_capture = capture
        return capture

    def _screenshot_path(self, tab):
        import re
        from datetime import datetime

        from PyQt6.QtCore import QStandardPaths
        from PyQt6.QtWidgets import QFileDialog

        folder = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.PicturesLocation
        ) or str(Path.home())
        title = re.sub(r"[^\w .-]+", "", tab.title() or "Page").strip()[:60] or "Page"
        name = f"{title} {datetime.now():%Y-%m-%d %H.%M.%S}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save screenshot", str(Path(folder) / name), "PNG images (*.png)"
        )
        return path

    def _media_changed(self):
        """The toolbar's media button follows the controlled tab."""
        media = media_controls.controller()
        if self._closing:
            return
        if media.window is not self or not media.alive():
            self.address_bar.hide_media()
            return
        name = media.title or media.tab.title() or "Media"
        # Paused a while (or in a tab behind this one): only its play icon,
        # as Chrome's media button; a "Paused" pill stayed for a video
        # stopped long before (everyday review, round 12).
        quiet = False
        if not media.playing:
            from time import monotonic

            current = self.tabs[self.current_tab_index] if self.tabs else None
            paused = monotonic() - (media.paused_since or monotonic())
            quiet = media.tab is not current or paused >= MEDIA_PAUSED_QUIET
            timer = getattr(self, "_media_quiet_timer", None)
            if not quiet and timer is not None:
                timer.start(max(1, round((MEDIA_PAUSED_QUIET - paused) * 1000)))
        # Where it plays too: "Paused: Lofi hip hop radio · youtube.com".
        site = media.tab.url().host().removeprefix("www.")
        self.address_bar.show_media(
            name,
            f"{'Playing' if media.playing else 'Paused'}: {name}"
            + (f" · {site}" if site else "")
            + "\nClick for media controls (play, mute, mini player)",
            media.playing,
            quiet=quiet,
        )

    def _show_media_menu(self):
        from PyQt6.QtWidgets import QMenu

        media = media_controls.controller()
        if not media.alive() or media.window is not self:
            return
        tab = media.tab
        menu = QMenu(self)
        menu.addAction("Pause" if media.playing else "Play", media.toggle)
        muted = tab.page().isAudioMuted()
        menu.addAction(
            "Unmute tab" if muted else "Mute tab",
            lambda: self._toggle_tab_mute(self.tabs.index(tab)),
        )
        menu.addAction("Go to tab", media.show)
        mini = getattr(tab, "mini_player", None)
        if mini is None:
            menu.addAction("Open mini player", lambda: self.open_mini_player(tab))
        else:
            menu.addAction("Close mini player", mini.close)
        self.media_menu = menu
        button = self.address_bar.media_btn
        # Steed's menu, as every other (a Qt menu here was a second style).
        self._show_html_menu(
            menu,
            button.mapToGlobal(button.rect().bottomLeft()),
            context=True,
            trigger=button,
        )

    def open_mini_player(self, tab=None):
        """Float a tab's video in a small window that stays on top."""
        media = media_controls.controller()
        tab = tab or (media.tab if media.alive() else None)
        if tab is None or tab not in self.tabs or tab.workspace_name:
            self.status_bar.showMessage("Play a video first.", 4000)
            return None
        if getattr(tab, "mini_player", None) is not None:
            return tab.mini_player
        # The tab you are on stays so (its place says the video plays in the
        # Mini Player); the player opens once it knows where the video is.
        player = media_controls.MiniPlayer(self, tab)
        player.start()
        return player

    def _open_palette(self, mode=""):

        if self._closing:
            return

        self._ensure_palette()
        self._palette.present(mode)

    def show_tab_map(self):
        """The tab map: every tab of this window as a card, clustered by
        topic, over the window; again, it closes. The plain interface
        (no web pages for Steed's own parts) searches tabs instead."""
        from browser.surfaces.interface_mode import native

        if self._closing or not self.tabs:
            return
        if self._tab_map is not None and self._tab_map.isVisible():
            self._tab_map.dismiss()
            return
        if native():
            self._open_palette("%")
            return
        if self._tab_map is None:
            from browser.tabs.tab_map import TabMap

            self._tab_map = TabMap(self)
            self._tab_map.released.connect(self._release_tab_map)
        self._tab_map.keep_ms = self._memory["palette_keep_seconds"] * 1000
        self._tab_map.present()

    def _release_tab_map(self):
        """Free an idle tab map's page; the next open builds a new one."""
        tab_map, self._tab_map = self._tab_map, None
        if tab_map is not None:
            tab_map.dispose()
            tab_map.deleteLater()

    def _ensure_palette(self):
        from browser.menus.command_palette import CommandPalette
        from browser.surfaces.interface_mode import native

        if self._palette is None:
            if native():
                from browser.menus.command_palette import NativeCommandPalette

                self._palette = NativeCommandPalette(self)
            else:
                self._palette = CommandPalette(self)
            self._palette.released.connect(self._release_palette)
        self._palette.keep_ms = self._memory["palette_keep_seconds"] * 1000
        return self._palette

    def _release_palette(self):
        """Free an idle palette's renderer; the next open builds a new one."""
        palette, self._palette = self._palette, None
        if palette is not None:
            palette.dispose()
            palette.deleteLater()

    def _steed_page_took_over(self, tab):
        """One of Steed's own pages took over tab: DevTools open there close
        (they showed only the empty page under it), saying why."""
        devtools = getattr(self, "devtools", None)
        if devtools is not None and devtools.steed_page_shown(tab):
            from browser.page_tools.devtools import NOT_INSPECTED

            self.status_bar.showMessage(tr(NOT_INSPECTED), 6000)

    def _devtools_tab(self):
        if not self.tabs or not 0 <= self.current_tab_index < len(self.tabs):
            return None
        return self.tabs[self.current_tab_index]

    def _devtools_call(self, method, tab=None):
        tab = tab or self._devtools_tab()
        if tab is None:
            return
        try:
            method(tab)
        except DevToolsUnavailable as error:
            self.status_bar.showMessage(str(error), 6000)

    def _toggle_devtools(self):
        self._devtools_call(self.devtools.toggle)

    def _devtools_console(self):
        self._devtools_call(self.devtools.console)

    def _devtools_pick(self):
        self._devtools_call(self.devtools.pick_element)

    def _inspect_page_element(self, tab):
        self._devtools_call(self.devtools.inspect_element, tab)

    def send_to_phone(self, tab):
        """Show the page's address as a QR code to scan with a phone."""
        if tab.url().scheme() not in ("http", "https"):
            self.status_bar.showMessage(
                "Only web pages can be opened on your phone.", 4000
            )
            return
        from browser.page_tools.send_to_phone import SendToPhoneDialog
        from browser.privacy.link_cleaning import clean_link

        # A clean address: tracking parameters don't need to travel along.
        url = clean_link(tab.url().toString(), self.config)
        self._present_dialog(SendToPhoneDialog(url, tab.title(), self), modal=False)
