from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from emby_broker.startup_checks import (
    OP_TIMEOUT_SECONDS,
    check_startup_environment,
)


class RecordingRunner:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> object:
        self.calls.append((argv, kwargs))
        return SimpleNamespace(returncode=self.returncode, stdout="SUPPRESSED", stderr="SUPPRESSED")


def checks_by_key(report: object) -> dict[str, object]:
    return {check.key: check for check in report.checks}


class StartupCheckTests(unittest.TestCase):
    def test_op_missing_skips_runner_and_marks_integration_unavailable(self) -> None:
        runner = RecordingRunner()
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: None,
                runner=runner,
            )
        checks = checks_by_key(report)
        self.assertFalse(checks["op_cli"].ok)
        self.assertFalse(checks["op_integration"].ok)
        self.assertEqual(runner.calls, [])

    def test_op_present_checks_whoami_without_mutation_arguments(self) -> None:
        runner = RecordingRunner(returncode=0)
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: "C:\\safe\\op.exe",
                runner=runner,
            )
        checks = checks_by_key(report)
        self.assertTrue(checks["op_cli"].ok)
        self.assertTrue(checks["op_integration"].ok)
        argv, kwargs = runner.calls[0]
        self.assertEqual(argv, ["C:\\safe\\op.exe", "whoami", "--format", "json"])
        self.assertNotIn("item", argv)
        self.assertNotIn("--vault", argv)
        self.assertIs(kwargs["shell"], False)
        self.assertEqual(kwargs["timeout"], OP_TIMEOUT_SECONDS)
        self.assertIs(kwargs["check"], False)

    def test_op_nonzero_is_unavailable_without_output_disclosure(self) -> None:
        runner = RecordingRunner(returncode=1)
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: "op.exe",
                runner=runner,
            )
        rendered = "\n".join(report.lines())
        self.assertFalse(checks_by_key(report)["op_integration"].ok)
        self.assertNotIn("SUPPRESSED", rendered)

    def test_op_timeout_is_reported_as_unavailable(self) -> None:
        def timeout_runner(*args: object, **kwargs: object) -> object:
            raise subprocess.TimeoutExpired("op", OP_TIMEOUT_SECONDS)

        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: "op.exe",
                runner=timeout_runner,
            )
        self.assertFalse(checks_by_key(report)["op_integration"].ok)

    def test_op_decode_error_is_reported_as_unavailable(self) -> None:
        def invalid_output_runner(*args: object, **kwargs: object) -> object:
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "synthetic")

        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: "op.exe",
                runner=invalid_output_runner,
            )
        self.assertFalse(checks_by_key(report)["op_integration"].ok)

    def test_api_key_presence_never_exposes_value(self) -> None:
        secret = "synthetic-secret-value-that-must-not-appear"
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory, "OPENAI_API_KEY": secret},
                which=lambda _: None,
            )
        self.assertTrue(checks_by_key(report)["openai_api_key"].ok)
        self.assertNotIn(secret, repr(report))
        self.assertNotIn(secret, "\n".join(report.lines()))

    def test_blank_api_key_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory, "OPENAI_API_KEY": "  "},
                which=lambda _: None,
            )
        self.assertFalse(checks_by_key(report)["openai_api_key"].ok)

    def test_local_state_probe_uses_compatible_directory_and_cleans_probe(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = check_startup_environment(
                environ={"LOCALAPPDATA": directory},
                which=lambda _: None,
            )
            state = Path(directory) / "Emby1PasswordAI"
            self.assertTrue(state.is_dir())
            self.assertEqual(list(state.iterdir()), [])
        self.assertTrue(checks_by_key(report)["local_state"].ok)

    def test_localappdata_missing_fails_closed(self) -> None:
        report = check_startup_environment(environ={}, which=lambda _: None)
        self.assertFalse(checks_by_key(report)["local_state"].ok)
        self.assertFalse(report.local_state_ready)

    def test_unwritable_state_probe_fails_closed(self) -> None:
        def denied(_: Path) -> None:
            raise PermissionError("synthetic")

        report = check_startup_environment(
            environ={},
            which=lambda _: None,
            state_dir=Path("synthetic-state"),
            write_probe=denied,
        )
        self.assertFalse(checks_by_key(report)["local_state"].ok)


if __name__ == "__main__":
    unittest.main()
