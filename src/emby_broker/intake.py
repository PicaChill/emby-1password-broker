"""Local-only intake that replaces credentials, usernames, and URLs with refs."""

from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
import math
import re
import unicodedata
from typing import Match

from .route_candidates import RouteCandidateMap, RouteLabelError, validate_route_label
from .secret_refs import SecretMap, UrlMap, ValueMap
from .url_policy import validate_production_route_url


class IntakeError(ValueError):
    """A safe local-intake error that contains no pasted values."""


class AmbiguousCredentialError(IntakeError):
    pass


class SplitEndpointError(IntakeError):
    """Split endpoint components were incomplete, invalid, or ambiguous."""


SECRET_LABELS = (
    "secondary password",
    "security password",
    "authorization",
    "access token",
    "安全密码",
    "二级密码",
    "用户密码",
    "password",
    "session",
    "cookie",
    "apikey",
    "api key",
    "passwd",
    "secret",
    "token",
    "密码",
    "pwd",
)
USERNAME_LABELS = (
    "用户名称",
    "用户名",
    "username",
    "user name",
    "账号",
    "账户",
    "邮箱",
    "email",
    "user",
)
_SECRET_KEYS = frozenset(label.casefold() for label in SECRET_LABELS)
_KNOWN_LABELS = tuple(
    sorted(set((*SECRET_LABELS, *USERNAME_LABELS)), key=len, reverse=True)
)
_LABEL_MARKER = re.compile(
    "|".join(re.escape(label) for label in _KNOWN_LABELS), re.IGNORECASE
)
_OPTIONAL_SEPARATOR = re.compile(r"[\t ]*(?:\||[:：=])?[\t ]*")
_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRAILING_URL_PUNCTUATION = "，。；;、,.)]}）】"
_REF = re.compile(r"<(?:SECRET|URL|USERNAME|ROUTE)_REF_\d+>")
_SUSPICIOUS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9+/=_.-]{20,}(?![A-Za-z0-9])")
_ONE_TIME_SECRET_SUFFIX = re.compile(
    r"(?P<suffix>\s*[（(]\s*(?:仅发送一次|仅显示一次)\s*[）)])\s*$"
)

_SPLIT_PROTOCOL_LABELS = frozenset({"协议", "protocol", "scheme"})
_SPLIT_HOST_LABELS = frozenset(
    {"域名/ip", "域名", "ip", "主机", "host", "hostname", "server host"}
)
_SPLIT_PORT_LABELS = frozenset({"端口", "port"})
_SPLIT_ROUTE_LABELS = frozenset(
    {"线路类型", "线路名称", "线路", "route", "route name"}
)
_SPLIT_ALL_LABELS = (
    _SPLIT_PROTOCOL_LABELS
    | _SPLIT_HOST_LABELS
    | _SPLIT_PORT_LABELS
    | _SPLIT_ROUTE_LABELS
)


@dataclass(slots=True)
class IntakeResult:
    sanitized_text: str
    secret_map: SecretMap = field(repr=False)
    url_map: UrlMap = field(repr=False)
    value_map: ValueMap = field(repr=False)
    route_map: RouteCandidateMap = field(repr=False)
    service_name_candidates: tuple[str, ...]

    def clear(self) -> None:
        self.secret_map.clear()
        self.url_map.clear()
        self.value_map.clear()
        self.route_map.clear()

    def __repr__(self) -> str:
        return (
            "IntakeResult(sanitized_text_length="
            f"{len(self.sanitized_text)}, secret_refs={len(self.secret_map)}, "
            f"url_refs={len(self.url_map)}, username_refs={len(self.value_map)}, "
            f"route_refs={len(self.route_map)}, "
            f"service_name_candidates={len(self.service_name_candidates)})"
        )


def _label_matches(line: str) -> tuple[Match[str], ...]:
    url_spans = tuple((match.start(), match.end()) for match in _URL.finditer(line))
    matches: list[Match[str]] = []
    for match in _LABEL_MARKER.finditer(line):
        if any(start <= match.start() < end for start, end in url_spans):
            continue
        label = match.group(0)
        if label.isascii() and match.start() > 0:
            previous = line[match.start() - 1]
            if not previous.isspace() and previous not in "|:：=·•*▎":
                continue
        matches.append(match)
    return tuple(matches)


