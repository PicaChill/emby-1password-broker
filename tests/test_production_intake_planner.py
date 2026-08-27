from __future__ import annotations

import json
import pickle
from types import SimpleNamespace
import unittest
from unittest import mock

from emby_broker.intake import (
    AmbiguousCredentialError,
    SplitEndpointError,
    sanitize_notice,
)
from emby_broker.planner import DEFAULT_MODEL, OpenAIPlanner, PlannerError
from emby_broker.planner_schema import PlannerPlan, PlannerValidationError
from emby_broker.url_policy import UrlPolicyError, compare_production_route_warnings


NOTICE = """Example Emby 开通通知
用户名：alice@example.com
密码：Aa9_super_secret_20260821
安全密码：Bb8_secondary_secret_20260821
到期时间：2027-08-21
服务器：美国西部
主线路：https://media.example.com:443/emby
"""


def valid_plan(**overrides: object) -> dict[str, object]:
    result: dict[str, object] = {
        "schema_version": 2,
        "operation": "create_or_update",
        "matched_service_id": None,
        "service_display_name": "Example",
        "username_ref": "USERNAME_REF_1",
        "password_ref": "SECRET_REF_1",
        "secondary_password_ref": "SECRET_REF_2",
        "expires": "2027-08-21",
        "server": "美国西部",
        "routes": [{"route_ref": "ROUTE_REF_1"}],
    }
    result.update(overrides)
    return result


class FakeResponses:
    def __init__(self, output: dict[str, object]) -> None:
        self.output = output
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return SimpleNamespace(output_text=json.dumps(self.output, ensure_ascii=False))


