import math
import numpy as np
from thermoai.module_box_normalization import normalize_module_boxes

def _asset(rows):
    return {"coordinate_space":"georeferenced", "width":1000, "height":1000,
            "transform":[.05,0,500000,0,-.05,3000000], "crs":"EPSG:32643", "detections":rows}

def _row(x, y, cls=1, small=False):
    w,h = (5,7) if small else (22,46)
    return {"class_index":cls,"confidence":.96,"polygon":[[x,y],[x+w,y+2],[x+w-1,y+h],[x-1,y+h-1]]}

def test_rectify_skew_expand_small_and_preserve_string():
    rows = [_row(100,100), _row(130,100), _row(160,100), _row(200,100,small=True), _row(250,100,5)]
    before = [r["polygon"] for r in rows]
    result = normalize_module_boxes([_asset(rows)], [{"width_m":1.1,"height_m":2.3}])
    assert result["dimension_matched"] == 4
    assert rows[4]["polygon"] == before[4]
    for row in rows[:4]:
        p=np.array(row["polygon"])
        e=np.roll(p,-1,axis=0)-p
        assert abs(np.dot(e[0],e[1])) < 1e-8
        assert np.allclose(e[0],-e[2])
    assert np.allclose(sorted(np.linalg.norm(np.roll(np.array(rows[0]["polygon"]),-1,axis=0)-rows[0]["polygon"],axis=1)),[22,22,46,46])
    assert np.allclose(sorted(np.linalg.norm(np.roll(np.array(rows[3]["polygon"]),-1,axis=0)-rows[3]["polygon"],axis=1)), [22,22,46,46])
    assert rows[0]["module_box_original_polygon"] == before[0]

def test_learn_consistent_size_without_user_dimensions():
    rows=[_row(100+i*30,100,3) for i in range(6)]
    assert normalize_module_boxes([_asset(rows)])["dimension_matched"] == 6

def test_bounds_and_raw_preserved():
    row=_row(0,0)
    asset=_asset([row])
    original=row["polygon"]
    assert normalize_module_boxes([asset])["rectified"] == 0
    asset["coordinate_space"]="pixel"
    assert normalize_module_boxes([asset])["rectified"] == 0
    assert row["polygon"] == original
