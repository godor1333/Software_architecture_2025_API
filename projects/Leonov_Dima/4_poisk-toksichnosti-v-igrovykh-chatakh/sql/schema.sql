-- Журнал действий модерации (идемпотентность: одно действие каждого типа на сообщение)
CREATE TABLE IF NOT EXISTS moderation_actions (
    action_id    TEXT PRIMARY KEY,
    message_id   TEXT NOT NULL,
    player_id    TEXT NOT NULL,
    channel_id   TEXT,
    action       TEXT NOT NULL CHECK (action IN ('warn', 'hide_message', 'mute', 'escalate')),
    reason       TEXT,
    minutes      INT,
    text         TEXT NOT NULL,
    scores       JSONB,
    status       TEXT NOT NULL DEFAULT 'applied' CHECK (status IN ('applied', 'open', 'reverted')),
    reverted_by  TEXT,
    reverted_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (message_id, action)
);
CREATE INDEX IF NOT EXISTS mod_player_idx ON moderation_actions (player_id, created_at DESC);
-- очередь модераторов: эскалации угроз, ещё не разобранные людьми
CREATE INDEX IF NOT EXISTS mod_open_idx ON moderation_actions (created_at) WHERE status = 'open';