class IntakeBoundaryTests(unittest.TestCase):
    def test_split_endpoint_production_style_is_local_refs_only(self) -> None:
        notice = """DemoSplit
账号：demo-user
密码：DUMMY_PASS
到期：2026-09-14 20:28:14
线路类型：普通线路
域名/IP：media.example.invalid
端口：443
协议：https
"""
        intake = sanitize_notice(notice)
        self.assertEqual(intake.service_name_candidates, ("DemoSplit",))
        self.assertEqual(intake.value_map.get("USERNAME_REF_1"), "demo-user")
        self.assertEqual(intake.secret_map.get("SECRET_REF_1"), "DUMMY_PASS")
        self.assertEqual(
            intake.route_map.public_candidates(),
            ({"route_ref": "ROUTE_REF_1", "label": "主线路"},),
        )
        candidate = intake.route_map.get("ROUTE_REF_1")
        synthesized = "https://media.example.invalid:443"
        self.assertEqual(intake.url_map.get(candidate.url_ref), synthesized)
        self.assertNotIn("media.example.invalid", intake.sanitized_text)
        self.assertNotIn(synthesized, intake.sanitized_text)

        responses = FakeResponses(
            valid_plan(
                service_display_name="DemoSplit",
                secondary_password_ref=None,
                expires="2026-09-14 20:28:14",
                server=None,
            )
        )
        plan = OpenAIPlanner(client=SimpleNamespace(responses=responses)).plan(
            intake, public_services=()
        )
        self.assertIsNone(plan.server)
        self.assertEqual(plan.routes[0].route_ref, "ROUTE_REF_1")
        serialized = json.dumps(responses.calls[0], ensure_ascii=False)
        for raw in (
            "demo-user",
            "DUMMY_PASS",
            "media.example.invalid",
            synthesized,
        ):
            self.assertNotIn(raw, serialized)

    def test_split_protocol_and_host_without_port_adds_no_default(self) -> None:
        notice = """DemoNoPort
账号：demo-user
密码：DUMMY_PASS
线路类型：普通线路

ＰＲＯＴＯＣＯＬ：https
ＨＯＳＴＮＡＭＥ：media.example.invalid
"""
        intake = sanitize_notice(notice)
        candidate = intake.route_map.get("ROUTE_REF_1")
        self.assertEqual(
            intake.url_map.get(candidate.url_ref),
            "https://media.example.invalid",
        )
        self.assertEqual(candidate.label, "主线路")
        self.assertNotIn(":443", intake.sanitized_text)

    def test_split_ipv4_preserves_raw_ip_warning(self) -> None:
        intake = sanitize_notice(
            "DemoIPv4\n账号：demo-user\n密码：DUMMY_PASS\n"
            "线路类型：普通线路\n域名/IP：192.0.2.10\n端口：443\n协议：https\n"
        )
        candidate = intake.route_map.get("ROUTE_REF_1")
        url = intake.url_map.get(candidate.url_ref)
        self.assertEqual(url, "https://192.0.2.10:443")
        self.assertIn(
            "DESTINATION_IS_RAW_IP",
            compare_production_route_warnings(None, url),
        )

    def test_split_ipv6_is_canonicalized_with_brackets(self) -> None:
        intake = sanitize_notice(
            "DemoIPv6\n账号：demo-user\n密码：DUMMY_PASS\n"
            "线路类型：普通线路\n域名/IP：2001:db8::1\n端口：443\n协议：https\n"
        )
        candidate = intake.route_map.get("ROUTE_REF_1")
        self.assertEqual(
            intake.url_map.get(candidate.url_ref),
            "https://[2001:db8::1]:443",
        )

    def test_invalid_split_protocol_fails_before_model(self) -> None:
        with self.assertRaises(SplitEndpointError):
            sanitize_notice(
                "DemoBadScheme\n账号：demo-user\n密码：DUMMY_PASS\n"
                "域名/IP：media.example.invalid\n协议：ftp\n"
            )

    def test_invalid_split_ports_fail_before_model(self) -> None:
        for port in ("0", "65536", "abc"):
            with self.subTest(port=port):
                with self.assertRaises(SplitEndpointError):
                    sanitize_notice(
                        "DemoBadPort\n账号：demo-user\n密码：DUMMY_PASS\n"
                        "域名/IP：media.example.invalid\n"
                        f"端口：{port}\n协议：https\n"
                    )

    def test_ambiguous_or_malformed_split_endpoint_fails_closed(self) -> None:
        notices = (
            "DemoConflict\n域名：a.example.invalid\n域名：b.example.invalid\n端口：443\n协议：https\n",
            "DemoCross\n域名：a.example.invalid\n说明：不要跨块组合\n协议：https\n",
            "DemoWhitespace\n域名/IP：media example.invalid\n协议：https\n",
            "DemoIncomplete\n端口：443\n协议：https\n",
            "DemoLeak\n备注：media.example.invalid\n域名/IP：media.example.invalid\n协议：https\n",
        )
        for notice in notices:
            with self.subTest(notice=notice.splitlines()[0]):
                with self.assertRaises(SplitEndpointError):
                    sanitize_notice(notice)

    def test_literal_url_route_regression_is_unchanged(self) -> None:
        url = "https://media.example.invalid:443"
        intake = sanitize_notice(
            f"DemoLiteral\n账号：demo-user\n密码：DUMMY_PASS\n线路：{url}\n"
        )
        self.assertEqual(intake.service_name_candidates, ("DemoLiteral",))
        self.assertEqual(
            intake.route_map.public_candidates(),
            ({"route_ref": "ROUTE_REF_1", "label": "主线路"},),
        )
        candidate = intake.route_map.get("ROUTE_REF_1")
        self.assertEqual(intake.url_map.get(candidate.url_ref), url)

    def test_bare_first_line_service_name_is_fallback_candidate(self) -> None:
        for name in ("瞬影", "Mhot"):
            with self.subTest(name=name):
                intake = sanitize_notice(
                    f"{name}\n账号：demo-user\n密码：DUMMY_PASS\n"
                    "线路：https://route-1.example.invalid"
                )
                self.assertEqual(intake.service_name_candidates[0], name)

        for generic in ("创建用户成功", "开通成功", "Emby 通知", "用户信息", "账号信息"):
            with self.subTest(generic=generic):
                intake = sanitize_notice(
                    f"{generic}\n账号：demo-user\n密码：DUMMY_PASS\n"
                    "线路：https://route-1.example.invalid"
                )
                self.assertNotIn(generic, intake.service_name_candidates)

    def test_credential_value_prefix_labels_remain_complete_local_values(self) -> None:
        cases = (
            ("账号: user@example.com", "username", "user@example.com", ("user", "@example.com")),
            ("账号: username123", "username", "username123", ("username", "123")),
            ("账号: user", "username", "user", ("user",)),
            ("密码: password123", "secret", "password123", ("password", "123")),
            ("密码: tokenABC123", "secret", "tokenABC123", ("token", "ABC123")),
            ("密码: password", "secret", "password", ("password",)),
        )
        for raw, kind, expected, leaked_parts in cases:
            with self.subTest(raw=raw):
                intake = sanitize_notice(raw)
                if kind == "username":
                    self.assertEqual(intake.value_map.references(), ("USERNAME_REF_1",))
                    actual = intake.value_map.get("USERNAME_REF_1")
                else:
                    self.assertEqual(intake.secret_map.references(), ("SECRET_REF_1",))
                    actual = intake.secret_map.get("SECRET_REF_1")
                self.assertEqual(actual, expected)
                self.assertNotIn(expected, intake.sanitized_text)
                for leaked in leaked_parts:
                    self.assertNotIn(leaked, intake.sanitized_text)

        combined = sanitize_notice("账号: user\n密码: password\n")
        self.assertEqual(combined.value_map.get("USERNAME_REF_1"), "user")
        self.assertEqual(combined.secret_map.get("SECRET_REF_1"), "password")
        self.assertNotIn("user", combined.sanitized_text)
        self.assertNotIn("password", combined.sanitized_text)

    def test_multiple_fields_with_value_prefix_labels_are_safe_in_model_payload(self) -> None:
        notice = """DemoSafety Emby
用户名: user123 密码: password123
主线路: https://safety.example.invalid
"""
        intake = sanitize_notice(notice)
        self.assertEqual(intake.value_map.get("USERNAME_REF_1"), "user123")
        self.assertEqual(intake.secret_map.get("SECRET_REF_1"), "password123")
        responses = FakeResponses(
            valid_plan(
                service_display_name="DemoSafety",
                secondary_password_ref=None,
                expires=None,
                server=None,
            )
        )
        OpenAIPlanner(client=SimpleNamespace(responses=responses)).plan(
            intake, public_services=()
        )
        user_payload = json.loads(responses.calls[0]["input"][1]["content"])
        sanitized_notice = user_payload["sanitized_notice"]
        for leaked in (
            "user123",
            "user",
            "123",
            "password123",
            "password",
        ):
            self.assertNotIn(leaked, sanitized_notice)

    def test_compact_inline_fields_and_service_name_are_grounded(self) -> None:
        notice = """DemoCompact：线路https://compact.example.invalid
账号demo-user 密码DUMMY_PASS
"""
        intake = sanitize_notice(notice)
        self.assertEqual(intake.service_name_candidates, ("DemoCompact",))
        self.assertEqual(intake.value_map.get("USERNAME_REF_1"), "demo-user")
        self.assertEqual(intake.secret_map.get("SECRET_REF_1"), "DUMMY_PASS")
        self.assertEqual(
            intake.route_map.public_candidates(),
            ({"route_ref": "ROUTE_REF_1", "label": "主线路"},),
        )
        responses = FakeResponses(
            valid_plan(
                service_display_name="DemoCompact",
                secondary_password_ref=None,
                expires=None,
                server=None,
            )
        )
        OpenAIPlanner(client=SimpleNamespace(responses=responses)).plan(
            intake, public_services=()
        )
        serialized = json.dumps(responses.calls[0], ensure_ascii=False)
        for raw in (
            "demo-user",
            "DUMMY_PASS",
            "https://compact.example.invalid",
        ):
            self.assertNotIn(raw, serialized)

    def test_emoji_prefixes_and_four_numbered_routes(self) -> None:
        notice = """👤 账号：demo-user
密码：DUMMY_PASS
🖥️ 服务器：DemoFoam
🔐 权限：普通线路

1. 线路1（通用线路）
   https://r1.example.invalid
2. 线路2（通用线路）
   https://r2.example.invalid
3. 线路3（通用线路）
   https://r3.example.invalid
4. 线路4（通用线路）
   https://r4.example.invalid
"""
        intake = sanitize_notice(notice)
        self.assertEqual(intake.service_name_candidates, ("DemoFoam",))
        self.assertEqual(intake.value_map.get("USERNAME_REF_1"), "demo-user")
        self.assertEqual(intake.secret_map.get("SECRET_REF_1"), "DUMMY_PASS")
        self.assertEqual(
            [candidate["label"] for candidate in intake.route_map.public_candidates()],
            ["线路1", "线路2", "线路3", "线路4"],
        )

    def test_unlabeled_routes_get_deterministic_source_order_labels(self) -> None:
        intake = sanitize_notice(
            "Demo Emby\nhttps://first.example.invalid\nhttps://second.example.invalid\n"
        )
        self.assertEqual(
            [candidate["label"] for candidate in intake.route_map.public_candidates()],
            ["线路1", "线路2"],
        )

    def test_six_named_routes_can_be_selected_while_danmu_is_omitted(self) -> None:
        notice = """▎创建用户成功🎉DemoIris
· 用户名称 | demo-user
· 用户密码 | DUMMY_PASS
· 当前线路：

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

弹幕 API
https://danmu.example.invalid
"""
        intake = sanitize_notice(notice)
        labels = [
            candidate["label"] for candidate in intake.route_map.public_candidates()
        ]
        self.assertEqual(
            labels,
            ["主线路", "CF优选", "4837 优化线路", "美国 4837", "美西反代", "美西2号", "弹幕 API"],
        )
        responses = FakeResponses(
            valid_plan(
                service_display_name="DemoIris",
                secondary_password_ref=None,
                expires=None,
                server=None,
                routes=[{"route_ref": f"ROUTE_REF_{index}"} for index in range(1, 7)],
            )
        )
        plan = OpenAIPlanner(client=SimpleNamespace(responses=responses)).plan(
            intake, public_services=()
        )
        self.assertEqual([route.label for route in plan.routes], labels[:6])
        self.assertNotIn("弹幕 API", [route.label for route in plan.routes])
        serialized = json.dumps(responses.calls[0], ensure_ascii=False)
        for raw in (
            "demo-user",
            "DUMMY_PASS",
            "https://main.example.invalid",
            "https://danmu.example.invalid",
        ):
            self.assertNotIn(raw, serialized)

    def test_all_credentials_username_and_url_are_local_refs(self) -> None:
        result = sanitize_notice(NOTICE)
        for raw in (
            "alice@example.com",
            "Aa9_super_secret_20260821",
            "Bb8_secondary_secret_20260821",
            "https://media.example.com:443/emby",
        ):
            self.assertNotIn(raw, result.sanitized_text)
            self.assertNotIn(raw, repr(result))
        self.assertIn("<USERNAME_REF_1>", result.sanitized_text)
        self.assertIn("<SECRET_REF_1>", result.sanitized_text)
        self.assertIn("<SECRET_REF_2>", result.sanitized_text)
        self.assertIn("<ROUTE_REF_1>", result.sanitized_text)

    def test_maps_cannot_be_pickled_and_are_destroyed_on_clear(self) -> None:
        result = sanitize_notice(NOTICE)
        with self.assertRaises(TypeError):
            pickle.dumps(result.secret_map)
        with self.assertRaises(TypeError):
            pickle.dumps(result.route_map)
        result.clear()
        self.assertTrue(result.secret_map.destroyed)
        self.assertEqual(result.secret_map.references(), ())
        self.assertEqual(result.url_map.references(), ())
        self.assertTrue(result.route_map.destroyed)

    def test_unlabeled_high_entropy_value_fails_closed(self) -> None:
        with self.assertRaises(AmbiguousCredentialError) as caught:
            sanitize_notice("Example Emby\n备注: eyJhbGciOiJIUzI1NiJ9.abcdefghijklmno.signaturevalue123")
        self.assertNotIn("eyJ", str(caught.exception))

    def test_credential_query_and_url_userinfo_fail_before_planner(self) -> None:
        for url in (
            "https://example.com/?access_token=DUMMY",
            "https://user:pass@example.com/emby",
        ):
            with self.subTest(url=url):
                with self.assertRaises(UrlPolicyError):
                    sanitize_notice(f"Example Emby\n主线路: {url}")

    def test_required_secret_label_variants_are_all_referenced(self) -> None:
        labels = (
            "用户密码",
            "密码",
            "password",
            "passwd",
            "pwd",
            "安全密码",
            "二级密码",
            "secondary password",
            "security password",
            "token",
            "access token",
            "api key",
            "apikey",
            "secret",
            "authorization",
            "cookie",
            "session",
        )
        notice = "\n".join(
            f"{label}: Aa9_Value_{index:02d}_Credential" for index, label in enumerate(labels)
        )
        result = sanitize_notice(notice)
        self.assertEqual(len(result.secret_map), len(labels))
        self.assertNotIn("Credential", result.sanitized_text)

    def test_only_known_one_time_annotations_are_split_from_secret(self) -> None:
        annotations = (
            "（仅发送一次）",
            "(仅发送一次)",
            "（仅显示一次）",
            "(仅显示一次)",
        )
        for annotation in annotations:
            with self.subTest(annotation=annotation):
                result = sanitize_notice(f"安全密码 | 2468 {annotation}")
                self.assertEqual(result.secret_map.get("SECRET_REF_1"), "2468")
                self.assertIn(f"<SECRET_REF_1> {annotation}", result.sanitized_text)
        arbitrary = sanitize_notice("安全密码 | 2468（四位数字）")
        self.assertEqual(
            arbitrary.secret_map.get("SECRET_REF_1"), "2468（四位数字）"
        )

    def test_exact_target_notice_preserves_suffix_and_sends_refs_only(self) -> None:
        notice = """▎创建用户成功🎉DemoTarget

· 用户名称 | demo-user
· 用户密码 | 12345678
· 安全密码 | 2468（仅发送一次）
· 到期时间 | 2099-12-31 12:34:56
· 服务器 | DemoTarget4
· 当前线路：
线路：http://192.0.2.10:19000
备用线路：https://backup.example.invalid:443
"""
        intake = sanitize_notice(notice)
        self.assertEqual(intake.value_map.get("USERNAME_REF_1"), "demo-user")
        self.assertEqual(intake.secret_map.get("SECRET_REF_1"), "12345678")
        self.assertEqual(intake.secret_map.get("SECRET_REF_2"), "2468")
        self.assertEqual(
            [candidate["label"] for candidate in intake.route_map.public_candidates()],
            ["主线路", "备用线路"],
        )
        self.assertIn(
            "<SECRET_REF_2>（仅发送一次）", intake.sanitized_text
        )

        responses = FakeResponses(
            valid_plan(
                service_display_name="DemoTarget",
                expires="2099-12-31 12:34:56",
                server="DemoTarget4",
                routes=[
                    {"route_ref": "ROUTE_REF_1"},
                    {"route_ref": "ROUTE_REF_2"},
                ],
            )
        )
        plan = OpenAIPlanner(
            client=SimpleNamespace(responses=responses)
        ).plan(intake, public_services=())
        self.assertEqual(plan.service_display_name, "DemoTarget")
        payload = json.dumps(responses.calls[0], ensure_ascii=False)
        for raw in (
            "demo-user",
            "12345678",
            "2468（仅发送一次）",
            "http://192.0.2.10:19000",
            "https://backup.example.invalid:443",
        ):
            self.assertNotIn(raw, payload)
        for reference in (
            "USERNAME_REF_1",
            "SECRET_REF_1",
            "SECRET_REF_2",
            "ROUTE_REF_1",
            "ROUTE_REF_2",
        ):
            self.assertIn(reference, payload)


