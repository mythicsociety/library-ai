# D:\library-ai\app\pages\1_Ask_the_Library.py
import os
import sys
import io
import base64
import importlib.util
from pathlib import Path

import streamlit as st
import psycopg2
import google.generativeai as genai
from pgvector.psycopg2 import register_vector

# -------------------- page config FIRST --------------------
st.set_page_config(
    layout="wide",
    page_title="Ask the Library — Mythic Society Digital Library",
    page_icon="📚",
    initial_sidebar_state="expanded",
)

# -------------------- optional PDF libs --------------------
try:
    from pypdf import PdfReader, PdfWriter  # pip install pypdf
except Exception:
    try:
        from PyPDF2 import PdfReader, PdfWriter  # pip install PyPDF2
    except Exception:
        PdfReader = None  # type: ignore
        PdfWriter = None  # type: ignore

# Optional tiny preview: PyMuPDF
try:
    import fitz  # pip install pymupdf
    _HAVE_FITZ = True
except Exception:
    _HAVE_FITZ = False

# -------------------- locate folders --------------------
FILE_PATH = Path(__file__).resolve()
APP_DIR = FILE_PATH.parents[1]
PROJECT_ROOT = APP_DIR.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
LOGO_PATH = ASSETS_DIR / "MythicSocietyLibrary.jpg"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# -------------------- UI helpers --------------------
def _load_ui():
    try:
        from app.ui import inject_base_css, render_topbar, render_sidebar_links  # type: ignore
        return inject_base_css, render_topbar, render_sidebar_links
    except Exception:
        ui_path = APP_DIR / "ui.py"
        spec = importlib.util.spec_from_file_location("ui_fallback", ui_path)
        ui = importlib.util.module_from_spec(spec)  # type: ignore
        assert spec and spec.loader, "ui.py not found"
        spec.loader.exec_module(ui)  # type: ignore
        return ui.inject_base_css, ui.render_topbar, ui.render_sidebar_links

inject_base_css, render_topbar, render_sidebar_links = _load_ui()
inject_base_css()
render_sidebar_links()
render_topbar(LOGO_PATH)  # title & tagline come from ui.py


# -------------------- PDF utils (robust import) --------------------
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
build_pdf_index = PDFU["build_pdf_index"]
find_pdf_for_txt = PDFU["find_pdf_for_txt"]
detect_page_breaks = PDFU["detect_page_breaks"]
locate_phrase_offset = PDFU["locate_phrase_offset"]
estimate_page_for_offset = PDFU["estimate_page_for_offset"]

# -------------------- CONFIG & KEYS --------------------
try:
    GOOGLE_API_KEY = st.secrets["GOOGLE_API_KEY"]
    genai.configure(api_key=GOOGLE_API_KEY)
except (KeyError, FileNotFoundError):
    st.error("Google API key not found. Please add 'GOOGLE_API_KEY' to .streamlit/secrets.toml")
    st.stop()

DB_NAME = os.getenv("POSTGRES_DB", "library_ai")
DB_USER = os.getenv("POSTGRES_USER", "user")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "password")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")

OCR_OUTPUT_DIR = r"D:\MSDLC\MSDLC\docfile\bk\ocr_out\English"

CLIP_INLINE_MAX_MB   = 45
FULL_PDF_DOWNLOAD_MB = 120
PAGE_PREVIEW_WIDTH   = 900

