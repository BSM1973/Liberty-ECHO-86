#!/usr/bin/env python3
"""Gate a pinned product release on the exact approved source workflows."""
import json
import os
import subprocess
import time
from pathlib import Path

catalog = json.loads((Path(__file__).resolve().parent / "catalog.json").read_text(encoding="utf-8"))
item = catalog[os.environ["LIBERTY_PLUGIN"]]
sha = item["source_ref"]
ids = item["qualification_runs"]
expected = {"MAGNETO LEGENDS - Foundation CI", "MAGNETO native rack capture", "MAGNETO experimental hysteresis QA"}
for attempt in range(46):
    names = set()
    pending = False
    for run_id in ids:
        result = subprocess.run(["gh", "api", f"repos/{item['repository']}/actions/runs/{run_id}"], capture_output=True, text=True, check=True)
        run = json.loads(result.stdout)
        if run["head_sha"] != sha or run["head_branch"] != "main" or run["event"] != "push":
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
        print(f"PASS: all three qualification workflows succeeded for {sha}", flush=True)
        break
    if attempt == 45:
        raise SystemExit("Qualification timed out; no release")
    time.sleep(60)
