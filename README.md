# Roshi's Google Analytics MCP (`roshi-google-analytics-mcp`)

<p align="center">
  <img src="assets/roshi-google-analytics-mcp-header.png" alt="Roshi's Google Analytics MCP" width="100%" />
</p>

100% local-first **Google Analytics 4 (GA4) Admin & Data API**, **Measurement Protocol v2**, **`gtag.js` / GTM Tag Auditor**, **TWiN's Bridge** hybrid web helper, **SHA-256 SQLite FTS5 analytics vault**, standalone **CLI**, and **dark-gold Studio dashboard** (`https://roshi.analytics.local/`).

- **Canonical URL:** `https://roshi.analytics.local/` (default port `8827`, `auto_start=False` on-demand via Server Manager)
- **Storage Root:** `%LOCALAPPDATA%\TWiN\Roshi-MCP\google-analytics\` (`state/`, `vault/`, `exports/`, `logs/`)
- **License:** MIT — see [LICENSE](LICENSE) · **Storefront:** [roshi.thewizardnexus.com](https://roshi.thewizardnexus.com/)
- **Documentation Source:** [site/index.html](site/index.html) ([Capabilities](site/capabilities.html) · [Security](site/security.html) · [Setup](site/setup.html)) · [The Wizard Nexus](https://thewizardnexus.com/)

## Key Capabilities

- **GA4 Admin API v1beta (`analyticsadmin.googleapis.com`):** List/sync account summaries, properties, web data streams, `G-...` Measurement IDs, custom dimensions/metrics, key events, and Data API property quotas. All Admin writes (`create_stream`, `create_key_event`, `create_custom_dimension`) default to `dry_run=True, confirm=False`.
- **GA4 Data API v1beta (`analyticsdata.googleapis.com`):** `run_report`, `run_realtime_report`, and multi-property `run_rollup_report` across TWiN properties with CSV/JSON SHA-256 exports.
- **Measurement Protocol v2:** Safe `/debug/mp/collect` payload validation by default; live `/mp/collect` requires `debug=False, dry_run=False, confirm=True`.
- **Live Site `gtag.js` & GTM Tag Auditor (`verify_site_tags`):** Checks `G-...` Measurement IDs, `GTM-...` containers, `allow_google_signals`, `allow_ad_personalization_signals`, and Google Consent Mode defaults with SSRF guardrails.
- **Encrypted Credential Storage & CLI-Locked Policy:** Windows DPAPI (`CryptProtectData`) + PBKDF2-HMAC-SHA256 fallback (`0o600` `.vault_key`), CLI-lockable privacy & PII query guard (`PolicyLockedError`, `PolicyViolationError`).
- **Smart App Control / Avast Safe:** Zero runtime PE `.exe` cloning or resource patching.
- **Local-Only by Default + Opt-In Intranet QR:** Binds `127.0.0.1` by default; opt-in `intranet` mode requires `rsh_...` Bearer token + offline SVG QR pairing.

## Quick Start

```bash
git clone https://github.com/RIAEvangelist/roshi-google-analytics-mcp.git
cd roshi-google-analytics-mcp
pip install -e .
roshi-google-analytics-cli doctor
```

Or run zero-config via the stdlib bootstrapper:

```bash
python bootstrap_mcp.py --cli doctor
```

## MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `analytics_doctor` | Health, storage, accounts, vault counts, policy, bridge & ecosystem check |
| `manage_accounts` | DPAPI/PBKDF2 encrypted Service Account / OAuth setup & TWiN's Bridge check |
| `manage_properties` | GA4 accounts, properties, streams, custom defs, key events, quotas & guarded writes |
| `run_ga4_report` | Standard, realtime, and multi-property rollup reports archived to FTS5 vault |
| `verify_site_tags` | Audit live URLs or HTML for `G-...`, `GTM-...`, and privacy/consent flags |
| `send_mp_event` | Validate (`/debug/mp/collect`) or confirm-send (`/mp/collect`) MP v2 events |
| `manage_policy` | Inspect/update privacy policy (blocked when locked via CLI) |
| `search_vault` | Full-text SQLite FTS5 search across properties, streams, reports & audits |
| `import_ga4_export` | Import downloaded GA4 CSV/JSON reports into the SHA-256 FTS5 vault |
| `export_report` | Export vaulted reports to CSV or JSON with SHA-256 checksums |
| `delete_vault_artifact` | Dry-run-guarded removal of vaulted records (`dry_run=False, confirm=True`) |
| `manage_hosting` | Studio daemon lifecycle & `local_only` / `intranet` LAN QR mode |
| `open_dashboard` | Launch chromeless desktop Studio at `https://roshi.analytics.local/` |

## Accessibility & Internationalization (WAI-ARIA 1.2 + 10 Locales)

Both the documentation site ([`site/i18n.js`](site/i18n.js)) and the local Analytics Studio & Intranet sign-in experience ([`google_analytics_mcp/dashboard.py`](google_analytics_mcp/dashboard.py), [`google_analytics_mcp/hosting.py`](google_analytics_mcp/hosting.py), [`google_analytics_mcp/lan_share.py`](google_analytics_mcp/lan_share.py)) support standards-based accessibility and browser locale detection:

- **WAI-ARIA 1.2 & Keyboard Ergonomics:** Semantic landmarks, skip-to-content navigation, accessible labels/live status announcements, responsive mobile navigation, and keyboard focus management.
- **10 Languages with RTL Support (`Intl.Locale`):** Browser auto-detection and switcher support for `en`, `es`, `fr`, `de`, `ja`, `ko`, `zh`, `ar` (RTL `dir="rtl"`), `pt`, and `hi`.

## The Wizard Nexus & Roshi Ecosystem

**Roshi's Google Analytics MCP** (`v0.1.0`) is built by **RIAEvangelist (Roshi)** as part of **The Wizard Nexus (TWiN)** local-first AI & telemetry integrity ecosystem:

- **The Wizard Nexus:** [https://thewizardnexus.com/](https://thewizardnexus.com/) · **Technology & Architecture:** [https://thewizardnexus.com/technology.html](https://thewizardnexus.com/technology.html)
- **Roshi MCP Environment & Storefront:** [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/)
- **Companion TWiN Platforms:** **Redress** ([https://redress.thewizardnexus.com/](https://redress.thewizardnexus.com/)) · **Sentinel** ([https://sentinel.thewizardnexus.com/](https://sentinel.thewizardnexus.com/)) · **PreCrisis** ([https://precrisis.ai/](https://precrisis.ai/))
- **Local Documentation Site Source:** [site/index.html](site/index.html) (`https://roshi.analytics.local/` Studio)

## License

MIT © [RIAEvangelist (Roshi)](LICENSE) — see [LICENSE](LICENSE). Commercial storefront & ecosystem information: [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/).
