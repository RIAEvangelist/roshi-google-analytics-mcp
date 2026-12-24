"""Standalone CLI for Roshi's Google Analytics MCP (`roshi-google-analytics-cli`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from . import CANONICAL_URL, DEFAULT_DASHBOARD_PORT, PLUGIN_ID, SERVICE_NAME, __version__
from .config import get_default_port
from .daemon import is_daemon_running, serve_dashboard, start_daemon_background, stop_daemon_background
from .desktop_app import open_dashboard_window
from .ga_client import AnalyticsAccountStore, GoogleAnalyticsClient
from .hosting import disable_intranet, enable_intranet, get_hosting_status, rotate_token
from .policy import load_policy, save_policy
from .process_identity import apply_current_process_identity
from .roshi_ecosystem import get_ecosystem_status
from .twin_bridge_client import check_bridge_session
from .vault import AnalyticsVault


def _print(payload: Any) -> int:
    print(json.dumps(payload, indent=2, default=str, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="roshi-google-analytics-cli",
        description="Roshi's Google Analytics MCP — Local GA4 Admin/Data API, Measurement Protocol v2, Tag Auditor & FTS5 Vault CLI",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="Inspect health, encrypted accounts, vault stats, policy & ecosystem status")

    c_dash = sub.add_parser("dashboard", help="Run the Analytics Studio dashboard server in foreground")
    c_dash.add_argument("--port", type=int, default=DEFAULT_DASHBOARD_PORT)

    c_host = sub.add_parser("hosting", help="Manage Studio daemon and Local-Only / Intranet hosting")
    c_host.add_argument(
        "action",
        choices=["serve", "start", "stop", "status", "enable-intranet", "disable-intranet", "rotate-token", "open"],
    )
    c_host.add_argument("--port", type=int, default=DEFAULT_DASHBOARD_PORT)
    c_host.add_argument("--no-auth", action="store_true")

    c_pol = sub.add_parser("policy", help="Inspect, lock, or unlock the Google Analytics privacy policy")
    c_pol.add_argument("action", choices=["status", "lock", "unlock"])

    c_acct = sub.add_parser("accounts", help="Manage encrypted Google Analytics credentials & TWiN's Bridge")
    asub = c_acct.add_subparsers(dest="acct_cmd", required=True)
    asub.add_parser("list", help="List configured accounts (never prints secrets)")
    a_sa = asub.add_parser("add-service-account", help="Add encrypted GA4 Service Account JSON")
    a_sa.add_argument("label")
    a_sa.add_argument("--json-file", required=True)
    a_sa.add_argument("--account-id", default="")
    a_sa.add_argument("--default", action="store_true")
    a_oa = asub.add_parser("add-oauth", help="Add encrypted OAuth 2.0 credentials")
    a_oa.add_argument("label")
    a_oa.add_argument("--client-id", required=True)
    a_oa.add_argument("--client-secret", required=True)
    a_oa.add_argument("--refresh-token", required=True)
    a_oa.add_argument("--email-hint", default="")
    a_oa.add_argument("--default", action="store_true")
    asub.add_parser("connect-bridge", help="Check TWiN's Bridge session status for analytics.google.com")
    a_def = asub.add_parser("set-default")
    a_def.add_argument("account_id")
    a_rm = asub.add_parser("remove")
    a_rm.add_argument("account_id")
    a_tst = asub.add_parser("test")
    a_tst.add_argument("--account-id", default="")

    c_prop = sub.add_parser("properties", help="Inspect or manage GA4 properties, streams, key events & quotas")
    psub = c_prop.add_subparsers(dest="prop_cmd", required=True)
    psub.add_parser("list-accounts")
    psub.add_parser("list")
    p_get = psub.add_parser("get")
    p_get.add_argument("property_id")
    p_st = psub.add_parser("streams")
    p_st.add_argument("property_id")
    p_cd = psub.add_parser("custom-defs")
    p_cd.add_argument("property_id")
    p_ke = psub.add_parser("key-events")
    p_ke.add_argument("property_id")
    p_qt = psub.add_parser("quotas")
    p_qt.add_argument("property_id")

    c_rep = sub.add_parser("report", help="Run a GA4 Data API standard, realtime, or rollup report")
    c_rep.add_argument("--property-id", default="")
    c_rep.add_argument("--property-ids", default="", help="Comma-separated property IDs for rollup")
    c_rep.add_argument("--type", default="standard", choices=["standard", "realtime", "rollup"])
    c_rep.add_argument("--metrics", default="activeUsers,screenPageViews")
    c_rep.add_argument("--dimensions", default="pagePath")
    c_rep.add_argument("--start-date", default="28daysAgo")
    c_rep.add_argument("--end-date", default="today")
    c_rep.add_argument("--limit", type=int, default=100)

    c_tag = sub.add_parser("verify-tags", help="Audit URLs or HTML file for GA4 G-... tags, GTM & privacy flags")
    c_tag.add_argument("urls", nargs="*")
    c_tag.add_argument("--expected", default="")
    c_tag.add_argument("--html-file", default="")

    c_mp = sub.add_parser("mp-event", help="Validate or send a Measurement Protocol v2 event")
    c_mp.add_argument("--measurement-id", required=True)
    c_mp.add_argument("--api-secret", required=True)
    c_mp.add_argument("--client-id", required=True)
    c_mp.add_argument("--event", required=True)
    c_mp.add_argument("--live", action="store_true", help="Target /mp/collect instead of /debug/mp/collect")
    c_mp.add_argument("--execute", action="store_true", help="Sets dry_run=False")
    c_mp.add_argument("--confirm", action="store_true")

    c_v = sub.add_parser("vault", help="Search, inspect, import, or delete vaulted GA4 artifacts")
    vsub = c_v.add_subparsers(dest="vault_cmd", required=True)
    vsub.add_parser("stats")
    v_s = vsub.add_parser("search")
    v_s.add_argument("query", nargs="?", default="")
    v_s.add_argument("--type", default="")
    v_s.add_argument("--property-id", default="")
    v_s.add_argument("--limit", type=int, default=50)
    v_i = vsub.add_parser("import")
    v_i.add_argument("path")
    v_i.add_argument("--property-id", default="")
    v_i.add_argument("--label", default="")

    c_exp = sub.add_parser("export", help="Export a vaulted GA4 report to CSV or JSON")
    c_exp.add_argument("--report-id", default="")
    c_exp.add_argument("--property-id", default="")
    c_exp.add_argument("--format", default="csv", choices=["csv", "json"])
    c_exp.add_argument("--output-dir", default="")
    c_exp.add_argument("--filename", default="")

    return p


def main(argv: list[str] | None = None) -> int:
    apply_current_process_identity(PLUGIN_ID, SERVICE_NAME)
    args = build_parser().parse_args(argv)
    v = AnalyticsVault()
    accts = AnalyticsAccountStore(v.config_dir)
    client = GoogleAnalyticsClient(vault=v)

    if args.cmd == "doctor":
        running, dinfo = is_daemon_running(v.config_dir)
        return _print(
            {
                "status": "ok",
                "plugin_id": PLUGIN_ID,
                "version": __version__,
                "canonical_url": CANONICAL_URL,
                "vault": v.get_stats(),
                "accounts": accts.list_accounts(),
                "policy": load_policy(v.config_dir).to_dict(),
                "hosting": get_hosting_status(v.config_dir),
                "daemon": {"running": running, **dinfo},
                "bridge": check_bridge_session(),
                "ecosystem": get_ecosystem_status(),
            }
        )
    if args.cmd == "dashboard":
        return serve_dashboard(port=args.port, vault=v)
    if args.cmd == "hosting":
        use_port = int(args.port or get_default_port())
        if args.action == "serve":
            return serve_dashboard(port=use_port, vault=v)
        if args.action == "start":
            return _print(start_daemon_background(port=use_port, state_dir=v.config_dir))
        if args.action == "stop":
            return _print(stop_daemon_background(state_dir=v.config_dir))
        if args.action == "status":
            running, dinfo = is_daemon_running(v.config_dir)
            return _print({"hosting": get_hosting_status(v.config_dir, port=use_port), "daemon_running": running, "daemon": dinfo})
        if args.action == "enable-intranet":
            return _print(enable_intranet(v.config_dir, require_auth=not args.no_auth, port=use_port))
        if args.action == "disable-intranet":
            return _print(disable_intranet(v.config_dir, port=use_port))
        if args.action == "rotate-token":
            return _print(rotate_token(v.config_dir, port=use_port))
        if args.action == "open":
            return _print(open_dashboard_window(port=use_port))
    if args.cmd == "policy":
        pol = load_policy(v.config_dir)
        if args.action == "status":
            return _print(pol.to_dict())
        pol.locked = args.action == "lock"
        saved = save_policy(pol, v.config_dir, from_cli=True)
        return _print({"status": "updated", "policy": saved.to_dict()})
    if args.cmd == "accounts":
        if args.acct_cmd == "list":
            return _print({"accounts": accts.list_accounts()})
        if args.acct_cmd == "add-service-account":
            return _print(accts.add_service_account(label=args.label, service_account_path=args.json_file, account_id=args.account_id, set_default=args.default))
        if args.acct_cmd == "add-oauth":
            return _print(accts.add_oauth(label=args.label, client_id=args.client_id, client_secret=args.client_secret, refresh_token=args.refresh_token, email_hint=args.email_hint, set_default=args.default))
        if args.acct_cmd == "connect-bridge":
            return _print(check_bridge_session())
        if args.acct_cmd == "set-default":
            return _print(accts.set_default(args.account_id))
        if args.acct_cmd == "remove":
            return _print(accts.remove_account(args.account_id))
        if args.acct_cmd == "test":
            return _print(client.list_account_summaries(account_id=args.account_id))
    if args.cmd == "properties":
        if args.prop_cmd in ("list-accounts", "list"):
            return _print(client.list_account_summaries())
        if args.prop_cmd == "get":
            return _print(client.get_property(args.property_id))
        if args.prop_cmd == "streams":
            return _print(client.list_streams(args.property_id))
        if args.prop_cmd == "custom-defs":
            return _print(client.list_custom_definitions(args.property_id))
        if args.prop_cmd == "key-events":
            return _print(client.list_key_events(args.property_id))
        if args.prop_cmd == "quotas":
            return _print(client.get_property_quotas(args.property_id))
    if args.cmd == "report":
        metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
        dims = [d.strip() for d in args.dimensions.split(",") if d.strip()]
        pids = [p.strip() for p in args.property_ids.split(",") if p.strip()]
        if args.type == "realtime":
            return _print(client.run_realtime_report(property_id=args.property_id, metrics=metrics, dimensions=dims, limit=args.limit))
        if args.type == "rollup":
            return _print(client.run_rollup_report(property_ids=pids or ([args.property_id] if args.property_id else None), metrics=metrics, dimensions=dims, start_date=args.start_date, end_date=args.end_date, limit=args.limit))
        return _print(client.run_report(property_id=args.property_id, metrics=metrics, dimensions=dims, start_date=args.start_date, end_date=args.end_date, limit=args.limit))
    if args.cmd == "verify-tags":
        html_text = Path(args.html_file).read_text(encoding="utf-8") if args.html_file else ""
        return _print(client.verify_site_tags(urls=args.urls, html=html_text, label=args.html_file, expected_measurement_id=args.expected))
    if args.cmd == "mp-event":
        return _print(
            client.send_mp_event(
                measurement_id=args.measurement_id,
                api_secret=args.api_secret,
                client_id=args.client_id,
                events=[{"name": args.event, "params": {}}],
                debug=not args.live,
                dry_run=not args.execute,
                confirm=bool(args.confirm),
            )
        )
    if args.cmd == "vault":
        if args.vault_cmd == "stats":
            return _print(v.get_stats())
        if args.vault_cmd == "search":
            return _print({"results": v.search(query=args.query, record_type=args.type, property_id=args.property_id, limit=args.limit)})
        if args.vault_cmd == "import":
            return _print(v.import_ga4_export(args.path, property_id=args.property_id, label=args.label))
    if args.cmd == "export":
        return _print(v.export_report(report_id=args.report_id, property_id=args.property_id, fmt=args.format, output_dir=args.output_dir, filename=args.filename))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
