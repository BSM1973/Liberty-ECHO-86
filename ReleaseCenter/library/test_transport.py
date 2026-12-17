from pathlib import Path
import tempfile
import zipfile
import subprocess
import sys
import os
import remote

tools = Path(sys.argv[1]).resolve()
ext = ".exe" if os.name == "nt" else ""
age = tools / ("age" + ext)
keygen = tools / ("age-keygen" + ext)
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    keys = root / "keys.txt"
    subprocess.run([keygen, "-o", keys], check=True)
    public = subprocess.check_output([keygen, "-y", keys]).decode().strip()
    assert remote.RECIPIENT.fullmatch(public)
    original = root / "bank.zip"
    with zipfile.ZipFile(original, "w") as z:
        z.writestr("test-bank/manifest.json", "{}")
        z.writestr("test-bank/Content/Étude.wav", bytes(range(256)) * 1000)
    encrypted = root / "input.age"
    subprocess.run([age, "-r", public, "-o", encrypted, original], check=True)
    remote.PART = 65536
    parts = root / "parts"
    parts.mkdir()
    entries = remote.split_file(encrypted, "input", parts)
    assert len(entries) > 1
    joined = root / "joined.age"
    remote.join_parts(entries, "input", parts, joined)
    assert joined.read_bytes() == encrypted.read_bytes()
    restored = root / "restored.zip"
    subprocess.run([age, "-d", "-i", keys, "-o", restored, joined], check=True)
    assert original.read_bytes() == restored.read_bytes()
    assert (remote.safe_unpack(restored, root / "unpacked") / "Content/Étude.wav").is_file()
    corrupt = root / "corrupt.age"
    data = bytearray(encrypted.read_bytes())
    data[-10] ^= 1
    corrupt.write_bytes(data)
    failed = subprocess.run([age, "-d", "-i", keys, "-o", root / "bad.zip", corrupt])
    assert failed.returncode != 0
    malicious = root / "traversal.zip"
    with zipfile.ZipFile(malicious, "w") as z:
        z.writestr("../outside", "bad")
    try:
        remote.safe_unpack(malicious, root / "blocked")
    except ValueError:
        pass
    else:
        raise AssertionError("Archive traversal was accepted")
    assert not (root / "outside").exists()
print("Encrypted multi-part transport, Unicode paths, tampering and traversal tests passed.")

# Verify the real GitHub draft exchange used by the app with synthetic ciphertext.
# Never publish a release or upload a bank in this test.
import json
import uuid
if os.environ.get("GH_TOKEN"):
    tag = "studio-private-" + uuid.uuid4().hex
    draft = json.loads(remote.gh("api", "--method", "POST", f"repos/{remote.REPO}/releases",
        "-f", f"tag_name={tag}", "-f", "name=Studio — transport test", "-F", "draft=true"))
    rid = str(draft["id"])
    try:
        assert draft["draft"] and draft["tag_name"] == tag
        with tempfile.TemporaryDirectory() as testdir:
            tmp = Path(testdir)
            key = tmp / "test.key"
            subprocess.run([keygen, "-o", key], check=True)
            public = subprocess.check_output([keygen, "-y", key]).decode().strip()
            original = tmp / "test.txt"
            original.write_text("Synthetic Studio exchange test; no user data.")
            asset = tmp / "test.age"
            subprocess.run([age, "-r", public, "-o", asset, original], check=True)
            remote.upload(tag, rid, [asset])
            listing = remote.assets(tag, rid)
            assert listing[asset.name]["uploader"]["login"] == "github-actions[bot]"
            retrieved = tmp / "retrieved"
            retrieved.mkdir()
            downloaded = remote.download(tag, rid, asset.name, retrieved)
            assert downloaded.read_bytes() == asset.read_bytes()
    finally:
        remote.release(tag, rid)
        remote.gh("api", "--method", "DELETE", f"repos/{remote.REPO}/releases/{rid}")
    print("Authenticated GitHub draft upload, bot identity, download and deletion passed.")
