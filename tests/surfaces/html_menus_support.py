"""A browser window with helpers that open and click its HTML menus and editors."""

import json

from settings.html_settings_support import HtmlSettingsFixture

from browser.window.browser_window import BrowserWindow


class HtmlMenuFixture:
    """HtmlSettingsFixture, with helpers that find and click controls in an
    HTML surface."""

    setUpClass = classmethod(HtmlSettingsFixture.setUpClass.__func__)
    tearDownClass = classmethod(HtmlSettingsFixture.tearDownClass.__func__)
    setUp = HtmlSettingsFixture.setUp
    tearDown = HtmlSettingsFixture.tearDown
    wait_for = HtmlSettingsFixture.wait_for
    value = HtmlSettingsFixture.value

    def window(self):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        return window

    def ready(self, host):
        self.wait_for(lambda: host.surface.ready)
        self.wait_for(lambda: self.value(host, "!!state"))
        self.wait_for(lambda: host.surface.stack.currentWidget() is host.surface.view)

    def present(self, source, window):
        host = window._present_dialog(source, modal=False, force_html=True)
        self.ready(host)
        return host

    def control(self, host, widget):
        return next(key for key, obj in host.objects.items() if obj is widget)

    def click(self, host, widget):
        key = self.control(host, widget)
        self.value(
            host,
            f"document.querySelector({json.dumps('[data-control=' + chr(34) + key + chr(34) + ']')}).click(); true",
        )
