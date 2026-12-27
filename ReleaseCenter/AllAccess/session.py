"""ECHO 86 Release Center. Only Apple receives the signed PKGs, directly from the Mac."""
import json, os, re, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import notary_api as api, sign_upload

def need(ok,code='E_INVENTORY'):
    if not ok:
        raise api.Stop(code)

def validate(rows):
    need(type(rows) is list and len(rows)==15)
    for r in rows:
        need(type(r) is dict and set(r)=={'product','filename','bytes','sha256'}
             and r['product'] in api.PRODUCTS
             and r['filename']=='LIBERTY-'+r['product']+'-ALL-ACCESS-Mac-ARM64.pkg'
             and type(r['bytes']) is int and 28<=r['bytes']<=1024**3
             and re.fullmatch('[a-f0-9]{64}',r['sha256']))
    need(len({r['sha256'] for r in rows})==len({r['product'] for r in rows})==15)
    return [r['sha256'][:24]+'-'+r['filename'] for r in rows]

def put(b,name,obj):
    with (b/name).open('x') as out:
        json.dump(obj,out,separators=(',',':'))
        out.flush()
        os.fsync(out.fileno())

def grant(b):
    rows=json.loads((b/'rows').read_bytes())
    names=validate(rows)
    earlier=api.history()
    need(not any(x['name'] in names or x['name'] in {r['filename'] for r in rows} for x in earlier),'E_ALREADY')
    jobs=[]
    attrs=[]
    for i,(r,name) in enumerate(zip(rows,names),1):
        a=api.create(name,r['sha256'])
        need(a['id'] not in {j[1] for j in jobs},'E_DUPLICATE')
        jobs.append([name,a['id']])
        put(b,'receipt-'+str(i),jobs[-1])
        sign_upload.sign(r,a)
        attrs.append(a)
        print(f'{i}/15 Apple upload slots prepared.',flush=True)
    put(b,'jobs',jobs)
    put(b,'grants',[sign_upload.sign(r,a) for r,a in zip(rows,attrs)])

def wait(b):
    jobs=json.loads((b/'jobs').read_bytes())
    need(len(jobs)==len({x[1] for x in jobs})==len({x[0] for x in jobs})==15)
    pending=dict(jobs)
    deadline=time.monotonic()+2100
    while pending and time.monotonic()<deadline:
        time.sleep(18)
        try:
            states={r['id']:r for r in api.history()}
            for name,uid in list(pending.items()):
                if uid in states:
                    need(states[uid]['name']==name,'E_NAME')
                    state=states[uid]['status']
                    need(state not in ('Invalid','Rejected'),'E_REJECTED')
                    if state!='Accepted':
                        continue
                status=api.status(uid,name)
                need(status not in ('Invalid','Rejected'),'E_REJECTED')
                if status=='Accepted':
                    pending.pop(name)
                    print(f'{15-len(pending)}/15 Apple Accepted.',flush=True)
        except api.Stop as e:
            if str(e)!='E_HTTP':
                raise
    need(not pending,'E_PENDING')

def main(mode):
    os.umask(0o077)
    run=os.environ['GITHUB_RUN_ID']
    need(re.fullmatch('[1-9][0-9]{4,18}',run) and os.environ.get('GITHUB_REPOSITORY_ID')=='1456985229'
         and os.environ.get('GITHUB_REPOSITORY')=='BSM1973/Liberty-ECHO-86'
         and os.environ.get('GITHUB_REF')=='refs/heads/release-center/all-access-apple-15'
         and os.environ.get('GITHUB_EVENT_NAME')=='push' and os.environ.get('GITHUB_RUN_ATTEMPT')=='1'
         and os.environ.get('LIBERTY_RUNNER_ENVIRONMENT')=='github-hosted' and sys.platform=='darwin','E_CONTEXT')
    b=Path(os.environ['RUNNER_TEMP'])/('liberty-rc-'+run)
    if mode=='check':
        api.history()
        print('Apple team and Release Center history confirmed. No new submission.')
    elif mode=='grant':
        grant(b)
    elif mode=='wait':
        wait(b)
    else:
        raise api.Stop('E_MODE')

if __name__=='__main__':
    try: main(sys.argv[1])
    except (api.Stop,ValueError) as e:
        sys.exit(str(e) if re.fullmatch('E_[A-Z_]{1,40}',str(e)) else 'E_CHECK')
    except Exception: sys.exit('E_LOCAL')
