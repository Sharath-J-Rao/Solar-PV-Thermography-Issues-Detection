# Implementation log — v2.1.10.61.1.3

## Hosted request streaming audit

1. Identified that hosted path-validation middleware buffered all mutating request bodies, including binary upload payloads.
2. Limited middleware body parsing to JSON media types (`application/json` and `+json`).
3. Preserved query path validation and recursive validation of JSON path-like fields.
4. Kept binary GeoTIFF chunk and raw image attachment bodies on their `Request.stream()` disk-spooling paths.
5. Added a regression that fails on any `Request.body()` call for the binary chunk PUT route.

No existing test cases were modified.
