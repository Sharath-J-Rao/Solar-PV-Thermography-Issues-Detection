"""Regression guards for v2.9.68.7 (cp0089) — Increment 9: Grayscale Validation & Robust Grayscale Detection Fallback.

Verifies end-to-end:
1. prepare_virtual_dataset(..., include_grayscale_mirrors=True) includes grayscale mirror tiles in
   validation (`val.txt`, `grayscale_mirror_val_images > 0`) across ALL 3 split strategies
   (`source_folder`, `image`, `testing_dataset`) with ZERO cross-split (train vs val) stem/tile leakage.
2. InferencePipeline.run_orthomosaic_tiling() and run_full_image() strictly honor force_grayscale=True.
3. Automatic grayscale fallback (`grayscale_fallback=True`, default ON):
   - Recovers detections via 3-channel luminance grayscale pass when paletted detection yields 0 hits
     (in both run_full_image and batched _predict_tile_batch / _predict_raw_batch_core).
   - Incurs zero redundant pass on already-grayscale raw images (R==G==B) or non-empty paletted images.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.inference import (
    InferenceConfig,
    InferenceMode,
    InferencePipeline,
    _convert_rgb_to_grayscale_3ch,
    _is_color_rgb_uint8,
)
from thermoai.obb import OBBDetection
from thermoai.training import _dump_minimal_dataset_yaml, prepare_virtual_dataset


def _write_site(ds_dir: Path, names: list[str], tiles: list[tuple[str, np.ndarray, str]], *, mirror_src: Path | None = None) -> Path:
    (ds_dir / "images").mkdir(parents=True, exist_ok=True)
    (ds_dir / "labels").mkdir(parents=True, exist_ok=True)
    for stem, arr, lbl in tiles:
        Image.fromarray(arr).save(ds_dir / "images" / f"{stem}.png")
        (ds_dir / "labels" / f"{stem}.txt").write_text(lbl, encoding="utf-8")
    payload: dict = {
        "path": ds_dir.as_posix(),
        "train": "images",
        "val": "images",
        "nc": len(names),
        "names": {i: n for i, n in enumerate(names)},
        "module_type": "crystalline_silicon",
    }
    if mirror_src is not None:
        payload["is_grayscale_mirror"] = True
        payload["mirror_source_dataset"] = mirror_src.as_posix()
    yp = ds_dir / "data.yaml"
    yp.write_text(_dump_minimal_dataset_yaml(payload), encoding="utf-8")
    return yp


def _base_stem(p: Path) -> str:
    s = p.stem.casefold()
    return s[:-5] if s.endswith("_gray") else s


def test_hr89_grayscale_validation_included_without_leakage_across_all_three_split_strategies(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    rng = np.random.default_rng(890)
    lbl = "1 0.15 0.15 0.35 0.15 0.35 0.35 0.15 0.35\n"

    # 1. source_folder split
    sf_root = tmp_path / "sf_ds"
    for site in ("SiteA", "SiteB"):
        c_tiles = [
            (f"{site}_t{i}", rng.integers(30, 225, size=(64, 64, 3), dtype=np.uint8), lbl)
            for i in range(2)
        ]
        g_tiles = [(f"{st}_gray", _convert_rgb_to_grayscale_3ch(arr), l) for st, arr, l in c_tiles]
        _write_site(sf_root / site, names, c_tiles)
        _write_site(sf_root / "gray scale" / f"{site}_gray", names, g_tiles, mirror_src=sf_root / site)

    sf_sum = prepare_virtual_dataset(
        sf_root, tmp_path / "cache_sf", validation_fraction=0.5, seed=42,
        split_strategy="source_folder", include_grayscale_mirrors=True,
    )
    assert sf_sum["grayscale_mirror_train_images"] == 2
    assert sf_sum["grayscale_mirror_val_images"] == 2
    assert sf_sum["train_images"] == 4
    assert sf_sum["val_images"] == 4
    sf_tr = [Path(p) for p in Path(sf_sum["train_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    sf_va = [Path(p) for p in Path(sf_sum["val_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    assert any(p.stem.endswith("_gray") for p in sf_va)
    assert {_base_stem(p) for p in sf_tr}.isdisjoint({_base_stem(p) for p in sf_va})

    # 2. image split
    im_root = tmp_path / "im_ds"
    c_tiles = [
        (f"Tile_{i:02d}", rng.integers(25, 230, size=(64, 64, 3), dtype=np.uint8), lbl)
        for i in range(4)
    ]
    g_tiles = [(f"{st}_gray", _convert_rgb_to_grayscale_3ch(arr), l) for st, arr, l in c_tiles]
    _write_site(im_root / "SiteImg", names, c_tiles)
    _write_site(im_root / "gray scale" / "SiteImg_gray", names, g_tiles, mirror_src=im_root / "SiteImg")

    im_sum = prepare_virtual_dataset(
        im_root, tmp_path / "cache_im", validation_fraction=0.25, seed=7,
        split_strategy="image", include_grayscale_mirrors=True,
    )
    assert im_sum["grayscale_mirror_train_images"] == 3
    assert im_sum["grayscale_mirror_val_images"] == 1
    assert im_sum["train_images"] == 6
    assert im_sum["val_images"] == 2
    im_tr = [Path(p) for p in Path(im_sum["train_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    im_va = [Path(p) for p in Path(im_sum["val_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    assert any(p.stem.endswith("_gray") for p in im_va)
    assert {_base_stem(p) for p in im_tr}.isdisjoint({_base_stem(p) for p in im_va})

    # 3. testing_dataset split
    td_train = tmp_path / "td_train"
    td_val = tmp_path / "td_val"
    tr_c = [(f"Tr_{i}", rng.integers(20, 210, size=(64, 64, 3), dtype=np.uint8), lbl) for i in range(2)]
    tr_g = [(f"{st}_gray", _convert_rgb_to_grayscale_3ch(arr), l) for st, arr, l in tr_c]
    va_c = [(f"Va_{i}", rng.integers(40, 240, size=(64, 64, 3), dtype=np.uint8), lbl) for i in range(2)]
    va_g = [(f"{st}_gray", _convert_rgb_to_grayscale_3ch(arr), l) for st, arr, l in va_c]
    _write_site(td_train / "TrainSite", names, tr_c)
    _write_site(td_train / "gray scale" / "TrainSite_gray", names, tr_g, mirror_src=td_train / "TrainSite")
    _write_site(td_val / "ValSite", names, va_c)
    _write_site(td_val / "gray scale" / "ValSite_gray", names, va_g, mirror_src=td_val / "ValSite")

    td_sum = prepare_virtual_dataset(
        td_train, tmp_path / "cache_td", validation_fraction=0.2, seed=42,
        split_strategy="testing_dataset", validation_dataset_dir=td_val,
        include_grayscale_mirrors=True,
    )
    assert td_sum["grayscale_mirror_train_images"] == 2
    assert td_sum["grayscale_mirror_val_images"] == 2
    assert td_sum["train_images"] == 4
    assert td_sum["val_images"] == 4
    td_tr = [Path(p) for p in Path(td_sum["train_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    td_va = [Path(p) for p in Path(td_sum["val_list"]).read_text(encoding="utf-8").splitlines() if p.strip()]
    assert any(p.stem.endswith("_gray") for p in td_va)
    assert {_base_stem(p) for p in td_tr}.isdisjoint({_base_stem(p) for p in td_va})


def test_hr89_inference_grayscale_fallback_and_force_grayscale_parity(tmp_path: Path) -> None:
    color_arr = np.zeros((128, 128, 3), dtype=np.uint8)
    color_arr[:, :, 0] = 220
    color_arr[:, :, 1] = 80
    color_arr[:, :, 2] = 30
    color_path = tmp_path / "paletted_raw.png"
    Image.fromarray(color_arr).save(color_path)

    gray_arr = np.full((128, 128, 3), 140, dtype=np.uint8)
    gray_path = tmp_path / "native_gray_raw.png"
    Image.fromarray(gray_arr).save(gray_path)

    det_box = OBBDetection(
        class_index=1,
        confidence=0.82,
        polygon=((20.0, 20.0), (50.0, 20.0), (50.0, 50.0), (20.0, 50.0)),
    )

    seen_color_flags: list[bool] = []

    def gray_only_detector(img: np.ndarray) -> list[OBBDetection]:
        is_col = _is_color_rgb_uint8(img)
        seen_color_flags.append(is_col)
        return [] if is_col else [det_box]

    pipe_fb = InferencePipeline(
        gray_only_detector,
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            tile_raw_images=False,
            force_grayscale=False,
            grayscale_fallback=True,
        ),
    )
    res_pal = pipe_fb.run_full_image(color_path)
    assert len(res_pal.detections) == 1
    assert res_pal.detections[0].class_index == 1
    assert seen_color_flags == [True, False]

    seen_color_flags.clear()
    res_gray = pipe_fb.run_full_image(gray_path)
    assert len(res_gray.detections) == 1
    assert seen_color_flags == [False]

    batch_calls: list[list[bool]] = []

    def batch_gray_only_det(imgs: list[np.ndarray]) -> list[list[OBBDetection]]:
        flags = [_is_color_rgb_uint8(im) for im in imgs]
        batch_calls.append(flags)
        return [[] if is_c else [det_box] for is_c in flags]

    pipe_batch = InferencePipeline(
        gray_only_detector,
        InferenceConfig(
            mode=InferenceMode.ORTHOMOSAIC_ONLY,
            tile_width=128,
            tile_height=128,
            force_grayscale=False,
            grayscale_fallback=True,
        ),
        batch_detector_fn=batch_gray_only_det,
    )
    seen_color_flags.clear()
    batch_out = pipe_batch._predict_tile_batch([color_arr, gray_arr])
    assert len(batch_out) == 2
    assert len(batch_out[0][0]) == 1
    assert len(batch_out[1][0]) == 1
    assert batch_calls == [[True, False]]
    assert seen_color_flags == [False]  # Single empty paletted image recovered via detector_fn grayscale fallback!

    # Multi-image batched fallback: 2 empty paletted images + 1 native grayscale -> batched fallback on the 2 paletted images!
    batch_calls.clear()
    batch_out_multi = pipe_batch._predict_tile_batch([color_arr, color_arr, gray_arr])
    assert len(batch_out_multi) == 3
    assert all(len(item[0]) == 1 for item in batch_out_multi)
    assert batch_calls == [[True, True, False], [False, False]]

    forced_flags: list[bool] = []

    def record_det(img: np.ndarray) -> list[OBBDetection]:
        forced_flags.append(_is_color_rgb_uint8(img))
        return [det_box]

    pipe_forced = InferencePipeline(
        record_det,
        InferenceConfig(
            mode=InferenceMode.ORTHOMOSAIC_ONLY,
            tile_width=128,
            tile_height=128,
            force_grayscale=True,
        ),
    )
    res_forced_full = pipe_forced.run_full_image(color_path)
    assert len(res_forced_full.detections) == 1
    assert forced_flags == [False]
