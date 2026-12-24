"""Local HTTP Studio dashboard & REST API daemon for Roshi's Google Analytics MCP.

Defaults strictly to `local_only` (`127.0.0.1:8827`) with opt-in `intranet` (`0.0.0.0`)
protected by `rsh_...` Bearer token + offline QR / HttpOnly cookie pairing (`lan_share.py`).
"""

from __future__ import annotations

import hmac
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, DISPLAY_NAME, PLUGIN_ID, __version__
from .config import atomic_write_text, get_default_config_dir, get_default_logs_dir, get_default_port
from .dashboard import render_dashboard_html
from .desktop_app import (
    SERVICE_WORKER_JS,
    build_web_manifest,
    get_app_install_status,
    mark_app_install_state,
)
from .ga_client import AnalyticsAccountStore, GoogleAnalyticsClient
from .hosting import (
    authorize_request,
    disable_intranet,
    enable_intranet,
    get_active_token,
    get_hosting_status,
    is_loopback_request,
    load_hosting_config,
    rotate_token,
)
from .lan_share import (
    _detect_lan_ipv4s,
    bind_http_server_with_fallback,
    build_clear_session_cookie_header,
    build_lan_share_payload,
    build_session_set_cookie_header,
    render_lan_signin_gate_html,
)
from .policy import load_policy
from .process_identity import apply_current_process_identity, ensure_branded_launcher
from .roshi_ecosystem import get_ecosystem_status, register_with_server_manager
from .vault import AnalyticsVault

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
ALLOWED_ASSETS = {
    "logo.png": "image/png",
    "logo.svg": "image/svg+xml",
    "mokugyo.png": "image/png",
    "mokugyo-mallet.png": "image/png",
    "roshi-google-analytics-mcp-header.png": "image/png",
}


def _active_daemon_port(state_dir: Path | None = None) -> int:
    sdir = Path(state_dir or get_default_config_dir())
    pfile = sdir / "daemon.port"
    if pfile.is_file():
        try:
            p = int(pfile.read_text(encoding="utf-8").strip())
            if p > 0:
                return p
        except Exception:
            pass
    return get_default_port()


def is_daemon_running(state_dir: Path | None = None) -> tuple[bool, dict[str, Any]]:
    port = _active_daemon_port(state_dir)
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/v1/health", trust_env=False, timeout=1.2)
        if r.status_code == 200:
            return True, r.json()
    except Exception:
        pass
    return False, {"running": False, "port": port, "canonical_url": CANONICAL_URL}


def start_daemon_background(*, port: int | None = None, state_dir: Path | None = None) -> dict[str, Any]:
    sdir = Path(state_dir or get_default_config_dir())
    up, info = is_daemon_running(sdir)
    if up:
        return {"status": "already_running", "canonical_url": CANONICAL_URL, **info}

    use_port = int(port or get_default_port() or DEFAULT_DASHBOARD_PORT)
    repo_root = Path(__file__).resolve().parent.parent
    py_exe = Path(sys.executable)
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(repo_root) + (os.pathsep + existing_pp if existing_pp else "")
    try:
        branded, extra_env = ensure_branded_launcher(
            plugin_id=PLUGIN_ID,
            display_name=DISPLAY_NAME,
            venv_dir=py_exe.parent.parent,
            logo_png_path=ASSETS_DIR / "logo.png",
            version=__version__,
        )
        if branded.exists():
            py_exe = branded
            env.update(extra_env)
    except Exception:
        pass

    logs_dir = get_default_logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "daemon.log"
    log_f = open(log_path, "ab")
    cmd = [str(py_exe), "-m", "google_analytics_mcp.cli", "hosting", "serve", "--port", str(use_port)]
    kwargs: dict[str, Any] = {
        "cwd": str(repo_root),
        "env": env,
        "stdout": log_f,
        "stderr": log_f,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **kwargs)
    log_f.close()

    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        ok, hinfo = is_daemon_running(sdir)
        if ok:
            return {"status": "started", "pid": proc.pid, "canonical_url": CANONICAL_URL, **hinfo}
        time.sleep(0.15)
    return {"status": "starting", "pid": proc.pid, "canonical_url": CANONICAL_URL, "log_path": str(log_path)}


def stop_daemon_background(*, state_dir: Path | None = None) -> dict[str, Any]:
    port = _active_daemon_port(state_dir)
    try:
        r = httpx.post(f"http://127.0.0.1:{port}/api/v1/daemon/shutdown", json={}, trust_env=False, timeout=2.0)
        if r.status_code < 400:
            time.sleep(0.2)
            return {"status": "stopped"}
    except Exception:
        pass
    return {"status": "not_running"}


