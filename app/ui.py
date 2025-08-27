# D:\library-ai\app\ui.py
from __future__ import annotations
from pathlib import Path
import base64
import streamlit as st


def _img_b64(path: Path) -> str | None:
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None


def inject_base_css():
    st.markdown(
        """
        <style>
          :root {
            /* Streamlit header height (kept so the sidebar toggle works) */
            --st-header-h: 3.25rem;
          }

          /* App background */
          .stApp { background-color: #f0f2f6; }

          /* Let sticky elements work inside Streamlit's layout */
          [data-testid="stAppViewContainer"] .main { overflow: visible !important; }
          [data-testid="stAppViewContainer"] .main .block-container {
            overflow: visible !important;
            padding-top: 0.75rem !important;
          }

          /* Keep Streamlit's header on top of the sticky banner */
          header[data-testid="stHeader"] { z-index: 10000 !important; }

          /* --- Sticky Top Banner --- */
          .topbar {
            position: sticky !important;
            top: var(--st-header-h) !important;   /* sit right under the Streamlit header */
            z-index: 900 !important;

            display: flex; align-items: center; gap: 16px;
            padding: 16px 20px;
            background: linear-gradient(90deg, #eef2ff, #e0e7ff);
            border-radius: 12px;
            margin-bottom: 16px;
            box-shadow: 0 4px 10px rgba(30, 58, 138, 0.12);
          }
          .topbar .logo {
            height: 96px; width: auto; border-radius: 8px; object-fit: contain;
          }
          .topbar .titles { display:flex; flex-direction:column; gap:6px; }

          /* Largest text in the UI */
          .topbar .title {
            font-size: clamp(2.2rem, 3.5vw, 3.1rem);
            line-height: 1.15; color: #0f172a;
            font-weight: 800; margin: 0; letter-spacing: .2px;
          }
          .topbar .tagline {
            font-size: 1.05rem; color: #334155; margin: 0; font-weight: 600;
          }

          /* Content card utility */
          .content-card {
            padding: 1rem 1.25rem; background: #ffffff; border-radius: 12px;
            box-shadow: 0 1px 2px rgba(0,0,0,0.06);
          }

          /* Inputs: text & textarea */
          [data-testid="stTextInput"] input,
          [data-testid="stTextArea"] textarea {
            background: #fffdf5;
            border: 2px solid #c7d2fe;
            border-radius: 12px;
            padding: 0.9rem 1rem;
            font-size: 1.05rem;
            line-height: 1.4;
            box-shadow: 0 2px 6px rgba(99,102,241,.12);
          }
          [data-testid="stTextArea"] textarea {
            min-height: 120px; resize: vertical;
          }
          [data-testid="stTextInput"] label,
          [data-testid="stTextArea"] label {
            font-weight: 700; color: #1e293b;
          }

          @media (max-width: 768px) {
            .topbar .logo { height: 84px; }
            .topbar .title { font-size: clamp(1.6rem, 4.5vw + 0.6rem, 2.2rem); }
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_topbar(
    logo_path: Path,
    title: str = "Mythic Society Digital Library AI Assistant",
    tagline: str = "Digitally conserving the Mythic Society Library's Incredible Book Collection",
    logo_height_px: int = 96,
):
    """Sticky banner under the Streamlit header."""
    b64 = _img_b64(logo_path)
    logo_html = (
        f'<img class="logo" style="height:{logo_height_px}px" '
        f'src="data:image/jpeg;base64,{b64}" alt="Logo"/>' if b64 else ""
    )
    st.markdown(
        f"""
        <div class="topbar">
          {logo_html}
          <div class="titles">
            <div class="title">{title}</div>
            <div class="tagline">{tagline}</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_links(use_custom: bool = False):
    st.sidebar.markdown(
        "<div style='height:1px;border-bottom:1px solid #e5e7eb;margin:12px 0;'></div>",
        unsafe_allow_html=True,
    )
    if not use_custom:
        return
    try:
        st.sidebar.page_link("app/Home.py", label="Home", icon="🏠")
        st.sidebar.page_link("app/pages/1_Ask_the_Library.py", label="Ask the Library", icon="💬")
        st.sidebar.page_link("app/pages/2_Book_Summarizer.py", label="Book Summarizer", icon="📝")
        st.sidebar.page_link("app/pages/3_Entity_Explorer.py", label="Entity Explorer", icon="🧭")
        st.sidebar.page_link("app/pages/4_Citation_Finder.py", label="Citation Finder", icon="🔎")
    except Exception:
        st.sidebar.markdown("**Home**")
        st.sidebar.markdown("Ask the Library")
        st.sidebar.markdown("Book Summarizer")
        st.sidebar.markdown("Entity Explorer")
        st.sidebar.markdown("Citation Finder")
