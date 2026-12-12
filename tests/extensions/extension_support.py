"""Synthetic unpacked extensions, their page server and bridge scripts."""

import json
import struct
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import repo
from PyQt6.QtCore import QUrl

MANIFEST = {
    "manifest_version": 3,
    "name": "__MSG_appName__",
    "default_locale": "en",
    "version": "1.0",
    "content_scripts": [{"matches": ["http://127.0.0.1/*"], "js": ["content.js"]}],
    "action": {"default_popup": "popup.html"},
    "permissions": ["storage", "tabs"],
    "icons": {"16": "icon16.png", "48": "icon48.png"},
}
CONTENT = (
    "document.documentElement.dataset.extension = 'ran';"
    "chrome.storage.local.set({seen: 1}).then("
    "() => document.documentElement.dataset.stored = 'yes');"
)


def _png():
    """A 1x1 PNG."""
    import zlib

    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x4f\x7c\xff\xff")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


PNG = _png()


def write_extension(folder: Path, name="Steed Test Extension", **changes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({**MANIFEST, **changes}))
    (folder / "content.js").write_text(CONTENT)
    (folder / "popup.html").write_text("<title>Test Popup</title><p>popup")
    (folder / "icon48.png").write_bytes(PNG)
    (folder / "icon16.png").write_bytes(PNG)
    (folder / "_locales" / "en").mkdir(parents=True, exist_ok=True)
    (folder / "_locales" / "en" / "messages.json").write_text(
        json.dumps({"appName": {"message": name}})
    )
    return folder


class Pages(BaseHTTPRequestHandler):
    """A page for content scripts, and a stand-in for the store's downloads."""

    store = {}  # id -> .crx bytes
    versions = {}  # id -> the version an update check offers

    def do_GET(self):
        parts = urlsplit(self.path)
        if parts.path == "/update":
            extension_id = parse_qs(parts.query)["id"][0]
            offered = self.versions.get(extension_id)
            check = (
                f'<updatecheck status="ok" version="{offered}" codebase="x"/>'
                if offered
                else '<updatecheck status="noupdate"/>'
            )
            body = (
                '<?xml version="1.0"?><gupdate xmlns="http://www.google.com/update2/'
                f'response" protocol="2.0"><app appid="{extension_id}" status="ok">'
                f"{check}</app></gupdate>"
            ).encode()
        elif parts.path == "/crx":
            body = self.store.get(parse_qs(parts.query)["id"][0])
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        elif parts.path == "/frames":
            # A same-site frame, a frame of another site holding one of the
            # first site, and an empty frame the page writes into.
            port = self.server.server_port
            body = (
                "<title>Frames</title><p>top"
                "<iframe src='/plain?same'></iframe>"
                f"<iframe src='http://localhost:{port}/nest'></iframe>"
                "<iframe id=blank></iframe><script>document.getElementById('blank')"
                ".contentDocument.body.textContent = 'blank'</script>"
            ).encode()
        elif parts.path == "/nest":
            port = self.server.server_port
            body = (
                f"<title>Nest</title><iframe src='http://127.0.0.1:{port}/plain?deep'>"
                "</iframe>"
            ).encode()
        else:
            body = b"<title>Plain</title><p>page"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


BRIDGE_BACKGROUND = """
chrome.contextMenus.removeAll(() => {
  chrome.contextMenus.create({ id: "page", title: "Page item", contexts: ["page"] });
  chrome.contextMenus.create({ id: "sel", title: "Look up %s", contexts: ["selection"] });
});
chrome.action.setBadgeText({ text: "7" });
chrome.action.setBadgeBackgroundColor({ color: [0, 128, 0, 255] });
const mark = (tabId, label) =>
  chrome.scripting.executeScript({
    target: { tabId },
    func: (text) => {
      document.documentElement.dataset.mark = text;
      return document.title;
    },
    args: [label],
  });
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const [done] = await mark(tab.id, "menu:" + info.menuItemId + ":" + (info.selectionText || ""));
  // The page is marked before the answer comes back and is stored; the
  // delay makes that order certain, so the test must wait for the write.
  await new Promise((resolve) => setTimeout(resolve, 300));
  await chrome.storage.local.set({ title: done.result });
});
chrome.action.onClicked.addListener((tab) => mark(tab.id, "action"));
chrome.commands.onCommand.addListener((name, tab) => mark(tab.id, "command:" + name));
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const target = { tabId: sender.tab.id };
  const steps = {
    css: () => chrome.scripting.insertCSS({ target, css: "body { outline: 3px solid red; }" }).then(() => "ok"),
    uncss: () => chrome.scripting.removeCSS({ target, css: "body { outline: 3px solid red; }" }).then(() => "ok"),
    async: () =>
      chrome.scripting
        .executeScript({ target, func: async () => { await new Promise((r) => setTimeout(r, 100)); return 41 + 1; } })
        .then((results) => results[0].result),
    title: () => chrome.storage.local.get("title").then((items) => items.title),
    world: () =>
      chrome.scripting
        .executeScript({
          target,
          func: async () => {
            const reply = await chrome.runtime.sendMessage("worldping");
            await chrome.storage.local.set({ fromWorld: chrome.runtime.id });
            const kept = await chrome.storage.local.get("fromWorld");
            return {
              reply,
              kept: kept.fromWorld,
              url: chrome.runtime.getURL("/x.html"),
              name: chrome.runtime.getManifest().name,
            };
          },
        })
        .then((results) => ({ ...results[0].result, tab: sender.tab.id })),
    listen: () =>
      chrome.scripting
        .executeScript({
          target,
          func: () => {
            chrome.runtime.onMessage.addListener((message, from, respond) => {
              if (message === "toworld") respond("world heard " + from.id.length);
            });
            return true;
          },
        })
        .then(() => chrome.tabs.sendMessage(sender.tab.id, "toworld")),
    register: () =>
      chrome.scripting
        .registerContentScripts([{ id: "reg", matches: ["http://127.0.0.1/*"], js: ["reg.js"], runAt: "document_end" }])
        .then(() => chrome.scripting.getRegisteredContentScripts())
        .then((scripts) => scripts.map((script) => script.id)),
  };
  if (message === "worldping") {
    respond({ tab: sender.tab && sender.tab.id, url: sender.url, frame: sender.frameId });
    return;
  }
  if (!steps[message]) return;
  steps[message]().then(respond, (error) => respond("error: " + error.message));
  return true;
});
"""
BRIDGE_CONTENT = """
window.addEventListener("message", (event) => {
  if (!event.data || !event.data.ask) return;
  chrome.runtime.sendMessage(event.data.ask).then((reply) => {
    document.documentElement.dataset["got" + event.data.ask] = JSON.stringify(reply);
  });
});
"""


class FakeMenuRequest:
    """What a right-click hit, as QWebEngineContextMenuRequest tells it."""

    from PyQt6.QtWebEngineCore import QWebEngineContextMenuRequest

    MediaType = QWebEngineContextMenuRequest.MediaType

    def __init__(self, selection=""):
        self.selection = selection

    def linkUrl(self):
        return QUrl()

    def mediaUrl(self):
        return QUrl()

    def selectedText(self):
        return self.selection

    def mediaType(self):
        return self.MediaType.MediaTypeNone

    def isContentEditable(self):
        return False


FIXTURES = repo.FIXTURES / "extensions"
