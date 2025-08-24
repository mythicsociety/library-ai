#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Ingest OCR sidecars to Postgres with optional text preprocessing.

Preprocess switches (comma-separated via --preprocess):
  - lower            -> lowercase
  - strip            -> trim spaces + collapse blank lines
  - normalize        -> Unicode NFKC normalization
  - remove_punct     -> drop most punctuation (keeps page breaks)
  - remove_stopwords -> remove common stopwords (English only by default)

Usage:
  python ingest_chunks_fast.py --ocr-dir "D:\library-ai\ocr_out" ^
    --db "dbname=library user=libuser password=libpass host=localhost" ^
    --preprocess "lower,strip,normalize,remove_punct,remove_stopwords"

Notes:
- Page breaks (\f) are preserved.
- Stopwords: built-in light English list; Kannada/Sanskrit skipped unless you extend.
"""

import os, re, uuid, argparse, psycopg2, psycopg2.extras, unicodedata
from pathlib import Path
from langdetect import detect
from tqdm import tqdm

# -------------------- CLI --------------------

def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ocr-dir", default=r"D:\library-ai\ocr_out")
    ap.add_argument("--db", default="dbname=library user=libuser password=libpass host=localhost")
    ap.add_argument("--target-words", type=int, default=1200)
    ap.add_argument("--overlap", type=float, default=0.15, help="overlap ratio between chunks")
    ap.add_argument("--preprocess", default="lower,strip,normalize",
                    help="comma list: lower,strip,normalize,remove_punct,remove_stopwords")
    ap.add_argument("--lang-stopwords", default="en", help="space/comma list of langs that get stopword removal")
    return ap.parse_args()

# -------------------- Preprocess --------------------

_EN_STOPWORDS = {
    "the","a","an","and","or","but","if","in","on","for","to","of","is","are","was","were","be","been","being",
    "with","as","by","at","from","that","this","these","those","it","its","into","about","over","after","before",
    "between","through","during","without","within","also","not","no","so","than","then","there","their","them",
    "he","she","they","we","you","i","his","her","our","your","their","who","whom","which","what","when","where",
    "why","how","would","could","should","can","may","might","must","do","does","did","done","have","has","had"
}

_PUNCT_RE = re.compile(r"[^\w\s\u0C80-\u0CFF\u0900-\u097F]")  # keep word chars, whitespace, Kannada, Devanagari

def preprocess_text_block(text: str, lang_hint: str, opts: set, sw_langs: set):
    """Apply selected preprocess operations (preserve page breaks)."""
    if not text:
        return text

    # split at page breaks, process within pages (so \f markers survive 1:1)
    parts = text.split("\f")

    def _clean_page(t: str) -> str:
        orig = t

        if "normalize" in opts:
            t = unicodedata.normalize("NFKC", t)

        if "lower" in opts:
            t = t.lower()

        if "remove_punct" in opts:
            # remove punctuation but keep digits/letters + Kannada + Devanagari + whitespace
            t = _PUNCT_RE.sub(" ", t)

        if "strip" in opts:
            # trim and collapse blank lines
            lines = [ln.strip() for ln in t.splitlines()]
            # collapse multiple blanks to a single blank (preserve paragraph structure lightly)
            cleaned = []
            prev_blank = False
            for ln in lines:
                if ln == "":
                    if not prev_blank:
                        cleaned.append("")
                    prev_blank = True
                else:
                    cleaned.append(ln)
                    prev_blank = False
            t = "\n".join(cleaned).strip()

        if "remove_stopwords" in opts:
            # only apply for languages we know — default 'en'
            lang_ok = (lang_hint or "en").split("-")[0]  # e.g., 'en', 'kn', 'sa' → normalize
            if lang_ok in sw_langs:
                t = " ".join(w for w in re.split(r"\s+", t) if w not in _EN_STOPWORDS)

        return t

    cleaned_pages = [_clean_page(p) for p in parts]
    return "\f".join(cleaned_pages)

# -------------------- Chunking --------------------

def split_pages(text: str):
    return text.split("\f")

def chunk_pages(pages, target_words=1200, overlap_ratio=0.15):
    chunks = []; cur=[]; count=0; ps=1
    for i, page in enumerate(pages, start=1):
        paras = [p.strip() for p in page.split("\n") if p.strip()]
        for para in paras:
            w = len(para.split())
            if count + w > target_words and cur:
                chunks.append((" ".join(cur), ps, i))
                keep = int(len(cur) * overlap_ratio)
                cur = cur[-keep:] if keep > 0 else []
                count = len(" ".join(cur).split()); ps = max(ps, i-1)
            cur.append(para); count += w
    if cur:
        chunks.append((" ".join(cur), ps, len(pages)))
    return chunks

# -------------------- Ingest --------------------

def main():
    args = parse_args()
    OCR_DIR = Path(args.ocr_dir)
    opts = {o.strip().lower() for o in args.preprocess.split(",") if o.strip()}
    sw_langs = {x.strip().lower() for x in re.split(r"[,\s]+", args.lang_stopwords) if x.strip()}
    conn = psycopg2.connect(args.db); conn.autocommit = False
    cur = conn.cursor()

    sidecars = sorted(OCR_DIR.rglob("*.txt"))
    for sidecar in tqdm(sidecars, desc="Ingest", unit="file"):
        book_id = sidecar.stem
        raw = sidecar.read_text(encoding="utf-8", errors="ignore")

        # detect language quickly from first page or two
        first_sample = " ".join(raw.split("\f")[:2])[:1000]
        try:
            lang = detect(first_sample) if first_sample.strip() else "und"
        except Exception:
            lang = "und"

        # preprocess (preserving page breaks)
        cleaned = preprocess_text_block(raw, lang, opts, sw_langs)

        pages = split_pages(cleaned)

        # upsert book
        cur.execute("""INSERT INTO books(book_id,title,lang,source_pdf)
                       VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (book_id, book_id, lang, str(sidecar).replace(".txt",".pdf")))

        # pages
        page_rows = [(book_id, i, p) for i,p in enumerate(pages, start=1)]
        if page_rows:
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO pages(book_id,page_no,text) VALUES %s ON CONFLICT DO NOTHING",
                page_rows, page_size=200
            )

        # chunks
        chs = chunk_pages(pages, target_words=args.target_words, overlap_ratio=args.overlap)
        chunk_rows=[]
        for text, ps, pe in chs:
            cid = f"{book_id}_{ps:04d}_{pe:04d}_{uuid.uuid4().hex[:6]}"
            chunk_rows.append((cid, book_id, ps, pe, lang, text, text))
        if chunk_rows:
            psycopg2.extras.execute_values(
                cur,
                """INSERT INTO chunks(chunk_id,book_id,page_start,page_end,lang,text,tsv)
                   VALUES %s ON CONFLICT DO NOTHING""",
                chunk_rows, page_size=100
            )

        conn.commit()

    cur.close(); conn.close()
    print("Ingest complete with preprocessing.")

if __name__ == "__main__":
    main()
