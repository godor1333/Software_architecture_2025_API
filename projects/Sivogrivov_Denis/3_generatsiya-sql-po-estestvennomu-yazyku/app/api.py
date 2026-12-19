import os, uuid, hmac
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from .infra import make_services, KafkaBus
from .core import QueryFacade, Rejected, Unavailable
MODE=os.getenv('MODE','local'); store,cache=make_services(); facade=QueryFacade(store,cache); bus=None
app=FastAPI(title='Генерация SQL по естественному языку',version='1.0')
class Question(BaseModel):
    question:str=Field(min_length=3,max_length=500)
    engine:Literal['llm','baseline']='llm'
    request_id:uuid.UUID=Field(default_factory=uuid.uuid4)

def auth(x_api_key:str=Header(default='')):
    if not hmac.compare_digest(x_api_key,os.getenv('API_KEY','demo-key')): raise HTTPException(401,'Invalid API key')
@app.get('/health')
def health(): return {'status':'alive','mode':MODE}
@app.post('/queries',status_code=202,dependencies=[Depends(auth)])
def submit(q:Question):
    global bus
    id=str(q.request_id); question=q.question.strip(); record=store.submit(id,question,q.engine)
    if (record['question'],record['engine'])!=(question,q.engine): raise HTTPException(409,'request_id already used')
    if record['status']=='PENDING':
        if MODE=='stream':
            try:
                if bus is None: bus=KafkaBus()
                bus.send('sql.requests.v1',id,{'v':1,'id':id})
            except Exception: raise HTTPException(503,detail={'message':'Kafka unavailable; retry same request_id','request_id':id})
        else:
            try: store.finish(id,'DONE',facade.run(question,q.engine))
            except Rejected as e: store.finish(id,'REJECTED',error=str(e))
            except Unavailable as e: store.finish(id,'ERROR',error=str(e))
    return {'id':id,'status':store.get(id)['status']}
@app.get('/queries/{id}',dependencies=[Depends(auth)])
def result(id:uuid.UUID):
    r=store.get(str(id))
    if not r: raise HTTPException(404,'Unknown request')
    return r
@app.get('/history',dependencies=[Depends(auth)])
def history(): return store.recent()
@app.get('/dashboard',response_class=HTMLResponse)
def dashboard(): return (Path(__file__).with_name('dashboard.html')).read_text(encoding='utf8')
