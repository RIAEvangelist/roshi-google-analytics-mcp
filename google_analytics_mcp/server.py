"""FastMCP server for Roshi's Google Analytics MCP (stdio)."""

from __future__ import annotations

import json
import sys
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from . import CANONICAL_URL, DEFAULT_DASHBOARD_PORT, PLUGIN_ID, SERVICE_NAME, __version__
from .config import get_default_port
from .daemon import is_daemon_running, start_daemon_background, stop_daemon_background
from .desktop_app import open_dashboard_window
from .ga_client import AnalyticsAccountStore, GoogleAnalyticsClient
from .hosting import disable_intranet, enable_intranet, get_hosting_status, rotate_token
from .policy import PolicyLockedError, PolicyViolationError, load_policy, save_policy
from .process_identity import apply_current_process_identity
from .roshi_ecosystem import get_ecosystem_status, register_with_server_manager
from .twin_bridge_client import check_bridge_session
from .vault import AnalyticsVault

mcp = MCPServer(PLUGIN_ID)


def _fmt(payload: Any) -> str:
    return json.dumps(payload, indent=2, default=str, ensure_ascii=False)


def _client() -> GoogleAnalyticsClient:
    return GoogleAnalyticsClient(vault=AnalyticsVault())


@mcp.tool()
def analytics_doctor() -> str:
    """Diagnose Roshi's Google Analytics MCP health, storage paths, encrypted accounts, vault counts, policy, bridge & daemon."""
    v = AnalyticsVault()
    accts = AnalyticsAccountStore(v.config_dir)
    pol = load_policy(v.config_dir)
    running, daemon_info = is_daemon_running(v.config_dir)
    return _fmt(
        {
            "status": "ok",
            "plugin_id": PLUGIN_ID,
            "service_name": SERVICE_NAME,
            "version": __version__,
            "canonical_url": CANONICAL_URL,
            "vault": v.get_stats(),
            "accounts": accts.list_accounts(),
            "policy": pol.to_dict(),
            "hosting": get_hosting_status(v.config_dir),
            "daemon": {"running": running, **daemon_info},
            "bridge": check_bridge_session(),
            "ecosystem": get_ecosystem_status(),
        }
    )


@mcp.tool()
def manage_hosting(
    action: str = "status",
    require_auth: bool = True,
    port: int = DEFAULT_DASHBOARD_PORT,
) -> str:
    """Manage Studio dashboard daemon & Local-Only / Intranet (LAN) hosting.

    Actions: `status`, `start`, `stop`, `enable_intranet`, `disable_intranet`, `rotate_token`.
    """
    v = AnalyticsVault()
    act = (action or "status").strip().lower()
    use_port = int(port or get_default_port())
    if act == "status":
        running, info = is_daemon_running(v.config_dir)
        return _fmt({"hosting": get_hosting_status(v.config_dir, port=use_port), "daemon_running": running, "daemon": info})
    if act == "start":
        return _fmt(start_daemon_background(port=use_port, state_dir=v.config_dir))
    if act == "stop":
        return _fmt(stop_daemon_background(state_dir=v.config_dir))
    if act == "enable_intranet":
        return _fmt(enable_intranet(v.config_dir, require_auth=require_auth, port=use_port))
    if act == "disable_intranet":
        return _fmt(disable_intranet(v.config_dir, port=use_port))
    if act == "rotate_token":
        return _fmt(rotate_token(v.config_dir, port=use_port))
    return _fmt({"status": "error", "error": f"Unknown hosting action {action!r}."})


@mcp.tool()
def open_dashboard(url_path: str = "/") -> str:
    """Ensure the Studio daemon is running via Server Manager and open https://roshi.analytics.local/ in app mode."""
    v = AnalyticsVault()
    running, _ = is_daemon_running(v.config_dir)
    if not running:
        start_daemon_background(state_dir=v.config_dir)
    return _fmt(open_dashboard_window(port=get_default_port(), url_path=url_path))


