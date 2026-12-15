#!/usr/bin/env python3
"""Gate a pinned product release on the exact approved source workflows."""
import json
import os
import subprocess
import time
from pathlib import Path

catalog = json.loads((Path(__file__).resolve().parent / "catalog.json").read_text(encoding="utf-8"))
item = catalog[os.environ["LIBERTY_PLUGIN"]]
if os.environ["LIBERTY_PLUGIN"] == "vocal-studio":
    from qualify_vocal import qualify
    qualify(item)
    raise SystemExit(0)
if os.environ["LIBERTY_PLUGIN"] == "spectral-studio":
    from qualify_spectral import qualify
    qualify(item)
    raise SystemExit(0)
sha = item["source_ref"]
ids = item["qualification_runs"]
expected = {"MAGNETO LEGENDS - Foundation CI", "MAGNETO native rack capture", "MAGNETO experimental hysteresis QA"}
for attempt in range(46):
    names = set()
    pending = False
    for run_id in ids:
        result = subprocess.run(["gh", "api", f"repos/{item['repository']}/actions/runs/{run_id}"], capture_output=True, text=True, check=True)
        run = json.loads(result.stdout)
        if (run["head_sha"] != sha or run["head_branch"] != "main" or run["event"] != "push"
                or run["repository"]["full_name"] != item["repository"]
                or run["head_repository"]["full_name"] != item["repository"]):
            raise SystemExit(f"Unapproved source/run: {run_id}")
        names.add(run["name"])
        print(run_id, run["name"], run["status"], run.get("conclusion"), flush=True)
        if run["status"] != "completed":
            pending = True
        elif run["conclusion"] != "success":
            raise SystemExit(f"Qualification failed: {run_id}; no release")
    if names != expected:
        raise SystemExit("Incomplete qualification workflow set")
    if not pending:
        artifacts = [("macos_distribution_artifact", f"MagnetoLegends-macOS-{item['version']}-test-distribution")]
        for field, name in artifacts:
            artifact = json.loads(subprocess.run(["gh", "api", f"repos/{item['repository']}/actions/artifacts/{item[field]}"], capture_output=True, text=True, check=True).stdout)
            if (artifact["expired"] or artifact["workflow_run"]["id"] != ids[0]
                    or artifact["workflow_run"]["head_sha"] != sha
                    or artifact["workflow_run"]["head_branch"] != "main"
                    or artifact["name"] != name):
                raise SystemExit(f"Approved distribution artifact does not match the qualified commit: {field}")
            print(f"PASS: {name}, artifact {item[field]}, digest {artifact.get('digest', 'not supplied by API')}", flush=True)
        print(f"PASS: exact qualification workflows and distribution artifacts succeeded for {sha}", flush=True)
        break
    if attempt == 45:
        raise SystemExit("Qualification timed out; no release")
    time.sleep(60)
