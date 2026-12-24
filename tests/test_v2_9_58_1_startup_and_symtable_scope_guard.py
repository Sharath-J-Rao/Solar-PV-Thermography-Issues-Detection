"""Regression guard for SolarPV v2.9.59:
1. Scans every `.py` file in the repository with Python's `symtable` compiler pass to guarantee
   ZERO undefined free/global variables exist in any function, closure, or route handler.
2. Executes `thermoai.api.create_app()` end-to-end in both `desktop` and `hosted` modes (with a
   lightweight FastAPI shim when FastAPI is absent in minimal CI sandboxes) so every line of
   `create_app()` and every `app.include_router(...)` call runs and succeeds.
"""
from __future__ import annotations

import builtins
import symtable
import sys
import types
from pathlib import Path


def test_zero_undefined_variables_across_all_repository_python_files() -> None:

    repo_root = Path(__file__).resolve().parents[1]
    builtin_names = set(dir(builtins)) | {
        "__annotations__", "__class__", "__doc__", "__file__", "__name__", "__package__", "__path__", "__spec__",
    }

    def _scan_table(table: symtable.SymbolTable, enclosing: set[str], rel_file: str) -> list[str]:
        errs: list[str] = []
        local_defs = {
            s.get_name()
            for s in table.get_symbols()
            if s.is_assigned() or s.is_imported() or s.is_parameter() or s.is_namespace()
        }
        avail = enclosing | local_defs | builtin_names
        for sym in table.get_symbols():
            nm = sym.get_name()
            if (sym.is_global() or sym.is_free()) and not (sym.is_assigned() or sym.is_imported()):
                if nm not in avail:
                    errs.append(f"{rel_file}:{table.get_lineno()} ({table.get_name()}) -> undefined symbol '{nm}'")
        child_enclosing = avail if table.get_type() != "class" else enclosing
        for child in table.get_children():
            errs.extend(_scan_table(child, child_enclosing, rel_file))
        return errs

    all_errors: list[str] = []
    py_files = sorted(p for p in repo_root.rglob("*.py") if "__pycache__" not in p.parts)
    assert len(py_files) >= 260
    for pf in py_files:
        st = symtable.symtable(pf.read_text(encoding="utf-8"), str(pf), "exec")
        all_errors.extend(_scan_table(st, set(), pf.relative_to(repo_root).as_posix()))

    assert all_errors == [], "Undefined Python symbols detected:\n" + "\n".join(all_errors)


def test_create_app_executes_cleanly_in_desktop_and_hosted_modes(tmp_path: Path, monkeypatch) -> None:
    import fastapi as _fa
    if not hasattr(_fa, "FastAPI"):
        class _ShimFastAPI:
            def __init__(self, title: str = "", version: str = "", lifespan=None, **kw):
                self.title = title
                self.version = version
                self.lifespan = lifespan
                self.state = types.SimpleNamespace()
                self.routes: list[object] = []
                self.middlewares: list[object] = []

            def middleware(self, _kind: str):
                def _dec(fn):
                    self.middlewares.append(fn)
                    return fn
                return _dec

            def add_middleware(self, *a, **kw):
                self.middlewares.append((a, kw))

            def include_router(self, router, **kw):
                self.routes.extend(getattr(router, "routes", []))

            def _reg(self, method: str, path: str):
                def _dec(fn):
                    self.routes.append(types.SimpleNamespace(path=path, methods={method}, endpoint=fn))
                    return fn
                return _dec

            def get(self, path: str, **kw): return self._reg("GET", path)
            def post(self, path: str, **kw): return self._reg("POST", path)
            def put(self, path: str, **kw): return self._reg("PUT", path)
            def delete(self, path: str, **kw): return self._reg("DELETE", path)
            def exception_handler(self, *_a, **_kw): return lambda fn: fn

        monkeypatch.setattr(_fa, "FastAPI", _ShimFastAPI, raising=False)
        if not hasattr(_fa, "UploadFile"):
            monkeypatch.setattr(_fa, "UploadFile", object, raising=False)
        if not hasattr(_fa, "File"):
            monkeypatch.setattr(_fa, "File", lambda default=None, **kw: default, raising=False)
        if not hasattr(_fa, "Form"):
            monkeypatch.setattr(_fa, "Form", lambda default=None, **kw: default, raising=False)
        if not hasattr(_fa, "Depends"):
            monkeypatch.setattr(_fa, "Depends", lambda dep=None: dep, raising=False)
        if not hasattr(_fa, "Header"):
            monkeypatch.setattr(_fa, "Header", lambda default=None, **kw: default, raising=False)
        if "fastapi.middleware.trustedhost" not in sys.modules:
            th_mod = types.ModuleType("fastapi.middleware.trustedhost")
            th_mod.TrustedHostMiddleware = object
            monkeypatch.setitem(sys.modules, "fastapi.middleware.trustedhost", th_mod)

    from thermoai.api import create_app

    desk_home = tmp_path / "desktop_home"
    desk_home.mkdir()
    monkeypatch.setenv("SOLARPV_HOME", str(desk_home))
    monkeypatch.delenv("SOLARPV_DEPLOY_MODE", raising=False)
    app_desktop = create_app(desk_home / "data" / "app.sqlite3")
    assert app_desktop.state.deploy_mode == "desktop"
    assert app_desktop.state.vlm_training_manager.hosted_mode is False
    assert app_desktop.state.vlm_training_manager.settings_store is app_desktop.state.settings
    desk_paths = set(app_desktop.openapi()["paths"]) if hasattr(app_desktop, "openapi") else {getattr(r, "path", "") for r in app_desktop.routes}
    assert "/api/v1/train/vlm/status" in desk_paths
    assert "/api/v1/train/feedback" in desk_paths
    assert "/api/v1/vlm/test" in desk_paths

    hosted_root = tmp_path / "hosted_data"
    hosted_root.mkdir()
    monkeypatch.setenv("SOLARPV_HOME", str(hosted_root))
    monkeypatch.setenv("SOLARPV_DEPLOY_MODE", "hosted")
    monkeypatch.setenv("SOLARPV_DATA_ROOT", str(hosted_root))
    monkeypatch.setenv("SOLARPV_API_TOKEN", "a" * 48)
    monkeypatch.setenv("SOLARPV_ALLOWED_HOSTS", "localhost,127.0.0.1")
    app_hosted = create_app(hosted_root / "app.sqlite3")
    assert app_hosted.state.deploy_mode == "hosted"
    assert app_hosted.state.vlm_training_manager.hosted_mode is True
    app_desktop.state.worker_reaper_stop.set()
    app_hosted.state.worker_reaper_stop.set()
