import streamlit as st
import os
import spacy
import requests
import time

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = "D:\\MSDLC\\MSDLC\\docfile\\bk\\ocr_out\\English"

# --- HELPER FUNCTIONS ---
@st.cache_data
def get_book_list(ocr_dir):
    """Gets a list of all available .txt files."""
    return sorted([f for f in os.listdir(ocr_dir) if f.endswith(".txt")])

@st.cache_resource
def load_spacy_model():
    """Loads the spaCy model, caching it so it only loads once per session."""
    print("Loading spaCy NLP model for the first time...")
    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        st.error("spaCy model 'en_core_web_sm' not found. Please run 'python -m spacy download en_core_web_sm' in your terminal.")
        return None

@st.cache_data
def get_wikidata_info(entity_text):
    """Searches Wikidata for an entity and returns its ID and description."""
    url = 'https://www.wikidata.org/w/api.php'
    params = {
        'action': 'wbsearchentities',
        'format': 'json',
        'language': 'en',
        'search': entity_text,
        'limit': 1 # We only want the top result
    }
    try:
        response = requests.get(url, params=params, timeout=5)
        response.raise_for_status() # Will raise an error for bad status codes
        data = response.json()
        if data.get("search"):
            first_result = data["search"][0]
            return first_result.get("id"), first_result.get("description")
    except requests.RequestException as e:
        # Don't show an error in the UI, just return None
        print(f"Wikidata API Error for '{entity_text}': {e}")
        return None, None
    return None, None

# --- STREAMLIT APP LAYOUT ---
st.set_page_config(page_title="Entity Explorer", layout="wide")
st.title("🗺️ Entity Explorer")
st.markdown("Select a book to extract and identify people, places, and organizations from its text.")

nlp = load_spacy_model()

if nlp:
    book_files = get_book_list(OCR_OUTPUT_DIR)
    
    selected_book = st.selectbox(
        "Choose a book to analyze:", 
        options=book_files, 
        index=None, 
        placeholder="Select a book..."
    )

    if selected_book:
        with st.spinner(f"Analyzing '{selected_book}' for entities..."):
            try:
                with open(os.path.join(OCR_OUTPUT_DIR, selected_book), 'r', encoding='utf-8') as f:
                    # Process a larger chunk of text for better results
                    text_to_process = f.read(10000)
                
                doc = nlp(text_to_process)
                
                st.markdown("### Found Entities")
                
                # --- NEW: Filter and organize entities before displaying ---
                entities = {"PERSON": set(), "GPE": set(), "LOC": set(), "ORG": set()}
                valid_labels = ["PERSON", "GPE", "LOC", "ORG"]

                for ent in doc.ents:
                    # Only process valid labels and entities that are long enough to be meaningful
                    if ent.label_ in valid_labels and len(ent.text.strip()) > 2:
                        entities[ent.label_].add(ent.text.strip())

                col1, col2, col3 = st.columns(3)
                
                with col1:
                    st.subheader("👤 People")
                    if entities["PERSON"]:
                        for person in sorted(list(entities["PERSON"])):
                            wid, desc = get_wikidata_info(person)
                            if wid:
                                st.markdown(f"**{person}** ([{wid}](https://www.wikidata.org/wiki/{wid})) - *{desc}*")
                            else:
                                st.markdown(f"**{person}**")
                            time.sleep(0.1) # Be polite to the API
                    else:
                        st.write("No people found.")

                with col2:
                    st.subheader("📍 Places & Locations")
                    places = sorted(list(entities["GPE"].union(entities["LOC"])))
                    if places:
                        for place in places:
                            wid, desc = get_wikidata_info(place)
                            if wid:
                                st.markdown(f"**{place}** ([{wid}](https://www.wikidata.org/wiki/{wid})) - *{desc}*")
                            else:
                                st.markdown(f"**{place}**")
                            time.sleep(0.1)
                    else:
                        st.write("No places found.")
                
                with col3:
                    st.subheader("🏢 Organizations")
                    if entities["ORG"]:
                        for org in sorted(list(entities["ORG"])):
                            wid, desc = get_wikidata_info(org)
                            if wid:
                                st.markdown(f"**{org}** ([{wid}](https://www.wikidata.org/wiki/{wid})) - *{desc}*")
                            else:
                                st.markdown(f"**{org}**")
                            time.sleep(0.1)
                    else:
                        st.write("No organizations found.")

            except Exception as e:
                st.error(f"Could not process the file. Error: {e}")