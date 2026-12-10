CREATE TABLE IF NOT EXISTS articles (
    id            TEXT PRIMARY KEY,
    title         TEXT,
    source        TEXT,
    published_at  TIMESTAMPTZ,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Канонические сущности: из базы знаний (ORG:sber) или новые, найденные моделью (PER:new:<лемма>)
CREATE TABLE IF NOT EXISTS entities (
    id    TEXT PRIMARY KEY,
    type  TEXT NOT NULL CHECK (type IN ('PER', 'ORG', 'LOC', 'EVENT')),
    name  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entities_type_name_idx ON entities (type, lower(name) text_pattern_ops);

-- Упоминания: позиция в тексте, исходная форма, кто нашёл (gazetteer / hf-bert / spacy)
CREATE TABLE IF NOT EXISTS mentions (
    id          BIGSERIAL PRIMARY KEY,
    article_id  TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id   TEXT NOT NULL REFERENCES entities(id),
    start_pos   INT NOT NULL,
    end_pos     INT NOT NULL,
    surface     TEXT NOT NULL,
    source      TEXT,
    score       REAL
);
CREATE INDEX IF NOT EXISTS mentions_entity_idx ON mentions (entity_id, article_id);
CREATE INDEX IF NOT EXISTS mentions_article_idx ON mentions (article_id);

-- Совместная встречаемость сущностей в статьях (граф связей между статьями)
CREATE TABLE IF NOT EXISTS cooccurrence (
    article_id  TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_a    TEXT NOT NULL,
    entity_b    TEXT NOT NULL,
    PRIMARY KEY (article_id, entity_a, entity_b)
);
CREATE INDEX IF NOT EXISTS cooc_a_idx ON cooccurrence (entity_a);
CREATE INDEX IF NOT EXISTS cooc_b_idx ON cooccurrence (entity_b);
