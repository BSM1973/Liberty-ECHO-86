#!/usr/bin/env python3
"""Preserve the exact qualified Vocal Studio Windows installer."""
import hashlib
import json
from pathlib import Path
import shutil

root = Path("approved-windows")
item = json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))["vocal-studio"]
manifest = json.loads((root / "source-manifest.json").read_text(encoding="utf-8-sig"))
if (manifest["version"] != item["version"] or manifest["commit"] != item["source_ref"]
        or str(manifest["run_id"]) != str(item["qualification_runs"][0])
        or manifest["platform"] != "Windows-x64"
        or not any(b["format"] == "VST3" and b["architecture"] == "x86_64" for b in manifest["bundles"])):
    raise SystemExit("Wrong Windows source manifest")
source = root / "Liberty-Vocal-Studio-1.0.2-Windows-x64.exe"
digest = hashlib.sha256(source.read_bytes()).hexdigest()
expected = (root / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").split()[0].lower()
if digest != expected or digest != item["windows_installer_sha256"]:
    raise SystemExit("Windows installer SHA256 mismatch")
out = Path("release-output")
out.mkdir(exist_ok=False)
name = f"LIBERTY-vocal-studio-Windows-x64-v{item['version']}-UNSIGNED.exe"
shutil.copyfile(source, out / name)
(out / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="utf-8")
(out / "WINDOWS-PROVENANCE.json").write_text(json.dumps({
    "source": item["repository"], "source_sha": item["source_ref"],
    "build_run": item["qualification_runs"][0], "package_run": item["windows_source_run"],
    "qualification_run": item["installer_qualification_run"],
    "artifact_id": item["windows_distribution_artifact"], "sha256": digest,
    "recompiled": False, "authenticode_signed": False
}, indent=2) + "\n", encoding="utf-8")
print(f"PASS: preserved qualified Windows installer {name}, SHA256 {digest}")
