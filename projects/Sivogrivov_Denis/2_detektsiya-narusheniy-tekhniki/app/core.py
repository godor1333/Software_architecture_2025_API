import base64,hashlib,time,uuid,cv2,numpy as np
from dataclasses import asdict
from .vision import Box
ZONE=[(.67,0),(1,0),(1,1),(.67,1)]
def polygon(shape):
    h,w=shape[:2]; return np.array([(int(x*w),int(y*h)) for x,y in ZONE],np.int32)
def has_ppe(p,boxes,label):
    x,y,X,Y=p.xyxy; height=Y-y
    for b in boxes:
        if b.label!=label: continue
        a,d,A,D=b.xyxy; cx=(a+A)/2; cy=(d+D)/2
        lo,hi=(0,.32) if label=='helmet' else (.15,.75)
        if x-3<=cx<=X+3 and y+height*lo-3<=cy<=y+height*hi+3: return True
    return False
class HelmetRule:
    def check(self,p,boxes,shape): return None if has_ppe(p,boxes,'helmet') else 'NO_HELMET'
class VestRule:
    def check(self,p,boxes,shape): return None if has_ppe(p,boxes,'vest') else 'NO_VEST'
class ZoneRule:
    def check(self,p,boxes,shape):
        x,y,X,Y=p.xyxy; return 'DANGER_ZONE' if cv2.pointPolygonTest(polygon(shape),(float((x+X)/2),float(Y)),False)>=0 else None
class RuleChain:
    def __init__(self): self.rules=[HelmetRule(),VestRule(),ZoneRule()]
    def check(self,p,boxes,shape): return [v for r in self.rules if (v:=r.check(p,boxes,shape))]
def jpeg(im):
    ok,b=cv2.imencode('.jpg',im,[cv2.IMWRITE_JPEG_QUALITY,85]);
    if not ok: raise ValueError('JPEG encoding failed')
    return b.tobytes()
def frame_event(data,camera,frame_id=None): return {'version':1,'frame_id':frame_id or str(uuid.uuid4()),'camera':camera,'ts':time.time(),'jpeg':base64.b64encode(data).decode()}
def decode_frame(event):
    raw=base64.b64decode(event['jpeg'],validate=True)
    if len(raw)>600000: raise ValueError('frame exceeds 600 KB')
    im=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    if im is None or im.shape[0]*im.shape[1]>4000000: raise ValueError('invalid frame')
    return im
class Pipeline:
    def __init__(self,detector,observers=()): self.detector=detector; self.chain=RuleChain(); self.observers=list(observers)
    def process(self,event):
        im=decode_frame(event); start=time.perf_counter(); boxes=self.detector.detect(im); elapsed=(time.perf_counter()-start)*1000
        incidents=[]; annotated=im.copy(); cv2.polylines(annotated,[polygon(im.shape)],True,(0,0,255),2); cv2.putText(annotated,'DANGER',(int(im.shape[1]*.67),18),cv2.FONT_HERSHEY_SIMPLEX,.45,(0,0,255),1)
        for i,p in enumerate(b for b in boxes if b.label=='person'):
            for kind in self.chain.check(p,boxes,im.shape): incidents.append({'id':str(uuid.uuid5(uuid.NAMESPACE_URL,f"{event['frame_id']}:{i}:{kind}")),'kind':kind,'person_index':i})
        for b in boxes:
            x,y,X,Y=map(int,b.xyxy); cv2.rectangle(annotated,(x,y),(X,Y),(0,220,0),2); cv2.putText(annotated,f'{b.label} {b.score:.2f}',(x,max(12,y-3)),cv2.FONT_HERSHEY_SIMPLEX,.4,(0,255,0),1)
        result={k:event[k] for k in ('version','frame_id','camera','ts')}; result.update(boxes=[asdict(b) for b in boxes],incidents=incidents,inference_ms=round(elapsed,2),evidence=base64.b64encode(jpeg(annotated)).decode())
        for observer in self.observers: observer(result)
        return result
class CircuitBreaker:
    def __init__(self,threshold=3,cooldown=10): self.failures=0; self.until=0; self.threshold=threshold; self.cooldown=cooldown
    def call(self,fn,*args):
        if time.monotonic()<self.until: raise RuntimeError('circuit open')
        try: result=fn(*args)
        except Exception:
            self.failures+=1
            if self.failures>=self.threshold: self.until=time.monotonic()+self.cooldown
            raise
        self.failures=0; self.until=0; return result
