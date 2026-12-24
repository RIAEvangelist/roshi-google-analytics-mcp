"""GA4 Admin API v1beta, Data API v1beta, Measurement Protocol v2, and gtag.js Tag Auditor.

Features:
  - DPAPI / PBKDF2-encrypted Service Account JSON and OAuth 2.0 credential storage.
  - Pure-cryptography RS256 Service Account JWT assertion exchange + OAuth refresh flow.
  - GA4 Admin API v1beta (`accountSummaries`, `properties`, `dataStreams`, `customDimensions`,
    `customMetrics`, `keyEvents`) with strict `dry_run=True` & `confirm=True` mutation guards.
  - GA4 Data API v1beta (`runReport`, `runRealtimeReport`, multi-property rollup, `propertyQuota`).
  - Measurement Protocol v2 (`/debug/mp/collect` validation + confirm-guarded `/mp/collect`).
  - Live/offline `gtag.js` & GTM tag verifier with privacy flag checks & SSRF guardrails.
"""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import json
import re
import socket
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from .config import (
    GA4_ADMIN_BASE,
    GA4_DATA_BASE,
    GA4_MP_COLLECT_URL,
    GA4_MP_DEBUG_URL,
    GOOGLE_OAUTH_TOKEN_URL,
    atomic_write_text,
    ensure_private_dir,
    get_default_config_dir,
    mask_secret,
)
from .crypto import read_encrypted_json, write_encrypted_json
from .policy import AnalyticsPolicy, PolicyViolationError, load_policy, normalize_property_id
from .vault import AnalyticsVault

GA4_READONLY_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
GA4_EDIT_SCOPE = "https://www.googleapis.com/auth/analytics.edit"

