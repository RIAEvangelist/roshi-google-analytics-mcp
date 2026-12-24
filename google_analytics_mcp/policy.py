"""CLI-lockable privacy, PII query guard, and property/dimension ignore policy.

Stored outside source repositories under `<TWiN/Roshi-MCP>/google-analytics/state/policy.json`.
When locked from the CLI (`roshi-google-analytics-cli policy lock`), no AI agent or MCP tool
can weaken ignore lists, PII guards, or redaction rules (`PolicyLockedError`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import atomic_write_text, get_default_config_dir, get_shared_dir


class PolicyLockedError(PermissionError):
    """Raised when an MCP tool attempts to modify a CLI-locked Google Analytics policy."""


class PolicyViolationError(PermissionError):
    """Raised when an operation is blocked by the local Google Analytics privacy or safety policy."""


DEFAULT_REDACTION_PATTERNS: list[dict[str, str]] = [
    {"name": "email", "pattern": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "replacement": "[REDACTED-EMAIL]"},
    {"name": "ssn", "pattern": r"\b\d{3}-\d{2}-\d{4}\b", "replacement": "[REDACTED-SSN]"},
    {"name": "phone_us", "pattern": r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)", "replacement": "[REDACTED-PHONE]"},
]

SENSITIVE_PII_DIMENSIONS: frozenset[str] = frozenset(
    {
        "email",
        "user_email",
        "phone",
        "phone_number",
        "ssn",
        "ip_address",
        "client_ip",
        "full_name",
        "street_address",
        "credit_card",
    }
)


def _load_shared_privacy_patterns() -> list[dict[str, str]]:
    """Load optional cross-MCP user redaction patterns from `<TWiN/Roshi-MCP>/shared/privacy_patterns.json`."""
    path = get_shared_dir() / "privacy_patterns.json"
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [r for r in raw if isinstance(r, dict) and r.get("pattern")]
        if isinstance(raw, dict) and isinstance(raw.get("patterns"), list):
            return [r for r in raw["patterns"] if isinstance(r, dict) and r.get("pattern")]
    except Exception:
        pass
    return []


def normalize_property_id(property_id: str) -> str:
    raw = str(property_id or "").strip()
    if raw.startswith("properties/"):
        raw = raw.split("/", 1)[1]
    return raw


@dataclass
class AnalyticsPolicy:
    locked: bool = False
    pii_query_guard: bool = True
    read_only_admin_mode: bool = False
    ignored_accounts: list[str] = field(default_factory=list)
    ignored_properties: list[str] = field(default_factory=list)
    ignored_paths: list[str] = field(default_factory=list)
    ignored_dimensions: list[str] = field(default_factory=list)
    redaction_patterns: list[dict[str, str]] = field(
        default_factory=lambda: [dict(p) for p in DEFAULT_REDACTION_PATTERNS]
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "locked": bool(self.locked),
            "pii_query_guard": bool(self.pii_query_guard),
            "read_only_admin_mode": bool(self.read_only_admin_mode),
            "ignored_accounts": list(self.ignored_accounts),
            "ignored_properties": list(self.ignored_properties),
            "ignored_paths": list(self.ignored_paths),
            "ignored_dimensions": list(self.ignored_dimensions),
            "redaction_patterns": list(self.redaction_patterns),
        }

    def is_property_ignored(self, property_id: str, account_id: str = "") -> bool:
        norm_prop = normalize_property_id(property_id).lower()
        ignored_props = {normalize_property_id(p).lower() for p in self.ignored_properties if p}
        if norm_prop and norm_prop in ignored_props:
            return True
        if account_id:
            norm_acct = str(account_id).strip().lower().removeprefix("accounts/")
            ignored_accts = {str(a).strip().lower().removeprefix("accounts/") for a in self.ignored_accounts if a}
            if norm_acct and norm_acct in ignored_accts:
                return True
        return False

    def is_path_ignored(self, page_path: str) -> bool:
        low = str(page_path or "").strip().lower()
        if not low:
            return False
        for pat in self.ignored_paths:
            clean = str(pat).strip().lower()
            if clean and clean in low:
                return True
        return False

    def assert_property_allowed(self, property_id: str, account_id: str = "") -> None:
        if self.is_property_ignored(property_id, account_id=account_id):
            raise PolicyViolationError(
                f"Access to GA4 property {property_id!r} is blocked by local privacy policy."
            )

    def assert_dimensions_allowed(self, dimensions: list[str] | None) -> None:
        dims = [str(d or "").strip() for d in (dimensions or []) if str(d or "").strip()]
        ignored_set = {d.strip().lower() for d in self.ignored_dimensions if d}
        for dim in dims:
            low = dim.lower()
            if low in ignored_set:
                raise PolicyViolationError(f"Dimension {dim!r} is blocked by local analytics policy.")
            if self.pii_query_guard and (low in SENSITIVE_PII_DIMENSIONS or "email" in low or "ssn" in low):
                raise PolicyViolationError(
                    f"Dimension {dim!r} is blocked by PII query guard (`pii_query_guard=True`)."
                )

    def assert_mp_payload_safe(self, payload: dict[str, Any]) -> None:
        if not self.pii_query_guard:
            return
        serialized = json.dumps(payload, ensure_ascii=False)
        for rule in DEFAULT_REDACTION_PATTERNS:
            pat = rule.get("pattern") or ""
            if pat and re.search(pat, serialized):
                raise PolicyViolationError(
                    f"Measurement Protocol payload blocked by PII guard (matched {rule['name']})."
                )

    def assert_admin_write_allowed(self, operation: str) -> None:
        if self.read_only_admin_mode:
            raise PolicyViolationError(
                f"Admin mutation {operation!r} is blocked because `read_only_admin_mode=True`."
            )

    def redact_text(self, text: str) -> str:
        out = str(text or "")
        if not out:
            return out
        patterns = list(self.redaction_patterns) + _load_shared_privacy_patterns()
        for rule in patterns:
            pat = str(rule.get("pattern") or "")
            rep = str(rule.get("replacement") or "[REDACTED]")
            if not pat:
                continue
            try:
                out = re.sub(pat, rep, out)
            except re.error:
                continue
        return out


def policy_path(config_dir: Path | None = None) -> Path:
    base = Path(config_dir or get_default_config_dir()).expanduser().resolve()
    return base / "policy.json"


def load_policy(config_dir: Path | None = None) -> AnalyticsPolicy:
    path = policy_path(config_dir)
    if not path.is_file():
        return AnalyticsPolicy()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AnalyticsPolicy()
        return AnalyticsPolicy(
            locked=bool(raw.get("locked", False)),
            pii_query_guard=bool(raw.get("pii_query_guard", True)),
            read_only_admin_mode=bool(raw.get("read_only_admin_mode", False)),
            ignored_accounts=[str(x) for x in raw.get("ignored_accounts", []) if str(x).strip()],
            ignored_properties=[str(x) for x in raw.get("ignored_properties", []) if str(x).strip()],
            ignored_paths=[str(x) for x in raw.get("ignored_paths", []) if str(x).strip()],
            ignored_dimensions=[str(x) for x in raw.get("ignored_dimensions", []) if str(x).strip()],
            redaction_patterns=(
                [r for r in raw.get("redaction_patterns", []) if isinstance(r, dict) and r.get("pattern")]
                or [dict(p) for p in DEFAULT_REDACTION_PATTERNS]
            ),
        )
    except Exception:
        return AnalyticsPolicy()


def save_policy(
    policy: AnalyticsPolicy,
    config_dir: Path | None = None,
    *,
    from_cli: bool = False,
) -> AnalyticsPolicy:
    current = load_policy(config_dir)
    if current.locked and not from_cli:
        raise PolicyLockedError(
            "Google Analytics privacy policy is locked via CLI. "
            "Unlock it explicitly with `roshi-google-analytics-cli policy unlock`."
        )
    path = policy_path(config_dir)
    atomic_write_text(path, json.dumps(policy.to_dict(), indent=2) + "\n", private=True)
    return load_policy(config_dir)
