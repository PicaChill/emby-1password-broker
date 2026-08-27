from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_MODULES = (
    "audit.py",
    "app.py",
    "intake.py",
    "item_builder.py",
    "planner.py",
    "planner_schema.py",
    "production_op_adapter.py",
    "production_registry.py",
    "route_candidates.py",
    "secret_refs.py",
    "workflow.py",
)


class ProductionSourceSafetyTests(unittest.TestCase):
    def test_production_modules_have_no_logging_or_print_calls(self) -> None:
        for name in PRODUCTION_MODULES:
            source = (ROOT / "src" / "emby_broker" / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                self.assertNotIn("import logging", source)
                self.assertNotIn("print(", source)

    def test_no_network_or_vault_enumeration_commands(self) -> None:
        source = "\n".join(
            (ROOT / "src" / "emby_broker" / name).read_text(encoding="utf-8")
            for name in PRODUCTION_MODULES
        )
        for forbidden in (
            "requests.get(",
            "requests.post(",
            '"vault", "list"',
            '"item", "list"',
            '"item", "share"',
            "shell=True",
        ):
            self.assertNotIn(forbidden, source)

    def test_only_delete_primitive_is_archive_scoped(self) -> None:
        source = (ROOT / "src" / "emby_broker" / "production_op_adapter.py").read_text(
            encoding="utf-8"
        )
        self.assertEqual(source.count('"delete"'), 1)
        self.assertEqual(source.count('"--archive"'), 1)
        self.assertNotIn('"--force"', source)


if __name__ == "__main__":
    unittest.main()
