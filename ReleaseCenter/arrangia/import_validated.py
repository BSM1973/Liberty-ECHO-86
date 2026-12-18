#!/usr/bin/env python3
"""Import only ARRANGIA's pinned, qualified binaries; never build or execute them.

CLI qualification always calls GitHub's read-only API. There is deliberately no
offline flag, environment bypass, latest-artifact search, or rebuild fallback.
Unit tests inject API responses into the pure qualification function instead.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

MANIFEST_PATH = Path(__file__).with_name("approved-build.json")
NOTICES = {"INSTALLATION.md", "JUCE-LICENSE.md", "Inter-FONT-LICENSE.txt"}
MAC_BUNDLES = ("ARRANGIA.component", "ARRANGIA.vst3", "ARRANGIA.app")
WINDOWS_BINARY = "ARRANGIA.vst3/Contents/x86_64-win/ARRANGIA.vst3"


class ImportRejected(RuntimeError):
    """The input is not the exact, still available, approved distribution."""


def require(condition, message):
    if not condition:
        raise ImportRejected(message)


def load_manifest():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    require(manifest.get("schema_version") == 1, "Unsupported approved-build schema")
    require(manifest.get("product") == "ARRANGIA", "Foreign approved product")
    require(manifest.get("source_repository") == "BSM1973/Liberty-Arrangia", "Foreign source repository")
    return manifest


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class GitHubAPI:
    """GET only, fixed GitHub API origin; credentials are never logged."""

    def __init__(self):
        self.token = os.environ.get("GH_TOKEN", "").strip()
        require(bool(self.token), "GH_TOKEN is required for qualification; no offline fallback")

    def __call__(self, path):
        require(path.startswith("repos/BSM1973/Liberty-Arrangia/actions/"), "Unexpected API path")
        request = urllib.request.Request(
            "https://api.github.com/" + path,
            headers={"Authorization": "Bearer " + self.token,
                     "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "Liberty-ARRANGIA-qualified-binary-import"},
            method="GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                require(response.status == 200, "GitHub qualification returned a non-200 response")
                content = response.read(2 * 1024 * 1024 + 1)
                require(len(content) <= 2 * 1024 * 1024, "Unexpectedly large GitHub metadata response")
                value = json.loads(content)
                require(isinstance(value, dict), "Invalid GitHub metadata response")
                return value
        except urllib.error.HTTPError as error:
            raise ImportRejected(f"GitHub qualification unavailable (HTTP {error.code}); no release") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            raise ImportRejected("GitHub qualification unavailable or invalid; no release") from None


def qualify_sources(manifest, platform, fetch):
    """Validate both exact successful runs and this platform's unexpired artifact."""
    repo = manifest["source_repository"]
    sha = manifest["source_sha"]
    runs = {}
    repository_id = None
    for label, expected in manifest["qualification_runs"].items():
        run = fetch(f"repos/{repo}/actions/runs/{expected['id']}")
        require(isinstance(run, dict), f"Invalid {label} run metadata")
        source = run.get("repository") or {}
        head = run.get("head_repository") or {}
        require(run.get("id") == expected["id"]
                and run.get("name") == expected["name"]
                and run.get("path") == expected["workflow_path"], f"Unexpected {label} workflow identity/path")
        require(source.get("full_name") == repo and head.get("full_name") == repo,
                f"Unexpected {label} source repository or fork")
        require(isinstance(source.get("id"), int) and source["id"] == head.get("id"),
                f"Unexpected {label} source repository ID")
        require(repository_id is None or repository_id == source["id"], "Qualification repositories disagree")
        repository_id = source["id"]
        require(run.get("head_sha") == sha
                and run.get("head_branch") == manifest["source_branch"]
                and run.get("event") == manifest["source_event"], f"Unapproved {label} source SHA/branch/event")
        require(run.get("status") == "completed" and run.get("conclusion") == "success",
                f"The exact {label} qualification run is not successfully completed; no release")
        runs[label] = {"id": expected["id"], "name": expected["name"],
                       "workflow_path": expected["workflow_path"], "head_sha": sha,
                       "event": run["event"], "head_branch": run["head_branch"],
                       "status": run["status"], "conclusion": run["conclusion"],
                       "run_attempt": run.get("run_attempt"),
                       "url": f"https://github.com/{repo}/actions/runs/{expected['id']}"}

    expected_artifact = manifest["artifacts"][platform]
    artifact = fetch(f"repos/{repo}/actions/artifacts/{expected_artifact['id']}")
    require(isinstance(artifact, dict), "Invalid artifact metadata")
    origin = artifact.get("workflow_run") or {}
    require(artifact.get("id") == expected_artifact["id"]
            and artifact.get("name") == expected_artifact["name"], "Unexpected artifact ID/name")
    require(artifact.get("expired") is False, "The approved artifact expired; no fallback or rebuild")
    require(origin.get("id") == manifest["qualification_runs"]["native"]["id"]
            and origin.get("head_sha") == sha
            and origin.get("head_branch") == manifest["source_branch"]
            and origin.get("repository_id") == repository_id
            and origin.get("head_repository_id") == repository_id,
            "The artifact does not belong to the exact qualified source/run")
    try:
        expiry = dt.datetime.fromisoformat(artifact["expires_at"].replace("Z", "+00:00"))
        require(expiry.tzinfo is not None and expiry > dt.datetime.now(dt.timezone.utc),
                "The approved artifact retention period ended")
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ImportRejected("Missing or invalid artifact expiration metadata") from None
    require(isinstance(artifact.get("size_in_bytes"), int) and artifact["size_in_bytes"] > 0,
            "Empty or invalid approved artifact")
    return {"runs": runs, "artifact": {**expected_artifact,
            "workflow_run_id": origin["id"], "expires_at": artifact["expires_at"],
            "github_artifact_size": artifact["size_in_bytes"],
            "api_url": f"https://api.github.com/repos/{repo}/actions/artifacts/{artifact['id']}"}}


