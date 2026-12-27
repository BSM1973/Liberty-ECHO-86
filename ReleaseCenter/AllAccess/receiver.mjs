import {repo,branch,key,need,channel,digest,encode} from './box.mjs';
import {writeFileSync as write,readFileSync as read,mkdirSync,rmSync,appendFileSync,unlinkSync} from 'node:fs';
import {join} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
const env=process.env,run=env.GITHUB_RUN_ID,sha=env.GITHUB_SHA;
const b=join(env.RUNNER_TEMP,'liberty-rc-'+run);
const file=n=>join(b,n);
const put=(n,bytes)=>write(file(n),bytes,{flag:'wx',mode:0o600});
async function fetchBatch(){
  const path='ReleaseCenter/AllAccess/inbox/'+run+'.sealed';
  const base='https://api.github.com/repos/'+repo;
  const start=Date.now();
  let errors=0;
  while(Date.now()-start<2100000){
    let r;
    try{
      r=await fetch(base+'/contents/'+path+'?ref='+encodeURIComponent(branch),{
        redirect:'error',headers:{Authorization:'Bearer '+env.GH_TOKEN,Accept:'application/vnd.github+json','Cache-Control':'no-cache'},
        signal:AbortSignal.timeout(12000)});
    }catch{}
    if(r?.ok){
      const doc=await r.json();need(doc.path===path&&doc.type==='file'&&doc.encoding==='base64'&&doc.size>2000&&doc.size<9000);
      const d=Buffer.from(doc.content,'base64');
      need(d.length===doc.size);
      return d;
    }
    if(r?.status!==404&&++errors>=5)throw Error('E_REPO');
    await delay(12000);
  }
  throw Error('E_TIMEOUT');
}
async function main(mode){
  process.umask(0o077);
  need(env.GITHUB_REPOSITORY===repo && env.GITHUB_REPOSITORY_ID==='1456985229' &&
    env.GITHUB_REF==='refs/heads/'+branch && /^[0-9a-f]{40}$/.test(sha) &&
    env.GITHUB_EVENT_NAME==='push' && env.GITHUB_RUN_ATTEMPT==='1' && /^[1-9][0-9]{4,18}$/.test(run));
  if(mode==='clean')return rmSync(b,{recursive:true,force:true});
  if(mode==='open'){
    const {priv,pub}=key();
    mkdirSync(b,{mode:0o700});put('key',priv);priv.fill(0);put('public.txt',pub);
    appendFileSync(env.GITHUB_OUTPUT,'public='+pub+'\n');
    return;
  }
  if(mode==='receive'){
    const d=await fetchBatch(),peer=d.subarray(0,32).toString('hex');
    const ch=channel(read(file('key')),peer,sha,run);
    const plain=ch.read('selection',d.subarray(32));
    ch.erase();
    const sel=JSON.parse(plain);
    need(sel.run===run&&sel.sha===sha&&sel.kind==='ALL-ACCESS-15');
    put('peer',peer);put('digest',digest(d));put('rows',encode(sel.rows));
    return;
  }
  need(mode==='seal');
  const ch=channel(read(file('key')),read(file('peer'),'ascii'),sha,run);
  const a=JSON.parse(read(file('grants')));
  const payload=encode({sha,run,digest:read(file('digest'),'ascii'),tickets:a});
  need(a.length===15&&payload.length<360000);
  put('ECHO87-'+run+'.lbt',ch.seal('tickets',payload));
  ch.erase();
  for(const name of ['grants','key','rows','peer'])unlinkSync(file(name));
}
main(process.argv[2]).catch(e=>{console.error(/^E_(INPUT|REPO|TIMEOUT)$/.test(e.message)?e.message:'E_CHANNEL');process.exitCode=1});
