import streamlit as st
import os
import re

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- HELPER FUNCTIONS ---
@st.cache_data
def get_all_file_contents(ocr_dir):
    """Reads all text files into memory for fast searching."""
    all_texts = {}
    for filename in os.listdir(ocr_dir):
        if filename.endswith(".txt"):
            try:
                with open(os.path.join(ocr_dir, filename), 'r', encoding='utf-8') as f:
                    all_texts[filename] = f.read()
            except Exception:
                pass
    return all_texts

def search_for_quote(quote, all_texts):
    """Searches all texts for an exact (case-insensitive) match."""
    search_quote = quote.strip().lower()
    found_matches = []

    for filename, content in all_texts.items():
        content_lower = content.lower()
        if search_quote in content_lower:
            start_index = content_lower.find(search_quote)

            context_start = max(0, start_index - 150)
            context_end = min(len(content), start_index + len(quote) + 150)
            context_snippet = content[context_start:context_end]

            highlighted_snippet = re.sub(f"({re.escape(quote)})", r"**\1**", context_snippet, flags=re.IGNORECASE)

            found_matches.append({
                "source": filename,
                "snippet": f"...{highlighted_snippet.strip()}..."
            })
    return found_matches

# --- STREAMLIT APP LAYOUT ---
st.set_page_config(page_title="Citation Finder", layout="wide")
st.title("🔎 Citation Finder")
st.markdown("Paste a quote or phrase to find the exact book it came from.")

# Load all text data once and cache it
all_texts = get_all_file_contents(OCR_OUTPUT_DIR)

user_quote = st.text_input("Enter the quote you want to find:", "")

if user_quote:
    if len(user_quote) < 20:
        st.warning("For best results, please enter a longer, more specific phrase.")
    else:
        with st.spinner("Searching the entire library..."):
            matches = search_for_quote(user_quote, all_texts)

            if not matches:
                st.error("No matches found for that quote.")
            else:
                st.success(f"Found {len(matches)} match(es):")
                for match in matches:
                    st.markdown(f"**Source:** `{match['source']}`")
                    st.markdown(match['snippet'], unsafe_allow_html=True)
                    st.markdown("---")