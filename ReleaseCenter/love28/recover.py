import base64, hashlib, io, json, os, pathlib, sys, time, zipfile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import bridge
P=pathlib.Path
ROOT=P(sys.argv[1]); previous=P(sys.argv[2]); output=P(sys.argv[3])
EX='love-eq-trial-v028-recovery-51029079515'
RUN=os.environ['GITHUB_RUN_ID']; repo=os.environ['GITHUB_REPOSITORY']
deadline=time.monotonic()+1800
while time.monotonic()<deadline:
    try:
        raw=json.loads(bridge.gh(f'repos/{repo}/contents/ReleaseCenter/love28-recovery-exchange.json?ref=main',os.environ['GH_TOKEN']))
        msg=json.loads(bridge.un64(''.join(raw['content'].split())))
        if msg['exchange']==EX and str(msg['run_id'])==RUN: break
    except (ValueError, KeyError, OSError, bridge.subprocess.CalledProcessError): pass
    time.sleep(10)
else: raise TimeoutError('No matching recovery authorization')
key=serialization.load_pem_private_key((ROOT/'receiver.key').read_bytes(),None)
original=json.loads(previous.read_text())
# Only the one-time AES key for the frozen recovery artifact is re-wrapped.
original['key']=msg['wrapped_key']
raw=bridge.decrypt(key,original)
assert hashlib.sha256(raw).hexdigest()=='c11496452fce968707de45978ab22117de8a6aa64f90b2b00fdd5f2e345cfc35'
(ROOT/'receiver.key').unlink()
with zipfile.ZipFile(io.BytesIO(raw)) as z:
    assert json.loads(z.read('release-evidence/notary-wait.json'))['status']=='Accepted'
    assert json.loads(z.read('release-evidence/notary-wait.json'))['id']=='51a2d712-21ff-40b1-bc82-c448efeed6ac'
    specs={
        'notarized-recovery/LIBERTY-LOVE-EQ-TRIAL-v0.28-Mac-ARM64-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg':('LIBERTY-LOVE-EQ-TRIAL-14-jours-Mac-ARM64-SIGNED-NOTARIZED.pkg','926d1fc1109fd6f6a0dd3ac00555ff88a6da03ded17db92faa682a43f2e9dfa5'),
        'windows/LIBERTY-LOVE-EQ-TRIAL-0.1.0-Windows-x64-QUALIFICATION-UNSIGNED.exe':('LIBERTY-LOVE-EQ-TRIAL-14-jours-Windows-x64-UNSIGNED.exe','30491dfdfd507fbeb6802d201a33dde8a6d12b3ab2f26fcda694d76bbe5c1b0f')}
    output.mkdir(parents=True,exist_ok=True)
    for path,(name,digest) in specs.items():
        data=z.read(path); assert hashlib.sha256(data).hexdigest()==digest
        (output/name).write_bytes(data)
print('Exact accepted and stapled PKG plus original Windows EXE recovered. No Apple submission.')
