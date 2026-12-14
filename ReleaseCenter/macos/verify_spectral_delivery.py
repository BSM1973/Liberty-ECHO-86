#!/usr/bin/env python3
"""Verify one existing Spectral delivery; never create or modify a package."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile


REPOSITORY = "BSM1973/Liberty-ECHO-86"
RELEASE_SHA = "4c3df78bd6116228126a2a0738acfa121e1f9a23"
RELEASE_RUN = 49324388968
RELEASE_JOB = 151776389924
ARTIFACT_ID = 16772733954
ARTIFACT_NAME = "LIBERTY-spectral-studio-macOS-SIGNED-NOTARIZED"
ARTIFACT_SHA256 = "fe8cfe0eeccca1a9a830fc49ad91a9ad3f20be854f008d7397ee7f6324d920eb"
PACKAGE_NAME = "LIBERTY-spectral-studio-macOS-Universal-v0.1.2-SIGNED-NOTARIZED.pkg"
PACKAGE_SHA256 = "e8c565b8fc3d3ced01fa54fbbc4edd866c2e17725ded952eb6c2347383fcb299"
NOTARIZATION_ID = "e52ee2f0-39ed-4827-be60-7a6acdfffa5a"
SOURCE_SHA = "f3c465740e721f4dd6d86f2bf1a87d1656edd473"
SOURCE_RUN = 49320016646
SOURCE_ARTIFACT = 16773606538
SOURCE_ARCHIVE_SHA256 = "519e5fd22799530cd6ce91ddff4e8e6506339727cdae6fd0886d2d4b813ef529"
FAILED_STEP = "Verify downloaded signed package"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        require(urlsplit(new_url).scheme == "https", "Non-HTTPS artifact redirect")
        redirected = super().redirect_request(request, response, code, message, headers, new_url)
        # GitHub redirects the ZIP request to signed storage. Its token must
        # never be forwarded to the storage host.
        if redirected is not None and urlsplit(new_url).netloc != urlsplit(request.full_url).netloc:
            redirected.remove_header("Authorization")
        return redirected


def github_get(endpoint, destination=None):
    token = os.environ.get("GH_TOKEN")
    require(bool(token), "A read-only GitHub token is required")
    request = Request(f"https://api.github.com/repos/{REPOSITORY}/{endpoint}", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Liberty-Spectral-Delivery-Verification"})
    for attempt in range(4):
        try:
            with build_opener(SafeRedirect()).open(request, timeout=90) as response:
                if destination is None:
                    return json.load(response)
                with destination.open("wb") as output:
                    shutil.copyfileobj(response, output)
                return None
        except (HTTPError, URLError) as error:
            retryable = not isinstance(error, HTTPError) or error.code in {404, 429, 500, 502, 503, 504}
            if not retryable or attempt == 3:
                raise RuntimeError("Unable to retrieve the pinned GitHub evidence") from None
            print(f"Retrying the pinned GitHub download ({attempt + 1}/3)", flush=True)
            time.sleep(5)


def verify_original_evidence(run, job, artifact):
    require(run["id"] == RELEASE_RUN and run["head_sha"] == RELEASE_SHA
            and run["head_branch"] == "main" and run["event"] == "push"
            and run["repository"]["full_name"] == REPOSITORY
            and run["head_repository"]["full_name"] == REPOSITORY
            and run["path"] == ".github/workflows/liberty-release-center.yml"
            and run["status"] == "completed" and run["conclusion"] == "failure",
            "The original release run does not match the reviewed failed-download incident")
    require(job["id"] == RELEASE_JOB and job["run_id"] == RELEASE_RUN
            and job["head_sha"] == RELEASE_SHA and job["status"] == "completed"
            and job["conclusion"] == "failure", "The original Mac job does not match")
    steps = job["steps"]
    require([step["name"] for step in steps if step["conclusion"] == "failure"] == [FAILED_STEP],
            "The original Mac job failed outside the reviewed download step")
    for name in ("Apple Developer ID signing and notarization", "Check final package and record SHA256",
                 "Publish only Apple-Accepted signed installer"):
        matching = [step for step in steps if step["name"] == name]
        require(len(matching) == 1 and matching[0]["conclusion"] == "success",
                f"The original required step did not succeed: {name}")
    require(artifact["id"] == ARTIFACT_ID and artifact["name"] == ARTIFACT_NAME
            and not artifact["expired"] and artifact["digest"] == "sha256:" + ARTIFACT_SHA256
            and artifact["workflow_run"]["id"] == RELEASE_RUN
            and artifact["workflow_run"]["head_sha"] == RELEASE_SHA
            and artifact["workflow_run"]["head_branch"] == "main",
            "The existing delivery artifact does not match its original run and digest")


def verify_archive(archive, directory):
    require(sha256(archive) == ARTIFACT_SHA256, "Downloaded artifact ZIP SHA256 mismatch")
    with zipfile.ZipFile(archive) as source:
        expected = {PACKAGE_NAME, PACKAGE_NAME + ".sha256", "RELEASE-PROVENANCE.json"}
        require(len(source.namelist()) == 3 and set(source.namelist()) == expected,
                "Unexpected or duplicate delivery ZIP members")
        checksum = source.read(PACKAGE_NAME + ".sha256").decode("utf-8-sig").split()
        require(checksum == [PACKAGE_SHA256, PACKAGE_NAME], "Published package checksum record mismatch")
        provenance = json.loads(source.read("RELEASE-PROVENANCE.json"))
        package = directory / PACKAGE_NAME
        with source.open(PACKAGE_NAME) as incoming, package.open("wb") as outgoing:
            shutil.copyfileobj(incoming, outgoing)
    require(sha256(package) == PACKAGE_SHA256, "Downloaded PKG SHA256 mismatch")
    expected_source = {"schema": 1, "product": "Liberty Spectral Studio", "version": "0.1.2",
                       "source_repo": "BSM1973/Liberty-Spectral-Studio", "source_sha": SOURCE_SHA,
                       "build_run": SOURCE_RUN, "platform": "macOS", "architecture": "universal"}
    require(provenance["source"] == expected_source and provenance["artifact_id"] == SOURCE_ARTIFACT
            and provenance["source_archive"]["sha256"] == SOURCE_ARCHIVE_SHA256
            and provenance["recompiled"] is False, "Original native source provenance mismatch")
    delivery = provenance["delivery"]
    require(delivery["filename"] == PACKAGE_NAME and delivery["sha256"] == PACKAGE_SHA256
            and delivery["apple_status"] == "Accepted" and delivery["notarization_id"] == NOTARIZATION_ID
            and all(delivery[key] is True for key in (
                "stapler_validated", "gatekeeper_validated", "installer_signature_validated")),
            "Original Apple acceptance and package validation evidence mismatch")
    return package, provenance


def verify_package(package):
    commands = {
        "installer_signature": ["/usr/sbin/pkgutil", "--check-signature", str(package)],
        "stapled_ticket": ["/usr/bin/xcrun", "stapler", "validate", str(package)],
        "gatekeeper": ["/usr/sbin/spctl", "--assess", "--type", "install", "--verbose=2", str(package)],
    }
    results = {}
    for name, command in commands.items():
        result = subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
        results[name] = {"passed": True, "output": result.stdout.strip()}
    require("Developer ID Installer:" in results["installer_signature"]["output"],
            "The package lacks the expected Developer ID Installer signature")
    require("source=Notarized Developer ID" in results["gatekeeper"]["output"],
            "Gatekeeper did not identify a notarized Developer ID package")
    require(sha256(package) == PACKAGE_SHA256, "Verification changed the existing PKG")
    return results


def main():
    require(sys.platform == "darwin", "Final package verification requires macOS")
    require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY, "Unexpected verification repository")
    run = github_get(f"actions/runs/{RELEASE_RUN}")
    job = github_get(f"actions/jobs/{RELEASE_JOB}")
    artifact = github_get(f"actions/artifacts/{ARTIFACT_ID}")
    verify_original_evidence(run, job, artifact)
    with tempfile.TemporaryDirectory(prefix="spectral-existing-delivery-", dir=os.environ.get("RUNNER_TEMP")) as temporary:
        directory = Path(temporary)
        archive = directory / "original-artifact.zip"
        github_get(f"actions/artifacts/{ARTIFACT_ID}/zip", archive)
        package, provenance = verify_archive(archive, directory)
        checks = verify_package(package)
    report = {
        "schema": 1, "purpose": "verification of an existing delivery", "result": "passed",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "verification_run": int(os.environ["GITHUB_RUN_ID"]),
        "verification_sha": os.environ["GITHUB_SHA"],
        "original_release": {"repository": REPOSITORY, "sha": RELEASE_SHA, "run": RELEASE_RUN,
                             "job": RELEASE_JOB, "run_conclusion": run["conclusion"],
                             "job_conclusion": job["conclusion"], "failed_step": FAILED_STEP},
        "existing_artifact": {"id": ARTIFACT_ID, "name": ARTIFACT_NAME, "sha256": ARTIFACT_SHA256},
        "source": provenance["source"], "original_delivery": provenance["delivery"],
        "checks": {"artifact_hash": True, "package_hash": True, "provenance": True, **checks},
        "package_unchanged": True, "recompiled": False, "resigned": False,
        "new_notarization_submission": False,
    }
    output = Path("verification-output/SPECTRAL-0.1.2-macOS-DELIVERY-VERIFICATION.json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("### Existing Spectral 0.1.2 Mac delivery verified\n\n"
                      f"Original release [run {RELEASE_RUN}](https://github.com/{REPOSITORY}/actions/runs/{RELEASE_RUN}) "
                      "retains its failed-download conclusion. The existing PKG now passes independent "
                      "download, hashes, provenance, installer signature, stapled-ticket and Gatekeeper checks.\n\n"
                      f"PKG SHA256: `{PACKAGE_SHA256}`. No package was rebuilt, resigned or resubmitted to Apple.\n")
    print("PASS: existing Spectral PKG verified unchanged; only the validation report will be uploaded")


if __name__ == "__main__":
    main()
