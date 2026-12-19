import pytest
from uuid import uuid4
from app.core import Application, Engine, Processor, MemoryRepository, Conflict, CircuitBreaker, CircuitOpen, FeatureService
from fastapi.testclient import TestClient
from app.api import create_app

def sample(**kwargs):
    return Application(**(dict(application_id=uuid4(),applications_24h=1,device_accounts_24h=1,phone_accounts_24h=1,identity_mismatch=False,contact_changed=False,account_age_days=400)|kwargs))
class Fake:
    def score(self,f): return .001
class Broken:
    def score(self,f): raise RuntimeError()

def test_normal(): assert Engine(Fake()).evaluate(sample()).status=='NO_FLAG'
def test_rules():
    d=Engine(Fake()).evaluate(sample(identity_mismatch=True,applications_24h=7,device_accounts_24h=5,phone_accounts_24h=4))
    assert d.status=='REVIEW' and len(d.reasons)==3

def test_fail_closed_to_review(): assert 'model_unavailable' in Engine(Broken()).evaluate(sample()).reasons

def test_duplicate_conflict():
    p=Processor(MemoryRepository(),Engine(Fake())); a=sample(); assert p.process(a)==p.process(a)
    with pytest.raises(Conflict): p.process(a.model_copy(update={'applications_24h':9}))

def test_breaker():
    now=[0]; b=CircuitBreaker(limit=2,cooldown=10,clock=lambda:now[0])
    def fail(): raise OSError()
    for _ in range(2):
        with pytest.raises(OSError): b.call(fail)
    with pytest.raises(CircuitOpen): b.call(lambda:1)
    now[0]=11; assert b.call(lambda:1)==1 and b.failures==0

def test_cache_failure():
    class Cache:
        def put(self,*args): raise OSError()
    a=sample(); assert FeatureService(Cache()).get(a)==a.features()

def test_api_pipeline():
    c=TestClient(create_app()); a=sample(identity_mismatch=True); h={'X-API-Key':'demo-key'}; payload=a.model_dump(mode='json')
    assert c.post('/applications',json=payload).status_code==401
    assert c.post('/applications',headers=h,json=payload|{'applications_24h':-1}).status_code==422
    r=c.post('/applications',headers=h,json=payload); assert r.status_code==200 and r.json()['status']=='REVIEW'
    assert c.get('/decisions/'+str(a.application_id),headers=h).json()==r.json()
    assert c.post('/applications',headers=h,json=payload).json()==r.json()
    assert c.post('/applications',headers=h,json=payload|{'applications_24h':9}).status_code==409
    assert c.get('/analytics',headers=h).json()=={'REVIEW':1}
    assert c.get('/dashboard').status_code==200
    assert c.get('/decisions/'+str(uuid4()),headers=h).status_code==404
