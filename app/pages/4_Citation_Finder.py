# D:\library-ai\app\pages\4_Citation_Finder.py
# Deps (install as needed):
#   pip install pypdf pymupdf rapidfuzz psycopg2-binary pgvector google-generativeai
#   (or PyPDF2 instead of pypdf)

import os
import re
import sys
import io
import base64
import importlib.util
from pathlib import Path
from typing import List, Dict, Optional, Tuple

import streamlit as st

# ---------- PAGE CONFIG FIRST ----------
st.set_page_config(
    page_title="Citation Finder — Mythic Society Digital Library",
    page_icon="🔎",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------- OPTIONAL LIBS ----------
# PDF clipper
try:
    from pypdf import PdfReader, PdfWriter  # pip install pypdf
except Exception:
    try:
        from PyPDF2 import PdfReader, PdfWriter  # pip install PyPDF2
    except Exception:
        PdfReader = None  # type: ignore
        PdfWriter = None  # type: ignore

# Page preview (image)
try:
    import fitz  # PyMuPDF  # pip install pymupdf
    _HAVE_FITZ = True
except Exception:
    _HAVE_FITZ = False

# Fuzzy
try:
    from rapidfuzz import fuzz  # pip install rapidfuzz
    _HAVE_RAPIDFUZZ = True
except Exception:
    _HAVE_RAPIDFUZZ = False

# Semantic (embeddings + pgvector)
try:
    import psycopg2
    from pgvector.psycopg2 import register_vector
    import google.generativeai as genai
    _HAVE_SEMANTIC = True
except Exception:
    _HAVE_SEMANTIC = False

# ---------- locate project/app folders ----------
FILE_PATH = Path(__file__).resolve()              # .../app/pages/4_Citation_Finder.py
APP_DIR = FILE_PATH.parents[1]                    # .../app
PROJECT_ROOT = APP_DIR.parent                     # .../library-ai
ASSETS_DIR = PROJECT_ROOT / "assets"
LOGO_PATH = ASSETS_DIR / "MythicSocietyLibrary.jpg"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------- robust import of shared UI ----------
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

# ---------- PAGE CHROME ----------
inject_base_css()
render_sidebar_links()
render_topbar(LOGO_PATH, "The Mythic Society Digital Library AI Assistant")

st.markdown("### 🔎 Citation Finder")
st.caption("Paste a quote or phrase to find the exact book it came from (exact, fuzzy, or semantic search).")

# ---------- CONFIG ----------
# Your UNC share with OCR .txt files:
OCR_OUTPUT_DIR = r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\ocr_out\English"

# PDF viewer limits (match Ask the Library UX)
CLIP_INLINE_MAX_MB   = 45
FULL_PDF_DOWNLOAD_MB = 120
PAGE_PREVIEW_WIDTH   = 900

# ---------- PDF UTILS (robust import) ----------
def _load_pdf_utils():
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
build_pdf_index          = PDFU["build_pdf_index"]
find_pdf_for_txt         = PDFU["find_pdf_for_txt"]
detect_page_breaks       = PDFU["detect_page_breaks"]
locate_phrase_offset     = PDFU["locate_phrase_offset"]
estimate_page_for_offset = PDFU["estimate_page_for_offset"]

@st.cache_resource(show_spinner=False)
def _cached_pdf_index():
    return build_pdf_index()

def get_pdf_index_lazy():
    if "_pdf_index_ready" not in st.session_state:
        with st.spinner("Indexing PDFs (first time only)..."):
            st.session_state["_pdf_index"] = _cached_pdf_index()
            st.session_state["_pdf_index_ready"] = True
    return st.session_state.get("_pdf_index", {})

# ---------- SEMANTIC DB ----------
DB_NAME = os.getenv("POSTGRES_DB", "library_ai")
DB_USER = os.getenv("POSTGRES_USER", "user")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "password")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")

@st.cache_resource
def get_db_connection():
    if not _HAVE_SEMANTIC:
        return None
    try:
        conn = psycopg2.connect(
            dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
            host=DB_HOST, port=DB_PORT
        )
        conn.autocommit = True
        register_vector(conn)
        return conn
    except Exception:
        return None

