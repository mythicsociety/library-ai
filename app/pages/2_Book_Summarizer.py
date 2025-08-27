# D:\library-ai\app\pages\2_Book_Summarizer.py
import os
import re
import sys
import io
import base64
import importlib.util
from pathlib import Path

import streamlit as st
import groq

# -------------------- PAGE CONFIG (first) --------------------
st.set_page_config(
    page_title="Book Summarizer",
    layout="wide",
    initial_sidebar_state="expanded",
)

# -------------------- locate project/app folders --------------------
FILE_PATH = Path(__file__).resolve()              # .../app/pages/2_Book_Summarizer.py
APP_DIR = FILE_PATH.parents[1]                    # .../app
PROJECT_ROOT = APP_DIR.parent                     # .../library-ai
ASSETS_DIR = PROJECT_ROOT / "assets"
LOGO_PATH = ASSETS_DIR / "MythicSocietyLibrary.jpg"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# -------------------- UI (shared) --------------------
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

inject_base_css()
render_sidebar_links()
render_topbar(LOGO_PATH, "The Mythic Society Digital Library AI Assistant")

st.title("📖 Book Summarizer & Tagger")
st.markdown("Select a book to generate a short summary and catalog tags.")

# -------------------- Optional PDF libs (for viewer/clip/preview) --------------------
try:
    from pypdf import PdfReader, PdfWriter  # pip install pypdf
except Exception:
    try:
        from PyPDF2 import PdfReader, PdfWriter  # pip install PyPDF2
    except Exception:
        PdfReader = None  # type: ignore
        PdfWriter = None  # type: ignore

try:
    import fitz  # PyMuPDF  (pip install pymupdf)
    _HAVE_FITZ = True
except Exception:
    _HAVE_FITZ = False

# -------------------- Robust import of PDF utils --------------------
def _load_pdf_utils():
    """
    Bring in the same helpers used by Ask the Library so we can:
    - find the matching PDF for an OCR .txt
    - estimate a page number for an excerpt
    """
    try:
        from app import pdf_utils as pu  # type: ignore
    except Exception:
        pu_path = APP_DIR / "pdf_utils.py"
        spec = importlib.util.spec_from_file_location("pdf_utils_fallback", pu_path)
        pu = importlib.util.module_from_spec(spec)  # type: ignore
        assert spec and spec.loader, "pdf_utils.py not found"
        spec.loader.exec_module(pu)  # type: ignore

    required = [
        "build_pdf_index", "find_pdf_for_txt",
        "detect_page_breaks", "locate_phrase_offset", "estimate_page_for_offset",
    ]
    missing = [name for name in required if not hasattr(pu, name)]
    if missing:
        raise AttributeError(f"pdf_utils.py is missing: {', '.join(missing)}")

    return {
        "build_pdf_index": pu.build_pdf_index,
        "find_pdf_for_txt": pu.find_pdf_for_txt,
        "detect_page_breaks": pu.detect_page_breaks,
        "locate_phrase_offset": pu.locate_phrase_offset,
        "estimate_page_for_offset": pu.estimate_page_for_offset,
    }

PDFU = _load_pdf_utils()
build_pdf_index = PDFU["build_pdf_index"]
find_pdf_for_txt = PDFU["find_pdf_for_txt"]
detect_page_breaks = PDFU["detect_page_breaks"]
locate_phrase_offset = PDFU["locate_phrase_offset"]
estimate_page_for_offset = PDFU["estimate_page_for_offset"]

# -------------------- CONFIGURATION --------------------
OCR_OUTPUT_DIR = r"D:\MSDLC\MSDLC\docfile\bk\ocr_out\English"

# Same viewer limits as Ask the Library
CLIP_INLINE_MAX_MB   = 45
FULL_PDF_DOWNLOAD_MB = 120
PAGE_PREVIEW_WIDTH   = 900

# -------------------- API KEY (Groq) --------------------
try:
    GROQ_API_KEY = st.secrets["GROQ_API_KEY"]
except (KeyError, FileNotFoundError):
    st.error("API key 'GROQ_API_KEY' not found. Please add it to .streamlit/secrets.toml")
    st.stop()

