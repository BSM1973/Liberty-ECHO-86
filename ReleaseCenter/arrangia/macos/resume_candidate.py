#!/usr/bin/env python3
"""Notarize only ARRANGIA's already signed, pinned 0.5.0 candidate.

Preparation is read-only qualification with GitHub credentials only. The second
command submits the same bytes once, then staples a copy after Apple accepts it.
No build, signing, installation, or product execution exists in this script.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile

import package_support as support

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import import_validated as importer

VERSION = "0.5.0"
REPOSITORY = "BSM1973/Liberty-ECHO-86"
REPOSITORY_ID = 1456985229
RELEASE_SHA = "f528e5f0ade2f70c425291ac1e7824f143e25c12"
RELEASE_RUN = 49757420147
RELEASE_JOB = 153283748533
ARTIFACT_ID = 16978786848
ARTIFACT_NAME = "ARRANGIA-macOS-release-evidence-49757420147-1"
ARTIFACT_SHA256 = "8bacfb55483fbeae6a286c16bc93c516a4d06c2158a1c10c8bc2d0fa06e8620d"
ARTIFACT_SIZE = 25220747
PIN_SHA256 = "1618c2d25716c44b82c8c40b2db48e91e9531afbed4eaa7b66b8a1758facc112"
SOURCE_SHA = "43678166c26d8c2a86f553d351943986eff2f86a"
SOURCE_MANIFEST_SHA256 = "96dd188ab9f89824098af7b1c3f157c916fdc766a4ac52d7d670035768d65a81"
CANDIDATE_NAME = "LIBERTY-arrangia-macOS-Universal-v0.5.0-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
CANDIDATE_RELATIVE = Path("release-evidence/macOS/sign") / CANDIDATE_NAME
CANDIDATE_SHA256 = "5ce8d35014f8ccf60bbafc3695aece364a2a3fd1b89b8a210022033075f8a54d"
CANDIDATE_SIZE = 25242262
FINAL_NAME = "LIBERTY-arrangia-macOS-Universal-v0.5.0-SIGNED-NOTARIZED.pkg"
APPLE_ENVIRONMENT = (
    "IOS_ASC_PRIVATE_KEY", "IOS_ASC_KEY_ID", "IOS_ASC_ISSUER_ID", "IOS_TEAM_ID",
    "APPLE_NOTARY_TEAM_ID", "APPLE_NOTARY_APPLE_ID", "APPLE_NOTARY_APP_PASSWORD",
    "APPLE_P12_PASSWORD", "APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64",
    "APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2 * 1024 * 1024,
            f"Missing or oversized evidence: {path.name}")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(value, dict), f"Invalid evidence object: {path.name}")
    return value


def write_json(path, value, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x" if exclusive else "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def load_pin():
    require(support.VERSION == VERSION and support.digest(importer.MANIFEST_PATH) == PIN_SHA256,
            "The approved-build pin changed; this candidate-only recovery is blocked")
    manifest = importer.load_manifest()
    require(manifest["version"] == VERSION and manifest["source_sha"] == SOURCE_SHA,
            "The candidate is not the currently pinned ARRANGIA source")
    return manifest


class ReleaseAPI:
    """Three GET-only endpoints for the original failed packaging attempt."""
    allowed = {
        f"repos/{REPOSITORY}/actions/runs/{RELEASE_RUN}",
        f"repos/{REPOSITORY}/actions/jobs/{RELEASE_JOB}",
        f"repos/{REPOSITORY}/actions/artifacts/{ARTIFACT_ID}",
    }

    def __init__(self):
        self.token = os.environ.get("GH_TOKEN", "").strip()
        require(bool(self.token), "GH_TOKEN is required; no offline qualification exists")

    def __call__(self, path):
        require(path in self.allowed, "Unexpected release qualification API endpoint")
        request = urllib.request.Request("https://api.github.com/" + path, method="GET", headers={
            "Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ARRANGIA-candidate-recovery"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                require(response.status == 200, "Release qualification returned a non-200 response")
                contents = response.read(2 * 1024 * 1024 + 1)
                require(len(contents) <= 2 * 1024 * 1024, "Release metadata exceeds its bound")
                result = json.loads(contents)
                require(isinstance(result, dict), "Invalid release API response")
                return result
        except urllib.error.HTTPError as error:
            raise ValueError(f"Release qualification unavailable (HTTP {error.code})") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            raise ValueError("Release qualification unavailable or invalid") from None


def qualify_release(fetch):
    run = fetch(f"repos/{REPOSITORY}/actions/runs/{RELEASE_RUN}")
    require(run.get("id") == RELEASE_RUN and run.get("head_sha") == RELEASE_SHA
            and run.get("head_branch") == "main" and run.get("event") == "push"
            and run.get("run_attempt") == 1 and run.get("status") == "completed"
            and run.get("conclusion") == "failure"
            and run.get("name") == "ARRANGIA — installers from validated v0.5.0"
            and run.get("path") == ".github/workflows/arrangia-installers.yml",
            "The original release run does not match the pinned failed attempt")
    for key in ("repository", "head_repository"):
        require(run.get(key, {}).get("full_name") == REPOSITORY
                and run.get(key, {}).get("id") == REPOSITORY_ID, "Unexpected release repository or fork")
    job = fetch(f"repos/{REPOSITORY}/actions/jobs/{RELEASE_JOB}")
    require(job.get("id") == RELEASE_JOB and job.get("run_id") == RELEASE_RUN
            and job.get("run_attempt") == 1 and job.get("head_sha") == RELEASE_SHA
            and job.get("status") == "completed" and job.get("conclusion") == "failure"
            and job.get("name") == "Import, package and notarize the validated universal binaries",
            "The original Mac job does not match the frozen candidate")
    steps = {step.get("name"): step.get("conclusion") for step in job.get("steps", [])}
    for name in ("Require exact green source runs and unexpired Mac artifact",
                 "Download the exact validated Mac archive",
                 "Verify hashes, versions, architectures and ad-hoc signatures",
                 "Validate the unsigned installer without Apple secrets",
                 "Install on the disposable Mac runner and compare the payload",
                 "Retain import, installation and notarization evidence"):
        require(steps.get(name) == "success", f"Original Mac qualification did not pass: {name}")
    require(steps.get("Sign, submit once to Apple, staple and verify") == "failure"
            and steps.get("Retain only the Apple-Accepted final installer") == "skipped",
            "The original run did not stop at the pinned signing/notary stage")
    artifact = fetch(f"repos/{REPOSITORY}/actions/artifacts/{ARTIFACT_ID}")
    origin = artifact.get("workflow_run") or {}
    require(artifact.get("id") == ARTIFACT_ID and artifact.get("name") == ARTIFACT_NAME
            and artifact.get("size_in_bytes") == ARTIFACT_SIZE
            and artifact.get("digest") == "sha256:" + ARTIFACT_SHA256
            and artifact.get("expired") is False, "The frozen candidate artifact changed or expired")
    require(origin.get("id") == RELEASE_RUN and origin.get("head_sha") == RELEASE_SHA
            and origin.get("head_branch") == "main"
            and origin.get("repository_id") == REPOSITORY_ID
            and origin.get("head_repository_id") == REPOSITORY_ID, "Foreign candidate artifact provenance")
    expiry = dt.datetime.fromisoformat(artifact["expires_at"].replace("Z", "+00:00"))
    require(expiry.tzinfo is not None and expiry > dt.datetime.now(dt.timezone.utc),
            "The frozen candidate artifact retention period ended")
    return {"repository": REPOSITORY, "source_sha": RELEASE_SHA, "run_id": RELEASE_RUN,
            "job_id": RELEASE_JOB, "run_attempt": 1, "artifact_id": ARTIFACT_ID,
            "artifact_sha256": ARTIFACT_SHA256, "qualified": True}


def validate_archive_members(archive):
    seen = set()
    entries = archive.infolist()
    require(0 < len(entries) <= 200 and sum(e.file_size for e in entries) <= 100 * 1024 * 1024,
            "Candidate evidence archive exceeds its bounds")
    for entry in entries:
        name = entry.orig_filename
        require(name == entry.filename and name and not any(ord(c) < 32 for c in name)
                and "\\" not in name and ":" not in name and not name.startswith("/"),
                "Unsafe evidence ZIP path")
        parts = name.rstrip("/").split("/")
        require(all(p not in ("", ".", "..") for p in parts), "Unsafe evidence ZIP traversal")
        require(name.casefold() not in seen, "Duplicate evidence ZIP path")
        seen.add(name.casefold())
        mode = entry.external_attr >> 16
        require(stat.S_IFMT(mode) in (0, stat.S_IFREG, stat.S_IFDIR)
                and not (mode & 0o7000) and not (entry.flag_bits & 1), "Unsafe evidence ZIP object")
        require(entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                "Unsupported evidence compression")
        require(parts[0] in ("approved", "release-evidence"), "Unexpected evidence archive root")
    require(CANDIDATE_RELATIVE.as_posix().casefold() in seen and "approved/source-manifest.json" in seen,
            "The frozen candidate or its source manifest is absent")


def verify_candidate(path):
    require(path.is_file() and not path.is_symlink() and path.name == CANDIDATE_NAME
            and path.stat().st_size == CANDIDATE_SIZE and support.digest(path) == CANDIDATE_SHA256,
            "The signed candidate is not the exact pinned PKG; no rebuild or substitution is permitted")


def verify_frozen_evidence(root):
    verify_candidate(root / CANDIDATE_RELATIVE)
    for relative in ("approved/source-manifest.json", "release-evidence/macOS/sign/source-manifest.json",
                     "release-evidence/macOS/unsigned/source-manifest.json"):
        require(support.digest(root / relative) == SOURCE_MANIFEST_SHA256,
                "Frozen source-manifest bytes differ from the qualified candidate")
    manifest = read_json(root / "approved/source-manifest.json")
    require(manifest.get("approved_build_sha256") == PIN_SHA256 and manifest.get("source_sha") == SOURCE_SHA,
            "The candidate manifest used a different binary pin")
    sign = root / "release-evidence/macOS/sign"
    for path in root.rglob("*"):
        require(not path.is_symlink(), "Symlink in frozen evidence")
        require(not path.name.startswith(("notary-submission", "notary-submit", "notary-wait", "notary-log"))
                and path.name != "release-result.json" and "SIGNED-NOTARIZED" not in path.name,
                "The candidate already has submission or acceptance evidence; inspect its existing ID")
    require(read_json(sign / "process-result.json") == {"mode": "sign", "exit_code": 1},
            "Unexpected original sign/notary process result")
    for relative in ("release-evidence/macOS/unsigned/process-result.json",
                     "release-evidence/macOS/install/process-result.json"):
        require(read_json(root / relative).get("exit_code") == 0, "Original package/install gate failed")
    for relative in ("release-evidence/macOS/install/installed-files.json",
                     "release-evidence/macOS/sign/package-structure.json",
                     "release-evidence/macOS/sign/package-entitlements-before-notary.json",
                     "release-evidence/macOS/sign/approved-unchanged.json"):
        require(read_json(root / relative).get("status") == "passed", "Original payload/signature gate failed")
    return manifest


def native_command(arguments, log, timeout=120):
    result = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(result.stdout, encoding="utf-8")
    require(result.returncode == 0, f"Native verification failed: {log.name}")
    return result.stdout


def package_team(package, evidence, prefix, expected=None):
    signature = native_command(["/usr/sbin/pkgutil", "--check-signature", str(package)],
                               evidence / f"{prefix}-installer-signature.log")
    teams = re.findall(r"Developer ID Installer: [^\n]+ \(([A-Z0-9]{10})\)", signature)
    require(len(teams) == 1 and (expected is None or teams[0] == expected),
            "Installer Developer ID team is absent or different")
    return teams[0]


def verify_package(package, source_manifest, evidence, prefix, expected_team=None):
    require(sys.platform == "darwin", "Real package verification requires macOS")
    team = package_team(package, evidence, prefix, expected_team)
    pin = load_pin()
    listed = {item["path"]: item for item in source_manifest["files"]}
    with tempfile.TemporaryDirectory(prefix="arrangia-candidate-check-") as temporary:
        work = Path(temporary)
        expanded = work / "expanded"
        native_command(["/usr/sbin/pkgutil", "--expand-full", str(package), str(expanded)],
                       evidence / f"{prefix}-expand.log")
        support.files(expanded)  # Reject links and special files before further inspection.
        require(not list(expanded.rglob("Scripts")), "Candidate contains unexpected installer scripts")
        roots = work / "roots"
        payload_hashes = {}
        for kind in (*support.FORMATS, "documentation"):
            payload = expanded / f"arrangia-{kind}.pkg/Payload"
            actual = support.files(payload)
            if kind in support.FORMATS:
                destination = support.FORMATS[kind]
                bundle = payload / destination
                source_prefix = destination.name + "/"
                expected = {str(destination / name[len(source_prefix):]): item
                            for name, item in listed.items() if name.startswith(source_prefix)}
                require(set(actual) == set(expected), f"Unexpected signed payload files: {kind}")
                for name, item in expected.items():
                    # Developer ID signing necessarily replaces these two files.
                    if name.endswith(("/MacOS/ARRANGIA", "/_CodeSignature/CodeResources")):
                        continue
                    require(support.digest(actual[name]) == item["sha256"]
                            and actual[name].stat().st_size == item["size"],
                            f"Unsigned payload content changed: {name}")
                importer.inspect_mac_plist((bundle / "Contents/Info.plist").read_bytes(), destination.name, pin)
                importer.inspect_macho((bundle / "Contents/MacOS/ARRANGIA").read_bytes())
                for architecture in ("x86_64", "arm64"):
                    display = native_command(["/usr/bin/codesign", "--display", "--verbose=4",
                        "--architecture", architecture, str(bundle)], evidence / f"{prefix}-{kind}-{architecture}-signature.log")
                    require(re.search(r"^TeamIdentifier=" + re.escape(team) + r"$", display, re.MULTILINE),
                            f"Bundle signing team differs from installer: {kind}/{architecture}")
            else:
                expected = {str(support.DOC_DIR / name) for name in support.DOCS}
                require(set(actual) == expected, "Unexpected installer documentation files")
                for name in support.DOCS:
                    digest = SOURCE_MANIFEST_SHA256 if name == "source-manifest.json" else listed[name]["sha256"]
                    require(support.digest(payload / support.DOC_DIR / name) == digest,
                            f"Installer documentation changed: {name}")
            payload_hashes.update({kind + "/" + name: support.digest(path) for name, path in actual.items()})
            # inspect() supplies the existing receipt/choice/non-relocation and
            # directory-mode gates; the independent checks above anchor bytes.
            shutil.copytree(payload, roots / kind, copy_function=shutil.copy2)
        structure = support.inspect(expanded, roots)
        entitlements = support.verify_package_entitlements(expanded)
    result = {"status": "passed", "team_id": team, "structure": structure,
              "entitlements": entitlements, "payload_sha256": payload_hashes}
    write_json(evidence / f"{prefix}-package-check.json", result)
    return result


def prepare(archive, output, evidence):
    require(not any(os.environ.get(name) for name in APPLE_ENVIRONMENT),
            "Candidate preparation must run without Apple credentials")
    require(not output.exists(), "Prepared output already exists; it must not be overwritten")
    require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size == ARTIFACT_SIZE
            and support.digest(archive) == ARTIFACT_SHA256, "The evidence ZIP is not the pinned GitHub artifact")
    pin = load_pin()
    source_qualification = importer.qualify_sources(pin, "macos", importer.GitHubAPI())
    release_qualification = qualify_release(ReleaseAPI())
    evidence.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".arrangia-resume-", dir=output.parent) as temporary:
        staged = Path(temporary) / "prepared"
        staged.mkdir()
        with zipfile.ZipFile(archive) as source:
            validate_archive_members(source)
            source.extractall(staged)
        manifest = verify_frozen_evidence(staged)
        checked = verify_package(staged / CANDIDATE_RELATIVE, manifest, evidence, "prepared")
        result = {"schema_version": 1, "product": "ARRANGIA", "version": VERSION,
                  "status": "passed", "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                  "source_sha": SOURCE_SHA, "source_manifest_sha256": SOURCE_MANIFEST_SHA256,
                  "approved_build_sha256": PIN_SHA256, "candidate_sha256": CANDIDATE_SHA256,
                  "candidate_size": CANDIDATE_SIZE, "candidate_relative": CANDIDATE_RELATIVE.as_posix(),
                  "release_qualification": release_qualification,
                  "source_qualification": source_qualification, "package_check": checked,
                  "recompiled": False, "resigned": False}
        write_json(staged / "prepared.json", result, exclusive=True)
        write_json(evidence / "prepare-result.json", result, exclusive=True)
        staged.rename(output)
    return result


def submission_id(response):
    value = response.get("id") if isinstance(response, dict) else None
    require(isinstance(value, str) and str(uuid.UUID(value)) == value.lower(),
            "Apple returned no canonical submission ID; do not upload again")
    return value.lower()


def record_submission(response, evidence):
    identifier = submission_id(response)
    path = evidence / "notary-submission-id.txt"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(identifier + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    write_json(evidence / "notary-submission-record.json", {
        "id": identifier, "candidate": CANDIDATE_NAME, "candidate_sha256": CANDIDATE_SHA256,
        "original_release_run": RELEASE_RUN, "automatic_resubmission": False}, exclusive=True)
    return identifier


def submit_once(api, package, evidence, wait_seconds):
    require(60 <= wait_seconds <= 1800, "Apple wait must be bounded between 60 and 1800 seconds")
    require(not any(evidence.glob("notary-submi*")),
            "A local submission attempt exists; inspect its ID instead of uploading again")
    api.verify_team(evidence / "notary-team-info.json", evidence / "notary-team-info.stderr.log", timeout=60)
    api.require_history(CANDIDATE_NAME, evidence / "notary-history.json",
                        evidence / "notary-history.stderr.log", timeout=120)
    verify_candidate(package)
    write_json(evidence / "notary-submission-attempt.json", {
        "started_at": dt.datetime.now(dt.timezone.utc).isoformat(), "candidate": CANDIDATE_NAME,
        "candidate_sha256": CANDIDATE_SHA256, "submit_attempts": 1,
        "automatic_resubmission": False}, exclusive=True)
    try:
        response = api.run("submit", [str(package)], evidence / "notary-submit.json",
                           evidence / "notary-submit.stderr.log", timeout=300)
    except BaseException as error:
        # A transport error may still return an Apple ID. Persist that ID before
        # stopping, even though no automatic wait/retry is permitted in this case.
        response = getattr(error, "response", None)
        if response is None and (evidence / "notary-submit.json").is_file():
            try:
                response = read_json(evidence / "notary-submit.json")
            except (ValueError, OSError):
                pass
        try:
            record_submission(response, evidence)
        except (ValueError, TypeError, AttributeError):
            pass
        raise
    identifier = record_submission(response, evidence)
    print(f"Apple submission recorded: {identifier}", flush=True)
    response = api.run("wait", [identifier, "--timeout", f"{wait_seconds}s"],
                       evidence / "notary-wait.json", evidence / "notary-wait.stderr.log",
                       timeout=wait_seconds + 30)
    require(response.get("id") == identifier and response.get("status") == "Accepted",
            f"Apple did not accept submission {identifier}; no qualified output will be produced")
    log = api.run("log", [identifier], evidence / "notary-log.json",
                  evidence / "notary-log.stderr.log", timeout=60)
    require(log.get("jobId") == identifier and log.get("status") == "Accepted"
            and log.get("archiveFilename") == CANDIDATE_NAME and log.get("sha256") == CANDIDATE_SHA256,
            "The Apple acceptance log does not identify the exact signed candidate")
    return identifier


def notarize(prepared, output, evidence, wait_seconds=1500):
    load_pin()
    manifest = verify_frozen_evidence(prepared)
    proof = read_json(prepared / "prepared.json")
    require(proof.get("schema_version") == 1 and proof.get("status") == "passed"
            and proof.get("source_sha") == SOURCE_SHA and proof.get("approved_build_sha256") == PIN_SHA256
            and proof.get("source_manifest_sha256") == SOURCE_MANIFEST_SHA256
            and proof.get("candidate_sha256") == CANDIDATE_SHA256
            and proof.get("release_qualification", {}).get("artifact_sha256") == ARTIFACT_SHA256,
            "Candidate preparation proof is missing or different")
    checked = proof.get("package_check") or {}
    team = support.normalize_apple_team_id(checked.get("team_id", ""))
    require(checked.get("status") == "passed" and isinstance(checked.get("payload_sha256"), dict),
            "Native package verification is missing")
    package = prepared / CANDIDATE_RELATIVE
    evidence.mkdir(parents=True, exist_ok=True)
    final = output / FINAL_NAME
    require(not final.exists(), "Qualified output already exists; no replacement is allowed")
    package_team(package, evidence, "before-submit", team)
    from notary_api import NotaryAPI
    with NotaryAPI(expected_team_id=team, proof_directory=evidence) as api:
        identifier = submit_once(api, package, evidence, wait_seconds)
    # The API key file has been deleted before stapling or final inspection.
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".arrangia-staple-", dir=output) as temporary:
        stapled = Path(temporary) / "ARRANGIA-notarized.pkg"
        shutil.copy2(package, stapled)
        native_command(["/usr/bin/xcrun", "stapler", "staple", str(stapled)], evidence / "staple.log")
        native_command(["/usr/bin/xcrun", "stapler", "validate", str(stapled)], evidence / "staple-validate.log")
        gatekeeper = native_command(["/usr/sbin/spctl", "--assess", "--type", "install", "--verbose=2", str(stapled)],
                                    evidence / "gatekeeper.log")
        require("accepted" in gatekeeper and "source=Notarized Developer ID" in gatekeeper,
                "Gatekeeper did not identify a notarized Developer ID installer")
        final_check = verify_package(stapled, manifest, evidence, "final", team)
        require(final_check["payload_sha256"] == checked["payload_sha256"],
                "Stapling changed the signed package payload")
        verify_candidate(package)  # Preserve the exact pre-submission evidence.
        final_hash = support.digest(stapled)
        stapled.rename(final)
    checksum = final_hash + "  " + FINAL_NAME + "\n"
    final.with_suffix(final.suffix + ".sha256").write_text(checksum, encoding="utf-8")
    (evidence / "qualified-package.sha256").write_text(checksum, encoding="utf-8")
    shutil.copy2(prepared / "approved/source-manifest.json", output / "ARRANGIA-macOS-source-manifest.json")
    result = {"schema_version": 1, "status": "Accepted", "product": "ARRANGIA", "version": VERSION,
              "submission_id": identifier, "source_sha": SOURCE_SHA, "candidate_sha256": CANDIDATE_SHA256,
              "installer": FINAL_NAME, "installer_sha256": final_hash, "installer_size": final.stat().st_size,
              "source_manifest_sha256": SOURCE_MANIFEST_SHA256, "approved_build_sha256": PIN_SHA256,
              "original_release": proof["release_qualification"], "stapled": True, "gatekeeper": True,
              "runtime_entitlements_verified": True, "recompiled": False, "resigned": False}
    write_json(output / "ARRANGIA-macOS-provenance.json", result, exclusive=True)
    write_json(evidence / "release-result.json", result, exclusive=True)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write(f"signed_pkg={final}\nsubmission_id={identifier}\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preparing = commands.add_parser("prepare")
    preparing.add_argument("--artifact-zip", type=Path, required=True)
    preparing.add_argument("--output", type=Path, required=True)
    preparing.add_argument("--evidence-dir", type=Path, required=True)
    submitting = commands.add_parser("notarize")
    submitting.add_argument("--prepared", type=Path, required=True)
    submitting.add_argument("--output-dir", type=Path, required=True)
    submitting.add_argument("--evidence-dir", type=Path, required=True)
    submitting.add_argument("--wait-seconds", type=int, default=1500)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.artifact_zip.resolve(), args.output.resolve(), args.evidence_dir.resolve())
            print("Exact signed ARRANGIA candidate prepared; no Apple credentials or submission used.")
        else:
            result = notarize(args.prepared.resolve(), args.output_dir.resolve(), args.evidence_dir.resolve(), args.wait_seconds)
            print(f"Apple Accepted, stapled and verified: {result['installer']}")
    except Exception as error:
        print(f"ARRANGIA candidate recovery stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
