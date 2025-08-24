import os, time, psycopg2
from sentence_transformers import SentenceTransformer

DB = "dbname=library user=libuser password=libpass host=localhost"
BATCH = int(os.getenv("BATCH", "128"))
MODEL = os.getenv("MODEL", "BAAI/bge-m3")
SLEEP = float(os.getenv("SLEEP", "0.5"))

def to_vector_literal(vec):
    # pgvector accepts '[v1,v2,...]' as text literal
    return "[" + ",".join(f"{float(x):.6f}" for x in vec.tolist()) + "]"

def main():
    model = SentenceTransformer(MODEL)
    while True:
        conn = psycopg2.connect(DB); conn.autocommit = False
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
            cur.execute("UPDATE chunks SET embedding = %s::vector WHERE chunk_id = %s",
                        (to_vector_literal(vec), cid))
        conn.commit()
        cur.close(); conn.close()

if __name__ == "__main__":
    main()

