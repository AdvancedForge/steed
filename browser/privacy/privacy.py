"""Privacy on every page load: tracking parameters, HTTPS first, fingerprints.

- Tracking parameters (utm_*, fbclid, gclid… see link_cleaning) are removed
  from the address of every top-level page load.
- HTTPS first: http:// pages load as https://; when that fails, Steed loads
  http:// after all and remembers the site until it quits. Local addresses,
  IP addresses and explicit ports are left alone.
- Fingerprinting resistance (off by default; some sites may break): what
  pages read back from canvas, WebGL and audio has tiny noise (the same for a
  site until Steed quits, however often it reads), in the page and in the
  frames and popups it makes. Navigator values and the graphics name stay as
  Chrome reports them, since bot checks refuse browsers whose values look
  made up.
"""

import ipaddress
import secrets
from urllib.parse import urlsplit, urlunsplit

from browser.privacy.link_cleaning import clean_link

# Sites that failed over HTTPS this session: loaded over http:// instead.
http_only: set[str] = set()


def _local(host: str) -> bool:
    host = host.lower().strip("[]")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".lan")):
        return True
    if "." not in host:
        return True  # Intranet names.
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def navigation(url: str, config) -> str:
    """Where a top-level page load should go instead (or url itself)."""
    if config is None:
        return url
    if config.get("strip_tracking", True):
        url = clean_link(url, config)
    if config.get("https_first", True):
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (
            parts.scheme == "http"
            and host
            and parts.port is None
            and not _local(host)
            and host not in http_only
        ):
            url = urlunsplit(parts._replace(scheme="https"))
    return url


def fallback(failed_url: str, original: str) -> str | None:
    """The http:// address to load when an upgraded https:// load failed."""
    failed, asked = urlsplit(failed_url), urlsplit(original)
    if (
        failed.scheme == "https"
        and asked.scheme == "http"
        and failed.hostname
        and failed.hostname == asked.hostname
    ):
        http_only.add(failed.hostname)
        return original
    return None


def site_of(host: str) -> str:
    """The site a host belongs to, for "forget when closed" (www. dropped)."""
    host = (host or "").lower()
    return host[4:] if host.startswith("www.") else host


