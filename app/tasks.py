# D:\library-ai\app\tasks.py
import os
import subprocess
from celery import Celery
import logging

# Basic logging setup
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Get Redis host from environment variable, default to 'ocr-broker'
redis_host = os.environ.get('REDIS_HOST', 'ocr-broker')
celery_app = Celery('tasks', broker=f'redis://{redis_host}:6379/0', backend=f'redis://{redis_host}:6379/0')

@celery_app.task
def ocr_pdf_task(job_details):
    """
    Celery task to perform OCR on a single PDF file using Tesseract.
    """
    input_path = job_details['input_path']
    output_path = job_details['output_path']
    error_path = job_details['error_path']
    lang = job_details.get('lang', 'eng')

    try:
        logging.info(f"Starting OCR for {input_path} with language '{lang}'...")

        output_dir = os.path.dirname(output_path)
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)

        command = [
            "tesseract",
            input_path,
            output_path.replace('.txt', ''),
            "-l",
            lang
        ]

        process = subprocess.run(command, check=True, capture_output=True, text=True)
        
        logging.info(f"Successfully processed {input_path}. Output at {output_path}")
        return f"Success (CPU): {os.path.basename(input_path)}"

    except subprocess.CalledProcessError as e:
        error_message = f"Tesseract failed on {input_path}. Error: {e.stderr}"
        logging.error(error_message)
        # --- ADD THIS LINE ---
        os.makedirs(os.path.dirname(error_path), exist_ok=True)
        with open(error_path, 'w', encoding='utf-8') as f:
            f.write(error_message)
        return f"Error (CPU): {os.path.basename(input_path)}"
        
    except Exception as e:
        error_message = f"An unexpected error occurred with {input_path}. Error: {str(e)}"
        logging.error(error_message)
        # --- ADD THIS LINE (for other unexpected errors) ---
        os.makedirs(os.path.dirname(error_path), exist_ok=True)
        with open(error_path, 'w', encoding='utf-8') as f:
            f.write(error_message)
        return f"Error (CPU): {os.path.basename(input_path)}"

# This is a placeholder for the GPU task to prevent import errors
@celery_app.task
def ocr_pdf_task_gpu(job_details):
    pass