# -------------------- language auto-detect --------------------
def detect_lang_en_or_kn(text: str) -> str:
    if not text:
        return "English"
    kannada = sum(1 for ch in text if 0x0C80 <= ord(ch) <= 0x0CFF)
    latin   = sum(1 for ch in text if ('A' <= ch <= 'Z') or ('a' <= ch <= 'z'))
    if kannada >= 3 and kannada > max(2, latin // 4):
        return "Kannada"
    return "English"

# -------------------- DB connection --------------------
@st.cache_resource
def get_db_connection():
    try:
        conn = psycopg2.connect(
            dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD,
            host=DB_HOST, port=DB_PORT
        )
        conn.autocommit = True
        register_vector(conn)
        return conn
    except psycopg2.OperationalError as e:
        st.error(f"Database connection failed: {e}")
        return None

conn = get_db_connection()
if conn is None:
    st.stop()

# -------------------- query expansion --------------------
def expand_query(user_query: str) -> str:
    try:
        model = genai.GenerativeModel('gemini-1.5-flash-latest')
        prompt = f"""
Analyze the user query. If it is primarily not in English (Kannada/Sanskrit),
list key nouns/concepts and their most likely English equivalents.
If already English, return the original.

User Query: "{user_query}"

Format exactly: "Original Query | English Keywords"
Example: "What is the Dharmarajika Stupa? | Dharmarajika Stupa"
"""
        response = model.generate_content(prompt)
        return user_query + " | " + response.text.split("|")[-1].strip()
    except Exception:
        return user_query

# -------------------- retrieval --------------------
def retrieve_relevant_chunks_from_expanded(expanded_query: str, num_chunks: int = 15):
    try:
        response = genai.embed_content(
            model="models/text-embedding-004",
            content=expanded_query,
            task_type="RETRIEVAL_QUERY",
        )
        query_embedding = response["embedding"]
    except Exception as e:
        st.error(f"Embedding error: {e}")
        return []

    try:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    "SELECT content, source, page FROM documents "
                    "ORDER BY embedding <-> CAST(%s AS vector) LIMIT %s",
                    (query_embedding, num_chunks),
                )
                return cur.fetchall()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                with conn.cursor() as cur2:
                    cur2.execute(
                        "SELECT content, source FROM documents "
                        "ORDER BY embedding <-> CAST(%s AS vector) LIMIT %s",
                        (query_embedding, num_chunks),
                    )
                    return [(c, s, None) for (c, s) in cur2.fetchall()]
    except Exception as e2:
        try:
            conn.rollback()
        except Exception:
            pass
        st.error(f"Vector search SQL error: {e2}")
        return []

# -------------------- answer generation --------------------
def generate_answer(user_query: str, context_rows, desired_lang: str):
    if not context_rows:
        return "I couldn't find any relevant information in the library's indexed documents to answer that question."

    context_text = "\n\n---\n\n".join(
        [f"Source: {source}\nContent: {content}" for content, source, _ in context_rows]
    )

    if desired_lang == "Kannada":
        lang_line = "ಉತ್ತರವನ್ನು ಸಂಪೂರ್ಣವಾಗಿ ಕನ್ನಡದಲ್ಲೇ ನೀಡಿ. ಭಾಷೆಯನ್ನು ಬದಲಾಯಿಸಬೇಡಿ."
    else:
        lang_line = "Answer strictly in English. Do not switch languages or transliterate."

    prompt = f"""You are an expert library assistant. Answer the user's question based *only* on the provided excerpts.

{lang_line}
Cite the source file for each claim you use, like: (Source: English/file_name.txt).
Do not invent citations.

<context>
{context_text}
</context>

<question>
{user_query}
</question>

Provide a well-structured answer strictly based on the context above.
"""
    try:
        model = genai.GenerativeModel("gemini-1.5-pro-latest")
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        st.error(f"An error occurred with the Gemini API: {e}")
        return None

# -------------------- optional language guard --------------------
def ensure_language(text: str, desired_lang: str) -> str:
    if not text:
        return text
    kn_chars = sum(1 for ch in text if 0x0C80 <= ord(ch) <= 0x0CFF)
    if desired_lang == "Kannada" and kn_chars >= 3:
        return text
    if desired_lang == "English" and kn_chars == 0:
        return text
    try:
        model = genai.GenerativeModel("gemini-1.5-flash-latest")
        if desired_lang == "Kannada":
            fix = model.generate_content(
                f"Translate the following answer into natural Kannada, preserving structure, citations, and formatting:\n\n{text}"
            )
        else:
            fix = model.generate_content(
                f"Translate the following answer into natural English, preserving structure, citations, and formatting:\n\n{text}"
            )
        return fix.text or text
    except Exception:
        return text

