import {generateKeyPairSync,createPrivateKey,createPublicKey,diffieHellman,hkdfSync,randomBytes,createCipheriv,createDecipheriv,createHash} from 'node:crypto';
export function need(ok){if(!ok)throw Error('E_INPUT')}
export function digest(data){return createHash('sha256').update(data).digest('hex')}
export function encode(b){return Buffer.from(JSON.stringify(b))}
export const repo='BSM1973/Liberty-ECHO-86';
export const branch='release-center/all-access-apple-15';
export function key(){
  const k=generateKeyPairSync('x25519');
  return {pub:Buffer.from(k.publicKey.export({format:'jwk'}).x,'base64url').toString('hex'),
    priv:k.privateKey.export({format:'der',type:'pkcs8'})}
}
export function channel(priv,peer,sha,run){
  need(/^[a-f0-9]{64}$/.test(peer)&&/^[a-f0-9]{40}$/.test(sha)&&/^[1-9][0-9]{4,18}$/.test(run));
  const privateKey=createPrivateKey({key:priv,format:'der',type:'pkcs8'});
  const publicKey=createPublicKey({key:{kty:'OKP',crv:'X25519',x:Buffer.from(peer,'hex').toString('base64url')},format:'jwk'});
  const shared=diffieHellman({privateKey,publicKey});
  const context='liberty-direct-apple/v1/'+sha+'/'+run+'/';
  const secret=Buffer.from(hkdfSync('sha256',shared,Buffer.from(sha,'hex'),context,32));
  shared.fill(0);
  return {
    seal(label,data){
      const iv=randomBytes(12),c=createCipheriv('aes-256-gcm',secret,iv);
      c.setAAD(Buffer.from(context+label));
      return Buffer.concat([iv,c.update(data),c.final(),c.getAuthTag()]);
    },
    read(label,data){
      need(data.length>28);
      const d=createDecipheriv('aes-256-gcm',secret,data.subarray(0,12));
      d.setAAD(Buffer.from(context+label));d.setAuthTag(data.subarray(-16));
      return Buffer.concat([d.update(data.subarray(12,-16)),d.final()]);
    },
    erase(){secret.fill(0)}
  }
}
