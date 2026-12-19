from fastapi import FastAPI,HTTPException,Query
from fastapi.responses import FileResponse
from uuid import UUID
from pathlib import Path
import json
from app.core import Repository,Publisher,Pipeline,RAW,Breaker
from app.model import Reading,Hybrid

class Result(Reading):
    anomaly:bool
    score:float
    factor:str
    deviation:float

def build(repo,send,mode):
    api=FastAPI(title='Городские датчики',version='1.0')
    breaker=Breaker()
    def guarded(fn):
        try: return fn()
        except ValueError: raise HTTPException(409,'Conflicting measurement')
        except Exception: raise HTTPException(503,'Service unavailable')
    @api.get('/')
    def dashboard():
        return FileResponse('app/index.html')
    @api.get('/health')
    def health():
        guarded(repo.stats)
        return dict(database='ok',mode=mode)
    @api.post('/readings',status_code=202)
    def submit(event:Reading):
        data=event.model_dump(mode='json')
        guarded(lambda:breaker.call(lambda:send(data)))
        return dict(status='accepted',event_id=event.event_id,ts=event.ts)
    @api.get('/readings',response_model=list[Result])
    def readings(limit:int=Query(50,ge=1,le=500),sensor:str|None=Query(None,pattern='^S0[1-4]$'),event_id:UUID|None=None):
        return guarded(lambda:repo.recent(limit,False,sensor,str(event_id) if event_id else None))
    @api.get('/alerts',response_model=list[Result])
    def alerts(limit:int=Query(50,ge=1,le=500)):
        return guarded(lambda:repo.recent(limit,True))
    @api.get('/stats')
    def stats(): return guarded(repo.stats)
    @api.get('/metrics/offline')
    def metrics(): return json.loads(Path('artifacts/metrics.json').read_text())
    return api

def create():
    pub=Publisher()
    return build(Repository(),lambda data:pub.send(RAW,data['sensor'],data),'kafka')

def local():
    repo=Repository('demo.sqlite')
    pipeline=Pipeline(repo,Hybrid(),[])
    return build(repo,pipeline.run,'sqlite')
