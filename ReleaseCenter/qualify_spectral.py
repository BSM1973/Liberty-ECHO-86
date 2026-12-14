"""Qualify independently pinned Spectral platforms without rebuilding either."""
import json
import re
import subprocess


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def request(endpoint, raw=False):
    command = ["gh", "api", endpoint]
    if raw:
        # GitHub job logs contain ANSI color codes. Capture them without sending
        # them to a terminal, then discard the escapes before matching evidence.
        command.append("--allow-escape-sequences")
    content = subprocess.check_output(command, text=True)
    if raw:
        content = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", content)
    return content if raw else json.loads(content)


def verify_run(run, repository, sha, run_id, conclusion):
    require(run["id"] == run_id and run["head_sha"] == sha and run["head_branch"] == "main"
            and run["event"] == "push" and run["repository"]["full_name"] == repository
            and run["head_repository"]["full_name"] == repository
            and run["path"] == ".github/workflows/build.yml" and run["name"] == "Build and verify"
            and run["status"] == "completed" and run["conclusion"] == conclusion,
            f"Unapproved Spectral source run: {run_id}")


def verify_artifact(artifact, artifact_id, name, sha, run_id, digest):
    require(artifact["id"] == artifact_id and not artifact["expired"]
            and artifact["name"] == name and artifact["workflow_run"]["id"] == run_id
            and artifact["workflow_run"]["head_sha"] == sha
            and artifact["workflow_run"]["head_branch"] == "main"
            and artifact["digest"] == digest, f"Unapproved Spectral artifact: {artifact_id}")


def verify_windows_jobs(jobs, qualification):
    required = qualification["successful_jobs"]
    require(set(required) == {"Audio regression tests", "Interface and real audio workflow",
                             "Windows x64 VST3 Standalone"}, "Incomplete Windows qualification gates")
    require(len(jobs) == 4, "Unexpected source job set for frozen Windows exception")
    for name, job_id in required.items():
        matches = [job for job in jobs if job["name"] == name and job["id"] == job_id]
        require(len(matches) == 1 and matches[0]["status"] == "completed"
                and matches[0]["conclusion"] == "success", f"Windows qualification job is not green: {name}")
    failed = [job for job in jobs if job["conclusion"] != "success"]
    require(len(failed) == 1 and failed[0]["id"] == qualification["unrelated_failure_job"]
            and failed[0]["name"] == "macOS universal AU VST3 Standalone"
            and failed[0]["conclusion"] == "failure" and failed[0]["status"] == "completed",
            "The frozen Windows run failed outside its reviewed macOS packaging step")
    steps = failed[0]["steps"]
    require([step["name"] for step in steps if step["conclusion"] == "failure"] ==
            [qualification["unrelated_failure_step"]], "Unreviewed source failure")
    for name in ("Build plugins and standalone editor", "Record exact source metadata for the Release Center"):
        require(any(step["name"] == name and step["conclusion"] == "success" for step in steps),
                "The failed macOS job did not complete its build and metadata steps")


def qualify(item):
    repository = item["repository"]
    mac_sha, win_sha = item["source_ref"], item["windows_source_ref"]
    mac_run, win_run = item["qualification_runs"][0], item["windows_source_run"]
    prefix = f"repos/{repository}"
    mac = request(f"{prefix}/actions/runs/{mac_run}")
    win = request(f"{prefix}/actions/runs/{win_run}")
    verify_run(mac, repository, mac_sha, mac_run, "success")
    verify_run(win, repository, win_sha, win_run, item["windows_qualification"]["run_conclusion"])

    mac_jobs = request(f"{prefix}/actions/runs/{mac_run}/jobs?per_page=100")
    require(mac_jobs["total_count"] == len(mac_jobs["jobs"]), "Truncated macOS qualification jobs")
    for name in ("Audio regression tests", "Interface and real audio workflow", "macOS universal AU VST3 Standalone"):
        matches = [job for job in mac_jobs["jobs"] if job["name"] == name]
        require(len(matches) == 1 and matches[0]["status"] == "completed"
                and matches[0]["conclusion"] == "success", f"macOS qualification job is not green: {name}")

    win_jobs = request(f"{prefix}/actions/runs/{win_run}/jobs?per_page=100")
    require(win_jobs["total_count"] == len(win_jobs["jobs"]), "Truncated Windows qualification jobs")
    verify_windows_jobs(win_jobs["jobs"], item["windows_qualification"])
    log = request(f"{prefix}/actions/jobs/{item['windows_qualification']['unrelated_failure_job']}/logs", raw=True)
    require(item["windows_qualification"]["failure_log_contains"] in log,
            "The reviewed lipo packaging failure is not present in the frozen source log")

    # Native/UI/DSP source trees must be identical; only the CI packaging fix differs.
    comparison = request(f"{prefix}/compare/{win_sha}...{mac_sha}")
    require(comparison["status"] == "ahead" and comparison["ahead_by"] == 1
            and comparison["behind_by"] == 0
            and {entry["filename"] for entry in comparison["files"]} == {".github/workflows/build.yml"},
            "Mac packaging correction changed product code or unreviewed files")
    trees = []
    for run in (win, mac):
        tree = request(f"{prefix}/git/trees/{run['head_commit']['tree_id']}")
        require(not tree.get("truncated", False), "Truncated source tree proof")
        trees.append({entry["path"]: (entry["mode"], entry["type"], entry["sha"])
                      for entry in tree["tree"] if entry["path"] != ".github"})
    require(trees[0] == trees[1], "The qualified Windows and macOS product source trees differ")

    for platform, name, sha, run_id in [
            ("macos", "Liberty-Spectral-Studio-macOS-universal", mac_sha, mac_run),
            ("windows", "Liberty-Spectral-Studio-Windows-x64", win_sha, win_run)]:
        artifact_id = item[f"{platform}_distribution_artifact"]
        artifact = request(f"{prefix}/actions/artifacts/{artifact_id}")
        verify_artifact(artifact, artifact_id, name, sha, run_id, item[f"{platform}_distribution_digest"])
        print(f"PASS: {platform} artifact {artifact_id}, source {sha}, run {run_id}", flush=True)
    print("PASS: native/UI source trees identical; Windows audio/UI/native jobs green; "
          "reviewed unrelated lipo failure preserved; corrected macOS run green; no recompilation", flush=True)