conn = get_db_connection()
if _HAVE_SEMANTIC:
    try:
        GOOGLE_API_KEY = st.secrets["GOOGLE_API_KEY"]
        genai.configure(api_key=GOOGLE_API_KEY)
        _SEMANTIC_READY = conn is not None and GOOGLE_API_KEY is not None
    except Exception:
        _SEMANTIC_READY = False
else:
    _SEMANTIC_READY = False

# ---------- OCR LOADER ----------
@st.cache_data
def get_all_file_contents(ocr_dir: str) -> Dict[str, str]:
    """
    Reads and lightly cleans all text files for Exact/Fuzzy search.
    Returns { filename: cleaned_text }
    """
    out: Dict[str, str] = {}
    if not os.path.isdir(ocr_dir):
        return out
    for filename in sorted(os.listdir(ocr_dir)):
        if filename.lower().endswith(".txt"):
            try:
                with open(os.path.join(ocr_dir, filename), 'r', encoding='utf-8', errors='ignore') as f:
                    raw = f.read()
                out[filename] = preclean_text(raw)
            except Exception:
                pass
    return out

def preclean_text(text: str) -> str:
    # De-hyphenate across line breaks
    text = re.sub(r'(\w)-\s*\n\s*(\w)', r'\1\2', text)
    # Remove page numbers / repeated headers
    lines = text.splitlines()
    counts = {}
    for ln in lines:
        norm = re.sub(r'\s+', ' ', ln.strip().upper())
        if 0 < len(norm) <= 40:
            counts[norm] = counts.get(norm, 0) + 1
    kept = []
    for ln in lines:
        s = ln.strip()
        up = re.sub(r'\s+', ' ', s.upper())
        if re.fullmatch(r'\d{1,4}', s):
            continue
        if counts.get(up, 0) >= 3 and len(up) <= 40:
            continue
        kept.append(ln)
    text = "\n".join(kept)
    # Collapse whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text

# ---------- NORMALIZATION ----------
def normalize_quotes(s: str) -> str:
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    s = s.replace("—", "-").replace("–", "-")
    return s

def build_loose_regex(quote: str) -> re.Pattern:
    """
    OCR-tolerant regex:
      - flexible whitespace/newlines
      - optional hyphen+whitespace at wraps
      - curly vs straight quotes/dashes
    """
    q = normalize_quotes(quote.strip())
    pat = re.escape(q)
    pat = pat.replace(r"\ ", r"[\s\u00A0]+")
    pat = pat.replace(r"\-", r"[-‐-–—]?\s*")
    pat = pat.replace(r"\'", r"['’]")
    pat = pat.replace(r'\"', r'["“”]')
    return re.compile(pat, re.IGNORECASE | re.DOTALL)

# ---------- PDF helpers ----------
def _mb(nbytes: int) -> float:
    return round(nbytes / (1024 * 1024), 1)

def extract_pdf_window(pdf_path: Path, center_page: Optional[int], pad: int = 1, cap: int = 6) -> Tuple[bytes, int, int]:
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

def show_pdf_inline(pdf_bytes: bytes, page_hint_in_clip: Optional[int], height: int = 820):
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

# ---------- EXACT SEARCH ----------
def exact_search(all_texts: Dict[str, str], quote: str, max_hits: int = 20):
    regex = build_loose_regex(quote)
    results = []
    for filename, content in all_texts.items():
        for m in regex.finditer(content):
            start, end = m.start(), m.end()
            ctx_start = max(0, start - 180)
            ctx_end = min(len(content), end + 180)
            snippet = content[ctx_start:ctx_end]
            highlighted = snippet[: start - ctx_start] + "**" + content[start:end] + "**" + snippet[end - ctx_start :]
            results.append({"source": filename, "snippet": f"...{highlighted.strip()}...", "page": None})
            if len(results) >= max_hits:
                return results
    return results

