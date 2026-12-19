import json
from pathlib import Path
import pytest
from thermoai.config import load_class_map, ConfigError
ROOT = Path(__file__).parents[1]


def test_canonical_solar_pv_taxonomy_loads():
    cmap = load_class_map(ROOT / 'config' / 'classes.json')
    assert len(cmap.class_by_id) == 41
    assert len(cmap.model_by_index) == 41
    assert cmap.model_class(0)['name'] == 'table'
    assert cmap.model_class(0)['class_id'] == 100
    assert cmap.model_class(40)['class_id'] == 325
    assert json.loads((ROOT / 'config' / 'classes.json').read_text())['compatibility']['legacy_four_class_checkpoints'] == 'unsupported'
    assert len(cmap.hash) == 64


def test_invalid_duplicate_or_noncontiguous_class_index_rejected(tmp_path):
    data = json.loads((ROOT / 'config' / 'classes.json').read_text())
    data['classes'][1]['model_index'] = 0
    p = tmp_path / 'bad.json'; p.write_text(json.dumps(data))
    with pytest.raises(ConfigError, match='Duplicate'):
        load_class_map(p)


def test_taxonomy_with_wrong_count_rejected(tmp_path):
    data = json.loads((ROOT / 'config' / 'classes.json').read_text())
    data['classes'].pop()
    p = tmp_path / 'bad.json'; p.write_text(json.dumps(data))
    with pytest.raises(ConfigError, match='expected 41'):
        load_class_map(p)


def test_yolo26_square_input_and_nms_free_default():
    from thermoai.yolo26_obb import YOLO26OBBConfig

    config = YOLO26OBBConfig()
    assert config.imgsz == (1024, 1024)
    assert config.nms_free is True
    assert config.max_det == 1000
    assert config.rect is False


def test_class_map_loader_reuses_cached_parse_and_invalidates_on_file_change(tmp_path):
    source = ROOT / "config" / "classes.json"
    target = tmp_path / "classes.json"
    target.write_bytes(source.read_bytes())
    (tmp_path / "classes_v1.json").write_bytes(source.with_name("classes_v1.json").read_bytes())
    first = load_class_map(target)
    second = load_class_map(target)
    assert first is second
    data = json.loads(target.read_text(encoding="utf-8"))
    data["schema_version"] = "3.1.1"
    target.write_text(json.dumps(data), encoding="utf-8")
    third = load_class_map(target)
    assert third.schema_version == "3.1.1"
    assert third is not first


def test_canonical_cache_revalidates_when_archived_taxonomy_changes(tmp_path):
    source = ROOT / "config"
    target = tmp_path / "classes.json"
    archive = tmp_path / "classes_v1.json"
    target.write_bytes((source / "classes.json").read_bytes())
    archive.write_bytes((source / "classes_v1.json").read_bytes())
    load_class_map(target)
    data = json.loads(archive.read_text(encoding="utf-8"))
    data["classes"][0]["display_name"] += " changed"
    archive.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ConfigError, match="preserve all legacy"):
        load_class_map(target)
