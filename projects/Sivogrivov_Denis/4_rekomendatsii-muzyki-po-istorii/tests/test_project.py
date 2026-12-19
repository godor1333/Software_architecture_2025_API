import json,unittest
from datetime import datetime,timezone
from uuid import uuid4
from fastapi.testclient import TestClient
from app.api import make_app
from app.recommender_service import ModelService,make_app as rec_app
from app.data import make_data
from app.model import Recommender,StrategyFactory
from app.evaluate import evaluate
from app.schemas import ListeningEvent
from app.stream import FeatureHandler,process_message
from app.config import EVENTS,FEATURES,DLQ
from app.resilience import CircuitBreaker

class MemoryRepository:
    def __init__(self):
        self.tracks,self.events=make_data()
        self.by_id={e['event_id']:e for e in self.events}
    def track(self,tid): return next((t for t in self.tracks if t['track_id']==tid),None)
    def catalog(self): return self.tracks
    def snapshot(self):
        return self.tracks,[dict(e,duration_sec=self.track(e['track_id'])['duration_sec']) for e in self.events]
    def record(self,event):
        e=event.model_dump(mode='json'); prior=self.by_id.get(e['event_id'])
        if prior: return False
        self.by_id[e['event_id']]=e; self.events.append(e); return True
    def history(self,u): return [dict(e,title=self.track(e['track_id'])['title'],genre=self.track(e['track_id'])['genre']) for e in self.events if e['user_id']==u][-50:]
    def stats(self): return {'events':len(self.events),'users':120,'tracks':180,'heard_tracks':180,'genres':[]}

class Bus:
    def __init__(self): self.messages=[]
    def publish(self,topic,key,payload): self.messages.append((topic,key,payload))
class Cache:
    def __init__(self): self.data={}
    def get(self,k): return self.data.get(k)
    def setex(self,k,ttl,v): self.data[k]=v
class BrokenCache:
    def get(self,k): raise OSError()
    def setex(self,k,t,v): raise OSError()

class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=MemoryRepository(); cls.model=Recommender(*cls.repo.snapshot())
    def test_dataset_reproducible(self): self.assertEqual(make_data(),make_data())
    def test_data_sizes(self): self.assertEqual((len(self.repo.tracks),len(self.repo.events)),(180,3000))
    def test_seen_excluded(self):
        seen={x['track_id'] for x in self.repo.history(1)}
        self.assertFalse(seen.intersection(x['track_id'] for x in self.model.recommend(1)))
    def test_unique_and_ranked(self):
        items=self.model.recommend(2,20)
        self.assertEqual(len(set(x['track_id'] for x in items)),20)
        self.assertEqual([x['score'] for x in items],sorted([x['score'] for x in items],reverse=True))
    def test_cold_start(self): self.assertEqual(self.model.recommend(999),self.model.recommend(999,algorithm='popularity'))
    def test_personalized(self): self.assertNotEqual(self.model.recommend(1),self.model.recommend(2))
    def test_loss(self): self.assertLess(self.model.model.losses[-1],self.model.model.losses[0])
    def test_baseline(self):
        m=evaluate()['metrics']; self.assertGreater(m['als']['recall_at_10'],m['popularity']['recall_at_10'])
    def test_factory_validation(self):
        with self.assertRaises(ValueError): StrategyFactory.create('bad')
    def test_schema(self):
        with self.assertRaises(ValueError): ListeningEvent(user_id=0,track_id=1,listened_sec=40)
        with self.assertRaises(ValueError): ListeningEvent(user_id=1,track_id=1,listened_sec=40,event_time=datetime(2026,1,1))
    def test_cache(self):
        s=ModelService(self.repo,Cache()); s.refresh()
        self.assertFalse(s.recommend(1,10,'als')['cached']); self.assertTrue(s.recommend(1,10,'als')['cached'])
        s.refresh(); self.assertFalse(s.recommend(1,10,'als')['cached'])
    def test_cache_failure(self):
        s=ModelService(self.repo,BrokenCache()); s.refresh(); self.assertEqual(len(s.recommend(1,10,'als')['items']),10)
    def test_circuit(self):
        now=[0.0]; b=CircuitBreaker(2,10,lambda:now[0])
        def bad(): raise OSError()
        for _ in range(2):
            with self.assertRaises(OSError): b.call(bad)
        with self.assertRaises(RuntimeError): b.call(lambda:1)
        now[0]=11; self.assertEqual(b.call(lambda:1),1)
    def test_dlq(self):
        b=Bus(); process_message(b'{invalid',lambda _:None,b,EVENTS,'1'); self.assertEqual(b.messages[0][0],DLQ)
    def test_retry_success(self):
        b=Bus(); tries=[]
        def handler(p):
            tries.append(p)
            if len(tries)<3: raise OSError()
        process_message(b'{}',handler,b,EVENTS,'1',lambda _:None)
        self.assertEqual(len(tries),3); self.assertFalse(b.messages)
    def test_retry_exhausted(self):
        b=Bus()
        def bad(p): raise OSError('down')
        process_message(b'{}',bad,b,EVENTS,'1',lambda _:None); self.assertEqual(b.messages[0][0],DLQ)
    def test_validation_dlq(self):
        b=Bus(); process_message(b'{}',FeatureHandler(self.repo,b),b,EVENTS,'1'); self.assertEqual(b.messages[0][0],DLQ)

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.repo=MemoryRepository(); self.bus=Bus(); self.service=ModelService(self.repo,Cache())
        self.service.refresh()
        self.client=TestClient(make_app(self.repo,self.bus,self.service.recommend))
    def test_pipeline_and_replay(self):
        target=self.client.get('/recommendations/1?k=1').json()['items'][0]['track_id']
        eid=str(uuid4()); payload=dict(event_id=eid,user_id=1,track_id=target,listened_sec=100,event_time=datetime.now(timezone.utc).isoformat())
        for _ in range(2):
            self.assertEqual(self.client.post('/events',json=payload).status_code,202)
            topic,key,data=self.bus.messages[-1]; self.assertEqual(topic,EVENTS)
            process_message(json.dumps(data),FeatureHandler(self.repo,self.bus),self.bus,topic,key)
            self.assertEqual(self.bus.messages[-1][0],FEATURES)
            self.service.refresh(self.bus.messages[-1][2])
        self.assertEqual(self.client.get('/analytics').json()['events'],3001)
        self.assertNotIn(target,[x['track_id'] for x in self.client.get('/recommendations/1').json()['items']])
    def test_api_contracts(self):
        for path in ['/health','/catalog','/history/1','/analytics','/evaluation','/','/docs']:
            self.assertEqual(self.client.get(path).status_code,200,path)
        self.assertIn('RecommendationResponse',self.client.get('/openapi.json').json()['components']['schemas'])
        self.assertEqual(self.client.get('/recommendations/1?k=0').status_code,422)
        self.assertEqual(self.client.get('/recommendations/1?algorithm=bad').status_code,422)
    def test_errors(self):
        self.assertEqual(self.client.post('/events',json={'user_id':1,'track_id':999,'listened_sec':1}).status_code,404)
        self.assertEqual(self.client.post('/events',json={'user_id':1,'track_id':1,'listened_sec':999}).status_code,422)
    def test_recommender_http(self):
        with TestClient(rec_app(self.service)) as c:
            self.assertEqual(c.get('/health').status_code,200)
            result=c.get('/recommendations/999?k=5').json()
            self.assertEqual(result['algorithm'],'popularity')
            self.assertEqual(len(result['items']),5)

if __name__=='__main__': unittest.main()
