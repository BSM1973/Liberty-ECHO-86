#!/usr/bin/env python3
"""Read-only package checks, plus pkgbuild's explicit non-relocation setting."""
import argparse
import hashlib
import json
import plistlib
from pathlib import Path
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET

VERSION = "0.5.0"
DOC_DIR = Path("Library/Application Support/Liberty Music Software/ARRANGIA")
FORMATS = {
    "au": Path("Library/Audio/Plug-Ins/Components/ARRANGIA.component"),
    "vst3": Path("Library/Audio/Plug-Ins/VST3/ARRANGIA.vst3"),
    "standalone": Path("Applications/ARRANGIA.app"),
}
DOCS = ("INSTALLATION.md", "JUCE-LICENSE.md", "Inter-FONT-LICENSE.txt", "source-manifest.json")
HOSTING_ENTITLEMENT = "com.apple.security.cs.disable-library-validation"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def normalize_apple_team_id(value):
    team_id = value.strip()
    require(re.fullmatch(r"[A-Z0-9]{10}", team_id) is not None,
            "APPLE_NOTARY_TEAM_ID must contain exactly 10 uppercase letters or digits after trimming outer whitespace")
    return team_id


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files(root):
    found = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), f"Symlink not allowed: {path}")
        if path.is_file():
            found[path.relative_to(root).as_posix()] = path
        else:
            require(path.is_dir(), f"Unexpected file type: {path}")
    return found


def verify_input(root):
    manifest = json.loads((root / "source-manifest.json").read_text())
    approved_path = Path(__file__).resolve().parents[1] / "approved-build.json"
    approved = json.loads(approved_path.read_text())
    require(manifest.get("schema_version") == 1, "Unsupported approved manifest")
    require(manifest.get("product") == "ARRANGIA" and manifest.get("version") == VERSION,
            "Approved product/version mismatch")
    require(manifest.get("platform") == "macos", "Approved platform must be macos")
    require(manifest.get("validation", {}).get("api_qualified") is True,
            "The approved artifact was not qualified by the importer")
    require(manifest.get("validation", {}).get("archive_sha256_verified") is True,
            "The source archive hash was not verified")
    require(manifest.get("approved_build_sha256") == digest(approved_path),
            "The importer used a different approved-build manifest")
    for key in ("product", "version", "source_repository", "source_sha", "juce_revision"):
        require(manifest.get(key) == approved[key], f"Approved provenance mismatch: {key}")
    for label, expected in approved["qualification_runs"].items():
        run = manifest.get("qualification_runs", {}).get(label, {})
        require(all(run.get(k) == v for k, v in expected.items()) and
                run.get("head_sha") == approved["source_sha"] and
                run.get("head_branch") == approved["source_branch"] and
                run.get("event") == approved["source_event"] and
                run.get("status") == "completed" and run.get("conclusion") == "success",
                f"Qualification proof mismatch: {label}")
    artifact = manifest.get("artifact", {})
    require(all(artifact.get(k) == v for k, v in approved["artifacts"]["macos"].items()) and
            artifact.get("workflow_run_id") == approved["qualification_runs"]["native"]["id"],
            "Qualification proof does not identify the exact approved macOS artifact")
    listed = manifest.get("files", [])
    require(isinstance(listed, list) and bool(listed), "Manifest has no files")
    actual = files(root)
    actual.pop("source-manifest.json")
    expected = {item["path"]: item for item in listed}
    require(len(expected) == len(listed) and set(expected) == set(actual),
            "Approved file set differs from source-manifest.json")
    for name, path in actual.items():
        item = expected[name]
        require(path.stat().st_size == item["size"] and digest(path) == item["sha256"],
                f"Approved file changed: {name}")
    require(set(p.name for p in root.iterdir()) ==
            {p.name for p in FORMATS.values()} | set(DOCS), "Unexpected approved top-level entry")
    bundles = []
    for kind, destination in FORMATS.items():
        bundle = root / destination.name
        with (bundle / "Contents/Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        require(info.get("CFBundleIdentifier") == "com.libertymusicsoftware.arrangia",
                f"Unexpected bundle ID: {bundle.name}")
        require(info.get("CFBundleShortVersionString") == VERSION and info.get("CFBundleVersion") == VERSION,
                f"Unexpected bundle version: {bundle.name}")
        executable = bundle / "Contents/MacOS" / info["CFBundleExecutable"]
        require(executable.is_file() and executable.stat().st_mode & 0o111,
                f"Missing executable permissions: {executable}")
        arches = subprocess.check_output(["/usr/bin/lipo", "-archs", str(executable)], text=True).split()
        require(set(arches) == {"x86_64", "arm64"}, f"Bundle is not universal: {bundle.name}")
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
        if kind == "au":
            components = info.get("AudioComponents", [])
            require(any(c.get("type") == "aumu" and c.get("subtype") == "Arng" and
                        c.get("manufacturer") == "Lbms" for c in components), "AU identity mismatch")
        bundles.append({"name": bundle.name, "architectures": sorted(arches), "version": VERSION})
    return {"status": "passed", "files_checked": len(actual), "bundles": bundles,
            "source_manifest_sha256": digest(root / "source-manifest.json")}


