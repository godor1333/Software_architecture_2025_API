import os,time,json,urllib.request,urllib.error
from uuid import uuid4
base=os.getenv('BASE_URL','http://127.0.0.1:8000'); headers={'X-API-Key':os.getenv('API_KEY','demo-key'),'Content-Type':'application/json'}
def request(path, data=None):
    with urllib.request.urlopen(urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers),timeout=10) as r: return json.load(r)
for risky in (False,True):
    a=dict(application_id=str(uuid4()),applications_24h=8 if risky else 1,device_accounts_24h=5 if risky else 1,phone_accounts_24h=4 if risky else 1,identity_mismatch=risky,contact_changed=risky,account_age_days=5 if risky else 500)
    print('SUBMIT',request('/applications',a))
    for i in range(30):
        try: d=request('/decisions/'+a['application_id']); print('DECISION',d); break
        except urllib.error.HTTPError as e:
            if e.code!=404: raise
            time.sleep(1)
    else: raise RuntimeError('Decision timeout')
    if risky: assert d['status']=='REVIEW'
    assert request('/applications',a)==d
for i in range(20):
    counts=request('/analytics')
    if counts.get('REVIEW',0)>=1: break
    time.sleep(1)
else: raise RuntimeError('Analytics timeout')
print('ANALYTICS',counts)