def _value_start(line: str, marker: Match[str]) -> int:
    separator = _OPTIONAL_SEPARATOR.match(line, marker.end())
    return separator.end() if separator is not None else marker.end()


def _field_markers(line: str) -> tuple[Match[str], ...]:
    """Remove label-shaped value prefixes while retaining later field boundaries."""

    candidates = _label_matches(line)
    fields: list[Match[str]] = []
    index = 0
    while index < len(candidates):
        marker = candidates[index]
        fields.append(marker)
        value_start = _value_start(line, marker)
        index += 1
        while index < len(candidates) and candidates[index].start() == value_start:
            index += 1
    return tuple(fields)


def _replace_known_fields(
    text: str, secret_map: SecretMap, value_map: ValueMap
) -> str:
    rendered: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        ending = line[len(body) :]
        labels = _field_markers(body)
        url_starts = tuple(match.start() for match in _URL.finditer(body))
        replacements: list[tuple[int, int, str]] = []
        for index, marker in enumerate(labels):
            value_start = _value_start(body, marker)
            boundaries = [len(body), *url_starts]
            if index + 1 < len(labels):
                boundaries.append(labels[index + 1].start())
            value_end = min(
                boundary for boundary in boundaries if boundary >= value_start
            )
            while value_end > value_start and body[value_end - 1].isspace():
                value_end -= 1
            if value_end <= value_start:
                continue
            value = body[value_start:value_end]
            key = marker.group(0).casefold()
            reference_map: SecretMap | ValueMap
            reference_map = secret_map if key in _SECRET_KEYS else value_map
            suffix = ""
            if isinstance(reference_map, SecretMap):
                suffix_match = _ONE_TIME_SECRET_SUFFIX.search(value)
                if suffix_match is not None:
                    suffix = suffix_match.group("suffix")
                    value = value[: suffix_match.start()].rstrip()
                    if not value:
                        continue
            reference = reference_map.add(value)
            replacements.append((value_start, value_end, f"<{reference}>" + suffix))
        for start, end, replacement in reversed(replacements):
            body = body[:start] + replacement + body[end:]
        rendered.append(body + ending)
    return "".join(rendered)


_COMMON_ROUTE_LABELS = {
    "线路": "主线路",
    "当前线路": "主线路",
    "主线": "主线路",
    "主线路": "主线路",
    "备用": "备用线路",
    "备用线路": "备用线路",
    "中转线路": "中转线路",
    "中转": "中转线路",
    "alternate反代": "Alternate",
    "alternate": "Alternate",
    "直连": "直连",
    "普通线路": "主线路",
}
_NON_ROUTE_FIELD = re.compile(
    "|".join(
        re.escape(label)
        for label in sorted(
            set((*SECRET_LABELS, *USERNAME_LABELS, "服务器", "到期时间", "权限")),
            key=len,
            reverse=True,
        )
    ),
    re.IGNORECASE,
)
_ROUTE_COMMENTARY = re.compile(r"\s*[（(][^（）()]{1,80}[）)]\s*$")


def _route_label_candidate(raw: str) -> str | None:
    if (
        not raw.strip()
        or _REF.search(raw)
        or _NON_ROUTE_FIELD.search(raw)
        or re.search(r"\bEmby\b|创建用户成功", raw, re.IGNORECASE)
    ):
        return None
    candidate = raw.strip()
    if re.search(r"[:：]", candidate):
        parts = [part.strip() for part in re.split(r"[:：]", candidate) if part.strip()]
        if parts:
            candidate = parts[-1]
    candidate = re.sub(r"^\s*\d+\s*[.、)]\s*", "", candidate)
    candidate = re.sub(r"^[^\w\u4e00-\u9fff]+", "", candidate)
    candidate = candidate.strip(" \t|:：=-·•*▎")
    candidate = _ROUTE_COMMENTARY.sub("", candidate).strip()
    if not candidate:
        return None
    mapped = _COMMON_ROUTE_LABELS.get(candidate.casefold(), candidate)
    try:
        return validate_route_label(mapped)
    except RouteLabelError:
        return None


