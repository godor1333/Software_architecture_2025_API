import unittest,tempfile,json
from fastapi.testclient import TestClient
from app.api import build
from app.core import *
from app.model import *
from app.evaluate import evaluate

class Fake:
    def __init__(self): self.sent=[]
    def send(self,*msg): self.sent.append(msg)

def sample(**changes):
    return dict(dict(ts='2026-12-17T14:00:00Z',sensor='S01',temperature=81,
        noise=58,pm25=25,humidity=52),**changes)

class Unit(unittest.TestCase):
    def test_split(self):
        v,p,k=dataset()
        self.assertEqual(v.shape,(2880,4))
        self.assertEqual(sum(k[:2016]!='normal'),0)
        self.assertEqual(sum(k[2016:]!='normal'),90)
    def test_repeat(self): np.testing.assert_array_equal(dataset()[0],dataset()[0])
    def test_profile(self): np.testing.assert_allclose(profile(1,2),profile(25,2))
    def test_invalid(self):
        for args in [dict(humidity=101),dict(sensor='S05'),dict(ts='2026-01-01T10:00:00'),dict(noise=float('nan'))]:
            with self.assertRaises(ValueError): Reading(**sample(**args))
    def test_forest(self):
        model=Forest()
        self.assertFalse(model.detect(np.zeros((1,4)))[1][0])
        self.assertTrue(model.detect(np.full((1,4),5.))[1][0])
    def test_threshold(self):
        self.assertEqual(Threshold().detect(np.array([[3.5]*4,[3.6]*4]))[1].tolist(),[False,True])
    def test_hybrid(self):
        results=evaluate()
        self.assertGreaterEqual(results['hybrid']['tp'],results['threshold']['tp'])
    def test_breaker(self):
        now=[0]
        b=Breaker(lambda:now[0])
        for _ in range(3):
            with self.assertRaises(ZeroDivisionError): b.call(lambda:1/0)
        with self.assertRaises(RuntimeError): b.call(lambda:1)
        now[0]=16
        self.assertEqual(b.call(lambda:1),1)
    def test_dlq(self):
        bus=Fake()
        handle(b'{',Pipeline(None,None,[]),bus)
        self.assertEqual(bus.sent[0][0],DLQ)
    def test_backoff(self):
        class Down:
            def run(self,p): raise OSError()
        waits=[]
        bus=Fake()
        handle(b'{}',Down(),bus,waits.append)
        self.assertEqual(waits,[1,2])
        self.assertEqual(bus.sent[0][0],DLQ)

class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.model=Hybrid()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo=Repository(tmp.name+'/city.sqlite')
        self.bus=Fake()
        self.logs=[]
        self.pipe=Pipeline(self.repo,self.model,[self.logs.append])
        self.client=TestClient(build(self.repo,self.pipe.run,'sqlite'))
    def test_replay(self):
        data=Reading(**sample()).model_dump(mode='json')
        for _ in range(2): handle(json.dumps(data),self.pipe,self.bus)
        self.assertEqual(self.repo.stats()['total'],1)
        self.assertEqual(len(self.logs),2)
        self.assertEqual(self.client.get('/alerts').json()[0]['factor'],'temperature')
    def test_normal(self):
        data=sample(**dict(zip(FIELDS,profile(14,0))))
        self.assertEqual(self.client.post('/readings',json=data).status_code,202)
        self.assertEqual(self.logs,[])
        self.assertEqual(self.client.get('/stats').json()['total'],1)
    def test_conflict(self):
        data=Reading(**sample()).model_dump(mode='json')
        self.pipe.run(data)
        self.assertEqual(self.client.post('/readings',json=dict(data,noise=71)).status_code,409)
    def test_http(self):
        for url in ['/','/docs','/health','/stats','/alerts','/readings','/metrics/offline','/openapi.json']:
            self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post('/readings',json=sample(sensor='x')).status_code,422)
        self.assertEqual(self.client.get('/alerts?limit=999').status_code,422)
    def test_filter(self):
        result=self.client.post('/readings',json=sample()).json()
        self.assertEqual(len(self.client.get('/readings?event_id='+result['event_id']).json()),1)
        self.assertEqual(self.client.get('/readings?sensor=S04').json(),[])
    def test_observer_retry(self):
        def notify(row):
            self.logs.append(row)
            if len(self.logs)==1: raise OSError()
        self.pipe.observers=[notify]
        data=Reading(**sample()).model_dump(mode='json')
        handle(json.dumps(data),self.pipe,self.bus,lambda delay:None)
        self.assertEqual(self.repo.stats()['alerts'],1)
        self.assertEqual(len(self.logs),2)
        self.assertFalse(self.bus.sent)
