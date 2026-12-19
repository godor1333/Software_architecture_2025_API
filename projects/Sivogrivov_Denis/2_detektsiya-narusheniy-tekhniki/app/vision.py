"""Educational YOLO-style grid detector; optional Ultralytics custom checkpoint."""
from dataclasses import dataclass
import os,cv2,numpy as np,torch
from torch import nn
N=96; G=12; LABELS=('person','helmet','vest')
@dataclass(frozen=True)
class Box:
    label: str
    xyxy: tuple
    score: float=1.0
class GridNet(nn.Module):
    def __init__(self):
        super().__init__(); self.net=nn.Sequential(nn.Conv2d(3,16,3,2,1),nn.BatchNorm2d(16),nn.SiLU(),nn.Conv2d(16,24,3,2,1),nn.BatchNorm2d(24),nn.SiLU(),nn.Conv2d(24,32,3,2,1),nn.BatchNorm2d(32),nn.SiLU(),nn.Conv2d(32,48,3,1,1),nn.SiLU(),nn.Conv2d(48,48,3,1,1),nn.SiLU(),nn.Conv2d(48,15,1))
    def forward(self,x): return self.net(x).reshape(-1,3,5,G,G)
def prep(frame): return torch.from_numpy(cv2.resize(frame,(N,N)).transpose(2,0,1).copy()).float()/255
def decode(output,shape,threshold=.65):
    h,w=shape[:2]; out=[]; p=output.detach().cpu().sigmoid().numpy()
    for c,label in enumerate(LABELS):
        candidates=[]; scores=[]
        for y,x in zip(*np.where(p[c,0]>=threshold)):
            dx,dy,bw,bh=p[c,1:,y,x]; cx=(x+dx)/G*w; cy=(y+dy)/G*h
            x1=max(0,cx-bw*w/2); y1=max(0,cy-bh*h/2); x2=min(w,cx+bw*w/2); y2=min(h,cy+bh*h/2)
            if x2>x1 and y2>y1: candidates.append([float(x1),float(y1),float(x2-x1),float(y2-y1)]); scores.append(float(p[c,0,y,x]))
        if candidates:
            for i in np.asarray(cv2.dnn.NMSBoxes(candidates,scores,threshold,.35)).reshape(-1):
                x,y,bw,bh=candidates[i]; out.append(Box(label,(x,y,x+bw,y+bh),scores[i]))
    return out
class GridDetector:
    def __init__(self,path='artifacts/grid_yolo.pt'):
        torch.set_num_threads(2); self.model=GridNet(); self.model.load_state_dict(torch.load(path,map_location='cpu',weights_only=True)); self.model.eval()
    @torch.inference_mode()
    def detect(self,frame): return decode(self.model(prep(frame)[None])[0],frame.shape)
class UltralyticsDetector:
    def __init__(self,path):
        from ultralytics import YOLO
        self.model=YOLO(path)
        if not set(LABELS)<=set(self.model.names.values()): raise ValueError('Custom model must contain person, helmet, vest')
    def detect(self,frame):
        r=self.model.predict(frame,device='cpu',imgsz=640,conf=.4,verbose=False)[0]
        return [Box(r.names[int(c)],tuple(map(float,b)),float(s)) for b,c,s in zip(r.boxes.xyxy.tolist(),r.boxes.cls.tolist(),r.boxes.conf.tolist()) if r.names[int(c)] in LABELS]
def detector():
    if os.getenv('DETECTOR','grid')=='ultralytics': return UltralyticsDetector(os.environ['YOLO_WEIGHTS'])
    return GridDetector()
