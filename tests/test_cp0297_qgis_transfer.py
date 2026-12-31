
"""CP0297: link-only QGIS transfer, parallel asset preparation and redacted timing."""
from threading import Barrier
from types import SimpleNamespace
from thermoai.routes import qgis_plugin as qgis


def test_cp0297_qgis_pair_downloads_concurrently(tmp_path, monkeypatch):
    barrier = Barrier(2, timeout=3)
    received = {}
    def fake(url, *, label, dest_root):
        received[label] = url
        barrier.wait()
        return str(tmp_path / ("ortho.tif" if label == "orthomosaic" else "raw.zip"))
    monkeypatch.setattr(qgis, "_download_plugin_remote_https_source", fake)
    ortho = "https://example.com/ortho.tif?token=temporary"
    raw = "https://example.com/images.zip?token=temporary"
    request = qgis.PluginDetectRequest(mode="orthomosaic_with_raw_fallback", asset_path=ortho,
                                       raw_folder_path=raw, require_paired_inputs=True)
    result, context, reused = qgis._resolve_and_validate_qgis_detect_request(
        request, app_home=tmp_path, store=SimpleNamespace(), allowed_root=None)
    assert received == {"orthomosaic": ortho, "images_zip": raw}
    assert result.asset_path == str(tmp_path / "ortho.tif")
    assert result.raw_folder_path == str(tmp_path / "raw.zip")
    assert context["paired_inputs"] is True and reused is None


def test_cp0297_qgis_transfer_records_no_signed_url(tmp_path, monkeypatch):
    target = tmp_path / "private_filename.tif"
    target.write_bytes(b"II*\x00")
    monkeypatch.setattr(qgis, "_download_plugin_remote_https_source_impl", lambda *a, **k: (str(target), False))
    assert qgis._download_plugin_remote_https_source("https://example.com/file?secret=credential", label="orthomosaic", dest_root=tmp_path) == str(target)
    events = list(qgis._plugin_transfer_events)
    assert events[-2]["status"] == "received"
    assert events[-1]["status"] == "completed" and events[-1]["bytes"] == 4
    assert "credential" not in str(events) and "private_filename" not in str(events)