# ---------- FUZZY SEARCH ----------
def fuzzy_search(all_texts: Dict[str, str], quote: str, threshold: int = 85,
                 window: int = 500, stride: int = 220, max_hits: int = 20):
    if not _HAVE_RAPIDFUZZ:
        st.warning("RapidFuzz not installed; fuzzy mode unavailable. Try: pip install rapidfuzz")
        return []

    q = normalize_quotes(quote.strip())
    results = []

    for filename, content in all_texts.items():
        best_local = []
        n = len(content)
        i = 0
        while i < n:
            chunk = content[i:i+window]
            if not chunk:
                break
            score = fuzz.partial_ratio(q, chunk)
            if score >= threshold:
                ctx_start = max(0, i - 120)
                ctx_end = min(n, i + window + 120)
                snippet = content[ctx_start:ctx_end]
                highlighted = snippet.replace(chunk, f"**{chunk}**", 1)
                best_local.append((score, {"source": filename, "snippet": f"...{highlighted.strip()}...", "page": None}))
            i += stride

        best_local.sort(key=lambda x: x[0], reverse=True)
        for _, hit in best_local[:2]:
            results.append(hit)
            if len(results) >= max_hits:
                # strip scores, return dicts
                return [h for _, h in results]

    return [h for _, h in results] if results and isinstance(results[0], tuple) else results

# ---------- SEMANTIC SEARCH ----------
def embed_text(text: str) -> Optional[List[float]]:
    try:
        resp = genai.embed_content(
            model="models/text-embedding-004",
            content=text,
            task_type="RETRIEVAL_QUERY",
        )
        return resp["embedding"]
    except Exception as e:
        st.error(f"Embedding error: {e}")
        return None

def semantic_search(quote: str, top_k: int = 20, verify_with_exact=True, all_texts: Optional[Dict[str, str]] = None):
    """
    Retrieves top_k chunks via pgvector then (optionally) verifies using the exact regex
    within either the DB chunk or the OCR text for the same source.
    Handles DBs without a 'page' column by falling back to a 2-column SELECT.
    """
    if not _SEMANTIC_READY:
        st.info("Semantic mode not available (missing DB connection or Google API key). Falling back to fuzzy.")
        return fuzzy_search(all_texts or {}, quote, threshold=88) if all_texts else []

    emb = embed_text(quote)
    if emb is None:
        return []

    rows: List[Tuple[str, str, Optional[int]]] = []
    try:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    "SELECT content, source, page FROM documents "
                    "ORDER BY embedding <-> CAST(%s AS vector) LIMIT %s",
                    (emb, top_k),
                )
                rows = cur.fetchall()
            except Exception:
                # Fallback for DBs without 'page' column
                conn.rollback()
                cur.execute(
                    "SELECT content, source FROM documents "
                    "ORDER BY embedding <-> CAST(%s AS vector) LIMIT %s",
                    (emb, top_k),
                )
                rows = [(c, s, None) for (c, s) in cur.fetchall()]
    except Exception as e:
        st.error(f"Vector search SQL error: {e}")
        return []

    results = []
    ocr_map = all_texts or {}
    rx = build_loose_regex(quote) if verify_with_exact else None

    for content, source, page in rows:
        if verify_with_exact and rx is not None:
            m = rx.search(content)
            if not m:
                # try OCR text (raw file for better page inference downstream)
                raw_path = Path(OCR_OUTPUT_DIR, Path(source).name)
                try:
                    raw_text = raw_path.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    raw_text = ocr_map.get(source, "")
                m = rx.search(raw_text)
                if m:
                    s, e = m.start(), m.end()
                    ctx_s = max(0, s - 180)
                    ctx_e = min(len(raw_text), e + 180)
                    snip = raw_text[ctx_s:ctx_e]
                    highlighted = snip[: s - ctx_s] + "**" + raw_text[s:e] + "**" + snip[e - ctx_s :]
                    results.append({"source": source, "snippet": f"...{highlighted.strip()}...", "page": page})
                    continue

            if m:
                s, e = m.start(), m.end()
                ctx_s = max(0, s - 180)
                ctx_e = min(len(content), e + 180)
                snip = content[ctx_s:ctx_e]
                highlighted = snip[: s - ctx_s] + "**" + content[s:e] + "**" + snip[e - ctx_s :]
                results.append({"source": source, "snippet": f"...{highlighted.strip()}...", "page": page})
            else:
                preview = (content[:260] + "…") if len(content) > 260 else content
                results.append({"source": source, "snippet": preview, "page": page})
        else:
            preview = (content[:260] + "…") if len(content) > 260 else content
            results.append({"source": source, "snippet": preview, "page": page})

    return results

