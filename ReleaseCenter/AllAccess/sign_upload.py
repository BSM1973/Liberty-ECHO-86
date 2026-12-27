"""One Apple Notary S3 PutObject request, signed entirely in memory.

Use only the per-submission attributes returned by Apple's Notary API on the
runner. Never log the result. It contains a short-lived session token and a
signature bound to the exact object path, method and SHA-256 payload digest.
"""
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import re
from urllib.parse import quote

_BUCKET = 'notary-submissions-prod'
_REGION = 'us-west-2'
_HOST = _BUCKET + '.s3.' + _REGION + '.amazonaws.com'


def _utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _put_authorization(uri, headers, access, secret, region):
    # AWS Signature Version 4, Authorization header, signed single-chunk
    # payload. The empty line after the URI is the empty query string.
    order = sorted(headers)
    signed_headers = ';'.join(order)
    canonical_headers = ''.join(k + ':' + headers[k] + '\n' for k in order)
    canonical = '\n'.join(('PUT', uri, '', canonical_headers, signed_headers,
                           headers['x-amz-content-sha256']))
    stamp = headers['x-amz-date']
    scope = (stamp[:8], region, 's3', 'aws4_request')
    credential_scope = '/'.join(scope)
    to_sign = '\n'.join(('AWS4-HMAC-SHA256', stamp, credential_scope,
                         sha256(canonical.encode('ascii')).hexdigest()))
    key = ('AWS4' + secret).encode('ascii')
    for part in scope:
        key = hmac.digest(key, part.encode('ascii'), 'sha256')
    signature = hmac.digest(key, to_sign.encode('ascii'), 'sha256').hex()
    return ('AWS4-HMAC-SHA256 Credential=' + access + '/' + credential_scope +
            ', SignedHeaders=' + signed_headers + ', Signature=' + signature)


def _require(ok):
    if not ok:
        raise ValueError('E_APPLE_UPLOAD_ATTRIBUTES')


def sign(row, aws):
    """Return {url, headers} for one previously validated ALL ACCESS package."""
    _require(type(row) is dict and type(aws) is dict and aws.get('bucket') == _BUCKET)
    digest, size = row.get('sha256'), row.get('bytes')
    _require(type(digest) is str and re.fullmatch('[a-f0-9]{64}', digest)
             and type(size) is int and 0 < size <= 5 * 1024**3)
    access, secret, token, obj = (aws.get(k) for k in
        ('awsAccessKeyId', 'awsSecretAccessKey', 'awsSessionToken', 'object'))
    _require(type(access) is str and re.fullmatch('ASIA[A-Z0-9]{16}', access))
    _require(type(secret) is str and re.fullmatch('[!-~]{40}', secret))
    _require(type(token) is str and re.fullmatch('[!-~]{1,16384}', token))
    _require(type(obj) is str and 0 < len(obj) <= 1024 and '\\' not in obj
             and all(part not in ('', '.', '..') for part in obj.split('/'))
             and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]', obj)
             and len(obj.encode('utf-8')) <= 1024)
    # The Notary API supplies a raw object key. Preserve its slash boundaries,
    # UTF-8 encode once and keep the identical URI on the wire and in SigV4.
    uri = '/' + quote(obj, safe='/-._~', encoding='utf-8', errors='strict')
    headers = {'host': _HOST, 'x-amz-content-sha256': digest,
               'x-amz-date': _utc(), 'x-amz-security-token': token}
    headers['authorization'] = _put_authorization(uri, headers, access, secret, _REGION)
    del headers['host']  # The HTTPS client must derive Host from the fixed URL.
    return {'url': 'https://' + _HOST + uri, 'headers': headers}
