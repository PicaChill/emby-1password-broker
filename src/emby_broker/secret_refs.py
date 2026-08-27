"""Ephemeral in-memory reference stores used before any model request."""

from __future__ import annotations

from collections.abc import Iterator


class UnknownReferenceError(KeyError):
    """A planner referenced a value that was not generated locally."""


class EphemeralReferenceMap:
    """A deliberately non-serializable reference-to-value map."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._values: dict[str, str] = {}
        self._destroyed = False

    def add(self, value: str) -> str:
        if self._destroyed:
            raise RuntimeError("reference map has been destroyed")
        if not isinstance(value, str) or not value:
            raise ValueError("reference value must be a non-empty string")
        reference = f"{self._prefix}_{len(self._values) + 1}"
        self._values[reference] = value
        return reference

    def contains(self, reference: str) -> bool:
        return not self._destroyed and reference in self._values

    def get(self, reference: str | None) -> str | None:
        if reference is None:
            return None
        if self._destroyed or reference not in self._values:
            raise UnknownReferenceError("unknown local reference")
        return self._values[reference]

    def references(self) -> tuple[str, ...]:
        return tuple(self._values) if not self._destroyed else ()

    def values_for_local_validation(self) -> Iterator[str]:
        if not self._destroyed:
            yield from self._values.values()

    def clear(self) -> None:
        for key in tuple(self._values):
            self._values[key] = ""
        self._values.clear()
        self._destroyed = True

    @property
    def destroyed(self) -> bool:
        return self._destroyed

    def __len__(self) -> int:
        return 0 if self._destroyed else len(self._values)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(count={len(self)}, destroyed={self._destroyed})"

    def __getstate__(self) -> object:
        raise TypeError("ephemeral reference maps must never be serialized")


class SecretMap(EphemeralReferenceMap):
    def __init__(self) -> None:
        super().__init__("SECRET_REF")


class UrlMap(EphemeralReferenceMap):
    def __init__(self) -> None:
        super().__init__("URL_REF")


class ValueMap(EphemeralReferenceMap):
    def __init__(self) -> None:
        super().__init__("USERNAME_REF")
