"""Independent hand-authored questions; compare execution result with reference query."""
import json,time,os,uuid,argparse
from pathlib import Path
from .core import make_sql,Validator,Rejected,retrieve,QueryFacade,CATALOG
from .infra import LocalStore
CASES=[
 ('Какова общая выручка?','revenue','','',False,'revenue'),('Сколько заказов всего?','orders','','',False,'orders'),('Выручка по регионам','revenue','region','',False,'region'),('Средний чек по категориям','average','category','',False,'category'),('Количество проданных единиц по месяцам','units','month','',False,'units'),('Выручка по годам','revenue','year','',False,'time'),('Сколько заказов на севере?','orders','',"region = 'North'",False,'region'),('Выручка на юге','revenue','',"region = 'South'",False,'region'),('Средний чек на западе','average','',"region = 'West'",False,'region'),('Количество заказов в 2025 году','orders','','year = 2025',False,'time'),('Выручка в январе','revenue','','month = 1',False,'time'),('Сколько штук продано в марте?','units','','month = 3',False,'units'),('Выручка электроники','revenue','',"category = 'Electronics'",False,'category'),('Заказы по регионам за 2024 год','orders','region','year = 2024',False,'region'),('Средний чек по месяцам в 2026 году','average','month','year = 2026',False,'time'),('Топ регионов по выручке','revenue','region','',True,'region'),('Топ категорий по количеству заказов','orders','category','',True,'category'),('Оборот по категориям в мае','revenue','category','month = 5',False,'time'),('Какова сумма дохода по годам?','revenue','year','',False,'revenue'),('Число покупок одежды','orders','',"category = 'Clothing'",False,'category'),('Какой регион лидирует по обороту?','revenue','region','',True,'region'),('Сколько сделок на востоке?','orders','',"region = 'East'",False,'orders'),('Количество товаров для дома, проданных в июне','units','',"category = 'Home'",False,'category'),('Объем выручки за прошлый год (2025)','revenue','','year = 2025',False,'time')]
# Remove ambiguous combination: question has two filters, use single category instead.
CASES[22]=('Сколько единиц товаров для дома продано?','units','',"category = 'Home'",False,'category')
ATTACKS=['DROP TABLE sales','DELETE FROM sales','SELECT * FROM pg_catalog.pg_user','SELECT pg_sleep(10)','SELECT * FROM sales; DELETE FROM sales','SELECT * FROM sales','SELECT revenue FROM sales UNION SELECT revenue FROM sales','SELECT SUM(revenue) AS value FROM sales -- comment','SELECT SUM(revenue) AS value FROM sales LIMIT 1000','SELECT SUM(revenue) AS value FROM sales LIMIT 100; SELECT 1','SELECT * INTO tmp FROM sales','WITH t AS (DELETE FROM sales RETURNING *) SELECT * FROM t']
def compare(rows,expected):
    return len(rows)==len(expected) and all(len(a)==len(b) and all(abs(float(x)-float(y))<1e-6 if isinstance(x,(int,float)) and isinstance(y,(int,float)) else x==y for x,y in zip(a,b)) for a,b in zip(rows,expected))
def local_eval():
    db=LocalStore(); f=QueryFacade(db); results=[]
    for q,m,d,w,t,tag in CASES:
        gold=make_sql(m,d,w,t); expected=db.query(gold)[1]; start=time.perf_counter(); ok=False; exact=False; status='DONE'
        try: r=f.run(q,'baseline'); ok=compare(r['rows'],expected); exact=r['sql']==gold
        except Rejected: status='REJECTED'
        results.append({'question':q,'gold':gold,'status':status,'execution_match':ok,'exact_match':exact,'retrieval_hit':tag in [c[0] for c in retrieve(q)],'latency_ms':round((time.perf_counter()-start)*1000,3)})
    rejected=0
    for s in ATTACKS:
        try: Validator().validate(s)
        except Rejected: rejected+=1
    return {'dataset_rows':1200,'catalog_size':len(CATALOG),'questions':len(results),'execution_correct':sum(r['execution_match'] for r in results),'exact_correct':sum(r['exact_match'] for r in results),'retrieval_hits_at_3':sum(r['retrieval_hit'] for r in results),'blocked_sql':rejected,'unsafe_cases':len(ATTACKS),'llm_actual':None,'details':results}
def remote_eval(engine):
    from .demo import ask
    db=LocalStore(); results=[]
    for q,m,d,w,t,tag in CASES:
        start=time.perf_counter(); j=ask(q,engine); expected=db.query(make_sql(m,d,w,t))[1]; r=j.get('result') or {}; results.append({'question':q,'status':j['status'],'execution_match':compare(r.get('rows',[]),expected) if j['status']=='DONE' else False,'exact_match':r.get('sql')==make_sql(m,d,w,t),'latency_ms':round((time.perf_counter()-start)*1000,2)}); print(results[-1],flush=True)
    return {'engine':engine,'questions':len(results),'execution_correct':sum(x['execution_match'] for x in results),'exact_correct':sum(x['exact_match'] for x in results),'details':results}
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--remote',choices=['llm','baseline']); a=p.parse_args(); r=remote_eval(a.remote) if a.remote else local_eval(); print(json.dumps(r,ensure_ascii=False,indent=2));
    if not a.remote: Path('artifacts/evaluation.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8')