# -------------------- Helpers: OCR selection & text prep --------------------
@st.cache_data
def get_book_list(ocr_dir: str):
    return sorted([f for f in os.listdir(ocr_dir) if f.lower().endswith(".txt")]) if os.path.isdir(ocr_dir) else []

@st.cache_data(show_spinner=False)
def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def preclean_text(text: str) -> str:
    # De-hyphenate line breaks
    text = re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', text)
    # Remove pure page-number lines and repeated short headers
    lines = text.splitlines()
    counts = {}
    for ln in lines:
        normalized = re.sub(r'\s+', ' ', ln.strip().upper())
        if 0 < len(normalized) <= 40:
            counts[normalized] = counts.get(normalized, 0) + 1
    cleaned = []
    for ln in lines:
        s = ln.strip()
        up = re.sub(r'\s+', ' ', s.upper())
        if re.fullmatch(r'\d{1,4}', s):
            continue
        if counts.get(up, 0) >= 3 and len(up) <= 40:
            continue
        cleaned.append(ln)
    text = "\n".join(cleaned)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text

START_PATTERNS = [
    r'\bintroduction\b',
    r'\bforeword\b',
    r'\bprologue\b',
    r'\bchapter\s+(?:\d+|[ivxlcdm]+|one|two|three|i|ii|iii|iv|v|vi|vii|viii|ix|x)\b',
    r'\bbook\s+(?:\d+|[ivxlcdm]+)\b',
    r'\bpart\s+(?:\d+|[ivxlcdm]+)\b',
    r'\bsection\s+(?:\d+|[ivxlcdm]+)\b',
]
TOC_LIKE = [
    r'\bcontents\b',
    r'\blist of illustrations\b',
    r'\blist of plates\b',
    r'\btable of contents\b',
]

def find_after(patterns, text, start=0, window=None):
    flags = re.I
    subset = text[start:start+window] if window else text[start:]
    best = None
    for pat in patterns:
        m = re.search(pat, subset, flags)
        if m:
            idx = start + m.start()
            if best is None or idx < best:
                best = idx
    return best

def guess_main_start_index(text: str, scan_depth: int = 120000, skip_toc: bool = True) -> int:
    scan = text[:scan_depth]
    start = 0
    if skip_toc:
        toc_idx = find_after(TOC_LIKE, scan, 0)
        if toc_idx is not None:
            start = toc_idx + 500
    idx = find_after(START_PATTERNS, scan, start)
    if idx is not None:
        return idx
    para_matches = list(re.finditer(r'(?:\S.{60,}?[\.\!\?]){2,}', scan, re.S))
    if para_matches:
        return para_matches[0].start()
    return 0

def densest_window(text: str, window_chars: int = 3500, search_depth: int = 160000) -> str:
    region = text[:search_depth]
    if len(region) <= window_chars:
        return region
    best_score = -1.0
    best_slice = region[:window_chars]
    step = max(500, window_chars // 4)
    for i in range(0, len(region) - window_chars, step):
        chunk = region[i:i+window_chars]
        letters = sum(c.isalpha() for c in chunk)
        punct = sum(c in ".!?" for c in chunk)
        score = letters + punct * 20
        if score > best_score:
            best_score = score
            best_slice = chunk
    return best_slice

def get_first_substantive_text(text: str, scan_depth: int, target_length: int, skip_toc: bool = True) -> str:
    text_clean = preclean_text(text)
    start_idx = guess_main_start_index(text_clean, scan_depth=scan_depth, skip_toc=skip_toc)
    block = text_clean[start_idx:start_idx + target_length]
    min_needed = max(400, int(target_length * 0.25))
    if len(block) < min_needed or len(re.findall(r'[.!?]', block)) < 3:
        block = densest_window(text_clean, window_chars=target_length, search_depth=max(scan_depth, target_length * 3))
    return block.strip()

def build_summary_prompt(book_text: str) -> str:
    return f"""
You are a helpful library assistant. Using the following excerpt from a book, perform two tasks:

1) Write a concise 2–3 line summary of the book’s content (not just this passage).
2) Generate 5–8 cataloging tags (single- or two-word subjects).

--- START OF TEXT ---
{book_text}
--- END OF TEXT ---

Output format:
Summary:
- ...

Tags:
- tag1
- tag2
- ...
"""

@st.cache_data(show_spinner=False)
def generate_summary_and_tags(prompt: str) -> str:
    try:
        client = groq.Groq(api_key=GROQ_API_KEY)
        chat = client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            model="llama3-8b-8192",
        )
        return chat.choices[0].message.content
    except Exception as e:
        return f"An error occurred with the API call: {e}"

