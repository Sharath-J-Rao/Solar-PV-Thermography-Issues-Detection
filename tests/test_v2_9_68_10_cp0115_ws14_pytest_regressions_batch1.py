"""Regression guards for v2.9.68.10 (cp0115) — HR-115 WS14 Pytest Failure Batch 1 Closure."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from PIL import Image

from thermoai.inference import registration_worker_count
from thermoai.store import SQLiteStore
from thermoai.vlm_service import build_multiview_vlm_composite_jpeg


def test_hr115_registration_worker_bounds_and_sqlite_busy_timeout_30s(tmp_path: Path) -> None:
    assert registration_worker_count(0, None) == 0
    assert registration_worker_count(1, None) == 1
    assert registration_worker_count(8, None) == 2
    assert registration_worker_count(8, 20) == 4
    assert registration_worker_count(8, True) == 1

    store = SQLiteStore(tmp_path / "bt_check.sqlite3")
    assert store.busy_timeout_ms >= 30000


def test_hr115_zero_cpu_sync_in_loss_vlm_strip_408_and_review_setpage_order(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    fs_src = (repo / "thermoai" / "folder_supervision.py").read_text(encoding="utf-8")
    loss_blk = fs_src[fs_src.index("class FolderMaskedOBBLoss("):fs_src.index("class FolderMaskedE2ELoss(")]
    assert ".cpu()" not in loss_blk
    assert ".item()" not in loss_blk

    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    rev_block = html.split("function ReviewPage(", 1)[1][:10000]
    assert rev_block.index("const [page, setPage]") < rev_block.index("[activeJobId, activeRunId, assetPath]")

    raw1 = tmp_path / "r1.jpg"
    raw2 = tmp_path / "r2.jpg"
    Image.new("RGB", (160, 120), (90, 90, 90)).save(raw1, format="JPEG")
    Image.new("RGB", (160, 120), (110, 110, 110)).save(raw2, format="JPEG")
    ortho_buf = BytesIO()
    Image.new("RGB", (200, 200), (80, 100, 120)).save(ortho_buf, format="JPEG")
    comp = build_multiview_vlm_composite_jpeg(
        ortho_buf.getvalue(),
        [
            {"image_path": str(raw1), "marker_px": [80, 60]},
            {"image_path": str(raw2), "marker_px": [75, 55]},
        ],
    )
    assert comp is not None
    with Image.open(BytesIO(comp)) as im:
        assert im.size[0] >= 500
        assert im.size[1] == 384 + 24 + 22
