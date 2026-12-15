"""Import exact green Vocal Studio release artifacts. No source or plugin code executed."""
import hashlib
import json
import pathlib
import plistlib
import stat
import subprocess

root = pathlib.Path("approved-distribution")
name = "LIBERTY VOCAL STUDIO"
manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

require(manifest["schema"] == 1 and manifest["version"] == "1.0.2" and
        manifest["commit"] == "6f2c153c649991127f0e0aa72c4bccfa545164af" and
        manifest["run_id"] == "49351495534" and manifest["platform"] == "macOS-arm64" and
        manifest["product"] == name, "Wrong approved source")
expected = {"AU": (f"AU/{name}.component", "au.zip"),
            "VST3": (f"VST3/{name}.vst3", "vst3.zip")}
require(len(manifest["bundles"]) == 2, "Wrong bundle count")
incoming = pathlib.Path("incoming")
incoming.mkdir(exist_ok=False)
seen = set()
for entry in manifest["bundles"]:
    fmt = entry["format"]
    require(fmt in expected and fmt not in seen and entry["architecture"] == "arm64", "Wrong format or architecture")
    seen.add(fmt)
    path, archive = expected[fmt]
    require(entry["path"] == path, "Unexpected bundle path")
    bundle = root / path
    require(bundle.is_dir() and not bundle.is_symlink(), "Missing bundle")
    actual = {p.relative_to(root).as_posix() for p in bundle.rglob("*") if p.is_file()}
    listed = {f["path"] for f in entry["files"]}
    require(actual == listed and len(listed) == len(entry["files"]) and bool(actual), "File set mismatch")
    for f in entry["files"]:
        p = root / f["path"]
        require(p.is_relative_to(bundle) and ".." not in p.parts and not p.is_symlink(), "Invalid path")
        require(p.stat().st_size == f["bytes"] and hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"],
                f"Hash mismatch: {p}")
    with (bundle / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    require(info["CFBundleShortVersionString"] == "1.0.2", "Wrong bundle version")
    exe = bundle / "Contents" / "MacOS" / info["CFBundleExecutable"]
    require(exe.is_file(), "Missing executable")
    require(subprocess.check_output(["/usr/bin/lipo", "-archs", str(exe)], text=True).strip() == "arm64",
            "Wrong architecture")
    if fmt == "AU":
        require(any(c["type"] == "aumf" and c["subtype"] == "Lvst" and c["manufacturer"] == "Lbms"
                    for c in info["AudioComponents"]), "Wrong AU identity")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(bundle), str(incoming / archive)], check=True)
    subprocess.run(["/usr/bin/unzip", "-tq", str(incoming / archive)], check=True)
    print(f"Verified frozen {fmt}: {len(actual)} files, ARM64")
print("Exact validated binaries imported without recompilation.")
