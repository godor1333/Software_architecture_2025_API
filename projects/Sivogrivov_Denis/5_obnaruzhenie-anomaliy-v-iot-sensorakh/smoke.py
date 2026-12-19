import json,uuid,time,os,urllib.request
from datetime import datetime,timezone
base=os.getenv('API_URL','http://127.0.0.1:8050')
def call(path,body=None):
    req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body else None,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=15) as response:
        return json.load(response)
if __name__=='__main__':
    mode=call('/health')['mode']
    e=dict(event_id=str(uuid.uuid4()),ts=datetime.now(timezone.utc).isoformat(),
           sensor='S01',temperature=81,noise=58,pm25=22,humidity=55)
    for _ in range(2):
        print(call('/readings',e))
    for _ in range(45):
        rows=call('/readings?event_id='+e['event_id'])
        if rows:
            assert len(rows)==1 and rows[0]['anomaly']
            assert any(r['event_id']==e['event_id'] for r in call('/alerts?limit=500'))
            print('PASS',mode,rows[0])
            break
        time.sleep(1)
    else: raise SystemExit('Timeout')
