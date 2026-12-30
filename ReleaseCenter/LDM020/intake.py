"""Private PKG transport for the single LDM 0.2.0 Mac draft.
Only qualification metadata may be exported to Actions artifacts.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zipfile

from candidate import SHA, SIZE, PKG, check, verify_pkg

REPO = "BSM1973/Liberty-ECHO-86"
BRANCH = "release-center/ldm-mac-020"
DRAFT = 503943406
TAG = "ldm-v0.2.0-mac-candidate"
QUALIFY = ".github/workflows/release-center-ldm020-qualify.yml"
RECEIPT = "LDM-020-qualified-input"
ROOT = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "ldm-input"


def api(path, binary=False):
    cmd = ["gh","api","repos/"+REPO+"/"+path]
    # The artifact endpoint redirects from the JSON API to the ZIP.
    # Only the release-asset endpoint accepts application/octet-stream.
    if binary and path.startswith("releases/assets/"):
        cmd += ["-H", "Accept: application/octet-stream"]
    elif binary:
        check(path.startswith("actions/artifacts/") and path.endswith("/zip"), "Unexpected transfer")
        cmd += ["-H", "Accept: application/json"]
    data = subprocess.check_output(cmd)
    return data if binary else json.loads(data)


def require_draft():
    draft=api("releases/"+str(DRAFT))
    check(draft["id"] == DRAFT and draft["draft"] is True and draft["published_at"] is None
          and draft["tag_name"] == TAG, "Expected private draft")
    return draft["assets"]


def source_asset(assets, asset_id):
    check(len(assets)==1, "Only the original PKG is permitted")
    asset=assets[0]
    check(asset["id"] == asset_id and asset["state"] == "uploaded" and asset["size"] == SIZE,
          "The requested upload is missing or incomplete")
    check(asset.get("digest") in (None, "sha256:"+SHA), "Different package")
    return asset


def receive(asset_id):
    source_asset(require_draft(),asset_id)
    ROOT.mkdir(mode=0o700,exist_ok=False)
    pkg=ROOT/PKG
    data=api("releases/assets/"+str(asset_id),True)
    check(len(data)==SIZE and hashlib.sha256(data).hexdigest()==SHA, "Original SHA256 required")
    check(data[:4]==b"xar!", "Invalid PKG")
    pkg.write_bytes(data)
    verify_pkg(pkg)
    return pkg


def receipt(run,commit,asset):
    return dict(version="0.2.0",scope="mac-arm64",sha256=SHA,run=run,commit=commit,
                asset=asset,approved=True)


def wait_for_original():
    for attempt in range(16):
        assets = require_draft()
        print("Private draft asset count:",len(assets),flush=True)
        if assets:
            check(len(assets)==1, "Only the original PKG is permitted")
            if assets[0]["state"]=="uploaded":
                ident=assets[0]["id"]
                check(type(ident) is int and ident>0, "Invalid asset ID")
                source_asset(assets,ident)
                return ident
        if attempt<15:
            time.sleep(12)
    raise ValueError("No complete package received in the private draft")


def qualify(asset):
    if asset==0:
        asset=wait_for_original()
    receive(asset)
    print("Verified LDM asset ID:",asset)
    report=receipt(int(os.environ["GITHUB_RUN_ID"]),os.environ["GITHUB_SHA"],asset)
    (ROOT/"approved.json").write_text(json.dumps(report,sort_keys=True)+"\n")
    print("Approved transfer of exactly the frozen PKG. Apple checks still pending.")


def confirm(run,commit,asset,artifact,digest):
    check(re.fullmatch(r"[a-f0-9]{40}",commit) and re.fullmatch(r"[a-f0-9]{64}",digest),"Invalid reference")
    info=api("actions/runs/"+str(run))
    check(info["id"]==run and info["head_sha"]==commit and info["path"]==QUALIFY and
          info["head_repository"]["full_name"]==REPO and info["head_branch"]==BRANCH and
          info["event"]=="push" and info["status"]=="completed" and info["conclusion"]=="success" and
          info["run_attempt"]==1, "Original successful qualification required")
    row=api("actions/artifacts/"+str(artifact))
    check(row["id"]==artifact and row["name"]==RECEIPT and row["expired"] is False
          and row["workflow_run"]["id"]==run and row["workflow_run"]["head_sha"]==commit
          and row["digest"]=="sha256:"+digest and 0<row["size_in_bytes"]<65536,"Receipt identity")
    data=api("actions/artifacts/"+str(artifact)+"/zip",True)
    check(hashlib.sha256(data).hexdigest()==digest,"Receipt archive digest")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        check(archive.namelist()==["approved.json"] and archive.infolist()[0].file_size<2048,"Receipt layout")
        report=json.loads(archive.read("approved.json"))
    check(report==receipt(run,commit,asset),"Receipt mismatch")
    receive(asset)
    (ROOT/"approved.json").write_text(json.dumps(report,sort_keys=True)+"\n")
    print("Qualification verified. Original package hash verified again.")


if __name__=="__main__":
    check(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REPOSITORY_ID")=="1456985229"
          and os.environ.get("GITHUB_REF")=="refs/heads/"+BRANCH and os.environ.get("GITHUB_EVENT_NAME")=="push"
          and os.environ.get("GITHUB_RUN_ATTEMPT")=="1", "Unexpected execution context")
    if len(sys.argv)==3 and sys.argv[1]=="qualify":
        qualify(int(sys.argv[2]))
    elif len(sys.argv)==7 and sys.argv[1]=="confirm":
        run,commit,asset,artifact,digest=sys.argv[2:]
        confirm(int(run),commit,int(asset),int(artifact),digest)
    else:
        raise SystemExit("Expected qualify or confirm")
