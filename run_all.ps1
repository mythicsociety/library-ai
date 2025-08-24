param(
  # Paths
  [string]$Root = "D:\library-ai",
  [string]$InDir = "D:\library-ai\pdfs",
  [string]$OutDir = "D:\library-ai\ocr_out",
  [string]$AppDir = "D:\library-ai\app",

  # DB / Docker
  [string]$DbUser = "libuser",
  [string]$DbPass = "libpass",
  [string]$DbName = "library",
  [string]$DbHost = "localhost",
  [string]$ComposeFile = "D:\library-ai\docker-compose.yml",
  [string]$DbContainer = "library-ai-db-1",  # default compose name

  # Embeddings
  [int]$MaxWorkers = 0,        # 0 = auto (~50% of logical cores, min 2)
  [int]$Batch = 128,           # rows per fetch per worker
  [string]$Model = "BAAI/bge-m3",

  # API
  [int]$ApiPort = 8000
)

Write-Host "=== Mythic Society Library: run_all ===" -ForegroundColor Cyan

# --- Ensure folders ---
foreach ($p in @($Root,$InDir,$OutDir,$AppDir)) {
  if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}

# --- 1) Ensure Docker DB (optional if docker-compose.yml exists) ---
if (Test-Path $ComposeFile) {
  Write-Host "`n[1] Bringing up Docker Compose DB..." -ForegroundColor Yellow
  Push-Location (Split-Path $ComposeFile)
  docker compose up -d | Out-Null
  Pop-Location
} else {
  Write-Host "[1] No docker-compose.yml at $ComposeFile — assuming DB already running on $DbHost:5432"
}

# --- 2) Python venv + deps (force a good Python, avoid GIMP) ---
Write-Host "`n[2] Ensuring Python venv + dependencies..." -ForegroundColor Yellow
$venvAct = Join-Path $AppDir ".venv\Scripts\Activate.ps1"
$pyExe   = Join-Path $AppDir ".venv\Scripts\python.exe"

# Pick a safe Python to create the venv
$goodPyCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
  $goodPyCmd = { py -3.11 }
} elseif (Test-Path "C:\Users\Admin\scoop\apps\python311\current\python.exe") {
  $goodPyCmd = { & "C:\Users\Admin\scoop\apps\python311\current\python.exe" }
} else {
  $goodPyCmd = { & (Get-Command python).Source }
}

if (-not (Test-Path $pyExe)) {
  Push-Location $AppDir
  & $goodPyCmd.Invoke() -m venv .venv
  Pop-Location
}

if (-not (Test-Path $pyExe)) { throw "Venv creation failed. Please ensure Python 3.11 is installed and accessible." }

# Use venv python for everything hereafter
& $pyExe -m pip install --upgrade pip
& $pyExe -m pip install psycopg2-binary langdetect tqdm sentence-transformers torch fastapi uvicorn pgcli

# --- 3) Ensure schema.sql (create if missing) ---
$schemaPath = Join-Path $AppDir "schema.sql"
if (-not (Test-Path $schemaPath)) {
@"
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
"@ | Set-Content -Path $schemaPath -Encoding UTF8
  Write-Host "[schema] Created default schema.sql"
}

Write-Host "`n[3] Applying schema..." -ForegroundColor Yellow
try {
  # Use venv python for pgcli
  & $pyExe -m pgcli "postgresql://${DbUser}:${DbPass}@${DbHost}:5432/${DbName}" -f $schemaPath
} catch {
  Write-Host "pgcli failed, trying docker exec psql..." -ForegroundColor DarkYellow
  if (Test-Path $ComposeFile) {
    docker cp $schemaPath "${DbContainer}:/tmp/schema.sql"
    docker exec -i $DbContainer psql -U $DbUser -d $DbName -v ON_ERROR_STOP=1 -f /tmp/schema.sql
  } else {
    throw "Could not apply schema. Ensure DB is up and pgcli or psql is available."
  }
}

