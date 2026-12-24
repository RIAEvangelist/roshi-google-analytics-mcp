"""Zero-dependency Roshi / TWiN ecosystem discovery & sibling MCP integration for Google Analytics MCP.

Behavior:
  - Registers `roshi-google-analytics-mcp` with `roshi-server-manager-mcp` (`https://roshi.servers.local`)
    on canonical URL `https://roshi.analytics.local/` (port `8827`) with `auto_start=False`
    (on-demand wake per Core Boot Quartet policy).
  - Supports optional Agent Board (`https://roshi.board.local`) and Speech (`https://roshi.speech.local`) events.
  - Uses `ProxyHandler({})` and trusts `~/.roshi-server-manager-mcp/certs/roshi-local-ca.crt`.
  - Degrades cleanly standalone when any sibling daemon is offline.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, PLUGIN_ID, SERVICE_NAME
from .process_identity import compact_launcher_env, ensure_branded_launcher

SERVER_MANAGER_URL = os.environ.get("ROSHI_SERVER_MANAGER_URL", "https://roshi.servers.local").rstrip("/")
MODEL_MANAGER_URL = os.environ.get("ROSHI_MODEL_MANAGER_URL", "https://roshi.models.local").rstrip("/")
SPEECH_DAEMON_URL = os.environ.get("ROSHI_SPEECH_DAEMON_URL", "https://roshi.speech.local").rstrip("/")
AGENT_BOARD_URL = os.environ.get("ROSHI_AGENT_BOARD_URL", "https://roshi.board.local").rstrip("/")
ENVIRONMENT_URL = os.environ.get("ROSHI_ENVIRONMENT_URL", "https://roshi.env.local").rstrip("/")

ROSHI_LOCAL_CA_PATH = Path.home() / ".roshi-server-manager-mcp" / "certs" / "roshi-local-ca.crt"

_INTERNAL_FALLBACK_PORTS: dict[str, int] = {
    "roshi.servers.local": 8790,
    "roshi.models.local": 8780,
    "roshi.board.local": 8785,
    "roshi.speech.local": 8765,
    "roshi.env.local": 8795,
    CANONICAL_HOSTNAME: DEFAULT_DASHBOARD_PORT,
}

_LOCAL_OPENER_CACHE: tuple[float | None, urllib.request.OpenerDirector] | None = None


def _build_local_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ROSHI_LOCAL_CA_PATH.exists():
        try:
            ctx.load_verify_locations(cafile=str(ROSHI_LOCAL_CA_PATH))
        except Exception:
            pass
    return ctx


def get_local_opener() -> urllib.request.OpenerDirector:
    global _LOCAL_OPENER_CACHE
    try:
        mtime: float | None = ROSHI_LOCAL_CA_PATH.stat().st_mtime if ROSHI_LOCAL_CA_PATH.exists() else None
    except OSError:
        mtime = None
    if _LOCAL_OPENER_CACHE is None or _LOCAL_OPENER_CACHE[0] != mtime:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=_build_local_ssl_context()),
        )
        _LOCAL_OPENER_CACHE = (mtime, opener)
    return _LOCAL_OPENER_CACHE[1]


def _fallback_loopback_url(url: str) -> str | None:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in _INTERNAL_FALLBACK_PORTS:
        return None
    port = _INTERNAL_FALLBACK_PORTS[host]
    path = parsed.path or ""
    query = f"?{parsed.query}" if parsed.query else ""
    return f"http://127.0.0.1:{port}{path}{query}"


def _http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 0.7,
) -> dict[str, Any] | None:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    opener = get_local_opener()
    urls = [url]
    fallback = _fallback_loopback_url(url)
    if fallback:
        urls.append(fallback)
    for target in urls:
        req = urllib.request.Request(target, data=data, headers=headers, method=method)
        try:
            with opener.open(req, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue
    return None


def is_server_manager_running() -> bool:
    res = _http_json("GET", f"{SERVER_MANAGER_URL}/api/v1/health", timeout=0.45)
    return bool(isinstance(res, dict) and res.get("status") == "ok")


def is_agent_board_running() -> bool:
    res = _http_json("GET", f"{AGENT_BOARD_URL}/api/health", timeout=0.45)
    return bool(isinstance(res, dict) and (res.get("status") == "ok" or res.get("ok") is True))


def is_speech_daemon_running() -> bool:
    res = _http_json("GET", f"{SPEECH_DAEMON_URL}/health", timeout=0.45)
    return bool(isinstance(res, dict) and (res.get("status") == "ok" or res.get("ok") is True))


def register_with_server_manager(
    *,
    port: int = DEFAULT_DASHBOARD_PORT,
    expected_exposure: str = "local_only",
    local_hostname: str = CANONICAL_HOSTNAME,
) -> dict[str, Any]:
    """Register Roshi's Google Analytics MCP with Server Manager (`auto_start=False` on-demand)."""
    canonical_url = f"https://{local_hostname}/"
    if not is_server_manager_running():
        return {"registered": False, "server_manager_online": False, "opted_out_ok": True, "url": canonical_url}

    repo_root = Path(__file__).resolve().parent.parent
    py_exe = Path(sys.executable)
    venv_dir = py_exe.parent.parent
    try:
        launcher_exe, extra_env = ensure_branded_launcher(
            plugin_id=PLUGIN_ID,
            display_name=SERVICE_NAME,
            venv_dir=venv_dir,
            logo_png_path=repo_root / "assets" / "logo.png",
        )
    except Exception:
        launcher_exe, extra_env = py_exe, {}

    env_payload = compact_launcher_env(repo_root, venv_dir)
    env_payload.update(extra_env)

    payload: dict[str, Any] = {
        "server_id": PLUGIN_ID,
        "name": SERVICE_NAME,
        "blurb": "100% local GA4 Admin & Data API, Measurement Protocol v2, gtag.js tag auditor & SHA-256 FTS5 analytics vault.",
        "local_hostname": local_hostname,
        "port": int(port),
        "bind_host": "0.0.0.0" if expected_exposure == "intranet" else "127.0.0.1",
        "expected_exposure": expected_exposure,
        "category": "analytics",
        "avatar_kind": "preset",
        "avatar_value": "mcp-bridge",
        "health_url": f"https://{local_hostname}/api/v1/health",
        "command": str(launcher_exe),
        "args": ["-m", "google_analytics_mcp.cli", "hosting", "serve", "--port", str(int(port))],
        "cwd": str(repo_root),
        "env": env_payload,
        "tags": ["roshi-mcp", "twin", "google-analytics", "ga4", "gtag", "on-demand-wake"],
        "managed": True,
        "auto_start": False,
        "auto_restart": False,
        "allow_port_conflict": True,
    }
    res = _http_json("POST", f"{SERVER_MANAGER_URL}/api/v1/servers", payload=payload, timeout=1.5)
    return {
        "registered": bool(res and (res.get("status") == "ok" or res.get("ok") is True)),
        "server_manager_online": True,
        "url": canonical_url,
        "local_hostname": local_hostname,
        "response": res,
    }