class PlannerBoundaryTests(unittest.TestCase):
    def test_route_refs_are_unique_and_selected_route_limit_is_sixteen(self) -> None:
        duplicate_intake = sanitize_notice(NOTICE)
        with self.assertRaises(PlannerValidationError):
            PlannerPlan.from_mapping(
                valid_plan(
                    routes=[
                        {"route_ref": "ROUTE_REF_1"},
                        {"route_ref": "ROUTE_REF_1"},
                    ]
                ),
                known_service_ids=frozenset(),
                secret_map=duplicate_intake.secret_map,
                url_map=duplicate_intake.url_map,
                value_map=duplicate_intake.value_map,
                route_map=duplicate_intake.route_map,
            )

        many_notice = "Demo Emby\n账号 demo-user\n密码 DUMMY_PASS\n" + "\n".join(
            f"线路{index}：https://r{index}.example.invalid"
            for index in range(1, 18)
        )
        intake = sanitize_notice(many_notice)
        base = valid_plan(
            service_display_name="Demo",
            secondary_password_ref=None,
            expires=None,
            server=None,
            routes=[{"route_ref": f"ROUTE_REF_{index}"} for index in range(1, 17)],
        )
        accepted = PlannerPlan.from_mapping(
            base,
            known_service_ids=frozenset(),
            secret_map=intake.secret_map,
            url_map=intake.url_map,
            value_map=intake.value_map,
            route_map=intake.route_map,
        )
        self.assertEqual(len(accepted.routes), 16)
        with self.assertRaises(PlannerValidationError):
            PlannerPlan.from_mapping(
                {
                    **base,
                    "routes": [
                        {"route_ref": f"ROUTE_REF_{index}"}
                        for index in range(1, 18)
                    ],
                },
                known_service_ids=frozenset(),
                secret_map=intake.secret_map,
                url_map=intake.url_map,
                value_map=intake.value_map,
                route_map=intake.route_map,
            )

    def test_responses_request_contains_sanitized_input_only(self) -> None:
        intake = sanitize_notice(NOTICE)
        responses = FakeResponses(valid_plan())
        planner = OpenAIPlanner(client=SimpleNamespace(responses=responses))
        plan = planner.plan(intake, public_services=())
        self.assertEqual(plan.service_display_name, "Example")
        self.assertEqual(len(responses.calls), 1)
        call = responses.calls[0]
        self.assertEqual(call["model"], DEFAULT_MODEL)
        self.assertIs(call["store"], False)
        self.assertNotIn("tools", call)
        self.assertNotIn("conversation", call)
        self.assertNotIn("background", call)
        serialized_call = json.dumps(call, ensure_ascii=False)
        for raw in (
            "alice@example.com",
            "Aa9_super_secret_20260821",
            "Bb8_secondary_secret_20260821",
            "https://media.example.com:443/emby",
        ):
            self.assertNotIn(raw, serialized_call)
        self.assertTrue(call["text"]["format"]["strict"])
        self.assertFalse(call["text"]["format"]["schema"]["additionalProperties"])

    def test_missing_key_stops_before_any_client_exists(self) -> None:
        intake = sanitize_notice("Example Emby\n到期时间：2027-08-21")
        planner = OpenAIPlanner()
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(PlannerError):
                planner.plan(intake, public_services=())

    def test_invented_scalar_is_rejected_by_local_grounding(self) -> None:
        intake = sanitize_notice(NOTICE)
        responses = FakeResponses(valid_plan(server="模型发明的服务器"))
        planner = OpenAIPlanner(client=SimpleNamespace(responses=responses))
        with self.assertRaises(PlannerError):
            planner.plan(intake, public_services=())

    def test_unknown_service_id_route_ref_and_invented_label_are_rejected(self) -> None:
        cases = [
            valid_plan(matched_service_id="00000000-0000-4000-8000-000000000001"),
            valid_plan(routes=[{"route_ref": "ROUTE_REF_999"}]),
            valid_plan(
                routes=[{"route_ref": "ROUTE_REF_1", "label": "模型发明线路"}]
            ),
            valid_plan(password_ref="SECRET_REF_999"),
            {**valid_plan(), "unexpected": "value"},
        ]
        for mapping in cases:
            intake = sanitize_notice(NOTICE)
            with self.subTest(mapping=mapping):
                with self.assertRaises(PlannerValidationError):
                    PlannerPlan.from_mapping(
                        mapping,
                        known_service_ids=frozenset(),
                        secret_map=intake.secret_map,
                        url_map=intake.url_map,
                        value_map=intake.value_map,
                        route_map=intake.route_map,
                    )

    def test_model_cannot_put_a_ref_in_plain_scalar_field(self) -> None:
        intake = sanitize_notice(NOTICE)
        with self.assertRaises(PlannerValidationError):
            PlannerPlan.from_mapping(
                valid_plan(server="<SECRET_REF_1>"),
                known_service_ids=frozenset(),
                secret_map=intake.secret_map,
                url_map=intake.url_map,
                value_map=intake.value_map,
                route_map=intake.route_map,
            )


if __name__ == "__main__":
    unittest.main()
