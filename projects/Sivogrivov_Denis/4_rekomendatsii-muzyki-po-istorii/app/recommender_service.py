import json, logging, threading, uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Query, HTTPException
from app.config import MODEL_BACKEND,FEATURES,REDIS_URL
from app.model import Recommender
from app.schemas import RecommendationResponse
from app.repository import Repository
from app.stream import consume

class ModelService:
    def __init__(self,repo,cache=None,backend=MODEL_BACKEND):
        self.repo=repo; self.cache=cache; self.backend=backend
        self.active=None; self.lock=threading.Lock()
    def refresh(self,payload=None):
        tracks,events=self.repo.snapshot()
        model=Recommender(tracks,events,self.backend)
        with self.lock: self.active=(model,uuid.uuid4().hex)
    def recommend(self,user_id,k,algorithm):
        with self.lock: active=self.active
        if not active: raise RuntimeError('Model not ready')
        model,version=active
        key=f'music:rec:{version}:{user_id}:{k}:{algorithm}'
        try:
            hit=self.cache.get(key) if self.cache is not None else None
            if hit: return dict(json.loads(hit),cached=True)
        except Exception: logging.warning('Redis read unavailable')
        result={'user_id':user_id,'algorithm':('popularity' if user_id not in model.users or not model.matrix[model.users[user_id]].any() else algorithm),'model_version':version,'cached':False,'items':model.recommend(user_id,k,algorithm)}
        try:
            if self.cache is not None: self.cache.setex(key,300,json.dumps(result,ensure_ascii=False))
        except Exception: logging.warning('Redis write unavailable')
        return result

def make_app(service,stream=False):
    @asynccontextmanager
    async def life(app):
        service.refresh()
        if stream:
            def worker():
                import time
                while True:
                    try: consume(FEATURES,'music-recommender-v1',service.refresh)
                    except Exception: logging.exception('Refresh consumer failed'); time.sleep(3)
            threading.Thread(target=worker,daemon=True).start()
        yield
    app=FastAPI(title='Music recommender',lifespan=life)
    @app.get('/health')
    def health():
        if not service.active: raise HTTPException(503,'Model not ready')
        return {'status':'ok','backend':service.backend}
    @app.get('/recommendations/{user_id}',response_model=RecommendationResponse)
    def recommend(user_id:int,k:int=Query(10,ge=1,le=50),algorithm:str=Query('als',pattern='^(als|popularity)$')):
        if user_id<1: raise HTTPException(422,'Positive user_id required')
        try: return service.recommend(user_id,k,algorithm)
        except RuntimeError as e: raise HTTPException(503,str(e))
    return app

def create_app():
    import redis
    return make_app(ModelService(Repository(),redis.Redis.from_url(REDIS_URL,socket_connect_timeout=1,socket_timeout=1)),True)
