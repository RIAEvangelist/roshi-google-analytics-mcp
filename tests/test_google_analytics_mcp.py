"""Comprehensive isolated tests for Roshi's Google Analytics MCP."""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from google_analytics_mcp import (
    CANONICAL_HOSTNAME,
    CANONICAL_URL,
    DEFAULT_DASHBOARD_PORT,
    DISPLAY_NAME,
    PLUGIN_ID,
    __version__,
)
from google_analytics_mcp.config import (
    get_default_config_dir,
    get_default_exports_dir,
    get_default_logs_dir,
    get_default_vault_dir,
    get_service_root,
)
from google_analytics_mcp.crypto import (
    SecretCryptoError,
    decrypt_json_payload,
    encrypt_json_payload,
)
from google_analytics_mcp.daemon import build_analytics_http_server
from google_analytics_mcp.ga_client import AnalyticsAccountStore, GoogleAnalyticsClient
from google_analytics_mcp.hosting import enable_intranet, get_hosting_status, rotate_token
from google_analytics_mcp.policy import (
    AnalyticsPolicy,
    PolicyLockedError,
    PolicyViolationError,
    load_policy,
    save_policy,
)
from google_analytics_mcp.process_identity import (
    apply_current_process_identity,
    ensure_branded_launcher,
    stamp_windows_exe_identity,
)
from google_analytics_mcp.server import (
    analytics_doctor,
    export_report,
    import_ga4_export,
    manage_accounts,
    manage_hosting,
    manage_policy,
    manage_properties,
    run_ga4_report,
    search_vault,
    send_mp_event,
    verify_site_tags,
)
from google_analytics_mcp.vault import AnalyticsVault


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "twin_roshi"
    monkeypatch.setenv("TWIN_ROSHI_HOME", str(root))
    monkeypatch.delenv("ROSHI_GOOGLE_ANALYTICS_HOME", raising=False)
    return root