def _fallback_route_label(index: int, used_labels: set[str]) -> str:
    suffix = index
    while True:
        candidate = f"线路{suffix}"
        if candidate.casefold() not in used_labels:
            return candidate
        suffix += 1


def _normalized_split_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"\s+", " ", normalized)


def _split_endpoint_field(line: str) -> tuple[str, str] | None:
    normalized = unicodedata.normalize("NFKC", line).strip()
    normalized = re.sub(r"^[^\w\u4e00-\u9fff]+", "", normalized)
    match = re.match(r"^(?P<label>.+?)(?:\||[:：=])(?P<value>.*)$", normalized)
    if match is None:
        return None
    label = _normalized_split_label(match.group("label"))
    if label not in _SPLIT_ALL_LABELS:
        return None
    value = match.group("value").strip()
    if not value:
        raise SplitEndpointError("拆分线路字段缺少值；已在模型调用前停止。")
    if label in _SPLIT_PROTOCOL_LABELS:
        return ("protocol", value)
    if label in _SPLIT_HOST_LABELS:
        return ("host", value)
    if label in _SPLIT_PORT_LABELS:
        return ("port", value)
    if _URL.search(value) or _REF.search(value):
        return None
    return ("route_label", value)


def _synthesize_split_endpoint(text: str) -> tuple[str, str | None]:
    """Replace one unambiguous local component block with a local-only literal URL."""

    lines = text.splitlines(keepends=True)
    parsed: dict[int, tuple[str, str]] = {}
    component_indices: list[int] = []
    by_kind: dict[str, list[tuple[int, str]]] = {
        "protocol": [],
        "host": [],
        "port": [],
    }
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        field = _split_endpoint_field(body)
        if field is None:
            continue
        parsed[index] = field
        kind, value = field
        if kind in by_kind:
            by_kind[kind].append((index, value))
            component_indices.append(index)

    if not component_indices:
        return text, None
    if any(len(values) > 1 for values in by_kind.values()):
        raise SplitEndpointError("拆分线路包含重复或冲突组件；已在模型调用前停止。")
    if not by_kind["protocol"] or not by_kind["host"]:
        raise SplitEndpointError("拆分线路必须同时提供协议和主机；已在模型调用前停止。")

    block_start = min(component_indices)
    block_end = max(component_indices)
    for index in range(block_start, block_end + 1):
        body = lines[index].rstrip("\r\n")
        if not body.strip():
            continue
        field = parsed.get(index)
        if field is None or field[0] not in {
            "protocol",
            "host",
            "port",
            "route_label",
        }:
            raise SplitEndpointError("拆分线路组件分组不明确；已在模型调用前停止。")

    protocol = unicodedata.normalize("NFKC", by_kind["protocol"][0][1]).casefold().strip()
    if protocol not in {"http", "https"}:
        raise SplitEndpointError("拆分线路协议只允许 http 或 https；已在模型调用前停止。")

    host = unicodedata.normalize("NFKC", by_kind["host"][0][1]).strip()
    if (
        not host
        or any(char.isspace() for char in host)
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in host)
    ):
        raise SplitEndpointError("拆分线路主机格式无效；已在模型调用前停止。")
    try:
        parsed_ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        rendered_host = host
    else:
        rendered_host = f"[{parsed_ip.compressed}]" if parsed_ip.version == 6 else str(parsed_ip)

    rendered_port = ""
    if by_kind["port"]:
        port_text = unicodedata.normalize("NFKC", by_kind["port"][0][1]).strip()
        if not re.fullmatch(r"[0-9]+", port_text):
            raise SplitEndpointError("拆分线路端口必须为整数；已在模型调用前停止。")
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise SplitEndpointError("拆分线路端口超出允许范围；已在模型调用前停止。")
        rendered_port = f":{port}"

    synthesized = f"{protocol}://{rendered_host}{rendered_port}"
    try:
        validate_production_route_url(synthesized)
    except Exception:
        raise SplitEndpointError("拆分线路无法通过本地 URL 安全校验；已停止。") from None

    route_label: str | None = None
    route_floor = block_start
    for index in range(block_start - 1, -1, -1):
        if not lines[index].strip():
            continue
        if parsed.get(index, (None, ""))[0] == "route_label":
            route_floor = index
        break
    route_fields = [
        (index, value)
        for index, (kind, value) in parsed.items()
        if kind == "route_label" and route_floor <= index <= block_end
    ]
    if len(route_fields) > 1:
        raise SplitEndpointError("拆分线路包含多个线路名称；已在模型调用前停止。")
    if route_fields:
        route_label = _route_label_candidate(route_fields[0][1])
        if route_label is not None and _normalized_split_label(host) in _normalized_split_label(
            route_label
        ):
            route_label = None

    insertion = block_start
    for index in component_indices:
        ending = lines[index][len(lines[index].rstrip("\r\n")) :]
        lines[index] = ending
    ending = lines[insertion]
    prefix = f"{route_label}：" if route_label is not None else ""
    lines[insertion] = f"{prefix}{synthesized}{ending}"
    return "".join(lines), host


