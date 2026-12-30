"""Send verified releases to the same unpublished GitHub draft only."""
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.request
import urllib.error
import sys
import time
import zipfile

from intake import REPO, DRAFT, api, require_draft, check, source_asset

ROOT = Path(os.environ["RUNNER_TEMP"])
FILE = "Liberty-Download-Manager-0.2.0-Mac-ARM64-Signed.pkg"


def upload(path):
    name = path.name
    size = path.stat().st_size
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    check(name in [FILE, "LDM-020-recovery.zip"], "Unexpected name")
    check(0 < size < 12*1024*1024, "Unexpected size")
    original = int(os.environ["LDM_ASSET"])
    for attempt in range(4):
        rows = require_draft()
        source_asset([r for r in rows if r["id"] == original], original)
        extra = [r for r in rows if r["id"] != original]
        if extra:
            check(len(extra)==1 and extra[0]["name"]==name, "Unexpected draft change")
            row=extra[0]
            check(row["state"]=="uploaded" and row["size"]==size and
                  row.get("digest") in (None, "sha256:"+sha), "Upload mismatch")
            data=api("releases/assets/"+str(row["id"]),True)
            check(len(data)==size and hashlib.sha256(data).hexdigest()==sha, "Failed read-back")
            check(any(r["id"]==row["id"] for r in require_draft()), "Draft no longer available")
            print("Verified private download",name,"ID",row["id"],"SHA256",sha)
            return
        if attempt<3:
            url=f"https://uploads.github.com/repos/{REPO}/releases/{DRAFT}/assets?name={name}"
            request=urllib.request.Request(url,method="POST",data=path.read_bytes(),
                    headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],
                             "Content-Type":"application/octet-stream"})
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self,*unused):
                    return None
            try:
                with urllib.request.build_opener(NoRedirect()).open(request,timeout=60) as response:
                    response.read()
            except (urllib.error.URLError,TimeoutError):
                pass
            time.sleep(2**attempt)
    raise RuntimeError("Unable to deliver to the private draft")


def package(directory):
    file=directory/FILE
    check(file.is_file() and not file.is_symlink() and file.read_bytes()[:4]==b"xar!", "Signed PKG missing")
    sha=hashlib.sha256(file.read_bytes()).hexdigest()
    check((directory/"SHA256SUMS.txt").read_text().strip()==sha+"  "+FILE,"SHA256 mismatch")
    return file


if __name__=="__main__":
    check(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REPOSITORY_ID"]=="1456985229"
          and os.environ["GITHUB_REF"]=="refs/heads/release-center/ldm-mac-020"
          and os.environ["GITHUB_RUN_ATTEMPT"]=="1","Unexpected delivery context")
    if sys.argv[1]=="success":
        folder=ROOT/"ldm-delivery"
        report=json.loads((folder/"accepted.json").read_text())
        check(report["status"]=="Accepted" and report["stapled"] is True and report["gatekeeper"] is True
              and re.fullmatch(r"[a-fA-F0-9-]{36}",report["id"]), "Apple evidence required")
        upload(package(folder))
        print("Apple Accepted, stapler validated, Gatekeeper accepted.")
    elif (ROOT/"ldm-pending"/FILE).is_file():
        folder=ROOT/"ldm-pending"
        file=package(folder)
        recovery=ROOT/"LDM-020-recovery.zip"
        with zipfile.ZipFile(recovery,"x") as archive:
            archive.write(file, FILE)
            archive.write(folder/"SHA256SUMS.txt","SHA256SUMS.txt")
            try:
                ident=json.loads((folder/"ldm-submission.json").read_text())["id"]
                if re.fullmatch(r"[a-fA-F0-9-]{36}",ident):
                    archive.writestr("ldm-submission.json",json.dumps({"id":ident}))
            except (OSError,ValueError,TypeError,KeyError):
                pass
        upload(recovery)
        print("Recovery copy only. Do not resubmit.")