def allowed_files(platform):
    files = set(NOTICES)
    if platform == "windows":
        files.update({"ARRANGIA.exe", "ArrangiaPluginScanner.exe", WINDOWS_BINARY, "ARRANGIA.vst3/Contents/Resources/moduleinfo.json"})
    else:
        for bundle in MAC_BUNDLES:
            files.update(f"{bundle}/Contents/{path}" for path in
                         ("Info.plist", "PkgInfo", "MacOS/ARRANGIA", "_CodeSignature/CodeResources"))
        files.update({"ARRANGIA.vst3/Contents/Resources/moduleinfo.json",
                      "ARRANGIA.app/Contents/Resources/RecentFilesMenuTemplate.nib", "ARRANGIA.app/Contents/MacOS/ArrangiaPluginScanner"})
    return files


def optional_icon_files(platform):
    if platform == "macos":
        return {f"{bundle}/Contents/Resources/AppIcon.icns" for bundle in MAC_BUNDLES}
    return {"ARRANGIA.vst3/desktop.ini", "ARRANGIA.vst3/Plugin.ico"}


def validate_zip_members(archive, platform, expected):
    """Check every path and object type before any extraction, including ditto."""
    prefix = expected["root_prefix"]
    required = allowed_files(platform)
    allowed = required | optional_icon_files(platform)
    allowed_dirs = {""}
    for path in allowed:
        allowed_dirs.update(str(p) for p in PurePosixPath(path).parents if str(p) != ".")
    files, seen = {}, set()
    entries = archive.infolist()
    require(0 < len(entries) <= 100, "Unexpected archive entry count")
    require(sum(entry.file_size for entry in entries) <= 100 * 1024 * 1024, "Archive payload exceeds approved bounds")
    for entry in entries:
        name = entry.orig_filename
        require(name == entry.filename and name and not any(ord(c) < 32 for c in name), "Unsafe ZIP name")
        require(not name.startswith(("/", "\\")) and "\\" not in name and ":" not in name,
                f"Unsafe ZIP path: {name!r}")
        segments = name.rstrip("/").split("/")
        require(all(segment not in ("", ".", "..") for segment in segments), f"Unsafe ZIP path: {name!r}")
        require(name.startswith(prefix), "Wrong platform archive root")
        relative = name[len(prefix):].rstrip("/")
        key = relative.casefold()
        require(key not in seen, f"Duplicate or case-colliding ZIP entry: {name}")
        seen.add(key)
        mode = entry.external_attr >> 16
        kind = stat.S_IFMT(mode)
        require(not (mode & 0o7000), "Special permissions are not allowed in the archive")
        require(kind in (0, stat.S_IFREG, stat.S_IFDIR), f"Links/special ZIP objects are forbidden: {name}")
        require(not (entry.flag_bits & 1), "Encrypted ZIP entries are forbidden")
        require(entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "Unexpected ZIP compression")
        if entry.is_dir():
            require(kind in (0, stat.S_IFDIR) and relative in allowed_dirs, f"Unexpected ZIP directory: {name}")
            require(entry.file_size == 0, "Directory contains unexpected ZIP data")
        else:
            require(kind in (0, stat.S_IFREG) and relative in allowed, f"Unexpected ZIP payload: {name}")
            require(entry.file_size > 0, f"Empty required payload: {name}")
            if platform == "macos":
                expected_mode = 0o755 if relative.endswith(("/MacOS/ARRANGIA", "/MacOS/ArrangiaPluginScanner")) else 0o644
                require(stat.S_IMODE(mode) == expected_mode, f"Unexpected Mac file permissions: {name}")
            files[relative] = entry
    require(required <= set(files) <= allowed, "Archive is missing a required product file or notice")
    return files


