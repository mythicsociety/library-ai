import streamlit as st

st.set_page_config(
    page_title="Mythic Society Digital Library",
    page_icon="📚",
    layout="centered",
    initial_sidebar_state="expanded"
)

st.title("📚 Welcome to the Mythic Society Digital Library AI Assistant")

st.markdown("""
This application provides several tools to explore the library's collection of digitized books.

**Select a tool from the sidebar on the left to get started.**

### Available Tools:

* **Ask_the_Library:** Use a powerful AI to ask questions and get answers with citations directly from the book collection.
* **Book_Summarizer:**  Automatically generate summaries and subject tags for books.
* **Entity_Explorer:**  Extract and link people, places, and dates from the texts.
* **Citation_Finder:** Find the exact source of a quote you remember.
* **OCR_Corrector:**  Help improve the quality of the OCR text.

This interface allows librarians and researchers to leverage modern AI to make the library's collection more accessible than ever before.
""")