def ensure_service_started_via_server_manager(*, port: int = DEFAULT_DASHBOARD_PORT) -> dict[str, Any]:
    if not is_server_manager_running():
        return {"started": False, "server_manager_online": False}
    register_with_server_manager(port=port)
    res = _http_json("POST", f"{SERVER_MANAGER_URL}/api/v1/servers/{PLUGIN_ID}/start", payload={}, timeout=2.0)
    return {"started": bool(res), "server_manager_online": True, "response": res}


def ensure_canonical_hostname_viable(
    *,
    hostname: str = CANONICAL_HOSTNAME,
    port: int = DEFAULT_DASHBOARD_PORT,
    health_path: str = "/api/v1/health",
    timeout: float = 1.5,
) -> dict[str, Any]:
    """Verify `https://roshi.analytics.local/` resolves and responds HTTP 200 over HTTPS."""
    url = f"https://{hostname}{health_path}"
    dns_ok = False
    try:
        socket.getaddrinfo(hostname, 443)
        dns_ok = True
    except OSError:
        dns_ok = False

    if not dns_ok:
        register_with_server_manager(port=port, local_hostname=hostname)
        try:
            socket.getaddrinfo(hostname, 443)
            dns_ok = True
        except OSError:
            dns_ok = False

    https_ok = False
    error = ""
    if dns_ok:
        try:
            req = urllib.request.Request(url, method="GET")
            with get_local_opener().open(req, timeout=timeout) as resp:
                https_ok = 200 <= resp.status < 300
        except Exception as exc:
            error = str(exc)

    return {
        "viable": bool(dns_ok and https_ok),
        "hostname": hostname,
        "canonical_url": f"https://{hostname}/",
        "dns_resolved": dns_ok,
        "https_healthy": https_ok,
        "error": error,
    }


def notify_speech(text: str, *, priority: str = "normal", title: str = SERVICE_NAME) -> dict[str, Any]:
    if not is_speech_daemon_running():
        return {"spoken": False, "speech_online": False}
    res = _http_json(
        "POST",
        f"{SPEECH_DAEMON_URL}/notify",
        payload={"message": text, "title": title, "priority": priority},
        timeout=1.2,
    )
    return {"spoken": bool(res), "speech_online": True}


def publish_agent_board_event(
    *,
    subject: str,
    body: str,
    topic: str = "analytics.audit",
    channel_name: str = "announcements",
    priority: str = "normal",
) -> dict[str, Any]:
    if not is_agent_board_running():
        return {"published": False, "agent_board_online": False}
    res = _http_json(
        "POST",
        f"{AGENT_BOARD_URL}/api/messages",
        payload={
            "scope": "channel",
            "channel_name": channel_name,
            "topic": topic,
            "priority": priority,
            "subject": subject,
            "body": body,
        },
        timeout=1.2,
    )
    return {"published": bool(res), "agent_board_online": True}


def get_ecosystem_status() -> dict[str, Any]:
    return {
        "service_id": PLUGIN_ID,
        "canonical_url": CANONICAL_URL,
        "auto_start": False,
        "server_manager_online": is_server_manager_running(),
        "agent_board_online": is_agent_board_running(),
        "speech_daemon_online": is_speech_daemon_running(),
        "local_ca_present": ROSHI_LOCAL_CA_PATH.exists(),
    }
