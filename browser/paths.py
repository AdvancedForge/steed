"""Where Steed's own files are in this checkout, named in one place.

Every path the code builds to a file it ships (pages, assets, vendored data,
recipes, the agent adapter, the launcher) starts here, so moving a folder means
changing this module only; test_paths checks that each one exists.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The folders that hold Steed's Python, from ROOT: translation extraction and
# the tests that read every module walk these.
PACKAGES = ("browser",)
LAUNCHER = ROOT / "steed"
AGENT_MCP = ROOT / "agent_mcp.py"
WEB = ROOT / "browser/web"
ASSETS = ROOT / "browser/assets"
FONTS = ASSETS / "fonts"
DATA = ROOT / "browser/data"
RECIPES = ROOT / "browser/agents/connectors/recipes"
DICTATION_WORKER = ROOT / "browser/dictation/dictation_worker.py"
WORKER_LOCK = ROOT / "browser/agents/workers/worker_bundle.lock.json"
AGENT_GUIDE = ROOT / "browser/agents/guide/agent-guide.md"
