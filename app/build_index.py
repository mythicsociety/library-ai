# D:\library-ai\app\build_index.py
import os
from pathlib import Path
import psycopg2
from psycopg2.extras import execute_values
import google.generativeai as genai
from tqdm import tqdm
import logging
import re
import time
import pickle

# --- CONFIGURATION ---
HOST_TXT_ROOT = Path(r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\ocr_out\English")
VECTOR_DIMENSION = 768
GOOGLE_API_KEY = "AIzaSyDfpYSb-apaXy9zXo0ui9nh_cQl48nzTtE" # Temporarily paste your key here

# --- NEW: Checkpoint file ---
CHECKPOINT_FILE = Path("embedding_checkpoint.pkl")

DB_NAME = "library_ai"
DB_USER = "user"
DB_PASSWORD = "password"
DB_HOST = "localhost"
DB_PORT = "5432"
# ---------------------

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
genai.configure(api_key=GOOGLE_API_KEY)

def get_db_connection():
    try:
        conn = psycopg2.connect(
            dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD, host=DB_HOST, port=DB_PORT
        )
        logging.info("Database connection established.")
        return conn
    except psycopg2.OperationalError as e:
        logging.error(f"FATAL: Could not connect to database. Error: {e}")
        return None

def setup_database(conn):
    with conn.cursor() as cur:
        logging.info("Setting up database schema...")
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        cur.execute("DROP TABLE IF EXISTS documents;") 
        cur.execute(f"""
            CREATE TABLE documents (
                id SERIAL PRIMARY KEY,
                source TEXT,
                content TEXT,
                embedding VECTOR({VECTOR_DIMENSION})
            );
        """)
        conn.commit()
        logging.info("Database schema is ready.")

def chunk_text(text, chunk_size=250, chunk_overlap=30):
    text = text.replace('\x00', '') # Clean NUL characters
    words = re.split(r'\s+', text)
    if not words: return []
    chunks = []
    for i in range(0, len(words), chunk_size - chunk_overlap):
        chunks.append(" ".join(words[i:i + chunk_size]))
    return [chunk for chunk in chunks if len(chunk.split()) > 10]

def main():
    all_records_to_insert = []

    # --- STAGE 1: FETCH & SAVE ---
    if not CHECKPOINT_FILE.exists():
        logging.info("Checkpoint file not found. Starting fresh embedding process...")
        
        txt_files = list(HOST_TXT_ROOT.rglob("*.txt"))
        logging.info(f"Found {len(txt_files)} files. Starting embedding process...")
        
        with tqdm(total=len(txt_files), desc="Processing files") as pbar_files:
            for txt_file in txt_files:
                try:
                    with open(txt_file, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                    if not content.strip(): continue

                    chunks = chunk_text(content)
                    if not chunks: continue

                    for i in range(0, len(chunks), 100):
                        batch_chunks = chunks[i:i+100]
                        response = genai.embed_content(
                            model="models/text-embedding-004",
                            content=batch_chunks,
                            task_type="RETRIEVAL_DOCUMENT"
                        )
                        embeddings = response['embedding']
                        
                        relative_path = txt_file.relative_to(HOST_TXT_ROOT)
                        for j, chunk in enumerate(batch_chunks):
                            all_records_to_insert.append((str(relative_path), chunk, embeddings[j]))
                        
                        time.sleep(1)
                except Exception as e:
                    logging.error(f"Could not process file {txt_file}: {e}")
                pbar_files.update(1)

        logging.info(f"Finished API calls. Saving {len(all_records_to_insert)} records to checkpoint file...")
        with open(CHECKPOINT_FILE, 'wb') as f:
            pickle.dump(all_records_to_insert, f)
        logging.info(f"Checkpoint saved to {CHECKPOINT_FILE}")

    # --- STAGE 2: LOAD & INSERT ---
    else:
        logging.info(f"Found checkpoint file: {CHECKPOINT_FILE}. Loading records from disk.")
        with open(CHECKPOINT_FILE, 'rb') as f:
            all_records_to_insert = pickle.load(f)

    if not all_records_to_insert:
        logging.error("No records to insert. Halting.")
        return

    conn = get_db_connection()
    if not conn: return
    
    setup_database(conn)
    
    logging.info(f"Inserting {len(all_records_to_insert)} chunks into database...")
    with conn.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO documents (source, content, embedding) VALUES %s",
            all_records_to_insert,
            page_size=500
        )
        conn.commit()

    logging.info("🎉 Indexing complete! Your library is now ready for vector search.")
    conn.close()

if __name__ == "__main__":
    if "YOUR_GOOGLE_API_KEY_HERE" in GOOGLE_API_KEY:
        logging.error("Please paste your Google API key into the GOOGLE_API_KEY variable in the script.")
    else:
        main()