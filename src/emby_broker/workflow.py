"""Local preview/confirmation workflow joining intake, planner, and 1Password."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Mapping
from uuid import uuid4

from .audit import AuditRecord, AuditWriter
from .intake import IntakeResult, sanitize_notice
from .item_builder import build_create_item_json
from .planner import OpenAIPlanner
from .planner_schema import PlannerPlan
from .production_op_adapter import ProductionOpAdapter, ScopedField
from .production_registry import ServiceRecord, ServiceRegistry, normalize_alias
from .url_policy import (
    ValidatedUrl,
    compare_production_route_warnings,
    validate_production_route_url,
)


class WorkflowError(RuntimeError):
    """Safe user-facing workflow failure."""


class ConfirmationRequired(WorkflowError):
    pass


class ReplayRejected(WorkflowError):
    pass


class PostCreateVerificationFailed(WorkflowError):
    """The item exists, but a later verification or local save failed."""


class RecreatePartialFailure(WorkflowError):
    """A recreate mutation reached a safe but incomplete state."""


@dataclass(frozen=True, slots=True)
class RoutePreview:
    label: str
    old_url: str | None = field(repr=False)
    new_url: str = field(repr=False)
    parsed: ValidatedUrl
    warnings: tuple[str, ...]
    changed: bool


@dataclass(frozen=True, slots=True)
class SubscriptionPreview:
    role: str
    label: str
    old_value: str | None = field(repr=False)
    new_value: str = field(repr=False)


@dataclass(slots=True)
class PreparedSession:
    request_id: str
    service_id: str | None
    operation: str
    plan: PlannerPlan
    intake: IntakeResult = field(repr=False)
    item_id: str | None = field(repr=False)
    title: str
    routes: tuple[RoutePreview, ...]
    subscriptions: tuple[SubscriptionPreview, ...]
    warnings: tuple[str, ...]
    consumed: bool = False

    @property
    def requires_insecure_http_confirmation(self) -> bool:
        return any(
            route.changed and "INSECURE_HTTP" in route.warnings
            for route in self.routes
        )

    @property
    def requires_service_review(self) -> bool:
        return "SERVICE_NAME_CONFLICT" in self.warnings

    def changed_field_roles(self) -> tuple[str, ...]:
        roles: list[str] = []
        if any(route.changed for route in self.routes):
            roles.append("routes")
        roles.extend(change.role for change in self.subscriptions)
        return tuple(roles)

    def clear(self) -> None:
        self.intake.clear()
        self.routes = ()
        self.subscriptions = ()


@dataclass(frozen=True, slots=True)
class WorkflowResult:
    request_id: str
    service_id: str
    operation: str
    item_id: str
    changed_field_roles: tuple[str, ...]
    result: str = "SUCCESS"
    old_item_already_absent: bool = False


def _field_map(fields: tuple[ScopedField, ...]) -> dict[tuple[str, str], str]:
    return {(field.section, field.label): field.value for field in fields}


class ProductionWorkflow:
    def __init__(
        self,
        *,
        registry: ServiceRegistry,
        planner: OpenAIPlanner,
        adapter: ProductionOpAdapter,
        audit: AuditWriter,
    ) -> None:
        self.registry = registry
        self.planner = planner
        self.adapter = adapter
        self.audit = audit
        self._active: PreparedSession | None = None

    def prepare(self, raw_text: str) -> PreparedSession:
        self.cancel()
        intake = sanitize_notice(raw_text)
        try:
            plan = self.planner.plan(
                intake, public_services=self.registry.public_services()
            )
            request_id = str(uuid4())
            warnings: list[str] = []
            if plan.matched_service_id is None:
                if self.registry.alias_matches(plan.service_display_name):
                    raise WorkflowError(
                        "服务名称或别名与本地登记重复，但模型未返回对应 service_id；请人工复核。"
                    )
                operation = "create"
                service_id = None
                item_id = None
                warnings.append("NEW_SERVICE")
                existing: ServiceRecord | None = None
            else:
                operation = "recreate_existing"
                existing = self.registry.get(plan.matched_service_id)
                service_id = existing.service_id
                item_id = existing.item_id
                alias_matches = self.registry.alias_matches(plan.service_display_name)
                if any(match.service_id != existing.service_id for match in alias_matches):
                    raise WorkflowError(
                        "服务名称或别名指向另一个 service_id；请人工修正登记或原文。"
                    )
                accepted_names = (existing.display_name, *existing.aliases)
                if normalize_alias(plan.service_display_name) not in {
                    normalize_alias(name) for name in accepted_names
                }:
                    warnings.append("SERVICE_NAME_CONFLICT")
                if (
                    plan.username_ref is None
                    or plan.password_ref is None
                    or not plan.routes
                ):
                    raise WorkflowError(
                        "RESULT=RECREATE_INPUT_INCOMPLETE\n"
                        "重建既有服务必须由本次通知提供用户名、密码和至少一条线路；"
                        "未读取旧项目补齐，且未执行任何 1Password 变更。"
                    )
                # The trusted registry remains authoritative for the logical title.
                plan = replace(plan, service_display_name=existing.display_name)

            route_previews: list[RoutePreview] = []
            for route in plan.routes:
                new_url = intake.url_map.get(route.url_ref)
                if new_url is None:
                    raise WorkflowError("本地 URL 引用不存在；已停止。")
                parsed = validate_production_route_url(new_url)
                label = route.label
                route_previews.append(
                    RoutePreview(
                        label=label,
                        old_url=None,
                        new_url=new_url,
                        parsed=parsed,
                        warnings=compare_production_route_warnings(None, new_url),
                        changed=True,
                    )
                )

            subscription_previews: list[SubscriptionPreview] = []
            for role, label, new_value in (
                ("expires", "到期时间", plan.expires),
                ("server", "服务器", plan.server),
            ):
                if new_value is None:
                    continue
                subscription_previews.append(
                    SubscriptionPreview(role, label, None, new_value)
                )

            title = (
                f"{plan.service_display_name} Emby"
                if existing is None
                else f"{existing.display_name} Emby"
            )
            session = PreparedSession(
                request_id=request_id,
                service_id=service_id,
                operation=operation,
                plan=plan,
                intake=intake,
                item_id=item_id,
                title=title,
                routes=tuple(route_previews),
                subscriptions=tuple(subscription_previews),
                warnings=tuple(warnings),
            )
            self._active = session
            return session
        except Exception:
            intake.clear()
            raise

    def confirm(
        self,
        session: PreparedSession,
        *,
        insecure_http_confirmed: bool = False,
        service_review_confirmed: bool = False,
    ) -> WorkflowResult:
        if self._active is not session or session.consumed:
            raise ReplayRejected("该预览已失效或已执行，禁止重复提交。")
        if session.requires_insecure_http_confirmation and not insecure_http_confirmed:
            raise ConfirmationRequired("存在 HTTP 线路，必须完成显式风险确认。")
        if session.requires_service_review and not service_review_confirmed:
            raise ConfirmationRequired("既有服务名称冲突必须完成人工复核确认。")

        roles = session.changed_field_roles()

        session.consumed = True
        old_item_already_absent = False
        try:
            if session.operation == "create":
                session.service_id = str(uuid4())
                payload = build_create_item_json(
                    session.plan,
                    service_id=session.service_id,
                    secret_map=session.intake.secret_map,
                    url_map=session.intake.url_map,
                    value_map=session.intake.value_map,
                )
                created = self.adapter.create_item(payload)
                try:
                    if created.title != session.title:
                        raise WorkflowError("建项返回的标题不匹配。")
                    self._verify_nonsecret_readback(session, created.item_id)
                    self.registry.add_and_save(
                        ServiceRecord(
                            service_id=session.service_id,
                            display_name=session.plan.service_display_name,
                            aliases=(),
                            item_id=created.item_id,
                        )
                    )
                except Exception:
                    raise PostCreateVerificationFailed(
                        "1Password 项目已创建，但后续验证失败。\n"
                        "请检查该项目，不要重新创建。"
                    ) from None
                item_id = created.item_id
            elif session.operation == "recreate_existing":
                if session.service_id is None or session.item_id is None:
                    raise WorkflowError("本地登记缺少重建身份；已停止。")
                old_item_id = session.item_id
                payload = build_create_item_json(
                    session.plan,
                    service_id=session.service_id,
                    secret_map=session.intake.secret_map,
                    url_map=session.intake.url_map,
                    value_map=session.intake.value_map,
                )
                created = self.adapter.create_item(payload)
                try:
                    if created.title != session.title:
                        raise WorkflowError("重建返回的标题不匹配。")
                    self._verify_nonsecret_readback(session, created.item_id)
                except Exception:
                    raise PostCreateVerificationFailed(
                        "新项目已创建，但回读验证失败；本地登记仍指向旧项目，旧项目未归档。\n"
                        "请在 1Password App 中检查新项目，不要自动重试。"
                    ) from None
                try:
                    self.registry.replace_item_and_save(
                        session.service_id,
                        expected_item_id=old_item_id,
                        new_item_id=created.item_id,
                    )
                except Exception:
                    raise RecreatePartialFailure(
                        "RESULT=RECREATE_PARTIAL_NEW_CREATED_REGISTRY_NOT_SWITCHED\n"
                        "新项目已创建并回读验证，但本地登记切换失败；旧项目未归档。\n"
                        "请人工检查新项目和本地登记，不要自动重试。"
                    ) from None
                try:
                    archive_result = self.adapter.archive_item(old_item_id)
                    old_item_already_absent = (
                        archive_result.old_item_already_absent
                    )
                except Exception:
                    raise RecreatePartialFailure(
                        "RESULT=RECREATE_PARTIAL_OLD_NOT_ARCHIVED\n"
                        "本地登记已切换到新项目，但旧项目归档失败，旧项目可能仍处于活动状态。\n"
                        f"请在 1Password App 中将旧项目 {old_item_id} 手工移入 Archive；"
                        "不要自动重试重建。"
                    ) from None
                item_id = created.item_id
            else:
                raise WorkflowError("生产工作流操作不受支持；已停止。")
            self.audit.append(
                AuditRecord(
                    request_id=session.request_id,
                    service_id=session.service_id,
                    operation=session.operation,
                    changed_field_roles=roles,
                    result="PASS",
                )
            )
            return WorkflowResult(
                request_id=session.request_id,
                service_id=session.service_id,
                operation=session.operation,
                item_id=item_id,
                changed_field_roles=roles,
                result="SUCCESS",
                old_item_already_absent=old_item_already_absent,
            )
        except Exception:
            if session.service_id is not None:
                try:
                    self.audit.append(
                        AuditRecord(
                            request_id=session.request_id,
                            service_id=session.service_id,
                            operation=session.operation,
                            changed_field_roles=roles,
                            result="FAIL",
                        )
                    )
                except Exception:
                    pass
            raise
        finally:
            session.clear()
            self._active = None

    def _assignments(self, session: PreparedSession) -> dict[tuple[str, str], str]:
        assignments = {
            ("Routes", route.label): route.new_url
            for route in session.routes
            if route.changed
        }
        assignments.update(
            {
                ("Subscription", change.label): change.new_value
                for change in session.subscriptions
            }
        )
        return assignments

    def _verify_nonsecret_readback(self, session: PreparedSession, item_id: str) -> None:
        expected = self._assignments(session)
        if session.operation in {"create", "recreate_existing"}:
            if session.service_id is None:
                raise WorkflowError("建项缺少本地 service_id；已停止。")
            expected[("Identity", "service_id")] = session.service_id
        if not expected:
            return
        actual = _field_map(self.adapter.read_fields(item_id, tuple(expected)))
        if actual != expected:
            raise WorkflowError("非敏感字段回读不匹配；结果不确定，禁止自动重试。")

    def cancel(self) -> None:
        session = self._active
        if session is None:
            return
        self._active = None
        session.consumed = True
        session.clear()


def render_local_preview(session: PreparedSession) -> str:
    """Render local-only text. Callers must never log or persist this value."""

    operation_labels = {
        "create": "新建",
        "recreate_existing": "重建",
    }
    lines = [
        f"操作：{operation_labels.get(session.operation, '不支持')}",
        f"标题：{session.title}",
    ]
    if session.operation in {"create", "recreate_existing"}:
        lines.extend(
            [
                "",
                "账号",
                f"用户名：{'已识别（本地保留）' if session.plan.username_ref else '未提供'}",
                f"密码：{'已识别（隐藏）' if session.plan.password_ref else '未提供'}",
                f"安全密码：{'已识别（隐藏）' if session.plan.secondary_password_ref else '未提供'}",
                "",
                f"到期时间：{session.plan.expires or '未提供'}",
                f"服务器：{session.plan.server or '未提供'}",
            ]
        )

    if session.routes:
        lines.extend(["", "线路"])
        for route in session.routes:
            if session.operation in {"create", "recreate_existing"}:
                lines.append(f"{route.label}：{route.new_url}")

    risk_messages = {
        "INSECURE_HTTP": "使用 HTTP",
        "DESTINATION_IS_RAW_IP": "为裸 IP",
        "SCHEME_CHANGED": "协议已变化",
        "HOSTNAME_CHANGED": "目标主机已变化",
        "REGISTRABLE_DOMAIN_APPEARS_CHANGED": "域名可能已变化",
        "EXPLICIT_PORT_CHANGED": "端口已变化",
    }
    risks = [
        f"- {route.label}{risk_messages[warning]}"
        for route in session.routes
        if route.changed
        for warning in route.warnings
        if warning in risk_messages
    ]
    if risks:
        lines.extend(["", "风险提示：", *risks])
    if session.requires_service_review:
        lines.extend(["", "提示：服务名称存在冲突，写入前需再次确认。"])

    if session.operation == "recreate_existing":
        lines.extend(
            [
                "",
                "替换规则：",
                "- 将先创建并回读验证新项目；",
                "- 成功后，本地 registry 切换到新项目；",
                "- 最后把旧项目移入 1Password Archive（可恢复）；",
                "- 不读取或合并旧项目中的密码/线路；",
                "- 新项目只包含本次通知识别出的字段。",
                "",
                "确认前不会创建新项目、切换 registry 或归档旧项目。",
            ]
        )
    else:
        lines.extend(["", "确认前不会执行 1Password 写入。"])
    return "\n".join(lines)
