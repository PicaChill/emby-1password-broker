"""Local-only dynamic route labels and route-to-URL reference mapping."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from .secret_refs import UnknownReferenceError


MAX_SELECTED_ROUTES = 16
_FORBIDDEN_LABEL_CHARS = frozenset(".[]=,\\\r\n")
_RESERVED_LABELS = frozenset(
    {
        "username",
        "password",
        "service_id",
        "用户名",
        "用户名称",
        "账号",
        "账户",
        "用户密码",
        "密码",
        "安全密码",
        "到期时间",
        "服务器",
        "notesplain",
    }
)


class RouteLabelError(ValueError):
    """A dynamic route label is unsafe for a 1Password field selector."""


def validate_route_label(value: str) -> str:
    """Return a normalized safe label, or reject it without echoing its value."""

    if not isinstance(value, str):
        raise RouteLabelError("route label must be text")
    if any(ord(char) < 0x20 for char in value):
        raise RouteLabelError("route label is not allowed")
    normalized = unicodedata.normalize("NFKC", value).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    if (
        not normalized
        or len(normalized) > 40
        or any(char in _FORBIDDEN_LABEL_CHARS for char in normalized)
        or normalized.casefold() in _RESERVED_LABELS
    ):
        raise RouteLabelError("route label is not allowed")
    return normalized


@dataclass(frozen=True, slots=True)
class RouteCandidate:
    route_ref: str
    url_ref: str
    label: str


class RouteCandidateMap:
    """Ephemeral route references; only safe refs and labels are model-visible."""

    def __init__(self) -> None:
        self._values: dict[str, RouteCandidate] = {}
        self._labels: set[str] = set()
        self._destroyed = False

    def add(self, *, url_ref: str, label: str) -> str:
        if self._destroyed:
            raise RuntimeError("route candidate map has been destroyed")
        if not re.fullmatch(r"URL_REF_[1-9][0-9]*", url_ref):
            raise ValueError("route candidate url_ref is invalid")
        normalized = validate_route_label(label)
        if normalized.casefold() in self._labels:
            raise RouteLabelError("route labels must be unique")
        route_ref = f"ROUTE_REF_{len(self._values) + 1}"
        self._values[route_ref] = RouteCandidate(route_ref, url_ref, normalized)
        self._labels.add(normalized.casefold())
        return route_ref

    def contains(self, route_ref: str) -> bool:
        return not self._destroyed and route_ref in self._values

    def get(self, route_ref: str) -> RouteCandidate:
        if self._destroyed or route_ref not in self._values:
            raise UnknownReferenceError("unknown local route reference")
        return self._values[route_ref]

    def references(self) -> tuple[str, ...]:
        return tuple(self._values) if not self._destroyed else ()

    def public_candidates(self) -> tuple[dict[str, str], ...]:
        if self._destroyed:
            return ()
        return tuple(
            {"route_ref": candidate.route_ref, "label": candidate.label}
            for candidate in self._values.values()
        )

    def clear(self) -> None:
        self._values.clear()
        self._labels.clear()
        self._destroyed = True

    @property
    def destroyed(self) -> bool:
        return self._destroyed

    def __len__(self) -> int:
        return 0 if self._destroyed else len(self._values)

    def __repr__(self) -> str:
        return f"RouteCandidateMap(count={len(self)}, destroyed={self._destroyed})"

    def __getstate__(self) -> object:
        raise TypeError("route candidate maps must never be serialized")
