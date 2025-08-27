# D:\library-ai\app\Home.py
from __future__ import annotations
import sys
import importlib.util
from pathlib import Path
import streamlit as st

# ---------- Page config MUST be first ----------
st.set_page_config(
    page_title="Mythic Society Digital Library",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",   # show the sidebar on first load
)

# ---------- locate project/app folders ----------
FILE_PATH = Path(__file__).resolve()   # .../app/Home.py
APP_DIR = FILE_PATH.parent             # .../app
PROJECT_ROOT = APP_DIR.parent          # .../library-ai
ASSETS_DIR = PROJECT_ROOT / "assets"
LOGO_PATH = ASSETS_DIR / "MythicSocietyLibrary.jpg"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------- robust import of shared UI (package or file) ----------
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

# ---------- Chrome: CSS, sidebar, top banner (non-sticky, in-flow) ----------
inject_base_css()
render_sidebar_links()            # default: use Streamlit’s built-in multipage nav
render_topbar(logo_path=LOGO_PATH, logo_height_px=112)


# ---------- Main content ----------
st.markdown("## Welcome!")
st.markdown(
    """
<div class="content-card">
  <p>This application provides several tools to explore the library's collection of digitized books.</p>
  <p><strong>Select a tool from the sidebar on the left to get started.</strong></p>

  <h3>Available Tools</h3>
  <ul>
    <li><strong>Ask the Library:</strong> Use a powerful AI to ask questions and get answers with citations directly from the book collection.</li>
    <li><strong>Book Summarizer:</strong> Automatically generate summaries and subject tags for books.</li>
    <li><strong>Entity Explorer:</strong> Extract and link people, places, and organizations from the texts.</li>
    <li><strong>Citation Finder:</strong> Find the exact source of a quote you remember.</li>
  </ul>
</div>
""",
    unsafe_allow_html=True,
)