_MEASUREMENT_ID_RE = re.compile(r"\bG-[A-Z0-9]{4,16}\b")
_GTM_ID_RE = re.compile(r"\bGTM-[A-Z0-9]{4,16}\b")
_GTAG_SCRIPT_RE = re.compile(r"googletagmanager\.com/gtag/js\?[^\"']*?\bid=(G-[A-Z0-9]{4,16})", re.IGNORECASE)
_GTAG_CONFIG_RE = re.compile(
    r"gtag\(\s*['\"]config['\"]\s*,\s*['\"](G-[A-Z0-9]{4,16})['\"](?:\s*,\s*(\{[^}]*\}))?",
    re.IGNORECASE | re.DOTALL,
)
_BOOL_FLAG_RE_TEMPLATE = r"['\"]?{flag}['\"]?\s*:\s*(true|false)"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _slug_id(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return clean or f"acct-{int(time.time())}"


def _is_non_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_public_http_url(url: str) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False, f"Unsupported URL scheme {parsed.scheme!r}; only http/https allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname."
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False, f"Refusing SSRF-sensitive local hostname {host!r}."
    try:
        ip = ipaddress.ip_address(host)
        if _is_non_public_ip(ip):
            return False, f"Refusing SSRF-sensitive IP address {host!r}."
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                cand = info[4][0]
                ip = ipaddress.ip_address(cand)
                if _is_non_public_ip(ip):
                    return False, f"Host {host!r} resolves to non-public IP {cand!r}."
        except OSError:
            pass
    return True, ""


class AnalyticsAccountStore:
    """Manages encrypted GA4 Service Account and OAuth credentials outside source repos."""

    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = ensure_private_dir(Path(config_dir or get_default_config_dir()))
        self.secrets_dir = ensure_private_dir(self.config_dir / "secrets")
        self.index_path = self.config_dir / "accounts.json"

    def _load_index(self) -> dict[str, Any]:
        if self.index_path.is_file():
            try:
                raw = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("accounts"), list):
                    return raw
            except Exception:
                pass
        return {"default_account_id": "", "accounts": []}

    def _save_index(self, data: dict[str, Any]) -> None:
        atomic_write_text(self.index_path, json.dumps(data, indent=2) + "\n", private=True)

    def _secret_path(self, account_id: str) -> Path:
        return self.secrets_dir / f"{_slug_id(account_id)}.enc.json"

    def list_accounts(self) -> list[dict[str, Any]]:
        idx = self._load_index()
        default_id = str(idx.get("default_account_id") or "")
        out: list[dict[str, Any]] = []
        for item in idx.get("accounts", []):
            aid = str(item.get("account_id") or "")
            out.append(
                {
                    "account_id": aid,
                    "label": str(item.get("label") or aid),
                    "auth_type": str(item.get("auth_type") or ""),
                    "email_hint": str(item.get("email_hint") or ""),
                    "is_default": aid == default_id,
                    "secret_configured": self._secret_path(aid).is_file(),
                    "created_at": str(item.get("created_at") or ""),
                }
            )
        return out

    def get_default_account_id(self) -> str:
        idx = self._load_index()
        default_id = str(idx.get("default_account_id") or "")
        if default_id:
            return default_id
        accts = idx.get("accounts", [])
        return str(accts[0].get("account_id") or "") if accts else ""

    def add_service_account(
        self,
        *,
        label: str,
        service_account_json: str | dict[str, Any] = "",
        service_account_path: str = "",
        account_id: str = "",
        set_default: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any]
        if isinstance(service_account_json, dict):
            payload = dict(service_account_json)
        elif service_account_path:
            payload = json.loads(Path(service_account_path).expanduser().resolve().read_text(encoding="utf-8"))
        elif service_account_json:
            payload = json.loads(service_account_json)
        else:
            raise ValueError("Provide `service_account_json` or `service_account_path`.")

        client_email = str(payload.get("client_email") or "").strip()
        private_key = str(payload.get("private_key") or "").strip()
        if not client_email or not private_key:
            raise ValueError("Service Account JSON must contain `client_email` and `private_key`.")

        aid = _slug_id(account_id or label or client_email.split("@")[0])
        write_encrypted_json(
            self._secret_path(aid),
            {
                "auth_type": "service_account",
                "client_email": client_email,
                "private_key": private_key,
                "token_uri": str(payload.get("token_uri") or GOOGLE_OAUTH_TOKEN_URL),
                "project_id": str(payload.get("project_id") or ""),
            },
            config_dir=self.config_dir,
        )
        return self._upsert_index(
            account_id=aid,
            label=label or client_email,
            auth_type="service_account",
            email_hint=client_email,
            set_default=set_default,
        )

    def add_oauth(
        self,
        *,
        label: str,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        email_hint: str = "",
        account_id: str = "",
        set_default: bool = False,
    ) -> dict[str, Any]:
        if not client_id.strip() or not client_secret.strip() or not refresh_token.strip():
            raise ValueError("OAuth requires `client_id`, `client_secret`, and `refresh_token`.")
        aid = _slug_id(account_id or label or email_hint or "oauth")
        write_encrypted_json(
            self._secret_path(aid),
            {
                "auth_type": "oauth2",
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "refresh_token": refresh_token.strip(),
                "token_uri": GOOGLE_OAUTH_TOKEN_URL,
            },
            config_dir=self.config_dir,
        )
        return self._upsert_index(
            account_id=aid,
            label=label or email_hint or aid,
            auth_type="oauth2",
            email_hint=email_hint or mask_secret(client_id),
            set_default=set_default,
        )

    def _upsert_index(
        self,
        *,
        account_id: str,
        label: str,
        auth_type: str,
        email_hint: str,
        set_default: bool,
    ) -> dict[str, Any]:
        idx = self._load_index()
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        accounts = [a for a in idx.get("accounts", []) if a.get("account_id") != account_id]
        entry = {
            "account_id": account_id,
            "label": label,
            "auth_type": auth_type,
            "email_hint": email_hint,
            "created_at": now,
        }
        accounts.append(entry)
        idx["accounts"] = accounts
        if set_default or not idx.get("default_account_id"):
            idx["default_account_id"] = account_id
        self._save_index(idx)
        return {
            **entry,
            "is_default": idx["default_account_id"] == account_id,
            "secret_configured": True,
        }

    def set_default(self, account_id: str) -> dict[str, Any]:
        idx = self._load_index()
        aid = _slug_id(account_id)
        if not any(a.get("account_id") == aid for a in idx.get("accounts", [])):
            raise KeyError(f"Unknown account_id: {account_id!r}")
        idx["default_account_id"] = aid
        self._save_index(idx)
        return {"default_account_id": aid}

    def remove_account(self, account_id: str) -> dict[str, Any]:
        idx = self._load_index()
        aid = _slug_id(account_id)
        before = len(idx.get("accounts", []))
        idx["accounts"] = [a for a in idx.get("accounts", []) if a.get("account_id") != aid]
        if idx.get("default_account_id") == aid:
            idx["default_account_id"] = idx["accounts"][0]["account_id"] if idx["accounts"] else ""
        self._save_index(idx)
        spath = self._secret_path(aid)
        if spath.is_file():
            spath.unlink()
        return {"removed": before > len(idx["accounts"]), "account_id": aid}

    def load_secret(self, account_id: str = "") -> dict[str, Any]:
        aid = _slug_id(account_id) if account_id else self.get_default_account_id()
        if not aid:
            raise RuntimeError("No Google Analytics account configured. Run `manage_accounts` first.")
        spath = self._secret_path(aid)
        if not spath.is_file():
            raise RuntimeError(f"Encrypted secret not found for account {aid!r}.")
        return read_encrypted_json(spath, config_dir=self.config_dir)