# ---------- UI CONTROLS ----------
all_texts = get_all_file_contents(OCR_OUTPUT_DIR)

col1, col2 = st.columns([5, 3])
with col1:
    user_quote = st.text_area("Enter the quote you want to find:", height=120, placeholder="Paste the quote (English/Kannada)…")
with col2:
    mode = st.radio(
        "Search mode",
        options=["Exact (OCR-tolerant)", "Fuzzy (typos/variants)", "Semantic (meaning)"],
        index=0,
        horizontal=False,
    )
    if mode == "Fuzzy (typos/variants)":
        fuzzy_threshold = st.slider("Fuzzy threshold", 70, 95, 85, 1, help="Higher = stricter match")
    if mode == "Semantic (meaning)":
        top_k = st.slider("Top-K candidates", 5, 50, 20, 1)
        verify_hits = st.checkbox("Verify with exact match inside candidates", value=True)

go = st.button("Search", type="primary", use_container_width=True)

# ---------- RUN SEARCH ----------
if go and user_quote and len(user_quote.strip()) >= 8:
    with st.spinner("Searching…"):
        if mode == "Exact (OCR-tolerant)":
            matches = exact_search(all_texts, user_quote)
        elif mode == "Fuzzy (typos/variants)":
            matches = fuzzy_search(all_texts, user_quote, threshold=fuzzy_threshold)
        else:
            matches = semantic_search(user_quote, top_k=top_k, verify_with_exact=verify_hits, all_texts=all_texts)

    if not matches:
        st.error("No matches found. Try switching modes, lowering the fuzzy threshold, or adding more words.")
    else:
        st.success(f"Found {len(matches)} match(es):")
        pdf_index = get_pdf_index_lazy()

        for idx, hit in enumerate(matches):
            source = hit["source"]
            snippet = hit["snippet"]
            page_num = hit.get("page")

            st.markdown(f"**Source:** `{source}`" + (f" — **p.{page_num}**" if page_num else ""))
            st.markdown(snippet, unsafe_allow_html=True)

            # Resolve PDF path
            pdf_path = find_pdf_for_txt(Path(source).name, pdf_index)
            if pdf_path and pdf_path.exists():
                # If page unknown, estimate from RAW OCR text for better page breaks
                if page_num is None:
                    try:
                        raw_text = Path(OCR_OUTPUT_DIR, Path(source).name).read_text(encoding="utf-8", errors="ignore")
                        breaks = detect_page_breaks(raw_text)
                        # Try to locate the (normalized) quote in raw_text
                        off = None
                        try:
                            q_norm = normalize_quotes(user_quote.strip())
                            off = locate_phrase_offset(raw_text, q_norm)
                        except Exception:
                            pass
                        if off is not None:
                            page_num = estimate_page_for_offset(off, breaks)
                    except Exception:
                        pass

                # ---- PDF clip viewer (like Ask the Library) ----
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
                            key=f"dl_clip_{idx}"
                        )
                    except Exception as e:
                        st.caption(f"Could not render inline clip: {e}. You can still download the full PDF below.")

                if page_num:
                    render_pdf_page_preview(pdf_path, page_num, max_width_px=PAGE_PREVIEW_WIDTH)

                # Full PDF download (guard very large files)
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
                            key=f"dl_full_{idx}"
                        )
                    else:
                        st.caption(
                            f"Full PDF is {size_mb} MB — download disabled to avoid browser limits. "
                            f"Use the smaller clip or open from your file system."
                        )
                except Exception as e:
                    st.caption(f"Unable to prepare full PDF download: {e}")

                st.caption(f"Full file path: {pdf_path}")
            else:
                st.caption("No matching PDF found for this source.")

            st.markdown("---")
elif go and (not user_quote or len(user_quote.strip()) < 8):
    st.warning("Please enter a longer, more specific quote (≥ 8 characters).")
