# v0.2.4 Split Endpoint Local Route — Offline Results

Date: 2026-08-22

Base artifact:

`emby-1password-broker-PRODUCTION-MVP-V023-ALREADY-ABSENT-ARCHIVE-20260822.zip`

Verified base SHA-256:

`B1BDE8A0DAD094604B31ADA97EF212F3B4996A224E623CF36EA02C06FC9DF983`

## Scope

- Runtime source change: `src/emby_broker/intake.py` only.
- Added deterministic local parsing of one unambiguous protocol/host/optional-port block.
- Reused the existing production URL validator and URL/route reference pipeline.
- Added conservative bare-first-line service-name fallback after stronger candidates.
- Preserved schema v2, `RouteCandidateMap`, existing recreate/archive behavior, confirmation,
  readback, hardcoded `Emby` vault, `shell=False`, UTF-8, and no automatic mutation retry.
- `workflow.py`, `production_op_adapter.py`, `item_builder.py`, `planner_schema.py`, and
  `planner.py` were not changed for v0.2.4.

## Offline verification

The full suite uses fakes/mocks for OpenAI and 1Password behavior. It made no real OpenAI,
`op`, 1Password, or Emby calls. The packaged ZIP was independently extracted and tested.

```text
RESULT=SPLIT_ENDPOINT_LOCAL_ROUTE_V024_READY_FOR_REVIEW
VERSION=0.2.4

SPLIT_PROTOCOL_HOST_PORT_SUPPORTED=YES
SPLIT_PROTOCOL_HOST_SUPPORTED=YES
SPLIT_ENDPOINT_LOCAL_SYNTHESIS=YES
SPLIT_ENDPOINT_MODEL_CONCATENATION=NO

BARE_FIRST_LINE_SERVICE_NAME_SUPPORTED=YES
ORDINARY_ROUTE_TYPE_TO_MAIN_ROUTE=YES

RAW_SPLIT_HOST_NOT_IN_MODEL_PAYLOAD=PASS
SYNTHESIZED_SPLIT_URL_NOT_IN_MODEL_PAYLOAD=PASS
INVALID_SPLIT_PROTOCOL_FAILS_LOCAL=PASS
INVALID_SPLIT_PORT_FAILS_LOCAL=PASS
AMBIGUOUS_SPLIT_ENDPOINT_FAILS_LOCAL=PASS

LITERAL_URL_REGRESSION=PASS
V023_RECREATE_REGRESSION=PASS
NEW_SERVICE_CREATE_REGRESSION=PASS

RAW_PASSWORD_NOT_IN_MODEL_PAYLOAD=PASS
RAW_USERNAME_NOT_IN_MODEL_PAYLOAD=PASS
RAW_URL_NOT_IN_MODEL_PAYLOAD=PASS
NO_AUTO_MUTATION_RETRY=PASS

OFFLINE_TESTS=101/101
REAL_OPENAI_API_CALLS=0
REAL_OP_CALLS=0
REAL_1PASSWORD_ACCESS=0
REAL_EMBY_CONNECTIONS=0

NEXT_ACTION=INDEPENDENT_REVIEW_THEN_SPLIT-ENDPOINT_PRODUCTION_ACCEPTANCE
```
