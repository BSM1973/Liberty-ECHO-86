import os,sys,json,base64,hashlib,time,subprocess,pathlib,zipfile,urllib.request,urllib.parse,shutil
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.hazmat.primitives.asymmetric import padding,rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
P=pathlib.Path
EX='mpc-trial-beta-17660168111-17662173862'
specs={
 'mini':('liberty-mini-legend-trial-1.0.0-mpc.zip','fd8718a271cbf483e85609c406e8b862ca1743b5c0efc0417831aa6cb8a8d7b1','f127566ea26e8fbcc5d3632e9c91f2da6ef6ed3390257aa8669fbc9d46c23413'),
 'infinity':('liberty-infinity-trial-0.9.12-mpc.zip','743cf322ce44b77b0affd3f52f52827d097a4de9399db88a3a82b075926fcf82','993b490deb569badbfc85c7dcb30fd00bb1e52cd815461d6c5ce8965fbb735b4')}
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
def b64(s):return base64.b64decode(s,validate=True)
root=P(sys.argv[2]);root.mkdir(parents=True,exist_ok=True)
if sys.argv[1]=='keygen':
 k=rsa.generate_private_key(public_exponent=65537,key_size=3072)
 (root/'receiver.key').write_bytes(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
 (root/'receiver.pub').write_bytes(k.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
else:
 k=serialization.load_pem_private_key((root/'receiver.key').read_bytes(),None)
 deadline=time.monotonic()+1800
 while time.monotonic()<deadline:
  try:
   raw=json.loads(subprocess.check_output(['gh','api',f'repos/{os.environ["GITHUB_REPOSITORY"]}/contents/ReleaseCenter/mpc-beta-exchange.json?ref=main'],stderr=subprocess.DEVNULL))
   v=json.loads(b64(''.join(raw['content'].split())))
   if v['exchange']==EX and str(v['run_id'])==os.environ['GITHUB_RUN_ID']:break
  except (ValueError,KeyError,subprocess.CalledProcessError):pass
  time.sleep(8)
 else:raise TimeoutError('No matching transfer')
 e=v['envelope'];aad=EX.encode()
 obj=json.loads(AESGCM(k.decrypt(b64(e['key']),padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=aad))).decrypt(b64(e['nonce']),b64(e['ciphertext']),aad))
 assert obj['exchange']==EX and str(obj['run_id'])==os.environ['GITHUB_RUN_ID']
 class NoRedirect(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,*a,**kw):return None
 for product,(name,outer,inner) in specs.items():
  url=obj['urls'][product];u=urllib.parse.urlsplit(url)
  assert u.scheme=='https' and u.hostname.endswith('.oaiusercontent.com') and not u.username and not u.password
  path=root/(product+'.outer.zip')
  try:
   with urllib.request.build_opener(NoRedirect).open(url,timeout=240) as r,open(path,'wb') as f:shutil.copyfileobj(r,f)
  except Exception:raise RuntimeError('Private artifact retrieval failed') from None
  assert sha(path)==outer
  with zipfile.ZipFile(path) as z:
   assert z.namelist()==[name],z.namelist()
   with z.open(name) as src,open(root/name,'wb') as dst:shutil.copyfileobj(src,dst)
  assert sha(root/name)==inner
  with zipfile.ZipFile(root/name) as z:
   assert z.testzip() is None
   for arch,cl,machine in [('arm32',1,40),('arm64',2,183)]:
    names=[n for n in z.namelist() if n.endswith(arch+'.so')]
    assert len(names)==1
    with z.open(names[0]) as f:h=f.read(20)
    assert h[:4]==b'\x7fELF' and h[4]==cl and int.from_bytes(h[18:20],'little')==machine
  print(name,inner,flush=True)
  path.unlink()
 (root/'receiver.key').unlink()
