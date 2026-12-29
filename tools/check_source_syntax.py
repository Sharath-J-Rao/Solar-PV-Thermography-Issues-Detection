"""Validate all production Python modules and embedded JavaScript without importing Torch."""
import ast
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
files = list((ROOT / "thermoai").rglob("*.py")) + list(ROOT.glob("*.py"))
for path in files:
    ast.parse(path.read_bytes(), filename=str(path), feature_version=(3, 10))
html = (ROOT / "thermoai/web/index.html").read_text(encoding="utf-8")
count = 0
for script in re.finditer(r"<script(?:\s[^>]*)?>(.*?)</script>", html, re.S | re.I):
    if not script.group(1).strip() or "application/json" in script.group(0).split(">", 1)[0]:
        continue
    with tempfile.NamedTemporaryFile(suffix=".js", delete=False) as handle:
        handle.write(script.group(1).encode("utf-8"))
        temp = Path(handle.name)
    try:
        subprocess.run(["node", "--check", str(temp)], check=True, timeout=30)
    finally:
        temp.unlink(missing_ok=True)
    count += 1
print(f"Checked {len(files)} Python modules and {count} inline scripts.")
