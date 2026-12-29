"""Load and validate the one canonical Solar PV thermal class taxonomy."""
from __future__ import annotations
import logging
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from typing import Any


from .bundle_paths import resolve_bundled_path

DEFAULT_CLASSES_PATH = resolve_bundled_path("config", "classes.json")


class ConfigError(ValueError):
    """Raised when canonical configuration is missing, malformed, or inconsistent."""


def normalize_dataset_class_names(
    value: Any,
    *,
    source: str = "dataset YAML",
    declared_count: Any = None,
) -> list[str]:
    """Normalize and validate dataset class names from list or indexed-map form.

    This is the shared parsing boundary used by training preparation and the
    lightweight API supervision validator.  It deliberately does not impose the
    application's canonical class taxonomy; callers apply that policy separately.
    """
    if isinstance(value, dict):
        indexed: list[tuple[int, str]] = []
        try:
            for raw_index, raw_name in value.items():
                if isinstance(raw_index, bool):
                    raise ValueError("boolean class indices are invalid")
                if isinstance(raw_index, int):
                    index = raw_index
                elif isinstance(raw_index, str) and raw_index.strip().lstrip("+").isdigit():
                    index = int(raw_index.strip())
                else:
                    raise ValueError(f"invalid class index {raw_index!r}")
                indexed.append((index, str(raw_name).strip()))
            indexed.sort(key=lambda item: item[0])
            indices = [index for index, _ in indexed]
            if indices != list(range(len(indexed))):
                raise ValueError("class indices are not contiguous from zero")
            names = [name for _, name in indexed]
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{source} has invalid class names mapping: {exc}") from exc
    elif isinstance(value, (list, tuple)):
        names = [str(name).strip() for name in value]
    else:
        raise ConfigError(f"{source} must contain class names as a list or numeric-key mapping")

    if not names or any(not name for name in names) or len(set(names)) != len(names):
        raise ConfigError(f"{source} class names must be non-empty, unique and ordered")
    if declared_count is not None:
        if isinstance(declared_count, bool):
            raise ConfigError(f"{source} declares an invalid class count: {declared_count!r}")
        try:
            count = int(declared_count)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{source} declares an invalid class count: {declared_count!r}") from exc
        if count != len(names):
            raise ConfigError(f"{source} declares nc={declared_count}, but contains {len(names)} class names")
    return names


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def stable_hash(value: Any) -> str:
    """Execute stable hash."""
    return sha256(_canonical_json(value)).hexdigest()


@dataclass(frozen=True)
class ClassMap:
    """Encapsulates class map state and operations."""
    schema_version: str
    profile: str
    class_by_id: dict[int, dict[str, Any]]
    model_by_index: dict[int, dict[str, Any]]
    model_index_by_name: dict[str, int]
    hash: str

    def model_class(self, index: int) -> dict[str, Any]:
        """Execute model class on ``ClassMap``."""
        try:
            return self.model_by_index[int(index)]
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"Unknown model class index: {index}") from exc

    def class_by_stable_id(self, class_id: int) -> dict[str, Any]:
        """Execute class by stable id on ``ClassMap``."""
        try:
            return self.class_by_id[int(class_id)]
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"Unknown Solar PV pattern class ID: {class_id}") from exc


_V1_INDEX_33_ENTRY: dict[str, Any] = {
    "class_id": 318,
    "model_index": 33,
    "name": "clip_boundary",
    "display_name": "Clip Boundary",
    "group": "issues",
    "color": "#c1c9a1",
    "default": False,
}
_V1_CLASS_ID_POLICY = (
    "Stable QC-config class IDs; model indices follow ascending class_id. "
    "Names and indices must match exactly across annotation, dataset YAML, training, checkpoint and inference."
)


