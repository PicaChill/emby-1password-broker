"""Append-only, allowlisted, non-secret production audit records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from uuid import UUID

from .production_registry import default_app_data_dir


AUDIT_FIELDS = (
    "timestamp",
    "request_id",
    "service_id",
    "operation",
    "changed_field_roles",
    "result",
)
_ROLE = re.compile(r"^(?:routes|expires|server)$")


class AuditError(RuntimeError):
    """Audit data failed its non-secret allowlist."""


@dataclass(frozen=True, slots=True)
class AuditRecord:
    request_id: str
    service_id: str
    operation: str
    changed_field_roles: tuple[str, ...]
    result: str

    def to_mapping(self) -> dict[str, object]:
        for value, name in (
            (self.request_id, "request_id"),
            (self.service_id, "service_id"),
        ):
            try:
                if str(UUID(value)) != value.lower():
                    raise ValueError
            except (ValueError, AttributeError):
                raise AuditError(f"{name} must be a canonical UUID") from None
        if self.operation not in {"create", "update", "recreate_existing"}:
            raise AuditError("operation is not allowed")
        if self.result not in {"PASS", "FAIL"}:
            raise AuditError("result is not allowed")
        if len(self.changed_field_roles) > 3 or any(
            not _ROLE.fullmatch(role) for role in self.changed_field_roles
        ):
            raise AuditError("changed_field_roles is not allowed")
        return {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "request_id": self.request_id.lower(),
            "service_id": self.service_id.lower(),
            "operation": self.operation,
            "changed_field_roles": list(self.changed_field_roles),
            "result": self.result,
        }


class AuditWriter:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_app_data_dir() / "audit.jsonl")

    def append(self, record: AuditRecord) -> None:
        mapping = record.to_mapping()
        if tuple(mapping) != AUDIT_FIELDS:
            raise AuditError("audit record has unexpected fields")
        line = json.dumps(mapping, ensure_ascii=False, separators=(",", ":")) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
                handle.flush()
        except OSError:
            raise AuditError("audit record could not be written") from None
