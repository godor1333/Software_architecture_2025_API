"""Reproducible station profiles and anomaly scoring."""
from datetime import datetime, timezone
from uuid import UUID, uuid4
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from sklearn.ensemble import IsolationForest

FIELDS = ['temperature','noise','pm25','humidity']
LABELS = ['Температура','Шум','PM2.5','Влажность']
SCALE = np.array([2.,4.,5.,6.])
STATIONS = ['S01','S02','S03','S04']

class Reading(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    event_id: UUID = Field(default_factory=uuid4)
    ts: AwareDatetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sensor: str = Field(pattern=r'^S0[1-4]$')
    temperature: float = Field(ge=-100,le=150)
    noise: float = Field(ge=0,le=200)
    pm25: float = Field(ge=0,le=2000)
    humidity: float = Field(ge=0,le=100)

def profile(hour,station):
    phase = (np.asarray(hour)-9)*np.pi/12
    return np.stack([16+7*np.sin(phase)+station,54+7*np.cos(phase-1)+2*station,
                     23+4*np.cos(phase)+3*station,60-11*np.sin(phase)-station],axis=-1)

def dataset():
    rng=np.random.default_rng(42)
    n=30*24*4
    hours=np.repeat(np.arange(720),4)
    stations=np.tile(np.arange(4),720)
    expected=profile(hours%24,stations)
    values=expected+rng.normal(size=(n,4))*SCALE
    kinds=np.full(n,'normal',dtype='<U12')
    ix=rng.choice(np.arange(21*96,n),90,replace=False)
    for i,kind in enumerate(['heat','noise','dust','humidity','joint']):
        rows=ix[i*18:(i+1)*18]
        kinds[rows]=kind
        if i==4: values[rows,:3]+=SCALE[:3]*2.7
        else: values[rows,i]+=SCALE[i]*(5 if i!=3 else -4)
    values[:,2]=values[:,2].clip(0)
    values[:,3]=values[:,3].clip(0,100)
    return values,expected,kinds

class Threshold:
    def detect(self,x):
        scores=np.max(abs(x),axis=1)
        return scores,scores>3.5

class Forest:
    def __init__(self):
        v,p,_=dataset()
        self.model=IsolationForest(n_estimators=150,contamination=.01,
            random_state=42,n_jobs=1).fit(((v-p)/SCALE)[:2016])
    def detect(self,x):
        scores=-self.model.decision_function(x)
        return scores,scores>0

def analyze(event,method):
    t=event.ts.astimezone(timezone.utc)
    x=(np.array([getattr(event,k) for k in FIELDS])-
       profile(t.hour,STATIONS.index(event.sensor)))/SCALE
    score,flag=method.detect(x[None,:])
    i=int(np.argmax(abs(x)))
    return dict(score=round(float(score[0]),7),anomaly=bool(flag[0]),
                factor=FIELDS[i],deviation=round(float(x[i]),3))

class Hybrid:
    def __init__(self):
        self.forest=Forest()
    def detect(self,x):
        s,f=self.forest.detect(x)
        z,b=Threshold().detect(x)
        return np.maximum(s,z/3.5-1), f|b
