CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS books(
  book_id TEXT PRIMARY KEY,
  title TEXT, authors TEXT, year INT,
  lang TEXT, subjects TEXT[], source_pdf TEXT
);

CREATE TABLE IF NOT EXISTS pages(
  book_id TEXT REFERENCES books(book_id),
  page_no INT,
  text TEXT,
  PRIMARY KEY(book_id,page_no)
);

CREATE TABLE IF NOT EXISTS chunks(
  chunk_id TEXT PRIMARY KEY,
  book_id TEXT REFERENCES books(book_id),
  page_start INT, page_end INT,
  lang TEXT,
  text TEXT,
  embedding vector(1024),
  tsv tsvector
);

CREATE TABLE IF NOT EXISTS book_ai_meta(
  book_id TEXT PRIMARY KEY REFERENCES books(book_id),
  summary TEXT,
  tags TEXT[],
  status TEXT DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS entities(
  id BIGSERIAL PRIMARY KEY,
  book_id TEXT REFERENCES books(book_id),
  page_no INT,
  ent_text TEXT,
  ent_type TEXT,
  wikidata_id TEXT,
  extra JSONB
);

CREATE TABLE IF NOT EXISTS ocr_corrections(
  id BIGSERIAL PRIMARY KEY,
  book_id TEXT,
  page_no INT,
  original TEXT,
  suggestion TEXT,
  confidence REAL,
  status TEXT DEFAULT 'pending',
  created_at TIMESTAMP DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS chunks_vec_idx ON chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
CREATE INDEX IF NOT EXISTS chunks_book_idx ON chunks (book_id);
CREATE INDEX IF NOT EXISTS ent_book_idx ON entities(book_id);
