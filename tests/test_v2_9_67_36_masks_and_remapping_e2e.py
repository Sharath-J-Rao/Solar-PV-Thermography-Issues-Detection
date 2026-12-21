"""End-to-end regression guards for v2.9.67.65: Supervision masks & Stage-1 technology class remapping across Make Data, Grayscale Mirror, Annotation Export, Training/Replay, and Single/Batch Detection."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from PIL import Image

from thermoai.annotation import ExportRequest, FolderExportRequest, FolderImageLabelsIn, LabelIn, export_dataset, export_folder_dataset
from thermoai.config import canonical_class_taxonomy, load_class_map
from thermoai.grayscale_dataset import create_grayscale_dataset_mirror
from thermoai.inference import InferenceConfig, consolidate_detections_for_module_type
from thermoai.module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES
from thermoai.obb import OBBDetection
from thermoai.supervision import validate_manifest_payload
from thermoai.training import _known_absent_indices, folder_supervision_group_id, prepare_virtual_dataset, update_replay_bank, collect_replay_bank_yamls


def test_poly_and_thin_film_detection_consolidation_and_pass2_config() -> None:
    cmap = load_class_map()
    idx_by_name = cmap.model_index_by_name
    box = ((10.0, 10.0), (30.0, 10.0), (30.0, 30.0), (10.0, 30.0))

    raw_dets = [
        OBBDetection(polygon=box, confidence=0.8, class_index=idx_by_name["dirt"]),
        OBBDetection(polygon=box, confidence=0.8, class_index=idx_by_name["single_cell_hotspot"]),
        OBBDetection(polygon=box, confidence=0.9, class_index=idx_by_name["cell_failure"]),
        OBBDetection(polygon=box, confidence=0.7, class_index=idx_by_name["potential_induced_degradation"]),
        OBBDetection(polygon=box, confidence=0.7, class_index=idx_by_name["coldspot"]),
    ]
    poly_out = consolidate_detections_for_module_type(raw_dets, cmap, "crystalline_silicon", consolidate=True)
    assert [d.class_index for d in poly_out] == [
        idx_by_name["hotspot"],
        idx_by_name["hotspot"],
        idx_by_name["potential_induced_degradation"],
        idx_by_name["coldspot"],
    ]

    tf_in = [
        OBBDetection(polygon=box, confidence=0.8, class_index=idx_by_name["dirt"]),
        OBBDetection(polygon=box, confidence=0.8, class_index=idx_by_name["full_interior_cell_hot"]),
        OBBDetection(polygon=box, confidence=0.9, class_index=idx_by_name["hotspot"]),
        OBBDetection(polygon=box, confidence=0.9, class_index=idx_by_name["diode_failure"]),
        OBBDetection(polygon=box, confidence=0.7, class_index=idx_by_name["coldspot"]),
    ]
    tf_out = consolidate_detections_for_module_type(tf_in, cmap, "thin_film", consolidate=True)
    assert [d.class_index for d in tf_out] == [
        idx_by_name["cell_failure"],
        idx_by_name["cell_failure"],
        idx_by_name["coldspot"],
    ]

    cfg_tf = InferenceConfig(module_type="thin_film")
    assert cfg_tf.module_type == "thin_film"


def test_annotation_single_and_folder_exports_remap_labels_and_align_supervision_masks(tmp_path: Path) -> None:
    tax = canonical_class_taxonomy()
    cmap = load_class_map()
    canonical_names = [cmap.model_by_index[i]["name"] for i in sorted(cmap.model_by_index)]
    dirt_cid = int(cmap.model_by_index[cmap.model_index_by_name["dirt"]]["class_id"])
    hotspot_idx = int(cmap.model_index_by_name["hotspot"])
    tf_cell_hot_cid = int(cmap.model_by_index[cmap.model_index_by_name["full_interior_cell_hot"]]["class_id"])
    cell_failure_idx = int(cmap.model_index_by_name["cell_failure"])

    img_p = tmp_path / "src_panel.png"
    # Distinct left and right tiles keep the train/validation leakage guard active.
    image = Image.new("RGB", (1024, 512), (90, 60, 40))
    image.paste((95, 65, 45), (512, 0, 1024, 512))
    image.save(img_p)

    out_single = tmp_path / "single_out" / "poly"
    res_s = export_dataset(
        ExportRequest(
            asset_path=str(img_p),
            out_dir=str(out_single),
            tile_width=512,
            tile_height=512,
            overlap=0.0,
            labels=[
                LabelIn(class_id=dirt_cid, points=[[40, 40], [120, 40], [120, 120], [40, 120]]),
                LabelIn(class_id=dirt_cid, points=[[600, 40], [700, 40], [700, 120], [600, 120]]),
            ],
            known_active_classes=[cmap.model_index_by_name["dirt"]],
            module_type="crystalline_silicon",
            consolidate_classes=True,
        ),
        tax,
    )
    lbl_s = Path(res_s["dataset_dir"]) / "labels"
    txt_files = sorted(lbl_s.glob("*.txt"))
    assert len(txt_files) == 2
    assert all(tf.read_text(encoding="utf-8").strip().split()[0] == str(hotspot_idx) for tf in txt_files)
    yaml_s_path = Path(res_s["dataset_dir"]) / "data.yaml"
    yaml_s = yaml_s_path.read_text(encoding="utf-8")
    assert f"known_active_classes: [{hotspot_idx}]" in yaml_s
    assert '"dirt"' in yaml_s and "remapped_absent_classes:" in yaml_s

    src_folder = tmp_path / "raw_folder"
    src_folder.mkdir()
    f_img1 = src_folder / "frame_01.png"
    f_img2 = src_folder / "frame_02.png"
    Image.new("RGB", (512, 512), (100, 80, 50)).save(f_img1)
    Image.new("RGB", (512, 512), (110, 85, 55)).save(f_img2)
    out_folder = tmp_path / "single_out" / "thin_film"
    res_f = export_folder_dataset(
        FolderExportRequest(
            folder_path=str(src_folder),
            out_dir=str(out_folder),
            module_type="thin_film",
            consolidate_classes=True,
            items=[
                FolderImageLabelsIn(
                    image_path=str(f_img1),
                    labels=[LabelIn(class_id=tf_cell_hot_cid, points=[[50, 50], [150, 50], [150, 150], [50, 150]])],
                ),
                FolderImageLabelsIn(
                    image_path=str(f_img2),
                    labels=[LabelIn(class_id=tf_cell_hot_cid, points=[[60, 60], [160, 60], [160, 160], [60, 160]])],
                ),
            ],
        ),
        tax,
    )
    lbl_f = sorted((Path(res_f["dataset_dir"]) / "labels").glob("*.txt"))
    assert len(lbl_f) == 2
    assert all(lf.read_text(encoding="utf-8").strip().split()[0] == str(cell_failure_idx) for lf in lbl_f)
    yaml_f_path = Path(res_f["dataset_dir"]) / "data.yaml"
    yaml_f = yaml_f_path.read_text(encoding="utf-8")
    assert 'module_type: "thin_film"' in yaml_f
    assert "remapped_absent_classes:" in yaml_f and '"full_interior_cell_hot"' in yaml_f

    # Validate _known_absent_indices & supervision manifest schema without requiring PyYAML
    poly_absent = _known_absent_indices(
        {
            "known_absent_classes": sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES["crystalline_silicon"]),
            "remapped_absent_classes": ["dirt", "vegetation", "single_cell_hotspot"],
        },
        canonical_names,
        yaml_s_path,
    )
    assert hotspot_idx not in poly_absent
    assert cmap.model_index_by_name["dirt"] in poly_absent
    assert cmap.model_index_by_name["cell_failure"] in poly_absent
    poly_active = sorted({hotspot_idx} | set(poly_absent))
    grp_id = folder_supervision_group_id("crystalline_silicon", poly_active, poly_absent)
    validated_mf = validate_manifest_payload(
        {
            "schema_version": "1.0.0",
            "class_count": 41,
            "classes": canonical_names,
            "group_masks": {grp_id: poly_active},
            "group_absent_masks": {grp_id: poly_absent},
            "group_negative_weights": {grp_id: 1.0},
            "group_class_names": {grp_id: [canonical_names[i] for i in poly_active]},
            "group_module_types": {grp_id: "crystalline_silicon"},
            "image_groups": {str(txt_files[0]): grp_id},
        },
        expected_names=canonical_names,
    )
    assert validated_mf["group_absent_masks"][grp_id] == poly_absent

    if importlib.util.find_spec("yaml") is not None:
        prep = prepare_virtual_dataset(tmp_path / "single_out", tmp_path / "cache_ds", validation_fraction=0.5, split_strategy="image")
        sup = json.loads(Path(prep["supervision_manifest"]).read_text(encoding="utf-8"))
        assert len(sup["group_masks"]) == 2
        update_replay_bank(tmp_path / "replay_bank", Path(prep["data_yaml"]))
        r_yamls = collect_replay_bank_yamls(tmp_path / "replay_bank", tmp_path / "replay_out", canonical_names)
        assert len(r_yamls) >= 1


def test_grayscale_mirror_consolidation_rewrites_both_labels_and_yaml_masks(tmp_path: Path) -> None:
    cmap = load_class_map()
    dirt_idx = cmap.model_index_by_name["dirt"]
    hotspot_idx = cmap.model_index_by_name["hotspot"]

    src_ds = tmp_path / "unremapped_poly_dataset"
    (src_ds / "images").mkdir(parents=True)
    (src_ds / "labels").mkdir(parents=True)
    Image.new("RGB", (256, 256), (200, 100, 50)).save(src_ds / "images" / "t1.png")
    (src_ds / "labels" / "t1.txt").write_text(f"{dirt_idx} 0.1 0.1 0.3 0.1 0.3 0.3 0.1 0.3\n", encoding="utf-8")
    names_lines = "\n".join(f"  {i}: {json.dumps(cmap.model_by_index[i]['name'])}" for i in sorted(cmap.model_by_index))
    (src_ds / "data.yaml").write_text(
        f"path: .\ntrain: images\nval: images\nnc: 41\nnames:\n{names_lines}\nknown_active_classes: [{dirt_idx}]\n",
        encoding="utf-8",
    )

    mirror_parent = tmp_path / "gray scale" / "poly"
    m_res = create_grayscale_dataset_mirror(src_ds, mirror_parent, consolidate_module_type="crystalline_silicon")
    m_dir = Path(m_res["dataset_dir"])
    lbl_text = (m_dir / "labels" / "t1_gray.txt").read_text(encoding="utf-8").strip()
    assert lbl_text.split()[0] == str(hotspot_idx)
    y_text = (m_dir / "data.yaml").read_text(encoding="utf-8")
    assert 'module_type: "crystalline_silicon"' in y_text
    assert f"known_active_classes: [{hotspot_idx}]" in y_text
    assert "remapped_absent_classes:" in y_text and '"dirt"' in y_text
    assert "is_grayscale_mirror: true" in y_text