def _replace_urls(
    text: str, url_map: UrlMap, route_map: RouteCandidateMap
) -> str:
    used_labels: set[str] = set()

    def replace(match: Match[str]) -> str:
        candidate = match.group(0)
        trimmed = candidate.rstrip(_TRAILING_URL_PUNCTUATION)
        trailing = candidate[len(trimmed) :]
        if not trimmed:
            return candidate
        url_ref = url_map.add(trimmed)
        line_start = max(text.rfind("\n", 0, match.start()), text.rfind("\r", 0, match.start())) + 1
        label = _route_label_candidate(text[line_start:match.start()])
        if label is None:
            earlier = text[:line_start].splitlines()
            previous = next((line for line in reversed(earlier) if line.strip()), "")
            label = _route_label_candidate(previous)
        route_index = len(route_map) + 1
        if label is None or label.casefold() in used_labels:
            label = _fallback_route_label(route_index, used_labels)
        route_ref = route_map.add(url_ref=url_ref, label=label)
        used_labels.add(label.casefold())
        return f"<{route_ref}>" + trailing

    return _URL.sub(replace, text)


_KNOWN_SERVICE_FIELD_NAMES = frozenset(
    label.casefold()
    for label in (
        *SECRET_LABELS,
        *USERNAME_LABELS,
        "线路",
        "当前线路",
        "主线路",
        "备用线路",
        "服务器",
        "到期时间",
        "权限",
        "到期",
        *_SPLIT_ALL_LABELS,
    )
)

_GENERIC_BARE_SERVICE_LINES = frozenset(
    {
        "创建用户成功",
        "开通成功",
        "emby 通知",
        "用户信息",
        "账号信息",
    }
)


