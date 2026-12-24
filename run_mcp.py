"""Direct MCP server entrypoint for Roshi's Google Analytics MCP."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from google_analytics_mcp.server import main

if __name__ == "__main__":
    raise SystemExit(main())
