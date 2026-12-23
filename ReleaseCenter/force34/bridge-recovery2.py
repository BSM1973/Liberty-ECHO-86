"""Private Force Multi Compressor candidate transfer; public repository sees ciphertext only."""
import base64, hashlib, io, json, os, pathlib, stat, subprocess, sys, time, urllib.parse, urllib.request, zipfile
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
P=pathlib.Path
EX='force-multi-compressor-trial-v034-recovery2-51297759325'
RUN=51297759325
SOURCE='BSM1973/Liberty-Trial-Engine'
SOURCE_SHA='cb4ed26be95452dcd0395ad7515de15f6c375878'
SPECS={
 'mac':('FORCE-MULTI-COMPRESSOR-TRIAL-v0.34-ARM64-macOS-PRIVATE-QUALIFICATION','LIBERTY-FORCE-MULTI-COMPRESSOR-TRIAL-0.2.7-Mac-ARM64-QUALIFICATION-UNSIGNED.pkg'),
 'windows':('FORCE-MULTI-COMPRESSOR-TRIAL-v0.34-X64-Windows-PRIVATE-QUALIFICATION','LIBERTY-FORCE-MULTI-COMPRESSOR-TRIAL-0.2.7-Windows-x64-QUALIFICATION-UNSIGNED.exe')
}
AAD=EX.encode()
def sha(d): return hashlib.sha256(d).hexdigest()
def b64(d): return base64.b64encode(d).decode('ascii')
def un64(d): return base64.b64decode(d,validate=True)
def oaep(): return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=AAD)
def encrypt(pub,data):
    k=AESGCM.generate_key(bit_length=256); n=os.urandom(12)
    return dict(key=b64(pub.encrypt(k,oaep())),nonce=b64(n),ciphertext=b64(AESGCM(k).encrypt(n,data,AAD)))
def decrypt(key,e): return AESGCM(key.decrypt(un64(e['key']),oaep())).decrypt(un64(e['nonce']),un64(e['ciphertext']),AAD)
def gh(path,token):
    return subprocess.check_output(['gh','api',path],env=dict(os.environ,GH_TOKEN=token),stderr=subprocess.DEVNULL)
def keygen(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    k=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    (root/'receiver.key').write_bytes(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (root/'receiver.key').chmod(0o600)
    (root/'receiver.pub').write_bytes(k.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
def ingest(root,platform,data,digest):
    expected={'mac':'038a05a17e10e7715e8d8fe6f1618383f914376141ce62355ad3119cd88c6ee2','windows':'943e56e0464909ae0b87f9f32a22c1b736ccd83bf5ab64bbcfc437a8658f0cbf'}
    assert sha(data)==digest.removeprefix('sha256:')==expected[platform]
    name=SPECS[platform][1]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sorted(z.namelist())==sorted([name,'SHA256SUMS.txt'])
        assert all(not stat.S_ISLNK(f.external_attr>>16) and f.file_size<200*1024*1024 for f in z.infolist())
        installer=z.read(name)
        assert z.read('SHA256SUMS.txt').decode('utf-8-sig').strip().split()==[sha(installer),name]
    assert installer[:4]==b'xar!' if platform=='mac' else installer[:2]==b'MZ'
    (root/name).write_bytes(installer)
    return {'filename':name,'sha256':sha(installer),'artifact_sha256':sha(data)}
def receive(root,repo,rc_run):
    key=serialization.load_pem_private_key((root/'receiver.key').read_bytes(),None)
    deadline=time.monotonic()+3600
    private=os.getenv('TRIAL_READ_TOKEN','')
    public=os.environ['GH_TOKEN']
    info=None
    if private:
        try: info=json.loads(gh(f'repos/{SOURCE}/actions/runs/{RUN}',private))
        except subprocess.CalledProcessError: pass
    if info:
        print('Scoped private read access available; waiting for green source run.',flush=True)
        while time.monotonic()<deadline:
            assert info['head_sha']==SOURCE_SHA
            if info['status']=='completed':
                assert info['conclusion']=='success', 'Source run not green; refusing signing'
                break
            time.sleep(20)
            info=json.loads(gh(f'repos/{SOURCE}/actions/runs/{RUN}',private))
        else: raise TimeoutError('Source still running')
        artifacts=json.loads(gh(f'repos/{SOURCE}/actions/runs/{RUN}/artifacts',private))['artifacts']
        proofs={}
        for platform,(label,name) in SPECS.items():
            items=[a for a in artifacts if a['name']==label and not a['expired']]
            assert len(items)==1 and items[0]['workflow_run']['id']==RUN and items[0]['workflow_run']['head_sha']==SOURCE_SHA
            assert items[0]['id']=={'mac':17648546847,'windows':17649266579}[platform]
            a=items[0]
            proofs[platform]=ingest(root,platform,gh(f'repos/{SOURCE}/actions/artifacts/{a["id"]}/zip',private),a['digest'])
    else:
        print('Awaiting encrypted, run-specific transfer; no repository token requested.',flush=True)
        while time.monotonic()<deadline:
            try:
                raw=json.loads(gh(f'repos/{repo}/contents/ReleaseCenter/force34-recovery2-exchange.json?ref=main',public))
                v=json.loads(un64(''.join(raw['content'].split())))
                if v['exchange']==EX and str(v['run_id'])==rc_run: break
            except (subprocess.CalledProcessError,ValueError,KeyError): pass
            time.sleep(10)
        else: raise TimeoutError('No matching encrypted request')
        obj=json.loads(decrypt(key,v['envelope']))
        assert obj['exchange']==EX and str(obj['run_id'])==rc_run and obj['source_sha']==SOURCE_SHA and obj['source_run']==RUN and obj['conclusion']=='success'
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*a,**kw): return None
        proofs={}
        for platform in SPECS:
            url=obj['urls'][platform]; u=urllib.parse.urlsplit(url)
            assert u.scheme=='https' and u.hostname.endswith('.oaiusercontent.com') and not u.username and not u.password
            with urllib.request.build_opener(NoRedirect).open(url,timeout=180) as rr: data=rr.read(200*1024*1024)
            proofs[platform]=ingest(root,platform,data,obj['digests'][platform])
    (root/'receiver.key').unlink()
    evidence=root/'release-evidence'; evidence.mkdir()
    (evidence/'source.json').write_text(json.dumps({'source_run':RUN,'source_sha':SOURCE_SHA,'full_sha':'107ba11f66404188a814812ab85cc0769418acb0','edition':'TRIAL','files':proofs},indent=2))
    print('Exact candidate ZIP and installer SHA-256 verified on both platforms.',flush=True)
def pack(root,pub,out):
    public=serialization.load_pem_public_key(pub.read_bytes())
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for folder in ('release-output','release-evidence','notarized-recovery'):
            for f in (root/folder).rglob('*'):
                if f.is_file() and not f.is_symlink(): z.write(f,f.relative_to(root))
        for f in root.glob('LIBERTY-*.exe'): z.write(f,'windows/'+f.name)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(encrypt(public,buf.getvalue()),separators=(',',':')))
if __name__=='__main__':
    op=sys.argv[1]; root=P(sys.argv[2])
    if op=='keygen': keygen(root)
    elif op=='receive': receive(root,*sys.argv[3:])
    elif op=='pack': pack(root,P(sys.argv[3]),P(sys.argv[4]))
    else: raise ValueError('Unknown operation')

