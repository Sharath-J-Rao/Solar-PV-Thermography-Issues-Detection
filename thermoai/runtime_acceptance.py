"""Manual application, ASGI, hosted-folder-upload and optional Docker acceptance.

This is an operator-invoked smoke check, not part of the pytest suite. It creates
only temporary application data and never modifies the user's production database.
"""
from __future__ import annotations

import hashlib
import logging
from contextlib import ExitStack
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def _check(checks: list[dict[str, Any]], name: str, passed: bool | None, detail: str) -> None:
    """Append a stable machine-readable acceptance result."""
    status = "passed" if passed is True else "failed" if passed is False else "skipped"
    checks.append({"name": name, "status": status, "detail": detail})


def _close_temporary_app_logs(temporary_root: Path) -> None:
    """Close app-owned log handles before Windows removes temporary acceptance data."""
    logger = logging.getLogger()
    for handler in list(logger.handlers):
        filename = getattr(handler, "_solarpv_log_path", None)
        if filename is None:
            continue
        try:
            Path(filename).relative_to(temporary_root)
        except ValueError:
            continue
        logger.removeHandler(handler)
        handler.close()


def _hosted_asgi_acceptance(app_root: Path, app_home: Path) -> list[dict[str, Any]]:
    """Construct the real hosted FastAPI app and exercise its HTTP middleware/routes."""
    checks: list[dict[str, Any]] = []
    try:
        from unittest.mock import patch
        from fastapi import Request
        from fastapi.testclient import TestClient
        from .api import create_app
    except Exception as exc:
        _check(checks, "asgi_test_dependencies", False, f"Install the required runtime acceptance dependency (httpx): {type(exc).__name__}: {exc}")
        return checks

    try:
        with tempfile.TemporaryDirectory(prefix="solarpv-runtime-", dir=str(app_home)) as temporary, ExitStack() as cleanup:
            temporary_root = Path(temporary)
            # ExitStack closes the process-global file handlers before TemporaryDirectory cleanup.
            cleanup.callback(_close_temporary_app_logs, temporary_root)
            test_home = temporary_root / "home"
            data_root = temporary_root / "data"
            (test_home / "data").mkdir(parents=True)
            data_root.mkdir(parents=True)
            database = test_home / "data" / "runtime-acceptance.sqlite3"
            token = secrets.token_urlsafe(48)
            environment = {
                "SOLARPV_HOME": str(test_home),
                "SOLARPV_DATA_ROOT": str(data_root),
                "SOLARPV_DEPLOY_MODE": "hosted",
                "SOLARPV_API_TOKEN": token,
                "SOLARPV_ALLOWED_HOSTS": "testserver,localhost,127.0.0.1",
                "SOLARPV_TRUSTED_PROXY_IPS": "127.0.0.1,::1",
            }
            with patch.dict(os.environ, environment):
                app = create_app(database, recover_jobs=False)

                async def echo_json(request: Request) -> dict[str, Any]:
                    """Echo a JSON body after the production security middleware reads it."""
                    return await request.json()

                # Request is imported lazily inside this function to keep the
                # worker/headless import path free of FastAPI and Starlette.
                # Resolve the postponed annotation before FastAPI inspects it.
                echo_json.__annotations__["request"] = Request
                app.add_api_route("/api/v1/__runtime_acceptance/echo", echo_json, methods=["POST"])
                seen: dict[tuple[str, str], str] = {}
                duplicates: list[str] = []
                for route in app.routes:
                    route_path = getattr(route, "path", None)
                    methods = getattr(route, "methods", None) or set()
                    for method in methods - {"HEAD", "OPTIONS"}:
                        key = (str(method).upper(), str(route_path))
                        if key in seen:
                            duplicates.append(f"{key[0]} {key[1]} ({seen[key]} and {getattr(route, 'name', '?')})")
                        else:
                            seen[key] = str(getattr(route, "name", "?"))
                _check(checks, "fastapi_route_table", not duplicates,
                       "No duplicate method/path registrations." if not duplicates else "; ".join(duplicates))

                try:
                    schema = app.openapi()
                    operation_ids = [
                        operation.get("operationId")
                        for path_item in schema.get("paths", {}).values()
                        for operation in path_item.values()
                        if isinstance(operation, dict) and operation.get("operationId")
                    ]
                    duplicate_ids = sorted({item for item in operation_ids if operation_ids.count(item) > 1})
                    _check(checks, "fastapi_openapi_generation", not duplicate_ids,
                           "OpenAPI schema generated with unique operation IDs." if not duplicate_ids
                           else "Duplicate operation IDs: " + ", ".join(duplicate_ids))
                except Exception as exc:
                    _check(checks, "fastapi_openapi_generation", False, f"{type(exc).__name__}: {exc}")

                try:
                    from .onnx_detector import ONNXDetector
                    cpu_budget = ONNXDetector._container_cpu_limit()
                    if sys.platform.startswith("linux"):
                        _check(checks, "linux_cgroup_cpu_budget", isinstance(cpu_budget, int) and cpu_budget >= 1,
                               f"Detected ONNX CPU thread budget: {cpu_budget!r}.")
                    else:
                        _check(checks, "linux_cgroup_cpu_budget", None,
                               f"Not a Linux host ({sys.platform}); cgroup quota check is Linux-only.")
                except Exception as exc:
                    _check(checks, "linux_cgroup_cpu_budget", False, f"{type(exc).__name__}: {exc}")

                try:
                    from .routes.chunked_uploads import _session_lock
                    lock_root = data_root / "lock-acceptance"
                    lock_root.mkdir()
                    lock_id = uuid.uuid4().hex
                    lock_session = lock_root / lock_id
                    lock_session.mkdir()
                    with _session_lock(lock_session, lock_id):
                        lock_ok = lock_session.is_dir()
                    _check(checks, "native_upload_file_lock", lock_ok,
                           f"Session file lock acquired and released using {os.name} locking.")
                except Exception as exc:
                    _check(checks, "native_upload_file_lock", False, f"{type(exc).__name__}: {exc}")

                headers = {"Authorization": f"Bearer {token}"}
                with TestClient(app, base_url="http://testserver") as client:
                    inside_path = str(data_root / "body-replay-probe.txt")
                    replay = client.post(
                        "/api/v1/__runtime_acceptance/echo",
                        json={"path": inside_path, "marker": "body-replay-ok"},
                        headers=headers,
                    )
                    replay_ok = replay.status_code == 200 and replay.json().get("marker") == "body-replay-ok"
                    _check(checks, "asgi_json_body_replay", replay_ok,
                           f"HTTP {replay.status_code}; middleware-consumed JSON was " +
                           ("replayed to the endpoint." if replay_ok else "not replayed correctly."))

                    escaped = client.post(
                        "/api/v1/__runtime_acceptance/echo",
                        json={"path": str(temporary_root / "outside-data-root.txt")},
                        headers=headers,
                    )
                    _check(checks, "hosted_absolute_path_jail", escaped.status_code == 403,
                           f"Outside-root absolute path returned HTTP {escaped.status_code}; expected 403.")

                    def upload(relative_path: str, payload: bytes) -> tuple[int, dict[str, Any]]:
                        """Run one real chunked-upload session and return its completion result."""
                        filename = relative_path.rsplit("/", 1)[-1]
                        start = client.post(
                            "/api/v1/uploads/chunked",
                            json={
                                "filename": filename,
                                "relative_path": relative_path,
                                "total_size": len(payload),
                                "sha256": hashlib.sha256(payload).hexdigest(),
                                "chunk_size": 256 * 1024,
                                "convert_to_cog": False,
                            },
                            headers=headers,
                        )
                        if start.status_code != 200:
                            return start.status_code, start.json()
                        session = start.json()
                        upload_id = session["upload_id"]
                        chunk = client.put(
                            f"/api/v1/uploads/chunked/{upload_id}/0",
                            content=payload,
                            headers={**headers, "Content-Type": "application/octet-stream"},
                        )
                        if chunk.status_code != 200:
                            return chunk.status_code, chunk.json()
                        completed = client.post(
                            f"/api/v1/uploads/chunked/{upload_id}/complete",
                            json={},
                            headers=headers,
                        )
                        return completed.status_code, completed.json()

                    pos_payload = b"camera_id,x,y,z\nCAM-001,1.0,2.0,3.0\n"
                    pos_status, pos_result = upload("Site01/BlockA/camera.pos", pos_payload)
                    pos_path = Path(str(pos_result.get("original_path") or ""))
                    pos_ok = (
                        pos_status == 200 and pos_path.is_file()
                        and pos_path.read_bytes() == pos_payload
                        and pos_result.get("relative_path") == "Site01/BlockA/camera.pos"
                    )
                    _check(checks, "hosted_pos_folder_upload", pos_ok,
                           f"HTTP {pos_status}; relative path, original filename and bytes " +
                           ("were preserved." if pos_ok else "were not preserved."))

                    csv_payload = b"camera,fx,fy\nCAM-001,1000,1000\n"
                    csv_status, csv_result = upload("Site01/BlockA/calibration.csv", csv_payload)
                    csv_path = Path(str(csv_result.get("original_path") or ""))
                    csv_ok = (
                        csv_status == 200 and csv_path.is_file()
                        and csv_path.read_bytes() == csv_payload
                        and csv_result.get("folder_path") == pos_result.get("folder_path")
                    )
                    _check(checks, "hosted_folder_grouping", csv_ok,
                           f"HTTP {csv_status}; POS and calibration files share the same server folder." if csv_ok
                           else f"HTTP {csv_status}; folder grouping or filename preservation failed.")

                    traversal_status, traversal = client.post(
                        "/api/v1/uploads/chunked",
                        json={
                            "filename": "escape.pos", "relative_path": "../escape.pos",
                            "total_size": 1, "sha256": hashlib.sha256(b"x").hexdigest(),
                            "chunk_size": 256 * 1024,
                        },
                        headers=headers,
                    ).status_code, {}
                    _check(checks, "folder_upload_path_traversal", traversal_status == 422,
                           f"Traversal path returned HTTP {traversal_status}; expected 422.")

                    retry_status, retry_result = upload("Site01/BlockA/camera.pos", pos_payload)
                    retry_ok = retry_status == 200 and retry_result.get("original_path") == pos_result.get("original_path")
                    _check(checks, "folder_upload_idempotent_retry", retry_ok,
                           f"Same-content retry returned HTTP {retry_status} and did not overwrite the original.")

                    conflict_status, _ = upload("Site01/BlockA/camera.pos", b"different-camera-payload\n")
                    _check(checks, "folder_upload_no_overwrite", conflict_status == 409,
                           f"Different-content collision returned HTTP {conflict_status}; expected 409.")

                    folder_root = str(pos_result.get("folder_path") or "")
                    browse = client.get("/api/v1/hosted/files", params={"path": str(Path(folder_root) / "BlockA")}, headers=headers)
                    names = {entry.get("name") for entry in browse.json().get("entries", [])} if browse.status_code == 200 else set()
                    browse_ok = browse.status_code == 200 and {"camera.pos", "calibration.csv"} <= names
                    _check(checks, "hosted_folder_browser_listing", browse_ok,
                           f"HTTP {browse.status_code}; uploaded relative files are " +
                           ("visible in the hosted folder picker." if browse_ok else "not visible in the hosted folder picker."))
    except Exception as exc:
        _check(checks, "hosted_application_runtime", False, f"{type(exc).__name__}: {exc}")
    return checks


