from __future__ import annotations

import unittest

from emby_broker.redaction import AuditRecordError, audit_json, make_audit_record


class RedactionTests(unittest.TestCase):
    def record(self) -> dict:
        return make_audit_record(
            request_id="00000000-0000-4000-8000-000000000001",
            service_id="demo",
            route_role="alternate",
            action="replace",
            confirmed=True,
            readback_match=True,
            result="PASS",
        )

    def test_audit_output_contains_only_allowlisted_metadata(self) -> None:
        serialized = audit_json(self.record())
        for forbidden in (
            "https://new.example.invalid:443",
            "demo-user",
            "DUMMY_ONLY_20260821",
            "token",
            "item_id",
            "vault",
        ):
            self.assertNotIn(forbidden, serialized)

    def test_arbitrary_item_or_url_fields_cannot_be_serialized(self) -> None:
        for field in ("url", "url_hash", "username", "password", "raw_stdout"):
            candidate = self.record()
            candidate[field] = "DUMMY_DATA_ONLY"
            with self.subTest(field=field):
                with self.assertRaises(AuditRecordError):
                    audit_json(candidate)


if __name__ == "__main__":
    unittest.main()
