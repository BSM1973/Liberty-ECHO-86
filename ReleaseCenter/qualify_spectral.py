"""Qualify pinned Spectral binaries without rebuilding either platform."""
import json
import re
import subprocess


REQUIRED_JOBS = (
    "Audio regression tests",
    "Interface and real audio workflow",
    "macOS universal AU VST3 Standalone",
    "Windows x64 VST3 Standalone",
)

LEGACY_MAC_SHA = "9cdbf66f29204c7fb54d290f3ae79b32d1d1b0d4"
LEGACY_WINDOWS_SHA = "2544dc230b9672074dd831c374ab4ac71c4edf36"

# The 0.1.2 Mac binaries were already qualified when the Windows-only DPI
# opt-in was corrected. Preserve that exact Mac build instead of rebuilding it.
SPLIT_012_MODE = "reviewed-windows-only-fix"
SPLIT_012_MAC_SHA = "f3c465740e721f4dd6d86f2bf1a87d1656edd473"
SPLIT_012_WINDOWS_SHA = "1209c68c06e542a59c25e20f8d76551f1b9e22d0"
SPLIT_012_MAC_RUN = 49320016646
SPLIT_012_WINDOWS_RUN = 49322869102
SPLIT_012_MAC_QUALIFICATION = {
    "run_conclusion": "failure",
    "successful_jobs": {
        "Audio regression tests": 151760365856,
        "Interface and real audio workflow": 151760745363,
        "macOS universal AU VST3 Standalone": 151764366792,
    },
    "unrelated_failure_job": 151764378166,
    "unrelated_failure_step": "Build plugins and standalone editor",
    "failure_log_contains": "error C2039: 'ScopedThreadDPIAwarenessSetter': is not a member of 'juce'",
}
SPLIT_012_REVIEWED_BLOBS = {
    "CMakeLists.txt": ("21116f7c4a008c01f3f28c292f61a9f0c2191bd9", "611ce17ee7f072c8e53d2eb981029e2d34218f0a"),
    ".github/workflows/build.yml": ("20d2b1120fb5cf174d2597e72c0deb2165cfb175", "3e0c6a5b517a1afac0c9ce79479fa30583e51940"),
}
SPLIT_012_CMAKE_ADDITION = "    $<$<PLATFORM_ID:Windows>:JUCE_GUI_BASICS_INCLUDE_SCOPED_THREAD_DPI_AWARENESS_SETTER=1>"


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


def validate_source_pins(item):
    """Require a green shared run or a separately reviewed, exact source pair."""
    require(len(item["qualification_runs"]) == 1, "Spectral requires one pinned source run")
    mac_run, win_run = item["qualification_runs"][0], item["windows_source_run"]
    mac_sha, win_sha = item["source_ref"], item["windows_source_ref"]
    for sha in (mac_sha, win_sha):
        require(re.fullmatch(r"[a-f0-9]{40}", sha) is not None, "Invalid pinned Spectral source SHA")
    require(all(isinstance(run, int) and not isinstance(run, bool) and run > 0
                for run in (mac_run, win_run)), "Invalid pinned Spectral source run")
    if item["version"] == "0.1.1":
        require((mac_sha, win_sha, mac_run, win_run) ==
                (LEGACY_MAC_SHA, LEGACY_WINDOWS_SHA, 49288498805, 49286734667)
                and item["windows_qualification"]["run_conclusion"] == "failure",
                "The historical 0.1.1 exception is restricted to its original source pins")
        return
    if item.get("qualification_mode") == SPLIT_012_MODE:
        require(item["version"] == "0.1.2"
                and (mac_sha, win_sha, mac_run, win_run) ==
                (SPLIT_012_MAC_SHA, SPLIT_012_WINDOWS_SHA, SPLIT_012_MAC_RUN, SPLIT_012_WINDOWS_RUN)
                and item.get("macos_qualification") == SPLIT_012_MAC_QUALIFICATION,
                "The 0.1.2 Windows-only correction requires its exact reviewed source pins")
        windows = item["windows_qualification"]
        require(set(windows) == {"run_conclusion", "successful_jobs"}
                and windows["run_conclusion"] == "success"
                and set(windows["successful_jobs"]) == set(REQUIRED_JOBS) - {"macOS universal AU VST3 Standalone"}
                and all(isinstance(value, int) and not isinstance(value, bool) and value > 0
                        for value in windows["successful_jobs"].values()),
                "The corrected Windows source must have three pinned successful jobs")
        return
    require("qualification_mode" not in item, "Unrecognized Spectral qualification mode")
    require(mac_sha == win_sha and mac_run == win_run,
            "Both Spectral platforms must come from the same qualified SHA and run")
    require(item["windows_qualification"] == {"run_conclusion": "success"},
            "New Spectral releases require a successful run without a failure exception")


