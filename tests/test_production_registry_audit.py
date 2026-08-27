from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from emby_broker.audit import AUDIT_FIELDS, AuditError, AuditRecord, AuditWriter
from emby_broker.production_registry import (
    ProductionRegistryError,
    ServiceRecord,
    ServiceRegistry,
)


SERVICE_ID = "00000000-0000-4000-8000-000000000004"


class RegistryTests(unittest.TestCase):
    def test_round_trip_and_planner_view_excludes_item_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "services.json"
            registry = ServiceRegistry(path)
            registry.add_and_save(
                ServiceRecord(SERVICE_ID, "Example", ("Galaxy",), "A" * 26)
            )
            loaded = ServiceRegistry(path).load()
            public = loaded.public_services()
            self.assertEqual(public[0]["service_id"], SERVICE_ID)
            self.assertNotIn("item_id", public[0])
            self.assertNotIn("A" * 26, json.dumps(public))
            self.assertEqual(loaded.alias_matches(" galaxy ")[0].service_id, SERVICE_ID)

    def test_duplicate_normalized_alias_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "services.json"
            raw = {
                "schema_version": 1,
                "services": [
                    {
                        "service_id": SERVICE_ID,
                        "display_name": "Star-Line",
                        "aliases": [],
                        "item_id": "A" * 26,
                    },
                    {
                        "service_id": "00000000-0000-4000-8000-000000000005",
                        "display_name": "Star Line",
                        "aliases": [],
                        "item_id": "B" * 26,
                    },
                ],
            }
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(ProductionRegistryError):
                ServiceRegistry(path).load()

    def test_replacement_preserves_identity_and_rolls_back_in_memory_on_save_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "services.json"
            registry = ServiceRegistry(path)
            old = ServiceRecord(SERVICE_ID, "Example", ("Galaxy",), "A" * 26)
            registry.add_and_save(old)
            with patch.object(
                registry,
                "save",
                side_effect=ProductionRegistryError("simulated save failure"),
            ):
                with self.assertRaises(ProductionRegistryError):
                    registry.replace_item_and_save(
                        SERVICE_ID,
                        expected_item_id="A" * 26,
                        new_item_id="B" * 26,
                    )
            self.assertEqual(registry.get(SERVICE_ID), old)
            self.assertEqual(ServiceRegistry(path).load().get(SERVICE_ID), old)


class AuditTests(unittest.TestCase):
    def test_audit_jsonl_has_exact_safe_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.jsonl"
            writer = AuditWriter(path)
            writer.append(
                AuditRecord(
                    request_id="00000000-0000-4000-8000-000000000006",
                    service_id=SERVICE_ID,
                    operation="update",
                    changed_field_roles=("routes", "expires"),
                    result="PASS",
                )
            )
            line = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(tuple(line), AUDIT_FIELDS)
            forbidden = ("url", "password", "username", "server", "item_id", "hash", "api_key")
            serialized = json.dumps(line).lower()
            for word in forbidden:
                self.assertNotIn(word, serialized)

    def test_audit_rejects_arbitrary_role(self) -> None:
        with self.assertRaises(AuditError):
            AuditRecord(
                request_id="00000000-0000-4000-8000-000000000006",
                service_id=SERVICE_ID,
                operation="update",
                changed_field_roles=("password:secret",),
                result="PASS",
            ).to_mapping()

    def test_audit_allows_recreate_existing_without_item_ids(self) -> None:
        mapping = AuditRecord(
            request_id="00000000-0000-4000-8000-000000000006",
            service_id=SERVICE_ID,
            operation="recreate_existing",
            changed_field_roles=("routes",),
            result="PASS",
        ).to_mapping()
        self.assertEqual(mapping["operation"], "recreate_existing")
        self.assertNotIn("item_id", mapping)


if __name__ == "__main__":
    unittest.main()