def _generate_test_rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def test_identity_constants_and_isolated_storage(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert PLUGIN_ID == "roshi-google-analytics-mcp"
    assert DISPLAY_NAME == "Roshi's Google Analytics MCP"
    assert CANONICAL_HOSTNAME == "roshi.analytics.local"
    assert CANONICAL_URL == "https://roshi.analytics.local/"
    assert DEFAULT_DASHBOARD_PORT == 8827
    assert __version__ == "0.1.0"

    assert get_service_root() == (isolated_env / "google-analytics").resolve()
    assert get_default_config_dir() == (isolated_env / "google-analytics" / "state").resolve()
    assert get_default_vault_dir() == (isolated_env / "google-analytics" / "vault").resolve()
    assert get_default_exports_dir() == (isolated_env / "google-analytics" / "exports").resolve()
    assert get_default_logs_dir() == (isolated_env / "google-analytics" / "logs").resolve()

    custom = isolated_env / "custom_ga"
    monkeypatch.setenv("ROSHI_GOOGLE_ANALYTICS_HOME", str(custom))
    assert get_service_root() == custom.resolve()


def test_process_identity_is_smart_app_control_safe(tmp_path: Path) -> None:
    venv_dir = tmp_path / "venv"
    (venv_dir / "Scripts").mkdir(parents=True, exist_ok=True)
    fake_py = venv_dir / "Scripts" / "python.exe"
    fake_py.write_bytes(b"MZ")

    assert stamp_windows_exe_identity(fake_py, display_name=DISPLAY_NAME) is False
    launcher, _ = ensure_branded_launcher(
        plugin_id=PLUGIN_ID,
        display_name=DISPLAY_NAME,
        venv_dir=venv_dir,
    )
    assert launcher.exists()
    # Must NEVER clone an unsigned executable next to python.exe on Windows
    assert not (venv_dir / "Scripts" / f"{PLUGIN_ID}.exe").exists()
    ident = apply_current_process_identity(PLUGIN_ID, DISPLAY_NAME)
    assert ident["pe_mutation_disabled"] is True


def test_crypto_roundtrip_and_tamper_detection(isolated_env: Path) -> None:
    cfg = get_default_config_dir()
    secret = {"client_email": "ga@test.iam.gserviceaccount.com", "private_key": "SECRET-KEY-MATERIAL"}
    env_pbkdf2 = encrypt_json_payload(secret, config_dir=cfg, force_pbkdf2=True)
    assert env_pbkdf2["scheme"] == "hmac-ctr-sha256-v1"
    assert decrypt_json_payload(env_pbkdf2, config_dir=cfg) == secret

    tampered = dict(env_pbkdf2)
    tampered["ct"] = "AAAA" + tampered["ct"][4:]
    with pytest.raises(SecretCryptoError):
        decrypt_json_payload(tampered, config_dir=cfg)

    env_native = encrypt_json_payload(secret, config_dir=cfg)
    assert decrypt_json_payload(env_native, config_dir=cfg) == secret


def test_account_store_masks_secrets(isolated_env: Path) -> None:
    pem = _generate_test_rsa_pem()
    store = AnalyticsAccountStore()
    saved = store.add_service_account(
        label="TWiN GA4 Prod",
        service_account_json={
            "client_email": "ga-reader@twin-proj.iam.gserviceaccount.com",
            "private_key": pem,
            "project_id": "twin-proj",
        },
        set_default=True,
    )
    assert saved["is_default"] is True
    assert saved["secret_configured"] is True
    listed = store.list_accounts()
    assert len(listed) == 1
    assert "private_key" not in json.dumps(listed)


def test_policy_cli_lock_and_pii_guards(isolated_env: Path) -> None:
    cfg = get_default_config_dir()
    pol = AnalyticsPolicy(
        locked=True,
        pii_query_guard=True,
        ignored_properties=["999000111"],
        ignored_paths=["/private-admin"],
        ignored_dimensions=["customUserEmail"],
    )
    save_policy(pol, cfg, from_cli=True)

    with pytest.raises(PolicyLockedError):
        save_policy(AnalyticsPolicy(locked=False), cfg, from_cli=False)

    loaded = load_policy(cfg)
    assert loaded.locked is True
    with pytest.raises(PolicyViolationError):
        loaded.assert_property_allowed("properties/999000111")
    with pytest.raises(PolicyViolationError):
        loaded.assert_dimensions_allowed(["email"])
    with pytest.raises(PolicyViolationError):
        loaded.assert_mp_payload_safe({"events": [{"name": "signup", "params": {"user": "alice@example.com"}}]})

    redacted = loaded.redact_text("Contact bob@example.org or 123-45-6789")
    assert "bob@example.org" not in redacted
    assert "123-45-6789" not in redacted


def test_ga_client_admin_data_rollup_mp_and_tag_audit(isolated_env: Path) -> None:
    pem = _generate_test_rsa_pem()
    v = AnalyticsVault()
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url:
            return httpx.Response(200, json={"access_token": "tok_test_123", "expires_in": 3600})
        if url.endswith("/accountSummaries"):
            return httpx.Response(
                200,
                json={
                    "accountSummaries": [
                        {
                            "account": "accounts/1001",
                            "displayName": "TWiN Org",
                            "propertySummaries": [
                                {"property": "properties/111", "displayName": "Site A", "propertyType": "PROPERTY_TYPE_ORDINARY"},
                                {"property": "properties/222", "displayName": "Site B", "propertyType": "PROPERTY_TYPE_ORDINARY"},
                            ],
                        }
                    ]
                },
            )
        if url.endswith("/properties/111/dataStreams"):
            return httpx.Response(
                200,
                json={
                    "dataStreams": [
                        {
                            "name": "properties/111/dataStreams/9001",
                            "type": "WEB_DATA_STREAM",
                            "displayName": "Web A",
                            "webStreamData": {"measurementId": "G-AAAA1111", "defaultUri": "https://site-a.example"},
                        }
                    ]
                },
            )
        if request.method == "POST" and url.endswith("/properties/111/keyEvents"):
            return httpx.Response(200, json={"name": "properties/111/keyEvents/k1", "eventName": "sign_up"})
        if url.endswith("/properties/111:runReport"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("limit") == 1 and body.get("dateRanges", [{}])[0].get("startDate") == "yesterday":
                return httpx.Response(200, json={"propertyQuota": {"tokensPerDay": {"consumed": 2, "remaining": 24998}}})
            return httpx.Response(
                200,
                json={
                    "dimensionHeaders": [{"name": "date"}],
                    "metricHeaders": [{"name": "activeUsers"}, {"name": "screenPageViews"}],
                    "rows": [{"dimensionValues": [{"value": "20261224"}], "metricValues": [{"value": "10"}, {"value": "30"}]}],
                    "propertyQuota": {"tokensPerDay": {"consumed": 3, "remaining": 24997}},
                },
            )
        if url.endswith("/properties/222:runReport"):
            return httpx.Response(
                200,
                json={
                    "dimensionHeaders": [{"name": "date"}],
                    "metricHeaders": [{"name": "activeUsers"}, {"name": "screenPageViews"}],
                    "rows": [{"dimensionValues": [{"value": "20261224"}], "metricValues": [{"value": "15"}, {"value": "45"}]}],
                },
            )
        if url.endswith("/properties/111:runRealtimeReport"):
            return httpx.Response(
                200,
                json={
                    "dimensionHeaders": [{"name": "unifiedScreenName"}],
                    "metricHeaders": [{"name": "activeUsers"}],
                    "rows": [{"dimensionValues": [{"value": "Home"}], "metricValues": [{"value": "4"}]}],
                },
            )
        if "/debug/mp/collect" in url:
            return httpx.Response(200, json={"validationMessages": []})
        if "/mp/collect" in url:
            return httpx.Response(204)
        if url == "https://site-a.example/":
            html = (
                "<script async src='https://www.googletagmanager.com/gtag/js?id=G-AAAA1111'></script>"
                "<script>gtag('consent','default',{'ad_storage':'denied'});"
                "gtag('config','G-AAAA1111',{'allow_google_signals':false,'allow_ad_personalization_signals':false});</script>"
            )
            return httpx.Response(200, text=html)
        return httpx.Response(404, json={"error": "not mocked"})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = GoogleAnalyticsClient(vault=v, http_client=http_client)
    client.accounts.add_service_account(
        label="Test SA",
        service_account_json={"client_email": "ga@test.iam.gserviceaccount.com", "private_key": pem},
        set_default=True,
    )

    summaries = client.list_account_summaries()
    assert len(summaries["properties"]) == 2

    streams = client.list_streams("111")
    assert streams["streams"][0]["webStreamData"]["measurementId"] == "G-AAAA1111"

    # Guarded Admin write defaults to dry_run_preview
    preview = client.create_key_event(property_id="111", event_name="sign_up")
    assert preview["status"] == "dry_run_preview"
    created = client.create_key_event(property_id="111", event_name="sign_up", dry_run=False, confirm=True)
    assert created["status"] == "created"

    quotas = client.get_property_quotas("111")
    assert quotas["property_quota"]["tokensPerDay"]["remaining"] == 24998

    rollup = client.run_rollup_report(property_ids=["111", "222"], dimensions=["date"], metrics=["activeUsers", "screenPageViews"])
    assert rollup["row_count"] == 1
    assert rollup["rows"][0]["activeUsers"] == 25
    assert rollup["rows"][0]["screenPageViews"] == 75
    assert rollup["rows"][0]["property_count"] == 2

    rt = client.run_realtime_report(property_id="111")
    assert rt["rows"][0]["activeUsers"] == 4

    # MP debug validation works; live requires dry_run=False + confirm=True
    mp_dbg = client.send_mp_event(
        measurement_id="G-AAAA1111",
        api_secret="sec_123",
        client_id="555.666",
        events=[{"name": "page_view", "params": {"page_location": "https://site-a.example/"}}],
    )
    assert mp_dbg["status"] == "ok"
    assert mp_dbg["mode"] == "debug_validate"

    mp_prev = client.send_mp_event(
        measurement_id="G-AAAA1111",
        api_secret="sec_123",
        client_id="555.666",
        events=[{"name": "purchase", "params": {}}],
        debug=False,
    )
    assert mp_prev["status"] == "dry_run_preview"

    mp_live = client.send_mp_event(
        measurement_id="G-AAAA1111",
        api_secret="sec_123",
        client_id="555.666",
        events=[{"name": "purchase", "params": {}}],
        debug=False,
        dry_run=False,
        confirm=True,
    )
    assert mp_live["status"] == "ok"
    assert mp_live["mode"] == "live_collect"

    # Tag verifier + SSRF check
    tag_res = client.verify_site_tags(
        urls=["https://site-a.example/", "http://169.254.169.254/latest/meta-data/"],
        expected_measurement_id="G-AAAA1111",
    )
    assert tag_res["audited_count"] == 2
    assert tag_res["passed_count"] == 1
    assert tag_res["audits"][0]["privacy_flags"]["allow_google_signals"] is False
    assert tag_res["audits"][0]["privacy_flags"]["consent_mode_default_present"] is True
    assert "SSRF" in tag_res["audits"][1]["issues"][0]

    # FTS5 search & CSV/JSON export
    hits = v.search(query="G-AAAA1111")
    assert len(hits) >= 1
    exp = v.export_report(report_id=rollup["vault"]["report_id"], fmt="csv")
    assert Path(exp["file_path"]).is_file()
    assert len(exp["sha256"]) == 64


def test_vault_offline_import_and_delete_guard(isolated_env: Path, tmp_path: Path) -> None:
    csv_path = tmp_path / "ga4_export.csv"
    csv_path.write_text(
        "# Property: 123456\nPage path,Views,Active users\n/docs,120,45\n/pricing,80,30\n",
        encoding="utf-8",
    )
    v = AnalyticsVault()
    imp = v.import_ga4_export(csv_path, property_id="123456", label="Docs Report")
    assert imp["status"] == "imported"
    assert imp["row_count"] == 2

    prev = v.delete_vault_artifact(record_type="report", record_id=imp["report_id"])
    assert prev["status"] == "dry_run_preview"
    deleted = v.delete_vault_artifact(record_type="report", record_id=imp["report_id"], dry_run=False, confirm=True)
    assert deleted["status"] == "deleted"
    assert deleted["deleted_rows"] == 1


def test_hosting_and_daemon_auth_and_qr(isolated_env: Path) -> None:
    v = AnalyticsVault()
    srv, port, _ = build_analytics_http_server(vault=v, host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 1. Health endpoint open on loopback
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/v1/health")
        r = c.getresponse()
        body = json.loads(r.read().decode("utf-8"))
        assert r.status == 200
        assert body["plugin_id"] == PLUGIN_ID

        # 2. Local-only rejects non-loopback X-Forwarded-For
        c.request("GET", "/api/v1/state", headers={"X-Forwarded-For": "192.168.1.50"})
        r2 = c.getresponse()
        r2.read()
        assert r2.status == 403

        # 3. Enable intranet -> enforces Bearer token + serves QR + dark-gold LAN sign-in gate
        st = enable_intranet(v.config_dir, require_auth=True, port=port)
        assert st["mode"] == "intranet"
        assert st["token_configured"] is True
        assert "rsh_" in st["token_preview"]

        c.request("GET", "/", headers={"X-Forwarded-For": "192.168.1.50"})
        r_gate = c.getresponse()
        gate_html = r_gate.read().decode("utf-8")
        assert r_gate.status == 401
        assert "INTRANET (LAN) ACCESS" in gate_html

        c.request("GET", "/api/v1/hosting/share")
        r_share = c.getresponse()
        share_data = json.loads(r_share.read().decode("utf-8"))
        assert r_share.status == 200
        assert share_data["intranet_enabled"] is True
        assert "<svg" in share_data["qr_svg"]

        # Extract token via loopback-only hosting endpoint & pair cookie
        c.request("GET", "/api/v1/hosting?reveal_token=1")
        tok = json.loads(c.getresponse().read().decode("utf-8"))["token"]
        c.request(
            "POST",
            "/api/v1/lan/pair",
            body=json.dumps({"token": tok}),
            headers={"Content-Type": "application/json", "X-Forwarded-For": "192.168.1.50"},
        )
        r_pair = c.getresponse()
        r_pair.read()
        assert r_pair.status == 200
        cookie_hdr = r_pair.getheader("Set-Cookie") or ""
        assert "roshi_lan_session=" in cookie_hdr
        cookie_pair = cookie_hdr.split(";", 1)[0]

        c.request("GET", "/api/v1/state", headers={"Cookie": cookie_pair, "X-Forwarded-For": "192.168.1.50"})
        r_ok = c.getresponse()
        r_ok.read()
        assert r_ok.status == 200

        # Rotating token invalidates old cookie
        rotate_token(v.config_dir, port=port)
        c.request("GET", "/api/v1/state", headers={"Cookie": cookie_pair, "X-Forwarded-For": "192.168.1.50"})
        r_inv = c.getresponse()
        r_inv.read()
        assert r_inv.status == 401
        c.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_mcp_tool_wrappers_smoke(isolated_env: Path, tmp_path: Path) -> None:
    doc = json.loads(analytics_doctor())
    assert doc["status"] == "ok"
    assert doc["canonical_url"] == CANONICAL_URL

    tag = json.loads(
        verify_site_tags(
            html="<script async src='https://www.googletagmanager.com/gtag/js?id=G-SMOKE99'></script>",
            label="https://smoke.example",
            expected_measurement_id="G-SMOKE99",
        )
    )
    assert tag["passed_count"] == 1

    sv = json.loads(search_vault(query="G-SMOKE99"))
    assert sv["count"] >= 1

    csv_file = tmp_path / "sample.csv"
    csv_file.write_text("pagePath,activeUsers\n/,42\n", encoding="utf-8")
    imp = json.loads(import_ga4_export(str(csv_file), property_id="777", label="Smoke CSV"))
    assert imp["status"] == "imported"

    exp = json.loads(export_report(report_id=imp["report_id"], fmt="json"))
    assert exp["status"] == "exported"
    assert Path(exp["file_path"]).is_file()

    host = json.loads(manage_hosting(action="status"))
    assert host["hosting"]["mode"] == "local_only"
    assert "bearer_token" not in json.dumps(host)

    pol = json.loads(manage_policy(action="status"))
    assert pol["policy"]["pii_query_guard"] is True

    accts = json.loads(manage_accounts(action="list"))
    assert accts["accounts"] == []

    props = json.loads(manage_properties(action="list_properties"))
    assert props["status"] == "ok"


def test_dashboard_html_js_syntax_and_responsive_css(isolated_env: Path, tmp_path: Path) -> None:
    v = AnalyticsVault()
    srv, port, _ = build_analytics_http_server(vault=v, host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/")
        resp = c.getresponse()
        html = resp.read().decode("utf-8")
        c.close()
    finally:
        srv.shutdown()
        srv.server_close()

    assert resp.status == 200
    assert '""": "&quot;"' not in html
    assert ".studio-grid > * { min-width: 0;" in html
    assert "overflow-wrap: anywhere;" in html

    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.DOTALL | re.IGNORECASE)
    assert len(scripts) >= 1
    node_bin = shutil.which("node")
    if node_bin:
        for idx, code in enumerate(scripts):
            js_file = tmp_path / f"dashboard_script_{idx}.js"
            js_file.write_text(code, encoding="utf-8")
            proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
            assert proc.returncode == 0, f"JS syntax error in script #{idx}: {proc.stderr}"


def test_verify_site_tags_blocks_ssrf_open_redirects_and_cgnat(isolated_env: Path) -> None:
    v = AnalyticsVault()
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url == "https://public.example/redir-local":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1:8827/api/v1/hosting/share"})
        if url == "https://public.example/redir-cgnat":
            return httpx.Response(302, headers={"Location": "http://100.64.0.1/internal"})
        if url == "https://public.example/old":
            return httpx.Response(302, headers={"Location": "https://public.example/new"})
        if url == "https://public.example/new":
            return httpx.Response(
                200,
                text="<script async src='https://www.googletagmanager.com/gtag/js?id=G-REDIR99'></script>",
            )
        return httpx.Response(500, text="unexpected internal fetch")

    # Even if caller passes a client with follow_redirects=True, verify_site_tags MUST enforce per-hop SSRF checks
    http_client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    client = GoogleAnalyticsClient(vault=v, http_client=http_client)

    res = client.verify_site_tags(
        urls=[
            "https://public.example/redir-local",
            "https://public.example/redir-cgnat",
            "http://100.64.0.1/direct",
            "http://[::ffff:127.0.0.1]/mapped",
            "https://public.example/old",
        ],
        expected_measurement_id="G-REDIR99",
    )
    assert res["audited_count"] == 5
    assert res["passed_count"] == 1
    assert res["failed_count"] == 4

    for idx in range(4):
        assert res["audits"][idx]["passed"] is False
        assert "SSRF" in res["audits"][idx]["issues"][0]
        assert "raw_snippet" not in res["audits"][idx]

    assert res["audits"][4]["passed"] is True
    assert res["audits"][4]["final_url"] == "https://public.example/new"
    assert not any("127.0.0.1" in u or "100.64.0.1" in u for u in requested_urls)
