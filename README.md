# Emby 1Password Broker

Windows-first desktop tool for turning an Emby account notification into a reviewed 1Password Login item.

The application keeps credential values and endpoint URLs local, asks OpenAI to structure only a sanitized representation, shows a local preview, and requires explicit confirmation before any 1Password mutation.

Status: the current public release is `v0.2.4`. This development branch prepares an audited `v0.3.0` portable Windows candidate; the candidate is not published yet. There is no installer, signed executable, auto-updater, macOS build, Linux GUI, web app, or server mode in this phase.

## What it does

```text
Paste Emby notification
        |
        v
Local field isolation and validation
        |
        v
Sanitized Structured Outputs request
        |
        v
Local preview and explicit confirmation
        |
        v
1Password create/recreate + non-secret readback
```

The current implementation supports:

- a Tkinter GUI for pasting and reviewing a notification;
- local extraction of usernames, passwords, security codes, URLs, and split protocol/host/port fields;
- non-serializable, process-memory reference maps for sensitive values;
- OpenAI Responses API Structured Outputs with a strict local schema and `store=False`;
- new 1Password Login item creation;
- safe recreation of an existing registered item: create new, verify, switch the local registry, then archive the old item;
- local `services.json` binding and allowlisted `audit.jsonl` records;
- fail-closed validation, replay prevention, and no automatic mutation retry.

See [BEHAVIOR_INVENTORY.md](BEHAVIOR_INVENTORY.md) for the source-and-test-backed behavior inventory.

## Security model

- Raw credential values and endpoint URLs stay in local process memory and are replaced with opaque references before the model request.
- The user's OpenAI API key is read only from `OPENAI_API_KEY`; the repository contains no key and does not provide a key-bearing example file.
- 1Password remains the credential authority. Passwords are not persisted in JSON, YAML, SQLite, the Windows registry, or Git-tracked files.
- The GUI shows a local preview and requires explicit human confirmation before mutation. HTTP routes receive a separate risk confirmation.
- Credential-bearing 1Password create payloads are passed through stdin, not command-line arguments or temporary files.
- Readback is restricted to non-secret fields and the logical service ID.
- The project has no telemetry subsystem. It does make the user-authorized OpenAI API request needed for parsing and invokes the local `op` CLI after confirmation.
- This repository contains synthetic examples only and no maintainer Emby accounts, endpoints, 1Password item IDs, vault identifiers, or API keys.

Read [SECURITY.md](SECURITY.md) before using real account data.

## Windows portable package (recommended for normal users)

After `v0.3.0` completes independent audit and is published, download
`Emby-1Password-Broker-v0.3.0-Windows-x64.zip` from GitHub Releases. Extract the
entire ZIP, open the extracted folder, and double-click
`Emby-1Password-Broker.exe`.

The portable package includes its Python runtime. It does not require a Python
installation, `pip`, administrator privileges, a registry-based installation,
or a `Program Files` deployment. It remains dependent on separately installed
1Password Desktop and 1Password CLI 2.x, and it reads `OPENAI_API_KEY` from the
application process environment without storing it.

At startup, a non-mutating status panel checks:

- 1Password CLI availability;
- usable 1Password CLI/Desktop authentication state;
- `OPENAI_API_KEY` presence;
- write access to the existing `%LOCALAPPDATA%\Emby1PasswordAI\` state path.

The Phase 1 executable is unsigned, so Windows SmartScreen or antivirus
products may show a reputation warning. See
[Windows portable package](docs/WINDOWS_PORTABLE.md) for setup, state, and
uninstall details.

## Requirements

- Windows 10 or Windows 11;
- Python 3.11 or newer, including Tkinter, for source/developer installs only;
- 1Password Desktop;
- 1Password CLI 2.x (`op`) with desktop-app CLI integration enabled;
- an existing 1Password vault named `Emby`;
- an OpenAI API key supplied by each user through the process environment.

The package uses the official `openai` Python SDK. The default model is defined in source and can be overridden for the current process with `OPENAI_MODEL`; compatibility of another model with the strict schema is the user's responsibility.

## Developer/source install

Clone or unpack the repository, then run in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Before launch, expose your own API key to the current process as `OPENAI_API_KEY` using a local secret-management method you trust. Do not place the key in this repository, a tracked file, an issue, a screenshot, or a log.

Confirm that 1Password Desktop is unlocked and its CLI integration is working, then start the GUI:

```powershell
emby-1password-ai
```

For a source-tree development launch after installing development dependencies, you can also use:

```powershell
.\scripts\dev-run.ps1
```

## Using the application

1. Paste a complete notification into the GUI. Do not paste it into a public issue or terminal log.
2. Select **Parse and preview**. Local code isolates sensitive values before the model request.
3. Review the locally rendered service name, routes, subscription values, warnings, and whether the operation is a new create or an existing-item recreation.
4. Select the confirmation action only after the preview is correct. HTTP routes and service-name conflicts require additional explicit review.
5. If an operation reports an uncertain or partial result, inspect 1Password and the local registry manually. Do not automatically retry.

Per-user state is stored only under:

```text
%LOCALAPPDATA%\Emby1PasswordAI\services.json
%LOCALAPPDATA%\Emby1PasswordAI\audit.jsonl
```

These files are intentionally ignored by Git. `services.json` contains non-secret service metadata and 1Password item bindings; `audit.jsonl` is an allowlisted operational audit. Neither belongs in a public bug report.

## Development

Install the test/build extras:

```powershell
py -3.11 -m pip install -e ".[dev]"
```

Run the complete offline suite:

```powershell
py -3.11 -m pytest -q
```

The suite uses fake OpenAI responses, in-memory adapters, temporary paths, or fake subprocess runners. It requires no OpenAI key, 1Password account, vault, biometric unlock, Emby connection, or network request.

Build source and wheel artifacts locally:

```powershell
.\scripts\build.ps1
```

Build the local Windows portable candidate with the pinned packaging extra:

```powershell
py -3.11 -m pip install -e ".[dev,windows-build]"
.\scripts\build-windows.ps1
```

Build output is local-only and ignored until a separate audit and publication
phase authorizes upload.

## Failure behavior

The application deliberately fails closed when local parsing is ambiguous, the model returns an ungrounded value, a required confirmation is missing, a CLI call times out or fails, or readback does not match.

Existing items are recreated rather than updated in place. The fixed order is:

1. create the replacement item from the current notification;
2. verify non-secret fields and the service ID;
3. atomically switch the local registry binding;
4. archive the old item with the recoverable 1Password archive operation.

The old item is not archived before the replacement is verified and registered. No branch permanently deletes an item or automatically retries an ambiguous mutation.

## Known limitations

- Windows-first GUI and operational assumptions;
- no installer or signed executable; the portable EXE is unsigned;
- no network reachability, ownership, or TLS-certificate probe for Emby routes;
- a fixed production vault name (`Emby`);
- no multi-process lock for the local registry;
- process-memory clearing is lifecycle control, not forensic memory erasure;
- real 1Password/Desktop integration remains a user-controlled acceptance step and is never exercised by CI.

## Historical evidence

The repository retains sanitized offline result notes from the v0.1-v0.2.4 development sequence for audit traceability. They are historical evidence, not commands to run and not authorization to access a real vault or account.

## License

MIT. See [LICENSE](LICENSE).
