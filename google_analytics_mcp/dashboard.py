"""Roshi's Google Analytics Studio — Dark-Gold 3-Column Local Web Dashboard.

Canonical URL: `https://roshi.analytics.local/` (port `8827`, `auto_start=False`).
Features:
  - Midnight navy (`#08101c`), metallic gold (`#d4a853`), sky cyan (`#38bdf8`) 3-column Studio UI.
  - Zen Mokugyo & Mallet loader (`/assets/mokugyo.png`, `/assets/mokugyo-mallet.png`) + toast feedback.
  - Strict canonical-origin PWA guard (`https://roshi.analytics.local`) for `/sw.js` & Install App.
  - Interactive GA4 Accounts/Properties/Streams, Tag Auditor (`G-...`/`GTM-...`/privacy flags),
    Vault FTS5 Search & SHA-256 Exports, Policy inspector, and Intranet (LAN) QR sharing.
"""

from __future__ import annotations

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DISPLAY_NAME, __version__


def render_dashboard_html() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="theme-color" content="#08101c" />
<title>{DISPLAY_NAME} — Local GA4 &amp; Tag Studio</title>
<link rel="manifest" href="/manifest.webmanifest" />
<link rel="icon" type="image/png" href="/assets/logo.png" />
<style>
  :root {{
    --bg: #08101c;
    --bg-card: #0e1829;
    --bg-elev: #132138;
    --border: rgba(212, 168, 83, 0.24);
    --border-soft: rgba(148, 163, 184, 0.16);
    --text: #e6eef8;
    --muted: #93a4bc;
    --gold: #d4a853;
    --gold-bright: #f3d285;
    --cyan: #38bdf8;
    --ok: #34d399;
    --warn: #fbbf24;
    --err: #f87171;
    color-scheme: dark;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ max-width: 100%; overflow-x: hidden; }}
  body {{
    margin: 0; min-height: 100vh;
    background: radial-gradient(circle at 18% 0%, #122139 0%, #08101c 58%);
    color: var(--text);
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; overflow-wrap: anywhere; word-break: break-word; }}
  pre, code {{ max-width: 100%; overflow-wrap: anywhere; }}
  header {{
    position: sticky; top: 0; z-index: 20;
    backdrop-filter: blur(12px);
    background: rgba(8, 16, 28, 0.9);
    border-bottom: 1px solid var(--border);
    padding: 10px 18px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  }}
  .brand {{ display: flex; align-items: center; gap: 11px; min-width: 0; max-width: 100%; }}
  .brand > div {{ min-width: 0; }}
  .brand img {{ width: 38px; height: 38px; object-fit: contain; flex-shrink: 0; }}
  .brand h1 {{ margin: 0; font-size: 16px; color: #f8fafc; overflow-wrap: anywhere; }}
  .brand small {{ display: block; font-size: 11.5px; color: var(--muted); overflow-wrap: anywhere; }}
  .hdr-actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .pill {{
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
    border-radius: 999px; font-size: 11.5px; font-weight: 700;
    border: 1px solid var(--border-soft); background: rgba(19, 33, 56, 0.85); color: var(--text);
  }}
  .pill.ok {{ color: var(--ok); border-color: rgba(52, 211, 153, 0.35); background: rgba(52, 211, 153, 0.12); }}
  .pill.warn {{ color: var(--warn); border-color: rgba(251, 191, 36, 0.38); background: rgba(251, 191, 36, 0.12); }}
  .pill.err {{ color: var(--err); border-color: rgba(248, 113, 113, 0.38); background: rgba(248, 113, 113, 0.12); }}
  .pill.cyan {{ color: var(--cyan); border-color: rgba(56, 189, 248, 0.36); background: rgba(56, 189, 248, 0.12); }}
  button, .btn {{
    cursor: pointer; border-radius: 9px; padding: 7px 12px; font-size: 12.5px; font-weight: 600;
    border: 1px solid var(--border-soft); background: var(--bg-elev); color: var(--text);
    transition: border-color 0.15s ease, background 0.15s ease;
  }}
  button:hover {{ border-color: var(--gold); }}
  button:disabled {{ opacity: 0.55; cursor: not-allowed; }}
  button.gold {{
    background: linear-gradient(135deg, #d4a853, #e8c67c); color: #08101c; border-color: transparent; font-weight: 700;
  }}
  button.cyan {{ background: rgba(56, 189, 248, 0.16); border-color: rgba(56, 189, 248, 0.45); color: #7dd3fc; }}
  nav.tabs {{
    display: flex; gap: 6px; padding: 10px 18px 0; border-bottom: 1px solid var(--border-soft); overflow-x: auto;
  }}
  nav.tabs button {{
    background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 8px 8px 0 0;
    padding: 8px 14px; color: var(--muted); font-weight: 600; white-space: nowrap;
  }}
  nav.tabs button.active {{ color: var(--gold-bright); border-bottom-color: var(--gold); background: rgba(212, 168, 83, 0.08); }}
  .studio-grid {{
    max-width: 1480px; width: 100%; margin: 0 auto; padding: 16px 18px 44px;
    display: grid; gap: 16px; grid-template-columns: 270px minmax(0, 1fr) 310px; align-items: start;
  }}
  .studio-grid > * {{ min-width: 0; max-width: 100%; }}
  @media (max-width: 1120px) {{
    .studio-grid {{ grid-template-columns: minmax(0, 1fr); padding: 12px 12px 36px; }}
  }}
  .card {{
    background: linear-gradient(180deg, rgba(16, 28, 48, 0.94), rgba(11, 20, 35, 0.96));
    border: 1px solid var(--border-soft); border-radius: 14px; padding: 15px 16px;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.32); margin-bottom: 14px;
    min-width: 0; max-width: 100%;
  }}
  .card.gold-edge {{ border-color: var(--border); }}
  .card h2 {{ margin: 0 0 10px; font-size: 14px; color: var(--gold-bright); }}
  .kv {{ display: grid; grid-template-columns: 118px 1fr; gap: 5px 8px; font-size: 12.5px; }}
  .kv .k {{ color: var(--muted); }}
  .kv .v {{ color: var(--text); word-break: break-word; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}
  .table-wrap {{ overflow-x: auto; max-width: 100%; border: 1px solid var(--border-soft); border-radius: 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid rgba(148, 163, 184, 0.1); }}
  th {{ background: rgba(8, 16, 28, 0.72); color: var(--muted); font-size: 11px; text-transform: uppercase; }}
  input, select, textarea {{
    width: 100%; padding: 8px 10px; border-radius: 8px;
    border: 1px solid var(--border-soft); background: #08101c; color: var(--text); font-size: 13px;
  }}
  input:focus, textarea:focus {{ outline: none; border-color: var(--gold); }}
  label {{ display: block; font-size: 11.5px; color: var(--muted); margin-bottom: 4px; }}
  .row {{ display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); margin-bottom: 10px; }}
  .toast {{
    position: fixed; right: 18px; bottom: 18px; z-index: 90; max-width: 420px;
    padding: 12px 15px; border-radius: 11px; background: #0f1c31; border: 1px solid var(--gold);
    color: var(--text); font-size: 12.5px; box-shadow: 0 18px 40px rgba(0,0,0,0.55); display: none;
  }}
  #mokugyo-overlay {{
    position: fixed; inset: 0; z-index: 80; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 12px;
    background: rgba(8, 16, 28, 0.84); backdrop-filter: blur(6px);
  }}
  .moku-stage {{ position: relative; width: 116px; height: 96px; display: flex; align-items: center; justify-content: center; }}
  .moku-bell {{ width: 78px; height: auto; filter: drop-shadow(0 8px 18px rgba(212,168,83,0.3)); animation: mokuPulse 1.15s ease-in-out infinite; }}
  .moku-mallet {{ position: absolute; width: 64px; right: 2px; top: 0; transform-origin: 82% 80%; animation: malletTap 1.15s ease-in-out infinite; }}
  .moku-ring {{ position: absolute; width: 72px; height: 72px; border-radius: 50%; border: 2px solid rgba(56,189,248,0.55); opacity: 0; animation: mokuRipple 1.15s ease-out infinite; }}
  @keyframes malletTap {{ 0%,100%{{transform:rotate(14deg)}} 42%{{transform:rotate(-16deg)}} 58%{{transform:rotate(8deg)}} }}
  @keyframes mokuPulse {{ 0%,40%,100%{{transform:scale(1)}} 46%{{transform:scale(1.04,0.96)}} }}
  @keyframes mokuRipple {{ 0%,40%{{transform:scale(0.65);opacity:0}} 48%{{opacity:0.75}} 100%{{transform:scale(1.65);opacity:0}} }}
</style>
</head>
<body>
<div id="mokugyo-overlay">
  <div class="moku-stage">
    <div class="moku-ring"></div>
    <img class="moku-bell" src="/assets/mokugyo.png" alt="Mokugyo" />
    <img class="moku-mallet" src="/assets/mokugyo-mallet.png" alt="Mallet" />
  </div>
  <div style="color:var(--gold-bright);font-weight:700;font-size:13px;">Loading Roshi's Google Analytics Studio…</div>
</div>

<header>
  <div class="brand">
    <img src="/assets/logo.png" alt="Roshi Google Analytics" />
    <div>
      <h1>{DISPLAY_NAME} <span class="mono" style="font-size:12px;color:var(--muted);">v{__version__}</span></h1>
      <small>GA4 Admin &amp; Data API · Measurement Protocol v2 · gtag.js Auditor · SHA-256 FTS5 Vault · <span class="mono">{CANONICAL_URL}</span></small>
    </div>
  </div>
  <div class="hdr-actions">
    <span class="pill cyan" id="pill-hosting">local_only</span>
    <span class="pill ok" id="pill-vault">Vault Ready</span>
    <span class="pill" id="pill-policy">PII Guard: ON</span>
    <button id="btn-refresh" class="gold">Refresh</button>
    <button id="btn-install-app" style="display:none;" class="cyan">Install App</button>
  </div>
</header>

<nav class="tabs">
  <button class="active" data-tab="overview">Overview</button>
  <button data-tab="properties">Properties &amp; Streams</button>
  <button data-tab="auditor">Tag Auditor</button>
  <button data-tab="vault">Vault &amp; Exports</button>
  <button data-tab="hosting">Hosting &amp; Policy</button>
</nav>

<div class="studio-grid">
  <!-- Left Rail -->
  <aside>
    <div class="card gold-edge">
      <h2>Vault Telemetry</h2>
      <div class="kv" id="kv-vault">
        <div class="k">Properties</div><div class="v" id="cnt-props">0</div>
        <div class="k">Streams</div><div class="v" id="cnt-streams">0</div>
        <div class="k">Tag Audits</div><div class="v" id="cnt-audits">0</div>
        <div class="k">Reports</div><div class="v" id="cnt-reports">0</div>
        <div class="k">Exports</div><div class="v" id="cnt-exports">0</div>
      </div>
    </div>
    <div class="card">
      <h2>Connected Credentials</h2>
      <div id="accounts-list" style="font-size:12.5px;color:var(--muted);">Loading…</div>
    </div>
  </aside>

  <!-- Center Workspace -->
  <main>
    <section class="tab-panel active" id="tab-overview">
      <div class="card gold-edge" id="onboarding-card">
        <h2>Local-First GA4 &amp; Tag Sanctuary</h2>
        <p style="margin:0 0 12px;color:var(--muted);font-size:13px;">
          Zero-cloud credential storage (DPAPI / PBKDF2), non-focus-stealing TWiN's Bridge inspection,
          strict <span class="mono">dry_run=True</span> write protection, and SHA-256 FTS5 analytics archival.
        </p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="gold" onclick="switchTab('auditor')">Audit Site gtag.js</button>
          <button class="cyan" onclick="switchTab('vault')">Search Vault</button>
          <button onclick="switchTab('hosting')">LAN QR &amp; Policy</button>
        </div>
      </div>
      <div class="card">
        <h2>Recent Reports</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Report ID</th><th>Property</th><th>Type</th><th>Rows</th><th>SHA-256</th></tr></thead>
            <tbody id="tbl-reports"><tr><td colspan="5" style="color:var(--muted);">No reports vaulted yet.</td></tr></tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="tab-panel" id="tab-properties">
      <div class="card">
        <h2>Synced GA4 Properties</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Property ID</th><th>Name</th><th>Type</th><th>Time Zone</th><th>Currency</th></tr></thead>
            <tbody id="tbl-props"><tr><td colspan="5" style="color:var(--muted);">No properties synced yet.</td></tr></tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <h2>Web Data Streams</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Property</th><th>Stream</th><th>Measurement ID</th><th>Default URI</th></tr></thead>
            <tbody id="tbl-streams"><tr><td colspan="4" style="color:var(--muted);">No streams synced yet.</td></tr></tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="tab-panel" id="tab-auditor">
      <div class="card gold-edge">
        <h2>Live Site GA4 &amp; Privacy Tag Auditor</h2>
        <div class="row">
          <div>
            <label>Site URL (https://...)</label>
            <input id="audit-url" placeholder="https://example.org" />
          </div>
          <div>
            <label>Expected Measurement ID (optional)</label>
            <input id="audit-mid" placeholder="G-XXXXXXXXXX" />
          </div>
        </div>
        <div style="margin-bottom:10px;">
          <label>Or paste inline HTML snippet (optional offline audit)</label>
          <textarea id="audit-html" rows="3" placeholder="&lt;script async src='https://www.googletagmanager.com/gtag/js?id=G-...'&gt;&lt;/script&gt;"></textarea>
        </div>
        <button id="btn-run-audit" class="gold">Run Tag Audit</button>
      </div>
      <div class="card">
        <h2>Recent Tag Audits</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>URL</th><th>Status</th><th>Measurement IDs</th><th>GTM IDs</th><th>Issues</th></tr></thead>
            <tbody id="tbl-audits"><tr><td colspan="5" style="color:var(--muted);">No audits recorded yet.</td></tr></tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="tab-panel" id="tab-vault">
      <div class="card">
        <h2>SQLite FTS5 Vault Search</h2>
        <div style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;">
          <input id="vault-q" style="flex:1 1 160px;min-width:0;" placeholder="Search properties, streams, G-... tags, reports..." />
          <button id="btn-search-vault" class="gold">Search</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Record ID</th><th>Property</th><th>Title / Snippet</th></tr></thead>
            <tbody id="tbl-search"><tr><td colspan="4" style="color:var(--muted);">Enter a query to search the FTS5 vault.</td></tr></tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="tab-panel" id="tab-hosting">
      <div class="card gold-edge" id="hosting-card">
        <h2>Hosting &amp; Intranet (LAN) QR</h2>
        <div class="kv" id="kv-hosting" style="margin-bottom:12px;">
          <div class="k">Canonical URL</div><div class="v mono">{CANONICAL_URL}</div>
          <div class="k">Mode</div><div class="v" id="host-mode">local_only</div>
          <div class="k">Auth Token</div><div class="v mono" id="host-tok">none</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button id="btn-enable-lan" class="gold">Enable Intranet (LAN)</button>
          <button id="btn-disable-lan">Local Only</button>
          <button id="btn-rotate-tok" class="cyan">Rotate Token</button>
        </div>
      </div>
      <div class="card">
        <h2>Privacy &amp; Safety Policy</h2>
        <div class="kv" id="kv-policy">
          <div class="k">Locked via CLI</div><div class="v" id="pol-locked">false</div>
          <div class="k">PII Query Guard</div><div class="v" id="pol-pii">true</div>
          <div class="k">Ignored Props</div><div class="v" id="pol-ignored">0</div>
        </div>
      </div>
    </section>
  </main>

  <!-- Right Rail -->
  <aside>
    <div class="card">
      <h2>Ecosystem Status</h2>
      <div class="kv" id="kv-eco">
        <div class="k">Server Manager</div><div class="v" id="eco-sm">checking…</div>
        <div class="k">Agent Board</div><div class="v" id="eco-ab">checking…</div>
        <div class="k">Speech</div><div class="v" id="eco-sp">checking…</div>
        <div class="k">Auto-Start</div><div class="v">false (on-demand)</div>
      </div>
    </div>
    <div class="card">
      <h2>Quick CLI Commands</h2>
      <pre style="margin:0;padding:10px;border-radius:8px;background:#050b14;font-size:11.5px;overflow:auto;color:#cbd5e1;">roshi-google-analytics-cli doctor
roshi-google-analytics-cli policy lock
roshi-google-analytics-cli verify-tags https://example.org
roshi-google-analytics-cli vault search "G-"</pre>
    </div>
  </aside>
</div>

<div class="toast" id="toast"></div>

<script>
const CANONICAL_ORIGIN = "https://{CANONICAL_HOSTNAME}";
let deferredPrompt = null;

if (window.location.origin === CANONICAL_ORIGIN && "serviceWorker" in navigator) {{
  navigator.serviceWorker.register("/sw.js").catch(() => {{}});
}}
window.addEventListener("beforeinstallprompt", (ev) => {{
  if (window.location.origin !== CANONICAL_ORIGIN) return;
  ev.preventDefault();
  deferredPrompt = ev;
  const btn = document.getElementById("btn-install-app");
  if (btn) btn.style.display = "inline-flex";
}});
document.getElementById("btn-install-app").addEventListener("click", async () => {{
  if (!deferredPrompt) return;
  deferredPrompt.prompt();
  await deferredPrompt.userChoice;
  deferredPrompt = null;
}});

function toast(msg, err = false) {{
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = err ? "var(--err)" : "var(--gold)";
  el.style.display = "block";
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => {{ el.style.display = "none"; }}, 3600);
}}

function switchTab(name) {{
  document.querySelectorAll("nav.tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
}}
document.querySelectorAll("nav.tabs button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

function esc(s) {{
  return String(s ?? "").replace(/[&<>\\"']/g, (c) => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '\\"': "&quot;", "'": "&#39;" }}[c]));
}}

async function refreshState() {{
  try {{
    const r = await fetch("/api/v1/state", {{ cache: "no-store" }});
    const d = await r.json();
    const counts = (d.vault && d.vault.counts) || {{}};
    document.getElementById("cnt-props").textContent = counts.properties ?? 0;
    document.getElementById("cnt-streams").textContent = counts.streams ?? 0;
    document.getElementById("cnt-audits").textContent = counts.tag_audits ?? 0;
    document.getElementById("cnt-reports").textContent = counts.reports ?? 0;
    document.getElementById("cnt-exports").textContent = counts.exports ?? 0;

    const accts = d.accounts || [];
    document.getElementById("accounts-list").innerHTML = accts.length
      ? accts.map((a) => `<div style="padding:6px 0;border-bottom:1px solid var(--border-soft);"><strong>${{esc(a.label)}}</strong><br/><span class="mono" style="font-size:11px;color:var(--cyan);">${{esc(a.auth_type)}}</span> · ${{esc(a.email_hint)}}</div>`).join("")
      : "No credentials added yet.";

    const props = d.properties || [];
    document.getElementById("tbl-props").innerHTML = props.length
      ? props.map((p) => `<tr><td class="mono">${{esc(p.property_id)}}</td><td>${{esc(p.display_name)}}</td><td>${{esc(p.property_type)}}</td><td>${{esc(p.time_zone)}}</td><td>${{esc(p.currency_code)}}</td></tr>`).join("")
      : `<tr><td colspan="5" style="color:var(--muted);">No properties synced yet.</td></tr>`;

    const streams = d.streams || [];
    document.getElementById("tbl-streams").innerHTML = streams.length
      ? streams.map((s) => `<tr><td class="mono">${{esc(s.property_id)}}</td><td>${{esc(s.display_name)}}</td><td class="mono">${{esc(s.measurement_id)}}</td><td>${{esc(s.default_uri)}}</td></tr>`).join("")
      : `<tr><td colspan="4" style="color:var(--muted);">No streams synced yet.</td></tr>`;

    const reports = d.reports || [];
    document.getElementById("tbl-reports").innerHTML = reports.length
      ? reports.map((rp) => `<tr><td class="mono">${{esc(rp.report_id)}}</td><td class="mono">${{esc(rp.property_id)}}</td><td>${{esc(rp.report_type)}}</td><td>${{rp.row_count}}</td><td class="mono">${{esc((rp.sha256 || "").slice(0, 12))}}</td></tr>`).join("")
      : `<tr><td colspan="5" style="color:var(--muted);">No reports vaulted yet.</td></tr>`;

    const audits = d.audits || [];
    document.getElementById("tbl-audits").innerHTML = audits.length
      ? audits.map((au) => `<tr><td>${{esc(au.url)}}</td><td><span class="pill ${{au.passed ? "ok" : "err"}}">${{au.passed ? "PASS" : "ISSUE"}}</span></td><td class="mono">${{esc((au.measurement_ids || []).join(", "))}}</td><td class="mono">${{esc((au.gtm_ids || []).join(", "))}}</td><td>${{esc((au.issues || []).join("; ") || "OK")}}</td></tr>`).join("")
      : `<tr><td colspan="5" style="color:var(--muted);">No audits recorded yet.</td></tr>`;

    const h = d.hosting || {{}};
    document.getElementById("pill-hosting").textContent = h.mode || "local_only";
    document.getElementById("host-mode").textContent = h.mode || "local_only";
    document.getElementById("host-tok").textContent = h.token_preview || "none";

    const pol = d.policy || {{}};
    document.getElementById("pill-policy").textContent = `PII Guard: ${{pol.pii_query_guard ? "ON" : "OFF"}}`;
    document.getElementById("pol-locked").textContent = String(!!pol.locked);
    document.getElementById("pol-pii").textContent = String(!!pol.pii_query_guard);
    document.getElementById("pol-ignored").textContent = String((pol.ignored_properties || []).length);

    const eco = d.ecosystem || {{}};
    document.getElementById("eco-sm").textContent = eco.server_manager_online ? "online" : "offline";
    document.getElementById("eco-ab").textContent = eco.agent_board_online ? "online" : "offline";
    document.getElementById("eco-sp").textContent = eco.speech_daemon_online ? "online" : "offline";
  }} catch (e) {{
    toast("Refresh failed: " + e.message, true);
  }} finally {{
    const ov = document.getElementById("mokugyo-overlay");
    if (ov) ov.style.display = "none";
  }}
}}

document.getElementById("btn-refresh").addEventListener("click", refreshState);
document.getElementById("btn-run-audit").addEventListener("click", async () => {{
  const url = document.getElementById("audit-url").value.trim();
  const expected_measurement_id = document.getElementById("audit-mid").value.trim();
  const html = document.getElementById("audit-html").value;
  if (!url && !html.trim()) return toast("Provide a URL or HTML snippet to audit.", true);
  const r = await fetch("/api/v1/tag-audit", {{
    method: "POST",
    headers: {{ "Content-Type": "application/json" }},
    body: JSON.stringify({{ urls: url ? [url] : [], html, expected_measurement_id }}),
  }});
  const d = await r.json();
  if (!r.ok) return toast(d.error || "Audit failed", true);
  toast(`Audited ${{d.audited_count}} target(s): ${{d.passed_count}} passed.`);
  refreshState();
}});

document.getElementById("btn-search-vault").addEventListener("click", async () => {{
  const q = document.getElementById("vault-q").value.trim();
  const r = await fetch("/api/v1/vault/search?q=" + encodeURIComponent(q));
  const d = await r.json();
  const rows = d.results || [];
  document.getElementById("tbl-search").innerHTML = rows.length
    ? rows.map((x) => `<tr><td>${{esc(x.record_type)}}</td><td class="mono">${{esc(x.record_id)}}</td><td class="mono">${{esc(x.property_id)}}</td><td><strong>${{esc(x.title)}}</strong><br/><small style="color:var(--muted);">${{esc(x.snippet)}}</small></td></tr>`).join("")
    : `<tr><td colspan="4" style="color:var(--muted);">No matching vault records.</td></tr>`;
}});

async function postHosting(payload) {{
  const r = await fetch("/api/v1/hosting", {{
    method: "POST",
    headers: {{ "Content-Type": "application/json" }},
    body: JSON.stringify(payload),
  }});
  const d = await r.json();
  if (!r.ok) return toast(d.error || "Hosting update failed", true);
  toast("Hosting updated: " + (d.mode || "ok"));
  refreshState();
}}
document.getElementById("btn-enable-lan").addEventListener("click", () => postHosting({{ mode: "intranet", require_auth: true }}));
document.getElementById("btn-disable-lan").addEventListener("click", () => postHosting({{ mode: "local_only" }}));
document.getElementById("btn-rotate-tok").addEventListener("click", () => postHosting({{ rotate_token: true }}));

refreshState();
setInterval(() => {{ if (!document.hidden) refreshState(); }}, 15000);
</script>
</body>
</html>"""