# -------------------- PDF viewer helpers (same as Ask the Library) --------------------
def _mb(nbytes: int) -> float:
    return round(nbytes / (1024 * 1024), 1)

def extract_pdf_window(pdf_path: Path, center_page: int | None, pad: int = 1, cap: int = 6) -> tuple[bytes, int, int]:
    if PdfReader is None or PdfWriter is None:
        raise RuntimeError("Install 'pypdf' (or PyPDF2) to enable inline PDF viewing.")
    reader = PdfReader(str(pdf_path))
    total = len(reader.pages)
    if total == 0:
        raise RuntimeError("Empty PDF.")
    if center_page is None:
        start = 1
        end = min(total, cap)
    else:
        c = max(1, min(total, center_page))
        start = max(1, c - pad)
        end = min(total, c + pad)
        while (end - start + 1) > cap:
            if (end - c) > (c - start):
                end -= 1
            else:
                start += 1
    writer = PdfWriter()
    for i in range(start - 1, end):
        writer.add_page(reader.pages[i])
    buf = io.BytesIO()
    writer.write(buf)
    writer.close()
    return buf.getvalue(), start, end

def show_pdf_inline(pdf_bytes: bytes, page_hint_in_clip: int | None, height: int = 820):
    b64 = base64.b64encode(pdf_bytes).decode("utf-8")
    hashfrag = f"#page={page_hint_in_clip}" if page_hint_in_clip and page_hint_in_clip > 0 else ""
    data_url = f"data:application/pdf;base64,{b64}{hashfrag}"
    st.markdown(
        f'<iframe src="{data_url}" width="100%" height="{height}" style="border:none;"></iframe>',
        unsafe_allow_html=True
    )
    st.markdown(
        f'<div style="margin:.25rem 0 0"><a href="{data_url}" target="_blank" rel="noopener noreferrer">Open viewer in a new tab</a></div>',
        unsafe_allow_html=True
    )

def render_pdf_page_preview(pdf_path: Path, page_num: int, max_width_px: int = PAGE_PREVIEW_WIDTH):
    if not _HAVE_FITZ:
        st.caption("Install `pymupdf` to enable fast inline page previews: `pip install pymupdf`")
        return
    try:
        with fitz.open(pdf_path) as doc:
            page_index = max(0, min(page_num - 1, len(doc) - 1))
            page = doc[page_index]
            zoom = max_width_px / float(page.rect.width)
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img_bytes = pix.tobytes("png")
            st.image(img_bytes, caption=f"Page {page_index+1} preview", use_container_width=True)
    except Exception as e:
        st.caption(f"Preview unavailable: {e}")

@st.cache_resource(show_spinner=False)
def _cached_pdf_index():
    return build_pdf_index()

def get_pdf_index_lazy():
    if "_pdf_index_ready__summarizer" not in st.session_state:
        with st.spinner("Indexing PDFs (first time only)..."):
            st.session_state["_pdf_index__summarizer"] = _cached_pdf_index()
            st.session_state["_pdf_index_ready__summarizer"] = True
    return st.session_state.get("_pdf_index__summarizer", {})

# -------------------- UI Controls --------------------
book_files = get_book_list(OCR_OUTPUT_DIR)
colA, colB, colC = st.columns(3)
with colA:
    selected_book = st.selectbox("Choose a book:", options=book_files, index=None, placeholder="Select a book...")
with colB:
    scan_kb = st.slider("Scan depth (KB searched for anchors)", 20, 300, 120, 10)
with colC:
    target_len = st.slider("Target excerpt length (characters)", 1500, 6000, 3500, 250)

skip_toc = st.checkbox("Skip Table of Contents / Preface if detected", value=True)

