"""Reuse the Release Center's existing credential isolation and Apple API transport.
History authorization is specific to the exact Force Multi Compressor package; no resubmission.
"""
import os, sys, json, hashlib, re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"arrangia"/"macos"))
from notary_api import NotaryAPI

class VoicesNotaryAPI(NotaryAPI):
    def authorize_voices(self, name, evidence):
        if not self._team_verified or name != "LIBERTY-FORCE-MULTI-COMPRESSOR-TRIAL-v0.34-RECOVERY2-Mac-ARM64-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg":
            raise RuntimeError("Force Multi Compressor candidate or Apple team mismatch")
        history=self.run("history",[],evidence/"history.json",evidence/"history.stderr.log",120)
        if not isinstance(history.get("history"),list):
            raise RuntimeError("Invalid history schema")
        for record in history["history"]:
            if not isinstance(record,dict) or not record.get("name") or not record.get("id") or not record.get("status"):
                raise RuntimeError("Incomplete history record")
            if record["name"]==name:
                raise RuntimeError("A Force Multi Compressor submission already exists; inspect existing submission, do not resubmit")
        self._candidate=name

if __name__=="__main__":
    package,evidence=map(lambda x:Path(x).resolve(),sys.argv[1:])
    evidence.mkdir(parents=True,exist_ok=True)
    marker=evidence/"notary-submission-attempt.json"
    if marker.exists():raise RuntimeError("Submission already attempted")
    digest=hashlib.sha256(package.read_bytes()).hexdigest()
    with VoicesNotaryAPI(expected_team_id=os.environ["APPLE_NOTARY_TEAM_ID"].strip(),proof_directory=evidence) as api:
        api.verify_team(evidence/"api-team.json",evidence/"api-team.stderr.log")
        api.authorize_voices(package.name,evidence)
        marker.write_text(json.dumps({"candidate":package.name,"sha256":hashlib.sha256(package.read_bytes()).hexdigest(),"attempts":1}))
        response=api.run("submit",[str(package)],evidence/"notary-submit.json",evidence/"notary-submit.stderr.log",300)
        identifier=response["id"];(evidence/"notary-submission-id.txt").write_text(identifier+"\n")
        result=api.run("wait",[identifier],evidence/"notary-wait.json",evidence/"notary-wait.stderr.log",1530)
        if result.get("status")!="Accepted":raise RuntimeError("Apple did not accept Force Multi Compressor")
        print(identifier)


