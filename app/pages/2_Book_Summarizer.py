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

# --- HELPER FUNCTIONS ---
@st.cache_data
def get_book_list(ocr_dir):
    """Gets a list of all available .txt files."""
    return sorted([f for f in os.listdir(ocr_dir) if f.endswith(".txt")])

def get_first_substantive_text(text, target_length=4000, initial_scan_limit=10000):
    """
    Tries to find the start of the main content (like Chapter 1 or Introduction)
    and gathers a substantive block of text from that point.
    """
    start_index = 0
    scan_text = text[:initial_scan_limit].lower()
    
    start_patterns = [r'chapter i\b', r'introduction', r'preface']
    for pattern in start_patterns:
        match = re.search(pattern, scan_text)
        if match:
            start_index = match.start()
            break
            
    if start_index == 0:
        start_index = 1500

    content_for_summary = ""
    remaining_text = text[start_index:]
    lines = re.split(r'\n+', remaining_text)
    
    for line in lines:
        cleaned_line = line.strip()
        if len(cleaned_line.split()) > 5:
            if len(content_for_summary) + len(cleaned_line) < target_length:
                content_for_summary += cleaned_line + "\n"
            else:
                break
            
    return content_for_summary

def build_summary_prompt(book_text):
    """Builds a prompt to instruct the LLM to create a summary and tags."""
    prompt = f"""
    You are a helpful library assistant. Your task is to analyze the following text from the beginning of a book and perform two tasks:
    1. Write a concise, 2-3 line summary of the book's content.
    2. Generate a list of 5-8 relevant subject tags (keywords) for cataloging.

    Here is the text from the book:
    --- START OF TEXT ---
    {book_text}
    --- END OF TEXT ---

    Please format your response clearly with a "Summary:" section and a "Tags:" section. If the text is insufficient, just state that you cannot generate a summary.
    """
    return prompt

@st.cache_data
def generate_summary_and_tags(prompt):
    """Uses the Groq API to generate a summary and tags."""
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
st.set_page_config(page_title="Book Summarizer", layout="wide")
st.title("📖 Book Summarizer & Tagger")
st.markdown("Select a book from the list to generate an automatic summary and subject tags using AI.")

book_files = get_book_list(OCR_OUTPUT_DIR)
selected_book = st.selectbox("Choose a book to analyze:", options=book_files, index=None, placeholder="Select a book...")

if selected_book:
    if st.button("Generate Summary"):
        with st.spinner(f"Analyzing '{selected_book}'..."):
            try:
                with open(os.path.join(OCR_OUTPUT_DIR, selected_book), 'r', encoding='utf-8') as f:
                    full_text = f.read()
                
                substantive_text = get_first_substantive_text(full_text)
                
                if len(substantive_text) < 200:
                    st.warning("Could not find enough substantive text in the beginning of this book to generate a summary.")
                else:
                    summary_prompt = build_summary_prompt(substantive_text)
                    ai_output = generate_summary_and_tags(summary_prompt)
                    
                    st.markdown("### Analysis Result")
                    st.markdown(ai_output)
                    
                    with st.expander("Show text used for summary"):
                        st.write(substantive_text)

            except Exception as e:
                st.error(f"Could not process the file. Error: {e}")