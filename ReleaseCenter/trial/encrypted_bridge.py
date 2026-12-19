"""One-off encrypted transport for existing private TRIAL artifacts. No source token."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Pinned Git blob SHA of each exact private script from the reviewed MAIN commit.
PINNED = {
    "integrations/arrangia/release/sign_mac.sh": "b1d60ea14a2c77e3d7a09e381e74229030c9cd7d",
    "integrations/arrangia/release/notarize.py": "42cca0a8b1dc5298100d410b63998374a999ee98",
    "integrations/arrangia/release/check_frozen.py": "beb903848390a93cf404d88c30d01057a8b150c3",
    "integrations/arrangia/release/frozen.json": "3aa4f5f3a27f6f838029b573d6df8bebe87144da",
    "integrations/arrangia/physical/verify.py": "937498610f9d7ee8a6334a4f36869b4d9ba88670",
    "integrations/arrangia/physical/preinstall": "dd2eb86f3aec72cee1d22a947d3b5ad637fdbdf1",
    "integrations/arrangia/package_release.py": "24d7c2559163afbc36d2ea5f03cc53fdeadd469f",
    "qualification/package.py": "912881c603b3121224449e27946e93cfbcc5a18d",
}
ARTIFACTS = {
    "mac": ("5f8851f89a84ae162a89d9e9ac8a42122cb6271788637f4a5d1c67ad505be408", "LIBERTY-ARRANGIA-TRIAL-v0.12-macOS-ARM64-QUALIFICATION.pkg", "0b5b93e3eb106a9e73eb84da0a73e13378ba6cd638d868e4d917fee56847484c"),
    "windows": ("ab2db5ae8c9d092365182042812e912329491ce6a75433cf1141855130c938dd", "LIBERTY-ARRANGIA-TRIAL-v0.12-Windows-x64-QUALIFICATION.exe", "25dfb998964f60e193c95bc86960c12046d61e013fddb4436b6816f08af0db53"),
}
EXCHANGE = "arrangia-trial-0141-20261219"
AAD = EXCHANGE.encode()
def sha(data):
    return hashlib.sha256(data).hexdigest()
def b64(data):
    return base64.b64encode(data).decode("ascii")
def un64(value):
    return base64.b64decode(value, validate=True)
def oaep():
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=AAD)
def encrypt(public, data):
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    return {"key":b64(public.encrypt(key, oaep())), "nonce":b64(nonce),
            "ciphertext":b64(AESGCM(key).encrypt(nonce, data, AAD))}
def decrypt(private, envelope):
    return AESGCM(private.decrypt(un64(envelope["key"]), oaep())).decrypt(un64(envelope["nonce"]), un64(envelope["ciphertext"]), AAD)
def generate(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    dest=root/"receiver.key"
    dest.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    dest.chmod(0o600)
    (root/"receiver.pub").write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
def validate_scripts(files):
    if set(files)!=set(PINNED): raise ValueError("Script inventory")
    for path, digest in PINNED.items():
        data=un64(files[path])
        if hashlib.sha1(b"blob "+str(len(data)).encode()+b"\x00"+data).hexdigest()!=digest:
            raise ValueError("Script digest mismatch")
def download(url, out, spec):
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!="https" or not parsed.hostname or not parsed.hostname.endswith(".oaiusercontent.com") or parsed.username or parsed.password:
        raise ValueError("Unexpected transfer URL")
    # Refuse redirects to alternate hosts; temporary URLs are credentials.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    with urllib.request.build_opener(NoRedirect).open(url,timeout=120) as r:
        data=r.read(64*1024*1024)
    if sha(data)!=spec[0]: raise ValueError("Source archive digest")
    out.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names=[i.filename for i in z.infolist()]
        if sorted(names)!=sorted([spec[1],"NATIVE-BINARY-MANIFEST.json"]): raise ValueError("Unexpected archive inventory")
        for i in z.infolist():
            if stat.S_ISLNK(i.external_attr>>16) or i.file_size>64*1024*1024: raise ValueError("Unsafe member")
            raw=z.read(i)
            if i.filename==spec[1] and sha(raw)!=spec[2]: raise ValueError("Installer digest mismatch")
            (out/i.filename).write_bytes(raw)
def receive(root, repo, run_id):
    private=serialization.load_pem_private_key((root/"receiver.key").read_bytes(),password=None)
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        r=subprocess.run(["gh","api",f"repos/{repo}/contents/ReleaseCenter/arrangia-trial-exchange.json?ref=main"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        if r.returncode==0:
            try:
                payload=json.loads(un64("".join(json.loads(r.stdout)["content"].split())))
                if payload.get("exchange")==EXCHANGE and str(payload.get("run_id"))==run_id:
                    break
            except (ValueError, KeyError): pass
        time.sleep(5)
    else: raise TimeoutError("Encrypted source not received")
    obj=json.loads(decrypt(private,payload["envelope"]))
    if obj["exchange"]!=EXCHANGE or str(obj["run_id"])!=run_id:
        raise ValueError("Wrong run")
    validate_scripts(obj["scripts"])
    for path, data in obj["scripts"].items():
        target=root/path
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(un64(data))
    for name,spec in ARTIFACTS.items():
        download(obj["urls"][name],root/("frozen" if name=="mac" else "frozen-windows"),spec)
    (root/"receiver.key").unlink()
    print("Both frozen source archives and exact private scripts verified.")
def pack_output(root, recipient, destination):
    public=serialization.load_pem_public_key(recipient.read_bytes())
    folders=["release-output","release-evidence","notarized-recovery","windows-output"]
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for folder in folders:
            for p in (root/folder).rglob("*"):
                if p.is_file() and not p.is_symlink(): z.write(p,p.relative_to(root))
    result=encrypt(public,buf.getvalue())
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(result,separators=(",",":")),encoding="ascii")
    print("Encrypted delivery only; no plaintext artifacts uploaded.")
def main():
    op=sys.argv[1]
    root=Path(sys.argv[2])
    if op=="keygen": generate(root)
    elif op=="receive": receive(root,sys.argv[3],sys.argv[4])
    elif op=="pack": pack_output(root,Path(sys.argv[3]),Path(sys.argv[4]))
    else: raise ValueError("Unknown operation")
if __name__=="__main__":
    try: main()
    except Exception as error:
        # Never disclose URL, private source bytes or credentials in public workflow logs.
        print("Encrypted TRIAL transfer failed:",type(error).__name__,file=sys.stderr)
        sys.exit(1)
