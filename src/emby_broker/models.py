"""Strict, secret-free AI proposal model for P1."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping
from uuid import UUID


ROUTE_ROLES = frozenset(
    {"official", "direct", "alternate", "relay", "backup_1", "backup_2"}
)
PROPOSAL_FIELDS = frozenset(
    {
        "schema_version",
        "request_id",
        "service_id",
        "route_role",
        "action",
        "url_ref",
    }
)


class ProposalValidationError(ValueError):
    """Raised without echoing rejected proposal values."""


def _required_string(data: Mapping[str, Any], name: str) -> str:
    value = data[name]
    if not isinstance(value, str) or not value or value != value.strip():
        raise ProposalValidationError(f"{name} must be a non-empty trimmed string")
    return value


@dataclass(frozen=True, slots=True)
class Proposal:
    schema_version: int
    request_id: str
    service_id: str
    route_role: str
    action: str
    url_ref: str

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "Proposal":
        if not isinstance(data, Mapping):
            raise ProposalValidationError("proposal must be a JSON object")

        actual = frozenset(data.keys())
        unknown = actual - PROPOSAL_FIELDS
        missing = PROPOSAL_FIELDS - actual
        if unknown:
            raise ProposalValidationError("proposal contains unknown fields")
        if missing:
            raise ProposalValidationError("proposal is missing required fields")

        schema_version = data["schema_version"]
        if type(schema_version) is not int or schema_version != 1:
            raise ProposalValidationError("schema_version must equal integer 1")

        request_id = _required_string(data, "request_id")
        try:
            parsed_request_id = UUID(request_id)
        except (ValueError, AttributeError) as exc:
            raise ProposalValidationError("request_id must be a UUID") from exc
        if str(parsed_request_id) != request_id.lower():
            raise ProposalValidationError("request_id must use canonical UUID form")

        service_id = _required_string(data, "service_id")
        route_role = _required_string(data, "route_role")
        action = _required_string(data, "action")
        url_ref = _required_string(data, "url_ref")

        if route_role not in ROUTE_ROLES:
            raise ProposalValidationError("route_role is not in the allowed enum")
        if action != "replace":
            raise ProposalValidationError("P1 supports action=replace only")

        return cls(
            schema_version=schema_version,
            request_id=request_id.lower(),
            service_id=service_id,
            route_role=route_role,
            action=action,
            url_ref=url_ref,
        )
