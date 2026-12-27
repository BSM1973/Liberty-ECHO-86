"""One private job's Apple Notary v2 client. No CLI, key file, redirects or logs.

create() returns sensitive S3 upload credentials to its caller. Never log the
return value or forward it. The caller must prevent overlapping jobs and verify
the signed batch before use. Apple lists only the 100 most recent submissions.
https://developer.apple.com/documentation/notaryapi
"""
import base64
import hashlib
import http.client
import json
import os
import re
import ssl
import subprocess
import threading
import time

HOST = 'appstoreconnect.apple.com'
PATH = '/notary/v2/submissions'
PROOF = 'e52ee2f0-39ed-4827-be60-7a6acdfffa5a'
BUCKET = 'notary-submissions-prod'
PRODUCTS = frozenset("""
fm-emancipation equilibrium-grain evasion-convoverb force-multi-compressor
love-eq pedal-legends unchained-drive voices-audacity echo-86 magneto-legends
organix sfz-reborn serenity-wavetable vocal-studio arrangia
""".split())
_UUID = re.compile('[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', re.I)
_FIELDS = ('bucket', 'object', 'awsAccessKeyId', 'awsSecretAccessKey', 'awsSessionToken')
_LOCK = threading.RLock()
_attempted = set()
_cached = None


class Stop(RuntimeError):
    """Fixed codes only. No raw Apple, HTTP or OpenSSL errors."""


def _need(condition, code='E_RESPONSE'):
    if not condition:
        raise Stop(code)


def _uuid(value, code='E_ID'):
    _need(isinstance(value, str) and _UUID.fullmatch(value)
          and value != '00000000-0000-0000-0000-000000000000', code)
    return value.lower()


def _key(text):
    try:
        _need(0 < len(text) <= 8192, 'E_ACCOUNT')
        raw = text.strip().encode('ascii')
        marker = b'-----BEGIN PRIVATE KEY-----'
        if not raw.startswith(marker):
            raw = base64.b64decode(b''.join(raw.split()), validate=True).strip()
        raw = raw.replace(b'\\n', b'\n').replace(b'\r\n', b'\n').strip()
        _need(len(raw) < 1024 and re.fullmatch(
            rb'-----BEGIN PRIVATE KEY-----\n[A-Za-z0-9+/=\n]+\n-----END PRIVATE KEY-----', raw),
            'E_ACCOUNT')
        return raw+b'\n'
    except (ValueError, UnicodeError):
        raise Stop('E_ACCOUNT') from None


