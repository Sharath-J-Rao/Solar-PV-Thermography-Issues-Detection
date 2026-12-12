# Security Policy

## Supported versions

Only the latest release on `main` (currently **v2.1.10.27**) receives security fixes.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private reporting: *Security → Report a vulnerability* on this repository. Include the version, steps to reproduce and impact. Expect an initial response within a few days.

## Scope notes

The API is designed to bind to `127.0.0.1` only. Exposing it on a network is unsupported. Imagery, datasets and model weights are user data and are not included in backups by design.
