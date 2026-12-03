"""The GPU check (browser/gpu_check.py): its reading of chrome://gpu, its
report, and a GPU-off run offscreen (the GPU-on run is for your own desktop)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from browser import gpu_check

GPU_PAGE = "\n".join(
    [
        "Graphics Feature Status",
        "Canvas: Hardware accelerated",
        "Compositing: Hardware accelerated",
        "Video Decode: Hardware accelerated",
        "WebGPU: Disabled",
        "Version Information",
        "Data exported :\t2026-12-03T05:08:27.432Z",
        "Driver Information",
        "GPU0 :\tVENDOR= 0x8086, DEVICE=0x46a6 *ACTIVE*",
        "GL_RENDERER :\tMesa Intel(R) Xe Graphics (ADL GT2)",
        "Problems Detected",
        "WebGPU has been disabled via blocklist or the command line. Disabled"
        " Features: webgpu",
        "ANGLE Features",
        "Graphics Feature Status for Hardware GPU",
        "Canvas: Software only. Hardware acceleration disabled",
    ]
)


class GpuCheckTests(unittest.TestCase):
    def test_chrome_gpu_reads_as_the_features_in_use(self):
        features, details = gpu_check.feature_status(GPU_PAGE)
        # The first list only: the one "for Hardware GPU" follows a fallback.
        self.assertEqual(
            features,
            {
                "Canvas": "Hardware accelerated",
                "Compositing": "Hardware accelerated",
                "Video Decode": "Hardware accelerated",
                "WebGPU": "Disabled",
            },
        )
        self.assertEqual(details["gpu"], "VENDOR= 0x8086, DEVICE=0x46a6 *ACTIVE*")
        self.assertEqual(details["gl_renderer"], "Mesa Intel(R) Xe Graphics (ADL GT2)")
        self.assertEqual(len(details["problems"]), 1)
        self.assertEqual(gpu_check.feature_status(""), ({}, {}))

    def test_frame_times_give_the_median_and_the_slowest(self):
        stats = gpu_check.frame_stats([16.7] * 95 + [50.0] * 5 + [-1, "x"])
        self.assertEqual(stats["frames"], 100)
        self.assertEqual(stats["median_ms"], 16.7)
        self.assertEqual(stats["p95_ms"], 50.0)
        self.assertEqual(stats["fps"], 59.9)
        self.assertEqual(gpu_check.frame_stats([]), {"frames": 0})

    def test_each_run_is_muted_and_only_the_off_run_turns_the_gpu_off(self):
        with patch.dict(
            os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu --foo"}
        ):
            on = gpu_check.chromium_flags("on", "--enable-unsafe-webgpu")
            off = gpu_check.chromium_flags("off", "--enable-unsafe-webgpu")
        self.assertEqual(
            on.split(), ["--foo", "--mute-audio", "--enable-unsafe-webgpu"]
        )
        self.assertEqual(off.split(), ["--foo", "--mute-audio", "--disable-gpu"])

    def test_the_report_puts_the_runs_side_by_side(self):
        on = {
            "versions": {"qt": "6.11.2", "chromium": "140"},
            "platform": "wayland",
            "gpu": {"features": {"Canvas": "Hardware accelerated"}},
            "video": {
                "decoding": {
                    "H.264": {
                        "supported": True,
                        "smooth": True,
                        "power_efficient": True,
                    }
                }
            },
            "webgpu": {"available": True, "vendor": "intel", "architecture": "xe"},
            "glass": {"frames": 180, "median_ms": 16.7, "p95_ms": 18.0, "fps": 59.9},
            "memory": {"per_tab_mb": 31.5, "alone_mb": 400, "gpu_process_mb": 120},
            "errors": {"probe": "TimeoutError: slow"},
        }
        text = gpu_check.report({"on": on, "off": {"failed": "exit 1: no display"}})
        self.assertIn("Qt WebEngine 6.11.2, Chromium 140, on wayland", text)
        self.assertIn("GPU on", text)
        self.assertIn("GPU off", text)
        canvas = next(line for line in text.splitlines() if "Canvas" in line)
        self.assertIn("Hardware accelerated", canvas)
        self.assertIn("smooth, hardware", text)
        self.assertIn("yes: intel xe", text)
        self.assertIn("16.7 ms / 18.0 ms (59.9 fps)", text)
        self.assertIn("31.5 MB", text)
        self.assertIn("GPU on: probe failed: TimeoutError: slow", text)
        self.assertIn("GPU off: exit 1: no display", text)

    def test_a_run_with_the_gpu_off_reports_every_part_offscreen(self):
        # Offscreen whatever the shell says: never a window on your display.
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}),
        ):
            out = Path(folder) / "gpu.json"
            gpu_check.main(["--only", "off", "--tabs", "2", "--json", str(out)])
            results = json.loads(out.read_text())["off"]
        self.assertNotIn("failed", results)
        self.assertEqual(results["errors"], {})
        self.assertIn("--mute-audio", results["flags"])
        self.assertEqual(results["platform"], "offscreen")
        self.assertTrue(
            results["gpu"]["features"]["Compositing"].startswith("Software")
        )
        self.assertIn("canPlayType:", results["video"]["codec_page"])
        self.assertIn("H.264", results["video"]["decoding"])
        self.assertIn("available", results["webgpu"])
        self.assertGreater(results["glass"]["frames"], 10)
        self.assertEqual(results["memory"]["tabs"], 2)
        self.assertIsInstance(results["memory"]["per_tab_mb"], float)


if __name__ == "__main__":
    unittest.main()
