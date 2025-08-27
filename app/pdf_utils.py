# D:\library-ai\app\pdf_utils.py
from __future__ import annotations
from pathlib import Path
from typing import Pattern
import re

# ---- Configure where your PDFs live (edit to your paths) ----
PDF_DIRS = [
    r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\English",
    # r"D:\MSDLC\MSDLC\docfile\bk\English",
]

__all__ = [
    "build_pdf_index",
    "find_pdf_for_txt",
    "build_pdf_uri",
    "detect_page_breaks",
    "estimate_page_for_offset",
    "build_loose_regex_for_phrase",
    "locate_phrase_offset",
]

# -------------------------------------------------------------
# Indexing
# -------------------------------------------------------------
def build_pdf_index(dirs: list[str] | None = None) -> dict[str, Path]:
    """
    Walk the given dirs (default: PDF_DIRS) and create a stem->Path map.
    Key is lowercased stem (filename w/o extension).
    """
    dirs = dirs or PDF_DIRS
    index: dict[str, Path] = {}
    for d in dirs:
        p = Path(d)
        if not p.is_dir():
            continue
        for pdf in p.rglob("*.pdf"):
            try:
                index[pdf.stem.lower()] = pdf.resolve()
            except Exception:
                pass
    return index


def find_pdf_for_txt(txt_filename: str, index: dict[str, Path]) -> Path | None:
    stem = Path(txt_filename).stem.lower()
    return index.get(stem)


def build_pdf_uri(pdf_path: Path, page: int | None) -> str:
    """
    Build a file:// URI that browsers can open; include #page= if provided.
    Works for local drives and UNC paths.
    """
    try:
        uri = pdf_path.as_uri()
    except ValueError:
        p = str(pdf_path).replace("\\", "/")
        uri = f"file:{p}" if p.startswith("//") else f"file:///{p}"
    if page and page > 0:
        return f"{uri}#page={page}"
    return uri

# -------------------------------------------------------------
# Page inference from OCR’d text
# -------------------------------------------------------------
def detect_page_breaks(raw_text: str) -> list[int]:
    """
    Return character offsets where a new page likely starts:
      - form feed '\f'
      - a line of only digits (e.g., "12")
      - a line like 'Page 12'
    Always includes 0 for the first page start.
    """
    breaks = [0]
    pos = 0
    for line in raw_text.splitlines(True):
        stripped = line.strip()
        if line == "\f":
            breaks.append(pos)
        elif re.fullmatch(r"\d{1,4}", stripped):
            breaks.append(pos)
        elif re.fullmatch(r"(?i)page\s*\d{1,4}", stripped):
            breaks.append(pos)
        pos += len(line)
    return sorted(set(breaks))


def estimate_page_for_offset(offset: int, breaks: list[int]) -> int:
    page = 1
    for i, b in enumerate(breaks):
        if b <= offset:
            page = i + 1
        else:
            break
    return page

# -------------------------------------------------------------
# Fuzzy phrase matching (OCR-tolerant)
# -------------------------------------------------------------
def _normalize_for_regex(s: str) -> str:
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    s = s.replace("—", "-").replace("–", "-")
    return s


def build_loose_regex_for_phrase(phrase: str) -> Pattern:
    """
    Regex that tolerates OCR hiccups:
      - flexible whitespace
      - optional hyphen+wrap removal
      - smart quotes/dashes
    """
    s = _normalize_for_regex(phrase.strip())
    pat = re.escape(s)
    pat = pat.replace(r"\ ", r"\s+")
    pat = pat.replace(r"\-", r"[-‐-–—]?\s*")
    pat = pat.replace(r"\'", r"['’]")
    pat = pat.replace(r'\"', r'["“”]')
    return re.compile(pat, re.IGNORECASE | re.DOTALL)


def locate_phrase_offset(raw_text: str, phrase: str) -> int | None:
    """
    Find the first offset of 'phrase' in raw_text (OCR’d), using the loose regex.
    Falls back to first ~8 words if needed.
    """
    rx = build_loose_regex_for_phrase(phrase)
    m = rx.search(raw_text)
    if m:
        return m.start()

    words = re.findall(r"\w[\w\-’']*", phrase)
    if len(words) >= 8:
        sub = " ".join(words[:8])
        rx2 = build_loose_regex_for_phrase(sub)
        m2 = rx2.search(raw_text)
        if m2:
            return m2.start()
    return None
