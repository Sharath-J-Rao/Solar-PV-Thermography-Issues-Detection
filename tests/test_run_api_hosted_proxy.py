from __future__ import annotations

import pytest

from run_api import _trusted_proxy_ips


def test_proxy_trust_defaults_to_loopback_only(monkeypatch):
    monkeypatch.delenv("SOLARPV_TRUSTED_PROXY_IPS", raising=False)
    assert _trusted_proxy_ips() == "127.0.0.1/32,::1/128"


def test_proxy_trust_accepts_explicit_ipv4_and_ipv6_networks():
    assert _trusted_proxy_ips("172.19.0.0/16,2001:db8::/32,172.19.0.1") == "172.19.0.0/16,2001:db8::/32"


def test_proxy_trust_empty_disables_forwarded_headers():
    assert _trusted_proxy_ips("") == ""
    assert _trusted_proxy_ips("   ") == ""


@pytest.mark.parametrize("value", ["*", "0.0.0.0/0", "localhost", "172.18.0.1,", ",172.18.0.1"])
def test_proxy_trust_rejects_wildcards_and_non_ip_entries(value):
    with pytest.raises(RuntimeError, match="SOLARPV_TRUSTED_PROXY_IPS|Invalid trusted proxy"):
        _trusted_proxy_ips(value)