FINGERPRINT = r"""
(() => {
  // By the page's origin: an empty frame or a popup a site opens (with no
  // address of its own) counts as that site.
  let host = location.hostname;
  try {
    host = new URL(self.origin).hostname || host;
  } catch (error) {
    // An opaque origin ("null"): by its address.
  }
  const seed = __SEED__ + host;
  let hash = 2166136261;
  for (const c of seed) hash = Math.imul(hash ^ c.charCodeAt(0), 16777619) >>> 0;
  // Only what pages read back from drawing and sound changes. Navigator
  // values (plugins, cores, languages) and the graphics card's name stay as
  // Chrome reports them: bot checks (Akamai and others) refuse browsers whose
  // values look made up, such as an empty plugin list.
  const step = (state) => Math.imul(state ^ (state >>> 15), 2246822507) >>> 0;
  // Canvas reads: the lowest bit of about one value in 32 changes, the same
  // way for a site this session, and the same each time a page reads the
  // same picture. The bit is set rather than flipped, so a read that two
  // copies of this script change (a frame's own and its page's) comes out
  // as from one.
  const noise = (data) => {
    let state = hash;
    for (let i = 0; i < data.length; i += 4) {
      state = step(state);
      if ((state & 15) === 0) data[i] = (data[i] & 254) | ((state >>> 4) & 1);
    }
  };
  // Sound read back (rendered audio and its analysis): the lowest bit of a
  // few samples, far below anything anyone can hear, the same way each time.
  const nudge = (data) => {
    const bits = new Uint32Array(data.buffer, data.byteOffset, data.length);
    let state = hash;
    for (let i = 0; i < data.length; i++) {
      state = step(state);
      if ((state & 15) === 0 && Number.isFinite(data[i])) {
        bits[i] = (bits[i] & ~1) | ((state >>> 4) & 1);
      }
    }
  };
  // Typed arrays by name: one from a frame's window is no instance of ours.
  const kind = (value) => Object.prototype.toString.call(value).slice(8, -1);
  const bytes = (value) => ["Uint8Array", "Uint8ClampedArray"].includes(kind(value));
  // toDataURL and toBlob encode a changed copy, drawn with the functions as
  // they were before any page ran; the page's own canvas (2D or WebGL) stays
  // as it was, so reading it again gives the same picture.
  const createElement = Document.prototype.createElement;
  const getContext = HTMLCanvasElement.prototype.getContext;
  const plain = CanvasRenderingContext2D.prototype;
  const [getImageData, putImageData, drawImage] = [
    plain.getImageData, plain.putImageData, plain.drawImage,
  ];
  const copy = (canvas) => {
    try {
      if (!canvas.width || !canvas.height) return canvas;
      const clone = createElement.call(document, "canvas");
      clone.width = canvas.width;
      clone.height = canvas.height;
      const context = getContext.call(clone, "2d");
      drawImage.call(context, canvas, 0, 0);
      const image = getImageData.call(context, 0, 0, clone.width, clone.height);
      noise(image.data);
      putImageData.call(context, image, 0, 0);
      return clone;
    } catch (error) {
      return canvas;
    }
  };
  // The same for a canvas drawn off screen (OffscreenCanvas).
  const Offscreen = window.OffscreenCanvas;
  const offscreen = Offscreen && [
    Offscreen.prototype.getContext,
    OffscreenCanvasRenderingContext2D.prototype.getImageData,
    OffscreenCanvasRenderingContext2D.prototype.putImageData,
    OffscreenCanvasRenderingContext2D.prototype.drawImage,
  ];
  const offscreenCopy = (canvas) => {
    try {
      if (!canvas.width || !canvas.height) return canvas;
      const [context2d, read, write, draw] = offscreen;
      const clone = new Offscreen(canvas.width, canvas.height);
      const context = context2d.call(clone, "2d");
      draw.call(context, canvas, 0, 0);
      const image = read.call(context, 0, 0, clone.width, clone.height);
      noise(image.data);
      write.call(context, image, 0, 0);
      return clone;
    } catch (error) {
      return canvas;
    }
  };
  const nudged = new WeakSet();
  const nudgeOnce = (data) => {
    if (!nudged.has(data)) {
      nudged.add(data);
      nudge(data);
    }
  };
  // Every window this page reaches gets the same changes: its own, and the
  // frames and popups it makes that no copy of this script runs in (an
  // empty frame's drawing functions gave browserleaks.com its unchanged
  // canvas). Reached again, a window is left as it is.
  const realms = new WeakSet();
  const install = (win) => {
    const realm = win.CanvasRenderingContext2D; // Another site's window throws.
    if (!realm || realms.has(realm)) return;
    realms.add(realm);
    const wrap = (owner, name, make) => {
      const original = owner && owner[name];
      if (typeof original === "function") owner[name] = make(original);
    };
    const readBack = (original) =>
      function (...args) {
        const image = original.apply(this, args);
        noise(image.data);
        return image;
      };
    wrap(realm.prototype, "getImageData", readBack);
    const offscreen2d = win.OffscreenCanvasRenderingContext2D;
    wrap(offscreen2d && offscreen2d.prototype, "getImageData", readBack);
    for (const name of ["toDataURL", "toBlob"]) {
      wrap(win.HTMLCanvasElement.prototype, name, (original) =>
        function (...args) {
          return original.apply(copy(this), args);
        });
    }
    const offscreenCanvas = win.OffscreenCanvas;
    wrap(offscreenCanvas && offscreenCanvas.prototype, "convertToBlob", (original) =>
      function (...args) {
        return original.apply(offscreenCopy(this), args);
      });
    for (const gl of [win.WebGLRenderingContext, win.WebGL2RenderingContext]) {
      // Pixels read back from WebGL change the same way as canvas reads.
      wrap(gl && gl.prototype, "readPixels", (original) =>
        function (...args) {
          const result = original.apply(this, args);
          if (bytes(args[6])) noise(args[6]);
          return result;
        });
    }
    if (win.AudioBuffer) {
      // getChannelData hands out the buffer itself: changed once, so every
      // read of it agrees.
      const channel = win.AudioBuffer.prototype.getChannelData;
      wrap(win.AudioBuffer.prototype, "getChannelData", (original) =>
        function (...args) {
          const data = original.apply(this, args);
          nudgeOnce(data);
          return data;
        });
      wrap(win.AudioBuffer.prototype, "copyFromChannel", (original) =>
        function (destination, ...args) {
          nudgeOnce(channel.call(this, args[0]));
          return original.call(this, destination, ...args);
        });
    }
    for (const name of ["getFloatFrequencyData", "getFloatTimeDomainData"]) {
      wrap(win.AnalyserNode && win.AnalyserNode.prototype, name, (original) =>
        function (array) {
          const result = original.call(this, array);
          if (kind(array) === "Float32Array") nudge(array);
          return result;
        });
    }
    // Frames: when the page reaches one (contentWindow, contentDocument),
    // and right after it adds one to its document (window[0] reaches it
    // without asking).
    const reach = (child) => {
      try {
        if (child) install(child);
      } catch (error) {
        // Another site's frame: its own copy of this script runs there.
      }
    };
    const frameDocument = Object.getOwnPropertyDescriptor(
      win.HTMLIFrameElement.prototype, "contentDocument"
    ).get;
    const byTag = win.Document.prototype.getElementsByTagName;
    const frames = () => {
      const found = byTag.call(win.document, "iframe");
      for (let i = 0; i < found.length; i++) {
        const inside = frameDocument.call(found[i]);
        if (inside) reach(inside.defaultView);
      }
    };
    for (const element of [win.HTMLIFrameElement, win.HTMLFrameElement,
                           win.HTMLObjectElement]) {
      for (const name of ["contentWindow", "contentDocument"]) {
        const property = element && Object.getOwnPropertyDescriptor(element.prototype, name);
        if (!property || !property.get) continue;
        Object.defineProperty(element.prototype, name, {
          ...property,
          get() {
            const value = property.get.call(this);
            if (value) reach(name === "contentDocument" ? value.defaultView : value);
            return value;
          },
        });
      }
    }
    const added = (original) =>
      function (...args) {
        const result = original.apply(this, args);
        frames();
        return result;
      };
    for (const [owner, names] of [
      [win.Node, ["appendChild", "insertBefore", "replaceChild"]],
      [win.Element, ["append", "prepend", "before", "after", "replaceWith",
                     "replaceChildren", "insertAdjacentElement", "insertAdjacentHTML"]],
      [win.CharacterData, ["before", "after", "replaceWith"]],
      [win.Document, ["write", "writeln"]],
    ]) {
      for (const name of names) wrap(owner && owner.prototype, name, added);
    }
    for (const name of ["innerHTML", "outerHTML"]) {
      const property = Object.getOwnPropertyDescriptor(win.Element.prototype, name);
      if (!property || !property.set) continue;
      Object.defineProperty(win.Element.prototype, name, {
        ...property,
        set(value) {
          property.set.call(this, value);
          frames();
        },
      });
    }
    // A popup the page opens starts empty, as a frame does.
    wrap(win, "open", (original) =>
      function (...args) {
        const opened = original.apply(this, args);
        reach(opened);
        return opened;
      });
  };
  install(window);
})();
"""
# Fresh each time Steed starts: sites cannot follow you from one run to the next.
_SEED = secrets.token_hex(8)


