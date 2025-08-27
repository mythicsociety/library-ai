# D:\library-ai\app\pages\3_Entity_Explorer.py
import os
import re
import time
import sys
import importlib.util
from pathlib import Path

import requests
import spacy
import streamlit as st

# ---------- locate project/app folders ----------
FILE_PATH = Path(__file__).resolve()              # .../app/pages/3_Entity_Explorer.py
APP_DIR = FILE_PATH.parents[1]                    # .../app
PROJECT_ROOT = APP_DIR.parent                     # .../library-ai
ASSETS_DIR = PROJECT_ROOT / "assets"
LOGO_PATH = ASSETS_DIR / "MythicSocietyLibrary.jpg"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

def _load_ui():
    try:
        from app.ui import inject_base_css, render_topbar, render_sidebar_links  # type: ignore
        return inject_base_css, render_topbar, render_sidebar_links
    except Exception:
        ui_path = APP_DIR / "ui.py"
        if not ui_path.exists():
            st.error(f"UI helper not found at: {ui_path}")
            st.stop()
        spec = importlib.util.spec_from_file_location("ui_fallback", ui_path)
        ui = importlib.util.module_from_spec(spec)  # type: ignore
        assert spec and spec.loader
        spec.loader.exec_module(ui)  # type: ignore
        return ui.inject_base_css, ui.render_topbar, ui.render_sidebar_links

inject_base_css, render_topbar, render_sidebar_links = _load_ui()
# ------------------------------------------------------------------------------

st.set_page_config(page_title="Entity Explorer", layout="wide", initial_sidebar_state="expanded")

# Shared UI
inject_base_css()
render_sidebar_links()
render_topbar(LOGO_PATH, "The Mythic Society Digital Library AI Assistant")

# --- CONFIGURATION ---
OCR_OUTPUT_DIR = r"D:\MSDLC\MSDLC\docfile\bk\ocr_out\English"

# Polite Wikidata usage
WIKIDATA_URL = "https://www.wikidata.org/w/api.php"
# Replace the email with a real contact for production
WIKIDATA_HEADERS = {
    "User-Agent": "MythicSocietyLibrary/1.0 (contact: contact@example.com)"
}
MIN_DELAY = 0.30    # seconds between requests
MAX_LOOKUPS = 80    # total lookups per run (across all entities)

# --- OCR CLEANUP ---
def preclean_text(text: str) -> str:
    """
    Clean common OCR artifacts:
    - dehyphenate line wraps: 'exam-\nple' -> 'example'
    - drop standalone page-number lines
    - drop repeated short headers/footers across pages
    - collapse whitespace
    """
    # De-hyphenate line breaks
    text = re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', text)
    lines = text.splitlines()
    # Count short, repeated lines (likely headers/footers)
    counts = {}
    for ln in lines:
        norm = re.sub(r'\s+', ' ', ln.strip().upper())
        if 0 < len(norm) <= 40:
            counts[norm] = counts.get(norm, 0) + 1
    cleaned = []
    for ln in lines:
        s = ln.strip()
        up = re.sub(r'\s+', ' ', s.upper())
        if re.fullmatch(r'\d{1,4}', s):
            continue  # page numbers
        if counts.get(up, 0) >= 3 and len(up) <= 40:
            continue  # repeated header/footer
        cleaned.append(ln)
    text = "\n".join(cleaned)
    # Collapse whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text

@st.cache_data
def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

@st.cache_data
def get_book_list(ocr_dir):
    """Gets a list of all available .txt files."""
    return sorted([f for f in os.listdir(ocr_dir) if f.lower().endswith(".txt")]) if os.path.isdir(ocr_dir) else []

@st.cache_resource
def load_spacy_model():
    """Loads the spaCy model, caching it so it only loads once per session."""
    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        st.error("spaCy model 'en_core_web_sm' not found. Run:  python -m spacy download en_core_web_sm")
        return None

ROMAN = re.compile(r"^(?=[MDCLXVI])M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})\.?$", re.I)
BAD_TOKENS = re.compile(r"\b(ed|vol|chap(?:ter)?|section|preface|foreword|introduction|ibid|contents)\b", re.I)

def clean_candidate(text: str) -> str | None:
    """Drop OCR junk and generic section tokens before calling Wikidata."""
    t = re.sub(r"\s+", " ", text).strip()
    if len(t) < 3 or len(t) > 60:
        return None
    alpha = sum(c.isalpha() for c in t)
    if alpha / max(1, len(t)) < 0.6:      # too much punctuation/garbage
        return None
    if BAD_TOKENS.search(t):
        return None
    if ROMAN.match(t):
        return None
    if re.match(r"^\d", t):               # starts with a number (e.g. "2nd ed")
        return None
    return t

