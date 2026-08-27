from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from emby_broker.audit import AuditWriter
from emby_broker.item_builder import SensitiveItemJSON
from emby_broker.planner_schema import PlannerPlan
from emby_broker.production_op_adapter import ArchiveResult, CreatedItem, ScopedField
from emby_broker.production_registry import ProductionRegistryError, ServiceRegistry
from emby_broker.workflow import (
    ConfirmationRequired,
    ProductionWorkflow,
    ReplayRejected,
    render_local_preview,
)


OLD_ITEM_ID = "A" * 26
NEW_ITEM_ID = "B" * 26
SERVICE_ID = "00000000-0000-4000-8000-000000000007"
NOTICE = """Example Emby
用户名：alice@example.com
密码：Aa9_super_secret_20260821
安全密码：Bb8_secondary_secret_20260821
到期时间：2027-08-21
服务器：美国西部
主线路：http://192.0.2.10:8096/emby
备用线路：https://backup.example.com:443/emby
"""


class StaticPlanner:
    def __init__(
        self,
        *,
        matched: str | None,
        include_username: bool = True,
        include_password: bool = True,
        route_count: int = 2,
        service_name: str = "Example",
    ) -> None:
        self.matched = matched
        self.include_username = include_username
        self.include_password = include_password
        self.route_count = route_count
        self.service_name = service_name

    def plan(
        self, intake: object, *, public_services: tuple[dict[str, object], ...]
    ) -> PlannerPlan:
        username_refs = intake.value_map.references()
        secret_refs = intake.secret_map.references()
        mapping = {
            "schema_version": 2,
            "operation": "create_or_update",
            "matched_service_id": self.matched,
            "service_display_name": self.service_name,
            "username_ref": (
                username_refs[0] if self.include_username and username_refs else None
            ),
            "password_ref": (
                secret_refs[0] if self.include_password and secret_refs else None
            ),
            "secondary_password_ref": secret_refs[1] if len(secret_refs) > 1 else None,
            "expires": "2027-08-21",
            "server": "美国西部",
            "routes": [
                {"route_ref": reference}
                for reference in intake.route_map.references()[: self.route_count]
            ],
        }
        return PlannerPlan.from_mapping(
            mapping,
            known_service_ids=frozenset(
                str(record["service_id"]) for record in public_services
            ),
            secret_map=intake.secret_map,
            url_map=intake.url_map,
            value_map=intake.value_map,
            route_map=intake.route_map,
        )


class MemoryAdapter:
    def __init__(self, events: list[str] | None = None) -> None:
        self.events = events if events is not None else []
        self.values: dict[tuple[str, str, str], str] = {}
        self.create_calls = 0
        self.read_calls = 0
        self.update_calls = 0
        self.archive_calls = 0
        self.created_document: dict[str, object] | None = None
        self.fail_create = False
        self.fail_readback_after_create = False
        self.fail_archive = False
        self.archive_already_absent = False

    def create_item(self, payload: SensitiveItemJSON) -> CreatedItem:
        self.create_calls += 1
        self.events.append(f"create:{NEW_ITEM_ID}")
        if self.fail_create:
            payload.clear()
            raise RuntimeError("simulated create failure")
        document = json.loads(payload.text)
        payload.clear()
        self.created_document = document
        section_labels = {
            section["id"]: section["label"] for section in document["sections"]
        }
        for field in document["fields"]:
            section = section_labels.get(field.get("section", {}).get("id"))
            if section in {"Routes", "Subscription", "Identity"}:
                self.values[(NEW_ITEM_ID, section, field["label"])] = field["value"]
        return CreatedItem(NEW_ITEM_ID, document["title"])

    def read_fields(
        self, item_id: str, fields: tuple[tuple[str, str], ...]
    ) -> tuple[ScopedField, ...]:
        self.read_calls += 1
        self.events.append(f"read:{item_id}")
        if self.fail_readback_after_create and self.create_calls:
            raise RuntimeError("simulated readback failure")
        result: list[ScopedField] = []
        for section, label in fields:
            key = (item_id, section, label)
            if key in self.values:
                result.append(ScopedField(section, label, self.values[key]))
            elif section != "Routes":
                raise KeyError(key)
        return tuple(result)

    def update_assignments(
        self, item_id: str, assignments: dict[tuple[str, str], str]
    ) -> None:
        self.update_calls += 1
        self.events.append(f"update:{item_id}")

    def archive_item(self, item_id: str) -> ArchiveResult:
        self.archive_calls += 1
        self.events.append(f"archive:{item_id}")
        if self.fail_archive:
            raise RuntimeError("simulated archive failure")
        return ArchiveResult(
            old_item_already_absent=self.archive_already_absent
        )


