FROM python:3.11-slim

# System deps for ocrmypdf + Tesseract
RUN apt-get update && apt-get install -y --no-install-recommends \
    ocrmypdf \
    tesseract-ocr \
    tesseract-ocr-eng \
    ghostscript \
    qpdf \
    pngquant \
    unpaper \
    && rm -rf /var/lib/apt/lists/*

# Default entrypoint: run ocrmypdf CLI
ENTRYPOINT ["ocrmypdf"]
