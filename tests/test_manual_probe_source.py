from __future__ import annotations

from pathlib import Path
import unittest


class ManualProbeSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = (
            Path(__file__).parents[1]
            / "tools"
            / "legacy"
            / "p1_manual_op_probe.py"
        ).read_text(encoding="utf-8")

    def test_json_stdin_mutation_path_is_absent(self) -> None:
        for forbidden in (
            "_minimal_patch",
            "dry_run_minimal_patch",
            "apply_minimal_patch",
            "stdin_text",
            "MINIMAL_JSON_PATCH_SUPPORTED",
            "ASSIGNMENT_ROUTE_UPDATE=NOT_RUN",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.source)

    def test_one_assignment_mutation_and_fixed_result_contract(self) -> None:
        self.assertEqual(self.source.count("client.assignment_update()"), 1)
        self.assertEqual(self.source.count("def assignment_update("), 1)
        self.assertIn("shell=False", self.source)
        for required in (
            "PRODUCTION_USES_RAW_DRY_RUN_OUTPUT=NO",
            "TRANSPORT_SELECTED=FIELD_ASSIGNMENT_NON_SECRET_ROUTE_ONLY",
            "ASSIGNMENT_ROUTE_UPDATE=PASS",
            "1PASSWORD_ACCESS_SCOPE=DUMMY_ITEM_ONLY",
            "NON_DUMMY_1PASSWORD_DATA_ACCESSED=NO",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.source)

    def test_auth_confirmation_uses_desktop_app_semantics(self) -> None:
        deprecated_token = "WINDOWS_" + "HELLO_CONFIRMED"
        deprecated_result = "WINDOWS_" + "HELLO=PASS"
        self.assertNotIn(deprecated_token, self.source)
        self.assertIn("CLI_APP_AUTH_CONFIRMED", self.source)
        self.assertIn("1Password Desktop App integration", self.source)
        self.assertIn("Windows Hello is not required", self.source)
        self.assertIn("CLI_APP_INTEGRATION=PASS", self.source)
        self.assertNotIn(deprecated_result, self.source)


if __name__ == "__main__":
    unittest.main()
