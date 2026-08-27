# P1 Expected Results

## P1A simplification-patch result

The completed offline patch phase must end with:

```text
RESULT=P1A_PATCH_READY_FOR_REVIEW
REAL_OP_CALLS_EXECUTED_DURING_PATCH=0
REAL_MUTATIONS=0
NEXT_ACTION=INDEPENDENT_REVIEW_BEFORE_USER_RUNS_P1B
```

Automated tests should pass using `MockOpAdapter` only. Passing this patch does
not claim anything about the locally installed 1Password CLI, Desktop App
integration, or remote item behavior.

## P1B manual-probe result fields

After the user completes both exact confirmations and the dummy-only probe, the
full successful result sequence is expected in this form:

```text
DUMMY_DATA_ONLY
REAL_EMBY_CONNECTIONS=0
OP_VERSION=<locally observed version>
FIELD_SCOPED_READ=PASS
CLI_APP_INTEGRATION=PASS
DRY_RUN_EXPOSES_PASSWORD=YES|NO
DRY_RUN_EXPOSES_USERNAME=YES|NO
DRY_RUN_EXPOSES_UNRELATED_FIELDS=YES|NO
PRODUCTION_USES_RAW_DRY_RUN_OUTPUT=NO
TRANSPORT_SELECTED=FIELD_ASSIGNMENT_NON_SECRET_ROUTE_ONLY
ASSIGNMENT_ROUTE_UPDATE=PASS
READBACK_MATCH=YES
REPLAY_REJECTED=YES
SECOND_MUTATION=NO
RESULT=P1B_DUMMY_PROBE_PASS
DUMMY_ROUTE_MUTATIONS=1
1PASSWORD_ACCESS_SCOPE=DUMMY_ITEM_ONLY
NON_DUMMY_1PASSWORD_DATA_ACCESSED=NO
REAL_EMBY_CONNECTIONS=0
```

`CLI_APP_INTEGRATION=PASS` means the user entered
`CLI_APP_AUTH_CONFIRMED` to assert that the current request was authenticated
through the configured 1Password Desktop App integration. It does not assert or
attempt to verify Windows Hello, which is not required.

## Transport selection

The route-only MVP transport is fixed:

```text
FIELD_ASSIGNMENT_NON_SECRET_ROUTE_ONLY
```

It is limited to a validated, non-secret HTTPS route URL, an argv array,
`shell=False`, a known item ID, the hardcoded test vault, and a known field
label. Full-item JSON/stdin is not used for route updates. Passwords, tokens,
Authorization/Cookie/session values, private credentials, and
credential-bearing URLs are forbidden from assignment transport.

The dummy route may appear briefly in the local process argument list. The
threat model does not claim to defend against malicious local code running as
the same user. This result does not authorize production.

## Dummy-vault assertion boundary

The user must visually confirm in the desktop app that `Emby-Test` contains no
real credentials and, for P1B, contains only the disposable `Demo Emby` item.
The probe does not enumerate the vault. Therefore:

```text
NON_DUMMY_1PASSWORD_DATA_ACCESSED=NO
```

is an execution-scope assertion dependent on that reviewed precondition, not a
cryptographic proof.

## Failure handling

Before any write, a mismatch produces:

```text
RESULT=FAIL_SAFE
MUTATION=NONE
AUTOMATIC_RETRY=NO
```

If a failure or readback mismatch occurs after a write was attempted, the probe
reports that fact accurately and still sets `AUTOMATIC_RETRY=NO`. Stop and
inspect the disposable dummy item in the desktop app. Do not rerun, repair, or
broaden scope automatically.
