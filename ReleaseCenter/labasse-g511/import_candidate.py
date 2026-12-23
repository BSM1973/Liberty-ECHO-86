"""Import the exact green G5.11 library and grooves standard archives into the private G5.11 RC."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import urllib.error
import urllib.request
import zipfile

COMMIT="ade9f344a51e98062465f4dd4f5f2ad4320a86fc"
RUN=51326043466
REPO="BSM1973/Liberty-La-Basse"
ARTIFACTS={
 "candidate": (17661879247, "La-Basse-G511-LIBRARY-GROOVES-CANDIDATE", 2303, "965b484f2661a9c13924256ed589adc2a428f277d876de0c492252a984b1f146"),
 "macos-arm64": (17660838535, "La-Basse-macOS-ARM64", 303276135, "3394ae4fb6a638825c88e3e9774e8798d7e8cb4807cf95001266eefe22bf074f"),
 "windows-x64": (17661811485, "La-Basse-Windows-x64", 204877114, "15c51a92a64e283b1a98d1e0fef031ffcf48d44182c21b70292fd9213582121a"),
}
EXPECTED={
 "macos-arm64": ("AU/LA BASSE.component", "VST3/LA BASSE.vst3", "Standalone/LA BASSE.app"),
 "windows-x64": ("VST3/LA BASSE.vst3", "Standalone/LA BASSE.exe"),
}
BINARIES={
 "macos-arm64": {"AU/LA BASSE.component/Contents/MacOS/LA BASSE","VST3/LA BASSE.vst3/Contents/MacOS/LA BASSE","Standalone/LA BASSE.app/Contents/MacOS/LA BASSE"},
 "windows-x64": {"VST3/LA BASSE.vst3/Contents/x86_64-win/LA BASSE.vst3","Standalone/LA BASSE.exe"},
}
def require(condition,message):
 if not condition: raise ValueError(message)
def sha(path):
 with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs): return None
def api(path):
 return urllib.request.Request("https://api.github.com/repos/"+REPO+path,headers={
  "Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json",
  "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Liberty-Release-Center-G511"})
def fetch(key,destination):
 aid,name,size,digest=ARTIFACTS[key]
 with urllib.request.urlopen(api(f"/actions/artifacts/{aid}"),timeout=60) as f: meta=json.load(f)
 require(meta["id"]==aid and meta["name"]==name and meta["size_in_bytes"]==size and
         meta["digest"]=="sha256:"+digest and not meta["expired"] and meta["workflow_run"]["id"]==RUN,
         "Artifact metadata mismatch: "+key)
 try:
  urllib.request.build_opener(NoRedirect()).open(api(f"/actions/artifacts/{aid}/zip"),timeout=60)
 except urllib.error.HTTPError as e:
  require(e.code in (301,302,307,308),"Expected GitHub archive redirect")
  location=e.headers["Location"]
 else: raise ValueError("Missing archive redirect")
 require(location and location.startswith("https://"),"Invalid download location")
 # Do not forward the GitHub authorization header to the signed CDN URL.
 with urllib.request.urlopen(location,timeout=180) as f,destination.open("wb") as out:
  shutil.copyfileobj(f,out,1024*1024)
 require(destination.stat().st_size==size and sha(destination)==digest,"Pinned ZIP digest mismatch: "+key)
 print("Verified archive",name,digest,flush=True)
def extract(archive,dst):
 with zipfile.ZipFile(archive) as z:
  seen=set();total=0
  for i in z.infolist():
   p=PurePosixPath(i.filename)
   require(not p.is_absolute() and ".." not in p.parts and "\\" not in i.filename and ":" not in i.filename
           and str(p).lower() not in seen and not stat.S_ISLNK(i.external_attr>>16),"Unsafe zip member")
   seen.add(str(p).lower());total+=i.file_size
   require(total<=2*1024**3,"Oversized archive")
  z.extractall(dst)
def approve(root,report_path,dst,platform):
 report=json.loads(report_path.read_text(encoding="utf-8"))
 require(report["commit"]==COMMIT and report["baseline_run"]==51117266675
  and report["status"]=="AUTOMATED_G511_LIBRARY_GROOVES_CANDIDATE" and report["locked_baseline_files"]==240
  and len(report["native_reference_cases"])==27 and report["physical_approval"] is False
  and report["commercial_release_authorized"] is False and report["notarization_verified"] is False,"Invalid G5.11 library and grooves evidence")
 for case in report["native_reference_cases"].values():
  require(case["max_abs_delta_pcm16"]<=12 and case["rms_delta_pcm16"]<=2,"Audio comparison failed")
 architecture={"macos-arm64":"macOS-ARM64","windows-x64":"Windows-x64"}[platform]
 native=next(p for p in report["binary_platforms"] if p["architecture"]==architecture)
 require(native["physical_approval"] is False and {b["path"] for b in native["binaries"]}==BINARIES[platform],"Binary inventory mismatch")
 for b in native["binaries"]:
  p=root/b["path"]
  require(p.is_file() and p.stat().st_size==b["size"] and sha(p)==b["sha256"],"Binary mismatch: "+b["path"])
 approved={}
 for rel in EXPECTED[platform]:
  p=root/rel
  require(p.exists(),"Missing payload "+rel)
  for f in ([p] if p.is_file() else p.rglob("*")):
   require(not f.is_symlink(),"Unexpected symlink")
   if not f.is_file(): continue
   path=f.relative_to(root).as_posix()
   approved[path]=sha(f)
 require(set(BINARIES[platform])<=set(approved),"Incomplete payload")
 require(not dst.exists(),"Destination already exists")
 dst.mkdir(parents=True)
 for rel,digest in approved.items():
  target=dst/rel;target.parent.mkdir(parents=True,exist_ok=True)
  shutil.copy2(root/rel,target);require(sha(target)==digest,"Copy mismatch")
 (dst/"source-manifest.json").write_text(json.dumps({
  "commit":COMMIT,"run":RUN,"platform":platform,"status":"G511_PRIVATE_LIBRARY_GROOVES_CANDIDATE",
  "source_zip_sha256":ARTIFACTS[platform][3],"qualification_zip_sha256":ARTIFACTS["candidate"][3],
  "qualification_report_sha256":sha(report_path),"physical_approval":False,
  "commercial_release_authorized":False,"files":approved},indent=2)+"\n")
 print("Verified G5.11 source payload",platform,len(approved),"files",flush=True)
def main():
 p=argparse.ArgumentParser();p.add_argument("--platform",required=True,choices=EXPECTED);p.add_argument("--output",type=Path,required=True)
 a=p.parse_args()
 with tempfile.TemporaryDirectory() as tmp:
  tmp=Path(tmp)
  for key in ("candidate",a.platform):
   z=tmp/(key+".zip");fetch(key,z);extract(z,tmp/key);z.unlink()
  approve(tmp/a.platform,tmp/"candidate"/"sound-lock-candidate.json",a.output,a.platform)
if __name__=="__main__":main()
