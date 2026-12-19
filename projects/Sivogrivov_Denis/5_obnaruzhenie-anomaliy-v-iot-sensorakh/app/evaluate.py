from app.model import *
from sklearn.metrics import precision_score, recall_score, f1_score, confusion_matrix, average_precision_score
import json,csv
from pathlib import Path

def evaluate():
    v,p,k=dataset()
    x=((v-p)/SCALE)[2016:]
    labels=k[2016:]
    y=labels!='normal'
    results={}
    for name,m in [('threshold',Threshold()),('forest',Forest()),('hybrid',Hybrid())]:
        score,pred=m.detect(x)
        tn,fp,fn,tp=map(int,confusion_matrix(y,pred).ravel())
        results[name]=dict(tn=tn,fp=fp,fn=fn,tp=tp,precision=precision_score(y,pred),
          recall=recall_score(y,pred),f1=f1_score(y,pred),ap=average_precision_score(y,score),
          hits={s:int(pred[labels==s].sum()) for s in sorted(set(labels)-{'normal'})})
    return results

if __name__=='__main__':
    out=Path('artifacts')
    out.mkdir(exist_ok=True)
    results=json.dumps(evaluate(),indent=2)
    print(results)
    (out/'metrics.json').write_text(results)
    v,p,k=dataset()
    with (out/'dataset.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['hour_utc_index','sensor',*FIELDS,'label','split'])
        for i,row in enumerate(v):
            writer.writerow([i//4,STATIONS[i%4],*row,k[i],'train' if i<2016 else 'test'])