# -------------------- PDF helpers --------------------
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

# -------------------- build PDF index lazily --------------------
@st.cache_resource(show_spinner=False)
def _cached_pdf_index():
    try:
        return build_pdf_index()
    except NameError:
        try:
            from app.pdf_utils import build_pdf_index as _bpi  # type: ignore
            return _bpi()
        except Exception:
            pu_path = APP_DIR / "pdf_utils.py"
            spec = importlib.util.spec_from_file_location("pdf_utils_reimport", pu_path)
            pu = importlib.util.module_from_spec(spec)  # type: ignore
            assert spec and spec.loader
            spec.loader.exec_module(pu)  # type: ignore
            return pu.build_pdf_index()

def get_pdf_index_lazy():
    if "_pdf_index_ready" not in st.session_state:
        with st.spinner("Indexing PDFs (first time only)..."):
            st.session_state["_pdf_index"] = _cached_pdf_index()
            st.session_state["_pdf_index_ready"] = True
    return st.session_state.get("_pdf_index", {})

# -------------------- UI --------------------
st.markdown("### 📚 Ask the Library")
st.caption("Ask a question in English or Kannada about the library's collection.")

# SINGLE full-width container (no columns)
main = st.container()

with main:
    user_question = st.text_area(
        "What would you like to know?",
        key="query_input",
        height=140,
        placeholder="Type in English or Kannada…"
    )
    ask_clicked = st.button("Ask", type="primary", use_container_width=True)

# compute on click and persist
if ask_clicked and user_question:
    desired_lang = detect_lang_en_or_kn(user_question)
    expanded = expand_query(user_question)
    with main:
        st.write(f"*(Searching for: {expanded})*")
    with st.spinner(f"Searching the library and formulating an answer in {desired_lang}..."):
        rows = retrieve_relevant_chunks_from_expanded(expanded)
        raw_answer = generate_answer(user_question, rows, desired_lang)
        final_answer = ensure_language(raw_answer or "", desired_lang)

    st.session_state["atl_rows"] = rows
    st.session_state["atl_answer"] = final_answer
    st.session_state["atl_lang"] = desired_lang
    st.session_state["atl_expanded"] = expanded

# ---- Answer + Sources (stacked) ----
with main:
    if "atl_answer" in st.session_state:
        st.markdown("### Answer")
        st.markdown(st.session_state["atl_answer"])

    if "atl_rows" in st.session_state and st.session_state["atl_rows"]:
        st.markdown("### Sources & PDF links")
        pdf_index = get_pdf_index_lazy()
        seen = set()

        for idx, (content, source, page_from_db) in enumerate(st.session_state["atl_rows"]):
            if (source, page_from_db, content[:140]) in seen:
                continue
            seen.add((source, page_from_db, content[:140]))

            src_name = Path(source).name
            pdf_path = find_pdf_for_txt(src_name, pdf_index)
            page_num = page_from_db

            # Estimate page via OCR text if DB page missing
            if pdf_path:
                try:
                    raw_text = Path(OCR_OUTPUT_DIR, src_name).read_text(encoding="utf-8", errors="ignore")
                    breaks = detect_page_breaks(raw_text)
                    if not page_num:
                        off = locate_phrase_offset(raw_text, content[:1200])
                        if off is not None:
                            page_num = estimate_page_for_offset(off, breaks)
                except Exception:
                    pass

            st.info(f"**Source:** `{source}`" + (f" — **p.{page_num}**" if page_num else ""))

            with st.expander("Show excerpt", expanded=False):
                st.write(content)

            if pdf_path and pdf_path.exists():
                # Small multi-page clip around the hit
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
                        st.caption(f"Could not render inline clip: {e}. You can still download the clip or full PDF.")

                # Tiny page preview image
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