def _docker_acceptance(app_root: Path) -> dict[str, Any]:
    """Build and run the production Dockerfile with a named volume and non-root user."""
    docker = shutil.which("docker")
    if not docker:
        return {"status": "warning", "detail": "Docker CLI is not installed in this execution environment; Docker runtime acceptance was not executed."}

    image = f"solarpv-runtime-acceptance:{os.getpid()}"
    container = f"solarpv-runtime-acceptance-{os.getpid()}"
    volume = f"solarpv-runtime-data-{os.getpid()}"
    token = secrets.token_urlsafe(48)
    env = os.environ.copy()
    env.update({
        "SOLARPV_API_TOKEN": token,
        "SOLARPV_ALLOWED_HOSTS": "127.0.0.1,localhost",
        "SOLARPV_TRUSTED_PROXY_IPS": "127.0.0.1,::1",
    })
    details: list[str] = []

    def run(command: list[str], timeout: int = 1800) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, cwd=app_root, env=env, capture_output=True, text=True,
                              timeout=timeout, check=False)

    try:
        build = run([
            docker, "build", "-t", image,
            "--build-arg", "SOLARPV_EXTRAS=raster,image,inference,mcp,vector", ".",
        ])
        if build.returncode:
            return {"status": "failed", "detail": "Docker build failed: " + (build.stderr or build.stdout)[-5000:]}
        details.append("Docker image build succeeded.")
        created = run([docker, "volume", "create", volume], timeout=60)
        if created.returncode:
            return {"status": "failed", "detail": "Could not create the named data volume: " + created.stderr[-2000:]}
        started = run([
            docker, "run", "-d", "--name", container, "-p", "127.0.0.1::8000",
            "--mount", f"type=volume,src={volume},dst=/data",
            "-e", "SOLARPV_DEPLOY_MODE=hosted", "-e", "SOLARPV_HOME=/data",
            "-e", "SOLARPV_DATA_ROOT=/data", "-e", "PORT=8000",
            "-e", f"SOLARPV_API_TOKEN={token}",
            "-e", "SOLARPV_ALLOWED_HOSTS=127.0.0.1,localhost",
            "-e", "SOLARPV_TRUSTED_PROXY_IPS=127.0.0.1,::1", image,
        ], timeout=120)
        if started.returncode:
            return {"status": "failed", "detail": "Docker container failed to start: " + started.stderr[-3000:]}
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def wait_healthy() -> bool:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                try:
                    # Docker may allocate a different ephemeral host port after restart.
                    port_result = run([docker, "port", container, "8000/tcp"], timeout=30)
                    if port_result.returncode or not port_result.stdout.strip():
                        time.sleep(2)
                        continue
                    port = int(port_result.stdout.strip().splitlines()[0].rsplit(":", 1)[-1])
                    with opener.open(f"http://127.0.0.1:{port}/api/v1/healthz", timeout=3) as response:
                        if response.status == 200 and json.loads(response.read().decode("utf-8")).get("status") == "ok":
                            return True
                except (OSError, ValueError, urllib.error.URLError, TimeoutError):
                    time.sleep(2)
            return False

        if not wait_healthy():
            logs = run([docker, "logs", container], timeout=30)
            return {"status": "failed", "detail": "Docker health endpoint did not become ready. " + logs.stdout[-4000:] + logs.stderr[-2000:]}
        details.append("Hosted container health endpoint returned status=ok.")
        uid = run([docker, "exec", container, "id", "-u"], timeout=30)
        if uid.returncode or uid.stdout.strip() != "10001":
            return {"status": "failed", "detail": "Container is not running as the expected non-root UID 10001."}
        marker = ".runtime-volume-persistence-check"
        writable = run([docker, "exec", container, "sh", "-c", f"printf ok > /data/{marker}"], timeout=30)
        if writable.returncode:
            return {"status": "failed", "detail": "Non-root container cannot write to the mounted /data volume: " + writable.stderr[-2000:]}
        restarted = run([docker, "restart", container], timeout=60)
        if restarted.returncode or not wait_healthy():
            logs = run([docker, "logs", container], timeout=30)
            return {"status": "failed", "detail": "Container did not recover after restart: " + restarted.stderr[-2000:] + logs.stdout[-4000:] + logs.stderr[-2000:]}
        persisted = run([docker, "exec", container, "test", "-f", f"/data/{marker}"], timeout=30)
        if persisted.returncode:
            return {"status": "failed", "detail": "Named /data volume did not preserve the write across container restart."}
        details.append("Non-root UID 10001 can write to the named volume; data survives container restart.")
        return {"status": "passed", "detail": " ".join(details)}
    except subprocess.TimeoutExpired as exc:
        return {"status": "failed", "detail": f"Docker command timed out: {exc.cmd}"}
    except Exception as exc:
        return {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
    finally:
        subprocess.run([docker, "rm", "-f", container], capture_output=True, text=True, check=False)
        subprocess.run([docker, "volume", "rm", "-f", volume], capture_output=True, text=True, check=False)
        subprocess.run([docker, "image", "rm", "-f", image], capture_output=True, text=True, check=False)


def run_runtime_acceptance(app_root: str | Path, app_home: str | Path, *, docker: bool = False) -> dict[str, Any]:
    """Run live route-table, ASGI, upload, and optional container smoke acceptance."""
    root = Path(app_root).expanduser().resolve(strict=True)
    home = Path(app_home).expanduser().resolve(strict=True)
    checks = _hosted_asgi_acceptance(root, home)
    if docker:
        docker_result = _docker_acceptance(root)
        checks.append({"name": "docker_build_runtime_volume", **docker_result})
    required_failures = sum(item["status"] == "failed" for item in checks)
    warnings = sum(item["status"] == "warning" for item in checks)
    return {
        "status": "failed" if required_failures else "passed" if not warnings else "partial",
        "required_failures": required_failures,
        "warnings": warnings,
        "checks": checks,
    }