def verify_successful_jobs(jobs):
    require(len(jobs) == len(REQUIRED_JOBS)
            and {job["name"] for job in jobs} == set(REQUIRED_JOBS),
            "Incomplete or unexpected Spectral qualification job set")
    for job in jobs:
        require(job["status"] == "completed" and job["conclusion"] == "success",
                f"Spectral qualification job is not green: {job['name']}")


def verify_exact_successful_jobs(jobs, required):
    require(len(jobs) == len(required) and {job["name"] for job in jobs} == set(required),
            "Incomplete or unexpected pinned Spectral qualification job set")
    for job in jobs:
        require(job["id"] == required[job["name"]] and job["status"] == "completed"
                and job["conclusion"] == "success", f"Pinned Spectral job is not green: {job['name']}")


def verify_012_mac_jobs(jobs):
    approved = SPLIT_012_MAC_QUALIFICATION
    successful = [job for job in jobs if job["conclusion"] == "success"]
    verify_exact_successful_jobs(successful, approved["successful_jobs"])
    failed = [job for job in jobs if job["conclusion"] != "success"]
    require(len(jobs) == 4 and len(failed) == 1
            and failed[0]["id"] == approved["unrelated_failure_job"]
            and failed[0]["name"] == "Windows x64 VST3 Standalone"
            and failed[0]["status"] == "completed" and failed[0]["conclusion"] == "failure",
            "The preserved 0.1.2 Mac source failed outside its reviewed Windows build")
    steps = failed[0]["steps"]
    require([step["name"] for step in steps if step["conclusion"] == "failure"] ==
            [approved["unrelated_failure_step"]], "Unreviewed 0.1.2 source failure")
    for name in ("Install WebView2 build SDK", "Configure Windows"):
        require(any(step["name"] == name and step["conclusion"] == "success" for step in steps),
                "The reviewed Windows source did not configure successfully")


def verify_012_source_difference(comparison, base_tree, corrected_tree):
    require(comparison["status"] == "ahead" and comparison["ahead_by"] == 1
            and comparison["behind_by"] == 0
            and {entry["filename"] for entry in comparison["files"]} == set(SPLIT_012_REVIEWED_BLOBS)
            and len(comparison["files"]) == 2,
            "The Windows correction changed files outside the reviewed CMake and CI changes")
    for entry in comparison["files"]:
        require(entry["status"] == "modified"
                and entry["sha"] == SPLIT_012_REVIEWED_BLOBS[entry["filename"]][1],
                "The Windows correction does not match the reviewed file blobs")
        if entry["filename"] == "CMakeLists.txt":
            changes = [line for line in entry.get("patch", "").splitlines()
                       if line.startswith(("+", "-"))]
            require(changes == ["+" + SPLIT_012_CMAKE_ADDITION],
                    "CMake changed beyond the single Windows-only DPI compile definition")
    trees = []
    for index, tree in enumerate((base_tree, corrected_tree)):
        require(not tree.get("truncated", False), "Truncated 0.1.2 source tree proof")
        entries = {entry["path"]: (entry["mode"], entry["type"], entry["sha"])
                   for entry in tree["tree"] if entry["type"] != "tree"}
        for path, hashes in SPLIT_012_REVIEWED_BLOBS.items():
            require(entries.pop(path, None) == ("100644", "blob", hashes[index]),
                    f"Unreviewed 0.1.2 source blob: {path}")
        trees.append(entries)
    require(trees[0] == trees[1], "Product source changed outside the reviewed Windows CMake/CI correction")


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