def _sign_service_account_jwt(
    *,
    client_email: str,
    private_key_pem: str,
    token_uri: str,
    scope: str,
) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": client_email,
        "scope": scope,
        "aud": token_uri,
        "iat": now,
        "exp": now + 3600,
    }
    signing_input = f"{_b64url(json.dumps(header, separators=(',', ':')).encode('utf-8'))}.{_b64url(json.dumps(claims, separators=(',', ':')).encode('utf-8'))}"
    key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    sig = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(sig)}"


class GoogleAnalyticsClient:
    """Client for GA4 Admin API v1beta, Data API v1beta, Measurement Protocol v2, and Site Tag Audits."""

    def __init__(
        self,
        *,
        vault: AnalyticsVault | None = None,
        http_client: httpx.Client | None = None,
        access_token_override: str = "",
        allow_private_audit_urls: bool = False,
    ) -> None:
        self.vault = vault or AnalyticsVault()
        self.accounts = AnalyticsAccountStore(self.vault.config_dir)
        self._http = http_client
        self._access_token_override = access_token_override
        self._allow_private_audit_urls = allow_private_audit_urls
        self._token_cache: dict[tuple[str, str], tuple[str, float]] = {}

    def _client(self) -> httpx.Client:
        if self._http is not None:
            return self._http
        return httpx.Client(timeout=20.0, follow_redirects=False)

    def _policy(self) -> AnalyticsPolicy:
        return load_policy(self.vault.config_dir)

    def _get_access_token(self, account_id: str = "", scope: str = GA4_READONLY_SCOPE) -> str:
        if self._access_token_override:
            return self._access_token_override
        aid = _slug_id(account_id) if account_id else self.accounts.get_default_account_id()
        cached = self._token_cache.get((aid, scope))
        if cached and cached[1] > time.time() + 60:
            return cached[0]

        sec = self.accounts.load_secret(aid)
        auth_type = sec.get("auth_type")
        token_uri = str(sec.get("token_uri") or GOOGLE_OAUTH_TOKEN_URL)

        if auth_type == "service_account":
            assertion = _sign_service_account_jwt(
                client_email=str(sec["client_email"]),
                private_key_pem=str(sec["private_key"]),
                token_uri=token_uri,
                scope=scope,
            )
            form = {
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            }
        elif auth_type == "oauth2":
            form = {
                "grant_type": "refresh_token",
                "client_id": str(sec["client_id"]),
                "client_secret": str(sec["client_secret"]),
                "refresh_token": str(sec["refresh_token"]),
            }
        else:
            raise RuntimeError(f"Unsupported auth_type: {auth_type!r}")

        client = self._client()
        close_after = self._http is None
        try:
            resp = client.post(token_uri, data=form)
            resp.raise_for_status()
            tok_data = resp.json()
        finally:
            if close_after:
                client.close()

        access_token = str(tok_data.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("OAuth token endpoint returned no access_token.")
        expires_in = int(tok_data.get("expires_in") or 3500)
        self._token_cache[(aid, scope)] = (access_token, time.time() + expires_in)
        return access_token

    def _api_request(
        self,
        method: str,
        url: str,
        *,
        account_id: str = "",
        scope: str = GA4_READONLY_SCOPE,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        token = self._get_access_token(account_id=account_id, scope=scope)
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        client = self._client()
        close_after = self._http is None
        try:
            resp = client.request(method, url, headers=headers, json=json_body, params=params)
            if resp.status_code >= 400:
                raise RuntimeError(f"Google Analytics API HTTP {resp.status_code}: {resp.text[:400]}")
            return resp.json() if resp.content else {}
        finally:
            if close_after:
                client.close()

    # ── GA4 Admin API v1beta ──

    def list_account_summaries(self, *, account_id: str = "", sync_to_vault: bool = True) -> dict[str, Any]:
        policy = self._policy()
        data = self._api_request("GET", f"{GA4_ADMIN_BASE}/accountSummaries", account_id=account_id)
        summaries = data.get("accountSummaries") or []
        accounts_out: list[dict[str, Any]] = []
        props_out: list[dict[str, Any]] = []
        for s in summaries:
            acct_name = str(s.get("account") or s.get("name") or "")
            acct_id = acct_name.removeprefix("accounts/")
            acct_obj = {
                "account_id": acct_id,
                "name": acct_name,
                "displayName": s.get("displayName") or acct_id,
            }
            if sync_to_vault:
                self.vault.upsert_account(acct_obj)
            accounts_out.append(acct_obj)
            for ps in s.get("propertySummaries") or []:
                pid = normalize_property_id(str(ps.get("property") or ""))
                if policy.is_property_ignored(pid, account_id=acct_id):
                    continue
                p_obj = {
                    "property_id": pid,
                    "name": f"properties/{pid}",
                    "account_id": acct_id,
                    "displayName": ps.get("displayName") or pid,
                    "propertyType": ps.get("propertyType") or "",
                }
                if sync_to_vault:
                    self.vault.upsert_property(p_obj, account_id=acct_id)
                props_out.append(p_obj)
        return {"status": "ok", "accounts": accounts_out, "properties": props_out}

    def get_property(self, property_id: str, *, account_id: str = "", sync_to_vault: bool = True) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        self._policy().assert_property_allowed(pid)
        data = self._api_request("GET", f"{GA4_ADMIN_BASE}/properties/{pid}", account_id=account_id)
        if sync_to_vault and data:
            self.vault.upsert_property(data)
        return {"status": "ok", "property": data}

    def list_streams(self, property_id: str, *, account_id: str = "", sync_to_vault: bool = True) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        self._policy().assert_property_allowed(pid)
        data = self._api_request("GET", f"{GA4_ADMIN_BASE}/properties/{pid}/dataStreams", account_id=account_id)
        streams = data.get("dataStreams") or []
        if sync_to_vault:
            for st in streams:
                self.vault.upsert_stream(st, pid)
        return {"status": "ok", "property_id": pid, "streams": streams}

    def list_custom_definitions(self, property_id: str, *, account_id: str = "") -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        self._policy().assert_property_allowed(pid)
        dims = self._api_request("GET", f"{GA4_ADMIN_BASE}/properties/{pid}/customDimensions", account_id=account_id)
        mets = self._api_request("GET", f"{GA4_ADMIN_BASE}/properties/{pid}/customMetrics", account_id=account_id)
        return {
            "status": "ok",
            "property_id": pid,
            "custom_dimensions": dims.get("customDimensions") or [],
            "custom_metrics": mets.get("customMetrics") or [],
        }

    def list_key_events(self, property_id: str, *, account_id: str = "") -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        self._policy().assert_property_allowed(pid)
        data = self._api_request("GET", f"{GA4_ADMIN_BASE}/properties/{pid}/keyEvents", account_id=account_id)
        return {"status": "ok", "property_id": pid, "key_events": data.get("keyEvents") or []}

    def create_data_stream(
        self,
        *,
        property_id: str,
        display_name: str,
        default_uri: str,
        account_id: str = "",
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        policy = self._policy()
        policy.assert_property_allowed(pid)
        policy.assert_admin_write_allowed("create_data_stream")
        body = {
            "type": "WEB_DATA_STREAM",
            "displayName": display_name,
            "webStreamData": {"defaultUri": default_uri},
        }
        if dry_run or not confirm:
            return {
                "status": "dry_run_preview",
                "action": "create_data_stream",
                "property_id": pid,
                "payload": body,
                "message": "Preview only. Pass dry_run=False and confirm=True to create this GA4 Web Data Stream.",
            }
        created = self._api_request(
            "POST",
            f"{GA4_ADMIN_BASE}/properties/{pid}/dataStreams",
            account_id=account_id,
            scope=GA4_EDIT_SCOPE,
            json_body=body,
        )
        self.vault.upsert_stream(created, pid)
        return {"status": "created", "property_id": pid, "stream": created}

    def create_key_event(
        self,
        *,
        property_id: str,
        event_name: str,
        counting_method: str = "ONCE_PER_EVENT",
        account_id: str = "",
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        policy = self._policy()
        policy.assert_property_allowed(pid)
        policy.assert_admin_write_allowed("create_key_event")
        body = {"eventName": event_name, "countingMethod": counting_method}
        if dry_run or not confirm:
            return {
                "status": "dry_run_preview",
                "action": "create_key_event",
                "property_id": pid,
                "payload": body,
                "message": "Preview only. Pass dry_run=False and confirm=True to create this GA4 Key Event.",
            }
        created = self._api_request(
            "POST",
            f"{GA4_ADMIN_BASE}/properties/{pid}/keyEvents",
            account_id=account_id,
            scope=GA4_EDIT_SCOPE,
            json_body=body,
        )
        return {"status": "created", "property_id": pid, "key_event": created}

    def create_custom_dimension(
        self,
        *,
        property_id: str,
        parameter_name: str,
        display_name: str,
        scope: str = "EVENT",
        description: str = "",
        account_id: str = "",
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        policy = self._policy()
        policy.assert_property_allowed(pid)
        policy.assert_admin_write_allowed("create_custom_dimension")
        body = {
            "parameterName": parameter_name,
            "displayName": display_name,
            "scope": scope,
            "description": description,
        }
        if dry_run or not confirm:
            return {
                "status": "dry_run_preview",
                "action": "create_custom_dimension",
                "property_id": pid,
                "payload": body,
                "message": "Preview only. Pass dry_run=False and confirm=True to create this GA4 Custom Dimension.",
            }
        created = self._api_request(
            "POST",
            f"{GA4_ADMIN_BASE}/properties/{pid}/customDimensions",
            account_id=account_id,
            scope=GA4_EDIT_SCOPE,
            json_body=body,
        )
        return {"status": "created", "property_id": pid, "custom_dimension": created}

    # ── GA4 Data API v1beta ──

    def _parse_data_rows(self, raw: dict[str, Any]) -> tuple[list[str], list[str], list[dict[str, Any]]]:
        dims = [str(h.get("name") or "") for h in (raw.get("dimensionHeaders") or [])]
        mets = [str(h.get("name") or "") for h in (raw.get("metricHeaders") or [])]
        parsed: list[dict[str, Any]] = []
        for row in raw.get("rows") or []:
            rec: dict[str, Any] = {}
            for idx, dv in enumerate(row.get("dimensionValues") or []):
                key = dims[idx] if idx < len(dims) else f"dim_{idx}"
                rec[key] = dv.get("value", "")
            for idx, mv in enumerate(row.get("metricValues") or []):
                key = mets[idx] if idx < len(mets) else f"metric_{idx}"
                val_raw = mv.get("value", "0")
                try:
                    rec[key] = int(val_raw) if str(val_raw).isdigit() else float(val_raw)
                except ValueError:
                    rec[key] = val_raw
            parsed.append(rec)
        return dims, mets, parsed

    def get_property_quotas(self, property_id: str, *, account_id: str = "") -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        self._policy().assert_property_allowed(pid)
        body = {
            "dateRanges": [{"startDate": "yesterday", "endDate": "today"}],
            "metrics": [{"name": "activeUsers"}],
            "limit": 1,
            "returnPropertyQuota": True,
        }
        raw = self._api_request(
            "POST",
            f"{GA4_DATA_BASE}/properties/{pid}:runReport",
            account_id=account_id,
            json_body=body,
        )
        return {"status": "ok", "property_id": pid, "property_quota": raw.get("propertyQuota") or {}}

    def run_report(
        self,
        *,
        property_id: str,
        metrics: list[str] | None = None,
        dimensions: list[str] | None = None,
        start_date: str = "28daysAgo",
        end_date: str = "today",
        limit: int = 100,
        save_to_vault: bool = True,
        account_id: str = "",
    ) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        policy = self._policy()
        policy.assert_property_allowed(pid)
        use_metrics = [m.strip() for m in (metrics or ["activeUsers", "screenPageViews"]) if m.strip()]
        use_dims = [d.strip() for d in (dimensions or ["pagePath"]) if d.strip()]
        policy.assert_dimensions_allowed(use_dims)

        body: dict[str, Any] = {
            "dateRanges": [{"startDate": start_date, "endDate": end_date}],
            "metrics": [{"name": m} for m in use_metrics],
            "dimensions": [{"name": d} for d in use_dims],
            "limit": max(1, min(int(limit), 10000)),
            "returnPropertyQuota": True,
        }
        raw = self._api_request(
            "POST",
            f"{GA4_DATA_BASE}/properties/{pid}:runReport",
            account_id=account_id,
            json_body=body,
        )
        hdr_dims, hdr_mets, rows = self._parse_data_rows(raw)
        saved_meta: dict[str, Any] = {}
        if save_to_vault:
            saved_meta = self.vault.save_report(
                property_id=pid,
                report_type="standard",
                title=f"GA4 Report {pid} ({start_date}..{end_date})",
                date_range=f"{start_date}..{end_date}",
                dimensions=hdr_dims or use_dims,
                metrics=hdr_mets or use_metrics,
                rows=rows,
            )
        return {
            "status": "ok",
            "property_id": pid,
            "report_type": "standard",
            "date_range": f"{start_date}..{end_date}",
            "dimensions": hdr_dims or use_dims,
            "metrics": hdr_mets or use_metrics,
            "row_count": len(rows),
            "rows": rows,
            "property_quota": raw.get("propertyQuota") or {},
            "vault": saved_meta,
        }

    def run_realtime_report(
        self,
        *,
        property_id: str,
        metrics: list[str] | None = None,
        dimensions: list[str] | None = None,
        limit: int = 100,
        save_to_vault: bool = True,
        account_id: str = "",
    ) -> dict[str, Any]:
        pid = normalize_property_id(property_id)
        policy = self._policy()
        policy.assert_property_allowed(pid)
        use_metrics = [m.strip() for m in (metrics or ["activeUsers"]) if m.strip()]
        use_dims = [d.strip() for d in (dimensions or ["unifiedScreenName"]) if d.strip()]
        policy.assert_dimensions_allowed(use_dims)

        body: dict[str, Any] = {
            "metrics": [{"name": m} for m in use_metrics],
            "dimensions": [{"name": d} for d in use_dims],
            "limit": max(1, min(int(limit), 10000)),
        }
        raw = self._api_request(
            "POST",
            f"{GA4_DATA_BASE}/properties/{pid}:runRealtimeReport",
            account_id=account_id,
            json_body=body,
        )
        hdr_dims, hdr_mets, rows = self._parse_data_rows(raw)
        saved_meta: dict[str, Any] = {}
        if save_to_vault:
            saved_meta = self.vault.save_report(
                property_id=pid,
                report_type="realtime",
                title=f"GA4 Realtime {pid}",
                date_range="realtime",
                dimensions=hdr_dims or use_dims,
                metrics=hdr_mets or use_metrics,
                rows=rows,
            )
        return {
            "status": "ok",
            "property_id": pid,
            "report_type": "realtime",
            "dimensions": hdr_dims or use_dims,
            "metrics": hdr_mets or use_metrics,
            "row_count": len(rows),
            "rows": rows,
            "vault": saved_meta,
        }

    def run_rollup_report(
        self,
        *,
        property_ids: list[str] | None = None,
        metrics: list[str] | None = None,
        dimensions: list[str] | None = None,
        start_date: str = "28daysAgo",
        end_date: str = "today",
        limit: int = 100,
        save_to_vault: bool = True,
        account_id: str = "",
    ) -> dict[str, Any]:
        """Aggregate GA4 Data API metrics across multiple properties cleanly."""
        policy = self._policy()
        targets = [normalize_property_id(p) for p in (property_ids or []) if normalize_property_id(p)]
        if not targets:
            targets = [p["property_id"] for p in self.vault.list_properties()]
        if not targets:
            raise ValueError("No target property_ids supplied and no properties synced in vault yet.")

        use_metrics = [m.strip() for m in (metrics or ["activeUsers", "screenPageViews"]) if m.strip()]
        use_dims = [d.strip() for d in (dimensions or ["date"]) if d.strip()]
        policy.assert_dimensions_allowed(use_dims)

        aggregated: dict[tuple[Any, ...], dict[str, Any]] = {}
        per_property: list[dict[str, Any]] = []

        for pid in targets:
            if policy.is_property_ignored(pid):
                per_property.append({"property_id": pid, "status": "skipped_by_policy"})
                continue
            try:
                res = self.run_report(
                    property_id=pid,
                    metrics=use_metrics,
                    dimensions=use_dims,
                    start_date=start_date,
                    end_date=end_date,
                    limit=limit,
                    save_to_vault=False,
                    account_id=account_id,
                )
                for row in res["rows"]:
                    key = tuple(row.get(d, "") for d in use_dims)
                    bucket = aggregated.get(key)
                    if bucket is None:
                        bucket = {d: row.get(d, "") for d in use_dims}
                        for m in use_metrics:
                            bucket[m] = 0
                        bucket["_properties"] = []
                        aggregated[key] = bucket
                    for m in use_metrics:
                        val = row.get(m, 0)
                        if isinstance(val, (int, float)):
                            bucket[m] = bucket[m] + val
                    if pid not in bucket["_properties"]:
                        bucket["_properties"].append(pid)
                per_property.append({"property_id": pid, "status": "ok", "row_count": res["row_count"]})
            except Exception as exc:
                per_property.append({"property_id": pid, "status": "error", "error": str(exc)})

        rollup_rows = []
        for bucket in aggregated.values():
            clean = dict(bucket)
            clean["property_count"] = len(clean.pop("_properties", []))
            rollup_rows.append(clean)
        if use_metrics:
            primary = use_metrics[0]
            rollup_rows.sort(key=lambda r: float(r.get(primary, 0) or 0), reverse=True)
        rollup_rows = rollup_rows[: max(1, int(limit))]

        saved_meta: dict[str, Any] = {}
        if save_to_vault:
            saved_meta = self.vault.save_report(
                property_id="rollup",
                report_type="rollup",
                title=f"GA4 Multi-Property Rollup ({len(targets)} properties, {start_date}..{end_date})",
                date_range=f"{start_date}..{end_date}",
                dimensions=use_dims,
                metrics=use_metrics,
                rows=rollup_rows,
            )
        return {
            "status": "ok",
            "report_type": "rollup",
            "property_ids": targets,
            "per_property": per_property,
            "dimensions": use_dims,
            "metrics": use_metrics,
            "row_count": len(rollup_rows),
            "rows": rollup_rows,
            "vault": saved_meta,
        }

    # ── Measurement Protocol v2 ──

    def send_mp_event(
        self,
        *,
        measurement_id: str,
        api_secret: str,
        client_id: str,
        events: list[dict[str, Any]],
        user_properties: dict[str, Any] | None = None,
        debug: bool = True,
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Validate (`/debug/mp/collect`) or fire (`/mp/collect`) a GA4 Measurement Protocol v2 event."""
        mid = str(measurement_id or "").strip()
        if not mid.startswith("G-"):
            raise ValueError(f"Expected GA4 Measurement ID starting with 'G-', got {mid!r}.")
        if not api_secret.strip():
            raise ValueError("Measurement Protocol `api_secret` is required.")
        if not events:
            raise ValueError("At least one event dict is required.")

        payload: dict[str, Any] = {"client_id": str(client_id), "events": events}
        if user_properties:
            payload["user_properties"] = user_properties

        policy = self._policy()
        policy.assert_mp_payload_safe(payload)

        primary_event = str(events[0].get("name") or "custom_event")
        if not debug and (dry_run or not confirm):
            return {
                "status": "dry_run_preview",
                "mode": "live_collect",
                "measurement_id": mid,
                "event_count": len(events),
                "message": "Preview only. Pass debug=True to validate safely against /debug/mp/collect, or dry_run=False and confirm=True to send a live event.",
            }

        if dry_run and debug:
            # In dry_run + debug, still let callers know we can either preview or hit debug endpoint;
            # hitting /debug/mp/collect is non-mutating and never records production GA4 data.
            target_url = GA4_MP_DEBUG_URL
            mode = "debug_validate"
        elif debug:
            target_url = GA4_MP_DEBUG_URL
            mode = "debug_validate"
        else:
            target_url = GA4_MP_COLLECT_URL
            mode = "live_collect"

        client = self._client()
        close_after = self._http is None
        try:
            resp = client.post(
                target_url,
                params={"measurement_id": mid, "api_secret": api_secret.strip()},
                json=payload,
            )
            body_data: dict[str, Any] = {}
            if resp.content:
                try:
                    body_data = resp.json()
                except Exception:
                    body_data = {"raw": resp.text[:400]}
        finally:
            if close_after:
                client.close()

        validation_messages = body_data.get("validationMessages") if isinstance(body_data, dict) else None
        status = "ok" if resp.status_code < 400 and not validation_messages else "validation_issues"
        vault_meta = self.vault.save_mp_event(
            measurement_id=mid,
            client_id=client_id,
            event_name=primary_event,
            mode=mode,
            status=status,
            validation={"http_status": resp.status_code, "response": body_data},
        )
        return {
            "status": status,
            "mode": mode,
            "http_status": resp.status_code,
            "measurement_id": mid,
            "validation_messages": validation_messages or [],
            "vault": vault_meta,
        }

    # ── Live Measurement Tag / gtag.js Auditor ──

    @staticmethod
    def inspect_html_tags(
        *,
        url: str,
        html_text: str,
        status_code: int = 200,
        final_url: str = "",
        expected_measurement_id: str = "",
    ) -> dict[str, Any]:
        """Parse HTML for GA4 `G-...` tags, GTM containers, and privacy/consent flags."""
        script_ids = _GTAG_SCRIPT_RE.findall(html_text)
        all_g_ids = _MEASUREMENT_ID_RE.findall(html_text)
        measurement_ids: list[str] = []
        for mid in [*script_ids, *all_g_ids]:
            if mid not in measurement_ids:
                measurement_ids.append(mid)

        gtm_ids: list[str] = []
        for gid in _GTM_ID_RE.findall(html_text):
            if gid not in gtm_ids:
                gtm_ids.append(gid)

        def _extract_bool(flag: str) -> bool | None:
            m = re.search(_BOOL_FLAG_RE_TEMPLATE.format(flag=re.escape(flag)), html_text, re.IGNORECASE)
            if not m:
                return None
            return m.group(1).lower() == "true"

        has_consent_default = bool(
            re.search(r"gtag\(\s*['\"]consent['\"]\s*,\s*['\"]default['\"]", html_text, re.IGNORECASE)
        )
        privacy_flags = {
            "allow_google_signals": _extract_bool("allow_google_signals"),
            "allow_ad_personalization_signals": _extract_bool("allow_ad_personalization_signals"),
            "anonymize_ip": _extract_bool("anonymize_ip"),
            "consent_mode_default_present": has_consent_default,
        }

        issues: list[str] = []
        recommendations: list[str] = []
        if not measurement_ids and not gtm_ids:
            issues.append("No GA4 Measurement ID (G-...) or GTM container (GTM-...) detected.")
        if expected_measurement_id and expected_measurement_id not in measurement_ids:
            issues.append(f"Expected Measurement ID {expected_measurement_id!r} not found (found: {measurement_ids}).")
        if measurement_ids:
            if privacy_flags["allow_google_signals"] is not False:
                recommendations.append("Consider setting `allow_google_signals: false` for privacy-first GA4 tracking.")
            if privacy_flags["allow_ad_personalization_signals"] is not False:
                recommendations.append("Consider setting `allow_ad_personalization_signals: false` to disable ad personalization.")

        passed = status_code < 400 and len(issues) == 0
        return {
            "url": url,
            "final_url": final_url or url,
            "status_code": status_code,
            "measurement_ids": measurement_ids,
            "gtm_ids": gtm_ids,
            "privacy_flags": privacy_flags,
            "issues": issues,
            "recommendations": recommendations,
            "passed": passed,
            "audited_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "raw_snippet": html_text[:1000],
        }

    def verify_site_tags(
        self,
        *,
        urls: list[str] | None = None,
        html: str = "",
        label: str = "",
        expected_measurement_id: str = "",
        save_to_vault: bool = True,
    ) -> dict[str, Any]:
        """Audit live site URLs (or supplied HTML) for GA4 `G-...` tags, GTM, and privacy flags."""
        audits: list[dict[str, Any]] = []
        if html:
            audit = self.inspect_html_tags(
                url=label or "inline://html",
                html_text=html,
                status_code=200,
                expected_measurement_id=expected_measurement_id,
            )
            if save_to_vault:
                audit["vault"] = self.vault.save_tag_audit(audit)
            audits.append(audit)

        client = self._client()
        close_after = self._http is None
        try:
            for raw_url in urls or []:
                url = str(raw_url or "").strip()
                if not url:
                    continue
                current_url = url
                blocked_reason = ""
                resp: httpx.Response | None = None
                try:
                    for hop in range(6):
                        if not self._allow_private_audit_urls:
                            ok_url, reason = _is_public_http_url(current_url)
                            if not ok_url:
                                blocked_reason = (
                                    f"Redirect blocked by SSRF guard: {reason}" if hop > 0 else reason
                                )
                                break
                        resp = client.get(current_url, follow_redirects=False)
                        if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                            if hop >= 5:
                                raise RuntimeError("Too many redirects (>5) during tag audit.")
                            current_url = urllib.parse.urljoin(str(resp.url), resp.headers["location"])
                            continue
                        break

                    if blocked_reason:
                        audit = {
                            "url": url,
                            "final_url": current_url,
                            "status_code": 0,
                            "measurement_ids": [],
                            "gtm_ids": [],
                            "privacy_flags": {},
                            "issues": [blocked_reason],
                            "recommendations": [],
                            "passed": False,
                            "audited_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                        }
                    else:
                        assert resp is not None
                        audit = self.inspect_html_tags(
                            url=url,
                            html_text=resp.text,
                            status_code=resp.status_code,
                            final_url=str(resp.url),
                            expected_measurement_id=expected_measurement_id,
                        )
                except Exception as exc:
                    audit = {
                        "url": url,
                        "final_url": url,
                        "status_code": 0,
                        "measurement_ids": [],
                        "gtm_ids": [],
                        "privacy_flags": {},
                        "issues": [f"Fetch error: {exc}"],
                        "recommendations": [],
                        "passed": False,
                        "audited_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    }
                if save_to_vault:
                    audit["vault"] = self.vault.save_tag_audit(audit)
                audits.append(audit)
        finally:
            if close_after:
                client.close()

        passed_count = sum(1 for a in audits if a.get("passed"))
        return {
            "status": "ok",
            "audited_count": len(audits),
            "passed_count": passed_count,
            "failed_count": len(audits) - passed_count,
            "audits": audits,
        }
