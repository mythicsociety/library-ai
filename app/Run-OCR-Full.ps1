# D:\library-ai\scripts\Run-OCR-Full.ps1
param(
  [string]$AppDir   = "D:\library-ai\app",
  [string]$InDir    = "D:\library-ai\pdfs",
  [string]$OutDir   = "D:\library-ai\ocr_out",
  [int]$PdfWorkers  = 16,
  [int]$GpuBatch    = 16,
  [int]$Dpi         = 300,
  [switch]$Force    # set -Force to re-OCR even if sidecars exist
)

$py = Join-Path $AppDir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$pyArgs = @(
    (Join-Path $AppDir "ocr_parallel.py"),
    "--in", $InDir,
    "--out", $OutDir,
    "--langs", "en,kn,hi",
    "--dpi", $Dpi,
    "--pdf-workers", $PdfWorkers,
    "--gpu-batch", $GpuBatch
)

if ($Force) { $pyArgs += "--force" }

& $py @pyArgs

