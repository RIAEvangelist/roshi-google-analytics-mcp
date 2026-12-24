"""Local SQLite WAL + FTS5 analytics vault with SHA-256 chain-of-custody.

Stores synced GA4 accounts, properties, web data streams, measurement-tag audits,
standard/realtime/rollup reports, Measurement Protocol validations, and offline GA4 CSV/JSON
imports strictly outside source repositories under `<TWiN/Roshi-MCP>/google-analytics/vault/`.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .config import (
    atomic_write_text,
    ensure_private_dir,
    get_default_config_dir,
    get_default_exports_dir,
    get_default_vault_dir,
    tighten_file_permissions,
)
from .policy import AnalyticsPolicy, PolicyViolationError, load_policy, normalize_property_id


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _sha256_json(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", str(raw or ""))
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"' for t in tokens[:16])


class AnalyticsVault:
    """Thread-safe SQLite WAL + FTS5 vault for Google Analytics artifacts."""

    def __init__(
        self,
        *,
        config_dir: Path | None = None,
        vault_dir: Path | None = None,
        exports_dir: Path | None = None,
    ) -> None:
        self.config_dir = ensure_private_dir(Path(config_dir or get_default_config_dir()))
        self.vault_dir = ensure_private_dir(Path(vault_dir or get_default_vault_dir()))
        self.exports_dir = ensure_private_dir(Path(exports_dir or get_default_exports_dir()))
        self.db_path = self.vault_dir / "analytics.db"
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts_cache (
                    account_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL DEFAULT '',
                    resource_name TEXT NOT NULL DEFAULT '',
                    synced_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS properties (
                    property_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    property_type TEXT NOT NULL DEFAULT '',
                    time_zone TEXT NOT NULL DEFAULT '',
                    currency_code TEXT NOT NULL DEFAULT '',
                    industry_category TEXT NOT NULL DEFAULT '',
                    service_level TEXT NOT NULL DEFAULT '',
                    synced_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS streams (
                    stream_id TEXT PRIMARY KEY,
                    property_id TEXT NOT NULL,
                    stream_type TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    measurement_id TEXT NOT NULL DEFAULT '',
                    default_uri TEXT NOT NULL DEFAULT '',
                    synced_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tag_audits (
                    audit_id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    final_url TEXT NOT NULL DEFAULT '',
                    status_code INTEGER NOT NULL DEFAULT 0,
                    measurement_ids_json TEXT NOT NULL,
                    gtm_ids_json TEXT NOT NULL,
                    privacy_flags_json TEXT NOT NULL,
                    issues_json TEXT NOT NULL,
                    passed INTEGER NOT NULL DEFAULT 0,
                    audited_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    raw_snippet TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY,
                    property_id TEXT NOT NULL DEFAULT '',
                    report_type TEXT NOT NULL DEFAULT 'standard',
                    title TEXT NOT NULL DEFAULT '',
                    date_range TEXT NOT NULL DEFAULT '',
                    dimensions_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    rows_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mp_events (
                    event_id TEXT PRIMARY KEY,
                    measurement_id TEXT NOT NULL,
                    client_id_hash TEXT NOT NULL,
                    event_name TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    validation_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS exports (
                    export_id TEXT PRIMARY KEY,
                    report_id TEXT NOT NULL DEFAULT '',
                    property_id TEXT NOT NULL DEFAULT '',
                    format TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS analytics_fts USING fts5(
                    record_id,
                    record_type,
                    property_id,
                    title,
                    body,
                    tokenize='unicode61'
                );
                """
            )
        tighten_file_permissions(self.db_path)

    def _policy(self) -> AnalyticsPolicy:
        return load_policy(self.config_dir)

    def _upsert_fts(
        self,
        conn: sqlite3.Connection,
        *,
        record_id: str,
        record_type: str,
        property_id: str,
        title: str,
        body: str,
    ) -> None:
        conn.execute("DELETE FROM analytics_fts WHERE record_id = ?", (record_id,))
        conn.execute(
            "INSERT INTO analytics_fts(record_id, record_type, property_id, title, body) VALUES (?, ?, ?, ?, ?)",
            (record_id, record_type, property_id, title, body),
        )

    def upsert_account(self, account: dict[str, Any]) -> dict[str, Any]:
        resource_name = str(account.get("name") or account.get("account") or "")
        account_id = str(account.get("account_id") or resource_name.removeprefix("accounts/") or "").strip()
        if not account_id:
            account_id = _sha256_json(account)[:16]
        display_name = str(account.get("displayName") or account.get("display_name") or account_id)
        now = _utc_now()
        digest = _sha256_json(account)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO accounts_cache(account_id, display_name, resource_name, synced_at, sha256, raw_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                  display_name=excluded.display_name,
                  resource_name=excluded.resource_name,
                  synced_at=excluded.synced_at,
                  sha256=excluded.sha256,
                  raw_json=excluded.raw_json
                """,
                (account_id, display_name, resource_name, now, digest, json.dumps(account, ensure_ascii=False)),
            )
            self._upsert_fts(
                conn,
                record_id=f"account:{account_id}",
                record_type="account",
                property_id="",
                title=display_name,
                body=f"{account_id} {resource_name} {display_name}",
            )
        return {"account_id": account_id, "display_name": display_name, "sha256": digest}

    def upsert_property(self, prop: dict[str, Any], account_id: str = "") -> dict[str, Any]:
        raw_name = str(prop.get("name") or prop.get("property") or prop.get("property_id") or "")
        prop_id = normalize_property_id(raw_name)
        if not prop_id:
            prop_id = _sha256_json(prop)[:16]
        acct = str(account_id or prop.get("parent") or prop.get("account_id") or "").removeprefix("accounts/")
        display_name = str(prop.get("displayName") or prop.get("display_name") or prop_id)
        ptype = str(prop.get("propertyType") or prop.get("property_type") or "")
        tz = str(prop.get("timeZone") or prop.get("time_zone") or "")
        curr = str(prop.get("currencyCode") or prop.get("currency_code") or "")
        ind = str(prop.get("industryCategory") or prop.get("industry_category") or "")
        svc = str(prop.get("serviceLevel") or prop.get("service_level") or "")
        now = _utc_now()
        digest = _sha256_json(prop)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO properties(
                    property_id, account_id, display_name, property_type, time_zone,
                    currency_code, industry_category, service_level, synced_at, sha256, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(property_id) DO UPDATE SET
                  account_id=excluded.account_id,
                  display_name=excluded.display_name,
                  property_type=excluded.property_type,
                  time_zone=excluded.time_zone,
                  currency_code=excluded.currency_code,
                  industry_category=excluded.industry_category,
                  service_level=excluded.service_level,
                  synced_at=excluded.synced_at,
                  sha256=excluded.sha256,
                  raw_json=excluded.raw_json
                """,
                (prop_id, acct, display_name, ptype, tz, curr, ind, svc, now, digest, json.dumps(prop, ensure_ascii=False)),
            )
            self._upsert_fts(
                conn,
                record_id=f"property:{prop_id}",
                record_type="property",
                property_id=prop_id,
                title=display_name,
                body=f"{prop_id} {acct} {display_name} {ptype} {tz} {curr} {ind}",
            )
        return {"property_id": prop_id, "display_name": display_name, "sha256": digest}

    def upsert_stream(self, stream: dict[str, Any], property_id: str) -> dict[str, Any]:
        prop_id = normalize_property_id(property_id)
        raw_name = str(stream.get("name") or stream.get("stream_id") or "")
        stream_id = raw_name.split("/")[-1] if "/" in raw_name else (raw_name or _sha256_json(stream)[:16])
        web_data = stream.get("webStreamData") if isinstance(stream.get("webStreamData"), dict) else {}
        measurement_id = str(stream.get("measurement_id") or web_data.get("measurementId") or "")
        default_uri = str(stream.get("default_uri") or web_data.get("defaultUri") or "")
        display_name = str(stream.get("displayName") or stream.get("display_name") or stream_id)
        stream_type = str(stream.get("type") or stream.get("stream_type") or "WEB_DATA_STREAM")
        now = _utc_now()
        digest = _sha256_json(stream)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO streams(
                    stream_id, property_id, stream_type, display_name, measurement_id,
                    default_uri, synced_at, sha256, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(stream_id) DO UPDATE SET
                  property_id=excluded.property_id,
                  stream_type=excluded.stream_type,
                  display_name=excluded.display_name,
                  measurement_id=excluded.measurement_id,
                  default_uri=excluded.default_uri,
                  synced_at=excluded.synced_at,
                  sha256=excluded.sha256,
                  raw_json=excluded.raw_json
                """,
                (stream_id, prop_id, stream_type, display_name, measurement_id, default_uri, now, digest, json.dumps(stream, ensure_ascii=False)),
            )
            self._upsert_fts(
                conn,
                record_id=f"stream:{prop_id}:{stream_id}",
                record_type="stream",
                property_id=prop_id,
                title=f"{display_name} ({measurement_id})" if measurement_id else display_name,
                body=f"{prop_id} {stream_id} {measurement_id} {default_uri} {display_name}",
            )
        return {"stream_id": stream_id, "measurement_id": measurement_id, "sha256": digest}

    def save_tag_audit(self, audit: dict[str, Any]) -> dict[str, Any]:
        policy = self._policy()
        url = str(audit.get("url") or "")
        digest = _sha256_json(audit)
        audit_id = str(audit.get("audit_id") or f"audit_{digest[:16]}")
        now = str(audit.get("audited_at") or _utc_now())
        snippet = policy.redact_text(str(audit.get("raw_snippet") or "")[:2000])
        mids = list(audit.get("measurement_ids") or [])
        gtms = list(audit.get("gtm_ids") or [])
        flags = dict(audit.get("privacy_flags") or {})
        issues = list(audit.get("issues") or [])
        passed = 1 if audit.get("passed") else 0
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tag_audits(
                    audit_id, url, final_url, status_code, measurement_ids_json, gtm_ids_json,
                    privacy_flags_json, issues_json, passed, audited_at, sha256, raw_snippet
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(audit_id) DO UPDATE SET
                  final_url=excluded.final_url,
                  status_code=excluded.status_code,
                  measurement_ids_json=excluded.measurement_ids_json,
                  gtm_ids_json=excluded.gtm_ids_json,
                  privacy_flags_json=excluded.privacy_flags_json,
                  issues_json=excluded.issues_json,
                  passed=excluded.passed,
                  audited_at=excluded.audited_at,
                  sha256=excluded.sha256,
                  raw_snippet=excluded.raw_snippet
                """,
                (
                    audit_id,
                    url,
                    str(audit.get("final_url") or url),
                    int(audit.get("status_code") or 0),
                    json.dumps(mids),
                    json.dumps(gtms),
                    json.dumps(flags),
                    json.dumps(issues),
                    passed,
                    now,
                    digest,
                    snippet,
                ),
            )
            self._upsert_fts(
                conn,
                record_id=f"tag_audit:{audit_id}",
                record_type="tag_audit",
                property_id="",
                title=f"Tag Audit {url}",
                body=f"{url} {' '.join(mids)} {' '.join(gtms)} {' '.join(issues)} {json.dumps(flags)}",
            )
        return {"audit_id": audit_id, "sha256": digest, "audited_at": now}

    def save_report(
        self,
        *,
        property_id: str,
        report_type: str,
        title: str,
        date_range: str,
        dimensions: list[str],
        metrics: list[str],
        rows: list[dict[str, Any]],
        report_id: str = "",
    ) -> dict[str, Any]:
        policy = self._policy()
        prop_id = normalize_property_id(property_id)
        if prop_id:
            policy.assert_property_allowed(prop_id)
        policy.assert_dimensions_allowed(dimensions)

        filtered_rows: list[dict[str, Any]] = []
        for row in rows:
            path_val = str(row.get("pagePath") or row.get("pagePathPlusQueryString") or "")
            if path_val and policy.is_path_ignored(path_val):
                continue
            redacted = {
                k: (policy.redact_text(v) if isinstance(v, str) else v)
                for k, v in row.items()
            }
            filtered_rows.append(redacted)

        payload_for_hash = {
            "property_id": prop_id,
            "report_type": report_type,
            "date_range": date_range,
            "dimensions": dimensions,
            "metrics": metrics,
            "rows": filtered_rows,
        }
        digest = _sha256_json(payload_for_hash)
        rid = report_id or f"rpt_{digest[:16]}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reports(
                    report_id, property_id, report_type, title, date_range,
                    dimensions_json, metrics_json, row_count, rows_json, created_at, sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(report_id) DO UPDATE SET
                  title=excluded.title,
                  row_count=excluded.row_count,
                  rows_json=excluded.rows_json,
                  created_at=excluded.created_at,
                  sha256=excluded.sha256
                """,
                (
                    rid,
                    prop_id,
                    report_type,
                    title,
                    date_range,
                    json.dumps(dimensions),
                    json.dumps(metrics),
                    len(filtered_rows),
                    json.dumps(filtered_rows, ensure_ascii=False),
                    now,
                    digest,
                ),
            )
            preview = json.dumps(filtered_rows[:25], ensure_ascii=False)
            self._upsert_fts(
                conn,
                record_id=f"report:{rid}",
                record_type="report",
                property_id=prop_id,
                title=title or f"GA4 {report_type} ({prop_id})",
                body=f"{prop_id} {report_type} {date_range} {' '.join(dimensions)} {' '.join(metrics)} {preview}",
            )
        return {"report_id": rid, "sha256": digest, "row_count": len(filtered_rows), "created_at": now}

    def save_mp_event(
        self,
        *,
        measurement_id: str,
        client_id: str,
        event_name: str,
        mode: str,
        status: str,
        validation: dict[str, Any],
    ) -> dict[str, Any]:
        cid_hash = hashlib.sha256(str(client_id).encode("utf-8")).hexdigest()[:16]
        now = _utc_now()
        digest = _sha256_json(
            {
                "measurement_id": measurement_id,
                "client_id_hash": cid_hash,
                "event_name": event_name,
                "mode": mode,
                "status": status,
                "validation": validation,
            }
        )
        eid = f"mp_{digest[:16]}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO mp_events(
                    event_id, measurement_id, client_id_hash, event_name, mode, status,
                    validation_json, created_at, sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                  status=excluded.status,
                  validation_json=excluded.validation_json,
                  created_at=excluded.created_at
                """,
                (eid, measurement_id, cid_hash, event_name, mode, status, json.dumps(validation, ensure_ascii=False), now, digest),
            )
            self._upsert_fts(
                conn,
                record_id=f"mp_event:{eid}",
                record_type="mp_event",
                property_id="",
                title=f"MP {mode}: {event_name} ({measurement_id})",
                body=f"{measurement_id} {event_name} {mode} {status} {json.dumps(validation)}",
            )
        return {"event_id": eid, "sha256": digest}

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        policy = self._policy()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
        if not row:
            return None
        prop_id = str(row["property_id"] or "")
        if prop_id:
            policy.assert_property_allowed(prop_id)
        return {
            "report_id": row["report_id"],
            "property_id": prop_id,
            "report_type": row["report_type"],
            "title": row["title"],
            "date_range": row["date_range"],
            "dimensions": json.loads(row["dimensions_json"]),
            "metrics": json.loads(row["metrics_json"]),
            "row_count": row["row_count"],
            "rows": json.loads(row["rows_json"]),
            "created_at": row["created_at"],
            "sha256": row["sha256"],
        }

    def list_properties(self) -> list[dict[str, Any]]:
        policy = self._policy()
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM properties ORDER BY display_name ASC").fetchall()
        out = []
        for r in rows:
            if policy.is_property_ignored(r["property_id"], r["account_id"]):
                continue
            out.append(
                {
                    "property_id": r["property_id"],
                    "account_id": r["account_id"],
                    "display_name": r["display_name"],
                    "property_type": r["property_type"],
                    "time_zone": r["time_zone"],
                    "currency_code": r["currency_code"],
                    "synced_at": r["synced_at"],
                    "sha256": r["sha256"],
                }
            )
        return out

    def list_streams(self, property_id: str = "") -> list[dict[str, Any]]:
        policy = self._policy()
        prop_id = normalize_property_id(property_id)
        with self._connect() as conn:
            if prop_id:
                policy.assert_property_allowed(prop_id)
                rows = conn.execute("SELECT * FROM streams WHERE property_id = ? ORDER BY display_name", (prop_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM streams ORDER BY property_id, display_name").fetchall()
        return [
            {
                "stream_id": r["stream_id"],
                "property_id": r["property_id"],
                "stream_type": r["stream_type"],
                "display_name": r["display_name"],
                "measurement_id": r["measurement_id"],
                "default_uri": r["default_uri"],
                "synced_at": r["synced_at"],
                "sha256": r["sha256"],
            }
            for r in rows
            if not policy.is_property_ignored(r["property_id"])
        ]

    def list_reports(self, property_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
        policy = self._policy()
        prop_id = normalize_property_id(property_id)
        with self._connect() as conn:
            if prop_id:
                policy.assert_property_allowed(prop_id)
                rows = conn.execute(
                    "SELECT * FROM reports WHERE property_id = ? ORDER BY created_at DESC LIMIT ?",
                    (prop_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM reports ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        out = []
        for r in rows:
            if r["property_id"] and policy.is_property_ignored(r["property_id"]):
                continue
            out.append(
                {
                    "report_id": r["report_id"],
                    "property_id": r["property_id"],
                    "report_type": r["report_type"],
                    "title": r["title"],
                    "date_range": r["date_range"],
                    "dimensions": json.loads(r["dimensions_json"]),
                    "metrics": json.loads(r["metrics_json"]),
                    "row_count": r["row_count"],
                    "created_at": r["created_at"],
                    "sha256": r["sha256"],
                }
            )
        return out

    def list_tag_audits(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tag_audits ORDER BY audited_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "audit_id": r["audit_id"],
                "url": r["url"],
                "final_url": r["final_url"],
                "status_code": r["status_code"],
                "measurement_ids": json.loads(r["measurement_ids_json"]),
                "gtm_ids": json.loads(r["gtm_ids_json"]),
                "privacy_flags": json.loads(r["privacy_flags_json"]),
                "issues": json.loads(r["issues_json"]),
                "passed": bool(r["passed"]),
                "audited_at": r["audited_at"],
                "sha256": r["sha256"],
            }
            for r in rows
        ]

    def search(
        self,
        *,
        query: str = "",
        record_type: str = "",
        property_id: str = "",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        policy = self._policy()
        prop_id = normalize_property_id(property_id)
        if prop_id:
            policy.assert_property_allowed(prop_id)
        fts = _fts_query(query)
        sql = "SELECT record_id, record_type, property_id, title, body FROM analytics_fts WHERE 1=1"
        params: list[Any] = []
        if fts:
            sql += " AND analytics_fts MATCH ?"
            params.append(fts)
        if record_type:
            sql += " AND record_type = ?"
            params.append(record_type.strip())
        if prop_id:
            sql += " AND property_id = ?"
            params.append(prop_id)
        sql += " LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            pid = str(r["property_id"] or "")
            if pid and policy.is_property_ignored(pid):
                continue
            results.append(
                {
                    "record_id": r["record_id"],
                    "record_type": r["record_type"],
                    "property_id": pid,
                    "title": policy.redact_text(str(r["title"] or "")),
                    "snippet": policy.redact_text(str(r["body"] or "")[:280]),
                }
            )
        return results

    def import_ga4_export(self, path: str | Path, *, property_id: str = "", label: str = "") -> dict[str, Any]:
        """Import a downloaded GA4 CSV or JSON report file into the SHA-256 FTS5 vault."""
        src = Path(path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Export file not found: {src}")
        prop_id = normalize_property_id(property_id)
        if prop_id:
            self._policy().assert_property_allowed(prop_id)
        file_hash = _sha256_file(src)
        ext = src.suffix.lower()
        rows: list[dict[str, Any]] = []
        dims: list[str] = []
        metrics: list[str] = []

        if ext == ".json":
            raw = json.loads(src.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict) and isinstance(raw.get("rows"), list):
                rows = [dict(r) for r in raw["rows"] if isinstance(r, dict)]
                dims = [str(x) for x in raw.get("dimensions", [])]
                metrics = [str(x) for x in raw.get("metrics", [])]
            elif isinstance(raw, list):
                rows = [dict(r) for r in raw if isinstance(r, dict)]
            else:
                rows = [{"data": json.dumps(raw, ensure_ascii=False)}]
            if rows and not dims and not metrics:
                dims = list(rows[0].keys())
        else:
            lines = [
                ln for ln in src.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if ln.strip() and not ln.lstrip().startswith("#")
            ]
            reader = csv.DictReader(io.StringIO("\n".join(lines)))
            rows = [dict(r) for r in reader]
            if reader.fieldnames:
                dims = list(reader.fieldnames)

        saved = self.save_report(
            property_id=prop_id,
            report_type="imported_export",
            title=label or f"Imported {src.name}",
            date_range="imported",
            dimensions=dims,
            metrics=metrics,
            rows=rows,
            report_id=f"imp_{file_hash[:16]}",
        )
        return {
            "status": "imported",
            "source_path": str(src),
            "source_sha256": file_hash,
            **saved,
        }

    def export_report(
        self,
        *,
        report_id: str = "",
        property_id: str = "",
        fmt: str = "csv",
        output_dir: str = "",
        filename: str = "",
    ) -> dict[str, Any]:
        """Export a vaulted GA4 report to CSV or JSON with SHA-256 verification."""
        policy = self._policy()
        prop_id = normalize_property_id(property_id)
        if prop_id:
            policy.assert_property_allowed(prop_id)

        target_report: dict[str, Any] | None = None
        if report_id:
            target_report = self.get_report(report_id)
        else:
            candidates = self.list_reports(property_id=prop_id, limit=1)
            if candidates:
                target_report = self.get_report(candidates[0]["report_id"])

        if not target_report:
            raise ValueError("No matching vaulted report found to export.")

        clean_fmt = (fmt or "csv").strip().lower()
        if clean_fmt not in ("csv", "json"):
            raise ValueError(f"Unsupported export format {fmt!r}. Choose 'csv' or 'json'.")

        out_dir = ensure_private_dir(Path(output_dir).expanduser().resolve() if output_dir else self.exports_dir)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename.strip()) if filename else ""
        if not safe_name:
            safe_name = f"{target_report['report_id']}.{clean_fmt}"
        elif not safe_name.lower().endswith(f".{clean_fmt}"):
            safe_name = f"{safe_name}.{clean_fmt}"
        dest = out_dir / safe_name

        rows = list(target_report.get("rows") or [])
        if clean_fmt == "json":
            atomic_write_text(dest, json.dumps(target_report, indent=2, ensure_ascii=False) + "\n", private=True)
        else:
            fieldnames: list[str] = []
            for r in rows:
                for k in r.keys():
                    if k not in fieldnames:
                        fieldnames.append(str(k))
            if not fieldnames:
                fieldnames = list(target_report.get("dimensions") or []) + list(target_report.get("metrics") or [])
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=fieldnames or ["empty"])
            writer.writeheader()
            for r in rows:
                writer.writerow({k: policy.redact_text(str(r.get(k, ""))) for k in fieldnames})
            atomic_write_text(dest, buf.getvalue(), private=True)

        file_hash = _sha256_file(dest)
        export_id = f"exp_{file_hash[:16]}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO exports(export_id, report_id, property_id, format, file_path, row_count, sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(export_id) DO UPDATE SET
                  file_path=excluded.file_path,
                  created_at=excluded.created_at
                """,
                (export_id, target_report["report_id"], target_report["property_id"], clean_fmt, str(dest), len(rows), file_hash, now),
            )
        return {
            "status": "exported",
            "export_id": export_id,
            "report_id": target_report["report_id"],
            "property_id": target_report["property_id"],
            "format": clean_fmt,
            "file_path": str(dest),
            "row_count": len(rows),
            "sha256": file_hash,
            "created_at": now,
        }

    def delete_vault_artifact(
        self,
        *,
        record_type: str,
        record_id: str,
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Delete a specific vaulted record with strict dry_run=True & confirm=True safety guard."""
        if dry_run or not confirm:
            return {
                "status": "dry_run_preview",
                "record_type": record_type,
                "record_id": record_id,
                "message": "Preview only. Pass dry_run=False and confirm=True to permanently remove this vaulted artifact.",
            }
        table_map = {
            "report": ("reports", "report_id", f"report:{record_id}"),
            "tag_audit": ("tag_audits", "audit_id", f"tag_audit:{record_id}"),
            "mp_event": ("mp_events", "event_id", f"mp_event:{record_id}"),
        }
        if record_type not in table_map:
            raise ValueError(f"Unsupported record_type {record_type!r}.")
        tbl, col, fts_id = table_map[record_type]
        with self._connect() as conn:
            cur = conn.execute(f"DELETE FROM {tbl} WHERE {col} = ?", (record_id,))
            conn.execute("DELETE FROM analytics_fts WHERE record_id = ?", (fts_id,))
        return {"status": "deleted", "record_type": record_type, "record_id": record_id, "deleted_rows": cur.rowcount}

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            counts = {}
            for tbl in ("accounts_cache", "properties", "streams", "tag_audits", "reports", "mp_events", "exports"):
                counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
        return {
            "db_path": str(self.db_path),
            "vault_dir": str(self.vault_dir),
            "exports_dir": str(self.exports_dir),
            "counts": counts,
        }
