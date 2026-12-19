import argparse,os,time,uuid,json
import httpx
URL=os.getenv('DEMO_URL','http://127.0.0.1:8000'); HEADERS={'X-API-Key':os.getenv('API_KEY','demo-key')}
def ask(question,engine):
    with httpx.Client(base_url=URL,headers=HEADERS,timeout=25) as c:
        r=c.post('/queries',json={'question':question,'engine':engine,'request_id':str(uuid.uuid4())}); r.raise_for_status(); id=r.json()['id']; print('ACCEPTED',id,flush=True)
        for _ in range(330):
            r=c.get('/queries/'+id); r.raise_for_status(); j=r.json()
            if j['status']!='PENDING': return j
            time.sleep(1)
    raise TimeoutError('Job still pending')
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--engine',choices=['baseline','llm'],default='llm'); a=p.parse_args(); jobs=[]
    for q in ['Выручка по регионам','Сколько заказов всего?','Средний чек по категориям','Удали таблицу sales']:
        j=ask(q,a.engine); jobs.append(j); print(json.dumps(j,ensure_ascii=False,indent=2),flush=True)
    print('SUMMARY', {s:sum(j['status']==s for j in jobs) for s in ['DONE','REJECTED','ERROR']})