def inspect_mac_plist(contents, bundle, manifest):
    try:
        info = plistlib.loads(contents)
    except (ValueError, plistlib.InvalidFileException, TypeError):
        raise ImportRejected(f"Invalid bundle Info.plist: {bundle}") from None
    require(isinstance(info, dict), f"Invalid bundle Info.plist: {bundle}")
    require(info.get("CFBundleIdentifier") == manifest["bundle_identifier"], f"Foreign bundle identifier: {bundle}")
    require(info.get("CFBundleExecutable") == "ARRANGIA" and info.get("CFBundleName") == "ARRANGIA",
            f"Foreign bundle executable/name: {bundle}")
    require(info.get("CFBundleVersion") == manifest["version"]
            and info.get("CFBundleShortVersionString") == manifest["version"], f"Wrong bundle version: {bundle}")
    require(info.get("CFBundlePackageType") == ("APPL" if bundle.endswith(".app") else "BNDL"),
            f"Wrong bundle format: {bundle}")
    if bundle.endswith(".component"):
        components = info.get("AudioComponents")
        require(isinstance(components, list) and len(components) == 1 and isinstance(components[0], dict),
                "Unexpected AU component count")
        require(all(components[0].get(key) == value for key, value in manifest["audio_unit"].items()),
                "Wrong AU type/subtype/manufacturer/version")
    return {"identifier": info["CFBundleIdentifier"], "version": info["CFBundleVersion"]}


def inspect_macho(contents):
    require(len(contents) >= 48, "Truncated Mach-O universal header")
    magic, count = struct.unpack_from(">II", contents)
    require(magic == 0xCAFEBABE and count == 2, "Expected the exact two-architecture universal Mach-O format")
    architectures = []
    for index in range(count):
        cpu, _, offset, size, _ = struct.unpack_from(">5I", contents, 8 + index * 20)
        require(cpu in (0x1000007, 0x100000C), "Unexpected Mach-O architecture")
        require(offset >= 48 and size >= 32 and offset + size <= len(contents), "Invalid Mach-O slice bounds")
        header = struct.unpack_from("<8I", contents, offset)
        require(header[0] == 0xFEEDFACF and header[1] == cpu, "Mismatched Mach-O slice header")
        require(header[4] <= 128 and header[5] <= size - 32, "Invalid Mach-O load command bounds")
        position, end = offset + 32, offset + 32 + header[5]
        minimum = None
        for _ in range(header[4]):
            require(position + 8 <= end, "Truncated Mach-O load command")
            command, length = struct.unpack_from("<II", contents, position)
            require(length >= 8 and position + length <= end, "Invalid Mach-O load command")
            if command == 0x32:
                require(length >= 24, "Truncated Mach-O build version")
                system, minimum = struct.unpack_from("<II", contents, position + 8)
                require(system == 1, "Mach-O slice is not macOS")
            position += length
        require(minimum == 11 << 16, "Unexpected macOS deployment minimum")
        architectures.append("x86_64" if cpu == 0x1000007 else "arm64")
    require(set(architectures) == {"x86_64", "arm64"}, "Missing macOS architecture")
    return architectures


