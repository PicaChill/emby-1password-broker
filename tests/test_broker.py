from __future__ import annotations

import unittest

from emby_broker.broker import (
    Broker,
    BrokerError,
    ConfirmationRequired,
    ReadbackMismatch,
    ReplayRejected,
)
from emby_broker.op_adapter import AdapterError, AdapterTimeout, MockOpAdapter
from emby_broker.registry import Registry


ITEM_ID = "DUMMY_ITEM_ID_TO_BE_FILLED_BY_USER"
OLD_URL = "https://old.example.invalid:443"
NEW_URL = "https://new.example.invalid:443"


def registry() -> Registry:
    return Registry(
        {
            "demo": {
                "item_id": ITEM_ID,
                "allowed_routes": {"alternate": "Alternate", "official": "Official"},
            }
        }
    )


def proposal(request_id: str = "00000000-0000-4000-8000-000000000001") -> dict:
    return {
        "schema_version": 1,
        "request_id": request_id,
        "service_id": "demo",
        "route_role": "alternate",
        "action": "replace",
        "url_ref": "URL_1",
    }


class BrokerTests(unittest.TestCase):
    def adapter(self, **kwargs) -> MockOpAdapter:
        return MockOpAdapter(
            item_id=ITEM_ID,
            routes={"Alternate": OLD_URL, "Official": "https://official.example.invalid:443"},
            **kwargs,
        )

    def test_success_uses_narrow_sequence_and_safe_audit(self) -> None:
        adapter = self.adapter()
        result = Broker(registry=registry(), adapter=adapter).execute(
            proposal(), url_refs={"URL_1": NEW_URL}, confirmed=True
        )
        self.assertEqual(adapter.write_count, 1)
        self.assertEqual(adapter.calls["get_route"], 1)
        self.assertEqual(adapter.calls["preview_route_replace"], 1)
        self.assertEqual(adapter.calls["replace_route"], 1)
        self.assertEqual(adapter.calls["readback_route"], 1)
        self.assertEqual(
            tuple(result.audit_record),
            (
                "request_id",
                "service_id",
                "route_role",
                "action",
                "confirmed",
                "readback_match",
                "result",
            ),
        )
        self.assertNotIn(NEW_URL, repr(result.audit_record))

    def test_confirmation_is_not_automatic(self) -> None:
        adapter = self.adapter()
        broker = Broker(registry=registry(), adapter=adapter)
        with self.assertRaises(ConfirmationRequired):
            broker.execute(proposal(), url_refs={"URL_1": NEW_URL}, confirmed=False)
        self.assertEqual(sum(adapter.calls.values()), 0)
        self.assertEqual(adapter.write_count, 0)

    def test_unknown_service_and_unregistered_route_fail_before_adapter(self) -> None:
        for field, value in (("service_id", "unknown"), ("route_role", "backup_1")):
            with self.subTest(field=field):
                adapter = self.adapter()
                candidate = proposal()
                candidate[field] = value
                with self.assertRaises(BrokerError):
                    Broker(registry=registry(), adapter=adapter).execute(
                        candidate, url_refs={"URL_1": NEW_URL}, confirmed=True
                    )
                self.assertEqual(sum(adapter.calls.values()), 0)

    def test_real_endpoint_fails_before_adapter(self) -> None:
        adapter = self.adapter()
        with self.assertRaises(BrokerError):
            Broker(registry=registry(), adapter=adapter).execute(
                proposal(),
                url_refs={"URL_1": "https://real.example.com"},
                confirmed=True,
            )
        self.assertEqual(sum(adapter.calls.values()), 0)

    def test_cli_style_error_and_timeout_fail_without_retry(self) -> None:
        for failure in (AdapterError("simulated"), AdapterTimeout("simulated")):
            with self.subTest(failure=type(failure).__name__):
                adapter = self.adapter(fail_before={"replace_route": failure})
                with self.assertRaises(BrokerError):
                    Broker(registry=registry(), adapter=adapter).execute(
                        proposal(), url_refs={"URL_1": NEW_URL}, confirmed=True
                    )
                self.assertEqual(adapter.calls["replace_route"], 1)
                self.assertEqual(adapter.write_count, 0)

    def test_ambiguous_timeout_after_write_is_consumed_and_not_retried(self) -> None:
        adapter = self.adapter(timeout_after_write=True)
        broker = Broker(registry=registry(), adapter=adapter)
        with self.assertRaises(BrokerError):
            broker.execute(proposal(), url_refs={"URL_1": NEW_URL}, confirmed=True)
        self.assertEqual(adapter.write_count, 1)
        with self.assertRaises(ReplayRejected):
            broker.execute(proposal(), url_refs={"URL_1": NEW_URL}, confirmed=True)
        self.assertEqual(adapter.write_count, 1)

    def test_readback_mismatch_fails_closed(self) -> None:
        adapter = self.adapter(forced_readback=OLD_URL)
        with self.assertRaises(ReadbackMismatch):
            Broker(registry=registry(), adapter=adapter).execute(
                proposal(), url_refs={"URL_1": NEW_URL}, confirmed=True
            )
        self.assertEqual(adapter.write_count, 1)


if __name__ == "__main__":
    unittest.main()