# -------------------- Action --------------------
if selected_book and st.button("Generate Summary", type="primary"):
    with st.spinner(f"Analyzing '{selected_book}'..."):
        try:
            # Read RAW OCR (keep it to locate the excerpt later)
            raw_text = read_text(os.path.join(OCR_OUTPUT_DIR, selected_book))

            # Produce excerpt from CLEANED text (as before)
            excerpt = get_first_substantive_text(
                text=raw_text,
                scan_depth=scan_kb * 1000,
                target_length=target_len,
                skip_toc=skip_toc,
            )

            if len(excerpt) < 400:
                st.warning("Still couldn’t find a substantial passage. Try increasing scan depth or target length.")
            else:
                prompt = build_summary_prompt(excerpt)
                out = generate_summary_and_tags(prompt)
                st.markdown("### Analysis Result")
                st.markdown(out)

                with st.expander("Show text used for summary"):
                    st.write(excerpt)

                # -------------------- PDF viewer (like Ask the Library) --------------------
                st.markdown("### Source PDF & Links")
                pdf_index = get_pdf_index_lazy()
                pdf_path = find_pdf_for_txt(selected_book, pdf_index)

                if pdf_path and Path(pdf_path).exists():
                    pdf_path = Path(pdf_path)

                    # Estimate page number where this excerpt appears in RAW OCR
                    page_num = None
                    try:
                        breaks = detect_page_breaks(raw_text)
                        off = locate_phrase_offset(raw_text, excerpt[:1200])  # fuzzy-ish
                        if off is not None:
                            page_num = estimate_page_for_offset(off, breaks)
                    except Exception:
                        pass

                    # 1) Try a small multi-page CLIP around the hit
                    if PdfReader is not None and PdfWriter is not None:
                        try:
                            clip_bytes, start_full, end_full = extract_pdf_window(pdf_path, page_num, pad=1, cap=6)
                            clip_mb = _mb(len(clip_bytes))
                            with st.expander(f"View PDF pages {start_full}–{end_full} (≈{clip_mb} MB)", expanded=False):
                                if clip_mb <= CLIP_INLINE_MAX_MB:
                                    page_in_clip = (page_num - start_full + 1) if page_num else 1
                                    show_pdf_inline(clip_bytes, page_in_clip)
                                else:
                                    st.caption(
                                        f"Clip is {clip_mb} MB, too large to embed safely. "
                                        f"Download the clip below or use the page preview."
                                    )
                            st.download_button(
                                label=f"Download pages {start_full}–{end_full} (≈{clip_mb} MB)",
                                data=clip_bytes,
                                file_name=f"{pdf_path.stem}_p{start_full}-{end_full}.pdf",
                                mime="application/pdf",
                                key="dl_clip_summarizer",
                            )
                        except Exception as e:
                            st.caption(f"Could not render inline clip: {e}. You can still download the clip or full PDF.")

                    # 2) Tiny page preview image (fast)
                    if page_num:
                        render_pdf_page_preview(pdf_path, page_num, max_width_px=PAGE_PREVIEW_WIDTH)

                    # 3) Full PDF download (guard very large files)
                    try:
                        size_bytes = pdf_path.stat().st_size
                        size_mb = _mb(size_bytes)
                        if size_mb <= FULL_PDF_DOWNLOAD_MB:
                            full_bytes = pdf_path.read_bytes()
                            st.download_button(
                                label=f"Download full PDF ({size_mb} MB)",
                                data=full_bytes,
                                file_name=pdf_path.name,
                                mime="application/pdf",
                                key="dl_full_summarizer",
                            )
                        else:
                            st.caption(
                                f"Full PDF is {size_mb} MB — download disabled to avoid browser limits. "
                                f"Use the smaller clip or open from your file system."
                            )
                    except Exception as e:
                        st.caption(f"Unable to prepare full PDF download: {e}")

                    # Path hint (useful for opening in Explorer)
                    st.caption(f"Full file path: {pdf_path}")
                else:
                    st.caption("No matching PDF found for this OCR file.")

        except Exception as e:
            st.error(f"Could not process the file. Error: {e}")
