"""Reuse the Release Center's existing credential isolation and Apple API transport.
History authorization is specific to the exact LaBasse package; no resubmission.
"""
import os, sys, json, hashlib, re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"arrangia"/"macos"))
from notary_api import NotaryAPI

class LaBasseNotaryAPI(NotaryAPI):
    def authorize_labasse(self, name, evidence):
        if not self._team_verified or name != "LIBERTY-LA-BASSE-G411-macOS-ARM64-v0.1.6.13-INSTALLER-R2-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg":
            raise RuntimeError("LaBasse candidate or Apple team mismatch")
        history=self.run("history",[],evidence/"history.json",evidence/"history.stderr.log",120)
        if not isinstance(history.get("history"),list):
            raise RuntimeError("Invalid history schema")
        for record in history["history"]:
            if not isinstance(record,dict) or not record.get("name") or not record.get("id") or not record.get("status"):
                raise RuntimeError("Incomplete history record")
            if record["name"]==name:
                raise RuntimeError("A LaBasse submission already exists; inspect existing submission, do not resubmit")
        self._candidate=name

if __name__=="__main__":
    package,evidence=map(lambda x:Path(x).resolve(),sys.argv[1:])
    evidence.mkdir(parents=True,exist_ok=True)
    marker=evidence/"notary-submission-attempt.json"
    if marker.exists():raise RuntimeError("Submission already attempted")
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    if digest=="3e96b05192f9f1c9548fcfd90c539e18b65d19b6afb8a201fe81a42062859d4a":
        raise RuntimeError("Prior accepted LaBasse package must not be resubmitted")
    with LaBasseNotaryAPI(expected_team_id=os.environ["APPLE_NOTARY_TEAM_ID"].strip(),proof_directory=evidence) as api:
        api.verify_team(evidence/"api-team.json",evidence/"api-team.stderr.log")
        prior=api.run("info",["3cfd8163-0f02-4f64-9495-0c8f333e5e7e"],evidence/"prior-accepted.json",evidence/"prior-accepted.stderr.log",120)
        if prior.get("status")!="Accepted":
            raise RuntimeError("Prior accepted LaBasse notarization not verified")
        api.authorize_labasse(package.name,evidence)
        marker.write_text(json.dumps({"candidate":package.name,"sha256":hashlib.sha256(package.read_bytes()).hexdigest(),"attempts":1}))
        response=api.run("submit",[str(package)],evidence/"notary-submit.json",evidence/"notary-submit.stderr.log",300)
        identifier=response["id"];(evidence/"notary-submission-id.txt").write_text(identifier+"\n")
        result=api.run("wait",[identifier],evidence/"notary-wait.json",evidence/"notary-wait.stderr.log",1530)
        if result.get("status")!="Accepted":raise RuntimeError("Apple did not accept LaBasse")
        print(identifier)

