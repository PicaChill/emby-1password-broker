# Windows portable package

The v0.3.1 Windows package is a portable, self-contained application folder.
It includes the Python runtime needed by Emby 1Password Broker, so a separate
Python installation and `pip install` are not required.

Third-party license texts for the bundled runtime and Python dependencies are
provided in `THIRD_PARTY_NOTICES.txt` beside the executable.

## Start

1. Obtain `Emby-1Password-Broker-v0.3.1-Windows-x64.zip` from the authorized release source after v0.3.1 is published.
2. Extract the entire ZIP to a normal user-writable folder.
3. Open the extracted folder and double-click `Emby-1Password-Broker.exe`.

Do not run the executable from inside the ZIP. Administrator privileges,
system-wide installation, and registry changes are not required.

## External requirements

The portable package does not bundle or automatically install:

- 1Password Desktop;
- 1Password CLI 2.x (`op`);
- an OpenAI API key.

Unlock 1Password Desktop, enable its CLI integration, and sign in before using
the mutation workflow. The startup panel checks `op` availability and runs the
non-mutating `op whoami --format json` readiness command. It never creates,
updates, archives, or reads an Emby item during startup.

The application reads `OPENAI_API_KEY` only from its process environment. Use a
trusted local secret-management method to provide it when launching the app.
The application does not save the key in plaintext JSON, the registry,
`services.json`, `audit.jsonl`, or its package directory.

## Local state and upgrades

The portable build preserves the v0.2.4 state location:

```text
%LOCALAPPDATA%\Emby1PasswordAI\
```

`services.json` and `audit.jsonl` remain external to the application folder.
Replacing the extracted application folder does not migrate, rename, or delete
that state.

## Uninstall

Remove the extracted application folder. The local state directory remains so
that an uninstall cannot silently destroy service bindings or audit history.
Remove that state separately only when you deliberately intend to erase it.

## Windows warnings

The Phase 1 executable is unsigned. Windows SmartScreen or antivirus products
may show a reputation warning for a newly published executable. This project
does not claim that warnings or false positives will never occur. Code signing
is outside Phase 1.
