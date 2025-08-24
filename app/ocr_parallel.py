#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
CPU-based Parallel OCR using Tesseract. (Multi-OCR-Worker Version)

- Uses Tesseract OCR engine for robust CPU performance.
- Full CPU parallelism: across PDFs (rendering), across OCR, and across pages.
- Optional preprocessing: grayscale/binarize (+ deskew in "clean")
- Skips pages with an existing text layer.
- Resumable: if sidecar exists (unless --force).
- Output mirrors input tree; page breaks are "\f".
"""

import os, io, sys, time, argparse, traceback
import multiprocessing as mp
from multiprocessing import Queue
from queue import Empty
from pathlib import Path
import concurrent.futures as cf

import fitz  # PyMuPDF
from PIL import Image
import numpy as np
from tqdm import tqdm
import pytesseract

# ---- Preprocessing (OpenCV) ----
import cv2

# ---- Config ----
LANG_MAP = {
    "english": "eng",
    "kannada": "kan",
    "sanskrit": "san",
}

# --------------------------
# Helpers
# --------------------------

def detect_lang_from_path(pdf_path: Path) -> str:
    """Infer OCR language from the first parent directory name."""
    for p in pdf_path.parents:
        name = p.name.strip().lower()
        if name in LANG_MAP:
            return LANG_MAP[name]
    return "eng"

def has_text_layer(page) -> bool:
    try:
        txt = page.get_text("text")
        return bool(txt and txt.strip())
    except Exception:
        return False

def render_page_to_image_bytes(page, dpi=300) -> tuple:
    """Renders a PDF page to raw pixel data and dimensions."""
    mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    return pix.samples, pix.width, pix.height

def page_break_join(pages_text):
    return ("\n\n\f\n\n").join(pages_text)

def preprocess_image(
    img: Image.Image,
    preprocess: str = "none",
    denoise: str = "none",
    contrast: str = "normal",
) -> Image.Image:
    """Performs cleanup on a PIL Image and returns a PIL Image."""
    if preprocess == "none" and denoise == "none" and contrast == "normal":
        return img
        
    bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    if denoise == "light":
        gray = cv2.fastNlMeansDenoising(gray, None, 7, 7, 21)
    elif denoise == "strong":
        gray = cv2.fastNlMeansDenoising(gray, None, 15, 7, 21)
    
    proc = gray
    if preprocess == "fast":
        _, proc = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    elif preprocess == "clean":
        inv = cv2.bitwise_not(gray)
        _, th = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        coords = cv2.findNonZero(th)
        if coords is not None:
            rect = cv2.minAreaRect(coords)
            angle = rect[-1]
            angle = -(90 + angle) if angle < -45 else -angle
            (h, w) = gray.shape[:2]
            M = cv2.getRotationMatrix2D((w // 2, h // 2), angle, 1.0)
            deskewed_gray = cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            _, proc = cv2.threshold(deskewed_gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        else:
            _, proc = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    
    if contrast == "boost":
        proc = cv2.normalize(proc, None, alpha=0, beta=255, norm_type=cv2.NORM_MINMAX)

    return Image.fromarray(proc)

# --------------------------
# Worker processes
# --------------------------

def render_worker(worker_id, jobs, ocr_q: Queue, write_q: Queue, dpi: int):
    for pdf_id, pdf_path, sidecar in jobs:
        try:
            lang_hint = detect_lang_from_path(pdf_path)
            doc = fitz.open(pdf_path)
            page_count = doc.page_count
            write_q.put({
                "type": "pdf_meta", "pdf_id": pdf_id, "pdf_path": str(pdf_path),
                "sidecar": str(sidecar), "page_count": page_count
            })
            for i in range(page_count):
                page = doc.load_page(i)
                if has_text_layer(page):
                    text = page.get_text("text") or ""
                    write_q.put({
                        "type": "ocr_result", "pdf_id": pdf_id, "page_no": i + 1, "text": text
                    })
                else:
                    samples, width, height = render_page_to_image_bytes(page, dpi=dpi)
                    ocr_q.put({
                        "type": "page", "pdf_id": pdf_id, "page_no": i + 1,
                        "samples": samples, "width": width, "height": height,
                        "lang_hint": lang_hint
                    })
            doc.close()
        except Exception as e:
            write_q.put({
                "type": "pdf_error", "pdf_id": pdf_id, "pdf_path": str(pdf_path),
                "error": f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            })
    # Signal that this renderer is done
    ocr_q.put({"type": "renderer_done", "worker_id": worker_id})

def ocr_cpu_worker(worker_id, ocr_q: Queue, write_q: Queue, page_workers: int,
                   preprocess: str, denoise: str, contrast: str, tess_config: str):
    
    renderers_alive = None
    done_renderers = set()

    def do_ocr(page_item):
        try:
            img = Image.frombytes("RGB", (page_item["width"], page_item["height"]), page_item["samples"])
            lang = page_item.get("lang_hint", "eng")
            
            if lang in ["kan", "san"]:
                lang = f"eng+{lang}"

            processed_img = preprocess_image(img, preprocess, denoise, contrast)
            text = pytesseract.image_to_string(processed_img, lang=lang, config=tess_config)
            
            write_q.put({
                "type": "ocr_result", "pdf_id": page_item["pdf_id"],
                "page_no": page_item["page_no"], "text": text
            })
        except Exception:
            write_q.put({
                "type": "ocr_result", "pdf_id": page_item["pdf_id"],
                "page_no": page_item["page_no"], "text": ""
            })

    # Use a ThreadPoolExecutor for intra-process parallelism
    with cf.ThreadPoolExecutor(max_workers=page_workers) as executor:
        while True:
            # This logic lets OCR workers exit when all renderers are done and the queue is empty
            if renderers_alive is not None and len(done_renderers) >= renderers_alive:
                if ocr_q.empty():
                    break
            
            try:
                item = ocr_q.get(timeout=1.0)
            except Empty:
                continue

            t = item.get("type")
            if t == "renderer_done":
                done_renderers.add(item.get("worker_id"))
            elif t == "set_renderers_alive":
                renderers_alive = int(item["count"])
            elif t == "page":
                executor.submit(do_ocr, item)

    # Signal that this OCR worker is done
    write_q.put({"type": "ocr_worker_done", "worker_id": worker_id})

def writer_worker(write_q: Queue, total_pdfs: int, total_ocr_workers: int):
    meta = {}
    buffers = {}
    finished_pdfs = set()
    finished_ocr_workers = set()
    
    while len(finished_ocr_workers) < total_ocr_workers:
        try:
            m = write_q.get(timeout=1.0)
        except Empty:
            continue
            
        t = m.get("type")
        
        if t == "ocr_worker_done":
            finished_ocr_workers.add(m["worker_id"])
            continue

        if t == "pdf_meta":
            meta[m["pdf_id"]] = {
                "pdf_path": m["pdf_path"], "sidecar": m["sidecar"],
                "page_count": int(m["page_count"]),
            }
            buffers.setdefault(m["pdf_id"], {})
        elif t == "ocr_result":
            pid = m["pdf_id"]
            buffers.setdefault(pid, {})[int(m["page_no"])] = m.get("text", "")
            if pid in meta and len(buffers[pid]) == meta[pid]["page_count"]:
                pages = [buffers[pid].get(i, "") for i in range(1, meta[pid]["page_count"] + 1)]
                txt = page_break_join(pages)
                sidecar_path = Path(meta[pid]["sidecar"])
                sidecar_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = sidecar_path.with_suffix(".txt.tmp")
                with open(tmp, "w", encoding="utf-8", errors="ignore") as f:
                    f.write(txt)
                os.replace(tmp, sidecar_path)
                finished_pdfs.add(pid)
                buffers.pop(pid, None)
                meta.pop(pid, None)
        elif t == "pdf_error":
            out_dir = Path(meta.get(m["pdf_id"], {}).get("sidecar", "error.txt")).parent
            sidecar_path = (out_dir / Path(m["pdf_path"]).name).with_suffix(".err.txt")
            sidecar_path.parent.mkdir(parents=True, exist_ok=True)
            with open(sidecar_path, "w", encoding="utf-8") as f:
                f.write(m.get("error", ""))
            finished_pdfs.add(m["pdf_id"])
            buffers.pop(m["pdf_id"], None)
            meta.pop(m["pdf_id"], None)

# --------------------------
# Orchestration
# --------------------------

def main():
    ap = argparse.ArgumentParser(description="Parallel CPU OCR to sidecars using Tesseract")
    ap.add_argument("--in", dest="in_dir", required=True, help="Input PDF folder (root)")
    ap.add_argument("--out", dest="out_dir", required=True, help="Output sidecar root folder")
    ap.add_argument("--dpi", type=int, default=300, help="Render DPI")
    ap.add_argument("--pdf-workers", type=int, default=0, help="PDF rendering processes (0=auto)")
    ap.add_argument("--ocr-workers", type=int, default=4, help="Parallel OCR processes")
    ap.add_argument("--page-workers", type=int, default=2, help="OCR threads inside each OCR process")
    ap.add_argument("--force", action="store_true", help="Re-OCR even if sidecar exists")
    ap.add_argument("--limit", type=int, default=0, help="Process only first N PDFs (trial)")
    ap.add_argument("--preprocess", default="fast", choices=["none", "fast", "clean"], help="Image cleanup")
    ap.add_argument("--denoise", default="none", choices=["none", "light", "strong"], help="Denoising strength")
    ap.add_argument("--contrast", default="normal", choices=["normal", "boost"], help="Contrast normalization")
    ap.add_argument("--tess-config", default="--oem 3 --psm 3", help="Tesseract config string")

    args = ap.parse_args()
    in_dir = Path(args.in_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    all_pdfs = sorted(in_dir.rglob("*.pdf"))
    if args.limit and args.limit > 0:
        all_pdfs = all_pdfs[: args.limit]

    jobs_all = []
    for i, pdf_path in enumerate(all_pdfs, start=1):
        rel = pdf_path.relative_to(in_dir)
        sidecar = (out_dir / rel).with_suffix(".txt")
        if not args.force and sidecar.exists():
            continue
        jobs_all.append((i, pdf_path, sidecar))
    
    total_pdfs = len(jobs_all)
    if total_pdfs == 0:
        print("Nothing to do (sidecars already present or no PDFs found).")
        return

    logical_cores = mp.cpu_count()
    pdf_workers = args.pdf_workers if args.pdf_workers > 0 else max(1, logical_cores // 2)
    
    chunks = [[] for _ in range(pdf_workers)]
    for idx, job in enumerate(jobs_all):
        chunks[idx % pdf_workers].append(job)

    manager = mp.Manager()
    ocr_q: Queue = manager.Queue(maxsize=pdf_workers*2)
    write_q: Queue = manager.Queue(maxsize=1024)

    writer = mp.Process(target=writer_worker, args=(write_q, total_pdfs, args.ocr_workers), daemon=True)
    writer.start()
    
    # Launch multiple OCR workers
    ocr_processes = []
    for wid in range(args.ocr_workers):
        p = mp.Process(
            target=ocr_cpu_worker,
            args=(wid, ocr_q, write_q, args.page_workers, args.preprocess, args.denoise, args.contrast, args.tess_config),
            daemon=True
        )
        p.start()
        ocr_processes.append(p)
    
    ocr_q.put({"type": "set_renderers_alive", "count": pdf_workers})

    renderers = []
    for wid in range(pdf_workers):
        if not chunks[wid]:
            # If a chunk is empty, we still need to tell the OCR workers that one less renderer is active
            ocr_q.put({"type": "renderer_done", "worker_id": f"dummy_{wid}"})
            continue
        p = mp.Process(
            target=render_worker,
            args=(wid, chunks[wid], ocr_q, write_q, args.dpi),
            daemon=True
        )
        p.start()
        renderers.append(p)

    with tqdm(total=total_pdfs, desc="PDFs processed", unit="pdf") as pbar:
        done_last = -1
        while writer.is_alive():
            done_now = sum(1 for _, _, sidecar in jobs_all if sidecar.exists() or sidecar.with_suffix('.err.txt').exists())
            if done_now > done_last:
                pbar.update(done_now - done_last)
                done_last = done_now
            if done_now >= total_pdfs:
                # All PDFs have a corresponding output file, but we must wait for the writer to finish
                pass
            time.sleep(1.0)
        # Final update in case the loop exited early
        done_now = sum(1 for _, _, sidecar in jobs_all if sidecar.exists() or sidecar.with_suffix('.err.txt').exists())
        if done_now > pbar.n:
            pbar.update(done_now - pbar.n)


    for p in renderers:
        p.join()
    for p in ocr_processes:
        p.join()
    writer.join(timeout=10)
    print("\nOCR complete.")

if __name__ == "__main__":
    try:
        mp.set_start_method("spawn", force=True)
    except RuntimeError:
        pass
    main()