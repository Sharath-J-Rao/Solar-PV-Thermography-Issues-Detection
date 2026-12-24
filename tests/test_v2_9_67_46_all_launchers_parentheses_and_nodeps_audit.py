"""Regression guards for v2.9.67.46 (cp0012): All 12 `.bat` and 6 `.ps1` launcher/installer scripts."""
from __future__ import annotations

import re
from pathlib import Path


def test_all_12_batch_scripts_have_balanced_blocks_valid_gotos_and_no_unquoted_paths_in_if_blocks() -> None:
    root = Path(__file__).resolve().parents[1]
    bat_files = sorted(root.glob("*.bat"))
    assert len(bat_files) == 12

    safe_scalar_vars = {
        "ERRORLEVEL", "LAUNCH_EXIT", "APP_VERSION", "RUNTIME_DEPS_REV",
        "COMPOSE_ARGS", "RANDOM", "STOP_ERR", "ORT_RESTORED_EXTRA",
    }

    for bf in bat_files:
        txt = bf.read_text(encoding="utf-8")
        lines = txt.splitlines()
        labels: set[str] = set()
        gotos: list[tuple[int, str]] = []
        depth = 0

        for idx, raw_ln in enumerate(lines, 1):
            ln = raw_ln.strip()
            if not ln or ln.lower().startswith("rem ") or ln.lower() == "rem":
                continue
            if ln.startswith(":"):
                labels.add(ln.split()[0].lower())
                continue
            for gm in re.finditer(r"\bgoto\s+:?([A-Za-z0-9_]+)", ln, flags=re.I):
                gotos.append((idx, ":" + gm.group(1).lower()))

            # Neutralize double-quoted strings, `echo(`, and escaped `^(` / `^)` before counting block parentheses
            stripped = re.sub(r'"[^"]*"', '""', ln)
            stripped = re.sub(r"\becho\(", "echo ", stripped, flags=re.I)
            stripped = stripped.replace("^(", "").replace("^)", "")

            eff_depth = depth - (1 if stripped.startswith(")") else 0)
            if eff_depth > 0:
                for vm in re.finditer(r"%([A-Za-z0-9_]+)%", stripped):
                    vname = vm.group(1)
                    assert vname.upper() in safe_scalar_vars, (
                        f"Unquoted path/string variable %{vname}% inside parenthesized block in {bf.name}:{idx} "
                        f"will crash cmd.exe when path contains parentheses like D:\\Sharath(DONT DELETE)\\..."
                    )
            depth += stripped.count("(") - stripped.count(")")

        assert depth == 0, f"Unbalanced parentheses ({depth}) in {bf.name}"
        for ln_no, target in gotos:
            if target != ":eof":
                assert target in labels, f"Missing goto label {target} at {bf.name}:{ln_no}"


def test_launcher_no_deps_ban_apostrophe_safety_and_docker_updater_guards() -> None:
    root = Path(__file__).resolve().parents[1]
    launch_txt = (root / "Launch_Solar_PV_Thermography_Detection_App.bat").read_text(encoding="utf-8")
    assert "--no-deps" not in launch_txt
    assert "'%INSTALL_DIR%" not in launch_txt
    assert "$env:SOLARPV_HOME" in launch_txt

    train_bat = (root / "Install_Training_Components.bat").read_text(encoding="utf-8")
    assert "r'%INSTALL_DIR%'" not in train_bat
    assert "Path(sys.argv[1])" in train_bat

    upd_bat = (root / "Update_Hosted_Docker.bat").read_text(encoding="utf-8")
    assert "docker info" in upd_bat
    assert 'if not exist ".env"' in upd_bat
    assert "docker-compose.multi.yml" in upd_bat
