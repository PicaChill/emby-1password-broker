"""Validation of the manually-created, entirely dummy 1Password item."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .url_policy import UrlPolicyError, validate_https_url


P1_VAULT = "Emby-Test"
P1_TITLE = "Demo Emby"
P1_USERNAME = "demo-user"
P1_PASSWORD = "DUMMY_ONLY_20260821"
P1_SERVICE_ID = "demo"
P1_OLD_ALTERNATE = "https://old.example.invalid:443"
P1_OFFICIAL = "https://official.example.invalid:443"
P1_NEW_ALTERNATE = "https://new.example.invalid:443"


class DummyItemError(ValueError):
    """The supplied P1 dummy item is not exactly the reviewed fixture shape."""


@dataclass(frozen=True, slots=True)
class DummySnapshot:
    item_id: str
    title: str
    category: str
    username: str
    password: str
    service_id: str
    alternate: str
    official: str


def _section_label(field: Mapping[str, Any]) -> str | None:
    section = field.get("section")
    if isinstance(section, Mapping):
        label = section.get("label")
        return label if isinstance(label, str) else None
    return None


def _field_value(
    fields: list[Mapping[str, Any]], *, label: str, section: str | None
) -> str:
    matches = [
        field
        for field in fields
        if field.get("label") == label and _section_label(field) == section
    ]
    if len(matches) != 1 or not isinstance(matches[0].get("value"), str):
        raise DummyItemError("required dummy field is missing or ambiguous")
    return matches[0]["value"]


def _contains_forbidden_shape(value: Any) -> bool:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = str(key).lower().replace("_", "").replace("-", "")
            if normalized in {"passkey", "passkeys", "otp", "token", "apikey"}:
                if child not in (None, "", [], {}):
                    return True
            if _contains_forbidden_shape(child):
                return True
    elif isinstance(value, list):
        return any(_contains_forbidden_shape(child) for child in value)
    return False


def validate_dummy_item(
    item: Mapping[str, Any],
    *,
    vault: str,
    supplied_item_id: str,
    expected_alternate: str = P1_OLD_ALTERNATE,
) -> DummySnapshot:
    if vault != P1_VAULT:
        raise DummyItemError("vault must be exactly Emby-Test")
    if not isinstance(item, Mapping):
        raise DummyItemError("dummy item response must be a JSON object")
    if item.get("id") != supplied_item_id:
        raise DummyItemError("dummy item ID did not match the supplied ID")
    if item.get("title") != P1_TITLE:
        raise DummyItemError("dummy item title mismatch")
    category = item.get("category")
    if not isinstance(category, str) or category.upper() != "LOGIN":
        raise DummyItemError("dummy item category must be Login")

    raw_fields = item.get("fields")
    if not isinstance(raw_fields, list) or not all(
        isinstance(field, Mapping) for field in raw_fields
    ):
        raise DummyItemError("dummy item fields are malformed")
    fields = list(raw_fields)

    username = _field_value(fields, label="username", section=None)
    password = _field_value(fields, label="password", section=None)
    service_id = _field_value(fields, label="service_id", section="Identity")
    alternate = _field_value(fields, label="Alternate", section="Routes")
    official = _field_value(fields, label="Official", section="Routes")

    if username != P1_USERNAME:
        raise DummyItemError("dummy username mismatch")
    if password != P1_PASSWORD:
        raise DummyItemError("dummy password mismatch")
    if service_id != P1_SERVICE_ID:
        raise DummyItemError("dummy service_id mismatch")
    if alternate != expected_alternate:
        raise DummyItemError("dummy Alternate route mismatch")
    if official != P1_OFFICIAL:
        raise DummyItemError("dummy Official route mismatch")
    try:
        validate_https_url(alternate, require_invalid=True)
        validate_https_url(official, require_invalid=True)
    except UrlPolicyError as exc:
        raise DummyItemError("dummy route failed .invalid URL policy") from exc

    allowed_nonempty = {
        (None, "username"),
        (None, "password"),
        ("Identity", "service_id"),
        ("Routes", "Alternate"),
        ("Routes", "Official"),
    }
    for field in fields:
        identity = (_section_label(field), field.get("label"))
        if identity not in allowed_nonempty and field.get("value") not in (None, ""):
            raise DummyItemError("dummy item contains an unexpected non-empty field")
    if _contains_forbidden_shape(item):
        raise DummyItemError("dummy item contains a passkey/token/OTP-shaped value")

    return DummySnapshot(
        item_id=supplied_item_id,
        title=P1_TITLE,
        category=category,
        username=username,
        password=password,
        service_id=service_id,
        alternate=alternate,
        official=official,
    )
