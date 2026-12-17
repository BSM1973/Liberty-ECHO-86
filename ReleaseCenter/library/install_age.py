"""Download pinned age executables, verify exact release hashes before extraction."""
import hashlib
import io
import os
from pathlib import Path
import platform
import sys
import tarfile
import urllib.request
import zipfile

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
if sys.platform == "darwin" and platform.machine() == "arm64":
    name = "age-v1.3.1-darwin-arm64.tar.gz"
    digest = "01120ea2cbf0463d4c6bd767f99f3271bbed1cdc8a9aa718a76ba1fe4f01998b"
elif os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"):
    name = "age-v1.3.1-windows-amd64.zip"
    digest = "c56e8ce22f7e80cb85ad946cc82d198767b056366201d3e1a2b93d865be38154"
else:
    raise RuntimeError("Unexpected signing runner architecture")
url = "https://github.com/FiloSottile/age/releases/download/v1.3.1/" + name
with urllib.request.urlopen(url, timeout=120) as response:
    data = response.read(64 * 1024 * 1024)
if hashlib.sha256(data).hexdigest() != digest:
    raise RuntimeError("Age download digest mismatch")
if name.endswith(".zip"):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for tool in ("age.exe", "age-keygen.exe"):
            matches = [f for f in z.namelist() if f.rsplit("/", 1)[-1] == tool]
            if len(matches) != 1:
                raise RuntimeError("Missing encryption binary")
            (out / tool).write_bytes(z.read(matches[0]))
else:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        for tool in ("age", "age-keygen"):
            matches = [f for f in t.getmembers() if f.isfile() and f.name.rsplit("/", 1)[-1] == tool]
            if len(matches) != 1:
                raise RuntimeError("Missing encryption binary")
            path = out / tool
            path.write_bytes(t.extractfile(matches[0]).read())
            path.chmod(0o755)
