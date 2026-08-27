# v0.2.4 Behavior Inventory

This inventory records behavior demonstrated by the v0.2.4 source and offline tests. It is not a roadmap and does not claim features that are absent from the code.

## User interface and lifecycle

- `emby_broker.app` provides a Windows-first Tkinter GUI with raw-input, preview, parse, cancel, and confirm controls.
- Starting a new parse, canceling, closing, or failing clears the active sensitive reference maps.
- A prepared session is single-use; replayed confirmation is rejected.
- Existing service recreation is shown with distinct button and confirmation wording.

Evidence: `src/emby_broker/app.py`, `src/emby_broker/workflow.py`, and `tests/test_app_confirmation.py`.

## Local intake and isolation

- Raw Emby notification text is parsed locally before a model client is created.
- Known username and secret labels are replaced with opaque local references.
- HTTP(S) values are held in a local URL map; selected routes are exposed to the model only as route references with locally derived labels.
- The reference maps cannot be pickled, hide values from `repr`, and can be destroyed.
- Unlabeled high-entropy credential-like input fails closed before the model call.
- Credential-bearing URL query keys and URL userinfo fail before planning.
- A single unambiguous protocol/host/optional-port block can be synthesized locally. Invalid, duplicate, incomplete, or ambiguous blocks fail closed.
- Split endpoint host/IP values and the synthesized URL do not enter sanitized model input.
- Literal URL parsing remains supported, with at most 16 selected route candidates.

Evidence: `src/emby_broker/intake.py`, `src/emby_broker/secret_refs.py`, `src/emby_broker/route_candidates.py`, `src/emby_broker/url_policy.py`, and the intake/url-policy tests.

## Model-assisted structure

- Planning uses the official OpenAI Python SDK and the Responses API.
- The default model is `gpt-5.6-sol`; `OPENAI_MODEL` can override it for the current process.
- The API key is read only from `OPENAI_API_KEY` when a planner request is needed.
- The request uses strict Structured Outputs JSON Schema and `store=False`.
- No tools, Web, MCP, conversation state, or background mode is configured.
- The model receives sanitized notification text, non-secret known-service metadata, service-name candidates, and route references. It does not receive item IDs, raw credentials, or raw endpoint URLs.
- Model output is parsed and revalidated against local reference maps, known service IDs, route candidates, and scalar grounding.

Evidence: `src/emby_broker/planner.py`, `src/emby_broker/planner_schema.py`, and `tests/test_production_intake_planner.py`.

## Preview and confirmation

- The GUI renders a local preview of the operation, route changes, subscription values, and warnings.
- No mutation occurs during parse or preview.
- New create and existing-item recreation both require explicit confirmation.
- Insecure HTTP routes require a dedicated Yes/No risk confirmation.
- A service-name conflict requires a separate human review confirmation.
- Rejecting or omitting a required confirmation performs no mutation.

Evidence: `src/emby_broker/app.py`, `src/emby_broker/workflow.py`, `tests/test_app_confirmation.py`, and `tests/test_production_workflow.py`.

## 1Password operations

- Production operations target the fixed `Emby` vault and invoke `op` with `shell=False`, strict UTF-8 text I/O, captured output, and a timeout.
- New Login item JSON is built in process memory and passed to `op item create` through stdin.
- Credential values do not enter argv or temporary files.
- Custom fields use fixed Account, Subscription, Identity, and Routes sections.
- Readback is field-scoped to non-secret route/subscription fields and `Identity.service_id`.
- A low-level allowlisted field-update adapter remains in source for compatibility/testing, but the v0.2.4 production workflow does not use in-place updates for an existing service.
- Existing services require a complete current notification, create a replacement, verify it, atomically switch the registry item binding, and only then archive the old item.
- The only delete primitive used by the workflow is recoverable archive (`op item delete ... --archive`); permanent deletion is absent.
- CLI failures, timeouts, ambiguous results, readback mismatches, and partial recreate states are not automatically retried.

Evidence: `src/emby_broker/item_builder.py`, `src/emby_broker/production_op_adapter.py`, `src/emby_broker/workflow.py`, and the adapter/workflow/source-safety tests.

## Local registry and audit

- `%LOCALAPPDATA%\Emby1PasswordAI\services.json` stores service UUID, display name, aliases, and item ID; passwords and URLs are absent.
- Only the public subset without item ID is supplied to the model.
- Registry writes use a same-directory temporary file and atomic replacement.
- `%LOCALAPPDATA%\Emby1PasswordAI\audit.jsonl` is append-only and allowlists timestamp, request ID, service ID, operation, changed field roles, and PASS/FAIL result.
- Audit records exclude raw input, credentials, URLs, URL hashes, service names, item IDs, item JSON, model request/response data, API keys, and CLI output.

Evidence: `src/emby_broker/production_registry.py`, `src/emby_broker/audit.py`, and `tests/test_production_registry_audit.py`.

## Error handling and limitations

- User-facing errors suppress unexpected exception detail and external command output.
- New-item post-create verification failures explicitly warn that an item may already exist and forbid automatic recreation.
- Recreation distinguishes create/readback failure, registry-switch failure, archive failure, and an exactly proven already-absent old item.
- The application does not probe Emby reachability, route ownership, DNS, or TLS certificate validity.
- The local registry has no multi-process lock.
- In-memory clearing is lifecycle control, not forensic erasure.
- No telemetry implementation is present; the intended external interactions are the configured OpenAI request and confirmed local 1Password CLI operations.

## Offline validation boundary

- The packaged baseline and sanitized repository each collect 101 pytest tests plus 121 unittest subtests.
- Test doubles cover notification parsing, preview/confirmation, create/recreate, mocked update compatibility, readback, registry, audit, replay, URL policy, schema, and source safety.
- Offline tests make no real OpenAI, 1Password, Emby, or network calls and require no real credentials.
- `tools/legacy/p1_manual_op_probe.py` is a retained historical manual fixture, not an automated test or part of the normal user workflow.
