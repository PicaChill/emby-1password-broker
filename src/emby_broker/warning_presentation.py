"""Display-only localization for internal preview warning codes."""

from __future__ import annotations

from collections.abc import Iterable


# This presentation-only copy mirrors the established Chinese wording in
# workflow.render_local_preview. It must never be used for policy or gates.
WARNING_LABELS = {
    "INSECURE_HTTP": "使用 HTTP",
    "DESTINATION_IS_RAW_IP": "为裸 IP",
    "SCHEME_CHANGED": "协议已变化",
    "HOSTNAME_CHANGED": "目标主机已变化",
    "REGISTRABLE_DOMAIN_APPEARS_CHANGED": "域名可能已变化",
    "EXPLICIT_PORT_CHANGED": "端口已变化",
    "SERVICE_NAME_CONFLICT": "服务名称存在冲突",
}

UNKNOWN_WARNING_LABEL = "存在未识别风险，请停止并联系维护人员"


def warning_labels_for_display(warnings: Iterable[str]) -> tuple[str, ...]:
    """Return localized warning labels without mutating the source collection."""

    labels: list[str] = []
    for warning in warnings:
        if warning == "NEW_SERVICE":
            continue
        label = WARNING_LABELS.get(warning, UNKNOWN_WARNING_LABEL)
        if label not in labels:
            labels.append(label)
    return tuple(labels)
