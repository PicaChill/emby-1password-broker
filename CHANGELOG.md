# Changelog

All notable project changes will be documented in this file.

## Unreleased

### Repository

- Prepared a sanitized public GitHub repository layout.
- Added offline Windows CI.
- Added public documentation and security guidance.
- Preserved v0.2.4 core behavior.
- Replaced private-looking test aliases and identifiers with explicit synthetic fixtures.

## 0.2.4 - 2026-08-22

### Changed

- Added deterministic local parsing for one unambiguous protocol/host/optional-port block.
- Kept the synthesized endpoint and its raw components out of the model payload.
- Added a conservative first-line service-name fallback after stronger local candidates.

This entry records the existing product version. Repository preparation is not a new product release.
