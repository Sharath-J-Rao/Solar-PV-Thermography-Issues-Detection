# Implementation log — v2.1.10.61.1.7

## Finding — reaper thread could outlive ASGI lifespan

The previous lifespan hook set `worker_reaper_stop` but did not join `worker_reaper_thread`. Because the reaper is a daemon thread, ASGI shutdown could complete while the reaper was still inside a store/database operation. That leaves a small race with process teardown and SQLite shutdown.

## Resolution

`thermoai/api.py` now sets the stop event and joins the reaper thread for a bounded four-second grace period. The join is only attempted when the state contains a live `threading.Thread`. If the thread remains alive after the timeout, the app logs a warning and proceeds; shutdown remains bounded. Persistent inference-channel cleanup then runs as before, with process-reference clearing in `finally`.

## Tests

`tests/test_api_lifespan.py` now captures the live reaper thread and asserts it is no longer alive once the TestClient lifespan exits, both for normal channel shutdown and for a channel-stop exception. No existing tests were removed or weakened.
