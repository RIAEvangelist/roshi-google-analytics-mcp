"""Phase 3 WAI-ARIA 1.2 + Auto-Locale regression checks for site/, GA Studio, and LAN gate."""

from __future__ import annotations

import threading
import urllib.request
from pathlib import Path

import pytest

from google_analytics_mcp.daemon import build_analytics_http_server
from google_analytics_mcp.dashboard import render_dashboard_html
from google_analytics_mcp.lan_share import render_lan_signin_gate_html
from google_analytics_mcp.vault import AnalyticsVault

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = REPO_ROOT / "site"
HTML_PAGES = ["index.html", "capabilities.html", "setup.html", "security.html"]
LOCALES = ["en", "es", "fr", "de", "ja", "ko", "zh", "ar", "pt", "hi"]


def test_site_pages_have_wai_aria_and_i18n() -> None:
    for page_name in HTML_PAGES:
        text = (SITE_DIR / page_name).read_text(encoding="utf-8")
        assert '<html lang="en" dir="ltr">' in text, f"{page_name} missing html lang/dir"
        assert 'class="skip-link" href="#main-content"' in text, f"{page_name} missing skip link"
        assert '<header class="site-header" role="banner">' in text, f"{page_name} missing banner"
        assert '<nav class="nav-actions" aria-label="Primary navigation">' in text, f"{page_name} missing nav"
        assert '<main id="main-content" class="wrap" tabindex="-1">' in text, f"{page_name} missing main landmark"
        assert 'id="site-live-status"' in text and 'aria-live="polite"' in text, f"{page_name} missing live region"
        assert '<footer role="contentinfo">' in text, f"{page_name} missing contentinfo"
        assert 'id="site-lang-select"' in text, f"{page_name} missing language selector"
        assert 'id="nav-toggle"' in text and 'aria-controls="nav-links"' in text, f"{page_name} missing nav toggle"
        assert '<script src="i18n.js" defer></script>' in text, f"{page_name} missing deferred i18n.js"
        for loc in LOCALES:
            assert f'value="{loc}"' in text, f"{page_name} missing locale option {loc}"

    cap_text = (SITE_DIR / "capabilities.html").read_text(encoding="utf-8")
    assert 'class="table-wrap"' in cap_text
    assert "<caption" in cap_text
    assert '<th scope="col">' in cap_text


def test_site_styles_and_i18n_js_contracts() -> None:
    css = (SITE_DIR / "styles.css").read_text(encoding="utf-8")
    assert ".skip-link" in css
    assert ":focus-visible" in css
    assert ".table-wrap" in css
    assert "@media (max-width: 760px)" in css
    assert "@media (prefers-reduced-motion: reduce)" in css

    js = (SITE_DIR / "i18n.js").read_text(encoding="utf-8")
    assert "Intl.Locale" in js
    assert "navigator.languages" in js
    assert '"rtl"' in js
    for loc in LOCALES:
        assert f"    {loc}: {{" in js, f"i18n.js missing dictionary {loc}"


def test_studio_html_has_wai_aria_and_auto_locale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWIN_ROSHI_HOME", str(tmp_path / "twin-root"))
    monkeypatch.setenv("ROSHI_GOOGLE_ANALYTICS_HOME", str(tmp_path / "ga-home"))
    monkeypatch.setenv("ROSHI_GA_HOME", str(tmp_path / "ga-home"))
    monkeypatch.setenv("ROSHI_SERVER_MANAGER_HOME", str(tmp_path / "sm-home"))
    monkeypatch.setenv("ROSHI_SERVER_MANAGER_AUTO_REGISTER", "0")

    html_doc = render_dashboard_html()
    assert '<html lang="en" dir="ltr">' in html_doc
    assert 'class="skip-link" href="#mainStage"' in html_doc
    assert '<header role="banner">' in html_doc
    assert 'id="studioLangSelect"' in html_doc
    assert 'id="studioTabs"' in html_doc and 'role="tablist"' in html_doc
    assert ":focus-visible" in html_doc
    assert "@media (prefers-reduced-motion: reduce)" in html_doc
    assert "Intl.Locale" in html_doc
    assert "navigator.languages" in html_doc
    for tab in ["overview", "properties", "auditor", "vault", "hosting"]:
        assert f'id="tab-btn-{tab}"' in html_doc
    for loc in LOCALES:
        assert f'value="{loc}"' in html_doc

    v = AnalyticsVault()
    srv, port, _ = build_analytics_http_server(vault=v, host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            body = resp.read().decode("utf-8")
            assert 'id="studioLangSelect"' in body
            assert 'id="studioTabs"' in body
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_lan_gate_html_has_wai_aria_and_auto_locale() -> None:
    gate_html = render_lan_signin_gate_html(
        "Roshi's Google Analytics Studio",
        canonical_hostname="roshi.analytics.local",
    ).decode("utf-8")
    assert '<html lang="en" dir="ltr">' in gate_html
    assert 'class="skip-link" href="#main-gate"' in gate_html
    assert '<main id="main-gate"' in gate_html
    assert '<label class="sr-only" for="tok-input"' in gate_html
    assert 'id="err-box" role="alert" aria-live="polite"' in gate_html
    assert 'id="status-msg" role="status" aria-live="polite"' in gate_html
    assert 'id="gate-lang-select"' in gate_html
    assert ":focus-visible" in gate_html
    assert "@media (prefers-reduced-motion: reduce)" in gate_html
    assert "Intl.Locale" in gate_html
    assert "navigator.languages" in gate_html
    for loc in LOCALES:
        assert f'value="{loc}"' in gate_html
