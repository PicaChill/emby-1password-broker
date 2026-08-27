from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
import unittest

from emby_broker.item_builder import SensitiveItemJSON
from emby_broker.production_op_adapter import (
    PRODUCTION_VAULT,
    ArchiveResult,
    ProductionOpAdapter,
    ProductionOpAmbiguous,
    ProductionOpError,
)


ITEM_ID = "A" * 26


class FakeRunner:
    def __init__(
        self,
        outputs: list[str],
        returncodes: list[int] | None = None,
        stderrs: list[str] | None = None,
    ) -> None:
        self.outputs = list(outputs)
        self.returncodes = list(returncodes or [0] * len(outputs))
        self.stderrs = list(stderrs or ["SUPPRESSED"] * len(outputs))
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> object:
        self.calls.append((argv, kwargs))
        return SimpleNamespace(
            returncode=self.returncodes.pop(0),
            stdout=self.outputs.pop(0),
            stderr=self.stderrs.pop(0),
        )


class ProductionAdapterTests(unittest.TestCase):
    def test_create_uses_stdin_and_never_secret_argv(self) -> None:
        secret = "example-not-a-real-password"
        runner = FakeRunner(
            [json.dumps({"id": ITEM_ID, "title": "Example Emby", "password": secret})]
        )
        adapter = ProductionOpAdapter(runner=runner)
        payload = SensitiveItemJSON(json.dumps({"title": "Example Emby", "password": secret}))
        created = adapter.create_item(payload)
        self.assertEqual(created.item_id, ITEM_ID)
        argv, kwargs = runner.calls[0]
        self.assertNotIn(secret, json.dumps(argv))
        self.assertIn(secret, str(kwargs["input"]))
        self.assertEqual(kwargs["shell"], False)
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "strict")
        self.assertEqual(argv[argv.index("--vault") + 1], PRODUCTION_VAULT)
        self.assertEqual(payload.text, "")
        self.assertNotIn(secret, repr(created))

    def test_all_cli_calls_use_strict_utf8_text_io(self) -> None:
        runner = FakeRunner(
            [
                json.dumps(
                    [
                        {
                            "label": "主线路",
                            "value": "https://example.com",
                            "section": {"label": "Routes"},
                        }
                    ]
                )
            ]
        )
        adapter = ProductionOpAdapter(runner=runner)
        adapter.read_fields(ITEM_ID, (("Routes", "主线路"),))
        _, kwargs = runner.calls[0]
        self.assertIs(kwargs["text"], True)
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "strict")

    def test_update_is_allowlisted_assignment_and_readback_is_field_scoped(self) -> None:
        route = "https://media.example.com:443/emby"
        output = json.dumps(
            [
                {
                    "label": "Alternate",
                    "value": route,
                    "section": {"label": "Routes"},
                }
            ]
        )
        runner = FakeRunner(["{}", output])
        adapter = ProductionOpAdapter(runner=runner)
        adapter.update_assignments(ITEM_ID, {("Routes", "Alternate"): route})
        fields = adapter.read_fields(ITEM_ID, (("Routes", "Alternate"),))
        self.assertEqual(fields[0].value, route)
        update_argv, update_kwargs = runner.calls[0]
        self.assertIn(f"Routes.Alternate[url]={route}", update_argv)
        self.assertIsNone(update_kwargs["input"])
        read_argv, _ = runner.calls[1]
        self.assertIn("--fields", read_argv)
        self.assertNotIn("--reveal", read_argv)

    def test_dynamic_route_label_is_allowed_only_in_routes_section(self) -> None:
        label = "4837 优化线路"
        route = "https://r4837.example.invalid"
        output = json.dumps(
            [
                {
                    "label": label,
                    "value": route,
                    "section": {"label": "Routes"},
                }
            ]
        )
        runner = FakeRunner(["{}", output])
        adapter = ProductionOpAdapter(runner=runner)
        adapter.update_assignments(ITEM_ID, {("Routes", label): route})
        fields = adapter.read_fields(ITEM_ID, (("Routes", label),))
        self.assertEqual(fields[0].label, label)
        self.assertIn(f"Routes.{label}[url]={route}", runner.calls[0][0])

        for field in (
            ("Account", label),
            ("Routes", "service_id"),
            ("Routes", "bad.label"),
            ("Routes", "bad[label]"),
            ("Routes", "bad\\label"),
            ("Routes", "bad＼label"),
            ("Routes", "到期时间"),
            ("Routes", "服务器"),
            ("Routes", "notesPlain"),
        ):
            with self.subTest(field=field):
                blocked_runner = FakeRunner([])
                blocked = ProductionOpAdapter(runner=blocked_runner)
                with self.assertRaises(ProductionOpError):
                    blocked.update_assignments(ITEM_ID, {field: route})
                self.assertEqual(blocked_runner.calls, [])

    def test_missing_dynamic_route_is_optional_before_create_assignment(self) -> None:
        runner = FakeRunner(["[]"])
        adapter = ProductionOpAdapter(runner=runner)
        self.assertEqual(
            adapter.read_fields(ITEM_ID, (("Routes", "新线路"),)),
            (),
        )

    def test_mutation_error_is_ambiguous_and_not_retried(self) -> None:
        runner = FakeRunner(["raw secret output"], [1])
        adapter = ProductionOpAdapter(runner=runner)
        with self.assertRaises(ProductionOpAmbiguous) as caught:
            adapter.update_assignments(
                ITEM_ID, {("Routes", "Alternate"): "https://example.com"}
            )
        self.assertEqual(len(runner.calls), 1)
        self.assertNotIn("raw secret output", str(caught.exception))

    def test_create_ambiguous_error_clears_payload_and_is_not_retried(self) -> None:
        runner = FakeRunner(["possibly sensitive"], [1])
        adapter = ProductionOpAdapter(runner=runner)
        payload = SensitiveItemJSON('{"password":"DUMMY"}')
        with self.assertRaises(ProductionOpAmbiguous) as caught:
            adapter.create_item(payload)
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(payload.text, "")
        self.assertIn("1Password App", str(caught.exception))
        self.assertNotIn("possibly sensitive", str(caught.exception))

    def test_archive_uses_exact_recoverable_command_and_no_retry(self) -> None:
        runner = FakeRunner(["{}"])
        adapter = ProductionOpAdapter(runner=runner)
        result = adapter.archive_item(ITEM_ID)
        self.assertEqual(result, ArchiveResult(old_item_already_absent=False))
        argv, kwargs = runner.calls[0]
        self.assertEqual(
            argv,
            ["op", "item", "delete", ITEM_ID, "--vault", PRODUCTION_VAULT, "--archive"],
        )
        self.assertIs(kwargs["shell"], False)
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "strict")

        failed_runner = FakeRunner(["suppressed"], [1], ["unknown archive failure"])
        failed = ProductionOpAdapter(runner=failed_runner)
        with self.assertRaises(ProductionOpAmbiguous):
            failed.archive_item(ITEM_ID)
        self.assertEqual(len(failed_runner.calls), 1)

    def test_archive_exact_item_and_vault_not_found_is_success(self) -> None:
        not_found = (
            f'[ERROR] 2026/08/22 18:45:00 "{ITEM_ID}" isn\'t an item in the '
            f'"{PRODUCTION_VAULT}" vault. Specify the item with its UUID, name, or domain.'
        )
        runner = FakeRunner([""], [1], [not_found])
        result = ProductionOpAdapter(runner=runner).archive_item(ITEM_ID)
        self.assertTrue(result.old_item_already_absent)
        self.assertEqual(len(runner.calls), 1)

    def test_archive_auth_failure_is_not_treated_as_absent(self) -> None:
        raw = "[ERROR] 2026/08/22 18:45:00 account is not signed in"
        runner = FakeRunner([""], [1], [raw])
        with self.assertRaises(ProductionOpAmbiguous) as caught:
            ProductionOpAdapter(runner=runner).archive_item(ITEM_ID)
        self.assertEqual(len(runner.calls), 1)
        self.assertNotIn(raw, str(caught.exception))

    def test_archive_permission_and_vault_failures_are_not_absent(self) -> None:
        failures = (
            "permission denied while accessing the item",
            f'vault "{PRODUCTION_VAULT}" is not accessible',
            f'[ERROR] 2026/08/22 18:45:00 "{ITEM_ID}" isn\'t an item in any vault.',
        )
        for raw in failures:
            with self.subTest(raw=raw):
                runner = FakeRunner([""], [1], [raw])
                with self.assertRaises(ProductionOpAmbiguous):
                    ProductionOpAdapter(runner=runner).archive_item(ITEM_ID)
                self.assertEqual(len(runner.calls), 1)
    def test_archive_timeout_is_partial_and_not_retried(self) -> None:
        calls: list[list[str]] = []

        def timeout_runner(argv: list[str], **kwargs: object) -> object:
            calls.append(argv)
            raise subprocess.TimeoutExpired(argv, 45)

        with self.assertRaises(ProductionOpAmbiguous):
            ProductionOpAdapter(runner=timeout_runner).archive_item(ITEM_ID)
        self.assertEqual(len(calls), 1)

    def test_archive_unknown_or_mixed_stderr_fails_closed(self) -> None:
        exact = (
            f'[ERROR] 2026/08/22 18:45:00 "{ITEM_ID}" isn\'t an item in the '
            f'"{PRODUCTION_VAULT}" vault.'
        )
        failures = (
            "unexpected IPC response",
            exact + "\npermission denied",
            exact.replace(ITEM_ID, "C" * 26),
            exact.replace(f'"{PRODUCTION_VAULT}"', '"Other"'),
        )
        for raw in failures:
            with self.subTest(raw=raw):
                runner = FakeRunner([""], [1], [raw])
                with self.assertRaises(ProductionOpAmbiguous):
                    ProductionOpAdapter(runner=runner).archive_item(ITEM_ID)
                self.assertEqual(len(runner.calls), 1)
        stdout_only = FakeRunner([exact], [1], ["unknown stderr"])
        with self.assertRaises(ProductionOpAmbiguous):
            ProductionOpAdapter(runner=stdout_only).archive_item(ITEM_ID)
        self.assertEqual(len(stdout_only.calls), 1)


if __name__ == "__main__":
    unittest.main()
