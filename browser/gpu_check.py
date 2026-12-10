"""A check you run on your own desktop: Steed with the GPU on, against it off.

    .venv/bin/python -m browser.gpu_check [--only on|off|both] [--tabs 6]
        [--flags "..."] [--json FILE]

Every automated check runs Steed with the GPU off (`--disable-gpu`,
offscreen). This starts Steed twice on your display, each time in a new
temporary data folder (never yours) with sound muted: first as Steed starts
normally (the GPU on, as Qt WebEngine decides), then with the GPU off. Each run
is its own process, since the engine reads its flags once. It reports, side by
side:

- what the engine accelerates: chrome://gpu's Graphics Feature Status, and the
  GPU and GL renderer it found;
- video: tests/fixtures/codec_test.html's codecs, and whether decoding H.264,
  VP9 and AV1 at 1080p would be smooth and power-efficient (hardware) as the
  page's mediaCapabilities says;
- WebGPU: whether a page gets an adapter, and which (WebGL's renderer too);
- the glass blur's frame time: Steed's glass (a 24 px backdrop blur) moving
  over a busy page for a few seconds, its median and slowest frames;
- memory per tab: the memory of Steed and its engine processes with a number
  of local tabs open, less one window alone, per tab (and the GPU process's).

--flags adds Chromium flags of your own to the GPU-on run (for example
"--enable-unsafe-webgpu --ignore-gpu-blocklist"). Nothing is sent anywhere: the
pages are local files. It takes about a minute.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODEC_PAGE = ROOT / "tests" / "fixtures" / "codec_test.html"
PHASES = ("on", "off")
PHASE_SECONDS = 240
WINDOW_SIZE = (1280, 800)
# How long the glass moves while its frames are timed (milliseconds).
GLASS_MS = 3000
# Settling before memory is read: pages finish loading and the engine its
# first garbage collection.
SETTLE_SECONDS = 4
# Steed's glass (docs/design-system.md: --glass-blur, --glass-saturate).
GLASS_BLUR = "24px"
GLASS_SATURATE = "1.4"

# Video formats asked about: (name, content type), at 1080p30.
VIDEO_FORMATS = (
    ("H.264", 'video/mp4; codecs="avc1.640028"'),
    ("VP9", 'video/webm; codecs="vp09.00.40.08"'),
    ("AV1", 'video/mp4; codecs="av01.0.08M.08"'),
)

GLASS_PAGE = """<!doctype html>
<meta charset="utf-8"><title>Glass</title>
<style>
html, body {{ margin: 0; height: 100%; overflow: hidden; }}
body {{ background: repeating-linear-gradient(45deg, #1d3557 0 18px, #e63946 18px 36px,
  #f1faee 36px 54px, #457b9d 54px 72px); }}
.words {{ columns: 4; padding: 24px; font: 15px/1.5 sans-serif; color: #111; }}
#glass {{ position: fixed; top: 80px; left: 0; width: 420px; height: 260px;
  border-radius: 22px; background: #ffffff33;
  backdrop-filter: blur({blur}) saturate({saturate});
  box-shadow: inset 0 1px 0 #fff8, 0 10px 30px #0006; }}
</style>
<div class="words">{words}</div>
<div id="glass"></div>
<script>
window.__glass = null;
function run() {{
  const glass = document.getElementById("glass");
  const times = [];
  let start = null, last = null;
  function frame(now) {{
    if (start === null) start = now;
    if (last !== null) times.push(now - last);
    last = now;
    const t = (now - start) / 1000;
    glass.style.transform = "translate(" + (Math.sin(t * 2) * 300 + 400) + "px, "
      + (Math.cos(t * 3) * 120 + 120) + "px)";
    if (now - start < {ms}) requestAnimationFrame(frame);
    else window.__glass = times;
  }}
  requestAnimationFrame(frame);
}}
</script>
"""

TAB_PAGE = """<!doctype html>
<meta charset="utf-8"><title>Tab {number}</title>
<style>
body {{ font: 16px/1.6 sans-serif; margin: 40px auto; max-width: 760px; }}
.card {{ border-radius: 14px; padding: 18px; margin: 14px 0;
  background: linear-gradient(135deg, hsl({hue} 70% 92%), hsl({hue} 60% 80%));
  box-shadow: 0 6px 18px #0002; }}
canvas {{ width: 100%; height: 160px; }}
</style>
<h1>Tab {number}</h1>
{cards}
<canvas id="c" width="760" height="160"></canvas>
<script>
const c = document.getElementById("c").getContext("2d");
for (let i = 0; i < 400; i++) {{
  c.fillStyle = "hsl(" + (i * 7 % 360) + " 70% 55%)";
  c.fillRect((i * 37) % 760, (i * 53) % 160, 18, 18);
}}
</script>
"""

PROBE_PAGE = """<!doctype html>
<meta charset="utf-8"><title>Probe</title>
<script>
window.__probe = null;
(async () => {
  const found = {webgl: null, webgpu: null, video: {}};
  try {
    const gl = document.createElement("canvas").getContext("webgl");
    if (gl) {
      const debug = gl.getExtension("WEBGL_debug_renderer_info");
      found.webgl = debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL)
        : gl.getParameter(gl.RENDERER);
    }
  } catch (error) { found.webgl = "error: " + error; }
  try {
    if (!navigator.gpu) found.webgpu = {available: false, why: "navigator.gpu is missing"};
    else {
      const adapter = await navigator.gpu.requestAdapter();
      if (!adapter) found.webgpu = {available: false, why: "no adapter"};
      else {
        const info = adapter.info || (adapter.requestAdapterInfo
          ? await adapter.requestAdapterInfo() : {});
        found.webgpu = {available: true, vendor: info.vendor || "",
          architecture: info.architecture || "", device: info.device || "",
          description: info.description || "",
          fallback: !!(info.isFallbackAdapter || adapter.isFallbackAdapter)};
      }
    }
  } catch (error) { found.webgpu = {available: false, why: String(error)}; }
  for (const [name, type] of FORMATS) {
    try {
      const answer = await navigator.mediaCapabilities.decodingInfo({type: "media-source",
        video: {contentType: type, width: 1920, height: 1080, bitrate: 5000000, framerate: 30}});
      found.video[name] = {supported: answer.supported, smooth: answer.smooth,
        power_efficient: answer.powerEfficient};
    } catch (error) { found.video[name] = {error: String(error)}; }
  }
  window.__probe = found;
})();
</script>
"""

# chrome://gpu's headings, list items and table rows, one a line (cells
# split by tabs), shadow roots and all: its parts are web components.
DEEP_TEXT = r"""(() => {
  const lines = [];
  const clean = text => text.replace(/\s+/g, " ").trim();
  const walk = node => {
    if (![1, 9, 11].includes(node.nodeType)) return;
    const name = node.tagName || "";
    if (name === "STYLE" || name === "SCRIPT") return;
    if (/^H[1-4]$/.test(name)) { lines.push(clean(node.textContent).replace(/\s*=+$/, "")); return; }
    if (name === "LI") { lines.push(clean(node.textContent).replace(/^\*\s*/, "")); return; }
    if (name === "TR") { lines.push([...node.children].map(c => clean(c.textContent)).join("\t")); return; }
    if (node.shadowRoot) walk(node.shadowRoot);
    for (const child of node.childNodes) walk(child);
  };
  walk(document.documentElement);
  return lines.join("\n");
})()"""


def feature_status(text):
    """chrome://gpu's text (DEEP_TEXT) as ({feature: status}, details): its
    first Graphics Feature Status (the one in use; a second "for Hardware
    GPU" one follows a fallback), and details: the GPU and GL renderer it
    found and the problems it lists."""
    features, details, problems = {}, {}, []
    section = None
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        lowered = line.lower()
        cells = [cell.strip(" :") for cell in raw.split("\t") if cell.strip(" :")]
        if len(cells) >= 2 and cells[0] in ("GPU0", "GL_RENDERER"):
            key = "gpu" if cells[0] == "GPU0" else "gl_renderer"
            details.setdefault(key, " ".join(cells[1:])[:200])
        if lowered == "graphics feature status" and not features:
            section = "features"
        elif lowered == "problems detected" and not problems:
            section = "problems"
        elif section == "features" and ": " in line:
            name, status = line.split(": ", 1)
            if 0 < len(name) <= 40 and name not in features:
                features[name] = status[:120]
        elif section == "problems" and "\t" not in raw and len(problems) < 40:
            if lowered.startswith(HEADINGS):
                section = None
            else:
                problems.append(line[:240])
        else:
            section = None
    if problems:
        details["problems"] = problems
    return features, details


# Headings after chrome://gpu's Problems Detected.
HEADINGS = (
    "angle features",
    "dawn info",
    "log messages",
    "driver bug workarounds",
    "version information",
    "driver information",
    "compositor information",
    "gpu memory buffers status",
    "display(s) information",
    "video acceleration information",
    "vulkan information",
    "graphics feature status",
)


def frame_stats(intervals):
    """Frame times (ms between frames) as {frames, median_ms, p95_ms, fps}."""
    times = sorted(
        float(t) for t in intervals or () if isinstance(t, (int, float)) and t > 0
    )
    if not times:
        return {"frames": 0}
    p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
    median = statistics.median(times)
    return {
        "frames": len(times),
        "median_ms": round(median, 1),
        "p95_ms": round(p95, 1),
        "fps": round(1000 / median, 1) if median else 0,
    }


def process_memory_mb(root):
    """Memory (PSS, MB) of Steed's process and every engine process it
    started: {"total": ..., "gpu": ..., "renderers": n}."""
    from browser.engine.memory_modes import _process_tree, _pss_kb

    total = gpu = 0
    renderers = 0
    for pid, kind in _process_tree(root):
        kb = _pss_kb(pid)
        total += kb
        if kind == "gpu-process":
            gpu += kb
        elif kind == "renderer":
            renderers += 1
    return {
        "total": round(total / 1024, 1),
        "gpu": round(gpu / 1024, 1),
        "renderers": renderers,
    }


def chromium_flags(phase, extra=""):
    """The QTWEBENGINE_CHROMIUM_FLAGS a phase runs with: muted always; the GPU
    off with --disable-gpu, on as Steed starts (your own flags added)."""
    flags = [
        flag
        for flag in shlex.split(os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""))
        if flag != "--disable-gpu"
    ]
    flags.append("--mute-audio")
    if phase == "off":
        flags.append("--disable-gpu")
    else:
        flags += shlex.split(extra or "")
    return shlex.join(flags)


# ---------- One phase, in its own process ----------


def _wait(app, done, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        value = done()
        if value:
            return value
        time.sleep(0.02)
    return None


def _evaluate(app, page, source, seconds=10):
    from browser import webengine

    answer = []
    webengine.run_in(page, source, answer.append)
    _wait(app, lambda: bool(answer), seconds)
    return answer[0] if answer else None


def _poll(app, page, source, seconds):
    """Evaluate source until it gives something other than null."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = _evaluate(app, page, source, max(1, end - time.monotonic()))
        if value not in (None, "", "null"):
            return value
        _wait(app, lambda: False, 0.2)
    return None


def _open(app, window, url, seconds=30):
    """A new tab of window at url, once loaded (None if it never loads)."""
    from PyQt6.QtCore import QUrl

    tab = window._new_tab(url="about:blank", return_tab=True)
    loaded = []
    tab.loadFinished.connect(loaded.append)
    _wait(app, lambda: not tab.is_loading, 5)
    loaded.clear()
    tab.setUrl(QUrl(url))
    _wait(app, lambda: bool(loaded), seconds)
    return tab


def _write_pages(folder, tabs):
    folder.mkdir(parents=True, exist_ok=True)
    words = " ".join(
        "Glass over words and stripes, moving, so every frame blurs again."
        for _ in range(60)
    )
    (folder / "glass.html").write_text(
        GLASS_PAGE.format(
            blur=GLASS_BLUR, saturate=GLASS_SATURATE, words=words, ms=GLASS_MS
        ),
        encoding="utf-8",
    )
    formats = json.dumps([list(f) for f in VIDEO_FORMATS])
    (folder / "probe.html").write_text(
        PROBE_PAGE.replace("FORMATS", formats), encoding="utf-8"
    )
    pages = []
    for number in range(1, tabs + 1):
        cards = "\n".join(
            f'<div class="card"><h2>Section {i}</h2><p>{words[:600]}</p></div>'
            for i in range(1, 7)
        )
        page = folder / f"tab{number}.html"
        page.write_text(
            TAB_PAGE.format(number=number, hue=number * 47 % 360, cards=cards),
            encoding="utf-8",
        )
        pages.append(page.as_uri())
    return pages


def run_phase(phase, tabs, out):
    """Start Steed (flags and data folder come from the environment), measure,
    write the results to out as JSON, and close."""
    from PyQt6.QtCore import QCoreApplication, Qt
    from PyQt6.QtWidgets import QApplication

    import main as steed_main
    from browser import webengine
    from browser.config import Config

    results = {"phase": phase, "errors": {}}
    steed_main.configure_chromium_flags(Config().get("thin_scrollbars", True))
    webengine.prepare_engine_environment()
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(["steed-gpu-check"])
    app.setQuitOnLastWindowClosed(False)
    from browser.look.lumen import apply_ui_font

    apply_ui_font(app)
    results["platform"] = app.platformName()
    results["versions"] = webengine.versions()
    results["flags"] = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    from browser.window.browser_window import BrowserWindow

    window = BrowserWindow()
    window.resize(*WINDOW_SIZE)
    window.show()
    # In the run's own data folder, which goes with it.
    pages = _write_pages(Config().config_dir / "gpu-check-pages", tabs)
    folder = Path(pages[0][len("file://") :]).parent

    def step(name, measure):
        try:
            results[name] = measure()
        except Exception as error:  # noqa: BLE001 - every part reports alone
            results["errors"][name] = f"{type(error).__name__}: {error}"

    _wait(app, lambda: False, 2)

    def gpu_status():
        tab = _open(app, window, "chrome://gpu")
        text = _poll(
            app,
            tab.page(),
            "(() => { const t = " + DEEP_TEXT + ";"
            " return /Graphics Feature Status/i.test(t) && /Canvas/.test(t)"
            " ? t : null; })()",
            20,
        )
        features, details = feature_status(text or "")
        return {"features": features, **details}

    def video():
        tab = _open(app, window, CODEC_PAGE.as_uri())
        text = _poll(app, tab.page(), "document.getElementById('out').textContent", 10)
        return {"codec_page": text or ""}

    def probe():
        tab = _open(app, window, (folder / "probe.html").as_uri())
        return json.loads(
            _poll(app, tab.page(), "JSON.stringify(window.__probe)", 20) or "{}"
        )

    def glass():
        tab = _open(app, window, (folder / "glass.html").as_uri())
        window._switch_tab(window.tabs.index(tab))
        _wait(app, lambda: False, 0.5)
        _evaluate(app, tab.page(), "run(); true")
        times = _poll(
            app, tab.page(), "JSON.stringify(window.__glass)", GLASS_MS / 1000 + 15
        )
        return frame_stats(json.loads(times or "[]"))

    def memory():
        for tab in list(window.tabs)[1:]:
            window._close_tab(window.tabs.index(tab))
        _wait(app, lambda: False, SETTLE_SECONDS)
        alone = process_memory_mb(os.getpid())
        for url in pages:
            _open(app, window, url)
        _wait(app, lambda: False, SETTLE_SECONDS)
        opened = process_memory_mb(os.getpid())
        return {
            "tabs": len(pages),
            "alone_mb": alone["total"],
            "with_tabs_mb": opened["total"],
            "per_tab_mb": round((opened["total"] - alone["total"]) / len(pages), 1),
            "gpu_process_mb": opened["gpu"],
            "renderers": opened["renderers"],
        }

    step("gpu", gpu_status)
    step("video", video)
    probed = {}
    step("probe", lambda: probed.update(probe()) or probed)
    results["webgl"] = probed.get("webgl")
    results["webgpu"] = probed.get("webgpu")
    if isinstance(results.get("video"), dict):
        results["video"]["decoding"] = probed.get("video", {})
    results.pop("probe", None)
    step("glass", glass)
    step("memory", memory)
    Path(out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    window.quit_steed()
    _wait(app, lambda: False, 1)
    from PyQt6.QtCore import QEvent

    from browser.engine.qt_cleanup import release_leftovers

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    release_leftovers(app)
    return 0


# ---------- The report ----------


def _cell(value, width):
    text = "-" if value in (None, "") else str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def _video_cell(decoding):
    if not isinstance(decoding, dict) or "supported" not in decoding:
        return (decoding or {}).get("error", "-") if decoding else "-"
    if not decoding["supported"]:
        return "not supported"
    words = ["smooth" if decoding.get("smooth") else "not smooth"]
    words.append("hardware" if decoding.get("power_efficient") else "software")
    return ", ".join(words)


def _webgpu_cell(found):
    if not isinstance(found, dict):
        return "-"
    if not found.get("available"):
        return "no (" + str(found.get("why", "?")) + ")"
    name = " ".join(
        str(found.get(key, "")) for key in ("vendor", "architecture", "description")
    ).strip()
    return (
        "yes"
        + (f": {name}" if name else "")
        + (" (fallback)" if found.get("fallback") else "")
    )


def report(results):
    """The phases side by side, as text."""
    phases = [p for p in PHASES if p in results]
    width = 44
    head = f"{'':28}" + "".join(f"{'GPU ' + p:{width}}" for p in phases)
    lines = ["Steed GPU check", head]

    def row(label, values):
        lines.append(
            f"{_cell(label, 27):28}"
            + "".join(f"{_cell(v, width - 2):{width}}" for v in values)
        )

    first = results[phases[0]] if phases else {}
    versions = first.get("versions") or {}
    if versions:
        lines.insert(
            1,
            f"Qt WebEngine {versions.get('qt', '?')}, Chromium "
            f"{versions.get('chromium', '?')}, on {first.get('platform', '?')}",
        )
    get = lambda p, *keys: _dig(results.get(p), keys)  # noqa: E731
    lines.append("What the engine accelerates (chrome://gpu)")
    names = []
    for p in phases:
        for name in get(p, "gpu", "features") or {}:
            if name not in names:
                names.append(name)
    for name in names:
        row("  " + name, [get(p, "gpu", "features", name) for p in phases])
    row("  GPU", [get(p, "gpu", "gpu") for p in phases])
    row("  GL renderer", [get(p, "gpu", "gl_renderer") for p in phases])
    row(
        "  problems it lists",
        [
            len(get(p, "gpu", "problems") or []) if get(p, "gpu") else None
            for p in phases
        ],
    )
    lines.append("Video at 1080p (mediaCapabilities)")
    for name, _type in VIDEO_FORMATS:
        row(
            "  " + name,
            [_video_cell(get(p, "video", "decoding", name)) for p in phases],
        )
    codecs = [
        sum(
            "YES" in line or "probably" in line or "maybe" in line
            for line in (get(p, "video", "codec_page") or "").splitlines()
        )
        for p in phases
    ]
    row("  codec_test.html: playable", [f"{n} of its checks" for n in codecs])
    lines.append("WebGPU and WebGL")
    row("  WebGPU", [_webgpu_cell(get(p, "webgpu")) for p in phases])
    row("  WebGL renderer", [get(p, "webgl") for p in phases])
    lines.append(f"Glass blur ({GLASS_BLUR}) moving for {GLASS_MS // 1000} s")
    row(
        "  median / slowest 5%",
        [
            (
                f"{get(p, 'glass', 'median_ms')} ms / {get(p, 'glass', 'p95_ms')} ms"
                f" ({get(p, 'glass', 'fps')} fps)"
            )
            if get(p, "glass", "frames")
            else "-"
            for p in phases
        ],
    )
    lines.append("Memory")
    row("  per tab", [_mb(get(p, "memory", "per_tab_mb")) for p in phases])
    row("  one window alone", [_mb(get(p, "memory", "alone_mb")) for p in phases])
    row("  GPU process", [_mb(get(p, "memory", "gpu_process_mb")) for p in phases])
    for p in phases:
        for name, error in (get(p, "errors") or {}).items():
            lines.append(f"GPU {p}: {name} failed: {error}")
        if get(p, "failed"):
            lines.append(f"GPU {p}: {get(p, 'failed')}")
    return "\n".join(lines)


def _mb(value):
    return f"{value} MB" if isinstance(value, (int, float)) else "-"


def _dig(value, keys):
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


# ---------- Both phases ----------


def run_both(only, tabs, flags, timeout=PHASE_SECONDS):
    """Each phase in its own process and data folder; their results by phase."""
    results = {}
    for phase in PHASES if only == "both" else (only,):
        with tempfile.TemporaryDirectory(prefix=f"steed-gpu-{phase}-") as home:
            out = Path(home) / "results.json"
            environment = {
                **os.environ,
                "STEED_DATA_DIR": str(Path(home) / "data"),
                "QTWEBENGINE_CHROMIUM_FLAGS": chromium_flags(phase, flags),
                "STEED_NO_TIPS": "1",
                "STEED_NO_DESKTOP_NOTIFICATIONS": "1",
                # Never your desktop's keyring (the password vault's key).
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/steed-gpu-check",
            }
            command = [
                sys.executable,
                "-m",
                "browser.gpu_check",
                "--phase",
                phase,
                "--tabs",
                str(tabs),
                "--out",
                str(out),
            ]
            print(f"GPU {phase}: starting Steed…", file=sys.stderr, flush=True)
            try:
                finished = subprocess.run(
                    command,
                    cwd=ROOT,
                    env=environment,
                    timeout=timeout,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                results[phase] = {"failed": f"no answer in {timeout} s"}
                continue
            if out.exists():
                results[phase] = json.loads(out.read_text(encoding="utf-8"))
            else:
                tail = (finished.stderr or "").strip().splitlines()[-3:]
                results[phase] = {
                    "failed": f"exit {finished.returncode}: " + " | ".join(tail)
                }
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m browser.gpu_check",
        description="Steed with the GPU on against off, on your own desktop.",
    )
    parser.add_argument("--only", choices=("both", *PHASES), default="both")
    parser.add_argument("--tabs", type=int, default=6, help="tabs for memory")
    parser.add_argument(
        "--flags", default="", help="Chromium flags of your own for the GPU-on run"
    )
    parser.add_argument("--json", help="also save the results here")
    parser.add_argument("--phase", choices=PHASES, help=argparse.SUPPRESS)
    parser.add_argument("--out", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    tabs = max(1, min(args.tabs, 30))
    if args.phase:
        return run_phase(args.phase, tabs, args.out)
    results = run_both(args.only, tabs, args.flags)
    print(report(results))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0 if all("failed" not in r for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
