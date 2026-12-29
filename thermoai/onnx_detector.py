"""Lazy ONNX Runtime session wrapper; decoding remains backend-specific."""
from __future__ import annotations
import logging

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import numpy as np


class DetectorError(RuntimeError):
    """Domain exception raised for detector error failures."""
    pass


@dataclass(frozen=True)
class ProviderSelection:
    """Encapsulates provider selection state and operations."""
    provider: str
    available: tuple[str, ...]
    fallback_reason: str | None = None
    requested_provider: str = "auto"
    session_providers: tuple[str, ...] = ()


@dataclass(frozen=True)
class RawInference:
    """Encapsulates raw inference state and operations."""
    output_names: tuple[str, ...]
    outputs: tuple[np.ndarray, ...]


class ONNXDetector:
    """Encapsulates onnxdetector state and operations."""
    VALID_PROVIDERS = {
        "auto",
        "CPUExecutionProvider",
        "CUDAExecutionProvider",
        "DmlExecutionProvider",
        "TensorrtExecutionProvider",
    }

    def __init__(
        self, model_path: str | Path, *, prefer_cuda: bool = True,
        execution_provider: str | None = None, intra_op_threads: int | None = None,
        use_io_binding: bool | None = None,
    ):
        import os as _os_onnx
        self.model_path = Path(model_path)
        self.prefer_cuda = bool(prefer_cuda)
        self.execution_provider = str(execution_provider or ("auto" if prefer_cuda else "CPUExecutionProvider"))
        if self.execution_provider not in self.VALID_PROVIDERS:
            raise DetectorError(
                f"Unsupported ONNX execution provider {self.execution_provider!r}; "
                f"choose one of {', '.join(sorted(self.VALID_PROVIDERS))}."
            )
        self.intra_op_threads = intra_op_threads
        if use_io_binding is None:
            self.use_io_binding = _os_onnx.environ.get("SOLARPV_ONNX_IO_BINDING", "").strip().casefold() in {"1", "true", "yes", "on"}
        else:
            self.use_io_binding = bool(use_io_binding)
        self.session = None
        self.selection: ProviderSelection | None = None
        self._input_contract_cache: dict[str, Any] | None = None
        self._output_names_cache: tuple[str, ...] = ()

    @staticmethod
    def _container_cpu_limit() -> int | None:
        """Return a conservative CPU budget on Linux, respecting affinity and cgroups."""
        import os
        import sys

        if not sys.platform.startswith("linux"):
            return None
        try:
            count = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            count = os.cpu_count() or 1
        # Inspect the current cgroup and its ancestors, including the mount root.
        roots: list[tuple[Path, bool, Path]] = [(Path("/sys/fs/cgroup"), True, Path(".")), (Path("/sys/fs/cgroup/cpu"), False, Path(".")),
                 (Path("/sys/fs/cgroup/cpu,cpuacct"), False, Path("."))]
        memberships: dict[str, str] = {}
        try:
            for line in Path("/proc/self/cgroup").read_text().splitlines():
                _, controllers, location = line.split(":", 2)
                for controller in controllers.split(","):
                    memberships[controller] = location
        except (OSError, ValueError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 72")
        roots = [(root, unified, Path(memberships.get("" if unified else "cpu", "/").lstrip("/"))) for root, unified, _ in roots]
        # Discover nonstandard cgroup mount points and mount-relative memberships.
        try:
            for line in Path("/proc/self/mountinfo").read_text().splitlines():
                left, right = line.split(" - ", 1)
                fields, fs = left.split(), right.split()
                unified = fs[0] == "cgroup2"
                if not unified and not (fs[0] == "cgroup" and "cpu" in fs[2].split(",")):
                    continue
                import re
                def unescape_mount(value: str) -> str:
                    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)
                mount_root = Path(unescape_mount(fields[3]))
                mount_point = Path(unescape_mount(fields[4]))
                membership = Path(memberships.get("" if unified else "cpu", "/"))
                try:
                    relative = membership.relative_to(mount_root)
                except ValueError:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/onnx_detector.py:92", exc_info=True)
                    continue
                roots.append((mount_point, unified, relative))
        except (OSError, ValueError, IndexError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 94")
        for root, unified, relative in roots:
            if ".." in relative.parts:
                continue
            current = root / relative
            while True:
                try:
                    if unified:
                        quota_text, period_text = (current / "cpu.max").read_text().split()
                        quota = -1 if quota_text == "max" else int(quota_text)
                        period = int(period_text)
                    else:
                        quota = int((current / "cpu.cfs_quota_us").read_text())
                        period = int((current / "cpu.cfs_period_us").read_text())
                    if quota > 0 and period > 0:
                        count = min(count, max(1, quota // period))
                except (OSError, ValueError):
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 111")
                if current == root:
                    break
                current = current.parent
        return max(1, count)

    @staticmethod
    def _session_options(ort: Any, provider: str, threads: int | None) -> Any:
        options = ort.SessionOptions()
        if threads is not None:
            if isinstance(threads, bool) or int(threads) < 1:
                raise DetectorError("intra_op_threads must be a positive integer")
            options.intra_op_num_threads = int(threads)
        else:
            budget = ONNXDetector._container_cpu_limit()
            if budget is not None:
                options.intra_op_num_threads = budget
        # DirectML requires sequential execution and disabled memory patterns.
        # CPU/CUDA retain ONNX Runtime's normal execution mode and memory planner.
        if provider == "DmlExecutionProvider":
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            options.enable_mem_pattern = False
        return options

    def load(self) -> ProviderSelection:
        """Execute load on ``ONNXDetector``."""
        if not self.model_path.is_file():
            raise DetectorError(f"Model file does not exist: {self.model_path}")
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise DetectorError("onnxruntime is not installed; install the inference runtime extra") from exc
        available = tuple(ort.get_available_providers())
        if "CPUExecutionProvider" not in available:
            raise DetectorError("ONNX Runtime CPUExecutionProvider is required")

        import os as _os_ep
        requested = self.execution_provider
        _trt_opt_in = _os_ep.environ.get("SOLARPV_ONNX_ENABLE_TENSORRT", "").strip().casefold() in {"1", "true", "yes", "on"}
        if requested == "auto":
            preference = (
                ["TensorrtExecutionProvider", "CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]
                if _trt_opt_in
                else ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]
            )
        elif requested == "TensorrtExecutionProvider":
            preference = ["TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"]
        else:
            # An explicit provider request may fall back to CPU, but it must not
            # silently switch to a different accelerator with different runtime
            # and numerical characteristics. Auto is the only multi-accelerator mode.
            preference = [requested, "CPUExecutionProvider"]
        candidates = list(dict.fromkeys(name for name in preference if name in available))
        if "CPUExecutionProvider" not in candidates:
            candidates.append("CPUExecutionProvider")
        fallback_notes: list[str] = []
        if requested == "auto" and not any(
            name in available for name in ("CUDAExecutionProvider", "DmlExecutionProvider")
        ):
            fallback_notes.append("Auto found no CUDA or DirectML provider; CPU was selected.")
        elif requested != "auto" and requested not in available:
            fallback_notes.append(f"Requested provider {requested} is unavailable; using CPU.")

        def create(provider: str):
            options = self._session_options(ort, provider, self.intra_op_threads)
            if provider == "TensorrtExecutionProvider":
                trt_opts = {"trt_fp16_enable": True, "trt_engine_cache_enable": True}
                providers_with_opts: list[Any] = [
                    ("TensorrtExecutionProvider", trt_opts),
                    "CUDAExecutionProvider",
                    "CPUExecutionProvider",
                ]
                try:
                    return ort.InferenceSession(str(self.model_path), sess_options=options, providers=providers_with_opts)
                except TypeError:
                    return ort.InferenceSession(
                        str(self.model_path),
                        sess_options=options,
                        providers=["TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"],
                    )
            providers = [provider]
            if provider != "CPUExecutionProvider":
                providers.append("CPUExecutionProvider")
            return ort.InferenceSession(str(self.model_path), sess_options=options, providers=providers)

        self.session = None
        self._input_contract_cache = None
        self._output_names_cache = ()
        selected = "CPUExecutionProvider"
        active: tuple[str, ...] = ()
        for provider in candidates:
            try:
                candidate_session = create(provider)
                candidate_active = tuple(candidate_session.get_providers()) if hasattr(candidate_session, "get_providers") else (provider,)
                if provider not in candidate_active:
                    raise RuntimeError(f"provider not active in created session: {candidate_active}")
                self.session = candidate_session
                selected = provider
                active = candidate_active
                if provider != candidates[0]:
                    if provider == "CPUExecutionProvider":
                        fallback_notes.append("Requested/preferred accelerator could not be initialized; CPU was selected.")
                    else:
                        fallback_notes.append(f"Preferred accelerator could not be initialized; selected {provider}.")
                break
            except Exception as provider_error:
                fallback_notes.append(f"{provider} initialization failed: {provider_error}")
                if provider == "CPUExecutionProvider":
                    raise DetectorError(f"Unable to load ONNX model on CPU: {provider_error}") from provider_error
        if self.session is None:
            detail = "; ".join(fallback_notes) or "No usable ONNX Runtime provider was found."
            raise DetectorError(f"Unable to load ONNX model: {detail}")
        fallback = "; ".join(fallback_notes) if fallback_notes else None
        # Session metadata is invariant for the lifetime of this model session.
        input_items = self.session.get_inputs()
        if len(input_items) != 1:
            raise DetectorError(f"Expected exactly one model input; found {len(input_items)}")
        self._input_contract_cache = {"name": input_items[0].name,
                                      "shape": tuple(input_items[0].shape),
                                      "type": input_items[0].type}
        self._output_names_cache = tuple(item.name for item in self.session.get_outputs())

        self.selection = ProviderSelection(
            provider=selected, available=available, fallback_reason=fallback,
            requested_provider=requested, session_providers=active,
        )
        return self.selection

    def close(self) -> None:
        """Drop the ONNX Runtime session and cached metadata references."""
        self.session = None
        self.selection = None
        self._input_contract_cache = None
        self._output_names_cache = ()

    def selection_report(self) -> dict[str, Any] | None:
        """Return a JSON-safe summary of the requested and actually active providers."""
        selection = self.selection
        if selection is None:
            return None
        return {
            "requested_provider": selection.requested_provider,
            "selected_provider": selection.provider,
            "available_providers": list(selection.available),
            "session_providers": list(selection.session_providers),
            "fallback_reason": selection.fallback_reason,
        }

    def validate_provider_parity(
        self, batch: np.ndarray, providers: tuple[str, ...] | list[str] | None = None,
        *, rtol: float = 1e-3, atol: float = 1e-4,
    ) -> dict[str, Any]:
        """Compare raw ONNX outputs across installed providers on one identical batch.

        This is a diagnostic gate, not a substitute for site-level detection parity.
        Any provider that is unavailable or fails session creation is reported as
        skipped; every compared output must match shape and satisfy the tolerances.
        """
        if not self.model_path.is_file():
            raise DetectorError(f"Model file does not exist: {self.model_path}")
        arr = np.asarray(batch)
        if arr.ndim != 4 or arr.shape[1] != 3 or arr.dtype != np.float32 or not np.isfinite(arr).all():
            raise DetectorError("Parity batch must be finite float32 with shape (N,3,H,W)")
        if not np.isfinite([rtol, atol]).all() or rtol < 0 or atol < 0:
            raise DetectorError("Parity tolerances must be finite and non-negative")
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise DetectorError("onnxruntime is not installed") from exc
        available = tuple(ort.get_available_providers())
        requested = tuple(providers or ("CPUExecutionProvider", "CUDAExecutionProvider", "DmlExecutionProvider"))
        reference: list[np.ndarray] | None = None
        reference_provider: str | None = None
        reports: list[dict[str, Any]] = []
        for provider in dict.fromkeys(requested):
            if provider not in available:
                reports.append({"provider": provider, "status": "skipped", "reason": "provider unavailable"})
                continue
            try:
                session = ort.InferenceSession(
                    str(self.model_path),
                    sess_options=self._session_options(ort, provider, self.intra_op_threads),
                    providers=[provider, "CPUExecutionProvider"] if provider != "CPUExecutionProvider" else [provider],
                )
                active = tuple(session.get_providers()) if hasattr(session, "get_providers") else (provider,)
                if provider not in active:
                    raise RuntimeError(f"provider not active; session providers={active}")
                inputs = session.get_inputs()
                outputs = [item.name for item in session.get_outputs()]
                values = [np.asarray(v) for v in session.run(outputs, {inputs[0].name: arr})]
                if reference is None:
                    reference, reference_provider = values, provider
                    reports.append({"provider": provider, "status": "reference", "session_providers": list(active)})
                    continue
                if len(values) != len(reference):
                    raise RuntimeError("output tensor count differs from reference")
                errors = []
                for index, (actual, expected) in enumerate(zip(values, reference)):
                    if actual.shape != expected.shape:
                        raise RuntimeError(f"output {index} shape differs: {actual.shape} != {expected.shape}")
                    if not np.isfinite(actual).all():
                        raise RuntimeError(f"output {index} contains non-finite values")
                    difference = np.abs(actual.astype(np.float64) - expected.astype(np.float64))
                    max_abs = float(difference.max(initial=0.0))
                    max_rel = float((difference / np.maximum(np.abs(expected.astype(np.float64)), atol or 1e-12)).max(initial=0.0))
                    errors.append({"output_index": index, "max_absolute_error": max_abs, "max_relative_error": max_rel})
                    np.testing.assert_allclose(actual, expected, rtol=rtol, atol=atol)
                reports.append({"provider": provider, "status": "passed", "reference_provider": reference_provider,
                                "session_providers": list(active), "outputs": errors})
            except Exception as exc:
                reports.append({"provider": provider, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"})
        compared = [r for r in reports if r["status"] in {"reference", "passed"}]
        # One provider is only a reference run, not a parity comparison. Require
        # at least two actual provider sessions before reporting a pass.
        passed = len(compared) >= 2 and all(r["status"] != "failed" for r in reports)
        return {"passed": passed, "comparison_count": max(0, len(compared) - 1),
                "available_providers": list(available), "rtol": rtol, "atol": atol,
                "reference_provider": reference_provider, "providers": reports}

    def input_contract(self) -> dict[str, Any]:
        """Execute input contract on ``ONNXDetector``."""
        if self.session is None:
            raise DetectorError("Call load() before input_contract()")
        if self._input_contract_cache is None:
            inputs = self.session.get_inputs()
            if len(inputs) != 1:
                raise DetectorError(f"Expected exactly one model input; found {len(inputs)}")
            item = inputs[0]
            self._input_contract_cache = {"name": item.name, "shape": tuple(item.shape), "type": item.type}
        return dict(self._input_contract_cache)

    def infer_raw(self, batch: np.ndarray, *, validate_finite: bool = True) -> RawInference:
        """Run one tensor batch; this method intentionally does not guess OBB output layout."""
        if self.session is None:
            raise DetectorError("Call load() before infer_raw()")
        arr = np.asarray(batch)
        if arr.ndim != 4:
            raise DetectorError("batch must have shape (N, C, H, W)")
        if arr.dtype != np.float32:
            raise DetectorError("batch dtype must be float32")
        contract = self.input_contract()
        expected = contract["shape"]
        expected_channels = expected[1]
        if isinstance(expected_channels, int) and expected_channels > 0 and arr.shape[1] != expected_channels:
            raise DetectorError(
                f"Input channel mismatch: got {arr.shape[1]}, expected {expected_channels} from the ONNX contract."
            )
        if validate_finite and not np.isfinite(arr).all():
            raise DetectorError("batch contains non-finite values")
        for actual, exp, dim in zip(arr.shape, expected, range(4)):
            if isinstance(exp, int) and exp > 0 and actual != exp:
                raise DetectorError(f"Input shape mismatch at dimension {dim}: got {actual}, expected {exp}")
        names = self._output_names_cache or tuple(output.name for output in self.session.get_outputs())
        if self.use_io_binding:
            bound_values = self._try_infer_io_binding(contract["name"], arr, names)
            if bound_values is not None:
                return RawInference(tuple(names), tuple(np.asarray(value) for value in bound_values))
        values = self.session.run(list(names), {contract["name"]: arr})
        return RawInference(tuple(names), tuple(np.asarray(value) for value in values))

    def _try_infer_io_binding(
        self,
        input_name: str,
        arr: np.ndarray,
        output_names: tuple[str, ...],
    ) -> list[Any] | None:
        """REV33-PERF-01C: Optional ONNX Runtime GPU IO Binding with transparent fallback to session.run()."""
        active_provider = self.selection.provider if self.selection is not None else "CPUExecutionProvider"
        if active_provider not in {"CUDAExecutionProvider", "TensorrtExecutionProvider"}:
            return None
        io_factory = getattr(self.session, "io_binding", None)
        run_bound = getattr(self.session, "run_with_iobinding", None)
        if not callable(io_factory) or not callable(run_bound):
            return None
        try:
            binding = io_factory()
            contig = np.ascontiguousarray(arr, dtype=np.float32)
            if hasattr(binding, "bind_cpu_input"):
                binding.bind_cpu_input(input_name, contig)
            elif hasattr(binding, "bind_input"):
                binding.bind_input(
                    name=input_name,
                    device_type="cpu",
                    device_id=0,
                    element_type=np.float32,
                    shape=tuple(contig.shape),
                    buffer_ptr=int(contig.ctypes.data),
                )
            else:
                return None
            for out_name in output_names:
                binding.bind_output(out_name, device_type="cuda", device_id=0)
            run_bound(binding)
            return list(binding.copy_outputs_to_cpu())
        except Exception:
            logging.getLogger(__name__).debug("ONNX GPU IO Binding unavailable for current batch; falling back to session.run()", exc_info=True)
            return None


class ONNXRuntimeOBBAdapter:
    """ONNX Runtime adapter implementing the same predict interface as YOLO26OBBAdapter.

    It uses the application's existing ONNX session wrapper and the canonical
    YOLO26 OBB output decoder; it does not add a parallel inference pipeline.
    """

    def __init__(self, model_path: str | Path, *, class_map: Any,
                 prefer_cuda: bool = True, execution_provider: str | None = None,
                 max_det: int = 1000, max_batch_size: int = 8,
                 intra_op_threads: int | None = None,
                 use_io_binding: bool | None = None):
        self.model_path = Path(model_path).expanduser().resolve()
        self.class_map = class_map
        self.prefer_cuda = bool(prefer_cuda)
        self.execution_provider = execution_provider
        if isinstance(max_det, bool) or int(max_det) < 1:
            raise DetectorError("max_det must be a positive integer")
        if isinstance(max_batch_size, bool) or not 1 <= int(max_batch_size) <= 64:
            raise DetectorError("max_batch_size must be an integer in [1,64]")
        self.max_det = int(max_det)
        self.max_batch_size = int(max_batch_size)
        self.exported_max_det: int | None = None
        self.detector = ONNXDetector(self.model_path, prefer_cuda=self.prefer_cuda,
                                     execution_provider=execution_provider,
                                     intra_op_threads=intra_op_threads,
                                     use_io_binding=use_io_binding)
        self.predict_imgsz: tuple[int, int] | None = None
        self.provider_selection: ProviderSelection | None = None
        self.metadata: dict[str, Any] = {}
        self._contract: dict[str, Any] | None = None
        self._dynamic_batch = False
        self._fixed_batch = 1
        self._class_map_validated = False
        self.multiband_profile: tuple[tuple[int, ...], tuple[tuple[float, float], ...]] | None = None

    @staticmethod
    def _literal(value: Any, field: str) -> Any:
        import ast
        if not isinstance(value, str):
            return value
        try:
            return ast.literal_eval(value)
        except (ValueError, SyntaxError):
            raise DetectorError(f"ONNX metadata field {field!r} is not a valid literal.") from None

    def _read_metadata(self) -> dict[str, Any]:
        internal: dict[str, Any] = {}
        if self.detector.session is not None:
            try:
                internal = dict(self.detector.session.get_modelmeta().custom_metadata_map or {})
            except Exception:
                import logging
                logging.warning("Could not read embedded ONNX custom metadata; checking the sidecar instead.", exc_info=True)
                internal = {}
        sidecar_path = Path(str(self.model_path) + ".metadata.json")
        sidecar: dict[str, Any] = {}
        if sidecar_path.is_file():
            import json
            try:
                sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise DetectorError(f"ONNX metadata sidecar is unreadable: {exc}") from exc
            expected_hash = str(sidecar.get("onnx_sha256") or "").strip()
            if expected_hash:
                import hashlib
                digest = hashlib.sha256()
                with self.model_path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest().lower() != expected_hash.lower():
                    raise DetectorError("ONNX file hash does not match its metadata sidecar.")
            sidecar_map = sidecar.get("class_map")
            if sidecar_map:
                sidecar_names = [str(item.get("name", "")) for item in sorted(sidecar_map, key=lambda item: int(item.get("index", -1)))]
                expected_names = [self.class_map.model_by_index[i]["name"] for i in sorted(self.class_map.model_by_index)]
                legacy_names = [self._legacy_map.model_by_index[i]["name"] for i in range(len(self._legacy_map.model_by_index))]
                if sidecar_names == legacy_names:
                    self._legacy_unused_index = True
                elif sidecar_names != expected_names:
                    raise DetectorError("ONNX sidecar class names/order do not match the configured 41-class taxonomy.")
            expected_map_hash = str(sidecar.get("class_map_hash") or "").strip()
            if expected_map_hash == self._legacy_map.hash:
                if sidecar_map and not self._legacy_unused_index:
                    raise DetectorError("ONNX sidecar taxonomy names and hash conflict.")
                self._legacy_unused_index = True
            elif expected_map_hash and (expected_map_hash != self.class_map.hash or self._legacy_unused_index):
                raise DetectorError("ONNX sidecar class-map hash does not match the configured 41-class taxonomy.")
            class_count = len(self.class_map.model_by_index)
            for field in ("class_count", "num_classes"):
                value = sidecar.get(field)
                if value is not None and (isinstance(value, bool) or int(value) != class_count):
                    raise DetectorError(f"ONNX sidecar {field} does not match the configured {class_count}-class taxonomy.")
        return {**internal, **sidecar, "_internal": internal, "_sidecar": sidecar}

    def load(self) -> ProviderSelection:
        """Execute load on ``ONNXRuntimeOBBAdapter``."""
        from .config import validate_class_names, load_class_map, load_legacy_v1_class_map, DEFAULT_CLASSES_PATH
        self._legacy_unused_index = False
        self._legacy_map = load_legacy_v1_class_map()
        validate_class_names(
            [self.class_map.model_by_index[i]["name"] for i in sorted(self.class_map.model_by_index)],
            source="ONNX adapter class map",
        )
        self._class_map_validated = True
        self.provider_selection = self.detector.load()
        contract = self.detector.input_contract()
        self._contract = contract
        shape = contract["shape"]
        if contract["type"] != "tensor(float)":
            raise DetectorError(f"Expected float32 ONNX input, got {contract['type']}.")
        if len(shape) != 4 or isinstance(shape[1], bool) or not isinstance(shape[1], int) or shape[1] not in {3, 4, 5, 6}:
            raise DetectorError(f"Expected ONNX input (batch,3..6,height,width) with a fixed channel count; got {shape}.")
        self._dynamic_batch = not isinstance(shape[0], int) or int(shape[0]) <= 0
        self._fixed_batch = int(shape[0]) if not self._dynamic_batch else 0
        metadata = self._read_metadata()
        self.metadata = metadata
        # The legacy RGB/thermal pathway does not need a model input profile.
        # Multispectral ONNX exports must declare their exact one-based band
        # order and per-band physical value ranges; no implicit RGB expansion.
        self.multiband_profile = None
        if shape[1] != 3:
            band_indices = metadata.get("_sidecar", {}).get("input_bands")
            declared_ranges = metadata.get("_sidecar", {}).get("input_band_ranges")
            if not isinstance(band_indices, (list, tuple)) or len(band_indices) != shape[1]:
                raise DetectorError("Multiband ONNX requires input_bands in its metadata sidecar.")
            if not isinstance(declared_ranges, (list, tuple)) or len(declared_ranges) != shape[1]:
                raise DetectorError("Multiband ONNX requires per-channel input_band_ranges in its metadata sidecar.")
            if (any(isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= 256
                    for index in band_indices) or len(set(band_indices)) != len(band_indices)):
                raise DetectorError("Multiband ONNX input_bands must be distinct one-based raster band indexes.")
            validated_ranges = []
            for pair in declared_ranges:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise DetectorError("Multiband ONNX input_band_ranges must be [min,max] pairs.")
                try:
                    minimum, maximum = float(pair[0]), float(pair[1])
                except (TypeError, ValueError, OverflowError) as exc:
                    raise DetectorError("Multiband ONNX input normalization range is invalid.") from exc
                if not (np.isfinite(minimum) and np.isfinite(maximum) and maximum > minimum):
                    raise DetectorError("Multiband ONNX input normalization ranges must have finite min < max.")
                validated_ranges.append((minimum, maximum))
            self.multiband_profile = (tuple(band_indices), tuple(validated_ranges))
        internal = metadata.get("_internal", {})
        sidecar = metadata.get("_sidecar", {})
        task = str(internal.get("task") or sidecar.get("task") or "").lower()
        if task != "obb":
            raise DetectorError(
                f"Selected ONNX model task is {task or 'missing'}; embedded Ultralytics task metadata must identify an OBB model."
            )
        names_value = internal.get("names")
        if names_value is not None:
            names = self._literal(names_value, "names")
            if isinstance(names, dict):
                class_count = len(self.class_map.model_by_index)
                ordered = [str(names.get(i, names.get(str(i), ""))) for i in range(class_count)]
            elif isinstance(names, (list, tuple)):
                ordered = [str(value) for value in names]
            else:
                raise DetectorError("ONNX metadata 'names' must be a list or index mapping matching the configured taxonomy.")
            expected = [self.class_map.model_by_index[i]["name"] for i in sorted(self.class_map.model_by_index)]
            legacy_names = [self._legacy_map.model_by_index[i]["name"] for i in range(len(self._legacy_map.model_by_index))]
            if ordered == legacy_names:
                if sidecar.get("class_map_hash") == self.class_map.hash or (sidecar.get("class_map") and not self._legacy_unused_index):
                    raise DetectorError("ONNX embedded and sidecar taxonomy conflict.")
                self._legacy_unused_index = True
            elif ordered != expected or self._legacy_unused_index:
                raise DetectorError("ONNX embedded class names/order do not match the configured class taxonomy.")
        elif not sidecar.get("class_map") and sidecar.get("class_map_hash") not in (self.class_map.hash, self._legacy_map.hash):
            raise DetectorError(
                "ONNX model lacks verified class mapping metadata. Re-export the checkpoint "
                "with its class names or matching taxonomy checksum."
            )
        size_value = sidecar.get("input_size_hw") or internal.get("imgsz")
        if size_value is not None:
            size_value = self._literal(size_value, "imgsz")
        if isinstance(size_value, (list, tuple)) and len(size_value) == 2:
            height, width = int(size_value[0]), int(size_value[1])
        elif isinstance(shape[2], int) and isinstance(shape[3], int):
            height, width = int(shape[2]), int(shape[3])
        else:
            raise DetectorError("Dynamic ONNX input requires input_size_hw/imgsz in its metadata sidecar.")
        if height < 64 or width < 64:
            raise DetectorError(f"Invalid ONNX model input size: {height}×{width}.")
        if isinstance(shape[2], int) and int(shape[2]) != height:
            raise DetectorError("ONNX metadata height differs from the model's fixed input tensor.")
        if isinstance(shape[3], int) and int(shape[3]) != width:
            raise DetectorError("ONNX metadata width differs from the model's fixed input tensor.")
        sidecar_max_det = sidecar.get("max_det")
        declared_max_det = None
        if sidecar_max_det is not None:
            if isinstance(sidecar_max_det, bool):
                raise DetectorError("ONNX metadata max_det must be a positive integer")
            try:
                declared_max_det = int(sidecar_max_det)
            except (TypeError, ValueError) as exc:
                raise DetectorError("ONNX metadata max_det must be a positive integer") from exc
            if declared_max_det < 1 or str(declared_max_det) != str(sidecar_max_det).strip():
                raise DetectorError("ONNX metadata max_det must be a positive integer")

        # Derive the fixed detection count from the graph output shape when possible.
        # End-to-end OBB exports use 7 values per detection; raw OBB exports use
        # 4 + class_count + angle values. A symbolic detection axis is not treated
        # as fixed and therefore relies on the sidecar or the runtime cap.
        output_items = self.detector.session.get_outputs() if self.detector.session is not None else []
        shape_max_det = None
        if len(output_items) == 1:
            output_shape = tuple(output_items[0].shape)
            if len(output_shape) == 3:
                feature_counts = {7}
                if output_shape[2] in feature_counts and isinstance(output_shape[1], int):
                    shape_max_det = int(output_shape[1])
                elif output_shape[1] in feature_counts and isinstance(output_shape[2], int):
                    shape_max_det = int(output_shape[2])
        if declared_max_det is not None and shape_max_det is not None and declared_max_det != shape_max_det:
            raise DetectorError(
                f"ONNX metadata max_det={declared_max_det} disagrees with the fixed output shape ({shape_max_det})."
            )
        exported_max_det = shape_max_det if shape_max_det is not None else declared_max_det
        self.exported_max_det = exported_max_det
        if exported_max_det is not None and (exported_max_det < 1 or self.max_det > exported_max_det):
            raise DetectorError(
                f"Selected MaxDetections={self.max_det} exceeds this ONNX export's fixed max_det={exported_max_det}. "
                "Re-export with a larger MaxDetections value or lower the application setting."
            )
        self.predict_imgsz = (height, width)
        return self.provider_selection

    @staticmethod
    def _letterbox_rgb(image: np.ndarray, target_hw: tuple[int, int], *, channels: int = 3) -> tuple[np.ndarray, tuple[float, float, int, int, int, int]]:
        try:
            import cv2
        except ImportError as exc:
            raise DetectorError("OpenCV is required to preprocess ONNX images.") from exc
        array = np.asarray(image)
        if array.ndim == 2:
            array = np.repeat(array[:, :, None], 3, axis=2)
        elif array.ndim == 3 and array.shape[2] == 1:
            array = np.repeat(array, 3, axis=2)
        if array.ndim != 3 or array.shape[2] != channels:
            raise DetectorError(f"ONNX model expects {channels} input channels; received {array.shape}.")
        if min(array.shape[:2]) <= 0:
            raise DetectorError("ONNX image dimensions must be positive.")
        if channels == 3:
            if array.dtype != np.uint8:
                raise DetectorError("Legacy RGB ONNX input must be normalized to uint8 RGB.")
        elif (array.dtype != np.float32 or not np.isfinite(array).all()
              or np.any(array < 0.0) or np.any(array > 1.0)):
            raise DetectorError("Multiband ONNX input must be finite float32 data normalized to [0,1].")
        source_h, source_w = array.shape[:2]
        target_h, target_w = target_hw
        scale = min(target_h / source_h, target_w / source_w)
        resized_w = max(1, int(round(source_w * scale)))
        resized_h = max(1, int(round(source_h * scale)))
        if (resized_w, resized_h) != (source_w, source_h):
            array = cv2.resize(array, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
        pad_w = target_w - resized_w
        pad_h = target_h - resized_h
        left = int(round(pad_w / 2 - 0.1))
        right = int(round(pad_w / 2 + 0.1))
        top = int(round(pad_h / 2 - 0.1))
        bottom = int(round(pad_h / 2 + 0.1))
        canvas = np.full((target_h, target_w, channels), 114 if channels == 3 else (114.0 / 255.0),
                         dtype=np.uint8 if channels == 3 else np.float32)
        canvas[top:target_h - bottom, left:target_w - right] = array
        # Keep the exact resize and padding transform so decoded model-space OBBs
        # can be restored to the caller's original image/tile pixel coordinates.
        scale_x = float(resized_w) / float(source_w)
        scale_y = float(resized_h) / float(source_h)
        return canvas, (scale_x, scale_y, int(left), int(top), int(source_w), int(source_h))

    def predict_batch(self, images: list[np.ndarray], *, conf: float = 0.25,
                      iou: float = 0.45) -> list[list[Any]]:
        """Execute predict batch on ``ONNXRuntimeOBBAdapter``."""
        if self.detector.session is None or self.predict_imgsz is None or self._contract is None:
            raise DetectorError("Call load() before predict_batch().")
        if not images:
            return []
        from .yolo26_obb import decode_yolo26_obb_onnx_output
        prepared = []
        transforms = []
        channels = int(self._contract["shape"][1])
        for image in images:
            boxed, transform = self._letterbox_rgb(image, self.predict_imgsz, channels=channels)
            tensor = np.ascontiguousarray(boxed.transpose(2, 0, 1), dtype=np.float32)
            prepared.append(tensor / 255.0 if channels == 3 else tensor)
            transforms.append(transform)
        batch_limit = min(len(prepared), self.max_batch_size) if self._dynamic_batch else max(1, self._fixed_batch)
        results: list[list[Any]] = []
        for start in range(0, len(prepared), batch_limit):
            chunk = prepared[start:start + batch_limit]
            valid_count = len(chunk)
            if valid_count < batch_limit:
                chunk = chunk + [chunk[-1]] * (batch_limit - valid_count)
            batch = np.stack(chunk, axis=0).astype(np.float32, copy=False)
            raw = self.detector.infer_raw(batch, validate_finite=False)
            if len(raw.outputs) != 1:
                raise DetectorError(f"Expected one OBB output tensor; model returned {len(raw.outputs)}.")
            output = raw.outputs[0]
            if output.shape[0] != batch_limit:
                raise DetectorError(f"ONNX output batch {output.shape[0]} differs from input batch {batch_limit}.")
            for index in range(valid_count):
                sample_output = output[index:index + 1]
                try:
                    detections = decode_yolo26_obb_onnx_output(
                        sample_output, class_map=self.class_map,
                        conf_thresh=float(conf), iou_thresh=float(iou),
                        class_map_validated=self._class_map_validated,
                    )
                except Exception as exc:
                    raise DetectorError(f"Could not decode YOLO26 OBB ONNX output: {exc}") from exc
                # The exported graph returns OBB geometry in model-input pixel
                # coordinates. Undo letterboxing before returning detections to
                # the shared pipeline, which expects source image/tile pixels.
                scale_x, scale_y, pad_left, pad_top, _source_w, _source_h = transforms[start + index]
                restored = []
                for detection in detections:
                    # Do not clamp each OBB vertex independently: that can collapse
                    # or self-intersect rotated boxes and hide tile-edge overflow.
                    # The shared inference mapper applies the same strict bounds as PyTorch.
                    polygon = tuple(
                        ((float(x) - pad_left) / scale_x, (float(y) - pad_top) / scale_y)
                        for x, y in detection.polygon
                    )
                    if len(polygon) >= 3:
                        restored.append(type(detection)(
                            polygon=polygon, confidence=float(detection.confidence),
                            class_index=int(detection.class_index),
                        ))
                detections = [d for d in restored if not self._legacy_unused_index or int(d.class_index) != 33]
                if len(detections) > self.max_det:
                    detections = sorted(detections, key=lambda item: item.confidence, reverse=True)[:self.max_det]
                results.append(detections)
        return results

    def predict(self, image: np.ndarray, *, conf: float = 0.25,
                iou: float = 0.45) -> list[Any]:
        """Execute predict on ``ONNXRuntimeOBBAdapter``."""
        return self.predict_batch([image], conf=conf, iou=iou)[0]

    def close(self) -> None:
        """Release the ONNX session and adapter-owned references."""
        self.detector.close()
        self._contract = None
        self.metadata = {}
        self.provider_selection = None
        self.multiband_profile = None

