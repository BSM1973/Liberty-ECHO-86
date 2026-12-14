#!/usr/bin/env python3
"""Import the exact qualified Spectral binaries; never build or execute them."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import zipfile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_archive(archive, checksums):
    matches = []
    for line in checksums.read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"([a-fA-F0-9]{64})\s+\*?(.+)", line.strip())
        require(match is not None, "Malformed source SHA256SUMS")
        if match[2] == archive.name:
            matches.append(match[1].lower())
    require(len(matches) == 1, "Expected one source archive checksum")
    digest = sha256(archive)
    require(digest == matches[0], "Source archive SHA256 mismatch")
    with zipfile.ZipFile(archive) as source:
        seen = set()
        for info in source.infolist():
            path = PurePosixPath(info.filename)
            require(not path.is_absolute() and ".." not in path.parts
                    and "\\" not in info.filename and info.filename not in seen
                    and path.parts and path.parts[0] in {"Liberty-Spectral-Studio", "__MACOSX"},
                    "Unsafe or duplicate source archive path")
            require(not stat.S_ISLNK(info.external_attr >> 16), "Unexpected source archive symlink")
            seen.add(info.filename)
        require(source.testzip() is None, "Source archive CRC failure")
    return digest


def check_manifest(manifest, item, platform):
    source_sha = item["windows_source_ref"] if platform == "windows" else item["source_ref"]
    source_run = item["windows_source_run"] if platform == "windows" else item["qualification_runs"][0]
    expected = {
        "schema": 1,
        "product": item["product_name"],
        "version": item["version"],
        "source_repo": item["repository"],
        "source_sha": source_sha,
        "build_run": source_run,
        "platform": "macOS" if platform == "macos" else "Windows",
        "architecture": "universal" if platform == "macos" else "x64",
    }
    for key, value in expected.items():
        require(manifest.get(key) == value, f"Unapproved BUILD.json field: {key}")
    return expected


def file_inventory(root):
    result = []
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "Unexpected imported symlink")
        if path.is_file():
            result.append({"path": path.relative_to(root).as_posix(),
                           "bytes": path.stat().st_size, "sha256": sha256(path)})
    require(bool(result), "Empty imported distribution")
    return result


def copy_extras(root, extras, version):
    # 0.1.2 removes the optional Demucs integration. Reject an outdated source
    # payload instead of silently publishing its retired installation helpers.
    if version != "0.1.1":
        retired = {"install-stem-engine.py", "stem_engine.py"}
        require(not any(path.name in retired for path in root.rglob("*")),
                "Retired Demucs helper is present in the qualified distribution")
    extras.mkdir()
    for name in ("README.md", "BUILD.json"):
        shutil.copy2(root / name, extras / name)
    shutil.copytree(root / "docs", extras / "docs")
    if version == "0.1.1":
        shutil.copytree(root / "scripts", extras / "scripts")


def source_qualification(item, platform):
    if item.get("qualification_mode") == "reviewed-windows-only-fix":
        return item[f"{platform}_qualification"]
    if item["version"] == "0.1.1":
        return (item["windows_qualification"] if platform == "windows" else
                {"run_conclusion": "success", "required_jobs": ["Audio regression tests",
                 "Interface and real audio workflow", "macOS universal AU VST3 Standalone"]})
    return {"run_conclusion": "success", "required_jobs": [
        "Audio regression tests", "Interface and real audio workflow",
        "macOS universal AU VST3 Standalone", "Windows x64 VST3 Standalone"]}


def verify_mac_bundle(bundle, version, kind):
    require(bundle.is_dir(), f"Missing {kind} bundle")
    with (bundle / "Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    require(info["CFBundleShortVersionString"] == version, f"Wrong {kind} version")
    executable = info["CFBundleExecutable"]
    require(isinstance(executable, str) and executable == Path(executable).name
            and executable not in {"", ".", ".."}, "Unsafe executable name")
    binary = bundle / "Contents/MacOS" / executable
    require(binary.is_file() and os.access(binary, os.X_OK), "Missing executable permissions")
    subprocess.run(["/usr/bin/lipo", str(binary), "-verify_arch", "arm64", "x86_64"], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(bundle)], check=True)
    if kind == "AU":
        require(any(c.get("type") == "aufx" and c.get("subtype") == "Lssp"
                    and c.get("manufacturer") == "Lbms" for c in info.get("AudioComponents", [])),
                "Wrong Spectral Audio Unit identity")
    elif kind == "VST3":
        require((bundle / "Contents/Resources/moduleinfo.json").is_file(), "Missing VST3 module metadata")
    elif kind == "Standalone":
        require(bool(info.get("NSMicrophoneUsageDescription")), "Standalone lacks microphone usage description")


def verify_windows_binary(path):
    with path.open("rb") as stream:
        header = stream.read(64)
        require(len(header) == 64 and header[:2] == b"MZ", "Missing Windows executable header")
        stream.seek(struct.unpack_from("<I", header, 0x3C)[0])
        signature = stream.read(6)
    require(signature == b"PE\x00\x00\x64\x86", "Windows executable is not x86-64")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("macos", "windows"))
    args = parser.parse_args()
    catalog = json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))
    item = catalog["spectral-studio"]
    platform = "macOS-universal" if args.platform == "macos" else "Windows-x64"
    archive = Path("approved-distribution") / f"Liberty-Spectral-Studio-{platform}.zip"
    digest = check_archive(archive, archive.parent / "SHA256SUMS")
    extracted = Path("imported-spectral")
    require(not extracted.exists(), "Import destination must be fresh")
    extracted.mkdir()
    if args.platform == "macos":
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(extracted)], check=True)
    else:
        with zipfile.ZipFile(archive) as source:
            source.extractall(extracted)
    root = extracted / "Liberty-Spectral-Studio"
    manifest = json.loads((root / "BUILD.json").read_text(encoding="utf-8-sig"))
    approved = check_manifest(manifest, item, args.platform)
    inventory = file_inventory(root)
    incoming = Path("incoming")
    incoming.mkdir(exist_ok=False)
    name = item["product_name"]
    if args.platform == "macos":
        for ext, kind, output in [("component", "AU", "au.zip"), ("vst3", "VST3", "vst3.zip"),
                                  ("app", "Standalone", "app.zip")]:
            bundle = root / f"{name}.{ext}"
            verify_mac_bundle(bundle, item["version"], kind)
            subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(bundle), str(incoming / output)], check=True)
            subprocess.run(["/usr/bin/unzip", "-tq", str(incoming / output)], check=True)
    else:
        binary = root / f"{name}.vst3/Contents/x86_64-win/{name}.vst3"
        standalone = root / f"{name}.exe"
        verify_windows_binary(binary)
        verify_windows_binary(standalone)
        require((root / f"{name}.vst3/Contents/Resources/moduleinfo.json").is_file(), "Missing VST3 module metadata")
        # Standard layout for the existing Inno packager, copied byte for byte.
        target = incoming / "binaries"
        (target / "VST3").mkdir(parents=True)
        (target / "Standalone").mkdir()
        shutil.copytree(root / f"{name}.vst3", target / "VST3" / f"{name}.vst3")
        shutil.copy2(standalone, target / "Standalone" / standalone.name)
    extras = incoming / "extras"
    copy_extras(root, extras, item["version"])
    provenance = {
        "schema": 1, "source": approved,
        "qualification_url": f"https://github.com/{item['repository']}/actions/runs/{approved['build_run']}",
        "qualification": source_qualification(item, args.platform),
        "artifact_id": item[f"{args.platform}_distribution_artifact"],
        "source_archive": {"name": archive.name, "sha256": digest},
        "files_before_signing": inventory,
        "recompiled": False,
    }
    if item.get("qualification_mode") == "reviewed-windows-only-fix":
        provenance["source_difference_review"] = {
            "base_sha": item["source_ref"], "corrected_sha": item["windows_source_ref"],
            "files": ["CMakeLists.txt", ".github/workflows/build.yml"],
            "scope": "Windows-only DPI compile definition and Windows-only CI selection; native/DSP/UI source unchanged",
        }
    (incoming / "SOURCE-PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: exact {platform} {item['version']} from {approved['source_sha']}, SHA256 {digest}; no recompilation")


if __name__ == "__main__":
    main()
