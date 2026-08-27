from __future__ import annotations

import unittest

from emby_broker.broker import Broker, ReplayRejected
from emby_broker.op_adapter import MockOpAdapter
from emby_broker.registry import Registry


class ReplayTests(unittest.TestCase):
    def test_second_submission_is_rejected_without_another_adapter_call(self) -> None:
        item_id = "DUMMY_ITEM_ID_TO_BE_FILLED_BY_USER"
        adapter = MockOpAdapter(
            item_id=item_id,
            routes={
                "Alternate": "https://old.example.invalid:443",
                "Official": "https://official.example.invalid:443",
            },
        )
        broker = Broker(
            registry=Registry(
                {
                    "demo": {
                        "item_id": item_id,
                        "allowed_routes": {"alternate": "Alternate", "official": "Official"},
                    }
                }
            ),
            adapter=adapter,
        )
        proposal = {
            "schema_version": 1,
            "request_id": "00000000-0000-4000-8000-000000000002",
            "service_id": "demo",
            "route_role": "alternate",
            "action": "replace",
            "url_ref": "URL_1",
        }
        refs = {"URL_1": "https://new.example.invalid:443"}

        broker.execute(proposal, url_refs=refs, confirmed=True)
        calls_after_first = adapter.calls.copy()
        with self.assertRaises(ReplayRejected):
            broker.execute(proposal, url_refs=refs, confirmed=True)

        self.assertEqual(adapter.calls, calls_after_first)
        self.assertEqual(adapter.write_count, 1)


if __name__ == "__main__":
    unittest.main()
