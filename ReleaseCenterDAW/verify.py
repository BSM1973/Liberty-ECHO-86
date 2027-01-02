"""Check approved BASE archive and native executable before signing. No payload execution."""
import hashlib, json, pathlib, struct, zipfile
root=pathlib.Path("imported")
sha="7be9b9e2ecd8402949b080871ead4b1bbaaab5f0"
for platform, executable in (("macOS-arm64","Liberty.app/Contents/MacOS/Liberty"),("Windows-x64","Liberty.exe")):
    folder=root/platform
    evidence=json.loads((folder/"BASE-PROVENANCE.json").read_text())
    assert evidence["source"]["commit"]==sha and evidence["edition"]=="BASE"
    assert evidence["platform"]==platform and evidence["dependency_lock"]["status"]=="MATCHED"
    assert evidence["configuration"]=={"native_preview":False,"hosted_qa_fixture":False}
    with zipfile.ZipFile(folder/f"Liberty-BASE-Candidate-{platform}.zip") as z:
        with z.open(executable) as f:
            h=hashlib.sha256()
            header=f.read(64); h.update(header)
            if platform=="macOS-arm64":
                assert header[:4]==bytes.fromhex("cffaedfe") and struct.unpack_from("<I",header,4)[0]==0x100000c
            else:
                assert header[:2]==b"MZ"
                off=struct.unpack_from("<I",header,60)[0]
                assert 64<=off<=1024*1024
                chunk=f.read(off-64+26); h.update(chunk)
                pe=chunk[-26:]
                assert pe[:4]==b"PE\0\0" and struct.unpack_from("<H",pe,4)[0]==0x8664 and struct.unpack_from("<H",pe,24)[0]==0x20b
            for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
            assert h.hexdigest()==evidence["binary"]["sha256"]
        assert z.getinfo(executable).file_size==evidence["binary"]["bytes"]
    print(platform,"exact native binary and BASE provenance verified")