def qualify_legacy_sources(item):
    """Preserve only the reviewed 0.1.1 Windows packaging exception."""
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

    print("PASS: historical 0.1.1 source trees identical; reviewed unrelated lipo failure preserved", flush=True)


def qualify_012_sources(item):
    repository = item["repository"]
    prefix = f"repos/{repository}"
    mac = request(f"{prefix}/actions/runs/{SPLIT_012_MAC_RUN}")
    windows = request(f"{prefix}/actions/runs/{SPLIT_012_WINDOWS_RUN}")
    verify_run(mac, repository, SPLIT_012_MAC_SHA, SPLIT_012_MAC_RUN, "failure")
    verify_run(windows, repository, SPLIT_012_WINDOWS_SHA, SPLIT_012_WINDOWS_RUN, "success")
    mac_jobs = request(f"{prefix}/actions/runs/{SPLIT_012_MAC_RUN}/jobs?per_page=100")
    windows_jobs = request(f"{prefix}/actions/runs/{SPLIT_012_WINDOWS_RUN}/jobs?per_page=100")
    for jobs in (mac_jobs, windows_jobs):
        require(jobs["total_count"] == len(jobs["jobs"]), "Truncated pinned Spectral qualification jobs")
    verify_012_mac_jobs(mac_jobs["jobs"])
    verify_exact_successful_jobs(windows_jobs["jobs"], item["windows_qualification"]["successful_jobs"])
    failed_job = SPLIT_012_MAC_QUALIFICATION["unrelated_failure_job"]
    log = request(f"{prefix}/actions/jobs/{failed_job}/logs", raw=True)
    require(SPLIT_012_MAC_QUALIFICATION["failure_log_contains"] in log,
            "The reviewed Windows DPI compile failure is absent from the source log")
    comparison = request(f"{prefix}/compare/{SPLIT_012_MAC_SHA}...{SPLIT_012_WINDOWS_SHA}")
    trees = [request(f"{prefix}/git/trees/{run['head_commit']['tree_id']}?recursive=1")
             for run in (mac, windows)]
    verify_012_source_difference(comparison, *trees)
    print("PASS: original 0.1.2 Mac binaries preserved; corrected Windows run green; "
          "native/DSP/UI source unchanged; only the reviewed Windows CMake definition and CI selection differ", flush=True)


def qualify(item):
    validate_source_pins(item)
    repository = item["repository"]
    mac_sha, win_sha = item["source_ref"], item["windows_source_ref"]
    mac_run, win_run = item["qualification_runs"][0], item["windows_source_run"]
    prefix = f"repos/{repository}"
    if item["version"] == "0.1.1":
        qualify_legacy_sources(item)
    elif item.get("qualification_mode") == SPLIT_012_MODE:
        qualify_012_sources(item)
    else:
        run = request(f"{prefix}/actions/runs/{mac_run}")
        verify_run(run, repository, mac_sha, mac_run, "success")
        jobs = request(f"{prefix}/actions/runs/{mac_run}/jobs?per_page=100")
        require(jobs["total_count"] == len(jobs["jobs"]), "Truncated Spectral qualification jobs")
        verify_successful_jobs(jobs["jobs"])

    for platform, name, sha, run_id in [
            ("macos", "Liberty-Spectral-Studio-macOS-universal", mac_sha, mac_run),
            ("windows", "Liberty-Spectral-Studio-Windows-x64", win_sha, win_run)]:
        artifact_id = item[f"{platform}_distribution_artifact"]
        artifact = request(f"{prefix}/actions/artifacts/{artifact_id}")
        verify_artifact(artifact, artifact_id, name, sha, run_id, item[f"{platform}_distribution_digest"])
        print(f"PASS: {platform} artifact {artifact_id}, source {sha}, run {run_id}", flush=True)
    print(f"PASS: exact Spectral {item['version']} source and platform artifacts qualified; no recompilation", flush=True)
