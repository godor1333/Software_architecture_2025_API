import json
from collections import defaultdict
from pathlib import Path
import numpy as np
from app.data import make_data
from app.model import Recommender

def evaluate():
    tracks, events=make_data()
    durations={t['track_id']:t['duration_sec'] for t in tracks}
    groups=defaultdict(list)
    for e in events:
        groups[e['user_id']].append(dict(e,duration_sec=durations[e['track_id']]))
    train=[]; truth={}
    for u,rows in groups.items():
        rows.sort(key=lambda x:x['event_time'])
        train.extend(rows[:-3]); truth[u]={e['track_id'] for e in rows[-3:]}
    rec=Recommender(tracks,train)
    results={}
    for a in ('popularity','als'):
        ps=[]; rs=[]; nd=[]; coverage=set()
        for u,target in truth.items():
            ranked=[x['track_id'] for x in rec.recommend(u,10,a)]
            hits=[int(i in target) for i in ranked]
            ps.append(sum(hits)/10); rs.append(sum(hits)/len(target))
            nd.append(sum(h/np.log2(j+2) for j,h in enumerate(hits))/sum(1/np.log2(j+2) for j in range(min(10,len(target)))))
            coverage.update(ranked)
        results[a]={'precision_at_10':float(np.mean(ps)), 'recall_at_10':float(np.mean(rs)), 'ndcg_at_10':float(np.mean(nd)), 'coverage':len(coverage)/len(tracks)}
    return dict(seed=42,users=len(groups),tracks=len(tracks),events=len(events),train=len(train),test=sum(map(len,truth.values())),metrics=results,loss=rec.model.losses,backend='numpy')
if __name__=='__main__':
    output=Path('artifacts/evaluation.json'); output.parent.mkdir(exist_ok=True)
    results=evaluate()
    output.write_text(json.dumps(results,indent=2),encoding='utf-8')
    print(json.dumps(results,indent=2))
