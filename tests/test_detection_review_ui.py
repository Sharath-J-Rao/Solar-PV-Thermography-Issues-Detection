"""Regression tests for paginated review and native-resolution raster viewing."""

from __future__ import annotations

from thermoai.ui import render_ui_html


def test_detect_review_ui_uses_server_pages_and_streams_exports() -> None:
    html = render_ui_html()

    assert "/api/v1/runs/" in html
    assert "/detections/page?" in html
    assert "fetchAllRunDetectionsForAsset" in html
    assert "async function exportReview(fmt)" in html
    assert "async function exportGeoJSON()" in html
    assert "D.assets.filter(item => !item.detail_only)" in html
    assert "asset.detections || []" not in html


def test_native_tile_viewer_includes_pan_zoom_and_editable_obb_overlay() -> None:
    html = render_ui_html()

    assert 'id="nativeTileDialog"' in html
    assert html.index('id="nativeTileDialog"') < html.index('<script>')
    assert 'id="nativeTileCanvas"' in html
    assert "openNativeTileViewer()" in html
    assert "loadNextNativeOverlayPage()" in html
    assert "/tiles/info?" in html
    assert "ntScreenToSource" in html
    assert "Drag an OBB: move it" in html
    assert "Detection OBB moved and saved in source-pixel coordinates." in html


def test_selected_detection_displays_technology_specific_pdf_guidance():
    html = render_ui_html()
    assert 'id="defectGuidance"' in html
    assert "refreshDefectGuidance(d)" in html
    assert "/api/v1/defect-guidance?" in html
    assert "This is not an automated diagnosis or class remapping." in html
    assert "D.moduleType || $('moduleType').value" in html
    assert "Reference PDF pages" in html

def test_tile_profiles_start_with_saved_settings_default_before_api_load() -> None:
    html = render_ui_html()
    assert '<select id="mdTileProfile"><option value="640x512">640' in html
    assert '<select id="tileProfile"><option value="512x640">640' in html
    assert '<select id="tileProfileA" onchange="onProfile()"><option value="640x512">640' in html
    assert html.count('value="1024x1024" selected') >= 3
    assert "$('tileProfileA').value = SET.GENERAL.TileProfile" in html


def test_hosted_resumable_folder_upload_uses_bounded_chunk_streams() -> None:
    html = render_ui_html()
    assert "let session = null, firstStatus = null;" in html
    assert "let offset = firstStatus ? firstStatus.next_offset : 0;" in html
    assert "const pendingChunks = [];" in html
    assert "Math.min(3,pendingChunks.length)" in html
    assert "await Promise.all(" in html
    assert "if (firstError) throw firstError;" in html
    assert "signal:uploadAbort.signal" in html


def test_hosted_detection_queue_dashboard_shows_safe_live_status() -> None:
    """Queue display consumes the authenticated summary without exposing request data."""
    html = render_ui_html()
    assert 'id="gpuQueueSummary"' in html
    assert 'id="gpuQueueJobs"' in html
    assert 'id="gpuQueuePanel"' in html
    assert "async function refreshGpuQueue(" in html
    assert "/api/v1/queue/accelerator?limit=100" in html
    assert "if (curTab() === 'detection' || D.running)" in html
    assert "entry.textContent =" in html
    assert "target.replaceChildren()" in html
    assert "queue_position" in html
    assert 'id="btnCancelDetection"' in html