@mcp.tool()
def manage_accounts(
    action: str = "list",
    account_id: str = "",
    label: str = "",
    service_account_json: str = "",
    service_account_path: str = "",
    client_id: str = "",
    client_secret: str = "",
    refresh_token: str = "",
    email_hint: str = "",
    browser: str = "",
    profile_directory: str = "",
    set_default: bool = False,
) -> str:
    """Manage DPAPI/PBKDF2-encrypted Google Analytics credentials & TWiN's Bridge status.

    Actions: `list`, `add_service_account`, `add_oauth`, `connect_bridge`, `test`, `set_default`, `remove`.
    """
    client = _client()
    act = (action or "list").strip().lower()
    if act == "list":
        return _fmt({"status": "ok", "accounts": client.accounts.list_accounts()})
    if act == "add_service_account":
        saved = client.accounts.add_service_account(
            label=label,
            service_account_json=service_account_json,
            service_account_path=service_account_path,
            account_id=account_id,
            set_default=set_default,
        )
        return _fmt({"status": "saved", "account": saved})
    if act == "add_oauth":
        saved = client.accounts.add_oauth(
            label=label,
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            email_hint=email_hint,
            account_id=account_id,
            set_default=set_default,
        )
        return _fmt({"status": "saved", "account": saved})
    if act == "connect_bridge":
        return _fmt(
            check_bridge_session(
                browser_id=browser or None,
                profile_directory=profile_directory or None,
                account_hint=email_hint or None,
            )
        )
    if act == "test":
        return _fmt(client.list_account_summaries(account_id=account_id, sync_to_vault=True))
    if act == "set_default":
        return _fmt({"status": "updated", **client.accounts.set_default(account_id)})
    if act == "remove":
        return _fmt({"status": "ok", **client.accounts.remove_account(account_id)})
    return _fmt({"status": "error", "error": f"Unknown manage_accounts action {action!r}."})


@mcp.tool()
def manage_properties(
    action: str = "list_properties",
    account_id: str = "",
    property_id: str = "",
    display_name: str = "",
    default_uri: str = "",
    event_name: str = "",
    counting_method: str = "ONCE_PER_EVENT",
    parameter_name: str = "",
    scope: str = "EVENT",
    description: str = "",
    dry_run: bool = True,
    confirm: bool = False,
) -> str:
    """Inspect or dry-run-safely mutate GA4 accounts, properties, streams, custom definitions, key events & quotas.

    Actions: `list_accounts`, `list_properties`, `get_property`, `list_streams`,
    `list_custom_definitions`, `list_key_events`, `get_quotas`,
    `create_stream`, `create_key_event`, `create_custom_dimension`.
    """
    client = _client()
    act = (action or "list_properties").strip().lower()
    if act in ("list_accounts", "list_properties"):
        if not client.accounts.list_accounts():
            return _fmt(
                {
                    "status": "ok",
                    "source": "vault_cache",
                    "properties": client.vault.list_properties(),
                    "next_steps": ["Add a Service Account or OAuth account via `manage_accounts` to sync live GA4 properties."],
                }
            )
        return _fmt(client.list_account_summaries(account_id=account_id, sync_to_vault=True))
    if act == "get_property":
        return _fmt(client.get_property(property_id, account_id=account_id))
    if act == "list_streams":
        return _fmt(client.list_streams(property_id, account_id=account_id))
    if act == "list_custom_definitions":
        return _fmt(client.list_custom_definitions(property_id, account_id=account_id))
    if act == "list_key_events":
        return _fmt(client.list_key_events(property_id, account_id=account_id))
    if act == "get_quotas":
        return _fmt(client.get_property_quotas(property_id, account_id=account_id))
    if act == "create_stream":
        return _fmt(
            client.create_data_stream(
                property_id=property_id,
                display_name=display_name,
                default_uri=default_uri,
                account_id=account_id,
                dry_run=dry_run,
                confirm=confirm,
            )
        )
    if act == "create_key_event":
        return _fmt(
            client.create_key_event(
                property_id=property_id,
                event_name=event_name,
                counting_method=counting_method,
                account_id=account_id,
                dry_run=dry_run,
                confirm=confirm,
            )
        )
    if act == "create_custom_dimension":
        return _fmt(
            client.create_custom_dimension(
                property_id=property_id,
                parameter_name=parameter_name,
                display_name=display_name,
                scope=scope,
                description=description,
                account_id=account_id,
                dry_run=dry_run,
                confirm=confirm,
            )
        )
    return _fmt({"status": "error", "error": f"Unknown manage_properties action {action!r}."})


@mcp.tool()
def run_ga4_report(
    property_id: str = "",
    property_ids: list[str] | None = None,
    metrics: list[str] | None = None,
    dimensions: list[str] | None = None,
    start_date: str = "28daysAgo",
    end_date: str = "today",
    report_type: str = "standard",
    account_id: str = "",
    save_to_vault: bool = True,
    limit: int = 100,
) -> str:
    """Run GA4 Data API `standard`, `realtime`, or multi-property `rollup` report and archive to FTS5 vault."""
    client = _client()
    rtype = (report_type or "standard").strip().lower()
    if rtype == "realtime":
        return _fmt(
            client.run_realtime_report(
                property_id=property_id,
                metrics=metrics,
                dimensions=dimensions,
                limit=limit,
                save_to_vault=save_to_vault,
                account_id=account_id,
            )
        )
    if rtype == "rollup":
        return _fmt(
            client.run_rollup_report(
                property_ids=property_ids or ([property_id] if property_id else None),
                metrics=metrics,
                dimensions=dimensions,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                save_to_vault=save_to_vault,
                account_id=account_id,
            )
        )
    return _fmt(
        client.run_report(
            property_id=property_id,
            metrics=metrics,
            dimensions=dimensions,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            save_to_vault=save_to_vault,
            account_id=account_id,
        )
    )


