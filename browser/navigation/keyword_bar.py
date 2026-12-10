"""A quiet bar when a keyword search finds nothing: search the web instead.

"w Sony WH-1000XM6" went to Wikipedia's search, which found no article,
"corrected" it to "song wh 1000km" and listed car articles, with no way on
(everyday review, round 13). A keyword search (browser/navigation/search_keywords.py)
whose page says it found nothing, or offers "Did you mean", gets a bar above
the page: what was searched, and Search the web for it instead, with your
search engine. Nothing happens by itself: the page you asked for stays.
"""

from urllib.parse import unquote_plus

from PyQt6 import sip
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from browser import webengine

# Whether a search's page found nothing: MediaWiki's own marks (none found,
# "Did you mean", "Showing results for" another search), else words that say
# so near the top of the page, on a page that is still the search's results
# (with: the words searched, in its address's query).
NO_RESULTS = r"""((searched) => {
  if (document.querySelector('.mw-search-nonefound, .searchdidyoumean, .mw-search-rewritten'))
    return true;
  if (!searched) return false;
  const text = (document.querySelector('main, [role=main], #content, #main')
    || document.body || {}).innerText || '';
  return /(no results|did you mean|showing results for|no matches|nothing (was )?found|couldn['’]t find any|0 results)/i
    .test(text.slice(0, 3000));
})(%s)"""


def still_results(url: QUrl, query: str) -> bool:
    """The page is the search's results (its address's query has what was
    searched), not a page the site went to for it (Wikipedia's article)."""
    found = unquote_plus(url.query(QUrl.ComponentFormattingOption.FullyEncoded))
    words = query.lower().split()
    return bool(words) and all(word in found.lower() for word in words)


class KeywordSearchBar(QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.setObjectName("PasswordBar")  # Same look as the other page bars.
        self.tab = None
        self.url = QUrl()
        self.query = ""
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.web = QPushButton(self)
        self.web.setProperty("primary", True)
        self.web.setAutoDefault(False)
        self.web.clicked.connect(self.search_web)
        row.addWidget(self.web)
        close = QPushButton("✕", self)
        close.setAccessibleName("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.dismiss)
        row.addWidget(close)
        self.close_button = close
        self.hide()

    def check(self, tab, name, query):
        """A keyword search (name, the words searched) has loaded in tab:
        the bar shows if its page found nothing."""
        url = tab.url()

        def answered(empty):
            if (
                empty is True
                and not sip.isdeleted(tab)
                and not getattr(self.browser, "_closing", True)
                and tab.url() == url
            ):
                self.offer(tab, name, query)

        script = NO_RESULTS % ("true" if still_results(url, query) else "false")
        webengine.run_script(tab.page(), script, answered, world=webengine.STEED_WORLD)

    def offer(self, tab, name, query):
        from browser.window.browser_window import search_engine_name

        self.tab, self.url, self.query = tab, QUrl(tab.url()), query
        self.label.setText(f"{name} found no match for “{query}”.")
        self.web.setText(f"Search {search_engine_name(self.browser.config)}")
        self.web.setToolTip(f"Search the web for “{query}” instead, in this tab")
        self.update_for(self.browser._current_browser_tab())

    def update_for(self, tab):
        """The tab in front changed, or its address: the bar belongs to its
        search's page (whose address may change in place: Wikipedia's adds
        "&ns0=1" once loaded), in front."""
        if self.tab is not None and (
            sip.isdeleted(self.tab) or self.tab.url().host() != self.url.host()
        ):
            self.tab = None  # It went elsewhere: its offer goes.
        self.setVisible(self.tab is not None and tab is self.tab)

    def loading(self, tab):
        """A page starts loading in a tab: one with the offer has moved on."""
        if tab is self.tab:
            self.dismiss()

    def search_web(self):
        """The words searched, with your search engine, in the same tab."""
        from urllib.parse import quote

        from browser.config import DEFAULT_SEARCH_ENGINE

        tab, query = self.tab, self.query
        self.dismiss()
        if tab is None or sip.isdeleted(tab) or not query:
            return
        engine = self.browser.config.get("search_engine", DEFAULT_SEARCH_ENGINE)
        self.browser.navigation.navigate(
            tab, QUrl((engine or DEFAULT_SEARCH_ENGINE) + quote(query, safe=""))
        )

    def dismiss(self):
        self.tab = None
        self.hide()
