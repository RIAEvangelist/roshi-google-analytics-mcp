"""Roshi's Google Analytics MCP — Local-First GA4 Admin/Data API, Measurement Protocol v2, Tag Auditor & FTS5 Vault."""

from __future__ import annotations

__version__ = "0.1.0"
PLUGIN_ID = "roshi-google-analytics-mcp"
SERVICE_ID = "roshi-google-analytics-mcp"
DISPLAY_NAME = "Roshi's Google Analytics MCP"
SERVICE_NAME = "Roshi's Google Analytics MCP"
CANONICAL_HOSTNAME = "roshi.analytics.local"
CANONICAL_URL = f"https://{CANONICAL_HOSTNAME}/"
DEFAULT_DASHBOARD_PORT = 8827

__all__ = [
    "__version__",
    "PLUGIN_ID",
    "SERVICE_ID",
    "DISPLAY_NAME",
    "SERVICE_NAME",
    "CANONICAL_HOSTNAME",
    "CANONICAL_URL",
    "DEFAULT_DASHBOARD_PORT",
]
