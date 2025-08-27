library-ai/
├─ app/
│ ├─ Home.py
│ ├─ ui.py
│ ├─ pdf_utils.py # referenced by pages; must expose specific helpers
│ └─ pages/
│ ├─ 1_Ask_the_Library.py # final working version (single full-width column)
│ ├─ 2_Book_Summarizer.py # now includes PDF viewer & shared UI
│ └─ 4_Citation_Finder.py # exact/fuzzy/semantic, PDF viewer, OCR-tolerant
├─ assets/
│ └─ MythicSocietyLibrary.jpg
└─ .streamlit/
└─ secrets.toml # API keys


---

## 2) Environment & dependencies

### Python packages

Add these (pin versions as desired):



streamlit
psycopg2-binary
pgvector
google-generativeai
groq
pypdf # or PyPDF2 as a fallback
pymupdf # a.k.a. PyMuPDF (for fast page previews)
rapidfuzz # for fuzzy search in Citation Finder


> If `pymupdf` install fails on Windows, install a matching wheel; Linux may require dev libraries.

### Secrets (`.streamlit/secrets.toml`)

```toml
GOOGLE_API_KEY = "YOUR_GOOGLE_API_KEY"
GROQ_API_KEY   = "YOUR_GROQ_API_KEY"

3) Shared UI (app/ui.py)

We keep Streamlit’s own header so the built-in sidebar toggle is always available.

The banner (topbar) is currently non-sticky by design (we paused this after layout issues). It’s styled to be the largest text in the UI and sits at the top of the main page content.

Inputs (text/textarea) have a warm tint + subtle shadow.

render_sidebar_links(...) is optional because Streamlit’s native multipage nav already works well.

Known issue (parked): sticky banner attempts conflicted with Streamlit’s header & overflow scoping. We’ll revisit later.

4) Home page (app/Home.py)

st.set_page_config is called first (wide layout, sidebar expanded).

Loads inject_base_css, render_topbar, and render_sidebar_links robustly whether app is a package or just a folder.

Renders the banner (non-sticky), then a welcome card.

5) Ask the Library (app/pages/1_Ask_the_Library.py)

Status: Working.

Key behavior

Full-width, single container (no side column). Chat box, then Answer and Sources & PDF links stacked underneath.

Query expansion (Gemini “flash”) to add English keywords for non-English queries (Kannada/Sanskrit).

Embeddings (text-embedding-004) + pgvector ANN search against documents.embedding.

Answer generation (Gemini “pro”) constrained to the retrieved context.

Language guard (optional) to keep the answer strictly in Kannada or English.

PDF viewer UX:

multi-page clip around the hit (pypdf/PyPDF2) with safety size caps.

“Open in new tab” data URL fallback.

image preview of the hit page (pymupdf) regardless of clip size.

full PDF download gated by a size limit.

Page number estimation (when the DB lacks a page):

Use OCR text from the .txt source, detect page breaks (from pdf_utils), locate the phrase offset, estimate page.

DB & query notes

If the DB table has page:

SELECT content, source, page FROM documents
ORDER BY embedding <-> CAST(:query_embedding AS vector) LIMIT :k;


If the DB does not have page, code falls back to:

SELECT content, source FROM documents
ORDER BY embedding <-> CAST(:query_embedding AS vector) LIMIT :k;


…and then estimates page via OCR text.

Paths

Current default in this page:

OCR_OUTPUT_DIR = r"D:\MSDLC\MSDLC\docfile\bk\ocr_out\English"


If needed, switch to the network share variant shown below in §8.

6) Book Summarizer (app/pages/2_Book_Summarizer.py)

Status: Working. Now includes the same PDF viewer UX as Ask the Library.

Flow

User picks a .txt OCR file from OCR_OUTPUT_DIR.

We pre-clean the OCR (de-hyphenate, remove repeated headers/footers, collapse whitespace).

Heuristically jump past ToC/preface to pick a substantive excerpt (or fallback to densest window).

Send the excerpt to Groq (llama3-8b-8192) to produce:

a 2–3 line summary

5–8 tags

Show “Analysis Result” and the exact excerpt used (expandable).

Resolve the matching PDF and show:

multi-page clip

page preview (image)

full PDF download (size-capped)

Uses the same pdf_utils helpers & limits (CLIP_INLINE_MAX_MB, FULL_PDF_DOWNLOAD_MB, PAGE_PREVIEW_WIDTH).

7) Citation Finder (app/pages/4_Citation_Finder.py)

Status: Working. Adds three modes with shared PDF viewer:

Exact (OCR-tolerant)

Regex tolerant to whitespace/newlines, hyphen wraps, curly/straight quotes/dashes.

Fuzzy (typos/variants)

Requires rapidfuzz. Scans windows with partial_ratio.

Adjustable threshold; returns top few per file.

Semantic (meaning)

Requires pgvector DB + Google embeddings.

Gets top-K candidates by similarity; optional exact-regex verification inside the candidate chunk or the OCR text for that source.

If DB lacks page, we estimate it using OCR page breaks + phrase offset (same technique as Ask the Library).

PDF viewer: identical to Ask the Library (clip + preview + download).

OCR path: uses the network share by default:

OCR_OUTPUT_DIR = r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\ocr_out\English"


Ensure the Streamlit process can read this UNC path (Windows auth / Linux CIFS mount).

Dependencies:

rapidfuzz for fuzzy mode (gracefully disabled if not installed)

pymupdf and pypdf/PyPDF2 for the viewer

psycopg2, pgvector, google-generativeai for semantic mode

8) Paths & access
OCR .txt directory

Ask the Library currently set to:

D:\MSDLC\MSDLC\docfile\bk\ocr_out\English


Citation Finder uses the UNC network share:

\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\ocr_out\English


Align these paths as needed. For Windows, run Streamlit under a user with access to the share.
For Linux, mount the share (e.g., cifs) at a local path and use that path.

PDFs

pdf_utils.build_pdf_index() provides a mapping from OCR .txt filenames to the corresponding PDF path on disk. Make sure it indexes the correct PDF roots.

9) pdf_utils.py contract (must exist)

These functions are used throughout:

build_pdf_index() -> dict[str, Path]
Returns a map from txt_filename → pdf_path.

find_pdf_for_txt(txt_name: str, pdf_index: dict) -> Optional[Path]
Return the best PDF path for a given OCR .txt name.

detect_page_breaks(ocr_text: str) -> list[int]
Given raw OCR text (joined pages), return offsets for page boundaries.

locate_phrase_offset(ocr_text: str, needle: str) -> Optional[int]
Robust locate of a phrase inside text (can normalize whitespace & punctuation).

estimate_page_for_offset(offset: int, breaks: list[int]) -> int
Convert a byte/char offset to a 1-based page number using the page break indices.

These are critical for page estimation and the PDF viewer experience.

10) Database
Table schema (two variants)

Variant A — with page column (preferred)

CREATE TABLE IF NOT EXISTS documents (
  id         BIGSERIAL PRIMARY KEY,
  content    TEXT NOT NULL,
  source     TEXT NOT NULL,
  page       INT,
  embedding  VECTOR(768) NOT NULL  -- or size for your embedding model
);

CREATE INDEX IF NOT EXISTS idx_documents_embedding
  ON documents USING ivfflat (embedding vector_l2_ops)
  WITH (lists = 100);

CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source);


Variant B — without page column (legacy)

CREATE TABLE IF NOT EXISTS documents (
  id         BIGSERIAL PRIMARY KEY,
  content    TEXT NOT NULL,
  source     TEXT NOT NULL,
  embedding  VECTOR(768) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_embedding
  ON documents USING ivfflat (embedding vector_l2_ops)
  WITH (lists = 100);

CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source);


The code in Ask the Library already falls back to the SELECT content, source form when page is missing.
The Citation Finder version we ship also handles missing page gracefully in semantic mode.

11) UX details & limits

Clip size limits:

Inlined clip (iframe) max ≈ 45 MB

Full PDF download allowed up to 120 MB

Preview: shows a single page image (fast), independent of clip size.

Answer and Sources always render below the chat box (single full-width container).

Banner: non-sticky (parked); still renders first on each page and is the largest text element.

12) Known issues / parked items

Sticky banner: Attempts using position: sticky / fixed clashed with Streamlit’s header & content overflow scoping (the header contains the sidebar toggle and must stay on top; the main container’s overflow breaks sticky scoping).
Decision: keep a regular banner for now. Revisit later with a minimal, app-wide solution (CSS variables + spacer + header z-index choreography).

Path consistency: Align OCR_OUTPUT_DIR across pages (local D:\… vs UNC \\192.168.0.106\…) based on your deployment.

13) How to run
cd path/to/library-ai
streamlit run app/Home.py


Sidebar is expanded on load.

Use the built-in sidebar nav to switch between tools.

14) Git: commit & tag
git add -A
git commit -m "Checkpoint: Ask the Library fixed (stacked layout + PDF viewer), Book Summarizer PDF viewer added, Citation Finder exact/fuzzy/semantic + PDF viewer, UI polished"
git tag -a v0.7.0-2025-08-27 -m "Stable checkpoint 2025-08-27"
git push origin main --tags


(Adjust branch/tag as needed.)

15) Quick checklist

 ui.py loads and banner renders (non-sticky)

 1_Ask_the_Library.py → single full-width container; Answer & Sources underneath

 2_Book_Summarizer.py → uses PDF viewer & shared UI

 4_Citation_Finder.py → exact / fuzzy / semantic modes + PDF viewer

 pdf_utils.py exposes required helpers

 DB either has page or code falls back & estimates page via OCR

 Paths (OCR_OUTPUT_DIR) reachable from the running host

 Secrets present (GOOGLE_API_KEY, GROQ_API_KEY)

 Optional libs present (pymupdf, pypdf/PyPDF2, rapidfuzz)

16) Next steps (optional)

Revisit sticky banner with a scoped, header-aware solution:

Keep Streamlit header visible (for toggle), install a fixed banner wrapper beneath it, introduce a spacer div to offset content, and set padding-top for the sidebar to avoid overlap.

Align OCR_OUTPUT_DIR globally via a single config module or st.secrets.

Add caching to semantic searches where helpful.

Add Kannada UI labels (if desired).