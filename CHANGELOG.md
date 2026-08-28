# Changelog

All notable project changes will be documented in this file.

## Unreleased

### Repository

- Prepared a sanitized public GitHub repository layout.
- Added offline Windows CI.
- Added public documentation and security guidance.
- Preserved v0.2.4 core behavior.
- Replaced private-looking test aliases and identifiers with explicit synthetic fixtures.

## 0.3.1 - 2026-08-28

### Changed

- Reworked the Tkinter/ttk desktop UI into a Chinese-first three-step flow: paste, review, and confirm.
- Added a restrained dark visual system, compact readiness indicators, grouped preview cards, and clearer primary actions.
- Kept usernames and credentials masked in the visual preview and retained the existing HTTP, service-identity, and recreate confirmations.
- Added Windows DPI-aware startup behavior and responsive minimum-window sizing.
- Updated the Windows portable candidate name and user documentation for v0.3.1.

### Validation

- Added focused checks for Chinese startup labels, primary action wording, v0.3.1 labeling, unchanged dangerous confirmations, and API-key value non-rendering.
- Preserved the v0.3.0 security workflow, adapters, registry, audit, secret-reference, URL-policy, and route-candidate implementation files unchanged.

## 0.3.0

### Added

- Portable Windows distribution that does not require a separate Python installation.
- Startup checks for 1Password CLI availability, usable CLI integration, `OPENAI_API_KEY`, and the local state directory.
- Pinned PyInstaller onedir packaging configuration and a release-ready Windows x64 ZIP layout.
- Portable Windows setup, state-compatibility, uninstall, and unsigned-executable guidance.
- Third-party redistribution notices for the bundled Windows runtime and dependencies.

### Changed

- Preserved `%LOCALAPPDATA%\Emby1PasswordAI\` as the runtime state location.
- Kept startup checks non-mutating and retained the v0.2.4 preview and confirmation workflow.

## 0.2.4 - 2026-08-22

### Changed

- Added deterministic local parsing for one unambiguous protocol/host/optional-port block.
- Kept the synthesized endpoint and its raw components out of the model payload.
- Added a conservative first-line service-name fallback after stronger local candidates.

This entry records the existing product version. Repository preparation is not a new product release.