# Session-scoped rate limiting
def _respect_rate_limits():
    last = st.session_state.get("wd_last_ts", 0.0)
    now = time.time()
    wait = MIN_DELAY - (now - last)
    if wait > 0:
        time.sleep(wait)
    st.session_state["wd_last_ts"] = time.time()

def _can_lookup_more() -> bool:
    count = st.session_state.get("wd_lookups", 0)
    return count < MAX_LOOKUPS and not st.session_state.get("wikidata_blocked", False)

def _bump_lookup():
    st.session_state["wd_lookups"] = st.session_state.get("wd_lookups", 0) + 1

@st.cache_data(show_spinner=False)
def get_wikidata_info(entity_text: str) -> tuple[str | None, str | None]:
    """
    Search Wikidata for an entity and return (id, description).
    Cached by entity_text; we still apply the polite headers on each call.
    """
    if st.session_state.get("wikidata_blocked", False):
        return None, None

    params = {
        "action": "wbsearchentities",
        "format": "json",
        "language": "en",
        "search": entity_text,
        "limit": 1,
    }
    try:
        _respect_rate_limits()
        resp = requests.get(WIKIDATA_URL, params=params, headers=WIKIDATA_HEADERS, timeout=8)
        if resp.status_code == 403:
            # Stop spamming if blocked/rate-limited
            st.session_state["wikidata_blocked"] = True
            return None, None
        resp.raise_for_status()
        data = resp.json()
        if data.get("search"):
            top = data["search"][0]
            return top.get("id"), top.get("description")
    except requests.RequestException:
        return None, None
    return None, None

# --- UI ---
st.title("🗺️ Entity Explorer")
st.markdown("Select a book to extract and identify people, places, and organizations from its text.")

nlp = load_spacy_model()
if not nlp:
    st.stop()

book_files = get_book_list(OCR_OUTPUT_DIR)
selected_book = st.selectbox("Choose a book to analyze:", options=book_files, index=None, placeholder="Select a book...")

# Optional user tuning
colA, colB = st.columns(2)
with colA:
    MAX_LOOKUPS = st.number_input("Max Wikidata lookups this run", value=MAX_LOOKUPS, min_value=10, max_value=300, step=10)
with colB:
    MIN_DELAY = st.number_input("Delay between lookups (seconds)", value=float(MIN_DELAY), min_value=0.1, max_value=2.0, step=0.1, format="%.1f")

# Reset counters per run of this page
st.session_state["wd_lookups"] = 0
st.session_state["wikidata_blocked"] = False

if selected_book:
    with st.spinner(f"Analyzing '{selected_book}' for entities..."):
        try:
            full_text = read_text(os.path.join(OCR_OUTPUT_DIR, selected_book))
            cleaned = preclean_text(full_text)
            text_to_process = cleaned[:16000]  # a bit more context after cleaning
        except Exception as e:
            st.error(f"Could not read file: {e}")
            st.stop()

        doc = nlp(text_to_process)

        # Collect entities
        entities = {"PERSON": set(), "GPE": set(), "LOC": set(), "ORG": set()}
        valid = set(entities.keys())

        for ent in doc.ents:
            if ent.label_ in valid:
                t = clean_candidate(ent.text)
                if t:
                    entities[ent.label_].add(t)

        col1, col2, col3 = st.columns(3)

        def show_bucket(title, items):
            st.subheader(title)
            if not items:
                st.write("No items found.")
                return
            for item in sorted(items):
                if not _can_lookup_more():
                    st.markdown(f"**{item}**")
                    continue
                _bump_lookup()
                wid, desc = get_wikidata_info(item)
                if wid:
                    st.markdown(f"**{item}** ([{wid}](https://www.wikidata.org/wiki/{wid}))" + (f" — *{desc}*" if desc else ""))
                else:
                    st.markdown(f"**{item}**")

        with col1:
            show_bucket("👤 People", entities["PERSON"])
        with col2:
            places = sorted(entities["GPE"].union(entities["LOC"]))
            show_bucket("📍 Places & Locations", places)
        with col3:
            show_bucket("🏢 Organizations", entities["ORG"])

        # Notices
        if st.session_state.get("wikidata_blocked", False):
            st.info("Wikidata enrichment temporarily blocked (HTTP 403). Results are still shown without enrichment.")
        elif st.session_state.get("wd_lookups", 0) >= MAX_LOOKUPS:
            st.info("Reached the maximum number of Wikidata lookups for this run. Increase the limit if needed.")
