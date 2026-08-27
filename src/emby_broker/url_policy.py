"""Fail-closed local URL validation. No DNS or network checks are performed."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from urllib.parse import parse_qsl, unquote, urlsplit


class UrlPolicyError(ValueError):
    """A URL failed local policy validation."""


_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "accesstoken",
        "apikey",
        "key",
        "password",
        "passwd",
        "pwd",
        "secret",
        "session",
        "sessionid",
        "auth",
        "authorization",
    }
)


@dataclass(frozen=True, slots=True)
class ValidatedUrl:
    value: str
    scheme: str
    hostname: str
    port: int | None
    explicit_port: bool
    is_ip: bool


def registrable_domain_hint(hostname: str) -> str | None:
    """Return a conservative display hint, not a Public Suffix List result."""

    try:
        ipaddress.ip_address(hostname)
        return None
    except ValueError:
        labels = hostname.split(".")
        return ".".join(labels[-2:]) if len(labels) >= 2 else hostname


def _contains_control(value: str) -> bool:
    return any(ord(char) < 0x20 or ord(char) == 0x7F for char in value)


def _query_key_is_sensitive(name: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized in _SENSITIVE_QUERY_KEYS


def _validate_hostname(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        pass

    if len(hostname) > 253 or hostname.endswith("."):
        raise UrlPolicyError("malformed hostname")
    try:
        ascii_hostname = hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UrlPolicyError("malformed hostname") from exc
    labels = ascii_hostname.split(".")
    if len(labels) < 2 or any(not _HOST_LABEL.fullmatch(label) for label in labels):
        raise UrlPolicyError("malformed hostname")
    return False


def _has_explicit_port(netloc: str) -> bool:
    host_port = netloc.rsplit("@", 1)[-1]
    if host_port.startswith("["):
        closing = host_port.find("]")
        return closing >= 0 and host_port[closing + 1 :].startswith(":")
    return ":" in host_port


def _validate_url(
    value: str, *, allowed_schemes: frozenset[str], require_invalid: bool = False
) -> ValidatedUrl:
    if not isinstance(value, str) or not value:
        raise UrlPolicyError("URL must be a non-empty string")
    # Check both the literal value and one decoding layer so %0d/%0a cannot
    # bypass the CRLF/control-character gate in a downstream URL consumer.
    if value != value.strip() or _contains_control(value) or _contains_control(unquote(value)):
        raise UrlPolicyError("URL contains whitespace or control characters")

    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise UrlPolicyError("malformed URL") from exc
    if parsed.scheme not in allowed_schemes:
        if allowed_schemes == frozenset({"https"}):
            raise UrlPolicyError("URL scheme must be https")
        raise UrlPolicyError("URL scheme must be http or https")
    if not parsed.netloc or parsed.hostname is None:
        raise UrlPolicyError("URL must contain a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise UrlPolicyError("URL userinfo is forbidden")
    if parsed.fragment:
        raise UrlPolicyError("URL fragments are forbidden")

    for name, _ in parse_qsl(parsed.query, keep_blank_values=True):
        if _query_key_is_sensitive(name):
            raise UrlPolicyError("URL has a sensitive-looking query parameter name")

    hostname = parsed.hostname.lower()
    is_ip = _validate_hostname(hostname)
    try:
        port = parsed.port
    except ValueError as exc:
        raise UrlPolicyError("URL has an invalid port") from exc

    if require_invalid and not hostname.endswith(".invalid"):
        raise UrlPolicyError("P1 permits reserved .invalid endpoints only")

    return ValidatedUrl(
        value=value,
        scheme=parsed.scheme,
        hostname=hostname,
        port=port,
        explicit_port=_has_explicit_port(parsed.netloc),
        is_ip=is_ip,
    )


def validate_https_url(value: str, *, require_invalid: bool = False) -> ValidatedUrl:
    return _validate_url(
        value, allowed_schemes=frozenset({"https"}), require_invalid=require_invalid
    )


def validate_production_route_url(value: str) -> ValidatedUrl:
    """Validate a production route locally without rewriting it or probing it."""

    return _validate_url(
        value, allowed_schemes=frozenset({"http", "https"}), require_invalid=False
    )


def compare_url_warnings(old_url: str, new_url: str) -> tuple[str, ...]:
    old = validate_https_url(old_url)
    new = validate_https_url(new_url)
    warnings: list[str] = []
    if old.hostname != new.hostname:
        warnings.append("HOSTNAME_CHANGED")
    if registrable_domain_hint(old.hostname) != registrable_domain_hint(new.hostname):
        warnings.append("REGISTRABLE_DOMAIN_APPEARS_CHANGED")
    if new.is_ip:
        warnings.append("DESTINATION_IS_RAW_IP")
    if (old.explicit_port, old.port) != (new.explicit_port, new.port):
        warnings.append("EXPLICIT_PORT_CHANGED")
    return tuple(warnings)


def compare_production_route_warnings(
    old_url: str | None, new_url: str
) -> tuple[str, ...]:
    """Return categorical, secret-safe preview warnings for a route change."""

    new = validate_production_route_url(new_url)
    old = validate_production_route_url(old_url) if old_url else None
    warnings: list[str] = []
    if new.scheme == "http":
        warnings.append("INSECURE_HTTP")
    if new.is_ip:
        warnings.append("DESTINATION_IS_RAW_IP")
    if old is not None:
        if old.scheme != new.scheme:
            warnings.append("SCHEME_CHANGED")
        if old.hostname != new.hostname:
            warnings.append("HOSTNAME_CHANGED")
        if registrable_domain_hint(old.hostname) != registrable_domain_hint(
            new.hostname
        ):
            warnings.append("REGISTRABLE_DOMAIN_APPEARS_CHANGED")
        if (old.explicit_port, old.port) != (new.explicit_port, new.port):
            warnings.append("EXPLICIT_PORT_CHANGED")
    return tuple(warnings)