def derive_v1_taxonomy_doc(v2_data: dict[str, Any]) -> dict[str, Any]:
    """Derive the canonical legacy v1 taxonomy document in-code from a v2 taxonomy document (index-33 override)."""
    derived = json.loads(json.dumps(v2_data))
    derived["schema_version"] = "3.0.0"
    derived["profile"] = "solar_pv_qc_full_taxonomy_v1"
    derived["class_id_policy"] = _V1_CLASS_ID_POLICY
    classes = list(derived.get("classes") or [])
    if len(classes) > 33:
        classes[33] = dict(_V1_INDEX_33_ENTRY)
    derived["classes"] = classes
    return derived


def _parse_class_map_data(
    data: dict[str, Any],
    *,
    path: Path | None = None,
    canonical: bool = True,
) -> ClassMap:
    """Validate and construct a ClassMap from an already-parsed taxonomy dict."""
    try:
        classes = data["classes"]
        expected = int(data["num_detector_classes"])
        schema_version = str(data["schema_version"])
        profile = str(data["profile"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError("Canonical class taxonomy is missing required fields") from exc
    if not isinstance(classes, list) or expected < 1 or len(classes) != expected or (canonical and expected != 41):
        raise ConfigError(f"Invalid taxonomy class count: expected {41 if canonical else expected}; found {len(classes) if isinstance(classes, list) else 'non-list'}")

    by_id: dict[int, dict[str, Any]] = {}
    by_index: dict[int, dict[str, Any]] = {}
    names: dict[str, int] = {}
    for item in classes:
        try:
            cid = int(item["class_id"])
            index = int(item["model_index"])
            name = str(item["name"]).strip()
            display = str(item["display_name"]).strip()
            color = str(item["color"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"Malformed canonical class entry: {item!r}") from exc
        if cid <= 0 or index < 0 or not name or not display or not color:
            raise ConfigError(f"Invalid class id/index/name/display/color in {item!r}")
        if cid in by_id or index in by_index or name in names:
            raise ConfigError(f"Duplicate class id, index or name in {item!r}")
        normal = dict(item)
        normal["class_id"] = cid
        normal["stable_class_id"] = cid
        normal["model_index"] = index
        normal["name"] = name
        normal["display_name"] = display
        by_id[cid] = normal
        by_index[index] = normal
        names[name] = index

    if sorted(by_index) != list(range(expected)):
        raise ConfigError(f"Canonical model indices must be contiguous 0..{expected - 1}")
    ordered_ids = [int(by_index[index]["class_id"]) for index in range(expected)]
    if canonical:
        if profile == "solar_pv_qc_full_taxonomy_v2":
            legacy_file = path.with_name("classes_v1.json") if path is not None else None
            if legacy_file is not None and legacy_file.is_file():
                legacy = _load_class_map_uncached(legacy_file, canonical=False)
            else:
                legacy = _parse_class_map_data(derive_v1_taxonomy_doc(data), path=None, canonical=False)
                v1_ids = [int(legacy.model_by_index[idx]["class_id"]) for idx in range(expected)]
                if v1_ids != sorted(v1_ids):
                    raise ConfigError("Thermal v2 must preserve all legacy class entries except index 33")
            if legacy.profile != "solar_pv_qc_full_taxonomy_v1":
                raise ConfigError("Archived thermal taxonomy has an invalid profile")
            if (legacy.model_by_index[33]["class_id"] != 318
                    or by_index[33]["class_id"] != 112
                    or by_index[33]["name"] != "combiner_box_offline"
                    or any(by_index[i] != legacy.model_by_index[i] for i in range(expected) if i != 33)):
                raise ConfigError("Thermal v2 must preserve all legacy class entries except index 33")
        elif ordered_ids != sorted(ordered_ids):
            raise ConfigError("Canonical model indices must follow ascending stable class_id order")
    return ClassMap(schema_version, profile, by_id, by_index, names, stable_hash(data))


def _load_class_map_uncached(path: Path, *, canonical: bool = True) -> ClassMap:
    """Parse and validate the canonical taxonomy from disk."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read canonical class taxonomy {path}: {exc}") from exc
    return _parse_class_map_data(data, path=path, canonical=canonical)


def load_legacy_v1_class_map(v2_path: str | Path = DEFAULT_CLASSES_PATH) -> ClassMap:
    """Load the legacy v1 class map from disk if present, otherwise derive it in-code from `classes.json`."""
    resolved = Path(v2_path).expanduser().resolve()
    v1_file = resolved.with_name("classes_v1.json")
    if v1_file.is_file():
        return _load_class_map_uncached(v1_file, canonical=False)
    try:
        v2_data = json.loads(resolved.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot derive v1 taxonomy from {resolved}: {exc}") from exc
    return _parse_class_map_data(derive_v1_taxonomy_doc(v2_data), path=None, canonical=False)


@lru_cache(maxsize=4)
def _load_class_map_cached(path_value: str, mtime_ns: int, size_bytes: int,
                           legacy_signature: tuple[int, int] | None = None) -> ClassMap:
    """Cache parsed taxonomies while invalidating automatically when the file changes."""
    return _load_class_map_uncached(Path(path_value))


def load_class_map(path: str | Path = DEFAULT_CLASSES_PATH) -> ClassMap:
    """Load the canonical class map from a stat-aware, bounded cache."""
    requested = Path(path).expanduser()
    try:
        resolved = requested.resolve(strict=True)
        stat = resolved.stat()
    except OSError as exc:
        raise ConfigError(f"Cannot read canonical class taxonomy {requested}: {exc}") from exc
    # The v2 validation also depends on its archived v1 taxonomy.
    legacy_signature = None
    if resolved.name != 'classes_v1.json':
        try:
            legacy_stat = resolved.with_name('classes_v1.json').stat()
            legacy_signature = (legacy_stat.st_mtime_ns, legacy_stat.st_size)
        except FileNotFoundError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 183")
        except OSError as exc:
            raise ConfigError(f'Cannot inspect archived taxonomy: {exc}') from exc
    return _load_class_map_cached(str(resolved), stat.st_mtime_ns, stat.st_size, legacy_signature)


def load_model_class_map(path: str | Path) -> ClassMap:
    """Load an explicit model taxonomy without changing the canonical thermal map.

    Model indices must remain contiguous and stable IDs unique. Callers must
    persist the returned hash with model/run metadata before using this map.
    """
    return _load_class_map_uncached(Path(path).expanduser(), canonical=False)


def load_json_config(path: str | Path) -> dict[str, Any]:
    """Execute load json config."""
    path = Path(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read configuration {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"Configuration root must be an object: {path}")
    return value


def canonical_class_entries() -> list[dict[str, Any]]:
    """Return the canonical class entries in exact model-index order."""
    class_map = load_class_map()
    return [dict(class_map.model_by_index[index]) for index in range(len(class_map.model_by_index))]


def validate_class_names(names: list[str] | tuple[str, ...], *, source: str = "dataset YAML") -> None:
    """Require all canonical class keys in their exact model-index order."""
    clean_names = [str(name).strip() for name in names]
    canonical = [item["name"] for item in canonical_class_entries()]
    if clean_names != canonical:
        if len(clean_names) != len(canonical):
            detail = f"Expected all {len(canonical)} canonical classes; found {len(clean_names)}."
        else:
            mismatch = next((i for i, (got, want) in enumerate(zip(clean_names, canonical)) if got != want), None)
            detail = (f"Class order differs at model index {mismatch}: expected '{canonical[mismatch]}', "
                      f"found '{clean_names[mismatch]}'." if mismatch is not None else "Class mapping differs.")
        raise ConfigError(
            f"The {source} must use the complete configured QC taxonomy (all 41 canonical classes) in exact model-index order. "
            f"{detail} Regenerate this dataset with the current application taxonomy."
        )


def class_map_from_names(names: list[str] | tuple[str, ...]) -> ClassMap:
    """Validate dataset YAML names and return the canonical map itself."""
    clean_names = [str(name).strip() for name in names]
    if not clean_names or any(not name for name in clean_names) or len(set(clean_names)) != len(clean_names):
        raise ConfigError("Dataset class names must be non-empty, unique and ordered")
    validate_class_names(clean_names)
    return load_class_map()



def canonical_class_taxonomy() -> dict[str, Any]:
    """Return the one canonical taxonomy document in stable model-index order."""
    class_map = load_class_map()
    entries = canonical_class_entries()
    return {
        "name": class_map.profile,
        "schema_version": class_map.schema_version,
        "hash": class_map.hash,
        "classes": entries,
    }


def inference_display_name(entry: dict[str, Any]) -> str:
    """Presentation alias only; never change model keys, indices or taxonomy hashes."""
    return "Suspected Crack Module" if entry.get("name") == "potential_induced_degradation" else str(entry["display_name"])


def optional_finite_float(val: Any) -> float | None:
    """Return a finite float or None (rejecting booleans, NaN, Inf, and unparseable values)."""
    import math as _math
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
        return fv if _math.isfinite(fv) else None
    except (TypeError, ValueError, OverflowError):
        return None


def parse_dataset_yaml_text(raw_text: str, *, prefer_pyyaml: bool = True) -> dict[str, Any]:
    """Canonical dataset YAML mapping parser with PyYAML primary and stdlib fallback."""
    if prefer_pyyaml:
        try:
            import yaml as _yaml
            loaded = _yaml.safe_load(raw_text)
            if isinstance(loaded, dict):
                return loaded
            if loaded is None:
                return {}
        except ImportError:
            import logging as _fallback_log
            _fallback_log.getLogger(__name__).debug('YAML parser unavailable; using built-in parser.')
    out: dict[str, Any] = {}
    cur_key: str | None = None
    cur_map: dict[Any, Any] | None = None
    cur_list: list[Any] | None = None

    def _parse_scalar(tok: str) -> Any:
        s = tok.strip()
        if not s:
            return ""
        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            return s[1:-1]
        low = s.casefold()
        if low in {"true", "yes"}:
            return True
        if low in {"false", "no"}:
            return False
        if low in {"null", "none", "~"}:
            return None
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            try:
                return json.loads(s.replace("'", '"'))
            except ValueError:
                return [_parse_scalar(part) for part in inner.split(",") if part.strip()]
        try:
            if "." not in s and "e" not in low:
                return int(s)
            return float(s)
        except ValueError:
            return s

    for raw_ln in raw_text.splitlines():
        if not raw_ln.strip() or raw_ln.lstrip().startswith("#"):
            continue
        ln = raw_ln
        if " #" in ln and not any(q in ln for q in ('"', "'")):
            ln = ln.split(" #", 1)[0]
        indent = len(ln.expandtabs(2)) - len(ln.expandtabs(2).lstrip(" "))
        s = ln.strip()
        if indent == 0:
            if cur_key is not None:
                out[cur_key] = cur_map if cur_map is not None else (cur_list if cur_list is not None else "")
                cur_key = None
                cur_map = None
                cur_list = None
            if ":" not in s:
                continue
            k_part, v_part = s.split(":", 1)
            k_clean = k_part.strip().strip('"').strip("'")
            v_clean = v_part.strip()
            if not v_clean:
                cur_key = k_clean
            else:
                out[k_clean] = _parse_scalar(v_clean)
        elif cur_key is not None:
            if s.startswith("- "):
                if cur_list is None:
                    cur_list = []
                cur_list.append(_parse_scalar(s[2:]))
            elif ":" in s:
                if cur_map is None:
                    cur_map = {}
                mk, mv = s.split(":", 1)
                mk_s = mk.strip().strip('"').strip("'")
                mk_parsed: Any = int(mk_s) if mk_s.lstrip("-").isdigit() else mk_s
                cur_map[mk_parsed] = _parse_scalar(mv)
    if cur_key is not None:
        out[cur_key] = cur_map if cur_map is not None else (cur_list if cur_list is not None else "")
    return out
