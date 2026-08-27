"""Build the one reviewed 1Password Login layout entirely in local memory."""

from __future__ import annotations

import json
from typing import Any, Mapping

from .planner_schema import PlannerPlan
from .route_candidates import validate_route_label
from .secret_refs import SecretMap, UrlMap, ValueMap
from .url_policy import validate_production_route_url


SECTION_LABELS: Mapping[str, str] = {
    "account": "Account",
    "subscription": "Subscription",
    "identity": "Identity",
    "routes": "Routes",
}
SUBSCRIPTION_LABELS = frozenset({"到期时间", "服务器"})


class ItemBuildError(ValueError):
    """The local item could not be built; values are never included in errors."""


class SensitiveItemJSON:
    """A local stdin payload whose repr never exposes item material."""

    def __init__(self, text: str) -> None:
        self.text = text

    def clear(self) -> None:
        self.text = ""

    def __repr__(self) -> str:
        return f"SensitiveItemJSON(length={len(self.text)})"

    def __getstate__(self) -> object:
        raise TypeError("sensitive item JSON must never be serialized")


def _field(
    *,
    field_id: str,
    label: str,
    field_type: str,
    value: str,
    section: str | None = None,
    purpose: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": field_id,
        "label": label,
        "type": field_type,
        "value": value,
    }
    if section is not None:
        if section not in SECTION_LABELS:
            raise ItemBuildError("custom field section is not allowed")
        result["section"] = {"id": section}
    if purpose is not None:
        result["purpose"] = purpose
    return result


def build_create_item_json(
    plan: PlannerPlan,
    *,
    service_id: str,
    secret_map: SecretMap,
    url_map: UrlMap,
    value_map: ValueMap,
) -> SensitiveItemJSON:
    fields: list[dict[str, Any]] = []
    username = value_map.get(plan.username_ref)
    password = secret_map.get(plan.password_ref)
    secondary = secret_map.get(plan.secondary_password_ref)
    if username is not None:
        fields.append(
            _field(
                field_id="username",
                label="username",
                field_type="STRING",
                value=username,
                purpose="USERNAME",
            )
        )
    if password is not None:
        fields.append(
            _field(
                field_id="password",
                label="password",
                field_type="CONCEALED",
                value=password,
                purpose="PASSWORD",
            )
        )
    if secondary is not None:
        fields.append(
            _field(
                field_id="secondary_password",
                label="安全密码",
                field_type="CONCEALED",
                value=secondary,
                section="account",
            )
        )
    if plan.expires is not None:
        fields.append(
            _field(
                field_id="expires",
                label="到期时间",
                field_type="STRING",
                value=plan.expires,
                section="subscription",
            )
        )
    if plan.server is not None:
        fields.append(
            _field(
                field_id="server",
                label="服务器",
                field_type="STRING",
                value=plan.server,
                section="subscription",
            )
        )
    fields.append(
        _field(
            field_id="service_id",
            label="service_id",
            field_type="STRING",
            value=service_id,
            section="identity",
        )
    )
    for index, route in enumerate(plan.routes, start=1):
        value = url_map.get(route.url_ref)
        if value is None:
            raise ItemBuildError("route reference resolved to no value")
        validate_production_route_url(value)
        label = validate_route_label(route.label)
        if label != route.label:
            raise ItemBuildError("route label was not normalized")
        fields.append(
            _field(
                field_id=f"route_{index}",
                label=label,
                field_type="URL",
                value=value,
                section="routes",
            )
        )

    used_section_ids = {
        field["section"]["id"] for field in fields if "section" in field
    }
    sections = [
        {"id": section_id, "label": label}
        for section_id, label in SECTION_LABELS.items()
        if section_id in used_section_ids
    ]
    item = {
        "title": f"{plan.service_display_name} Emby",
        "category": "LOGIN",
        "tags": ["Emby"],
        "sections": sections,
        "fields": fields,
    }
    return SensitiveItemJSON(
        json.dumps(item, ensure_ascii=False, separators=(",", ":"))
    )
