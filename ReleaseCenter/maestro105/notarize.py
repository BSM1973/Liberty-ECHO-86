"""Reuse the Release Center's existing credential isolation and Apple API transport.
History authorization is specific to the exact Maestro package; no resubmission.
"""
import os, sys, json, hashlib, re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"arrangia"/"macos"))
from notary_api import NotaryAPI

class MaestroNotaryAPI(NotaryAPI):
    def authorize_maestro(self, name, evidence):
        if not self._team_verified or name != "LIBERTY-MAESTRO-macOS-ARM64-v1.0.5-NATIVE-HOST-R1-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg":
            raise RuntimeError("Maestro candidate or Apple team mismatch")
        history=self.run("history",[],evidence/"history.json",evidence/"history.stderr.log",120)
        if not isinstance(history.get("history"),list):
            raise RuntimeError("Invalid history schema")
        for record in history["history"]:
            if not isinstance(record,dict) or not record.get("name") or not record.get("id") or not record.get("status"):
                raise RuntimeError("Incomplete history record")
            if record["name"]==name:
                raise RuntimeError("A Maestro submission already exists; inspect existing submission, do not resubmit")
        self._candidate=name

if __name__=="__main__":
    package,evidence=map(lambda x:Path(x).resolve(),sys.argv[1:])
    evidence.mkdir(parents=True,exist_ok=True)
    marker=evidence/"notary-submission-attempt.json"
    if marker.exists():raise RuntimeError("Submission already attempted")
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    if digest in {"07b405435919dfcbfdb7f4a63726b3ff2d0bce8ae7d28eca8a54e70a6bbb67ef", "d1c44dd76a2aa3b438924971e0d9fa5eaf3e5e7a90563819c65b17fca36585ad","126c59005bc4d3a767ffba62defaddbd1fc9f8cd9cbf8fd60767c514cfe74165","09480c06c448e15f60c769819e75b276fc38130209bb39c9e2750ab94559d4af","373f830565d5f6deabfc8e6644b9a4d278ec752602e47a52ffde8fa726ab25a1"}:
        raise RuntimeError("Prior accepted Maestro package must not be resubmitted")
    with MaestroNotaryAPI(expected_team_id=os.environ["APPLE_NOTARY_TEAM_ID"].strip(),proof_directory=evidence) as api:
        api.verify_team(evidence/"api-team.json",evidence/"api-team.stderr.log")
        prior=api.run("info",["5d0d5359-5dcc-4b62-aa4d-12be903e7356"],evidence/"prior-accepted.json",evidence/"prior-accepted.stderr.log",120)
        if prior.get("status")!="Accepted":
            raise RuntimeError("Prior accepted Maestro notarization not verified")
        api.authorize_maestro(package.name,evidence)
        marker.write_text(json.dumps({"candidate":package.name,"sha256":hashlib.sha256(package.read_bytes()).hexdigest(),"attempts":1}))
        response=api.run("submit",[str(package)],evidence/"notary-submit.json",evidence/"notary-submit.stderr.log",300)
        identifier=response["id"];(evidence/"notary-submission-id.txt").write_text(identifier+"\n")
        result=api.run("wait",[identifier],evidence/"notary-wait.json",evidence/"notary-wait.stderr.log",1530)
        if result.get("status")!="Accepted":raise RuntimeError("Apple did not accept Maestro")
        print(identifier)

