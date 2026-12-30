"""Receipt and draft checks with no network, PKG, GitHub token or Apple key."""
import io
import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import intake


class Gate(unittest.TestCase):
    def test_asset_binding(self):
        a=dict(id=14,state="uploaded",size=intake.SIZE,digest="sha256:"+intake.SHA)
        self.assertEqual(intake.source_asset([a],14),a)
        for assets in ([],[a,a],[dict(a,id=15)],[dict(a,size=0)],[dict(a,state="new")],
                       [dict(a,digest="sha256:" + "0"*64)]):
            with self.assertRaises(ValueError):
                intake.source_asset(assets,14)

    def test_wait_for_original(self):
        a=dict(id=14,state="uploaded",size=intake.SIZE,digest="sha256:"+intake.SHA)
        with patch.object(intake.time,"sleep"),patch.object(intake,"require_draft",side_effect=[[],[dict(a,state="new")],[a]]):
            self.assertEqual(intake.wait_for_original(),14)
        for assets in ([],[a,a],[dict(a,size=1)],[dict(a,id=-1)],[dict(a,digest="sha256:"+"0"*64)]):
            with patch.object(intake.time,"sleep"),patch.object(intake,"require_draft",return_value=assets),self.assertRaises(ValueError):
                intake.wait_for_original()

    def test_public_release_refused(self):
        hidden=dict(id=intake.DRAFT,draft=True,published_at=None,tag_name=intake.TAG,assets=[])
        with patch.object(intake,"api",return_value=hidden):
            self.assertEqual(intake.require_draft(),[])
        for change in (dict(id=1),dict(draft=False),dict(published_at="2026-12-30"),dict(tag_name="other")):
            with patch.object(intake,"api",return_value=dict(hidden,**change)),self.assertRaises(ValueError):
                intake.require_draft()

    def test_receipt_binding(self):
        rev="f"*40
        report=intake.receipt(42,rev,1)
        file=io.BytesIO()
        with zipfile.ZipFile(file,"w") as archive:
            archive.writestr("approved.json",json.dumps(report))
        data=file.getvalue()
        digest=hashlib.sha256(data).hexdigest()
        run=dict(id=42,head_sha=rev,path=intake.QUALIFY,head_repository=dict(full_name=intake.REPO),
                 head_branch=intake.BRANCH,event="push",status="completed",conclusion="success",run_attempt=1)
        row=dict(id=44,name=intake.RECEIPT,expired=False,workflow_run=dict(id=42,head_sha=rev),
                 digest="sha256:"+digest,size_in_bytes=len(data))
        with tempfile.TemporaryDirectory() as d,patch.object(intake,"ROOT",Path(d)),patch.object(intake,"receive") as read:
            with patch.object(intake,"api",side_effect=[run,row,data]):
                intake.confirm(42,rev,1,44,digest)
            read.assert_called_once_with(1)
            self.assertEqual(json.loads((Path(d)/"approved.json").read_text()),report)
            read.reset_mock()
            for a,b,c in ((dict(run,conclusion="failure"),row,data),(dict(run,head_sha="1"*40),row,data),
                          (dict(run,run_attempt=2),row,data),(run,dict(row,expired=True),data),
                          (run,dict(row,id=100),data),(run,row,b"different")):
                with patch.object(intake,"api",side_effect=[a,b,c]),self.assertRaises(ValueError):
                    intake.confirm(42,rev,1,44,digest)
            with patch.object(intake,"api",side_effect=[run,row,data]),self.assertRaises(ValueError):
                intake.confirm(42,rev,99,44,digest)
            read.assert_not_called()


if __name__=="__main__":
    unittest.main()
