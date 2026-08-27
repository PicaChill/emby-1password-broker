"""Reviewed service registry with no vault name or credentials."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .models import ROUTE_ROLES


class RegistryError(ValueError):
    """Registry lookup or validation failed."""


@dataclass(frozen=True, slots=True)
class RegistryTarget:
    item_id: str
    field_label: str


class Registry:
    def __init__(self, data: Mapping[str, Any]) -> None:
        if not isinstance(data, Mapping) or not data:
            raise RegistryError("registry must be a non-empty JSON object")
        self._entries: dict[str, tuple[str, dict[str, str]]] = {}
        for service_id, raw_entry in data.items():
            if not isinstance(service_id, str) or not service_id:
                raise RegistryError("registry service IDs must be non-empty strings")
            if not isinstance(raw_entry, Mapping):
                raise RegistryError("registry entry must be an object")
            if frozenset(raw_entry.keys()) != frozenset({"item_id", "allowed_routes"}):
                raise RegistryError("registry entry has invalid fields")

            item_id = raw_entry["item_id"]
            routes = raw_entry["allowed_routes"]
            if not isinstance(item_id, str) or not item_id:
                raise RegistryError("registry item_id must be a non-empty string")
            if not isinstance(routes, Mapping) or not routes:
                raise RegistryError("allowed_routes must be a non-empty object")

            clean_routes: dict[str, str] = {}
            for role, label in routes.items():
                if role not in ROUTE_ROLES:
                    raise RegistryError("registry contains an invalid route role")
                if not isinstance(label, str) or not label or label != label.strip():
                    raise RegistryError("registry field labels must be non-empty strings")
                clean_routes[role] = label
            self._entries[service_id] = (item_id, clean_routes)

    def resolve(self, service_id: str, route_role: str) -> RegistryTarget:
        try:
            item_id, routes = self._entries[service_id]
        except KeyError as exc:
            raise RegistryError("unknown service_id") from exc
        try:
            label = routes[route_role]
        except KeyError as exc:
            raise RegistryError("route_role is not allowed for this service") from exc
        return RegistryTarget(item_id=item_id, field_label=label)
