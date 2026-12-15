#!/usr/bin/env python3
"""Verify Vocal Studio's exact source build and qualified installers."""
import json
import subprocess


def api(path):
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True,
                                     text=True).stdout)


def qualify(item):
    repo = item["repository"]
    runs = [
        (item["qualification_runs"][0], "Vocal Studio Foundation", item["source_ref"], "push"),
        (item["windows_source_run"], "Vocal Studio unsigned v1.0.2 QA installers",
         item["installer_source_ref"], "push"),
        (item["installer_qualification_run"], "Qualify unsigned Vocal Studio v1.0.2 QA installers",
         item["installer_source_ref"], "workflow_run"),
    ]
    for run_id, name, sha, event in runs:
        run = api(f"repos/{repo}/actions/runs/{run_id}")
        if (run["name"] != name or run["head_sha"] != sha or run["head_branch"] != "main"
                or run["event"] != event or run["status"] != "completed" or run["conclusion"] != "success"
                or run["repository"]["full_name"] != repo or run["head_repository"]["full_name"] != repo):
            raise SystemExit(f"Unqualified Vocal Studio run {run_id}")
        print(f"PASS: {name} {run_id}", flush=True)
    artifacts = [
        ("macos_distribution_artifact", "Liberty-Vocal-Studio-macOS-arm64",
         item["qualification_runs"][0], item["source_ref"], "macos_distribution_digest"),
        ("windows_distribution_artifact", "Liberty-Vocal-Studio-1.0.2-QA-Installer-Windows-x64",
         item["windows_source_run"], item["installer_source_ref"], "windows_distribution_digest"),
    ]
    for field, name, run_id, sha, digest in artifacts:
        artifact = api(f"repos/{repo}/actions/artifacts/{item[field]}")
        origin = artifact["workflow_run"]
        if (artifact["expired"] or artifact["name"] != name or artifact.get("digest") != item[digest]
                or origin["id"] != run_id or origin["head_sha"] != sha or origin["head_branch"] != "main"):
            raise SystemExit(f"Unapproved Vocal Studio artifact {field}")
        print(f"PASS: {name}, {item[digest]}", flush=True)
