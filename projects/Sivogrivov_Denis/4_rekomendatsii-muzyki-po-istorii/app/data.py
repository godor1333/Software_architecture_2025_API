"""Reproducible simulated listening history."""
import random
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

GENRES = ['Рок', 'Джаз', 'Электроника', 'Поп', 'Классика', 'Хип-хоп']
ADJECTIVES = ['Северный', 'Тихий', 'Лунный', 'Медленный', 'Яркий', 'Ночной', 'Синий', 'Мягкий', 'Дальний', 'Летний']
NOUNS = ['ветер', 'свет', 'ритм']

def make_data(seed=42):
    rng = random.Random(seed)
    tracks = []
    for g, genre in enumerate(GENRES):
        for j in range(30):
            tracks.append(dict(track_id=g*30+j+1, title=f'{ADJECTIVES[j%10]} {NOUNS[j//10]}', artist=f'Исполнитель {g+1}.{j//5+1}', genre=genre, duration_sec=180+j*2))
    events = []
    for u in range(1, 121):
        main = (u-1)%6
        alt = (main+1+(u//6)%4)%6
        primary = rng.sample(range(main*30+1, main*30+31), 19)
        secondary = rng.sample(range(alt*30+1, alt*30+31), 6)
        order = primary + secondary
        rng.shuffle(order)
        t = datetime(2026,1,1,tzinfo=timezone.utc)
        for i, tid in enumerate(order):
            events.append(dict(event_id=str(uuid5(NAMESPACE_URL,f'music-demo-{u}-{i}')), user_id=u,track_id=tid, listened_sec=rng.randint(75,170), event_time=(t+timedelta(days=i,hours=u%24)).isoformat()))
    return tracks, events
