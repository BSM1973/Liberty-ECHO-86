"""Only import the exact G4.11 CI Gold Master candidate, without compilation."""
import argparse, hashlib, json, shutil
from pathlib import Path
COMMIT = "51e7ccd716f4de02fb562a6485b33e26cd2b2969"
RUN = 50837377214
CANDIDATE_SHA = "b00b43ed119b8970cfc41573e03ff0e3d0dadb0b2d516183eba370732901f673"
MANIFEST = json.loads(Path(__file__).with_name("manifest.json").read_text())
def require(condition, message):
    if not condition: raise ValueError(message)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def import_candidate(root, candidate, dst, platform):
    require(not dst.exists(), "destination exists")
    q = candidate / "gold-master-candidate.json"
    require(sha(q)==CANDIDATE_SHA, "candidate manifest mismatch")
    report=json.loads(q.read_text())
    require(report["commit"]==COMMIT and report["status"]=="AUTOMATED_GOLD_MASTER_CANDIDATE" and report["reference_byte_identical"] is True and report["physical_approval"] is False and report["commercial_release_authorized"] is False, "wrong status")
    approved=MANIFEST[platform]
    require(not any(p.is_symlink() for p in root.rglob("*")), "unexpected symlink")
    for folder in ("AU","VST3","Standalone"):
        base=root/folder
        if not base.exists(): continue
        actual={p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file() and p.suffix not in (".lib",".exp")}
        require(actual=={p for p in approved if p.startswith(folder+"/")}, "bundle inventory mismatch: "+folder)
    for rel,digest in approved.items():
        p=root/rel
        require(p.is_file() and sha(p)==digest,"file mismatch: "+rel)
    architecture={"macos-arm64":"macOS-ARM64","windows-x64":"Windows-x64"}[platform]
    native=next(p for p in report["platforms"] if p["architecture"]==architecture)
    for b in native["binaries"]:
        require(approved[b["path"]]==b["sha256"] and (root/b["path"]).stat().st_size==b["size"],"binary mismatch")
    dst.mkdir(parents=True)
    for rel,digest in approved.items():
        target=dst/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(root/rel,target)
        require(sha(target)==digest,"copy mismatch")
    (dst/"source-manifest.json").write_text(json.dumps({"commit":COMMIT,"run":RUN,"platform":platform,"physical_approval":False,"commercial_release_authorized":False,"files":approved},indent=2))
    print("Exact G4.11 candidate verified:",platform,COMMIT,RUN)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--platform",required=True,choices=MANIFEST)
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--candidate",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    import_candidate(a.input,a.candidate,a.output,a.platform)
