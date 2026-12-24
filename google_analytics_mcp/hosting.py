"""Local-Only / Intranet (LAN) hosting configuration & auth helpers for Roshi's Google Analytics MCP.

Security contract:
  - Defaults strictly to `local_only` (`127.0.0.1`).
  - Opt-in `intranet` (`0.0.0.0`) enforces a `rsh_...` Bearer token persisted at `<state_dir>/hosting.json`
    (`0o600` on POSIX, atomic write) + HMAC `roshi_lan_session` cookie pairing via `lan_share.py`.
  - Routine status outputs NEVER return the raw `bearer_token` — only `token_configured` and masked `token_preview`.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, SERVICE_ID, SERVICE_NAME
from .config import atomic_write_text, get_default_config_dir, get_default_port, mask_secret
from .lan_share import _detect_lan_ipv4s, verify_bearer_or_cookie
from .roshi_ecosystem import register_with_server_manager

TOKEN_ENV_VAR = "GA_MCP_TOKEN"
_LOCK = threading.Lock()


def hosting_config_path(state_dir: Path | None = None) -> Path:
    base = (state_dir or get_default_config_dir()).expanduser().resolve()
    return base / "hosting.json"


def generate_bearer_token() -> str:
    return f"rsh_{secrets.token_urlsafe(24)}"


def is_loopback_address(ip: str | None) -> bool:
    raw = (ip or "").strip()
    if not raw:
        return False
    if raw.lower() == "localhost":
        return True
    if raw.startswith("::ffff:"):
        raw = raw[len("::ffff:") :]
    if "%" in raw:
        raw = raw.split("%", 1)[0]
    try:
        return ipaddress.ip_address(raw).is_loopback
    except ValueError:
        return False


def is_loopback_request(client_ip: str | None, headers: Any = None) -> bool:
    """Return True only when both TCP peer and forwarded client headers (if present) are loopback."""
    if not is_loopback_address(client_ip):
        return False
    if headers is not None:
        try:
            xff = str(headers.get("X-Forwarded-For") or "").strip()
            xri = str(headers.get("X-Real-IP") or "").strip()
        except Exception:
            xff, xri = "", ""
        if xff and not is_loopback_address(xff.split(",", 1)[0].strip()):
            return False
        if xri and not is_loopback_address(xri):
            return False
    return True


def _default_config() -> dict[str, Any]:
    return {
        "mode": "local_only",
        "require_auth": True,
        "bearer_token": "",
        "server_manager_synced": False,
        "updated_at": "",
    }


def load_hosting_config(state_dir: Path | None = None) -> dict[str, Any]:
    path = hosting_config_path(state_dir)
    with _LOCK:
        if not path.is_file():
            return _default_config()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg = _default_config()
                cfg.update(raw)
                return cfg
        except Exception:
            pass
    return _default_config()


def save_hosting_config(cfg: dict[str, Any], state_dir: Path | None = None) -> dict[str, Any]:
    path = hosting_config_path(state_dir)
    merged = _default_config()
    merged.update(cfg)
    merged["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    with _LOCK:
        atomic_write_text(path, json.dumps(merged, indent=2) + "\n", private=True)
    return merged


def get_active_token(state_dir: Path | None = None) -> str:
    cfg = load_hosting_config(state_dir)
    return str(os.environ.get(TOKEN_ENV_VAR) or cfg.get("bearer_token") or "").strip()


def get_hosting_status(state_dir: Path | None = None, *, port: int | None = None) -> dict[str, Any]:
    use_port = int(port or get_default_port() or DEFAULT_DASHBOARD_PORT)
    cfg = load_hosting_config(state_dir)
    mode = "intranet" if cfg.get("mode") == "intranet" else "local_only"
    token = get_active_token(state_dir)
    bind_host = "0.0.0.0" if mode == "intranet" else "127.0.0.1"
    return {
        "service_id": SERVICE_ID,
        "service_name": SERVICE_NAME,
        "mode": mode,
        "bind_host": bind_host,
        "port": use_port,
        "canonical_hostname": CANONICAL_HOSTNAME,
        "canonical_url": CANONICAL_URL,
        "require_auth": bool(cfg.get("require_auth", True)),
        "token_configured": bool(token),
        "token_preview": mask_secret(token),
        "lan_ips": _detect_lan_ipv4s() if mode == "intranet" else [],
        "updated_at": cfg.get("updated_at", ""),
    }


def enable_intranet(
    state_dir: Path | None = None,
    *,
    require_auth: bool = True,
    port: int | None = None,
) -> dict[str, Any]:
    use_port = int(port or get_default_port() or DEFAULT_DASHBOARD_PORT)
    cfg = load_hosting_config(state_dir)
    token = str(cfg.get("bearer_token") or "").strip()
    if require_auth and not token:
        token = generate_bearer_token()
    cfg["mode"] = "intranet"
    cfg["require_auth"] = bool(require_auth)
    cfg["bearer_token"] = token
    sm = register_with_server_manager(port=use_port, expected_exposure="intranet")
    cfg["server_manager_synced"] = bool(sm.get("registered"))
    save_hosting_config(cfg, state_dir)
    return get_hosting_status(state_dir, port=use_port)


def disable_intranet(state_dir: Path | None = None, *, port: int | None = None) -> dict[str, Any]:
    use_port = int(port or get_default_port() or DEFAULT_DASHBOARD_PORT)
    cfg = load_hosting_config(state_dir)
    cfg["mode"] = "local_only"
    sm = register_with_server_manager(port=use_port, expected_exposure="local_only")
    cfg["server_manager_synced"] = bool(sm.get("registered"))
    save_hosting_config(cfg, state_dir)
    return get_hosting_status(state_dir, port=use_port)


def rotate_token(state_dir: Path | None = None, *, port: int | None = None) -> dict[str, Any]:
    use_port = int(port or get_default_port() or DEFAULT_DASHBOARD_PORT)
    cfg = load_hosting_config(state_dir)
    cfg["bearer_token"] = generate_bearer_token()
    save_hosting_config(cfg, state_dir)
    return get_hosting_status(state_dir, port=use_port)


def authorize_request(client_ip: str | None, headers: Any, state_dir: Path | None = None) -> tuple[bool, str]:
    cfg = load_hosting_config(state_dir)
    mode = "intranet" if cfg.get("mode") == "intranet" else "local_only"
    if is_loopback_request(client_ip, headers):
        return True, "loopback"
    if mode != "intranet":
        return False, "LAN access denied: service is in local_only mode."
    if not cfg.get("require_auth", True):
        return True, "intranet_open"
    expected = get_active_token(state_dir)
    if not expected:
        return False, "Intranet Bearer token not configured."
    if verify_bearer_or_cookie(headers, expected):
        return True, "bearer_or_cookie"
    return False, "Missing or invalid Bearer token / LAN session cookie."
