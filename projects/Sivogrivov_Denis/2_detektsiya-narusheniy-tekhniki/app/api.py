import os,re,uuid
from fastapi import FastAPI,HTTPException,Request,Query
from fastapi.responses import HTMLResponse,Response
from .infra import PgRepository,MemoryRepository,EvidenceStore,producer,publish
from .core import Pipeline,frame_event,decode_frame
from .vision import detector

def create_app(local=False):
    app=FastAPI(title='Детекция нарушений техники безопасности',version='1.0'); repo=MemoryRepository() if local else PgRepository(); pipeline=Pipeline(detector(),[repo.save]) if local else None; state={}
    @app.get('/health')
    def health(): return {'status':'alive','mode':'local' if local else 'stream'}
    @app.post('/frames',status_code=202,openapi_extra={'requestBody':{'required':True,'content':{'image/jpeg':{'schema':{'type':'string','format':'binary'}}}}})
    async def frames(request:Request,camera:str=Query('demo',pattern='^[A-Za-z0-9_-]{1,40}$'),frame_id:uuid.UUID|None=None):
        raw=bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw)>600000: raise HTTPException(413,'Maximum 600 KB')
        e=frame_event(bytes(raw),camera,str(frame_id) if frame_id else None)
        try: decode_frame(e)
        except Exception: raise HTTPException(422,'Invalid image')
        try:
            if local: pipeline.process(e)
            else:
                if 'producer' not in state: state['producer']=producer()
                publish(state['producer'],'safety.frames',e)
        except Exception: raise HTTPException(503,'Pipeline unavailable')
        return {'frame_id':e['frame_id'],'status':'ACCEPTED'}
    @app.get('/incidents')
    def incidents(limit:int=Query(100,ge=1,le=500)):
        try: return repo.list(limit)
        except Exception: raise HTTPException(503,'Storage unavailable')
    @app.get('/analytics')
    def analytics():
        try: return repo.stats()
        except Exception: raise HTTPException(503,'Storage unavailable')
    @app.get('/evidence/{frame_id}')
    def evidence(frame_id:uuid.UUID):
        try: return Response((repo if local else EvidenceStore()).evidence(str(frame_id)),media_type='image/jpeg')
        except KeyError: raise HTTPException(404,'Frame not found')
        except Exception as e:
            if getattr(e,'code',None) in ('NoSuchKey','NoSuchBucket'): raise HTTPException(404,'Frame not found')
            raise HTTPException(503,'Evidence unavailable')
    @app.get('/dashboard',response_class=HTMLResponse)
    def dashboard(): return open('app/dashboard.html',encoding='utf8').read()
    return app
app=create_app(os.getenv('MODE')=='local')
