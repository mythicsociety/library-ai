# D:\library-ai\scripts\Run-OCR-Trial.ps1
param(
  [string]$AppDir   = "D:\library-ai\app",
  [string]$InDir    = "D:\library-ai\pdfs",
  [string]$OutDir   = "D:\library-ai\ocr_out",
  [int]$PdfWorkers  = 16,     # ~50% of 32 threads
  [int]$GpuBatch    = 16,     # lower if you hit CUDA OOM
  [int]$Dpi         = 300
)

$py = Join-Path $AppDir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

# Use combined languages: en (English), kn (Kannada), hi (Devanagari/Sanskrit)
& $py (Join-Path $AppDir "ocr_parallel.py") `
  --in  $InDir `
  --out $OutDir `
  --langs "en,kn,hi" `
  --dpi $Dpi `
  --pdf-workers $PdfWorkers `
  --gpu-batch $GpuBatch `
  --limit 5
