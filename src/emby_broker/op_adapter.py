"""Narrow adapter protocol and an in-memory P1 mock.

This module deliberately contains no subprocess integration and cannot call the
real 1Password CLI.
"""

from __future__ import annotations

from collections import Counter
from typing import Mapping, Protocol, runtime_checkable


class AdapterError(RuntimeError):
    """A safe adapter failure with no captured CLI output."""


class AdapterTimeout(AdapterError):
    """An adapter call timed out; callers must not retry automatically."""


@runtime_checkable
class OpAdapter(Protocol):
    def get_route(self, item_id: str, field_label: str) -> str: ...

    def preview_route_replace(
        self, item_id: str, field_label: str, new_url: str
    ) -> None: ...

    def replace_route(self, item_id: str, field_label: str, new_url: str) -> None: ...

    def readback_route(self, item_id: str, field_label: str) -> str: ...


class MockOpAdapter:
    """Known-item, known-field in-memory adapter used by every automated test."""

    def __init__(
        self,
        *,
        item_id: str,
        routes: Mapping[str, str],
        fail_before: Mapping[str, Exception] | None = None,
        timeout_after_write: bool = False,
        forced_readback: str | None = None,
    ) -> None:
        self._item_id = item_id
        self._routes = dict(routes)
        self._fail_before = dict(fail_before or {})
        self._timeout_after_write = timeout_after_write
        self._forced_readback = forced_readback
        self.calls: Counter[str] = Counter()
        self.write_count = 0

    def _check_target(self, item_id: str, field_label: str) -> None:
        if item_id != self._item_id:
            raise AdapterError("unknown item ID")
        if field_label not in self._routes:
            raise AdapterError("unknown field label")

    def _before(self, operation: str) -> None:
        self.calls[operation] += 1
        failure = self._fail_before.get(operation)
        if failure is not None:
            raise failure

    def get_route(self, item_id: str, field_label: str) -> str:
        self._before("get_route")
        self._check_target(item_id, field_label)
        return self._routes[field_label]
    def preview_route_replace(
        self, item_id: str, field_label: str, new_url: str
    ) -> None:
        self._before("preview_route_replace")
        self._check_target(item_id, field_label)
        if not isinstance(new_url, str):
            raise AdapterError("replacement must be a string")

    def replace_route(self, item_id: str, field_label: str, new_url: str) -> None:
        self._before("replace_route")
        self._check_target(item_id, field_label)
        self._routes[field_label] = new_url
        self.write_count += 1
        if self._timeout_after_write:
            raise AdapterTimeout("simulated ambiguous timeout after write")

    def readback_route(self, item_id: str, field_label: str) -> str:
        self._before("readback_route")
        self._check_target(item_id, field_label)
        if self._forced_readback is not None:
            return self._forced_readback
        return self._routes[field_label]
