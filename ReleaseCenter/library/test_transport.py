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