def build_analytics_http_server(
    *,
    vault: AnalyticsVault | None = None,
    host: str | None = None,
    port: int | None = None,
    client_factory: Any = None,
) -> tuple[ThreadingHTTPServer, int, threading.Event]:
    v = vault or AnalyticsVault()
    state_dir = v.config_dir
    cfg = load_hosting_config(state_dir)
    bind_host = host or ("0.0.0.0" if cfg.get("mode") == "intranet" else "127.0.0.1")
    preferred_port = int(get_default_port() if port is None else port)
    stop_event = threading.Event()
    actual_port_box = [preferred_port]

    def _ga_client() -> GoogleAnalyticsClient:
        if client_factory is not None:
            return client_factory(v)
        return GoogleAnalyticsClient(vault=v)

    class AnalyticsHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _is_loopback(self) -> bool:
            peer = str(self.client_address[0] if self.client_address else "")
            return is_loopback_request(peer, self.headers)

        def _send_bytes(
            self,
            data: bytes,
            content_type: str,
            *,
            status: int = 200,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, val in (extra_headers or {}).items():
                self.send_header(k, val)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, obj: Any, *, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(obj, default=str).encode("utf-8")
            self._send_bytes(raw, "application/json; charset=utf-8", status=status, extra_headers=extra_headers)

        def _read_json(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = 0
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 2_000_000))
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

        def _check_auth(self, *, is_browser_page: bool = False) -> bool:
            peer = str(self.client_address[0] if self.client_address else "")
            ok, reason = authorize_request(peer, self.headers, state_dir=state_dir)
            if ok:
                return True
            cur_cfg = load_hosting_config(state_dir)
            if cur_cfg.get("mode") != "intranet":
                self._send_json({"error": reason}, status=403)
                return False
            if is_browser_page:
                gate = render_lan_signin_gate_html(DISPLAY_NAME, canonical_hostname=CANONICAL_HOSTNAME)
                self._send_bytes(gate, "text/html; charset=utf-8", status=401)
                return False
            self._send_json({"error": reason}, status=401)
            return False

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/api/v1/health":
                st = get_hosting_status(state_dir, port=actual_port_box[0])
                self._send_json(
                    {
                        "status": "ok",
                        "plugin_id": PLUGIN_ID,
                        "version": __version__,
                        "port": actual_port_box[0],
                        "canonical_url": CANONICAL_URL,
                        "hosting_mode": st["mode"],
                    }
                )
                return

            if path == "/manifest.webmanifest":
                self._send_bytes(json.dumps(build_web_manifest()).encode("utf-8"), "application/manifest+json")
                return

            if path == "/sw.js":
                self._send_bytes(SERVICE_WORKER_JS.encode("utf-8"), "application/javascript; charset=utf-8")
                return

            if path.startswith("/assets/"):
                fname = Path(path[len("/assets/") :]).name
                if fname not in ALLOWED_ASSETS:
                    self._send_json({"error": "Asset not found"}, status=404)
                    return
                fpath = ASSETS_DIR / fname
                if fpath.is_file():
                    self._send_bytes(fpath.read_bytes(), ALLOWED_ASSETS[fname])
                    return
                self._send_json({"error": "Asset file missing"}, status=404)
                return

            if path in ("/", "/index.html"):
                if not self._check_auth(is_browser_page=True):
                    return
                self._send_bytes(render_dashboard_html().encode("utf-8"), "text/html; charset=utf-8")
                return

            if path == "/api/v1/hosting/share":
                if not self._is_loopback():
                    self._send_json({"error": "Share QR payload is loopback-only."}, status=403)
                    return
                cur_cfg = load_hosting_config(state_dir)
                self._send_json(
                    build_lan_share_payload(
                        service_name=DISPLAY_NAME,
                        local_hostname=CANONICAL_HOSTNAME,
                        port=actual_port_box[0],
                        lan_ips=_detect_lan_ipv4s(),
                        bearer_token=get_active_token(state_dir),
                        intranet_enabled=(cur_cfg.get("mode") == "intranet"),
                    )
                )
                return

            if not self._check_auth():
                return

            if path == "/api/v1/hosting":
                st = get_hosting_status(state_dir, port=actual_port_box[0])
                if qs.get("reveal_token") == ["1"] and self._is_loopback():
                    st["token"] = get_active_token(state_dir)
                self._send_json(st)
                return

            if path == "/api/v1/doctor":
                acct_store = AnalyticsAccountStore(state_dir)
                self._send_json(
                    {
                        "service_id": PLUGIN_ID,
                        "version": __version__,
                        "canonical_url": CANONICAL_URL,
                        "vault": v.get_stats(),
                        "accounts": acct_store.list_accounts(),
                        "policy": load_policy(state_dir).to_dict(),
                        "hosting": get_hosting_status(state_dir, port=actual_port_box[0]),
                        "ecosystem": get_ecosystem_status(),
                    }
                )
                return

            if path == "/api/v1/state":
                acct_store = AnalyticsAccountStore(state_dir)
                self._send_json(
                    {
                        "service_id": PLUGIN_ID,
                        "version": __version__,
                        "canonical_url": CANONICAL_URL,
                        "vault": v.get_stats(),
                        "accounts": acct_store.list_accounts(),
                        "properties": v.list_properties(),
                        "streams": v.list_streams(),
                        "reports": v.list_reports(limit=30),
                        "audits": v.list_tag_audits(limit=30),
                        "policy": load_policy(state_dir).to_dict(),
                        "hosting": get_hosting_status(state_dir, port=actual_port_box[0]),
                        "ecosystem": get_ecosystem_status(),
                        "app_install": get_app_install_status(state_dir),
                    }
                )
                return

            if path == "/api/v1/vault/search":
                q = (qs.get("q") or [""])[0]
                rtype = (qs.get("type") or [""])[0]
                pid = (qs.get("property_id") or [""])[0]
                self._send_json({"results": v.search(query=q, record_type=rtype, property_id=pid)})
                return

            self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)

        def do_POST(self) -> None:  # noqa: N802
            path = urllib.parse.urlparse(self.path).path
            body = self._read_json()

            if path in ("/api/v1/hosting/session", "/api/v1/lan/pair"):
                cur_cfg = load_hosting_config(state_dir)
                if not self._is_loopback() and cur_cfg.get("mode") != "intranet":
                    self._send_json({"error": "Intranet hosting disabled."}, status=403)
                    return
                provided = str(body.get("token") or "").strip()
                auth_hdr = str(self.headers.get("Authorization") or "").strip()
                if not provided and auth_hdr.lower().startswith("bearer "):
                    provided = auth_hdr[7:].strip()
                expected = get_active_token(state_dir)
                if not expected or not provided or not hmac.compare_digest(provided, expected):
                    self._send_json({"error": "Invalid Intranet access token."}, status=401)
                    return
                is_https = (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https"
                self._send_json(
                    {"status": "ok", "paired": True},
                    extra_headers={"Set-Cookie": build_session_set_cookie_header(expected, secure=is_https)},
                )
                return

            if path == "/api/v1/lan/logout":
                self._send_json(
                    {"status": "signed_out"},
                    extra_headers={"Set-Cookie": build_clear_session_cookie_header()},
                )
                return

            if not self._check_auth():
                return

            if path == "/api/v1/hosting":
                if not self._is_loopback():
                    self._send_json({"error": "Changing hosting settings is loopback-only."}, status=403)
                    return
                mode = str(body.get("mode") or "").strip().lower()
                if body.get("rotate_token"):
                    st = rotate_token(state_dir, port=actual_port_box[0])
                elif mode == "intranet":
                    st = enable_intranet(state_dir, require_auth=bool(body.get("require_auth", True)), port=actual_port_box[0])
                elif mode == "local_only":
                    st = disable_intranet(state_dir, port=actual_port_box[0])
                else:
                    st = get_hosting_status(state_dir, port=actual_port_box[0])
                self._send_json(st)
                return

            if path == "/api/v1/tag-audit":
                res = _ga_client().verify_site_tags(
                    urls=body.get("urls") if isinstance(body.get("urls"), list) else [],
                    html=str(body.get("html") or ""),
                    label=str(body.get("label") or ""),
                    expected_measurement_id=str(body.get("expected_measurement_id") or ""),
                )
                self._send_json(res)
                return

            if path == "/api/v1/export":
                res = v.export_report(
                    report_id=str(body.get("report_id") or ""),
                    property_id=str(body.get("property_id") or ""),
                    fmt=str(body.get("fmt") or "csv"),
                )
                self._send_json(res)
                return

            if path == "/api/v1/app/install":
                res = mark_app_install_state(
                    installed=body.get("installed"),
                    dismissed=body.get("dismissed"),
                    state_dir=state_dir,
                )
                self._send_json(res)
                return

            if path == "/api/v1/daemon/shutdown":
                if not self._is_loopback():
                    self._send_json({"error": "Daemon shutdown is loopback-only."}, status=403)
                    return
                self._send_json({"status": "shutting_down"})
                stop_event.set()
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)

    srv, actual_port, _ = bind_http_server_with_fallback(
        ThreadingHTTPServer,
        bind_host,
        preferred_port,
        AnalyticsHandler,
    )
    actual_port_box[0] = actual_port
    return srv, actual_port, stop_event


def serve_dashboard(
    *,
    port: int | None = None,
    vault: AnalyticsVault | None = None,
) -> int:
    apply_current_process_identity(PLUGIN_ID, DISPLAY_NAME)
    v = vault or AnalyticsVault()
    srv, actual_port, stop_event = build_analytics_http_server(vault=v, port=port)
    atomic_write_text(v.config_dir / "daemon.port", f"{actual_port}\n", private=True)
    atomic_write_text(v.config_dir / "daemon.pid", f"{os.getpid()}\n", private=True)
    cfg = load_hosting_config(v.config_dir)
    register_with_server_manager(port=actual_port, expected_exposure=str(cfg.get("mode") or "local_only"))
    try:
        srv.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        srv.server_close()
        for f in ("daemon.port", "daemon.pid"):
            try:
                (v.config_dir / f).unlink(missing_ok=True)
            except OSError:
                pass
    return 0
