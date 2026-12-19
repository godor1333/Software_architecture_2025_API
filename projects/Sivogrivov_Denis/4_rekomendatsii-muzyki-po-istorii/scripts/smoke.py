"""End-to-end check of the actual Compose stack; run after docker compose up."""
import json,time,uuid,urllib.request
from datetime import datetime,timezone
BASE='http://localhost:8000'
def request(path,data=None):
    req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=10) as r: return json.load(r)
if __name__=='__main__':
    print(request('/health'))
    u=1000000+uuid.uuid4().int%1000000000
    before=request(f'/recommendations/{u}?k=1')
    target=before['items'][0]['track_id']
    event={'event_id':str(uuid.uuid4()),'user_id':u,'track_id':target,'listened_sec':100,'event_time':datetime.now(timezone.utc).isoformat()}
    print('Accepted:',request('/events',event)); print('Replay:',request('/events',event))
    for _ in range(45):
        hist=request(f'/history/{u}')
        rec=request(f'/recommendations/{u}?k=10')
        if any(x['event_id']==event['event_id'] for x in hist) and rec['model_version']!=before['model_version'] and target not in [x['track_id'] for x in rec['items']]:
            assert sum(x['event_id']==event['event_id'] for x in hist)==1
            print('PASS: Kafka → PostgreSQL → refreshed ALS → API; event stored once')
            break
        time.sleep(2)
    else: raise SystemExit('FAIL: pipeline refresh timeout')
