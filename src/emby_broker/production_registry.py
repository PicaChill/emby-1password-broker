"""Local non-secret service registry for the production MVP."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from typing import Any, Mapping
from uuid import UUID


_ITEM_ID = re.compile(r"^[A-Za-z0-9]{20,64}$")


class ProductionRegistryError(ValueError):
    """Registry validation failed without echoing registry contents."""


def default_app_data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise ProductionRegistryError("LOCALAPPDATA is unavailable")
    return Path(local) / "Emby1PasswordAI"


def normalize_alias(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    normalized = re.sub(r"[\s_\-./]+", " ", normalized)
    return normalized


@dataclass(frozen=True, slots=True)
class ServiceRecord:
    service_id: str
    display_name: str
    aliases: tuple[str, ...]
    item_id: str

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ServiceRecord":
        if frozenset(data) != frozenset(
            {"service_id", "display_name", "aliases", "item_id"}
        ):
            raise ProductionRegistryError("registry record has invalid fields")
        service_id = data["service_id"]
        display_name = data["display_name"]
        aliases = data["aliases"]
        item_id = data["item_id"]
        try:
            if not isinstance(service_id, str) or str(UUID(service_id)) != service_id.lower():
                raise ValueError
        except ValueError:
            raise ProductionRegistryError("service_id must be a canonical UUID") from None
        if (
            not isinstance(display_name, str)
            or not display_name
            or display_name != display_name.strip()
            or len(display_name) > 120
        ):
            raise ProductionRegistryError("display_name is invalid")
        if not isinstance(aliases, list) or any(
            not isinstance(alias, str) or not normalize_alias(alias) for alias in aliases
        ):
            raise ProductionRegistryError("aliases is invalid")
        if not isinstance(item_id, str) or not _ITEM_ID.fullmatch(item_id):
            raise ProductionRegistryError("item_id is invalid")
        cleaned_values: list[str] = []
        cleaned_keys: set[str] = set()
        for alias in aliases:
            cleaned_alias = alias.strip()
            key = normalize_alias(cleaned_alias)
            if key not in cleaned_keys:
                cleaned_values.append(cleaned_alias)
                cleaned_keys.add(key)
        cleaned = tuple(cleaned_values)
        return cls(service_id.lower(), display_name, cleaned, item_id)


class ServiceRegistry:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_app_data_dir() / "services.json")
        self._records: dict[str, ServiceRecord] = {}

    def load(self) -> "ServiceRegistry":
        if not self.path.exists():
            self._records = {}
            return self
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise ProductionRegistryError("services.json cannot be read safely") from None
        if not isinstance(raw, Mapping) or frozenset(raw) != frozenset(
            {"schema_version", "services"}
        ):
            raise ProductionRegistryError("services.json has invalid top-level fields")
        if raw["schema_version"] != 1 or not isinstance(raw["services"], list):
            raise ProductionRegistryError("services.json has an unsupported schema")
        records: dict[str, ServiceRecord] = {}
        aliases: dict[str, str] = {}
        for entry in raw["services"]:
            if not isinstance(entry, Mapping):
                raise ProductionRegistryError("services.json record is invalid")
            record = ServiceRecord.from_mapping(entry)
            if record.service_id in records:
                raise ProductionRegistryError("duplicate service_id in services.json")
            for alias in (record.display_name, *record.aliases):
                key = normalize_alias(alias)
                prior = aliases.get(key)
                if prior is not None and prior != record.service_id:
                    raise ProductionRegistryError("duplicate service alias in services.json")
                aliases[key] = record.service_id
            records[record.service_id] = record
        self._records = records
        return self

    def public_services(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "service_id": record.service_id,
                "display_name": record.display_name,
                "aliases": list(record.aliases),
            }
            for record in sorted(self._records.values(), key=lambda item: item.service_id)
        )

    def known_ids(self) -> frozenset[str]:
        return frozenset(self._records)

    def get(self, service_id: str) -> ServiceRecord:
        try:
            return self._records[service_id]
        except KeyError:
            raise ProductionRegistryError("unknown service_id") from None

    def alias_matches(self, display_name: str) -> tuple[ServiceRecord, ...]:
        key = normalize_alias(display_name)
        return tuple(
            record
            for record in self._records.values()
            if key in {normalize_alias(record.display_name), *(normalize_alias(a) for a in record.aliases)}
        )

    def add_and_save(self, record: ServiceRecord) -> None:
        record = ServiceRecord.from_mapping(
            {
                "service_id": record.service_id,
                "display_name": record.display_name,
                "aliases": list(record.aliases),
                "item_id": record.item_id,
            }
        )
        if record.service_id in self._records:
            raise ProductionRegistryError("service_id already exists")
        if self.alias_matches(record.display_name):
            raise ProductionRegistryError("service name or alias already exists")
        self._records[record.service_id] = record
        try:
            self.save()
        except Exception:
            self._records.pop(record.service_id, None)
            raise

    def replace_item_and_save(
        self,
        service_id: str,
        *,
        expected_item_id: str,
        new_item_id: str,
    ) -> ServiceRecord:
        """Atomically repoint one logical service while preserving its identity."""

        current = self.get(service_id)
        if current.item_id != expected_item_id:
            raise ProductionRegistryError("registry item_id changed; replacement stopped")
        replacement = ServiceRecord.from_mapping(
            {
                "service_id": current.service_id,
                "display_name": current.display_name,
                "aliases": list(current.aliases),
                "item_id": new_item_id,
            }
        )
        if replacement.item_id == current.item_id:
            raise ProductionRegistryError("replacement item_id must be new")
        self._records[service_id] = replacement
        try:
            self.save()
        except Exception:
            self._records[service_id] = current
            raise
        return replacement

    def save(self) -> None:
        for record in self._records.values():
            ServiceRecord.from_mapping(
                {
                    "service_id": record.service_id,
                    "display_name": record.display_name,
                    "aliases": list(record.aliases),
                    "item_id": record.item_id,
                }
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "services": [
                {
                    **asdict(record),
                    "aliases": list(record.aliases),
                }
                for record in sorted(self._records.values(), key=lambda item: item.service_id)
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=self.path.parent,
            prefix="services-",
            suffix=".tmp",
            delete=False,
        )
        temporary = Path(handle.name)
        try:
            with handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise ProductionRegistryError("services.json could not be saved") from None
