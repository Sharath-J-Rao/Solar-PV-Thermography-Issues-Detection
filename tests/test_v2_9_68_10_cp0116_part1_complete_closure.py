"""Regression guards for v2.9.68.10 (cp0116) — HR-116 Complete Part 1 Pytest Failure Closure."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import json
import sys
import types
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from thermoai import dataset_builder as db
from thermoai.filesystem import is_link_or_reparse_point
from thermoai.ingest import AssetInspection
from thermoai.training import _safe_yaml_load


class _SimpleAffine:
    """Minimal pure-Python 2D affine matching rasterio.transform.Affine (@, *, ~)."""

    def __init__(self, a: float, b: float, c: float, d: float, e: float, f: float) -> None:
        self.a, self.b, self.c, self.d, self.e, self.f = float(a), float(b), float(c), float(d), float(e), float(f)

    def __matmul__(self, pt: tuple[float, float]) -> tuple[float, float]:
        x, y = float(pt[0]), float(pt[1])
        return (self.a * x + self.b * y + self.c, self.d * x + self.e * y + self.f)

    __mul__ = __matmul__

    def __invert__(self) -> "_SimpleAffine":
        det = self.a * self.e - self.b * self.d
        ia, ib = self.e / det, -self.b / det
        id_, ie = -self.d / det, self.a / det
        ic = -(ia * self.c + ib * self.f)
        if_ = -(id_ * self.c + ie * self.f)
        return _SimpleAffine(ia, ib, ic, id_, ie, if_)

    def __iter__(self):
        return iter((self.a, self.b, self.c, self.d, self.e, self.f))


def _ensure_yaml_and_raster_for_sandbox(stack: ExitStack, arr_by_path: dict[str, np.ndarray]) -> None:
    try:
        import yaml as _real_yaml  # noqa: F401
    except ModuleNotFoundError:
        class _DummySafeLoader:
            yaml_constructors: dict = {}

            @classmethod
            def add_constructor(cls, *_a, **_k):
                pass

        def _shim_safe_load(raw_text: str, *_a, **_k):
            tmp_doc: dict = {}
            names_map: dict[int, str] = {}
            in_names = False
            for ln in str(raw_text).splitlines():
                s = ln.rstrip()
                if not s or s.lstrip().startswith("#"):
                    continue
                if s.startswith("  ") and in_names and ":" in s:
                    k, v = s.strip().split(":", 1)
                    names_map[int(k.strip())] = json.loads(v.strip())
                    continue
                in_names = False
                if ":" in s:
                    k, v = s.split(":", 1)
                    key = k.strip()
                    val = v.strip()
                    if key == "names" and not val:
                        in_names = True
                        tmp_doc["names"] = names_map
                    elif val.startswith(("\"", "[", "{")) or val in {"true", "false", "null"}:
                        tmp_doc[key] = json.loads(val)
                    else:
                        try:
                            tmp_doc[key] = int(val)
                        except ValueError:
                            tmp_doc[key] = val
            return tmp_doc

        fake_yaml = types.ModuleType("yaml")
        fake_yaml.SafeLoader = _DummySafeLoader  # type: ignore[attr-defined]
        fake_yaml.YAMLError = ValueError  # type: ignore[attr-defined]
        fake_yaml.safe_load = _shim_safe_load  # type: ignore[attr-defined]
        fake_yaml.load = _shim_safe_load  # type: ignore[attr-defined]
        stack.enter_context(mock.patch.dict(sys.modules, {"yaml": fake_yaml}))

    try:
        import rasterio.transform as _real_rt  # noqa: F401
    except ModuleNotFoundError:
        fake_rasterio = types.ModuleType("rasterio")
        fake_rt = types.ModuleType("rasterio.transform")
        fake_rt.Affine = _SimpleAffine  # type: ignore[attr-defined]
        fake_rasterio.transform = fake_rt  # type: ignore[attr-defined]
        stack.enter_context(mock.patch.dict(sys.modules, {"rasterio": fake_rasterio, "rasterio.transform": fake_rt}))

    def _mock_inspect(path: str | Path, calculate_hash: bool = False) -> AssetInspection:
        p_res = str(Path(path).resolve())
        arr = arr_by_path[p_res]
        _, h, w = arr.shape
        return AssetInspection(
            path=p_res,
            sha256="0" * 64,
            kind="raster",
            media_type="image/tiff",
            width=w,
            height=h,
            band_count=3,
            dtypes=("uint8", "uint8", "uint8"),
            crs="EPSG:32643",
            transform=(0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0),
            nodata=None,
            calibration_state="display_only",
            adapter_name="mock",
            warnings=(),
            crs_wkt=None,
        )

    @contextmanager
    def _mock_reader(path: str | Path, info: AssetInspection):
        arr = arr_by_path[str(Path(path).resolve())]

        def _read_win(x0: int, y0: int, w: int, h: int):
            sub = arr[:, y0 : y0 + h, x0 : x0 + w]
            val = np.ones((h, w), dtype=bool)
            return sub, val

        yield _read_win, None

    stack.enter_context(mock.patch.object(db, "inspect_asset", side_effect=_mock_inspect))
    stack.enter_context(mock.patch.object(db, "_open_asset_window_reader", side_effect=_mock_reader))
    stack.enter_context(mock.patch.object(db, "_build_raster_valid_interior_mask", return_value=None))


def test_hr116_zero_filled_synthetic_single_tile_succeeds_while_black_collar_tile_is_skipped(tmp_path: Path) -> None:
    zero_tif = tmp_path / "zero_fixture.tif"
    Image.fromarray(np.zeros((512, 640, 3), dtype=np.uint8)).save(zero_tif, format="PNG")
    collar_tif = tmp_path / "with_collar.tif"
    Image.fromarray(np.zeros((512, 1280, 3), dtype=np.uint8)).save(collar_tif, format="PNG")

    collar_arr = np.zeros((3, 512, 1280), dtype=np.uint8)
    collar_arr[:, :, :640] = 140
    arr_map = {
        str(zero_tif.resolve()): np.zeros((3, 512, 640), dtype=np.uint8),
        str(collar_tif.resolve()): collar_arr,
    }

    with ExitStack() as stack:
        _ensure_yaml_and_raster_for_sandbox(stack, arr_map)

        gj_single = tmp_path / "single.geojson"
        gj_single.write_text(
            json.dumps({
                "type": "FeatureCollection",
                "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
                "features": [{
                    "type": "Feature",
                    "properties": {"class_name": "hotspot"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[
                            [500005.0, 1434995.0],
                            [500010.0, 1434995.0],
                            [500010.0, 1434990.0],
                            [500005.0, 1434990.0],
                            [500005.0, 1434995.0],
                        ]],
                    },
                }],
            }),
            encoding="utf-8",
        )
        res_zero = db.build_dataset_from_geojson(
            zero_tif, gj_single, tmp_path / "out_zero", tile_width=640, tile_height=512, module_type="crystalline_silicon"
        )
        assert res_zero["tiles_written"] == 1
        assert res_zero["label_instances_written"] == 1
        parsed_yaml = _safe_yaml_load(Path(res_zero["data_yaml"]))
        assert parsed_yaml["nc"] == 41

        gj_two = tmp_path / "two.geojson"
        gj_two.write_text(
            json.dumps({
                "type": "FeatureCollection",
                "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"class_name": "hotspot"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[500005.0, 1434995.0], [500010.0, 1434995.0], [500010.0, 1434990.0], [500005.0, 1434990.0], [500005.0, 1434995.0]]],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {"class_name": "hotspot"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[500040.0, 1434995.0], [500045.0, 1434995.0], [500045.0, 1434990.0], [500040.0, 1434990.0], [500040.0, 1434995.0]]],
                        },
                    },
                ],
            }),
            encoding="utf-8",
        )
        res_collar = db.build_dataset_from_geojson(
            collar_tif, gj_two, tmp_path / "out_collar", tile_width=640, tile_height=512, overlap=0.0, module_type="crystalline_silicon"
        )
        assert res_collar["tiles_written"] == 1


def test_hr116_win_junction_fallback_installer_docs_and_mutex_namespace(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    if str(repo / "tests") not in sys.path:
        sys.path.insert(0, str(repo / "tests"))
    from _symlink_helper import plant_link_or_win_junction

    tgt = tmp_path / "real_target.txt"
    tgt.write_text("ok", encoding="utf-8")
    lnk = tmp_path / "test_link.txt"
    plant_link_or_win_junction(lnk, tgt)
    assert is_link_or_reparse_point(lnk) is True

    win_err = OSError(22, "A required privilege is not held by the client")
    win_err.winerror = 1314
    called_junction: list[tuple[str, str]] = []
    fake_winapi = type("_FakeWinApi", (), {"CreateJunction": staticmethod(lambda src_d, dst_l: called_junction.append((src_d, dst_l)))})
    lnk2 = tmp_path / "fallback_junc.txt"
    with (
        mock.patch.object(Path, "symlink_to", side_effect=win_err),
        mock.patch("_symlink_helper._is_windows_host", return_value=True),
        mock.patch.dict(sys.modules, {"_winapi": fake_winapi}),
    ):
        plant_link_or_win_junction(lnk2, tgt)
    assert len(called_junction) == 1
    assert called_junction[0][1] == str(lnk2)

    ias = (repo / "Install_Application_Source.ps1").read_text(encoding="utf-8")
    assert "'docs'" not in ias
    assert (repo / "docs" / "CANONICAL_DOCS_INDEX.md").is_file()
    assert (repo / "docs" / "TASK3_RAW_PANEL_GRID_PLAN.md").is_file()

    ril = (repo / "Run_Installer_Locked.ps1").read_text(encoding="utf-8")
    assert "SOLARPV_MUTEX_NAMESPACE" in ril
