# D:\library-ai\app\pages\1_Ask_the_Library.py
import streamlit as st
import psycopg2
import google.generativeai as genai
import cohere  # <-- ADDED COHERE
import os
from pgvector.psycopg2 import register_vector

# --- CONFIGURATION & API KEY HANDLING ---
try:
    GOOGLE_API_KEY = st.secrets["GOOGLE_API_KEY"]
    COHERE_API_KEY = st.secrets["COHERE_API_KEY"] # <-- GET COHERE KEY
    genai.configure(api_key=GOOGLE_API_KEY)
    co = cohere.Client(COHERE_API_KEY) # <-- INITIALIZE COHERE CLIENT
except (KeyError, FileNotFoundError):
    st.error("API keys for Google and Cohere not found. Please add them to your .streamlit/secrets.toml file.")
    st.stop()

DB_NAME = os.getenv("POSTGRES_DB", "library_ai")
DB_USER = os.getenv("POSTGRES_USER", "user")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "password")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
# ---------------------

st.set_page_config(layout="wide", page_title="Ask the Library")
st.title("📚 Ask the Library")
st.markdown("Ask a question in English or Kannada about the library's collection.")

@st.cache_resource
def get_db_connection():
    try:
        conn = psycopg2.connect(
            dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD, host=DB_HOST, port=DB_PORT
        )
        register_vector(conn)
        return conn
    except psycopg2.OperationalError as e:
        st.error(f"Database connection failed: {e}")
        return None

conn = get_db_connection()
if conn is None:
    st.stop()

def retrieve_relevant_chunks(user_query, num_chunks=15):
    # This function remains the same, using Google for embeddings
    try:
        response = genai.embed_content(
            model="models/text-embedding-004",
            content=user_query,
            task_type="RETRIEVAL_QUERY"
        )
        query_embedding = response['embedding']
        with conn.cursor() as cur:
            cur.execute(
                "SELECT content, source FROM documents ORDER BY embedding <-> CAST(%s AS vector) LIMIT %s",
                (query_embedding, num_chunks)
            )
            results = cur.fetchall()
        return results
    except Exception as e:
        st.error(f"An error occurred during vector search: {e}")
        return []

# --- NEW: GENERATE ANSWER FUNCTION USING COHERE ---
def generate_answer(user_query, context_chunks):
    """Sends the query and context to Cohere's Chat model to generate a final answer."""
    if not context_chunks:
        return "I couldn't find any relevant information in the library's indexed documents to answer your question."

    # Format the retrieved documents for Cohere's model
    documents_for_prompt = [
        {"title": source, "snippet": content} for content, source in context_chunks
    ]
    
    try:
        # Use Cohere's chat endpoint with RAG features
        response = co.chat(
            message=user_query,
            documents=documents_for_prompt,
            prompt_truncation='AUTO',
            preamble="You are an expert library assistant. Your primary goal is to answer the user's question based *only* on the provided text excerpts (documents). Do not use any outside knowledge. You MUST respond in the same language as the user's question. Cite the sources you use by referencing the title of the document provided."
        )
        return response.text
    except Exception as e:
        return f"An error occurred with the Cohere API: {e}"
# ----------------------------------------------------

# --- Streamlit UI Elements ---
user_question = st.text_input("What would you like to know?", key="query_input")

if st.button("Ask", type="primary"):
    if user_question:
        with st.spinner("Searching the library and formulating an answer..."):
            retrieved_chunks = retrieve_relevant_chunks(user_question)
            answer = generate_answer(user_question, retrieved_chunks)
            
            st.markdown("### Answer")
            st.markdown(answer)
            
            if retrieved_chunks:
                with st.expander("Show Sources Used in Context"):
                    for content, source in retrieved_chunks:
                        st.info(f"**Source:** `{source}`\n\n> {content}")
    else:
        st.warning("Please enter a question.")