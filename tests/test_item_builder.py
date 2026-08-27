from __future__ import annotations

import json
import unittest

from emby_broker.intake import sanitize_notice
from emby_broker.item_builder import (
    SECTION_LABELS,
    build_create_item_json,
)
from emby_broker.planner_schema import PlannerPlan
from emby_broker.secret_refs import SecretMap, UrlMap, ValueMap


class ItemBuilderTests(unittest.TestCase):
    def test_login_layout_conceals_secrets_and_has_no_autofill_website(self) -> None:
        intake = sanitize_notice(
            """Example Emby
用户名: demo-user
密码: DUMMY_PASSWORD_NEVER_SEND
安全密码: DUMMY_SECONDARY_NEVER_SEND
到期时间: 2027-08-21
服务器: West
主线路: https://primary.example.invalid:443
备用线路: https://backup.example.invalid:443
"""
        )
        plan = PlannerPlan.from_mapping(
            {
                "schema_version": 2,
                "operation": "create_or_update",
                "matched_service_id": None,
                "service_display_name": "Example",
                "username_ref": "USERNAME_REF_1",
                "password_ref": "SECRET_REF_1",
                "secondary_password_ref": "SECRET_REF_2",
                "expires": "2027-08-21",
                "server": "West",
                "routes": [
                    {"route_ref": "ROUTE_REF_1"},
                    {"route_ref": "ROUTE_REF_2"},
                ],
            },
            known_service_ids=frozenset(),
            secret_map=intake.secret_map,
            url_map=intake.url_map,
            value_map=intake.value_map,
            route_map=intake.route_map,
        )
        payload = build_create_item_json(
            plan,
            service_id="00000000-0000-4000-8000-000000000009",
            secret_map=intake.secret_map,
            url_map=intake.url_map,
            value_map=intake.value_map,
        )
        item = json.loads(payload.text)
        self.assertEqual(item["category"], "LOGIN")
        self.assertEqual(item["title"], "Example Emby")
        self.assertEqual(item["tags"], ["Emby"])
        self.assertNotIn("urls", item)
        self.assertNotIn("website", item)
        self.assertIn("sections", item)
        section_ids = [section["id"] for section in item["sections"]]
        self.assertEqual(len(section_ids), len(set(section_ids)))
        section_labels = {
            section["id"]: section["label"] for section in item["sections"]
        }
        self.assertEqual(section_labels, dict(SECTION_LABELS))
        for field in item["fields"]:
            if "section" in field:
                self.assertEqual(set(field["section"]), {"id"})
                self.assertIn(field["section"]["id"], section_labels)
        fields = {
            (
                section_labels.get(field.get("section", {}).get("id")),
                field["label"],
            ): field
            for field in item["fields"]
        }
        self.assertEqual(fields[(None, "username")]["purpose"], "USERNAME")
        self.assertEqual(fields[(None, "password")]["type"], "CONCEALED")
        self.assertEqual(fields[(None, "password")]["purpose"], "PASSWORD")
        self.assertEqual(fields[("Account", "安全密码")]["type"], "CONCEALED")
        self.assertEqual(fields[("Routes", "主线路")]["type"], "URL")
        self.assertEqual(fields[("Routes", "备用线路")]["type"], "URL")
        route_ids = [
            field["id"]
            for field in item["fields"]
            if section_labels.get(field.get("section", {}).get("id")) == "Routes"
        ]
        self.assertEqual(route_ids, ["route_1", "route_2"])

    def test_only_sections_with_fields_are_declared_and_identity_is_always_present(self) -> None:
        plan = PlannerPlan(
            schema_version=2,
            operation="create_or_update",
            matched_service_id=None,
            service_display_name="Demo",
            username_ref=None,
            password_ref=None,
            secondary_password_ref=None,
            expires=None,
            server=None,
            routes=(),
        )
        payload = build_create_item_json(
            plan,
            service_id="00000000-0000-4000-8000-000000000010",
            secret_map=SecretMap(),
            url_map=UrlMap(),
            value_map=ValueMap(),
        )
        item = json.loads(payload.text)
        self.assertEqual(
            item["sections"], [{"id": "identity", "label": "Identity"}]
        )
        custom_fields = [field for field in item["fields"] if "section" in field]
        self.assertEqual(len(custom_fields), 1)
        self.assertEqual(custom_fields[0]["section"], {"id": "identity"})


if __name__ == "__main__":
    unittest.main()
