# D:\library-ai\app\app.py
from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import os
import psycopg2
from sentence_transformers import SentenceTransformer

# ---- Config ----
DB_DSN = os.getenv("DB_DSN", "dbname=library user=libuser password=libpass host=localhost")
MODEL  = os.getenv("MODEL", "BAAI/bge-m3")
KW_WEIGHT  = float(os.getenv("KW_WEIGHT", "0.6"))
VEC_WEIGHT = float(os.getenv("VEC_WEIGHT", "0.4"))

import re, unicodedata

def clean_query(q: str) -> str:
    if not q: return q
    q2 = unicodedata.normalize("NFKC", q)
    q2 = q2.lower().strip()
    # light punctuation cleanup; keep letters/digits/space + Kannada + Devanagari
    q2 = re.sub(r"[^\w\s\u0C80-\u0CFF\u0900-\u097F]", " ", q2)
    q2 = re.sub(r"\s+", " ", q2)
    return q2

# ---- App ----
app = FastAPI(title="Mythic Society Library Search", version="1.0")

# (Optional) allow local tools / browsers to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # restrict later if needed
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- Embedding model (load once) ----
try:
    embedder = SentenceTransformer(MODEL)
except Exception as e:
    # Fail fast with a clear message (you'll see it in the Uvicorn logs)
    raise RuntimeError(f"Failed to load model '{MODEL}': {e}")

# ---- Health / Ping ----
@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/ping")
def ping():
    return {"ok": True}

# ---- Minimal test UI ----
@app.get("/ui", response_class=HTMLResponse)
def ui():
    return HTMLResponse("""
<!doctype html>
<html lang="en">
<meta charset="utf-8"/>
<title>Library Search</title>
<style>
  body{font-family:system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:900px;margin:40px auto;padding:0 16px;}
  h1{font-size:22px;margin:0 0 16px;}
  form{display:flex;gap:8px;margin-bottom:16px;}
  input[type=text]{flex:1;padding:10px;border:1px solid #ccc;border-radius:6px;}
  button{padding:10px 14px;border:0;border-radius:6px;background:#0d6efd;color:#fff;cursor:pointer}
  .item{border:1px solid #eee;border-radius:8px;padding:12px;margin:10px 0}
  .meta{color:#666;font-size:12px;margin-bottom:6px}
  .score{font-weight:600}
  pre{white-space:pre-wrap}
</style>
<h1>Mythic Society Library Search</h1>
<form id="f">
  <input id="q" type="text" placeholder="Type a query (e.g., temple)"/>
  <input id="k" type="number" value="20" min="1" max="100" style="width:90px"/>
  <button>Search</button>
</form>
<div id="out"></div>
<script>
const f = document.getElementById('f');
const q = document.getElementById('q');
const k = document.getElementById('k');
const out = document.getElementById('out');

f.addEventListener('submit', async (e) => {
  e.preventDefault();
  out.innerHTML = 'Searching...';
  try{
    const res = await fetch(`/search?q=${encodeURIComponent(q.value)}&k=${k.value}`);
    const data = await res.json();
    if(!Array.isArray(data)){ out.textContent = JSON.stringify(data,null,2); return; }
    out.innerHTML = data.map(r => `
      <div class="item">
        <div class="meta">
          <span class="score">score: ${r.score.toFixed(4)}</span> ·
          <span>book: ${r.book}</span> ·
          <span>pages: ${r.p_start}-${r.p_end}</span>
        </div>
        <pre>${(r.snippet || '').replace(/[<>&]/g, s => ({'<':'&lt;','>':'&gt;','&':'&amp;'}[s]))}</pre>
      </div>
    `).join('');
  }catch(err){
    out.textContent = 'Error: ' + err;
  }
});
</script>
</html>
""")

# ---- Search ----
@app.get("/search")
def search(q: str = Query(..., min_length=1), k: int = Query(20, ge=1, le=100)):
    """
    Hybrid search:
      - keyword (tsvector) scored with KW_WEIGHT
      - semantic (pgvector) cosine similarity scored with VEC_WEIGHT
    Returns top k merged results.
    """
    q_clean = clean_query(q)
    v = embedder.encode([q_clean], normalize_embeddings=True)[0].tolist()
    
    # 1) Embed query
    try:
        v = embedder.encode([q], normalize_embeddings=True)[0]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Embedding error: {e}")

    # 2) Build a pgvector literal: "[0.123,-0.456,...]" and cast to ::vector in SQL
    vec_literal = "[" + ",".join(f"{x:.7f}" for x in v.tolist()) + "]"

    try:
        conn = psycopg2.connect(DB_DSN)
        cur = conn.cursor()

        cur.execute(f"""
        WITH kw AS (
          SELECT chunk_id, %s * ts_rank(tsv, plainto_tsquery('simple', %s)) AS kw_score
          FROM chunks
          WHERE tsv @@ plainto_tsquery('simple', %s)
          ORDER BY kw_score DESC
          LIMIT 200
        ),
        vec AS (
          SELECT chunk_id, %s * (1 - (embedding <=> (%s)::vector)) AS vec_score
          FROM chunks
          ORDER BY embedding <=> (%s)::vector
          LIMIT 200
        ),
        merged AS (
          SELECT chunk_id, SUM(score) AS score
          FROM (
            SELECT chunk_id, kw_score AS score FROM kw
            UNION ALL
            SELECT chunk_id, vec_score AS score FROM vec
          ) s
          GROUP BY chunk_id
        )
        SELECT m.score, c.book_id, c.page_start, c.page_end, SUBSTRING(c.text,1,700)
        FROM merged m
        JOIN chunks c USING (chunk_id)
        ORDER BY m.score DESC
        LIMIT %s;
        """, (
            KW_WEIGHT, q, q,                 # kw CTE params
            VEC_WEIGHT, vec_literal, vec_literal,  # vec CTE params
            k
        ))

        rows = cur.fetchall()
        cur.close(); conn.close()

    except Exception as e:
        # Show detailed DB error while developing
        raise HTTPException(status_code=500, detail=f"DB error: {e}")

    return [
        {
            "score": float(s),
            "book": b,
            "p_start": int(ps),
            "p_end": int(pe),
            "snippet": t,
        }
        for s, b, ps, pe, t in rows
    ]