def install_fingerprint_guard(profile, on: bool) -> None:
    """Add or remove the fingerprinting script in a profile's pages."""
    from browser import webengine

    collection = profile.scripts()
    for script in collection.toList():
        if script.name() == "steed-fingerprint":
            collection.remove(script)
    if on:
        collection.insert(
            webengine.page_script(
                "steed-fingerprint",
                FINGERPRINT.replace("__SEED__", repr(_SEED)),
                world=webengine.PAGE_WORLD,
                when="start",
                frames=True,
            )
        )


# The Storage Access API: a frame from another site (an account provider's
# sign-in frame, a comment widget) asks for its cookies. Qt WebEngine 6.11 has
# no storage-access permission, so it refused every request, even from a
# frame that has its cookies (third-party cookies allowed, everywhere or on
# that site): sites that ask first stayed signed out. Such a frame now hears
# yes, as in Chrome. One without them (Block third-party cookies) is still
# refused; asked after a click in it, Steed offers to allow third-party
# cookies on the page's site, as Chrome asks "Allow ... to use cookies?".
STORAGE_PREFIX = "\x01steedstorage "
STORAGE_ACCESS = r"""
(() => {
  const proto = Document.prototype;
  const ask = proto.requestStorageAccess;
  const has = proto.hasStorageAccess;
  if (typeof ask !== "function" || typeof has !== "function") return;
  const TOKEN = __TOKEN__;
  const post = console.debug.bind(console);
  const stringify = JSON.stringify;
  const framed = window.top !== window;
  const activation = navigator.userActivation;
  Object.defineProperty(proto, "requestStorageAccess", {
    configurable: true,
    writable: true,
    value: function requestStorageAccess(...kinds) {
      // Storage beyond cookies ({all: true}...) stays the engine's answer.
      if (kinds.length) return ask.apply(this, kinds);
      const pressed = framed && activation && activation.isActive;
      return has.call(this).then((granted) => {
        if (granted) return undefined;
        if (pressed) {
          post("\x01steedstorage " + stringify({ token: TOKEN, site: location.hostname }));
        }
        return ask.call(this);
      });
    },
  });
})();
"""
# Pages can't learn it: only Steed's script in them sends it.
_STORAGE_TOKEN = secrets.token_hex(16)


def install_storage_access(profile) -> None:
    """Answer the Storage Access API in a profile's pages and frames."""
    from browser import webengine

    webengine.add_profile_script(
        profile,
        "steed-storage-access",
        STORAGE_ACCESS.replace("__TOKEN__", repr(_STORAGE_TOKEN)),
        world=webengine.PAGE_WORLD,
        when="start",
        frames=True,
    )


def storage_access_asked(message: str) -> str | None:
    """The site a frame's request for its cookies came from (a host), or
    None when the message isn't one from Steed's script."""
    import json

    try:
        data = json.loads(message[len(STORAGE_PREFIX) :])
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("token") != _STORAGE_TOKEN:
        return None
    site = data.get("site")
    return site.lower() if isinstance(site, str) and site else None
