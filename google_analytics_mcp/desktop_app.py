"""Native chromeless desktop app launcher & PWA manifest/service worker for Roshi's Google Analytics MCP."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, SERVICE_ID, SERVICE_NAME
from .config import atomic_write_text, ensure_private_dir, get_default_config_dir
from .roshi_ecosystem import ensure_canonical_hostname_viable, ensure_service_started_via_server_manager

APP_NAME = "Roshi's Google Analytics"
APP_SHORT_NAME = "Roshi Analytics"
APP_DESCRIPTION = "Local-First GA4 Admin & Data API, Measurement Protocol v2, gtag.js Tag Auditor & FTS5 Vault."

SERVICE_WORKER_JS = """/* Roshi's Google Analytics MCP — Local PWA Service Worker */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  event.respondWith(fetch(event.request));
});
"""


def find_app_mode_browser() -> tuple[str | None, str | None]:
    candidates: list[tuple[str, list[str]]] = [
        (
            "chrome",
            [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
            ],
        ),
        (
            "msedge",
            [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/usr/bin/microsoft-edge",
            ],
        ),
        (
            "brave",
            [
                r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                "/usr/bin/brave-browser",
            ],
        ),
    ]
    for name, paths in candidates:
        for p in paths:
            if Path(p).exists():
                return p, name
    for cmd, name in (("google-chrome", "chrome"), ("chrome", "chrome"), ("msedge", "msedge"), ("brave-browser", "brave")):
        found = shutil.which(cmd)
        if found:
            return found, name
    return None, None


def build_web_manifest() -> dict[str, Any]:
    return {
        "name": APP_NAME,
        "short_name": APP_SHORT_NAME,
        "description": APP_DESCRIPTION,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#08101c",
        "theme_color": "#08101c",
        "icons": [
            {"src": "/assets/logo.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }


def _install_state_path(state_dir: Path | None = None) -> Path:
    return ensure_private_dir(Path(state_dir or get_default_config_dir())) / "app_install.json"


def get_app_install_status(state_dir: Path | None = None) -> dict[str, Any]:
    p = _install_state_path(state_dir)
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
    return {"installed": False, "dismissed": False, "canonical_url": CANONICAL_URL}


def mark_app_install_state(
    *,
    installed: bool | None = None,
    dismissed: bool | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    cur = get_app_install_status(state_dir)
    if installed is not None:
        cur["installed"] = bool(installed)
    if dismissed is not None:
        cur["dismissed"] = bool(dismissed)
    cur["canonical_url"] = CANONICAL_URL
    cur["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    atomic_write_text(_install_state_path(state_dir), json.dumps(cur, indent=2) + "\n", private=True)
    return cur


def open_dashboard_window(
    *,
    port: int = DEFAULT_DASHBOARD_PORT,
    url_path: str = "/",
) -> dict[str, Any]:
    """Ensure service is up via Server Manager and open `https://roshi.analytics.local/` in app mode."""
    ensure_service_started_via_server_manager(port=port)
    viability = ensure_canonical_hostname_viable(hostname=CANONICAL_HOSTNAME, port=port)
    if not viability.get("viable"):
        return {
            "status": "hostname_not_viable",
            "canonical_url": CANONICAL_URL,
            "diagnostics": viability,
            "next_steps": [
                "Start the dashboard daemon (`roshi-google-analytics-cli hosting start`).",
                "Ensure `roshi-server-manager-mcp` is running and has synced `roshi.analytics.local`.",
            ],
        }

    clean_path = url_path.lstrip("/")
    target_url = f"{CANONICAL_URL}{clean_path}" if url_path and url_path != "/" else CANONICAL_URL
    exe, bname = find_app_mode_browser()
    if not exe:
        return {"status": "no_browser", "canonical_url": target_url, "error": "No Chromium app-mode browser found."}

    kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen([exe, f"--app={target_url}", "--window-size=1220,860"], **kwargs)
    return {
        "status": "opened",
        "browser": bname,
        "canonical_url": target_url,
        "service_id": SERVICE_ID,
        "service_name": SERVICE_NAME,
    }
