from app.config import DB_URL

class Repository:
    def connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DB_URL,connect_timeout=3,row_factory=dict_row,options='-c statement_timeout=5000')
    def catalog(self):
        with self.connect() as c:
            return c.execute('SELECT * FROM tracks ORDER BY track_id').fetchall()
    def track(self,track_id):
        with self.connect() as c:
            return c.execute('SELECT * FROM tracks WHERE track_id=%s',(track_id,)).fetchone()
    def snapshot(self):
        with self.connect() as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            tracks=c.execute('SELECT * FROM tracks ORDER BY track_id').fetchall()
            events=c.execute('SELECT e.*, t.duration_sec FROM listening_events e JOIN tracks t USING(track_id)').fetchall()
            return tracks,events
    def record(self,event):
        with self.connect() as c:
            track=c.execute('SELECT duration_sec FROM tracks WHERE track_id=%s',(event.track_id,)).fetchone()
            if not track or event.listened_sec>track['duration_sec']:
                raise ValueError('Invalid track or listen duration')
            row=c.execute('INSERT INTO listening_events(event_id,user_id,track_id,listened_sec,event_time) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(event_id) DO NOTHING RETURNING event_id',(event.event_id,event.user_id,event.track_id,event.listened_sec,event.event_time)).fetchone()
            if row:
                c.execute('INSERT INTO user_track_features(user_id,track_id,play_count,total_seconds,last_played) VALUES(%s,%s,1,%s,%s) ON CONFLICT(user_id,track_id) DO UPDATE SET play_count=user_track_features.play_count+1,total_seconds=user_track_features.total_seconds+EXCLUDED.total_seconds,last_played=GREATEST(user_track_features.last_played,EXCLUDED.last_played)',(event.user_id,event.track_id,event.listened_sec,event.event_time))
            else:
                prev=c.execute('SELECT user_id,track_id,listened_sec,event_time FROM listening_events WHERE event_id=%s',(event.event_id,)).fetchone()
                if any(prev[k]!=getattr(event,k) for k in ('user_id','track_id','listened_sec','event_time')):
                    raise ValueError('Conflicting event_id')
            return bool(row)
    def history(self,user_id):
        with self.connect() as c:
            return c.execute('SELECT e.*,t.title,t.genre FROM listening_events e JOIN tracks t USING(track_id) WHERE user_id=%s ORDER BY event_time DESC LIMIT 50',(user_id,)).fetchall()
    def stats(self):
        with self.connect() as c:
            totals=c.execute('SELECT count(*) AS events,count(DISTINCT user_id) AS users,count(DISTINCT track_id) AS heard_tracks FROM listening_events').fetchone()
            genres=c.execute('SELECT t.genre,count(*) AS count FROM listening_events e JOIN tracks t USING(track_id) GROUP BY t.genre ORDER BY count DESC').fetchall()
            return dict(totals,genres=genres,tracks=c.execute('SELECT count(*) AS n FROM tracks').fetchone()['n'])
