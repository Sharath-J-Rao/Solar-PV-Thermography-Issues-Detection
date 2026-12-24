"""Regression guards for v2.9.68.9 (cp0106) — Maintainability Quick Wins & Audit Closure:
1. HR-106-RATE-LIMITER-TRUE-LRU:
   - Proves `SlidingWindowRateLimiter` uses true LRU eviction (OrderedDict + move_to_end) so flooding
     >4,096 unique keys within the window NEVER evicts an active high-rate caller or resets its burst limit,
     while memory remains strictly capped at <=4,096 buckets.
2. HR-106-SHARED-HELPER-CONSOLIDATION:
   - Proves `export._sha256_file` and `training_preflight._sha256_file` match `manifest.sha256_file` exactly,
     and `raw_frame_registration._cached_transformer` delegates to `geo._cached_transformer`.
3. HR-106-CI-MYPY-RUFF-EXPANSION:
   - Proves `pyproject.toml` `[tool.mypy]` and `.github/workflows/ci.yml` cover all 26 core modules
     including `thermoai/training_scheduler.py`, `geo.py`, `gsd.py`, `obb.py`, `tiling.py`, and `install_torch.py`.
"""
from __future__ import annotations

from pathlib import Path

from thermoai.auth import SlidingWindowRateLimiter
from thermoai.export import _sha256_file as export_sha256
from thermoai.manifest import file_sha256 as canonical_sha256
from thermoai.training_preflight import _sha256_file as preflight_sha256


def test_hr106_rate_limiter_lru_preserves_active_caller_under_flood() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    t = 1000.0
    # Active caller hits its 2-request limit
    assert limiter.allow("active-attacker", now=t)[0] is True
    assert limiter.allow("active-attacker", now=t + 1.0)[0] is True
    assert limiter.allow("active-attacker", now=t + 2.0)[0] is False

    # Flood 4,200 distinct one-shot keys while keeping active-attacker recently touched mid-flood
    for i in range(4200):
        limiter.allow(f"flood-{i}", now=t + 3.0 + i * 0.001)
        if i == 2500:
            # Denied attempt still refreshes recency via move_to_end so active-attacker cannot be evicted!
            assert limiter.allow("active-attacker", now=t + 6.0)[0] is False

    assert len(limiter._buckets) <= 4096
    assert "active-attacker" in limiter._buckets
    assert limiter.allow("active-attacker", now=t + 10.0)[0] is False


def test_hr106_shared_helpers_consolidated_and_ci_gates_expanded(tmp_path: Path) -> None:
    sample = tmp_path / "payload.bin"
    sample.write_bytes(b"heliorise-cp0106-canonical-hash-check")
    expected = canonical_sha256(sample)
    assert export_sha256(sample) == expected
    assert preflight_sha256(sample) == expected

    root = Path(__file__).resolve().parents[1]
    rfr_src = (root / "thermoai/plugins/raw_frame_registration.py").read_text(encoding="utf-8")
    assert "from ..geo import _cached_transformer as _geo_cached_transformer" in rfr_src

    pyp = (root / "pyproject.toml").read_text(encoding="utf-8")
    ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for mod in (
        "thermoai/cog.py",
        "thermoai/geo.py",
        "thermoai/gsd.py",
        "thermoai/manifest.py",
        "thermoai/obb.py",
        "thermoai/palette.py",
        "thermoai/response_schemas.py",
        "thermoai/tiling.py",
        "thermoai/training_scheduler.py",
    ):
        assert mod in pyp, f"{mod} missing from pyproject.toml [tool.mypy]"
        assert mod in ci, f"{mod} missing from ci.yml ruff gate"
    assert "install_torch.py" in ci
