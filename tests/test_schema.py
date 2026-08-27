from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from emby_broker.models import Proposal, ProposalValidationError
from emby_broker.p1_dummy import DummyItemError, validate_dummy_item
from emby_broker.registry import Registry, RegistryError


REQUEST_ID = "00000000-0000-4000-8000-000000000001"


def proposal() -> dict[str, object]:
    return {
        "schema_version": 1,
        "request_id": REQUEST_ID,
        "service_id": "demo",
        "route_role": "alternate",
        "action": "replace",
        "url_ref": "URL_1",
    }


class ProposalSchemaTests(unittest.TestCase):
    def test_exact_schema_is_accepted(self) -> None:
        parsed = Proposal.from_mapping(proposal())
        self.assertEqual(parsed.route_role, "alternate")

    def test_unknown_fields_are_rejected_without_echoing_values(self) -> None:
        for field, value in (
            ("vault", "SHOULD_NOT_APPEAR"),
            ("item_id", "SHOULD_NOT_APPEAR"),
            ("password", "SHOULD_NOT_APPEAR"),
            ("token", "SHOULD_NOT_APPEAR"),
            ("username", "SHOULD_NOT_APPEAR"),
            ("url", "https://should-not-appear.invalid"),
            ("shell_command", "SHOULD_NOT_APPEAR"),
        ):
            with self.subTest(field=field):
                candidate = proposal()
                candidate[field] = value
                with self.assertRaises(ProposalValidationError) as caught:
                    Proposal.from_mapping(candidate)
                self.assertNotIn(str(value), str(caught.exception))

    def test_bad_version_action_role_and_request_id_are_rejected(self) -> None:
        cases = (
            ("schema_version", 2),
            ("schema_version", True),
            ("action", "delete"),
            ("route_role", "primary"),
            ("request_id", "not-a-uuid"),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                candidate = proposal()
                candidate[field] = value
                with self.assertRaises(ProposalValidationError):
                    Proposal.from_mapping(candidate)

    def test_registry_allows_only_reviewed_service_and_routes(self) -> None:
        registry = Registry(
            {
                "demo": {
                    "item_id": "DUMMY_ITEM_ID_TO_BE_FILLED_BY_USER",
                    "allowed_routes": {"alternate": "Alternate", "official": "Official"},
                }
            }
        )
        self.assertEqual(registry.resolve("demo", "alternate").field_label, "Alternate")
        with self.assertRaises(RegistryError):
            registry.resolve("missing", "alternate")
        with self.assertRaises(RegistryError):
            registry.resolve("demo", "backup_1")


class DummyItemGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        fixture_path = Path(__file__).parents[1] / "fixtures" / "demo_item.json"
        cls.fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        cls.item_id = cls.fixture["id"]

    def test_exact_dummy_item_is_accepted(self) -> None:
        snapshot = validate_dummy_item(
            self.fixture, vault="Emby-Test", supplied_item_id=self.item_id
        )
        self.assertEqual(snapshot.service_id, "demo")

    def test_wrong_vault_title_and_real_endpoint_are_rejected(self) -> None:
        with self.assertRaises(DummyItemError):
            validate_dummy_item(
                self.fixture, vault="Different Example Vault", supplied_item_id=self.item_id
            )

        wrong_title = copy.deepcopy(self.fixture)
        wrong_title["title"] = "Another Item"
        with self.assertRaises(DummyItemError):
            validate_dummy_item(
                wrong_title, vault="Emby-Test", supplied_item_id=self.item_id
            )

        real_endpoint = copy.deepcopy(self.fixture)
        next(field for field in real_endpoint["fields"] if field["label"] == "Alternate")[
            "value"
        ] = "https://emby.example.com"
        with self.assertRaises(DummyItemError):
            validate_dummy_item(
                real_endpoint, vault="Emby-Test", supplied_item_id=self.item_id
            )

        wrong_reserved_endpoint = copy.deepcopy(self.fixture)
        next(
            field
            for field in wrong_reserved_endpoint["fields"]
            if field["label"] == "Official"
        )["value"] = "https://other.example.invalid:443"
        with self.assertRaises(DummyItemError):
            validate_dummy_item(
                wrong_reserved_endpoint,
                vault="Emby-Test",
                supplied_item_id=self.item_id,
            )

    def test_passkey_or_token_shaped_data_is_rejected(self) -> None:
        candidate = copy.deepcopy(self.fixture)
        candidate["passkeys"] = [{"credential": "dummy"}]
        with self.assertRaises(DummyItemError):
            validate_dummy_item(
                candidate, vault="Emby-Test", supplied_item_id=self.item_id
            )


if __name__ == "__main__":
    unittest.main()
