"""One-off SFZ trial release bridge. Only encrypted transfers before physical approval."""
import base64, hashlib, io, json, os, pathlib, re, stat, struct, subprocess, sys, time, urllib.parse, urllib.request, zipfile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
P=pathlib.Path
EX='sfz-trial-015-50596118348'
AAD=EX.encode()
SPECS={
 'mac':('9e0d04cc41e065d03c4cd35740c2fb911e823f8ce798a629070c64a75d34e029','LIBERTY-SFZ-REBORN-TRIAL-0.12.0-Mac-ARM64-QUALIFICATION-UNSIGNED.pkg'),
 'win':('a14c867ee8515eabe87faa9e927fc8251f4299c11f1a48b5956b092006ecc477','LIBERTY-SFZ-REBORN-TRIAL-0.12.0-Windows-x64-QUALIFICATION-UNSIGNED.exe')
}
def sha(data): return hashlib.sha256(data).hexdigest()
def b64(x): return base64.b64encode(x).decode('ascii')
def un64(x): return base64.b64decode(x,validate=True)
def oaep(): return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=AAD)
def encrypt(pub,data):
    k=AESGCM.generate_key(bit_length=256); n=os.urandom(12)
    return dict(key=b64(pub.encrypt(k,oaep())),nonce=b64(n),ciphertext=b64(AESGCM(k).encrypt(n,data,AAD)))
def decrypt(key,e): return AESGCM(key.decrypt(un64(e['key']),oaep())).decrypt(un64(e['nonce']),un64(e['ciphertext']),AAD)
def keygen(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    k=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    (root/'receiver.key').write_bytes(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (root/'receiver.key').chmod(0o600)
    (root/'receiver.pub').write_bytes(k.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
def receive(root,repo,run):
    key=serialization.load_pem_private_key((root/'receiver.key').read_bytes(),None)
    deadline=time.monotonic()+1200
    while time.monotonic()<deadline:
        r=subprocess.run(['gh','api',f'repos/{repo}/contents/ReleaseCenter/sfz-trial-exchange.json?ref=main'],capture_output=True)
        if r.returncode==0:
            try:
                v=json.loads(un64(''.join(json.loads(r.stdout)['content'].split())))
                if v['exchange']==EX and str(v['run_id'])==run: break
            except (ValueError,KeyError): pass
        time.sleep(5)
    else: raise TimeoutError('No matching request')
    obj=json.loads(decrypt(key,v['envelope']))
    assert obj['exchange']==EX and str(obj['run_id'])==run
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a,**kw): return None
    for platform,(digest,name) in SPECS.items():
        url=obj['urls'][platform]; u=urllib.parse.urlsplit(url)
        assert u.scheme=='https' and u.hostname.endswith('.oaiusercontent.com') and not u.username and not u.password
        with urllib.request.build_opener(NoRedirect).open(url,timeout=180) as rr:
            data=rr.read(100*1024*1024)
        assert sha(data)==digest
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert sorted(z.namelist())==sorted([name,'SHA256SUMS.txt'])
            assert all(not stat.S_ISLNK(f.external_attr>>16) and f.file_size<150*1024*1024 for f in z.infolist())
            installer=z.read(name); side=z.read('SHA256SUMS.txt').decode('utf-8-sig').strip().split()
            assert side==[sha(installer),name]
        (root/name).write_bytes(installer)
        if platform=='win':
            assert installer[:2]==b'MZ'
            pe=struct.unpack_from('<I',installer,60)[0]
            assert installer[pe:pe+4]==b'PE\x00\x00'
            magic=struct.unpack_from('<H',installer,pe+24)[0]
            assert magic in (0x10b,0x20b)
            sec=pe+24+(96 if magic==0x10b else 112)+8*4
            addr,size=struct.unpack_from('<II',installer,sec)
            assert addr==size==0, 'Unexpected signature: require manual verification'
            (root/'windows-status.json').write_text(json.dumps({'sha256':sha(installer),'authenticode':'unsigned','source_run':50596118348,'x64_install_ci':'passed','physical_host':'not_qualified'}))
    (root/'receiver.key').unlink()
    print('Exact frozen candidate hashes and Windows PE checked; no source published.')
def pack(root,pub,out):
    public=serialization.load_pem_public_key(pub.read_bytes())
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for folder in ('release-output','release-evidence'):
            for f in (root/folder).rglob('*'):
                if f.is_file() and not f.is_symlink(): z.write(f,f.relative_to(root))
        for f in root.glob('LIBERTY-*.exe'):
            z.write(f,'windows/'+f.name)
        if (root/'windows-status.json').exists(): z.write(root/'windows-status.json','windows/status.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(encrypt(public,buf.getvalue()),separators=(',',':')))
def main():
    op=sys.argv[1]; root=P(sys.argv[2])
    if op=='keygen': keygen(root)
    elif op=='receive': receive(root,*sys.argv[3:])
    elif op=='pack': pack(root,P(sys.argv[3]),P(sys.argv[4]))
if __name__=='__main__':
    try: main()
    except Exception as e:
        print('Secure SFZ transfer failed:',type(e).__name__,file=sys.stderr)
        sys.exit(1)
