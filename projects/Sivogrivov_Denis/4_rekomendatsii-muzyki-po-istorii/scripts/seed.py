from pathlib import Path
from app.data import make_data
def q(v):
    return "'"+str(v).replace("'","''")+"'"
if __name__=='__main__':
    tracks,events=make_data()
    s=['BEGIN;','INSERT INTO tracks VALUES\n'+',\n'.join('('+','.join([str(t['track_id']),q(t['title']),q(t['artist']),q(t['genre']),str(t['duration_sec'])])+')' for t in tracks)+';']
    s.append('INSERT INTO listening_events(event_id,user_id,track_id,listened_sec,event_time) VALUES\n'+',\n'.join('('+','.join([q(e['event_id']),str(e['user_id']),str(e['track_id']),str(e['listened_sec']),q(e['event_time'])])+')' for e in events)+';')
    s.append('INSERT INTO user_track_features SELECT user_id,track_id,count(*),sum(listened_sec),max(event_time) FROM listening_events GROUP BY user_id,track_id;\nCOMMIT;')
    Path('sql/002_seed.sql').write_text('\n'.join(s),encoding='utf-8')