@mcp.tool()
def verify_site_tags(
    urls: list[str] | None = None,
    expected_measurement_id: str = "",
    html: str = "",
    label: str = "",
    save_to_vault: bool = True,
) -> str:
    """Audit live site URLs (or supplied HTML) for GA4 `G-...` tags, GTM containers, and privacy consent flags."""
    return _fmt(
        _client().verify_site_tags(
            urls=urls,
            html=html,
            label=label,
            expected_measurement_id=expected_measurement_id,
            save_to_vault=save_to_vault,
        )
    )


@mcp.tool()
def send_mp_event(
    measurement_id: str,
    api_secret: str,
    client_id: str,
    events: list[dict[str, Any]],
    user_properties: dict[str, Any] | None = None,
    debug: bool = True,
    dry_run: bool = True,
    confirm: bool = False,
) -> str:
    """Validate against `/debug/mp/collect` (default) or send a Measurement Protocol v2 event (`dry_run=False, confirm=True`)."""
    return _fmt(
        _client().send_mp_event(
            measurement_id=measurement_id,
            api_secret=api_secret,
            client_id=client_id,
            events=events,
            user_properties=user_properties,
            debug=debug,
            dry_run=dry_run,
            confirm=confirm,
        )
    )


@mcp.tool()
def manage_policy(
    action: str = "status",
    pii_query_guard: bool | None = None,
    read_only_admin_mode: bool | None = None,
    ignored_accounts: list[str] | None = None,
    ignored_properties: list[str] | None = None,
    ignored_paths: list[str] | None = None,
    ignored_dimensions: list[str] | None = None,
) -> str:
    """Inspect or update local GA4 privacy & PII policy (blocked by PolicyLockedError when locked via CLI).

    Actions: `status`, `update`.
    """
    v = AnalyticsVault()
    act = (action or "status").strip().lower()
    pol = load_policy(v.config_dir)
    if act == "status":
        return _fmt({"status": "ok", "policy": pol.to_dict()})
    if act == "update":
        if pii_query_guard is not None:
            pol.pii_query_guard = bool(pii_query_guard)
        if read_only_admin_mode is not None:
            pol.read_only_admin_mode = bool(read_only_admin_mode)
        if ignored_accounts is not None:
            pol.ignored_accounts = list(ignored_accounts)
        if ignored_properties is not None:
            pol.ignored_properties = list(ignored_properties)
        if ignored_paths is not None:
            pol.ignored_paths = list(ignored_paths)
        if ignored_dimensions is not None:
            pol.ignored_dimensions = list(ignored_dimensions)
        saved = save_policy(pol, v.config_dir, from_cli=False)
        return _fmt({"status": "updated", "policy": saved.to_dict()})
    return _fmt({"status": "error", "error": f"Unknown manage_policy action {action!r}."})


@mcp.tool()
def search_vault(
    query: str = "",
    record_type: str = "",
    property_id: str = "",
    limit: int = 50,
) -> str:
    """Full-text SQLite FTS5 search across vaulted GA4 properties, streams, reports, tag audits & MP validations."""
    v = AnalyticsVault()
    results = v.search(query=query, record_type=record_type, property_id=property_id, limit=limit)
    return _fmt({"status": "ok", "count": len(results), "results": results, "vault": v.get_stats()})


@mcp.tool()
def import_ga4_export(path: str, property_id: str = "", label: str = "") -> str:
    """Import an offline GA4 CSV or JSON export file into the local SHA-256 FTS5 vault."""
    return _fmt(AnalyticsVault().import_ga4_export(path, property_id=property_id, label=label))


@mcp.tool()
def export_report(
    report_id: str = "",
    property_id: str = "",
    fmt: str = "csv",
    output_dir: str = "",
    filename: str = "",
) -> str:
    """Export a vaulted GA4 report to CSV or JSON with SHA-256 checksum."""
    return _fmt(
        AnalyticsVault().export_report(
            report_id=report_id,
            property_id=property_id,
            fmt=fmt,
            output_dir=output_dir,
            filename=filename,
        )
    )


@mcp.tool()
def delete_vault_artifact(
    record_type: str,
    record_id: str,
    dry_run: bool = True,
    confirm: bool = False,
) -> str:
    """Delete a vaulted report, tag_audit, or mp_event (strict dry_run=True & confirm=True required)."""
    return _fmt(
        AnalyticsVault().delete_vault_artifact(
            record_type=record_type,
            record_id=record_id,
            dry_run=dry_run,
            confirm=confirm,
        )
    )


def main() -> int:
    apply_current_process_identity(PLUGIN_ID, SERVICE_NAME)
    try:
        register_with_server_manager(port=get_default_port())
    except Exception:
        pass
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