class TrackingRegistry(ServiceRegistry):
    def __init__(
        self, path: Path, events: list[str], *, fail_replace: bool = False
    ) -> None:
        super().__init__(path)
        self.events = events
        self.fail_replace = fail_replace
        self.replace_calls = 0

    def replace_item_and_save(
        self,
        service_id: str,
        *,
        expected_item_id: str,
        new_item_id: str,
    ) -> object:
        self.replace_calls += 1
        if self.fail_replace:
            self.events.append("registry_failed")
            raise ProductionRegistryError("simulated registry failure")
        result = super().replace_item_and_save(
            service_id,
            expected_item_id=expected_item_id,
            new_item_id=new_item_id,
        )
        self.events.append(f"registry:{new_item_id}")
        return result


def registry_file(
    path: Path, events: list[str] | None = None, *, fail_replace: bool = False
) -> TrackingRegistry:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "services": [
                    {
                        "service_id": SERVICE_ID,
                        "display_name": "Example",
                        "aliases": ["Galaxy"],
                        "item_id": OLD_ITEM_ID,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return TrackingRegistry(
        path, events if events is not None else [], fail_replace=fail_replace
    ).load()


def make_existing_workflow(
    base: Path,
    *,
    planner: StaticPlanner | None = None,
    adapter: MemoryAdapter | None = None,
    events: list[str] | None = None,
    fail_registry: bool = False,
) -> tuple[ProductionWorkflow, MemoryAdapter, TrackingRegistry]:
    shared_events = events if events is not None else []
    selected_adapter = adapter or MemoryAdapter(shared_events)
    registry = registry_file(
        base / "services.json", shared_events, fail_replace=fail_registry
    )
    workflow = ProductionWorkflow(
        registry=registry,
        planner=planner or StaticPlanner(matched=SERVICE_ID),
        adapter=selected_adapter,
        audit=AuditWriter(base / "audit.jsonl"),
    )
    return workflow, selected_adapter, registry


class WorkflowTests(unittest.TestCase):
    def test_t1_existing_prepare_routes_to_recreate_without_old_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, adapter, _ = make_existing_workflow(Path(directory))
            session = workflow.prepare(NOTICE)
            self.assertEqual(session.operation, "recreate_existing")
            self.assertEqual(adapter.read_calls, 0)
            self.assertEqual(adapter.update_calls, 0)
            preview = render_local_preview(session)
            self.assertIn("操作：重建", preview)
            self.assertIn("最后把旧项目移入 1Password Archive（可恢复）", preview)
            self.assertIn("不读取或合并旧项目中的密码/线路", preview)
            workflow.cancel()

    def test_t2_recreate_json_uses_existing_service_id_and_preserves_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, adapter, registry = make_existing_workflow(Path(directory))
            result = workflow.confirm(
                workflow.prepare(NOTICE), insecure_http_confirmed=True
            )
            self.assertEqual(result.operation, "recreate_existing")
            self.assertEqual(result.service_id, SERVICE_ID)
            document = adapter.created_document
            self.assertIsNotNone(document)
            assert document is not None
            section_labels = {
                section["id"]: section["label"] for section in document["sections"]
            }
            identity = {
                field["label"]: field["value"]
                for field in document["fields"]
                if section_labels.get(field.get("section", {}).get("id")) == "Identity"
            }
            self.assertEqual(identity, {"service_id": SERVICE_ID})
            self.assertEqual(registry.get(SERVICE_ID).aliases, ("Galaxy",))

    def test_t3_recreate_minimum_input_gate_has_zero_operations(self) -> None:
        cases = (
            ("username", StaticPlanner(matched=SERVICE_ID, include_username=False)),
            ("password", StaticPlanner(matched=SERVICE_ID, include_password=False)),
            ("routes", StaticPlanner(matched=SERVICE_ID, route_count=0)),
        )
        for name, planner in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                workflow, adapter, registry = make_existing_workflow(
                    base, planner=planner
                )
                before = (base / "services.json").read_bytes()
                with self.assertRaisesRegex(
                    RuntimeError, "RESULT=RECREATE_INPUT_INCOMPLETE"
                ):
                    workflow.prepare(NOTICE)
                self.assertEqual(adapter.create_calls, 0)
                self.assertEqual(adapter.read_calls, 0)
                self.assertEqual(adapter.update_calls, 0)
                self.assertEqual(adapter.archive_calls, 0)
                self.assertEqual(registry.get(SERVICE_ID).item_id, OLD_ITEM_ID)
                self.assertEqual((base / "services.json").read_bytes(), before)

    def test_t4_successful_recreate_has_required_exact_semantic_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            events: list[str] = []
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), events=events
            )
            result = workflow.confirm(
                workflow.prepare(NOTICE), insecure_http_confirmed=True
            )
            self.assertEqual(
                events,
                [
                    f"create:{NEW_ITEM_ID}",
                    f"read:{NEW_ITEM_ID}",
                    f"registry:{NEW_ITEM_ID}",
                    f"archive:{OLD_ITEM_ID}",
                ],
            )
            self.assertEqual(result.item_id, NEW_ITEM_ID)
            self.assertEqual(result.result, "SUCCESS")
            self.assertFalse(result.old_item_already_absent)
            self.assertEqual(registry.get(SERVICE_ID).item_id, NEW_ITEM_ID)
            self.assertEqual(adapter.update_calls, 0)

    def test_old_item_already_absent_is_normal_success_and_registry_stays_new(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            events: list[str] = []
            adapter = MemoryAdapter(events)
            adapter.archive_already_absent = True
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), adapter=adapter, events=events
            )
            result = workflow.confirm(
                workflow.prepare(NOTICE), insecure_http_confirmed=True
            )
            self.assertEqual(result.result, "SUCCESS")
            self.assertTrue(result.old_item_already_absent)
            self.assertEqual(registry.get(SERVICE_ID).item_id, NEW_ITEM_ID)
            self.assertEqual(adapter.archive_calls, 1)
            self.assertEqual(
                events,
                [
                    f"create:{NEW_ITEM_ID}",
                    f"read:{NEW_ITEM_ID}",
                    f"registry:{NEW_ITEM_ID}",
                    f"archive:{OLD_ITEM_ID}",
                ],
            )

    def test_t5_create_failure_preserves_old_and_does_not_archive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            adapter = MemoryAdapter()
            adapter.fail_create = True
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), adapter=adapter
            )
            with self.assertRaisesRegex(RuntimeError, "simulated create failure"):
                workflow.confirm(
                    workflow.prepare(NOTICE), insecure_http_confirmed=True
                )
            self.assertEqual(registry.get(SERVICE_ID).item_id, OLD_ITEM_ID)
            self.assertEqual(adapter.create_calls, 1)
            self.assertEqual(adapter.read_calls, 0)
            self.assertEqual(adapter.archive_calls, 0)

    def test_t6_readback_failure_preserves_old_and_forbids_retry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            adapter = MemoryAdapter()
            adapter.fail_readback_after_create = True
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), adapter=adapter
            )
            session = workflow.prepare(NOTICE)
            with self.assertRaisesRegex(RuntimeError, "新项目已创建，但回读验证失败"):
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(registry.get(SERVICE_ID).item_id, OLD_ITEM_ID)
            self.assertEqual(adapter.create_calls, 1)
            self.assertEqual(adapter.read_calls, 1)
            self.assertEqual(adapter.archive_calls, 0)
            with self.assertRaises(ReplayRejected):
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(adapter.create_calls, 1)

    def test_t7_registry_failure_preserves_old_and_surfaces_partial_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), fail_registry=True
            )
            with self.assertRaisesRegex(
                RuntimeError,
                "RESULT=RECREATE_PARTIAL_NEW_CREATED_REGISTRY_NOT_SWITCHED",
            ):
                workflow.confirm(
                    workflow.prepare(NOTICE), insecure_http_confirmed=True
                )
            self.assertEqual(registry.get(SERVICE_ID).item_id, OLD_ITEM_ID)
            self.assertEqual(adapter.create_calls, 1)
            self.assertEqual(adapter.read_calls, 1)
            self.assertEqual(adapter.archive_calls, 0)

    def test_t8_archive_failure_keeps_new_registry_and_surfaces_partial_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            adapter = MemoryAdapter()
            adapter.fail_archive = True
            workflow, adapter, registry = make_existing_workflow(
                Path(directory), adapter=adapter
            )
            session = workflow.prepare(NOTICE)
            with self.assertRaisesRegex(
                RuntimeError, "RESULT=RECREATE_PARTIAL_OLD_NOT_ARCHIVED"
            ) as caught:
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(registry.get(SERVICE_ID).item_id, NEW_ITEM_ID)
            self.assertEqual(adapter.archive_calls, 1)
            self.assertIn(OLD_ITEM_ID, str(caught.exception))
            with self.assertRaises(ReplayRejected):
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(adapter.archive_calls, 1)

    def test_t10_new_service_create_regression(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            adapter = MemoryAdapter()
            workflow = ProductionWorkflow(
                registry=ServiceRegistry(base / "services.json").load(),
                planner=StaticPlanner(matched=None),
                adapter=adapter,
                audit=AuditWriter(base / "audit.jsonl"),
            )
            session = workflow.prepare(NOTICE)
            self.assertEqual(session.operation, "create")
            with self.assertRaises(ConfirmationRequired):
                workflow.confirm(session)
            result = workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(result.operation, "create")
            self.assertEqual(adapter.create_calls, 1)
            self.assertEqual(adapter.archive_calls, 0)
            saved = json.loads((base / "services.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["services"][0]["item_id"], NEW_ITEM_ID)

    def test_six_dynamic_route_labels_render_in_simple_preview(self) -> None:
        notice = """▎创建用户成功🎉DemoIris
· 用户名称 | demo-user
· 用户密码 | DUMMY_PASS

主线路（优先）
https://main.example.invalid

CF优选（测试说明）
https://cf.example.invalid

4837 优化线路
https://r4837.example.invalid

美国 4837
https://us4837.example.invalid

美西反代
https://west.example.invalid

美西2号
https://west2.example.invalid
"""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            adapter = MemoryAdapter()
            workflow = ProductionWorkflow(
                registry=ServiceRegistry(base / "services.json").load(),
                planner=StaticPlanner(
                    matched=None,
                    route_count=6,
                    service_name="DemoIris",
                ),
                adapter=adapter,
                audit=AuditWriter(base / "audit.jsonl"),
            )
            preview = render_local_preview(workflow.prepare(notice))
            for label in (
                "主线路",
                "CF优选",
                "4837 优化线路",
                "美国 4837",
                "美西反代",
                "美西2号",
            ):
                self.assertIn(f"{label}：", preview)
            self.assertNotIn("hostname", preview)
            self.assertEqual(adapter.create_calls, 0)
            workflow.cancel()

    def test_cancel_destroys_reference_maps_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            adapter = MemoryAdapter()
            workflow = ProductionWorkflow(
                registry=ServiceRegistry(base / "services.json").load(),
                planner=StaticPlanner(matched=None),
                adapter=adapter,
                audit=AuditWriter(base / "audit.jsonl"),
            )
            session = workflow.prepare(NOTICE)
            workflow.cancel()
            self.assertTrue(session.intake.secret_map.destroyed)
            self.assertTrue(session.intake.url_map.destroyed)
            self.assertTrue(session.intake.route_map.destroyed)
            self.assertEqual(adapter.create_calls, 0)
            self.assertFalse((base / "audit.jsonl").exists())

    def test_new_service_post_create_readback_failure_forbids_retry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            adapter = MemoryAdapter()
            adapter.fail_readback_after_create = True
            workflow = ProductionWorkflow(
                registry=ServiceRegistry(base / "services.json").load(),
                planner=StaticPlanner(matched=None),
                adapter=adapter,
                audit=AuditWriter(base / "audit.jsonl"),
            )
            session = workflow.prepare(NOTICE)
            with self.assertRaisesRegex(
                RuntimeError, "1Password 项目已创建，但后续验证失败。"
            ):
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(adapter.create_calls, 1)
            with self.assertRaises(ReplayRejected):
                workflow.confirm(session, insecure_http_confirmed=True)
            self.assertEqual(adapter.create_calls, 1)


if __name__ == "__main__":
    unittest.main()
