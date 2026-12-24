"""Regression tests for paginated review, native-resolution XYZ raster viewing, chunked uploads, and queue UI."""

from __future__ import annotations

from thermoai.ui import render_ui_html


def test_detect_review_ui_uses_server_pages_and_streams_exports() -> None:
    html = render_ui_html()

    assert "/api/v1/runs/" in html
    assert "/detections/page" in html
    assert "fetchAllRunDetections" in html
    assert "function exportReview(" in html
    assert "export-geojson" in html
    assert "!a.detail_only" in html


def test_native_tile_viewer_includes_xyz_pyramid_pan_zoom_and_svg_overlay() -> None:
    html = render_ui_html()

    assert "function useNativeXyzTiles(" in html
    assert "function NativeTileModal(" in html
    assert "/tiles/info?" in html
    assert "/coordinates?" in html
    assert "geometricPrecision" in html
    assert "Thermal Contrast Stretch" in html


def test_selected_detection_displays_technology_specific_pdf_guidance() -> None:
    html = render_ui_html()
    assert "/api/v1/defect-guidance" in html
    assert "crystalline_silicon" in html
    assert "thin_film" in html


def test_tile_profiles_start_with_saved_settings_default_before_api_load() -> None:
    html = render_ui_html()
    assert "1024x1024" in html
    assert "640x512" in html
    assert "1280x1024" in html
    assert "GENERAL?.TileProfile" in html


def test_hosted_resumable_folder_upload_uses_bounded_chunk_streams() -> None:
    html = render_ui_html()
    assert "function ChunkedUploadButton(" in html
    assert "/api/v1/uploads/chunked" in html


def test_hosted_detection_queue_dashboard_shows_safe_live_status() -> None:
    html = render_ui_html()
    assert "/api/v1/queue/accelerator" in html
    assert "gpuQueueSummary" in html
    assert "cancelDetection" in html
