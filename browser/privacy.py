"""Privacy on every page load: tracking parameters, HTTPS first, fingerprints.

- Tracking parameters (utm_*, fbclid, gclid… see link_cleaning) are removed
  from the address of every top-level page load.
- HTTPS first: http:// pages load as https://; when that fails, Steed loads
  http:// after all and remembers the site until it quits. Local addresses,
  IP addresses and explicit ports are left alone.
- Fingerprinting resistance (off by default; some sites may break): what
  pages read back from canvas, WebGL and audio has tiny noise (the same for a
  site until Steed quits, however often it reads). Navigator values and the
  graphics name stay as Chrome reports them, since bot checks refuse browsers
  whose values look made up.
"""

import ipaddress
import secrets
from urllib.parse import urlsplit, urlunsplit

from browser.link_cleaning import clean_link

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
  const seed = __SEED__ + location.hostname;
  let hash = 2166136261;
  for (const c of seed) hash = Math.imul(hash ^ c.charCodeAt(0), 16777619) >>> 0;
  // Only what pages read back from drawing and sound changes. Navigator
  // values (plugins, cores, languages) and the graphics card's name stay as
  // Chrome reports them: bot checks (Akamai and others) refuse browsers whose
  // values look made up, such as an empty plugin list.
  // Canvas reads: a few low bits change, the same way for a site this
  // session, and the same each time a page reads the same picture.
  const noise = (data) => {
    let state = hash;
    for (let i = 0; i < data.length; i += 4) {
      state = Math.imul(state ^ (state >>> 15), 2246822507) >>> 0;
      if ((state & 31) === 0) data[i] ^= 1;
    }
  };
  const getImageData = CanvasRenderingContext2D.prototype.getImageData;
  CanvasRenderingContext2D.prototype.getImageData = function (...args) {
    const image = getImageData.apply(this, args);
    noise(image.data);
    return image;
  };
  // toDataURL and toBlob encode a changed copy; the page's own canvas (2D or
  // WebGL) stays as it was, so reading it again gives the same picture.
  const createElement = Document.prototype.createElement;
  const copy = (canvas) => {
    try {
      if (!canvas.width || !canvas.height) return canvas;
      const clone = createElement.call(document, "canvas");
      clone.width = canvas.width;
      clone.height = canvas.height;
      const context = clone.getContext("2d");
      context.drawImage(canvas, 0, 0);
      const image = getImageData.call(context, 0, 0, clone.width, clone.height);
      noise(image.data);
      context.putImageData(image, 0, 0);
      return clone;
    } catch (error) {
      return canvas;
    }
  };
  for (const name of ["toDataURL", "toBlob"]) {
    const original = HTMLCanvasElement.prototype[name];
    HTMLCanvasElement.prototype[name] = function (...args) {
      return original.apply(copy(this), args);
    };
  }
  for (const kind of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    if (!kind) continue;
    // Pixels read back from WebGL change the same way as canvas reads.
    const readPixels = kind.prototype.readPixels;
    kind.prototype.readPixels = function (...args) {
      const result = readPixels.apply(this, args);
      const pixels = args[6];
      if (pixels instanceof Uint8Array || pixels instanceof Uint8ClampedArray) {
        noise(pixels);
      }
      return result;
    };
  }
  // Sound read back (rendered audio and its analysis): a few samples move by
  // far less than anyone can hear, the same way each time.
  const nudge = (data) => {
    let state = hash;
    for (let i = 0; i < data.length; i++) {
      state = Math.imul(state ^ (state >>> 15), 2246822507) >>> 0;
      if ((state & 31) === 0) data[i] += state & 32 ? 1e-7 : -1e-7;
    }
  };
  if (window.AudioBuffer) {
    // getChannelData hands out the buffer itself: changed once, so every
    // read of it agrees.
    const nudged = new WeakSet();
    const getChannelData = AudioBuffer.prototype.getChannelData;
    AudioBuffer.prototype.getChannelData = function (...args) {
      const data = getChannelData.apply(this, args);
      if (!nudged.has(data)) {
        nudged.add(data);
        nudge(data);
      }
      return data;
    };
    const copyFromChannel = AudioBuffer.prototype.copyFromChannel;
    AudioBuffer.prototype.copyFromChannel = function (destination, ...args) {
      const data = getChannelData.call(this, args[0]);
      if (!nudged.has(data)) {
        nudged.add(data);
        nudge(data);
      }
      return copyFromChannel.call(this, destination, ...args);
    };
  }
  if (window.AnalyserNode) {
    for (const name of ["getFloatFrequencyData", "getFloatTimeDomainData"]) {
      const original = AnalyserNode.prototype[name];
      AnalyserNode.prototype[name] = function (array) {
        const result = original.call(this, array);
        if (array instanceof Float32Array) nudge(array);
        return result;
      };
    }
  }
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
