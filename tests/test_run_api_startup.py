from __future__ import annotations

import socket

import run_api


def test_bind_loopback_uses_preferred_port_when_available():
    sock, port = run_api._bind_loopback_socket(0)
    try:
        assert sock.getsockname()[0] == run_api.HOST
        assert port == sock.getsockname()[1]
        assert port > 0
    finally:
        sock.close()


def test_bind_loopback_falls_back_when_preferred_port_is_occupied():
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    occupied.bind((run_api.HOST, 0))
    occupied.listen(1)
    preferred = occupied.getsockname()[1]
    selected, port = run_api._bind_loopback_socket(preferred)
    try:
        assert port != preferred
        assert selected.getsockname()[0] == run_api.HOST
    finally:
        selected.close()
        occupied.close()


def test_existing_instance_probe_requires_solarpv_health_contract(monkeypatch):
    class FakeResponse:
        status = 200
        headers = {"Content-Type": "text/html; charset=utf-8"}

        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit=-1):
            return self.payload

    class FakeOpener:
        def __init__(self, payload):
            self.payload = payload

        def open(self, request, timeout=0):
            if request.full_url.endswith("/api/v1/health"):
                return FakeResponse(self.payload)
            return FakeResponse(b"<html></html>")

    good = b'{"status":"ok","profile":"solar_pv_qc_full_taxonomy_v2","class_count":41,"storage":"sqlite"}'
    monkeypatch.setattr(run_api.urllib.request, "build_opener", lambda *_args: FakeOpener(good))
    assert run_api._probe_existing_instance(8765) == "http://127.0.0.1:8765/"

    bad = b'{"status":"ok","profile":"other","class_count":1,"storage":"sqlite"}'
    monkeypatch.setattr(run_api.urllib.request, "build_opener", lambda *_args: FakeOpener(bad))
    assert run_api._probe_existing_instance(8765) is None


def test_hosted_socket_binds_all_interfaces_and_closes_cleanly():
    sock = run_api._bind_hosted_socket(0)
    try:
        assert sock.getsockname()[0] == "0.0.0.0"
        assert sock.getsockname()[1] > 0
    finally:
        sock.close()


def test_hosted_socket_fails_instead_of_falling_back_to_another_port():
    import pytest
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    occupied.bind(("0.0.0.0", 0))
    occupied.listen(1)
    port = occupied.getsockname()[1]
    try:
        with pytest.raises(RuntimeError, match="refusing to start on a different port"):
            run_api._bind_hosted_socket(port)
    finally:
        occupied.close()