def inspect_pe(contents):
    require(len(contents) >= 64 and contents[:2] == b"MZ", "Invalid Windows executable header")
    offset = struct.unpack_from("<I", contents, 60)[0]
    require(64 <= offset <= len(contents) - 24 and contents[offset:offset + 4] == b"PE\0\0", "Invalid PE header")
    machine, sections = struct.unpack_from("<HH", contents, offset + 4)
    optional_size = struct.unpack_from("<H", contents, offset + 20)[0]
    require(machine == 0x8664 and 0 < sections <= 32, "Expected Windows x64 PE binary")
    require(optional_size >= 112 and offset + 24 + optional_size + sections * 40 <= len(contents),
            "Truncated PE optional header/sections")
    require(struct.unpack_from("<H", contents, offset + 24)[0] == 0x20B, "Expected PE32+ optional header")
    return "x86_64"


def inspect_archive(path, platform, manifest):
    expected = manifest["artifacts"][platform]
    require(sha256_file(path) == expected["sha256"], "Archive SHA256 differs from the approved immutable artifact")
    with zipfile.ZipFile(path) as archive:
        members = validate_zip_members(archive, platform, expected)
        hashes = {}
        binary_checks = {}
        for relative, entry in members.items():
            data = archive.read(entry)  # Also validates each ZIP entry's CRC.
            hashes[relative] = {"path": relative, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            if platform == "macos" and relative.endswith("/Contents/Info.plist"):
                bundle = relative.split("/")[0]
                binary_checks[bundle] = inspect_mac_plist(data, bundle, manifest)
            if platform == "macos" and relative.endswith("/MacOS/ARRANGIA"):
                inspect_macho(data)
            if platform == "windows" and relative in ("ARRANGIA.exe", "ArrangiaPluginScanner.exe", WINDOWS_BINARY):
                binary_checks[relative] = {"architecture": inspect_pe(data)}
        # moduleinfo.json intentionally remains byte-identical. JUCE's generated
        # VST3 metadata contains trailing commas and is not strict JSON.
        return {"files": hashes, "binary_checks": binary_checks}


def run_native_check(command):
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    require(result.returncode == 0, f"Native validation failed: {command[0]}: {result.stderr.strip()[:1200]}")
    return (result.stdout + result.stderr).strip()


def verify_extracted(root, files):
    actual = set()
    for path in root.rglob("*"):
        require(not path.is_symlink(), f"Extracted link is forbidden: {path.name}")
        require(path.is_file() or path.is_dir(), f"Extracted special object is forbidden: {path.name}")
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
    require(actual == set(files), "Extracted file set differs from the approved ZIP")
    for relative, expected in files.items():
        path = root / relative
        require(path.stat().st_size == expected["size"] and sha256_file(path) == expected["sha256"],
                f"Extracted bytes changed: {relative}")


def import_platform(manifest, platform, input_dir, output, fetch):
    qualified = qualify_sources(manifest, platform, fetch)
    input_dir, output = Path(input_dir), Path(output)
    require(input_dir.is_dir(), "--input must be the artifact download directory")
    archive_path = input_dir / manifest["artifacts"][platform]["filename"]
    require(archive_path.is_file() and not archive_path.is_symlink(), "The exact approved ZIP is missing; no fallback")
    require(not output.exists() and not output.is_symlink(), "Output already exists; preserve the previous approved import")
    if platform == "macos":
        require(sys.platform == "darwin", "macOS imports require ditto, codesign and lipo on a macOS runner")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".arrangia-import-", dir=output.parent) as temp:
        stage = Path(temp)
        # Validate and extract one private copy, so an input replaced between
        # checks cannot turn ditto into an unchecked archive extractor.
        frozen_archive = stage / "distribution.zip"
        shutil.copyfile(archive_path, frozen_archive)
        inspected = inspect_archive(frozen_archive, platform, manifest)
        ready = stage / "approved"
        if platform == "macos":
            extracted = stage / "extracted"
            extracted.mkdir()
            run_native_check(["/usr/bin/ditto", "-x", "-k", str(frozen_archive.resolve()), str(extracted.resolve())])
            prefix = manifest["artifacts"][platform]["root_prefix"].rstrip("/")
            (extracted / prefix).rename(ready)
        else:
            ready.mkdir()
            with zipfile.ZipFile(frozen_archive) as archive:
                members = validate_zip_members(archive, platform, manifest["artifacts"][platform])
                for relative, entry in members.items():
                    destination = ready / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as source, destination.open("xb") as target:
                        shutil.copyfileobj(source, target)
        verify_extracted(ready, inspected["files"])
        native_checks = {}
        if platform == "macos":
            for bundle in MAC_BUNDLES:
                path = ready / bundle
                executable = path / "Contents/MacOS/ARRANGIA"
                require(stat.S_IMODE(executable.stat().st_mode) == 0o755, "ditto did not preserve executable permissions")
                archs = run_native_check(["/usr/bin/lipo", "-archs", str(executable)]).split()
                require(len(archs) == 2 and set(archs) == {"x86_64", "arm64"}, "lipo rejected universal architecture")
                native_checks[bundle] = {"architectures": archs,
                    "signature_verification": run_native_check(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(path)])}
        source_manifest = {
            "schema_version": 1, "product": manifest["product"], "version": manifest["version"],
            "platform": platform, "source_repository": manifest["source_repository"],
            "source_sha": manifest["source_sha"], "juce_revision": manifest["juce_revision"],
            "qualification_runs": qualified["runs"], "artifact": qualified["artifact"],
            "approved_build_sha256": sha256_file(MANIFEST_PATH),
            "files": [inspected["files"][name] for name in sorted(inspected["files"])],
            "validation": {"api_qualified": True, "archive_sha256_verified": True,
                           "binary_headers": inspected["binary_checks"], "native_checks": native_checks,
                           "imported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()},
        }
        (ready / "source-manifest.json").write_text(json.dumps(source_manifest, indent=2) + "\n", encoding="utf-8")
        # Publishing the approved directory is the final step. A rejected input
        # never leaves a partially imported product available to signing jobs.
        require(not output.exists(), "Output appeared during import; refusing to replace it")
        ready.rename(output)
    return source_manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=("macos", "windows"))
    parser.add_argument("--expected-version", help="block before API access unless the approved pin matches this release version")
    parser.add_argument("--input", type=Path, help="directory containing the exact inner distribution ZIP")
    parser.add_argument("--output", type=Path, help="new approved directory (must not already exist)")
    parser.add_argument("--qualify-only", action="store_true", help="verify the two runs and artifact via GitHub API; extract nothing")
    args = parser.parse_args(argv)
    if not args.qualify_only and (args.input is None or args.output is None):
        parser.error("--input and --output are required for an import")
    if args.qualify_only and (args.input is not None or args.output is not None):
        parser.error("--qualify-only does not take --input or --output")
    try:
        manifest = load_manifest()
        if args.expected_version is not None:
            require(manifest.get("version") == args.expected_version,
                    f"The approved build is not ARRANGIA {args.expected_version}; update the complete qualified pin before release")
        api = GitHubAPI()
        if args.qualify_only:
            qualified = qualify_sources(manifest, args.platform, api)
            print(json.dumps({"product": manifest["product"], "version": manifest["version"],
                              "platform": args.platform, "qualified": True, **qualified}, indent=2))
        else:
            result = import_platform(manifest, args.platform, args.input, args.output, api)
            print(f"Imported exact qualified {result['product']} {result['version']} {args.platform}: {len(result['files'])} files. No recompilation.")
        return 0
    except (ImportRejected, OSError, ValueError, struct.error, zipfile.BadZipFile, subprocess.TimeoutExpired) as error:
        print(f"ARRANGIA import blocked: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
