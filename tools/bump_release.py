"""Synchronize active release version references; dry-run by default."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("version")
parser.add_argument("--apply", action="store_true", help="Write confirmed active version updates")
args = parser.parse_args()
if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", args.version):
    parser.error("Use a four-part version, e.g. 2.13.0.12")
state = json.loads((ROOT / "PROJECT_STATE.json").read_text(encoding="utf-8"))
old = state["version"]
new = args.version
manifest = json.loads((ROOT / "FILE_MANIFEST.json").read_text(encoding="utf-8"))
# Historical records and frozen tests stay immutable.
for entry in manifest["files"]:
    path = ROOT / entry["path"]
    relative = path.relative_to(ROOT)
    if relative.parts[0] in {"tests", "docs", "reference"} or (path.suffix not in {".py", ".bat", ".ps1", ".toml"} and relative.as_posix() != "README.md"):
        continue
    data = path.read_bytes()
    if old.encode() in data:
        print(relative)
        if args.apply:
            path.write_bytes(data.replace(old.encode(), new.encode()))
if args.apply:
    print("Active sources updated. Refresh PROJECT_STATE, BUILD_INFO, canonical index, changelog and cryptographic manifest when packaging.")
else:
    print("Dry run; use --apply to change active source files.")
