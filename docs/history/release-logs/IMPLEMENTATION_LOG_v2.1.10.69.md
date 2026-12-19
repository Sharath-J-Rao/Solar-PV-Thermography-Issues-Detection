# Implementation log — v2.1.10.69

## Change

Moved FastAPI/Starlette imports from module scope into the normal `create_app(..., worker_mode=False)` path. In `worker_mode=True`, only lightweight stand-ins are created for route-declaration defaults and unused response/exception names. The `HeadlessWorkerHost` already discards route/middleware decorators, so none of those placeholders are used to serve requests.

## Rationale

The isolated inference worker did not create a FastAPI instance or register HTTP routes, but importing `thermoai.api` still loaded FastAPI and Starlette. That left the supposedly headless child coupled to the ASGI framework and its package installation.

## Result

The inference worker can initialize the current headless execution composition with FastAPI and Starlette imports blocked. Desktop/hosted API creation continues to use real framework classes. The API module still owns execution closure composition; extraction of those closures remains a later increment.

## Changed source files

- `thermoai/api.py`
- `pyproject.toml`
- `thermoai/__init__.py`
- Active launcher version markers updated to `2.1.10.69`.

No test-suite files were edited.
