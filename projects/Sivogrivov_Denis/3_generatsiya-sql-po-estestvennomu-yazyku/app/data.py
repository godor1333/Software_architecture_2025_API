import random, csv
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def generate():
    rng=random.Random(42); rows=[]
    for i in range(1,1201):
        year=rng.choice([2024,2025,2026]); month=rng.randint(1,12); region=rng.choice(['North','South','West','East']); category=rng.choice(['Electronics','Clothing','Home']); quantity=rng.randint(1,8); price=rng.randint(20,300)*10
        rows.append((i,year,month,region,category,quantity,quantity*price))
    return rows
if __name__=='__main__':
    with (ROOT/'artifacts/sales.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.writer(f); w.writerow(['id','year','month','region','category','quantity','revenue']); w.writerows(generate())
    with (ROOT/'sql/02_seed.sql').open('w') as f:
        f.write('INSERT INTO public.sales VALUES\n'+',\n'.join(str(r) for r in generate())+';\n')
