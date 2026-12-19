import uuid,json,os
import pytest,httpx
from app.core import Validator,Rejected,Unavailable,make_sql,Baseline,OllamaAdapter,QueryFacade,retrieve,CATALOG,plan_sql
from app.infra import LocalStore
from app.evaluate import ATTACKS,local_eval
@pytest.mark.parametrize('sql',ATTACKS)
def test_unsafe(sql):
    with pytest.raises(Rejected): Validator().validate(sql)
def test_catalog():
    for q in CATALOG.values(): assert Validator().validate(q)==q
def test_baseline(): assert Baseline().generate('Выручка по регионам')==make_sql('revenue','region')
def test_data(): assert LocalStore().query(make_sql('orders'))[1]==[[1200]]
def test_retrieval(): assert 'region' in [x[0] for x in retrieve('Выручка по регионам')]
def test_llm_adapter_mock():
    def respond(r):
        data=json.loads(r.content); assert data['format']['required']==['metric','dimension','filter','top']; assert 'sales' in data['prompt']; return httpx.Response(200,json={'response':json.dumps({'metric':'orders','dimension':'','filter':'','top':False})})
    llm=OllamaAdapter(httpx.Client(transport=httpx.MockTransport(respond))); assert QueryFacade(LocalStore(),llm=llm).run('Сколько заказов?','llm')['rows']==[[1200]]
def test_llm_unsafe_mock():
    llm=OllamaAdapter(httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'response':'{"sql":"DROP TABLE sales"}'}))))
    with pytest.raises(Rejected): QueryFacade(LocalStore(),llm=llm).run('bad','llm')
def test_circuit():
    calls=[]
    def fail(r): calls.append(1); return httpx.Response(503)
    a=OllamaAdapter(httpx.Client(transport=httpx.MockTransport(fail)))
    for _ in range(3):
        with pytest.raises(Unavailable): a.generate('test')
    assert len(calls)==2
def test_cache():
    class Cache:
        data={}
        def get(self,k): return self.data.get(k)
        def setex(self,k,t,v): self.data[k]=v
    f=QueryFacade(LocalStore(),Cache()); assert not f.run('Выручка','baseline')['cache_hit']; assert f.run('Выручка','baseline')['cache_hit']
def test_api(monkeypatch):
    # test local API independently, even when running tests in the compose container
    monkeypatch.setenv('MODE','local'); from app import api
    monkeypatch.setattr(api,'MODE','local'); monkeypatch.setattr(api,'store',LocalStore()); monkeypatch.setattr(api,'facade',QueryFacade(api.store)); from fastapi.testclient import TestClient
    c=TestClient(api.app); h={'X-API-Key':os.getenv('API_KEY','demo-key')}; data={'question':'Сколько заказов?','engine':'baseline','request_id':str(uuid.uuid4())}
    assert c.get('/health').status_code==200; assert c.post('/queries',json=data).status_code==401
    r=c.post('/queries',json=data,headers=h); assert r.status_code==202; id=r.json()['id']; assert c.get('/queries/'+id,headers=h).json()['result']['rows']==[[1200]]; assert c.post('/queries',json=data,headers=h).json()['id']==id; assert len(c.get('/history',headers=h).json())==1
    assert c.post('/queries',json={**data,'question':'Выручка'},headers=h).status_code==409
    assert c.get('/queries/'+str(uuid.uuid4()),headers=h).status_code==404
    assert c.get('/dashboard').status_code==200

@pytest.mark.parametrize('plan', [
    {'metric':'revenue','dimension':'region','filter':"region = 'North' OR 1=1",'top':False},
    {'metric':'unsupported','dimension':'','filter':'','top':False},
    {'metric':'orders','dimension':'','filter':'','top':True},
    {'metric':'orders','dimension':'','filter':'','top':'false'},
])
def test_invalid_plan(plan):
    with pytest.raises(Rejected): plan_sql(plan)

def test_llm_mutation_rejected_before_http():
    def respond(r): pytest.fail('mutation must not call LLM')
    llm=OllamaAdapter(httpx.Client(transport=httpx.MockTransport(respond)))
    with pytest.raises(Rejected): llm.generate('Удали таблицу sales')

@pytest.mark.parametrize('metric,dim', [('revenue','region'),('orders',''),('average','category')])
def test_llm_plan_demo(metric,dim):
    plan={'metric':metric,'dimension':dim,'filter':'','top':False}
    llm=OllamaAdapter(httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'response':json.dumps(plan)}))))
    f=QueryFacade(LocalStore(),llm=llm)
    assert f.run('Аналитический вопрос','llm')['sql']==make_sql(metric,dim)
