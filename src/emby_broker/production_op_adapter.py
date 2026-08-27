"""Narrow production 1Password CLI adapter for the independently reviewed MVP."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import subprocess
from typing import Any, Callable, Mapping, Sequence

from .item_builder import SUBSCRIPTION_LABELS, SensitiveItemJSON
from .route_candidates import RouteLabelError, validate_route_label
from .url_policy import validate_production_route_url


PRODUCTION_VAULT = "Emby"
_ITEM_ID = re.compile(r"^[A-Za-z0-9]{20,64}$")


class ProductionOpError(RuntimeError):
    """A safe CLI error; raw stdout/stderr is never attached."""


class ProductionOpAmbiguous(ProductionOpError):
    """A mutation may have completed; automatic retry is forbidden."""


@dataclass(frozen=True, slots=True)
class CreatedItem:
    item_id: str
    title: str


@dataclass(frozen=True, slots=True)
class ScopedField:
    section: str
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class ArchiveResult:
    old_item_already_absent: bool


Runner = Callable[..., Any]


def _archive_error_proves_item_absent(stderr: object, item_id: str) -> bool:
    """Accept one exact ID-and-vault-scoped 1Password not-found signature."""

    if not isinstance(stderr, str) or len(stderr) > 2048:
        return False
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if len(lines) != 1:
        return False
    pattern = re.compile(
        r"^\[ERROR\]\s+\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2}\s+"
        + re.escape(f'"{item_id}" isn\'t an item in the "{PRODUCTION_VAULT}" vault.')
        + r"(?: Specify the item with its UUID, name, or domain\.)?$"
    )
    return pattern.fullmatch(lines[0]) is not None


def _route_label_is_exactly_valid(label: object) -> bool:
    if not isinstance(label, str):
        return False
    try:
        return validate_route_label(label) == label
    except RouteLabelError:
        return False


def _read_field_is_allowed(field: object) -> bool:
    if not isinstance(field, tuple) or len(field) != 2:
        return False
    section, label = field
    return (
        section == "Routes" and _route_label_is_exactly_valid(label)
    ) or (
        section == "Subscription" and label in SUBSCRIPTION_LABELS
    ) or field == ("Identity", "service_id")


class ProductionOpAdapter:
    def __init__(self, *, runner: Runner = subprocess.run, timeout: int = 45) -> None:
        self._runner = runner
        self._timeout = timeout

    def _invoke(
        self,
        argv: Sequence[str],
        *,
        stdin: str | None = None,
        mutation: bool,
    ) -> str:
        if not argv or argv[0] != "op" or "--vault" not in argv:
            raise ProductionOpError("internal CLI command boundary rejected")
        vault_index = argv.index("--vault")
        if vault_index + 1 >= len(argv) or argv[vault_index + 1] != PRODUCTION_VAULT:
            raise ProductionOpError("production vault boundary rejected")
        try:
            completed = self._runner(
                list(argv),
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                shell=False,
                timeout=self._timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            error = ProductionOpAmbiguous if mutation else ProductionOpError
            raise error("1Password CLI failed or timed out; raw output suppressed") from None
        if completed.returncode != 0:
            error = ProductionOpAmbiguous if mutation else ProductionOpError
            raise error("1Password CLI returned an error; raw output suppressed")
        output = completed.stdout
        if not isinstance(output, str):
            raise ProductionOpError("1Password CLI returned an invalid output type")
        return output

    def create_item(self, payload: SensitiveItemJSON) -> CreatedItem:
        try:
            try:
                output = self._invoke(
                    ["op", "item", "create", "-", "--vault", PRODUCTION_VAULT, "--format", "json"],
                    stdin=payload.text,
                    mutation=True,
                )
            except ProductionOpAmbiguous:
                raise ProductionOpAmbiguous(
                    "创建结果不确定，请先在 1Password App 检查是否已经存在该项目；禁止自动重试。"
                ) from None
        finally:
            payload.clear()
        try:
            document = json.loads(output)
        except json.JSONDecodeError:
            raise ProductionOpAmbiguous(
                "创建结果不确定，请先在 1Password App 检查是否已经存在该项目；禁止自动重试。"
            ) from None
        finally:
            output = ""
        try:
            if not isinstance(document, Mapping):
                raise ProductionOpAmbiguous(
                    "创建结果不确定，请先在 1Password App 检查是否已经存在该项目；禁止自动重试。"
                )
            item_id = document.get("id")
            title = document.get("title")
            if not isinstance(item_id, str) or not _ITEM_ID.fullmatch(item_id):
                raise ProductionOpAmbiguous(
                    "创建结果不确定，请先在 1Password App 检查是否已经存在该项目；禁止自动重试。"
                )
            if not isinstance(title, str) or not title or len(title) > 160:
                raise ProductionOpAmbiguous(
                    "创建结果不确定，请先在 1Password App 检查是否已经存在该项目；禁止自动重试。"
                )
            return CreatedItem(item_id=item_id, title=title)
        finally:
            if isinstance(document, (dict, list)):
                document.clear()

    def read_fields(self, item_id: str, fields: Sequence[tuple[str, str]]) -> tuple[ScopedField, ...]:
        if not _ITEM_ID.fullmatch(item_id):
            raise ProductionOpError("invalid item ID")
        if not fields:
            return ()
        requested = tuple(fields)
        if any(not _read_field_is_allowed(field) for field in requested):
            raise ProductionOpError("field-scoped read boundary rejected")
        if len(set(requested)) != len(requested):
            raise ProductionOpError("field-scoped read boundary rejected")
        selectors = ",".join(f"label={label}" for _, label in requested)
        output = self._invoke(
            [
                "op",
                "item",
                "get",
                item_id,
                "--vault",
                PRODUCTION_VAULT,
                "--fields",
                selectors,
                "--format",
                "json",
            ],
            mutation=False,
        )
        try:
            document = json.loads(output)
        except json.JSONDecodeError:
            raise ProductionOpError("field-scoped output was not valid JSON") from None
        finally:
            output = ""
        raw_fields: object
        if isinstance(document, list):
            raw_fields = document
        elif isinstance(document, Mapping) and isinstance(document.get("fields"), list):
            raw_fields = document["fields"]
        elif isinstance(document, Mapping) and "label" in document:
            raw_fields = [document]
        else:
            raise ProductionOpError("field-scoped output shape was invalid")
        result: list[ScopedField] = []
        for raw in raw_fields:
            if not isinstance(raw, Mapping):
                raise ProductionOpError("field-scoped output contained an invalid field")
            section_obj = raw.get("section")
            section = section_obj.get("label") if isinstance(section_obj, Mapping) else None
            label = raw.get("label")
            value = raw.get("value")
            if (
                not isinstance(section, str)
                or not isinstance(label, str)
                or not isinstance(value, str)
                or (section, label) not in requested
            ):
                raise ProductionOpError("field-scoped output exceeded the request")
            result.append(ScopedField(section=section, label=label, value=value))
        returned = [(field.section, field.label) for field in result]
        if len(returned) != len(set(returned)):
            raise ProductionOpError("field-scoped output was missing or ambiguous")
        missing = set(requested) - set(returned)
        if any(section != "Routes" for section, _ in missing):
            raise ProductionOpError("field-scoped output was missing or ambiguous")
        return tuple(result)

    def update_assignments(self, item_id: str, assignments: Mapping[tuple[str, str], str]) -> None:
        if not _ITEM_ID.fullmatch(item_id):
            raise ProductionOpError("invalid item ID")
        if not assignments:
            return
        argv = ["op", "item", "edit", item_id, "--vault", PRODUCTION_VAULT]
        for field, value in assignments.items():
            if (
                not isinstance(field, tuple)
                or len(field) != 2
                or not isinstance(value, str)
                or not value
            ):
                raise ProductionOpError("assignment boundary rejected")
            section, label = field
            if section == "Routes":
                if not _route_label_is_exactly_valid(label):
                    raise ProductionOpError("assignment boundary rejected")
                validate_production_route_url(value)
                field_type = "url"
            elif section == "Subscription" and label in SUBSCRIPTION_LABELS:
                if len(value) > 200 or any(ord(char) < 0x20 for char in value):
                    raise ProductionOpError("subscription value boundary rejected")
                field_type = "text"
            else:
                raise ProductionOpError("assignment boundary rejected")
            argv.append(f"{section}.{label}[{field_type}]={value}")
        self._invoke(argv, mutation=True)

    def archive_item(self, item_id: str) -> ArchiveResult:
        if not _ITEM_ID.fullmatch(item_id):
            raise ProductionOpError("invalid item ID")
        argv = [
            "op",
            "item",
            "delete",
            item_id,
            "--vault",
            PRODUCTION_VAULT,
            "--archive",
        ]
        try:
            completed = self._runner(
                argv,
                input=None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                shell=False,
                timeout=self._timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ProductionOpAmbiguous(
                "旧项目归档失败或超时；原始输出已抑制，禁止自动重试。"
            ) from None
        stdout = getattr(completed, "stdout", None)
        stderr = getattr(completed, "stderr", None)
        returncode = getattr(completed, "returncode", None)
        try:
            if (
                not isinstance(stdout, str)
                or not isinstance(stderr, str)
                or not isinstance(returncode, int)
            ):
                raise ProductionOpAmbiguous(
                    "旧项目归档返回无效输出；原始输出已抑制，禁止自动重试。"
                )
            if returncode == 0:
                return ArchiveResult(old_item_already_absent=False)
            if _archive_error_proves_item_absent(stderr, item_id):
                return ArchiveResult(old_item_already_absent=True)
            raise ProductionOpAmbiguous(
                "旧项目归档失败；原始输出已抑制，禁止自动重试。"
            )
        finally:
            stdout = ""
            stderr = ""
            returncode = None
