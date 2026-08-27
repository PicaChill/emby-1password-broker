"""OpenAI Responses planner with a strict sanitized-input boundary."""

from __future__ import annotations

import json
import os
from typing import Any, Protocol
import unicodedata

from .intake import IntakeResult
from .planner_schema import PLANNER_JSON_SCHEMA, PlannerPlan, PlannerValidationError


DEFAULT_MODEL = "gpt-5.6-sol"


class PlannerError(RuntimeError):
    """A safe planner failure that never includes SDK response or request data."""


class _Responses(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class _Client(Protocol):
    responses: _Responses


SYSTEM_INSTRUCTIONS = """You are a narrow parser for sanitized Emby notices.
Return only the requested strict schema. Values such as SECRET_REF_1,
USERNAME_REF_1, and ROUTE_REF_1 are opaque local references: copy only references
that occur in the notice or supplied local route candidates, never invent one.
Select playback routes by route_ref; never return a URL or route label. Match only
a supplied service_id. Do not infer credentials or URLs, and do not return commentary."""


def _normalize_grounding(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


class OpenAIPlanner:
    def __init__(self, *, client: _Client | None = None, model: str | None = None) -> None:
        self._client = client
        self.model = model or os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL

    def _get_client(self) -> _Client:
        if self._client is not None:
            return self._client
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise PlannerError("未设置 OPENAI_API_KEY；未调用模型，也不会访问 1Password。")
        try:
            from openai import OpenAI
        except ImportError:
            raise PlannerError("缺少 openai Python SDK；未调用模型。") from None
        self._client = OpenAI(api_key=api_key)
        return self._client

    def plan(
        self,
        intake: IntakeResult,
        *,
        public_services: tuple[dict[str, object], ...],
    ) -> PlannerPlan:
        payload = {
            "sanitized_notice": intake.sanitized_text,
            "known_services": public_services,
            "service_name_candidates": list(intake.service_name_candidates),
            "route_candidates": list(intake.route_map.public_candidates()),
        }
        try:
            response = self._get_client().responses.create(
                model=self.model,
                input=[
                    {"role": "system", "content": SYSTEM_INSTRUCTIONS},
                    {
                        "role": "user",
                        "content": json.dumps(
                            payload, ensure_ascii=False, separators=(",", ":")
                        ),
                    },
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "emby_notice_plan",
                        "schema": PLANNER_JSON_SCHEMA,
                        "strict": True,
                    }
                },
                store=False,
            )
        except PlannerError:
            raise
        except Exception:
            raise PlannerError("模型解析失败；未访问 1Password，请稍后人工复核。") from None

        output_text = getattr(response, "output_text", None)
        if not isinstance(output_text, str) or not output_text:
            raise PlannerError("模型未返回可验证的结构化结果；未访问 1Password。")
        try:
            raw_plan = json.loads(output_text)
        except (TypeError, json.JSONDecodeError):
            raise PlannerError("模型结果不是有效 JSON；未访问 1Password。") from None
        try:
            plan = PlannerPlan.from_mapping(
                raw_plan,
                known_service_ids=frozenset(
                    str(record["service_id"]) for record in public_services
                ),
                secret_map=intake.secret_map,
                url_map=intake.url_map,
                value_map=intake.value_map,
                route_map=intake.route_map,
            )
        except PlannerValidationError:
            raise PlannerError("模型结果未通过本地白名单验证；未访问 1Password。") from None
        known_names = {
            _normalize_grounding(str(value))
            for record in public_services
            for value in (record.get("display_name"), *record.get("aliases", []))
            if isinstance(value, str)
        }
        normalized_display_name = _normalize_grounding(plan.service_display_name)
        if (
            normalized_display_name
            not in {
                _normalize_grounding(candidate)
                for candidate in intake.service_name_candidates
            }
            and normalized_display_name not in known_names
        ):
            raise PlannerError("模型返回了未在本地服务名候选或登记中出现的名称；已停止。")
        for value in (plan.expires, plan.server):
            if value is not None and value not in intake.sanitized_text:
                raise PlannerError("模型返回了未在本地净化文本中出现的字段值；已停止。")
        return plan
