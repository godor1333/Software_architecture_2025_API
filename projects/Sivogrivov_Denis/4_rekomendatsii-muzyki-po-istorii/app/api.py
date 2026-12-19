from pathlib import Path
import httpx
from fastapi import FastAPI,HTTPException,Query
from fastapi.responses import HTMLResponse
from app.schemas import (ListeningEvent,HealthResponse,EventAccepted,Track,HistoryItem,
                         AnalyticsResponse,EvaluationResponse,RecommendationResponse,ErrorResponse)
from app.config import EVENTS,RECOMMENDER_URL
from app.resilience import CircuitBreaker

def make_app(repo,publisher,remote):
    app=FastAPI(title='Рекомендации музыки',version='1.0',responses={503:{'model':ErrorResponse,'description':'Service unavailable'}})
    breaker=CircuitBreaker()
    @app.get('/health',response_model=HealthResponse)
    def health():
        try: repo.stats()
        except Exception: raise HTTPException(503,'PostgreSQL unavailable')
        return {'status':'ok','database':'ok'}
    @app.post('/events',status_code=202,response_model=EventAccepted,responses={404:{'model':ErrorResponse,'description':'Track not found'}})
    def event(event:ListeningEvent):
        try: track=repo.track(event.track_id)
        except Exception: raise HTTPException(503,'Database unavailable')
        if not track: raise HTTPException(404,'Track not found')
        if event.listened_sec>track['duration_sec']: raise HTTPException(422,'Listened duration exceeds track duration')
        try: publisher.publish(EVENTS,event.user_id,event.model_dump(mode='json'))
        except Exception: raise HTTPException(503,'Kafka unavailable; retry with same event_id')
        return {'status':'accepted','event_id':str(event.event_id)}
    @app.get('/catalog',response_model=list[Track])
    def catalog():
        try: return repo.catalog()
        except Exception: raise HTTPException(503,'Database unavailable')
    @app.get('/history/{user_id}',response_model=list[HistoryItem])
    def history(user_id:int):
        if user_id<1: raise HTTPException(422,'Positive user_id required')
        try: return repo.history(user_id)
        except Exception: raise HTTPException(503,'Database unavailable')
    @app.get('/analytics',response_model=AnalyticsResponse)
    def analytics():
        try: return repo.stats()
        except Exception: raise HTTPException(503,'Database unavailable')
    @app.get('/evaluation',response_model=EvaluationResponse)
    def evaluation():
        import json
        return json.loads((Path(__file__).parent.parent/'artifacts/evaluation.json').read_text(encoding='utf-8'))
    @app.get('/recommendations/{user_id}',response_model=RecommendationResponse)
    def recommendations(user_id:int,k:int=Query(10,ge=1,le=50),algorithm:str=Query('als',pattern='^(als|popularity)$')):
        if user_id<1: raise HTTPException(422,'Positive user_id required')
        try: return breaker.call(lambda:remote(user_id,k,algorithm))
        except Exception: raise HTTPException(503,'Recommender temporarily unavailable')
    @app.get('/',response_class=HTMLResponse)
    def dashboard():
        return (Path(__file__).parent/'dashboard.html').read_text(encoding='utf-8')
    return app

def create_app():
    from app.repository import Repository
    from app.stream import KafkaPublisher
    def remote(u,k,a):
        with httpx.Client(timeout=4) as client:
            response=client.get(f'{RECOMMENDER_URL}/recommendations/{u}',params={'k':k,'algorithm':a})
            response.raise_for_status()
            return response.json()
    return make_app(Repository(),KafkaPublisher(),remote)
