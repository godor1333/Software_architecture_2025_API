import os
from threading import Lock
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.responses import HTMLResponse, JSONResponse
from app.core import Application, Decision, Engine, Processor, MemoryRepository, Conflict
from app.infra import PostgresRepository, KafkaAdapter, ClickHouseAdapter

def create_app(stream=False):
    app=FastAPI(title='Antifraud microloans',version='1.0')
    repo=PostgresRepository() if stream else MemoryRepository()
    processor=None if stream else Processor(repo,Engine())
    kafka=KafkaAdapter() if stream else None
    lock=Lock()
    def auth(x_api_key:str=Header(default='')):
        import hmac
        if not hmac.compare_digest(x_api_key,os.getenv('API_KEY','demo-key')): raise HTTPException(401,'Invalid API key')
    @app.get('/health')
    def health(): return {'status':'alive','mode':'stream' if stream else 'local'}
    @app.post('/applications',dependencies=[Depends(auth)],responses={202:{'description':'Accepted'},409:{'description':'ID conflict'}})
    def submit(a:Application):
        try:
            old=repo.get(a.application_id)
            if old:
                if old[0]!=a: raise Conflict()
                return old[1]
            if stream:
                with lock: kafka.send('loan.applications.v1',a.application_id,a.model_dump(mode='json'))
                return JSONResponse(status_code=202,content={'application_id':str(a.application_id),'status':'PENDING'})
            return processor.process(a)
        except Conflict: raise HTTPException(409,'Application ID conflict')
        except Exception: raise HTTPException(503,'Service unavailable; retry with same ID')
    @app.get('/decisions/{application_id}',response_model=Decision,dependencies=[Depends(auth)])
    def decision(application_id: __import__('uuid').UUID):
        try: old=repo.get(application_id)
        except Exception: raise HTTPException(503,'Repository unavailable')
        if not old: raise HTTPException(404,'Decision not available')
        return old[1]
    @app.get('/analytics',dependencies=[Depends(auth)])
    def analytics():
        try:
            if stream: return ClickHouseAdapter().summary()
            from collections import Counter
            return dict(Counter(d.status for d in repo.recent()))
        except Exception: raise HTTPException(503,'Analytics unavailable')
    @app.get('/dashboard',response_class=HTMLResponse)
    def dashboard():
        return '''<!doctype html><html lang="ru"><meta charset="utf-8"><title>Антифрод</title><style>body{font:18px system-ui;max-width:760px;margin:50px auto;background:#f4f6fa}section{background:white;padding:25px;border-radius:12px}button,input{font:inherit;padding:8px}pre{white-space:pre-wrap}</style><h1>Антифрод микрозаймов</h1><section><label>API key <input id="key" type="password" value="demo-key"></label> <button onclick="load()">Обновить</button><h2>Результаты проверок</h2><pre id="out">Нажмите «Обновить»</pre></section><script>async function load(){try{let r=await fetch('/analytics',{headers:{'X-API-Key':document.getElementById('key').value}});let j=await r.json();document.getElementById('out').textContent=r.ok?'Без флага: '+(j.NO_FLAG||0)+'\\nНа ручную проверку: '+(j.REVIEW||0):JSON.stringify(j)}catch(e){document.getElementById('out').textContent=String(e)}}</script></html>'''
    return app
app=create_app(os.getenv('MODE','local')=='stream')
