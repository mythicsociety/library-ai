import streamlit as st
import os
import re
import groq

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- CORRECT & SECURE API KEY HANDLING ---
try:
    GROQ_API_KEY = st.secrets["GROQ_API_KEY"]
except (KeyError, FileNotFoundError):
    st.error("API key 'GROQ_API_KEY' not found. Please add it to your .streamlit/secrets.toml file.")
    st.stop()
# -----------------------------------------

# --- CORE FUNCTIONS (Optimized for Streamlit) ---

@st.cache_data
def get_all_chunks(ocr_dir):
    """Reads all text files once and splits them into chunks."""
    all_text_chunks = []
    for filename in os.listdir(ocr_dir):
        if filename.endswith(".txt"):
            try:
                with open(os.path.join(ocr_dir, filename), 'r', encoding='utf-8') as f:
                    content = f.read()
                    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', content) if len(p.strip()) > 100]
                    for i, p in enumerate(paragraphs):
                        all_text_chunks.append({
                            "source": f"{filename} (paragraph ~{i+1})",
                            "text": p
                        })
            except Exception as e:
                st.error(f"Error reading {filename}: {e}")
    return all_text_chunks

def retrieve_relevant_chunks(question, all_chunks, max_results=5):
    """Searches through pre-loaded chunks for the most relevant ones."""
    query_words = set(re.findall(r'\b\w{4,}\b', question.lower()))
    
    scored_chunks = []
    for chunk in all_chunks:
        score = 0
        matched_words = set()
        chunk_lower = chunk["text"].lower()
        for word in query_words:
            if word in chunk_lower:
                score += 1
                matched_words.add(word)
        
        if score > 0:
            chunk['score'] = score + (len(matched_words) / len(query_words))
            scored_chunks.append(chunk)

    scored_chunks.sort(key=lambda x: x["score"], reverse=True)
    return scored_chunks[:max_results]

def build_prompt(question, chunks):
    context_str = ""
    for i, chunk in enumerate(chunks):
        context_str += f"--- START OF SOURCE [{i+1}] ---\n"
        context_str += f"Source File: {chunk['source']}\n"
        context_str += f"Content:\n{chunk['text']}\n"
        context_str += f"--- END OF SOURCE [{i+1}] ---\n\n"
    
    prompt = f"""
    You are a helpful library assistant. Your task is to answer the user's question based *only* on the provided text sources. Do not use any outside knowledge.

    When you form your answer, you MUST cite the sources you used. Cite a source by using the format ``, where X is the source number. For example, if you use information from "SOURCE [1]", you must add `` at the end of that sentence.

    Here are the sources:
    {context_str}

    Here is the user's question:
    "{question}"

    Please provide a clear, concise answer based strictly on the text above, with citations. If the provided text does not contain the answer, state that clearly.
    """
    return prompt

def generate_answer(prompt):
    """Uses the Groq API to generate an answer."""
    try:
        client = groq.Groq(api_key=GROQ_API_KEY)
        chat_completion = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="llama3-8b-8192",
        )
        return chat_completion.choices[0].message.content
    except Exception as e:
        return f"An error occurred with the API call: {e}"

# --- STREAMLIT APP LAYOUT ---

st.set_page_config(page_title="Ask the Library", layout="wide")
st.title("❓ Ask the Library")

# Load all text data once and cache it
all_chunks_data = get_all_chunks(OCR_OUTPUT_DIR)

st.write(f"Loaded {len(all_chunks_data)} paragraphs from the library's text files.")

user_question = st.text_input("Ask a question about the collection:", "")

if user_question:
    with st.spinner("Searching for relevant documents and generating an answer..."):
        # 1. Retrieve
        relevant_chunks = retrieve_relevant_chunks(user_question, all_chunks_data)
        
        if not relevant_chunks:
            st.warning("Sorry, I couldn't find any documents related to your question.")
        else:
            # 2. Augment (Build Prompt)
            final_prompt = build_prompt(user_question, relevant_chunks)
            
            # 3. Generate
            answer = generate_answer(final_prompt)
            
            st.markdown("### Answer")
            st.markdown(answer)

            with st.expander("Show sources used"):
                for chunk in relevant_chunks:
                    st.markdown(f"---")
                    st.markdown(f"**Source:** `{chunk['source']}`")
                    st.markdown(f"**Text:** {chunk['text']}")