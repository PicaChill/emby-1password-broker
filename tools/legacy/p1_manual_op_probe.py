"""MANUAL P1B PROBE — NEVER run during Codex code generation.

This user-invoked tool is hardcoded to the Emby-Test / Demo Emby dummy fixture.
It never enumerates vaults or items and never prints raw 1Password output.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Mapping, Sequence


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from emby_broker.broker import Broker, ReplayRejected  # noqa: E402
from emby_broker.op_adapter import MockOpAdapter  # noqa: E402
from emby_broker.p1_dummy import (  # noqa: E402
    P1_NEW_ALTERNATE,
    P1_PASSWORD,
    P1_USERNAME,
    P1_VAULT,
    DummyItemError,
    validate_dummy_item,
)
from emby_broker.registry import Registry  # noqa: E402
from emby_broker.url_policy import UrlPolicyError, validate_https_url  # noqa: E402


EXPECTED_TITLE = "Demo Emby"
ITEM_ID_PATTERN = re.compile(r"^[A-Za-z0-9]{20,64}$")
VOLATILE_JSON_KEYS = frozenset(
    {"updated_at", "created_at", "last_edited_by", "version", "revision"}
)


class ProbeError(RuntimeError):
    pass


class PostMutationMismatch(ProbeError):
    pass


class _ManualP1Client:
    """Private, fixed-command client for this one dummy probe only."""

    def __init__(self, item_id: str) -> None:
        self._item_id = item_id

    def _invoke(self, command_tail: Sequence[str]) -> str:
        argv = ["op", *command_tail]
        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                shell=False,
                timeout=45,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProbeError("CLI invocation failed or timed out") from exc
        if completed.returncode != 0:
            # stdout/stderr may contain item material, so neither is propagated.
            raise ProbeError("CLI returned a non-zero status; output suppressed")
        return completed.stdout

    def version(self) -> str:
        value = self._invoke(["--version"]).strip()
        if not value or len(value) > 80 or not re.fullmatch(r"[0-9A-Za-z.+-]+", value):
            raise ProbeError("unexpected CLI version output")
        return value

    def field_scoped_get(self, labels: Sequence[str]) -> Any:
        selector = ",".join(f"label={label}" for label in labels)
        output = self._invoke(
            [
                "item",
                "get",
                self._item_id,
                "--vault",
                P1_VAULT,
                "--fields",
                selector,
                "--format",
                "json",
            ]
        )
        return _parse_json(output)

    def full_dummy_get(self) -> Mapping[str, Any]:
        output = self._invoke(
            [
                "item",
                "get",
                self._item_id,
                "--vault",
                P1_VAULT,
                "--reveal",
                "--format",
                "json",
            ]
        )
        parsed = _parse_json(output)
        if not isinstance(parsed, Mapping):
            raise ProbeError("full dummy read was not a JSON object")
        return parsed

    def dry_run_assignment(self) -> str:
        return self._invoke(
            [
                "item",
                "edit",
                self._item_id,
                "--vault",
                P1_VAULT,
                f"Routes.Alternate[url]={P1_NEW_ALTERNATE}",
                "--dry-run",
                "--format",
                "json",
            ]
        )

    def assignment_update(self) -> None:
        self._invoke(
            [
                "item",
                "edit",
                self._item_id,
                "--vault",
                P1_VAULT,
                f"Routes.Alternate[url]={P1_NEW_ALTERNATE}",
            ]
        )


def _parse_json(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise ProbeError("CLI output was not valid JSON; raw output suppressed") from exc


def _field_list(document: Any) -> list[Mapping[str, Any]]:
    if isinstance(document, list) and all(isinstance(item, Mapping) for item in document):
        return list(document)
    if isinstance(document, Mapping):
        fields = document.get("fields")
        if isinstance(fields, list) and all(isinstance(item, Mapping) for item in fields):
            return list(fields)
        if "label" in document and "value" in document:
            return [document]
    raise ProbeError("field-scoped output shape was not recognized")


def _section_label(field: Mapping[str, Any]) -> str | None:
    section = field.get("section")
    return section.get("label") if isinstance(section, Mapping) else None


def _validate_field_scoped_read(document: Any, expected: set[str]) -> None:
    fields = _field_list(document)
    labels = [field.get("label") for field in fields]
    if len(fields) != len(expected) or set(labels) != expected:
        raise ProbeError("field-scoped read returned fields outside the request")
    for field in fields:
        value = field.get("value")
        if not isinstance(value, str):
            raise ProbeError("field-scoped route value was not a string")
        try:
            validate_https_url(value, require_invalid=True)
        except UrlPolicyError as exc:
            raise ProbeError("field-scoped route was not a reserved .invalid URL") from exc


def _normalized_without_alternate(value: Any) -> Any:
    if isinstance(value, Mapping):
        result = {}
        is_alternate = value.get("label") == "Alternate" and _section_label(value) == "Routes"
        for key, child in value.items():
            if key in VOLATILE_JSON_KEYS:
                continue
            if is_alternate and key == "value":
                result[key] = "__ALTERNATE_VALUE__"
            else:
                result[key] = _normalized_without_alternate(child)
        return result
    if isinstance(value, list):
        return [_normalized_without_alternate(child) for child in value]
    return value


def _same_except_alternate(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    return _normalized_without_alternate(before) == _normalized_without_alternate(after)


def _alternate_value(item: Mapping[str, Any]) -> str:
    fields = item.get("fields")
    if not isinstance(fields, list):
        raise ProbeError("dummy item fields missing")
    matches = [
        field.get("value")
        for field in fields
        if isinstance(field, Mapping)
        and field.get("label") == "Alternate"
        and _section_label(field) == "Routes"
    ]
    if len(matches) != 1 or not isinstance(matches[0], str):
        raise ProbeError("Alternate field was missing or ambiguous")
    return matches[0]


def _offline_replay_test() -> tuple[bool, bool]:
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
        "request_id": "00000000-0000-4000-8000-000000000003",
        "service_id": "demo",
        "route_role": "alternate",
        "action": "replace",
        "url_ref": "URL_1",
    }
    refs = {"URL_1": P1_NEW_ALTERNATE}
    broker.execute(proposal, url_refs=refs, confirmed=True)
    writes_before = adapter.write_count
    try:
        broker.execute(proposal, url_refs=refs, confirmed=True)
    except ReplayRejected:
        return True, adapter.write_count == writes_before
    return False, False


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Manual, dummy-only P1B 1Password CLI behavior probe"
    )
    parser.add_argument(
        "--item-id",
        required=True,
        help="Reviewed item ID for the manually-created Emby-Test / Demo Emby dummy item",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    item_id = args.item_id
    mutation_attempted = False
    print("DUMMY_DATA_ONLY")
    print("REAL_EMBY_CONNECTIONS=0")
    if not ITEM_ID_PATTERN.fullmatch(item_id) or item_id == "DUMMY_ITEM_ID_TO_BE_FILLED_BY_USER":
        print("RESULT=FAIL_SAFE")
        print("MUTATION=NONE")
        return 2

    client = _ManualP1Client(item_id)
    try:
        version = client.version()
        print(f"OP_VERSION={version}")
        confirmation = input(
            "Confirm source review, exact Emby-Test dummy item, and dummy-only scope. "
            "Type RUN_DUMMY_P1B: "
        )
        if confirmation != "RUN_DUMMY_P1B":
            raise ProbeError("interactive confirmation was not exact")

        scoped = client.field_scoped_get(("Alternate", "Official"))
        _validate_field_scoped_read(scoped, {"Alternate", "Official"})
        print("FIELD_SCOPED_READ=PASS")
        app_auth_confirmation = input(
            "Confirm the current CLI request was authenticated through the configured "
            "1Password Desktop App integration. Windows Hello is not required. "
            "Type CLI_APP_AUTH_CONFIRMED: "
        )
        if app_auth_confirmation != "CLI_APP_AUTH_CONFIRMED":
            raise ProbeError("Desktop App / CLI authentication confirmation was not exact")
        print("CLI_APP_INTEGRATION=PASS")

        baseline = client.full_dummy_get()
        snapshot = validate_dummy_item(
            baseline, vault=P1_VAULT, supplied_item_id=item_id
        )
        if snapshot.title != EXPECTED_TITLE:
            raise ProbeError("dummy title mismatch")

        dry_output = client.dry_run_assignment()
        dry_exposes_password = P1_PASSWORD in dry_output
        dry_exposes_username = P1_USERNAME in dry_output
        dry_exposes_unrelated = any(
            marker in dry_output
            for marker in ("Official", "service_id", "username", "password")
        )
        print(
            "DRY_RUN_EXPOSES_PASSWORD=" + ("YES" if dry_exposes_password else "NO")
        )
        print(
            "DRY_RUN_EXPOSES_USERNAME=" + ("YES" if dry_exposes_username else "NO")
        )
        print(
            "DRY_RUN_EXPOSES_UNRELATED_FIELDS="
            + ("YES" if dry_exposes_unrelated else "NO")
        )
        print("PRODUCTION_USES_RAW_DRY_RUN_OUTPUT=NO")
        print("TRANSPORT_SELECTED=FIELD_ASSIGNMENT_NON_SECRET_ROUTE_ONLY")

        apply_confirmation = input(
            "One dummy Alternate field update is next. Type APPLY_DUMMY_ROUTE_CHANGE: "
        )
        if apply_confirmation != "APPLY_DUMMY_ROUTE_CHANGE":
            raise ProbeError("mutation confirmation was not exact")

        mutation_attempted = True
        client.assignment_update()
        after = client.full_dummy_get()
        if not _same_except_alternate(baseline, after) or _alternate_value(after) != P1_NEW_ALTERNATE:
            raise PostMutationMismatch("assignment post-readback mismatch")
        validate_dummy_item(
            after,
            vault=P1_VAULT,
            supplied_item_id=item_id,
            expected_alternate=P1_NEW_ALTERNATE,
        )
        print("ASSIGNMENT_ROUTE_UPDATE=PASS")

        alternate_readback = client.field_scoped_get(("Alternate",))
        _validate_field_scoped_read(alternate_readback, {"Alternate"})
        alternate_fields = _field_list(alternate_readback)
        readback_match = alternate_fields[0].get("value") == P1_NEW_ALTERNATE
        print("READBACK_MATCH=" + ("YES" if readback_match else "NO"))
        if not readback_match:
            raise PostMutationMismatch("field-scoped readback mismatch")

        replay_rejected, second_mutation_blocked = _offline_replay_test()
        print("REPLAY_REJECTED=" + ("YES" if replay_rejected else "NO"))
        print("SECOND_MUTATION=" + ("NO" if second_mutation_blocked else "UNKNOWN"))
        if not replay_rejected or not second_mutation_blocked:
            raise ProbeError("offline Broker replay gate failed")

        print("RESULT=P1B_DUMMY_PROBE_PASS")
        print("DUMMY_ROUTE_MUTATIONS=1")
        print("1PASSWORD_ACCESS_SCOPE=DUMMY_ITEM_ONLY")
        print("NON_DUMMY_1PASSWORD_DATA_ACCESSED=NO")
        print("REAL_EMBY_CONNECTIONS=0")
        return 0
    except PostMutationMismatch:
        print("RESULT=FAIL_SAFE")
        print("MUTATION_ATTEMPTED=YES")
        print("AUTOMATIC_RETRY=NO")
        return 3
    except (ProbeError, DummyItemError, UrlPolicyError):
        print("RESULT=FAIL_SAFE")
        print("MUTATION=" + ("ATTEMPTED" if mutation_attempted else "NONE"))
        print("AUTOMATIC_RETRY=NO")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
