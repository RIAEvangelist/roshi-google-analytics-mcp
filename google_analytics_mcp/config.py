"""Configuration and unified OS-native TWiN/Roshi storage paths for Google Analytics MCP.

Storage Standard (`TWiN/Roshi-MCP`):
  - Windows: `%LOCALAPPDATA%\\TWiN\\Roshi-MCP\\google-analytics\\` (`state/`, `vault/`, `exports/`, `logs/`)
  - macOS:   `~/Library/Application Support/TWiN/Roshi-MCP/google-analytics/`
  - Linux:   `${XDG_DATA_HOME:-~/.local/share}/TWiN/Roshi-MCP/google-analytics/`
  - Shared:  `<root>/shared/` (`privacy_patterns.json`, `twin_bridge_auth.json`)
  - Overridable via `TWIN_ROSHI_HOME` or `ROSHI_GOOGLE_ANALYTICS_HOME`.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from . import CANONICAL_HOSTNAME, DEFAULT_DASHBOARD_PORT

GA4_ADMIN_BASE = "https://analyticsadmin.googleapis.com/v1beta"
GA4_DATA_BASE = "https://analyticsdata.googleapis.com/v1beta"
GA4_MP_COLLECT_URL = "https://www.google-analytics.com/mp/collect"
GA4_MP_DEBUG_URL = "https://www.google-analytics.com/debug/mp/collect"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GA_WEB_URL = "https://analytics.google.com/analytics/web/"


def get_twin_roshi_root() -> Path:
    """Return the unified OS-native TWiN/Roshi-MCP shared storage root."""
    override = os.environ.get("TWIN_ROSHI_HOME", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(local_app) / "TWiN" / "Roshi-MCP").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "TWiN" / "Roshi-MCP").resolve()
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(xdg) / "TWiN" / "Roshi-MCP").resolve()


def get_shared_dir() -> Path:
    """Return `<TWiN/Roshi-MCP>/shared/` for cross-MCP shared configs and patterns."""
    return get_twin_roshi_root() / "shared"


def get_service_root() -> Path:
    """Return the isolated Google Analytics service root under `<TWiN/Roshi-MCP>/google-analytics/`."""
    override = os.environ.get("ROSHI_GOOGLE_ANALYTICS_HOME", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_twin_roshi_root() / "google-analytics"


def get_default_config_dir() -> Path:
    override = os.environ.get("GA_MCP_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_service_root() / "state"


def get_default_vault_dir() -> Path:
    override = os.environ.get("GA_MCP_VAULT_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_service_root() / "vault"


def get_default_exports_dir() -> Path:
    override = os.environ.get("GA_MCP_EXPORTS_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_service_root() / "exports"


def get_default_logs_dir() -> Path:
    override = os.environ.get("GA_MCP_LOGS_DIR", "").strip()
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return get_service_root() / "logs"


def get_default_port() -> int:
    raw = os.environ.get("GA_MCP_PORT", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_DASHBOARD_PORT


DEFAULT_HOSTNAME = CANONICAL_HOSTNAME


def ensure_private_dir(path: Path) -> Path:
    """Create directory if needed and tighten permissions on POSIX (`0o700`)."""
    resolved = Path(path).expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(resolved, 0o700)
        except OSError:
            pass
    return resolved


def tighten_file_permissions(path: Path) -> None:
    """Restrict file permissions to owner-only (`0o600`) on POSIX."""
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def atomic_write_text(path: Path, content: str, *, private: bool = True) -> Path:
    """Atomically write UTF-8 text via a temporary sibling file and `os.replace()`."""
    ensure_private_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    if private:
        tighten_file_permissions(tmp)
    os.replace(tmp, path)
    if private:
        tighten_file_permissions(path)
    return path


def mask_secret(value: str | None, *, keep_prefix: int = 4, keep_suffix: int = 4) -> str:
    """Mask sensitive tokens/keys safely for display without ever exposing raw secrets."""
    clean = str(value or "").strip()
    if not clean:
        return ""
    if len(clean) <= keep_prefix + keep_suffix:
        return f"{clean[:2]}...****"
    return f"{clean[:keep_prefix]}...{clean[-keep_suffix:]}"
