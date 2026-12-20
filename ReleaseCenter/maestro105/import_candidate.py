"""Import exact immutable Maestro release candidate — no compilation or signing."""
import argparse, hashlib, json, shutil, sys
from pathlib import Path
VERSION = "1.0.5"
COMMIT = "927f7bdd95da92981ead6985027421ad296f5921"
RUN = "50616068940"
PATHS = {
    "macos-arm64": {"AU":"AU/LIBERTY MAESTRO.component/Contents/MacOS/LIBERTY MAESTRO",
                    "VST3":"VST3/LIBERTY MAESTRO.vst3/Contents/MacOS/LIBERTY MAESTRO",
                    "Standalone":"Standalone/LIBERTY MAESTRO.app/Contents/MacOS/LIBERTY MAESTRO"},
    "windows-x64":{"VST3":"VST3/LIBERTY MAESTRO.vst3/Contents/x86_64-win/LIBERTY MAESTRO.vst3",
                   "Standalone":"Standalone/LIBERTY MAESTRO.exe"}
}
def require(ok, message):
    if not ok: raise ValueError(message)
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
def import_candidate(root, dst, platform):
    q=root/"Qualification";manifest=json.loads((q/"Candidate-manifest.json").read_text(encoding="utf-8"))
    wrapper=json.loads((q/"CI-wrapper-report.json").read_text(encoding="utf-8"))
    data=dict(manifest);ident=data.pop("candidateId",None)
    require(fingerprint(data)==ident,"manifest fingerprint mismatch")
    require(manifest["version"]==VERSION and manifest["commit"]==COMMIT and manifest["run"]==RUN and manifest["platform"]==platform and manifest["status"]=="CI_PASSED_PHYSICAL_PENDING","wrong frozen candidate")
    require(len(manifest["ctestPassed"])==15 and wrapper["result"]=="PASS" and wrapper["pluginVersion"]==VERSION and wrapper["endurance"]["simulatedSeconds"]>=1800,"candidate tests incomplete")
    require(fingerprint(wrapper)==manifest["ciWrapperFingerprint"] and digest(q/"CI-ctest.xml")==manifest["ctestSha256"],"CI report integrity mismatch")
    require(set(manifest["binaries"])==set(PATHS[platform]),"unexpected binary inventory")
    for kind,rel in PATHS[platform].items():
        entry=manifest["binaries"][kind];p=root/rel
        require(entry["path"]==rel and p.is_file() and p.stat().st_size==entry["bytes"] and digest(p)==entry["sha256"],f"{kind} binary mismatch")
    require(not dst.exists(),"destination must be empty")
    dst.mkdir(parents=True)
    for folder in ("AU","VST3","Standalone"):
        if folder in PATHS[platform]:
            # Include only the plugin bundle or standalone + scanner; exclude build intermediates.
            if platform=="macos-arm64":
                name={"AU":"LIBERTY MAESTRO.component","VST3":"LIBERTY MAESTRO.vst3","Standalone":"LIBERTY MAESTRO.app"}[folder]
                src=root/folder/name
                require(src.is_dir() and not any(p.is_symlink() for p in src.rglob("*")),f"invalid {folder} bundle")
                shutil.copytree(src,dst/folder/name)
                scanner=dst/folder/name/"Contents/MacOS/MaestroScanner"
                require(scanner.is_file(),f"missing {folder} scanner")
                scanner.chmod(0o755)
                native_host=dst/folder/name/"Contents/Helpers/MaestroLoadHost.app/Contents/MacOS/MaestroLoadHost"
                require(native_host.is_file(),f"missing {folder} native instrument host")
                native_host.chmod(0o755)
                (dst/PATHS[platform][folder]).chmod(0o755)
            elif folder=="VST3":
                src=root/folder/"LIBERTY MAESTRO.vst3"
                require(src.is_dir() and not any(p.is_symlink() for p in src.rglob("*")),"invalid VST3 bundle")
                shutil.copytree(src,dst/folder/src.name)
                require((dst/folder/src.name/"Contents/x86_64-win/MaestroScanner.exe").is_file(),"missing VST3 scanner")
            else:
                (dst/folder).mkdir()
                for name in ("LIBERTY MAESTRO.exe","MaestroScanner.exe"):
                    shutil.copy2(root/folder/name,dst/folder/name)
    shutil.copy2(q/"Candidate-manifest.json",dst/"source-manifest.json")
    shutil.copy2(q/"CI-wrapper-report.json",dst/"CI-wrapper-report.json")
    for kind,rel in PATHS[platform].items():require(digest(dst/rel)==manifest["binaries"][kind]["sha256"],"copy mismatch")
    print("Validated v1.0.5",platform,COMMIT,RUN)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--platform",required=True,choices=PATHS);p.add_argument("--input",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    try:import_candidate(a.input,a.output,a.platform)
    except (ValueError,KeyError,OSError) as exc:print("BLOCKED:",exc,file=sys.stderr);sys.exit(1)

