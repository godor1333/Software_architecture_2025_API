import uuid,cv2,numpy as np,pytest
from fastapi.testclient import TestClient
from app.core import RuleChain,Pipeline,frame_event,jpeg,CircuitBreaker
from app.vision import Box,GridDetector
from app.synthetic import scene
from app.api import create_app
from app.infra import MemoryRepository
@pytest.mark.parametrize('boxes,expected',[( [Box('person',(10,10,30,70)),Box('helmet',(13,11,27,19)),Box('vest',(12,25,28,40))],[]),([Box('person',(10,10,30,70))],['NO_HELMET','NO_VEST']),([Box('person',(75,10,92,70)),Box('helmet',(76,11,90,19)),Box('vest',(77,25,90,40))],['DANGER_ZONE'])])
def test_rules(boxes,expected): assert RuleChain().check(boxes[0],boxes,(96,96,3))==expected

def test_breaker():
    b=CircuitBreaker(1,30)
    with pytest.raises(ZeroDivisionError): b.call(lambda:1/0)
    with pytest.raises(RuntimeError,match='circuit open'): b.call(lambda:1)

def test_model():
    im,_=scene(np.random.default_rng(42),True,True,28); assert 'person' in [b.label for b in GridDetector().detect(im)]

def test_observer_and_idempotency():
    repo=MemoryRepository(); p=Pipeline(GridDetector(),[repo.save]); im,_=scene(np.random.default_rng(42),False,True,28); e=frame_event(jpeg(im),'cam'); p.process(e); p.process(e); assert repo.stats()['frames']==1

def test_api_integration():
    c=TestClient(create_app(True)); assert c.get('/health').json()['mode']=='local'; im,_=scene(np.random.default_rng(42),False,True,28); fid=str(uuid.uuid4()); r=c.post('/frames',params={'frame_id':fid},content=jpeg(im)); assert r.status_code==202; assert c.get('/analytics').json()['frames']==1; assert c.get('/evidence/'+fid).headers['content-type']=='image/jpeg'; assert c.get('/dashboard').status_code==200

def test_invalid_image():
    c=TestClient(create_app(True)); assert c.post('/frames',content=b'not an image').status_code==422; assert c.post('/frames',content=b'x'*600001).status_code==413; assert c.get('/evidence/'+str(uuid.uuid4())).status_code==404
