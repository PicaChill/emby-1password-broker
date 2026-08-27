"""Allowlist-only production audit records."""

from __future__ import annotations

import json
from typing import Any, Mapping


AUDIT_FIELDS = (
    "request_id",
    "service_id",
    "route_role",
    "action",
    "confirmed",
    "readback_match",
    "result",
)


class AuditRecordError(ValueError):
    """An audit record contains anything outside the production allowlist."""


def make_audit_record(
    *,
    request_id: str,
    service_id: str,
    route_role: str,
    action: str,
    confirmed: bool,
    readback_match: bool,
    result: str,
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "service_id": service_id,
        "route_role": route_role,
        "action": action,
        "confirmed": confirmed,
        "readback_match": readback_match,
        "result": result,
    }


def audit_json(record: Mapping[str, Any]) -> str:
    if tuple(record.keys()) != AUDIT_FIELDS:
        raise AuditRecordError("audit record fields or order differ from the allowlist")
    if record["confirmed"] is not True or record["readback_match"] is not True:
        raise AuditRecordError("successful audit records require explicit confirmation and readback")
    if record["result"] != "PASS":
        raise AuditRecordError("P1 production-style audit serialization permits PASS only")
    return json.dumps(record, separators=(",", ":"), ensure_ascii=True)