def verify_entitlements(bundle, kind):
    """Inspect each signed Mach-O slice; only the standalone may host foreign code.

    No product code is executed. A valid signature alone does not establish that
    Hardened Runtime permits loading third-party instruments.
    """
    require(kind in FORMATS and bundle.name == FORMATS[kind].name,
            "Unexpected bundle for entitlement verification")
    executable = bundle / "Contents/MacOS/ARRANGIA"
    architectures = subprocess.check_output(
        ["/usr/bin/lipo", "-archs", str(executable)], text=True).split()
    require(len(architectures) == 2 and set(architectures) == {"x86_64", "arm64"},
            f"Entitlement verification requires the universal bundle: {bundle.name}")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    slices = []
    for architecture in sorted(architectures):
        display = subprocess.run(
            ["/usr/bin/codesign", "--display", "--verbose=4", "--architecture", architecture, str(bundle)],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        signature = display.stdout + display.stderr
        require(re.search(r"^CodeDirectory .*\bflags=[^\n]*\bruntime\b", signature, re.MULTILINE),
                f"Hardened Runtime missing: {bundle.name}/{architecture}")
        require("Authority=Developer ID Application:" in signature and
                re.search(r"^Timestamp=\S", signature, re.MULTILINE),
                f"Developer ID signature or secure timestamp missing: {bundle.name}/{architecture}")
        displayed = subprocess.run(
            ["/usr/bin/codesign", "--display", "--architecture", architecture,
             "--entitlements", "-", "--xml", str(bundle)],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            entitlements = plistlib.loads(displayed.stdout) if displayed.stdout.strip() else {}
        except (plistlib.InvalidFileException, ValueError, TypeError) as error:
            raise ValueError(f"Invalid signed entitlements: {bundle.name}/{architecture}") from error
        expected = {HOSTING_ENTITLEMENT} if kind == "standalone" else set()
        require(isinstance(entitlements, dict) and set(entitlements) == expected and
                all(entitlements[key] is True for key in expected),
                f"Unexpected signed entitlements: {bundle.name}/{architecture}; "
                "library validation may only be disabled for ARRANGIA.app")
        slices.append({"architecture": architecture, "hardened_runtime": True,
                       "developer_id": True, "secure_timestamp": True, "entitlements": entitlements})
    return {"status": "passed", "bundle": bundle.name, "format": kind, "slices": slices}


def verify_package_entitlements(expanded):
    """Check the signed bundles extracted from the actual product PKG."""
    bundles = [verify_entitlements(expanded / f"arrangia-{kind}.pkg" / "Payload" / destination, kind)
               for kind, destination in FORMATS.items()]
    return {"status": "passed", "product": "ARRANGIA", "version": VERSION,
            "method": "codesign inspection of both architectures in the expanded PKG", "bundles": bundles}


def set_relocation(path, expected):
    with path.open("rb") as stream:
        entries = plistlib.load(stream)
    require(isinstance(entries, list) and len(entries) == 1,
            "pkgbuild must detect exactly the expected top-level bundle")
    require(entries[0].get("RootRelativeBundlePath") == expected,
            "pkgbuild detected a different bundle location")
    # All three formats share the JUCE product bundle ID. Never search for or
    # move an installed sibling format when applying one component package.
    entries[0]["BundleIsRelocatable"] = False
    entries[0]["BundleIsVersionChecked"] = True
    entries[0]["BundleOverwriteAction"] = "upgrade"
    with path.open("wb") as stream:
        plistlib.dump(entries, stream)
    return {"bundle": expected, "relocatable": False}


def inspect(expanded, roots):
    distribution = ET.parse(expanded / "Distribution").getroot()
    def active_relocation(element):
        return any(len(node) or node.attrib or (node.text or "").strip()
                   for tag in ("relocate", "locator") for node in element.findall(".//" + tag))
    require(not active_relocation(distribution),
            "Product installer must not relocate bundles")
    choices = {node.attrib["id"]: node for node in distribution.findall("choice")}
    require(set(choices) == {"arrangia-" + k for k in (*FORMATS, "documentation")},
            "Incorrect installer format choices")
    for kind in FORMATS:
        choice = choices["arrangia-" + kind]
        require(choice.get("start_selected", "true") == "true" and choice.get("enabled", "true") != "false",
                f"Format cannot be selected: {kind}")
    checked = []
    for kind in (*FORMATS, "documentation"):
        component = expanded / f"arrangia-{kind}.pkg"
        package = ET.parse(component / "PackageInfo").getroot()
        require(package.get("identifier") == f"com.libertymusicsoftware.arrangia.{kind}",
                f"Incorrect receipt ID: {kind}")
        require(package.get("version") == VERSION and package.get("install-location") == "/",
                f"Incorrect package version/location: {kind}")
        require(not active_relocation(package), f"Relocatable component: {kind}")
        require(all(path.stat().st_mode & 0o055 == 0o055 for path in (roots / kind).rglob("*") if path.is_dir()),
                f"Package contains directories inaccessible to other users: {kind}")
        source_files, payload_files = files(roots / kind), files(component / "Payload")
        require(set(source_files) == set(payload_files), f"Unexpected payload files: {kind}")
        for name, source in source_files.items():
            require(digest(source) == digest(payload_files[name]), f"Payload changed: {kind}/{name}")
        checked.append({"format": kind, "receipt": package.get("identifier"), "files_checked": len(source_files)})
    return {"status": "passed", "relocation": False, "components": checked}


def verify_installed(approved):
    checked = 0
    for kind, destination in FORMATS.items():
        source_files, installed_files = files(approved / destination.name), files(Path("/") / destination)
        require(set(source_files) == set(installed_files), f"Installed file set mismatch: {kind}")
        for name, source in source_files.items():
            require(digest(source) == digest(installed_files[name]), f"Installed file changed: {kind}/{name}")
            if source.stat().st_mode & 0o111:
                require(installed_files[name].stat().st_mode & 0o111, f"Installed executable lost mode: {name}")
            checked += 1
    for name in DOCS:
        require(digest(approved / name) == digest(Path("/") / DOC_DIR / name), f"Installed notice changed: {name}")
        checked += 1
    return {"status": "passed", "files_checked": checked, "package_version": VERSION,
            "method": "real macOS Installer, all formats; exact SHA256 and executable-mode checks"}


def check_notary_history(history, candidate):
    require(candidate in (f"LIBERTY-arrangia-macOS-Universal-v{VERSION}-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg",
                          f"LIBERTY-arrangia-macOS-Universal-v{VERSION}-CANDIDATE-NOT-FOR-DISTRIBUTION-3560f9e.pkg",
                          f"LIBERTY-arrangia-macOS-Universal-v{VERSION}-CANDIDATE-NOT-FOR-DISTRIBUTION-c86b79b.pkg",
                          f"LIBERTY-arrangia-macOS-Universal-v{VERSION}-CANDIDATE-NOT-FOR-DISTRIBUTION-144d204.pkg"),
            "Unexpected notarization candidate name")
    require(isinstance(history, dict) and isinstance(history.get("history"), list),
            "Invalid Apple submission history schema; submission is blocked")
    previous_invalid = []
    for record in history["history"]:
        require(isinstance(record, dict) and
                all(isinstance(record.get(key), str) and record[key].strip() for key in ("id", "name", "status")),
                "Invalid Apple history record; submission is blocked")
        try:
            uuid.UUID(record["id"])
        except ValueError:
            raise ValueError("Invalid Apple submission ID in history; submission is blocked") from None
        if record["name"] != candidate:
            continue
        require(record["status"] == "Invalid",
                f"Apple submission already exists: ID {record['id']}, status {record['status']}. "
                "Inspect that submission; no new upload is permitted.")
        previous_invalid.append(record["id"])
    return {"status": "passed", "candidate": candidate,
            "history_records_checked": len(history["history"]), "previous_invalid_ids": previous_invalid}


def redact_notary_text(text, secrets):
    values = sorted({value for value in secrets if value}, key=len, reverse=True)

    def replace(value):
        for secret in values:
            value = value.replace(secret, "[REDACTED]")
        return value

    def scrub(value):
        if isinstance(value, str):
            return replace(value)
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, dict):
            return {replace(key): scrub(item) for key, item in value.items()}
        return value

    try:
        return json.dumps(scrub(json.loads(text)), indent=2, ensure_ascii=False) + "\n"
    except (ValueError, TypeError):
        # A usage error or interrupted JSON response may contain escaped values.
        for secret in values:
            for encoded in (secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]):
                text = text.replace(encoded, "[REDACTED]")
        return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify-input", "verify-entitlements", "verify-package-entitlements",
                                            "set-relocation", "inspect", "verify-installed", "notary-history"))
    parser.add_argument("path", type=Path)
    parser.add_argument("extra", nargs="?")
    args = parser.parse_args()
    if args.command == "verify-input":
        result = verify_input(args.path)
    elif args.command == "verify-entitlements":
        result = verify_entitlements(args.path, args.extra)
    elif args.command == "verify-package-entitlements":
        result = verify_package_entitlements(args.path)
    elif args.command == "set-relocation":
        result = set_relocation(args.path, args.extra)
    elif args.command == "inspect":
        result = inspect(args.path, Path(args.extra))
    elif args.command == "notary-history":
        result = check_notary_history(json.loads(args.path.read_text()), args.extra)
    else:
        result = verify_installed(args.path)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
