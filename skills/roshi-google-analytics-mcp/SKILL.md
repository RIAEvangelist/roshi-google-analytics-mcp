---
name: roshi-google-analytics-mcp
description: >-
  100% local Google Analytics 4 (GA4) Admin & Data API, Measurement Protocol v2,
  gtag.js/GTM tag auditor, TWiN's Bridge web helper, and SHA-256 SQLite FTS5
  analytics vault served at https://roshi.analytics.local/. Use when inspecting
  GA4 accounts/properties/streams, running standard/realtime/rollup reports,
  validating Measurement Protocol events, auditing live site gtag/GTM tags and
  privacy flags, searching vaulted analytics reports, or exporting CSV/JSON.
---

# Roshi's Google Analytics MCP

Canonical Studio URL: `https://roshi.analytics.local/` (port `8827`, `auto_start=False` on-demand).

## Recommended Workflow

1. **Diagnose First**: Run `analytics_doctor()` to inspect encrypted accounts, vault counts, policy status, TWiN's Bridge readiness, and daemon/ecosystem health.
2. **Connect Credentials Safely**:
   - Service Account JSON or OAuth 2.0 credentials via `manage_accounts(action="add_service_account"|"add_oauth", ...)` (DPAPI / PBKDF2 encrypted outside source repos).
   - Or attach via TWiN's Bridge (`manage_accounts(action="connect_bridge")`) without stealing browser window focus.
3. **Inspect GA4 Topology & Quotas**:
   - `manage_properties(action="list_accounts"|"list_properties"|"list_streams"|"list_key_events"|"list_custom_definitions"|"get_quotas")`
   - Any Admin mutation (`create_stream`, `create_key_event`, `create_custom_dimension`) defaults to `dry_run=True, confirm=False`.
4. **Run Reports & Multi-Property Rollups**:
   - `run_ga4_report(property_id="...", metrics=[...], dimensions=[...], report_type="standard"|"realtime"|"rollup")`
   - Export SHA-256 verified CSV/JSON via `export_report(...)` or search vaulted data via `search_vault(...)`.
5. **Audit Site Tags & Measurement Protocol v2**:
   - `verify_site_tags(urls=[...], expected_measurement_id="G-...")` checks `G-...` tags, `GTM-...` containers, and privacy flags (`allow_google_signals`, `allow_ad_personalization_signals`, Consent Mode).
   - `send_mp_event(..., debug=True, dry_run=True, confirm=False)` validates against `/debug/mp/collect` before any live `/mp/collect` hit.
6. **Studio & Hosting**: Use `manage_hosting(...)` (`local_only` default, opt-in `intranet` with QR pairing) and `open_dashboard()`.
