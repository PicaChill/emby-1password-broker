"""Non-mutating startup readiness checks for the Windows application."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Mapping


OP_TIMEOUT_SECONDS = 8


@dataclass(frozen=True, slots=True)
class StartupCheck:
    key: str
    label: str
    ok: bool
    summary: str
    guidance: str

    def display_text(self) -> str:
        marker = "✓" if self.ok else "✗"
        text = f"{marker} {self.label}: {self.summary}"
        return text if self.ok or not self.guidance else f"{text} — {self.guidance}"


@dataclass(frozen=True, slots=True)
class StartupReport:
    checks: tuple[StartupCheck, ...]

    @property
    def ready(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def local_state_ready(self) -> bool:
        return next(check.ok for check in self.checks if check.key == "local_state")

    def lines(self) -> tuple[str, ...]:
        return tuple(check.display_text() for check in self.checks)


Runner = Callable[..., Any]
Which = Callable[[str], str | None]
WriteProbe = Callable[[Path], None]


def _probe_writable_directory(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=".startup-write-probe-",
        dir=directory,
        delete=False,
    )
    probe = Path(handle.name)
    try:
        handle.write(b"")
        handle.flush()
    finally:
        handle.close()
        probe.unlink(missing_ok=True)


def check_startup_environment(
    *,
    environ: Mapping[str, str] | None = None,
    which: Which = shutil.which,
    runner: Runner = subprocess.run,
    state_dir: Path | None = None,
    write_probe: WriteProbe | None = None,
) -> StartupReport:
    """Return safe readiness metadata without exposing command or secret output."""

    values = os.environ if environ is None else environ
    op_path = which("op")
    op_present = bool(op_path)
    op_check = StartupCheck(
        key="op_cli",
        label="1Password CLI",
        ok=op_present,
        summary="available" if op_present else "missing",
        guidance=(
            "Install 1Password CLI 2.x."
            if not op_present
            else ""
        ),
    )

    integration_ok = False
    if op_path:
        try:
            completed = runner(
                [op_path, "whoami", "--format", "json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                shell=False,
                timeout=OP_TIMEOUT_SECONDS,
                check=False,
            )
            integration_ok = getattr(completed, "returncode", None) == 0
        except (OSError, subprocess.SubprocessError, UnicodeError):
            integration_ok = False
    integration_check = StartupCheck(
        key="op_integration",
        label="1Password integration",
        ok=integration_ok,
        summary="available" if integration_ok else "unavailable",
        guidance=(
            "Unlock 1Password Desktop, enable CLI integration, and sign in."
            if not integration_ok
            else ""
        ),
    )

    api_key_present = bool(values.get("OPENAI_API_KEY", "").strip())
    api_key_check = StartupCheck(
        key="openai_api_key",
        label="OpenAI API key",
        ok=api_key_present,
        summary="available in process environment" if api_key_present else "missing",
        guidance=(
            "Provide OPENAI_API_KEY through a trusted process environment and restart."
            if not api_key_present
            else ""
        ),
    )

    resolved_state_dir = state_dir
    if resolved_state_dir is None:
        local_app_data = values.get("LOCALAPPDATA", "").strip()
        resolved_state_dir = (
            Path(local_app_data) / "Emby1PasswordAI" if local_app_data else None
        )
    local_state_ok = False
    if resolved_state_dir is not None:
        try:
            (write_probe or _probe_writable_directory)(resolved_state_dir)
            local_state_ok = True
        except OSError:
            local_state_ok = False
    local_state_check = StartupCheck(
        key="local_state",
        label="Local state",
        ok=local_state_ok,
        summary="writable" if local_state_ok else "unavailable or not writable",
        guidance=(
            "Allow user-space access to %LOCALAPPDATA%\\Emby1PasswordAI."
            if not local_state_ok
            else ""
        ),
    )

    return StartupReport(
        (op_check, integration_check, api_key_check, local_state_check)
    )
