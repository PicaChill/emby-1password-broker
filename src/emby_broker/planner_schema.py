"""Strict secret-free plan returned by the OpenAI Responses API."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

from .route_candidates import MAX_SELECTED_ROUTES, RouteCandidateMap
from .secret_refs import SecretMap, UrlMap, ValueMap


_PLAN_FIELDS = frozenset(
    {
        "schema_version",
        "operation",
        "matched_service_id",
        "service_display_name",
        "username_ref",
        "password_ref",
        "secondary_password_ref",
        "expires",
        "server",
        "routes",
    }
)
_ROUTE_FIELDS = frozenset({"route_ref"})
_REF_PATTERN = re.compile(r"^[A-Z]+_REF_[1-9][0-9]*$")


PLANNER_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": sorted(_PLAN_FIELDS),
    "properties": {
        "schema_version": {"type": "integer", "const": 2},
        "operation": {"type": "string", "const": "create_or_update"},
        "matched_service_id": {
            "anyOf": [
                {"type": "string", "minLength": 1, "maxLength": 64},
                {"type": "null"},
            ]
        },
        "service_display_name": {"type": "string", "minLength": 1, "maxLength": 120},
        "username_ref": {
            "anyOf": [
                {"type": "string", "pattern": r"^USERNAME_REF_[1-9][0-9]*$"},
                {"type": "null"},
            ]
        },
        "password_ref": {
            "anyOf": [
                {"type": "string", "pattern": r"^SECRET_REF_[1-9][0-9]*$"},
                {"type": "null"},
            ]
        },
        "secondary_password_ref": {
            "anyOf": [
                {"type": "string", "pattern": r"^SECRET_REF_[1-9][0-9]*$"},
                {"type": "null"},
            ]
        },
        "expires": {
            "anyOf": [
                {"type": "string", "minLength": 1, "maxLength": 120},
                {"type": "null"},
            ]
        },
        "server": {
            "anyOf": [
                {"type": "string", "minLength": 1, "maxLength": 200},
                {"type": "null"},
            ]
        },
        "routes": {
            "type": "array",
            "maxItems": MAX_SELECTED_ROUTES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["route_ref"],
                "properties": {
                    "route_ref": {
                        "type": "string",
                        "pattern": r"^ROUTE_REF_[1-9][0-9]*$",
                    },
                },
            },
        },
    },
}


class PlannerValidationError(ValueError):
    """The model plan failed local validation; messages never echo plan values."""


def _exact_fields(data: Mapping[str, Any], expected: frozenset[str], name: str) -> None:
    if frozenset(data) != expected:
        raise PlannerValidationError(f"{name} has missing or unknown fields")


def _nullable_text(data: Mapping[str, Any], name: str, maximum: int) -> str | None:
    value = data[name]
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > maximum
        or any(ord(char) < 0x20 for char in value)
        or re.search(r"<(?:SECRET|URL|USERNAME|ROUTE)_REF_", value)
    ):
        raise PlannerValidationError(f"{name} is invalid")
    return value


def _reference(
    data: Mapping[str, Any], name: str, reference_map: SecretMap | UrlMap | ValueMap
) -> str | None:
    value = data[name]
    if value is None:
        return None
    if not isinstance(value, str) or not _REF_PATTERN.fullmatch(value):
        raise PlannerValidationError(f"{name} is not a valid reference")
    if not reference_map.contains(value):
        raise PlannerValidationError(f"{name} was not created by local intake")
    return value


@dataclass(frozen=True, slots=True)
class RoutePlan:
    route_ref: str
    url_ref: str
    label: str


@dataclass(frozen=True, slots=True)
class PlannerPlan:
    schema_version: int
    operation: str
    matched_service_id: str | None
    service_display_name: str
    username_ref: str | None
    password_ref: str | None
    secondary_password_ref: str | None
    expires: str | None
    server: str | None
    routes: tuple[RoutePlan, ...]

    @classmethod
    def from_mapping(
        cls,
        data: Mapping[str, Any],
        *,
        known_service_ids: frozenset[str],
        secret_map: SecretMap,
        url_map: UrlMap,
        value_map: ValueMap,
        route_map: RouteCandidateMap,
    ) -> "PlannerPlan":
        if not isinstance(data, Mapping):
            raise PlannerValidationError("plan must be a JSON object")
        _exact_fields(data, _PLAN_FIELDS, "plan")
        if type(data["schema_version"]) is not int or data["schema_version"] != 2:
            raise PlannerValidationError("schema_version must equal integer 2")
        if data["operation"] != "create_or_update":
            raise PlannerValidationError("operation is not allowed")

        matched_service_id = _nullable_text(data, "matched_service_id", 64)
        if matched_service_id is not None and matched_service_id not in known_service_ids:
            raise PlannerValidationError("matched_service_id is not in the local registry")
        service_display_name = _nullable_text(data, "service_display_name", 120)
        if service_display_name is None:
            raise PlannerValidationError("service_display_name is required")

        routes_data = data["routes"]
        if not isinstance(routes_data, Sequence) or isinstance(routes_data, (str, bytes)):
            raise PlannerValidationError("routes must be an array")
        if len(routes_data) > MAX_SELECTED_ROUTES:
            raise PlannerValidationError("routes exceeds the maximum")
        routes: list[RoutePlan] = []
        route_refs: set[str] = set()
        for raw_route in routes_data:
            if not isinstance(raw_route, Mapping):
                raise PlannerValidationError("route must be an object")
            _exact_fields(raw_route, _ROUTE_FIELDS, "route")
            route_ref = raw_route["route_ref"]
            if (
                not isinstance(route_ref, str)
                or not re.fullmatch(r"ROUTE_REF_[1-9][0-9]*", route_ref)
                or not route_map.contains(route_ref)
            ):
                raise PlannerValidationError("route_ref was not created by local intake")
            if route_ref in route_refs:
                raise PlannerValidationError("route_refs must be unique")
            candidate = route_map.get(route_ref)
            if not url_map.contains(candidate.url_ref):
                raise PlannerValidationError("route candidate URL is unavailable")
            route_refs.add(route_ref)
            routes.append(
                RoutePlan(
                    route_ref=route_ref,
                    url_ref=candidate.url_ref,
                    label=candidate.label,
                )
            )

        return cls(
            schema_version=2,
            operation="create_or_update",
            matched_service_id=matched_service_id,
            service_display_name=service_display_name,
            username_ref=_reference(data, "username_ref", value_map),
            password_ref=_reference(data, "password_ref", secret_map),
            secondary_password_ref=_reference(
                data, "secondary_password_ref", secret_map
            ),
            expires=_nullable_text(data, "expires", 120),
            server=_nullable_text(data, "server", 200),
            routes=tuple(routes),
        )
