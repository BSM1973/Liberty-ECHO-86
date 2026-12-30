"""Delivery guard tests, no network and no Apple credentials."""
import hashlib
from pathlib import Path
import tempfile
import os
import unittest
from unittest.mock import patch

import deliver
import intake


class Delivery(unittest.TestCase):
    def test_delivery(self):
        original=dict(id=14,state="uploaded",size=intake.SIZE,digest="sha256:"+intake.SHA)
        payload=b"xar!mock"
        sha=hashlib.sha256(payload).hexdigest()
        row=dict(id=17,name=deliver.FILE,size=len(payload),digest="sha256:"+sha,state="uploaded")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LDM_ASSET="14"), \
             patch("urllib.request.build_opener",side_effect=AssertionError("network disabled")):
            root=Path(tmp)
            package=root/deliver.FILE
            sums=root/"SHA256SUMS.txt"
            package.write_bytes(payload)
            sums.write_text(sha+"  "+deliver.FILE+"\n")
            self.assertEqual(deliver.package(root),package)
            with patch.object(deliver,"require_draft",return_value=[original,row]), \
                 patch.object(deliver,"api",return_value=payload):
                deliver.upload(package)
            for rows in ([],[row],[original,row,row],[original,dict(row,state="new")],
                         [original,dict(row,name="unknown")],[original,dict(row,size=11)],
                         [original,dict(row,digest="sha256:"+"0"*64)],[original,row]):
                with patch.object(deliver,"require_draft",return_value=rows), \
                     patch.object(deliver,"api",return_value=b"xar!evil"), self.assertRaises(ValueError):
                    deliver.upload(package)
            sums.write_text("invalid")
            with self.assertRaises(ValueError):
                deliver.package(root)


if __name__=="__main__":
    unittest.main()
