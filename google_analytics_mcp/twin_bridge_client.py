"""Optional/lazy TWiN's Bridge helper for Google Analytics Web (`analytics.google.com`).

Design & Focus-Safety Rules:
  - Queries Roshi Server Manager's TWiN's Bridge endpoint silently via `ProxyHandler({})`.
  - NEVER launches or focuses any Chrome/Edge OS window automatically.
  - Respects `TwinBridgeInstalledButUnavailableError` so if TWiN's Bridge is installed for a
    browser profile but paused/closed, callers never fall back to CDP prompts.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from .config import GA_WEB_URL, get_shared_dir


class TwinBridgeUnavailableError(RuntimeError):
    """Raised when TWiN's Bridge is not installed or Server Manager is offline."""


class TwinBridgeInstalledButUnavailableError(PermissionError):
    """Raised when TWiN's Bridge is installed for the target profile but currently paused/closed."""


def _load_bridge_auth() -> tuple[int, str]:
    auth_path = get_shared_dir() / "twin_bridge_auth.json"
    if auth_path.is_file():
        try:
            raw = json.loads(auth_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return int(raw.get("port") or 8790), str(raw.get("token") or "")
        except Exception:
            pass
    return 8790, ""


def _loopback_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_analytics_bridge_status(
    *,
    browser_id: str | None = None,
    profile_directory: str | None = None,
    account_hint: str | None = None,
    timeout: float = 0.8,
) -> dict[str, Any]:
    """Inspect TWiN's Bridge status cleanly without launching or focusing any browser window."""
    port, _ = _load_bridge_auth()
    params: dict[str, str] = {"mcp_id": "roshi-google-analytics-mcp"}
    if browser_id:
        params["browser"] = browser_id
    if profile_directory:
        params["profile_directory"] = profile_directory
    if account_hint:
        params["account_hint"] = account_hint
    qs = urllib.parse.urlencode(params)
    url = f"http://127.0.0.1:{port}/api/v1/twin-bridge/status?{qs}"
    req = urllib.request.Request(url, method="GET")
    try:
        with _loopback_opener().open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {
        "server_manager_online": False,
        "extension_installed": False,
        "connected": False,
        "session_count": 0,
        "active_session_count": 0,
        "sessions": [],
        "target_url": GA_WEB_URL,
    }


def check_bridge_session(
    *,
    browser_id: str | None = None,
    profile_directory: str | None = None,
    account_hint: str | None = None,
) -> dict[str, Any]:
    """Check whether an active TWiN's Bridge session is ready for `analytics.google.com`.

    Returns a structured status dict with actionable `next_steps` if unavailable, and never
    steals OS window focus.
    """
    st = get_analytics_bridge_status(
        browser_id=browser_id,
        profile_directory=profile_directory,
        account_hint=account_hint,
    )
    if not st.get("server_manager_online"):
        return {
            "status": "bridge_unavailable",
            "connected": False,
            "bridge": st,
            "next_steps": [
                "Use a Google Analytics Service Account JSON or OAuth 2.0 refresh token via `manage_accounts` (recommended for headless GA4 Admin/Data API).",
                "Or ensure `roshi-server-manager-mcp` is running and TWiN's Bridge is connected in Chrome.",
            ],
        }
    if st.get("extension_installed") and not st.get("connected"):
        return {
            "status": "bridge_paused_or_closed",
            "connected": False,
            "bridge": st,
            "error_type": "TwinBridgeInstalledButUnavailableError",
            "next_steps": [
                "TWiN's Bridge is installed for your Chrome profile but currently closed or paused.",
                "Open or unpause that Chrome profile and sign into https://analytics.google.com/ manually, then retry.",
            ],
        }
    if not st.get("connected"):
        return {
            "status": "bridge_not_connected",
            "connected": False,
            "bridge": st,
            "next_steps": [
                "Connect a GA4 Service Account or OAuth credential via `manage_accounts`, or install TWiN's Bridge in Chrome.",
            ],
        }
    return {
        "status": "connected",
        "connected": True,
        "bridge": st,
        "target_url": GA_WEB_URL,
    }
