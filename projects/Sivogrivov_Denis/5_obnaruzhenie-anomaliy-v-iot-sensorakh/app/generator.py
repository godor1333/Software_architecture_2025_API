from app.core import Publisher,RAW
from app.model import *
import time

def generate(i,rng):
    now=datetime.now(timezone.utc)
    j=i%4
    values=profile(now.hour,j)+rng.normal(size=4)*SCALE
    if i%15==0: values[(i//15)%4]+=SCALE[(i//15)%4]*6
    values[2]=max(values[2],0)
    values[3]=min(100,max(0,values[3]))
    return Reading(sensor=STATIONS[j],ts=now,**dict(zip(FIELDS,values.round(2)))).model_dump(mode='json')

if __name__=='__main__':
    pub=Publisher()
    rng=np.random.default_rng(42)
    i=0
    while True:
        row=generate(i,rng)
        pub.send(RAW,row['sensor'],row)
        i+=1
        time.sleep(2)
