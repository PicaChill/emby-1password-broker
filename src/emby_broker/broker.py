"""Deterministic P1 Broker using only a narrow adapter interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, MutableSet

from .models import Proposal, ProposalValidationError
from .op_adapter import AdapterError, OpAdapter
from .redaction import make_audit_record
from .registry import Registry, RegistryError
from .url_policy import UrlPolicyError, compare_url_warnings, validate_https_url


class BrokerError(RuntimeError):
    """Fail-closed Broker error that never includes proposal or adapter payloads."""


class ReplayRejected(BrokerError):
    pass


class ConfirmationRequired(BrokerError):
    pass


class ReadbackMismatch(BrokerError):
    pass


@dataclass(frozen=True, slots=True)
class BrokerResult:
    audit_record: dict[str, Any]
    warnings: tuple[str, ...]


class Broker:
    def __init__(
        self,
        *,
        registry: Registry,
        adapter: OpAdapter,
        used_request_ids: MutableSet[str] | None = None,
    ) -> None:
        self._registry = registry
        self._adapter = adapter
        self._used_request_ids = used_request_ids if used_request_ids is not None else set()

    def execute(
        self,
        proposal_data: Mapping[str, Any],
        *,
        url_refs: Mapping[str, str],
        confirmed: bool,
    ) -> BrokerResult:
        try:
            proposal = Proposal.from_mapping(proposal_data)
            target = self._registry.resolve(proposal.service_id, proposal.route_role)
        except (ProposalValidationError, RegistryError) as exc:
            raise BrokerError("proposal or registry validation failed") from exc

        if confirmed is not True:
            raise ConfirmationRequired("explicit confirmation is required")
        if proposal.request_id in self._used_request_ids:
            raise ReplayRejected("request_id has already been consumed")

        try:
            new_url = url_refs[proposal.url_ref]
        except (KeyError, TypeError) as exc:
            raise BrokerError("unknown URL_REF") from exc
        try:
            validate_https_url(new_url, require_invalid=True)
        except UrlPolicyError as exc:
            raise BrokerError("replacement URL failed P1 policy") from exc

        # Reserve before touching the adapter. A failed/ambiguous adapter call cannot
        # be replayed under the same request ID, and this method never retries.
        self._used_request_ids.add(proposal.request_id)

        try:
            old_url = self._adapter.get_route(target.item_id, target.field_label)
            validate_https_url(old_url, require_invalid=True)
            warnings = compare_url_warnings(old_url, new_url)
            self._adapter.preview_route_replace(
                target.item_id, target.field_label, new_url
            )
            self._adapter.replace_route(target.item_id, target.field_label, new_url)
            readback = self._adapter.readback_route(target.item_id, target.field_label)
        except (AdapterError, UrlPolicyError) as exc:
            raise BrokerError("adapter operation failed; automatic retry is forbidden") from exc

        if readback != new_url:
            raise ReadbackMismatch("route readback did not match")

        return BrokerResult(
            audit_record=make_audit_record(
                request_id=proposal.request_id,
                service_id=proposal.service_id,
                route_role=proposal.route_role,
                action=proposal.action,
                confirmed=True,
                readback_match=True,
                result="PASS",
            ),
            warnings=warnings,
        )