def _clean_service_candidate(value: str) -> str | None:
    candidate = unicodedata.normalize("NFKC", value).strip()
    candidate = re.sub(r"^[^\w\u4e00-\u9fff]+", "", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip(" :：|·•*-▎")
    if (
        not candidate
        or len(candidate) > 80
        or candidate.casefold() in _KNOWN_SERVICE_FIELD_NAMES
        or _URL.search(candidate)
        or _REF.search(candidate)
        or any(ord(char) < 0x20 for char in candidate)
    ):
        return None
    return candidate


def _service_name_candidates(raw_text: str) -> tuple[str, ...]:
    stronger: list[str] = []
    success = re.search(r"创建用户成功\s*🎉?\s*([^\r\n]+)", raw_text, re.IGNORECASE)
    if success is not None:
        candidate = _clean_service_candidate(success.group(1))
        if candidate is not None:
            stronger.append(candidate)

    first_line = next((line.strip() for line in raw_text.splitlines() if line.strip()), "")
    if first_line:
        if re.search(r"[:：]", first_line):
            prefix = re.split(r"[:：]", first_line, maxsplit=1)[0]
            candidate = _clean_service_candidate(prefix)
            if candidate is not None:
                stronger.append(candidate)
        legacy = re.match(
            r"^[^\w\u4e00-\u9fff]*(.+?)\s+Emby(?:\s+开通通知)?\s*$",
            first_line,
            re.IGNORECASE,
        )
        if legacy is not None:
            candidate = _clean_service_candidate(legacy.group(1))
            if candidate is not None:
                stronger.append(candidate)

    candidates = stronger
    if not candidates and first_line and not _label_matches(first_line):
        bare = _clean_service_candidate(first_line)
        if (
            bare is not None
            and len(bare) <= 40
            and _normalize_grounding_candidate(bare)
            not in _GENERIC_BARE_SERVICE_LINES
        ):
            candidates.append(bare)
    if not candidates:
        for match in re.finditer(
            r"服务器\s*(?:\||[:：=])?\s*([^\r\n]+)", raw_text, re.IGNORECASE
        ):
            candidate = _clean_service_candidate(match.group(1))
            if candidate is not None:
                candidates.append(candidate)

    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = candidate.casefold()
        if key not in seen:
            result.append(candidate)
            seen.add(key)
    return tuple(result)


def _normalize_grounding_candidate(value: str) -> str:
    return re.sub(
        r"\s+", " ", unicodedata.normalize("NFKC", value).casefold().strip()
    )


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    return -sum(
        (value.count(char) / len(value)) * math.log2(value.count(char) / len(value))
        for char in set(value)
    )


def _looks_suspicious(value: str) -> bool:
    if value.startswith(("SECRET_REF_", "URL_REF_", "USERNAME_REF_")):
        return False
    classes = sum(
        bool(re.search(pattern, value))
        for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[+/=_-]")
    )
    if value.count(".") == 2 and value.startswith("eyJ"):
        return True
    entropy = _shannon_entropy(value)
    return (len(value) >= 20 and classes >= 3 and entropy >= 3.5) or (
        len(value) >= 28 and entropy >= 4.0
    )


def _reject_ambiguous_credentials(sanitized_text: str) -> None:
    scan_text = _REF.sub(" ", sanitized_text)
    if any(_looks_suspicious(match.group(0)) for match in _SUSPICIOUS.finditer(scan_text)):
        raise AmbiguousCredentialError(
            "检测到疑似凭据，无法安全分类。请确认/调整原文后再解析。"
        )


def sanitize_notice(raw_text: str) -> IntakeResult:
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise IntakeError("请输入 Emby 通知原文。")
    if len(raw_text) > 20_000:
        raise IntakeError("输入过长，未进行解析。")

    secret_map = SecretMap()
    url_map = UrlMap()
    value_map = ValueMap()
    route_map = RouteCandidateMap()
    try:
        service_candidates = _service_name_candidates(raw_text)
        sanitized = _replace_known_fields(raw_text, secret_map, value_map)
        sanitized, split_host = _synthesize_split_endpoint(sanitized)
        sanitized = _replace_urls(sanitized, url_map, route_map)
        if split_host is not None:
            normalized_host = _normalized_split_label(split_host)
            if normalized_host in _normalized_split_label(sanitized):
                raise SplitEndpointError(
                    "拆分线路主机仍出现在其他模型可见字段；已停止。"
                )
            service_candidates = tuple(
                candidate
                for candidate in service_candidates
                if normalized_host not in _normalized_split_label(candidate)
            )
        for value in url_map.values_for_local_validation():
            validate_production_route_url(value)
        _reject_ambiguous_credentials(sanitized)
        return IntakeResult(
            sanitized_text=sanitized,
            secret_map=secret_map,
            url_map=url_map,
            value_map=value_map,
            route_map=route_map,
            service_name_candidates=service_candidates,
        )
    except Exception:
        secret_map.clear()
        url_map.clear()
        value_map.clear()
        route_map.clear()
        raise
