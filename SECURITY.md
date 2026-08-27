# Security Policy

## Supported state

This repository is a pre-public-release snapshot of v0.2.4. Security fixes will be documented in [CHANGELOG.md](CHANGELOG.md); no long-term supported-version policy has been announced yet.

## Reporting a vulnerability

Do not put real Emby credentials, endpoint URLs, invitation links, OpenAI API keys, 1Password item IDs, vault/account identifiers, CLI output, local runtime files, or screenshots in a public issue.

No public security email address has been designated. If private reporting is unavailable, open a minimal public issue that contains no sensitive data and asks the maintainers for a private reporting channel. Use only a sanitized reproducer built with reserved domains such as `emby.example.invalid`.

If you suspect a credential was exposed:

1. rotate the Emby password and security code;
2. revoke and replace the affected OpenAI API key;
3. review the relevant 1Password item and active sessions;
4. remove exposed screenshots, logs, or artifacts where possible;
5. report the software issue with synthetic data only.

## Credential and privacy boundaries

- Secrets and endpoint URLs are isolated locally before any model request.
- Opaque references, sanitized text, route labels, and non-secret service metadata may be sent to the configured OpenAI model.
- `OPENAI_API_KEY` is read from the process environment and is not written by the application.
- Credential-bearing 1Password create JSON is held in memory and sent through stdin.
- 1Password is the credential store; the application does not persist passwords in its local registry or audit log.
- Mutation requires a local preview and explicit confirmation. Insecure HTTP routes require their own confirmation.
- CI and offline tests use fakes and must never use a real OpenAI key, 1Password session, vault, or Emby endpoint.

## Local files

The application uses `%LOCALAPPDATA%\Emby1PasswordAI\services.json` and `audit.jsonl`. They are per-user runtime state, are ignored by Git, and should be treated as private even though the audit format excludes credentials.

Do not attach these files to issues. Create a synthetic reproduction in a temporary directory instead.

## Operational cautions

- Never automatically retry an uncertain `op item create` or archive result.
- Inspect 1Password and the local registry before recovery from a partial recreate.
- Do not run the historical manual probe against a real item unless a separate review and authorization explicitly requires it.
- The application does not protect against a malicious process already controlling the same Windows session.
- Clearing Python references is not guaranteed physical memory erasure.
