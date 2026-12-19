"""Manual retention: delete evidence then metadata older than selected days."""
import argparse
from .infra import PgRepository,EvidenceStore,BUCKET

def main():
    p=argparse.ArgumentParser(); p.add_argument('--days',type=int,default=30); p.add_argument('--apply',action='store_true'); a=p.parse_args()
    if a.days<1: p.error('days must be >= 1')
    repo=PgRepository(); store=EvidenceStore()
    with repo.conn() as c:
        rows=c.execute("SELECT id FROM frames WHERE ts < now() - (%s * interval '1 day')",(a.days,)).fetchall(); print('Eligible frames:',len(rows))
        if a.apply:
            for (fid,) in rows:
                store.client.remove_object(BUCKET,str(fid)+'.jpg'); c.execute('DELETE FROM frames WHERE id=%s',(fid,))
            print('Deleted:',len(rows))
if __name__=='__main__': main()
