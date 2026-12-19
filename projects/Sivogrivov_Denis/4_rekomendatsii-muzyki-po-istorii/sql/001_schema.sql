CREATE TABLE tracks (
 track_id integer PRIMARY KEY, title text NOT NULL, artist text NOT NULL,
 genre text NOT NULL, duration_sec integer NOT NULL CHECK(duration_sec>0)
);
CREATE TABLE listening_events (
 event_id uuid PRIMARY KEY, user_id integer NOT NULL CHECK(user_id>0),
 track_id integer NOT NULL REFERENCES tracks(track_id), listened_sec integer NOT NULL CHECK(listened_sec>0),
 event_time timestamptz NOT NULL
);
CREATE INDEX events_user_time ON listening_events(user_id,event_time DESC);
CREATE INDEX events_time ON listening_events(event_time);
CREATE INDEX events_track ON listening_events(track_id);
CREATE TABLE user_track_features (
 user_id integer NOT NULL, track_id integer REFERENCES tracks(track_id), play_count integer NOT NULL,
 total_seconds bigint NOT NULL, last_played timestamptz NOT NULL, PRIMARY KEY(user_id,track_id)
);