# --- 4) Ensure Python app files exist (create if missing) ---
$ingest = Join-Path $AppDir "ingest_chunks_fast.py"
if (-not (Test-Path $ingest)) {
@"
import os, re, uuid, psycopg2, psycopg2.extras
from pathlib import Path
from langdetect import detect
from tqdm import tqdm

DB="dbname=${DbName} user=${DbUser} password=${DbPass} host=${DbHost}"
OCR_DIR = Path(r"${OutDir}")

def split_pages(text):
    return re.split(r'\f', text) if '\f' in text else text.split('\n\n\f\n\n')

def chunk_pages(pages, target_words=1200, overlap_ratio=0.15):
    chunks = []; cur=[]; count=0; ps=1
    for i, page in enumerate(pages, start=1):
        paras = [p.strip() for p in page.split('\n') if p.strip()]
        for para in paras:
            w = len(para.split())
            if count + w > target_words and cur:
                chunks.append((' '.join(cur), ps, i))
                keep = int(len(cur)*overlap_ratio)
                cur = cur[-keep:] if keep>0 else []
                count = len(' '.join(cur).split()); ps=max(ps,i-1)
            cur.append(para); count += w
    if cur: chunks.append((' '.join(cur), ps, len(pages)))
    return chunks

conn = psycopg2.connect(DB); conn.autocommit=False
cur = conn.cursor()
sidecars = sorted(OCR_DIR.glob("*.txt"))
for sidecar in tqdm(sidecars, desc="Ingest"):
    book_id = sidecar.stem
    txt = sidecar.read_text(errors='ignore')
    pages = split_pages(txt)
    try:
        sample = ' '.join(pages[:2])[:1000]
        lang = detect(sample) if sample.strip() else 'und'
    except:
        lang = 'und'

    cur.execute("""INSERT INTO books(book_id,title,lang,source_pdf)
                   VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (book_id, book_id, lang, str(sidecar).replace('.txt','.pdf')))

    page_rows = [(book_id, i, p) for i,p in enumerate(pages, start=1)]
    if page_rows:
        psycopg2.extras.execute_values(cur,
            "INSERT INTO pages(book_id,page_no,text) VALUES %s ON CONFLICT DO NOTHING",
            page_rows, page_size=200)

    chs = chunk_pages(pages)
    chunk_rows=[]
    for text, ps, pe in chs:
        cid = f"{book_id}_{ps:04d}_{pe:04d}_{uuid.uuid4().hex[:6]}"
        chunk_rows.append((cid, book_id, ps, pe, lang, text, text))
    if chunk_rows:
        psycopg2.extras.execute_values(cur,
            """INSERT INTO chunks(chunk_id,book_id,page_start,page_end,lang,text,tsv)
               VALUES %s ON CONFLICT DO NOTHING""",
            chunk_rows, page_size=100)
    conn.commit()
cur.close(); conn.close()
print("Ingest complete.")
"@ | Set-Content -Path $ingest -Encoding UTF8
  Write-Host "[files] Created ingest_chunks_fast.py"
}

$embedWorker = Join-Path $AppDir "embed_worker.py"
if (-not (Test-Path $embedWorker)) {
@"
import os, psycopg2, time
from sentence_transformers import SentenceTransformer

DB="dbname=${DbName} user=${DbUser} password=${DbPass} host=${DbHost}"
BATCH = int(os.getenv("BATCH", "128"))
MODEL = os.getenv("MODEL", "BAAI/bge-m3")
SLEEP = float(os.getenv("SLEEP", "0.5"))

def main():
    model = SentenceTransformer(MODEL)
    while True:
        conn = psycopg2.connect(DB); conn.autocommit=False
        cur = conn.cursor()
        cur.execute("""
            WITH cte AS (
              SELECT chunk_id, text
              FROM chunks
              WHERE embedding IS NULL
              ORDER BY chunk_id
              FOR UPDATE SKIP LOCKED
              LIMIT %s
            )
            SELECT chunk_id, text FROM cte;
        """, (BATCH,))
        rows = cur.fetchall()
        if not rows:
            conn.rollback(); cur.close(); conn.close()
            time.sleep(SLEEP)
            break
        ids = [r[0] for r in rows]
        texts = [r[1] for r in rows]
        embs = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
        for cid, vec in zip(ids, embs):
            cur.execute("UPDATE chunks SET embedding=%s WHERE chunk_id=%s", (list(vec), cid))
        conn.commit()
        cur.close(); conn.close()

if __name__ == "__main__":
    main()
"@ | Set-Content -Path $embedWorker -Encoding UTF8
  Write-Host "[files] Created embed_worker.py"
}

$apiPath = Join-Path $AppDir "app.py"
if (-not (Test-Path $apiPath)) {
@"
from fastapi import FastAPI
import psycopg2
from sentence_transformers import SentenceTransformer

DB="dbname=${DbName} user=${DbUser} password=${DbPass} host=${DbHost}"
embedder = SentenceTransformer("BAAI/bge-m3")
app = FastAPI(title="Mythic Society Library Search")

@app.get("/search")
def search(q: str, k: int = 20):
    v = embedder.encode([q], normalize_embeddings=True)[0].tolist()
    conn = psycopg2.connect(DB); cur = conn.cursor()
    cur.execute("""
    WITH kw AS (
      SELECT chunk_id, 0.6 * ts_rank(tsv, plainto_tsquery('simple', %s)) AS kw_score
      FROM chunks
      WHERE tsv @@ plainto_tsquery('simple', %s)
      ORDER BY kw_score DESC LIMIT 200
    ),
    vec AS (
      SELECT chunk_id, 0.4 * (1 - (embedding <=> %s)) AS vec_score
      FROM chunks
      ORDER BY embedding <=> %s LIMIT 200
    ),
    merged AS (
      SELECT chunk_id, sum(score) AS score FROM (
        SELECT chunk_id, kw_score AS score FROM kw
        UNION ALL
        SELECT chunk_id, vec_score AS score FROM vec
      ) s GROUP BY chunk_id
    )
    SELECT m.score, c.book_id, c.page_start, c.page_end, substring(c.text,1,700)
    FROM merged m JOIN chunks c USING (chunk_id)
    ORDER BY m.score DESC LIMIT %s;
    """, (q, q, v, v, k))
    rows = cur.fetchall(); cur.close(); conn.close()
    return [{"score": float(s), "book": b, "p_start": ps, "p_end": pe, "snippet": t} for s,b,ps,pe,t in rows]
"@ | Set-Content -Path $apiPath -Encoding UTF8
  Write-Host "[files] Created FastAPI app.py"
}

# --- 5) Ingest (sidecars -> DB) ---
Write-Host "`n[4] Ingesting OCR sidecars into DB..." -ForegroundColor Yellow
& $pyExe $ingest

# --- 6) Parallel Embeddings ---
Write-Host "`n[5] Launching embedding workers..." -ForegroundColor Yellow
try { $cores = (Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum }
catch { $cores = $env:NUMBER_OF_PROCESSORS }
if (-not $cores) { $cores = 4 }
if ($MaxWorkers -le 0) { $MaxWorkers = [Math]::Max([Math]::Floor($cores * 0.5), 2) }
Write-Host "Logical cores: $cores | Workers: $MaxWorkers | Batch: $Batch | Model: $Model"

$jobs = @()
for ($i=1; $i -le $MaxWorkers; $i++) {
  $jobs += Start-Job -ScriptBlock {
    param($AppDir,$Batch,$Model)
    $py = Join-Path $AppDir ".venv\Scripts\python.exe"
    $env:BATCH = "$Batch"
    $env:MODEL = "$Model"
    & $py (Join-Path $AppDir "embed_worker.py")
  } -ArgumentList ($AppDir,$Batch,$Model)
}
$null = Wait-Job $jobs
$null = Receive-Job $jobs
Remove-Job $jobs
Write-Host "Embedding complete."

# --- 7) Start API (background) ---
Write-Host "`n[6] Starting FastAPI on http://localhost:$ApiPort ..." -ForegroundColor Yellow
Start-Process -WindowStyle Minimized `
  -WorkingDirectory $AppDir `
  -FilePath $pyExe `
  -ArgumentList @(
    "-m","uvicorn","app:app",
    "--host","0.0.0.0",
    "--port","${ApiPort}",
    "--workers","2"
  )

Write-Host "`n=== Done. Open http://localhost:$ApiPort/docs to test /search ===" -ForegroundColor Green
