# D:\library-ai\app\dispatch_jobs.py
import os
from pathlib import Path
import argparse
from tqdm import tqdm
from celery import Celery

# --- CONFIGURATION ---
HOST_PDF_ROOT = Path(r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk")
HOST_TXT_ROOT = Path(r"\\192.168.0.106\public\MSDLC\MSDLC\docfile\bk\ocr_out")

CONTAINER_PDF_ROOT = Path("/library")
CONTAINER_TXT_ROOT = Path("/library/ocr_out")
# ---------------------

celery_dispatcher = Celery('tasks', broker='redis://localhost:6379/0', backend='redis://localhost:6379/0')

def main():
    ap = argparse.ArgumentParser(description="Finds PDFs and dispatches them to Celery OCR workers.")
    ap.add_argument("--force", action="store_true", help="Re-OCR even if an output or error file exists")
    ap.add_argument("--limit", type=int, default=0, help="Process only first N PDFs (for testing)")
    args = ap.parse_args()

    print(f"Scanning for PDFs in: {HOST_PDF_ROOT}")
    all_pdfs = sorted(HOST_PDF_ROOT.rglob("*.pdf"))
    all_pdfs = [p for p in all_pdfs if HOST_TXT_ROOT.as_posix() not in p.as_posix()]

    print(f"Found {len(all_pdfs)} total PDFs.")

    jobs_to_dispatch = []
    for pdf_path_host in all_pdfs:
        relative_path = pdf_path_host.relative_to(HOST_PDF_ROOT)

        output_file_host = (HOST_TXT_ROOT / relative_path).with_suffix(".txt")
        error_file_host = (HOST_TXT_ROOT / relative_path).with_suffix(".err.txt")

        if not args.force and (output_file_host.exists() or error_file_host.exists()):
            continue

        pdf_path_container = (CONTAINER_PDF_ROOT / relative_path).as_posix()
        sidecar_path_container = (CONTAINER_TXT_ROOT / relative_path).with_suffix(".txt").as_posix()

        job_payload = {
            "pdf_path": pdf_path_container,
            "sidecar_path": sidecar_path_container,
            "dpi": 300,
            "preprocess": "fast",
            "denoise": "none",
            "contrast": "normal",
            "tess_config": "--oem 3 --psm 3",
        }
        jobs_to_dispatch.append(job_payload)

    if not jobs_to_dispatch:
        print("Nothing to do (all files have been processed or have corresponding error files).")
        return

    if args.limit > 0:
        jobs_to_dispatch = jobs_to_dispatch[:args.limit]

    print(f"Submitting {len(jobs_to_dispatch)} new OCR jobs to the queue...")
    for job in tqdm(jobs_to_dispatch, desc="Dispatching Jobs"):
        celery_dispatcher.send_task('tasks.ocr_pdf_task', args=[job], queue='celery')

    print("\nAll jobs have been dispatched successfully!")

if __name__ == "__main__":
    main()