def _sign(key, message):
    # The same Node.js runtime as the receiver. Only signed data crosses stdin.
    import shutil
    node=shutil.which("node",path=os.environ.get("PATH") or "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
    _need(node and os.path.isabs(node),'E_SIGN')
    code="""
    const c=require('node:crypto'),fs=require('node:fs');
    const {key,message}=JSON.parse(fs.readFileSync(0,'utf8'));
    const k=c.createPrivateKey(key);
    if(k.asymmetricKeyType!=='ec' || k.asymmetricKeyDetails.namedCurve!=='prime256v1') process.exit(1);
    const sig=c.sign('sha256',Buffer.from(message,'ascii'),{key:k,dsaEncoding:'ieee-p1363'});
    process.stdout.write(sig);
    """
    try:
        p = subprocess.run([node, '-e',code], input=_json(dict(key=key.decode('ascii'),message=message.decode('ascii'))),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           env={'PATH':'/usr/bin:/bin','LC_ALL':'C'}, timeout=12, check=False)
        _need(p.returncode == 0 and len(p.stdout)==64, 'E_SIGN')
        return p.stdout
    except (OSError, subprocess.SubprocessError):
        raise Stop('E_SIGN') from None


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=')


def _json(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def _jwt(key, kid, issuer, now):
    header = _b64(_json(dict(alg='ES256', kid=kid, typ='JWT')))
    payload = _b64(_json(dict(iss=issuer, aud='appstoreconnect-v1', iat=now-5, exp=now+600)))
    msg = header+b'.'+payload
    return (msg+b'.'+_b64(_sign(key, msg))).decode('ascii')


def _unique(items):
    obj = dict(items)
    _need(len(obj) == len(items))
    return obj


def _request(token, *, uid=None, payload=None):
    """One direct TLS request. No fallback endpoint, automatic retry or redirect."""
    _need(uid is None or payload is None)
    path = PATH if uid is None else PATH+'/'+_uuid(uid)
    post = payload is not None
    headers = {'Authorization': 'Bearer '+token, 'Accept': 'application/json',
               'User-Agent': 'Liberty-Release-Center/1'}
    body = None
    if post:
        body = _json(payload)
        headers['Content-Type'] = 'application/json'
    try:
        context = ssl.create_default_context()
        if hasattr(context, 'keylog_filename'):
            context.keylog_filename = None
        con = http.client.HTTPSConnection(HOST, timeout=30, context=context)
        try:
            con.set_debuglevel(0)
            con.request('POST' if post else 'GET', path, body=body, headers=headers)
            with con.getresponse() as response:
                _need(response.status == 200, 'E_AUTH' if response.status in (401,403) else 'E_HTTP')
                raw = response.read(1024**2+1)
        finally:
            con.close()
        _need(0 < len(raw) <= 1024**2)
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        _need(type(doc) is dict and 'data' in doc and 'errors' not in doc)
        return doc['data']
    except Stop:
        raise
    except Exception:
        raise Stop('E_HTTP') from None


def _item(row):
    _need(type(row) is dict and row.get('type') == 'submissions'
          and type(row.get('attributes')) is dict)
    attrs = row['attributes']
    name, state = attrs.get('name'), attrs.get('status')
    _need(isinstance(name, str) and 0 < len(name) <= 4096 and
          isinstance(state, str) and 0 < len(state) <= 64 and state.isprintable())
    return dict(id=_uuid(row.get('id')), name=name, status=state)


def _token():
    # A cached token is private to this process and bound to the credentials.
    # Prove membership of the release team on each issuance. UUID lookup works
    # even if the historical submission is older than the last 100 entries.
    global _cached
    try:
        with _LOCK:
            keys = ('APPLE_NOTARY_TEAM_ID', 'IOS_TEAM_ID', 'IOS_ASC_KEY_ID', 'IOS_ASC_ISSUER_ID')
            team, ios, kid, issuer = (os.environ.get(k, '').strip() for k in keys)
            _need(team == ios and re.fullmatch('[A-Z0-9]{10}', team)
                  and re.fullmatch('[A-Z0-9]{10}', kid), 'E_ACCOUNT')
            issuer = _uuid(issuer, 'E_ACCOUNT')
            private = _key(os.environ.get('IOS_ASC_PRIVATE_KEY', ''))
            tag = (team, kid, issuer, hashlib.sha256(private).digest())
            now = int(time.time())
            if _cached and _cached[0] == tag and _cached[1] <= now < _cached[1]+480:
                return _cached[2]
            token = _jwt(private, kid, issuer, now)
            proof = _item(_request(token, uid=PROOF))
            _need(proof['id'] == PROOF and proof['status'] == 'Accepted', 'E_TEAM')
            _cached = (tag, now, token)
            return token
    except Stop:
        raise
    except Exception:
        raise Stop('E_ACCOUNT') from None


def history():
    """Return id, name and status for up to 100 recent Apple submissions."""
    data = _request(_token())
    _need(type(data) is list and len(data) <= 100, 'E_HISTORY')
    records = [_item(row) for row in data]
    _need(len(records) == len({row['id'] for row in records}), 'E_HISTORY')
    return records


def status(id, expected_name=None):
    """Return the Apple status, checking the exact ID and optional original name."""
    uid = _uuid(id)
    row = _item(_request(_token(), uid=uid))
    _need(row['id'] == uid and (expected_name is None or row['name'] == expected_name), 'E_MISMATCH')
    _need(row['status'] in ('In Progress', 'Accepted', 'Invalid', 'Rejected'), 'E_STATUS')
    return row['status']


def _upload(data):
    # Both type strings appear in Apple's published examples.
    _need(type(data) is dict and data.get('type') in ('newSubmissions', 'submissionsPostResponse')
          and type(data.get('attributes')) is dict)
    attrs = data['attributes']
    _need(all(isinstance(attrs.get(k), str) for k in _FIELDS))
    obj = attrs['object']
    _need(attrs['bucket'] == BUCKET and 0 < len(obj) <= 1024
          and not any(p in ('', '.', '..') for p in obj.split('/'))
          and '\\' not in obj and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]', obj)
          and len(obj.encode('utf-8')) <= 1024
          and re.fullmatch('ASIA[A-Z0-9]{16}', attrs['awsAccessKeyId'])
          and re.fullmatch('[!-~]{40}', attrs['awsSecretAccessKey'])
          and re.fullmatch('[!-~]{1,16384}', attrs['awsSessionToken']))
    return dict(id=_uuid(data.get('id')), **{k:attrs[k] for k in _FIELDS})


def create(name, sha256):
    """Start a single exact submission. Never retry even after an uncertain result."""
    _need(isinstance(sha256, str) and re.fullmatch('[a-f0-9]{64}', sha256)
          and isinstance(name, str) and any(
              name == sha256[:24]+'-LIBERTY-'+p+'-ALL-ACCESS-Mac-ARM64.pkg' for p in PRODUCTS),
          'E_PACKAGE')
    with _LOCK:
        _need(name not in _attempted and sha256 not in _attempted, 'E_DUPLICATE')
        token = _token()
        prior = history()
        _need(all(entry['name'] != name for entry in prior), 'E_DUPLICATE')
        _attempted.update((name, sha256))
        try:
            result = _upload(_request(token, payload=dict(submissionName=name, sha256=sha256)))
            _need(all(row['id'] != result['id'] for row in prior))
            return result
        except Exception:
            # Even a timeout or unreadable success response may have created
            # a submission. Reconcile using history only, never POST again.
            raise Stop('E_CREATE_UNCERTAIN') from None
