param(
  [ValidateSet("speed","balanced","quality")]
  [string]$Mode = "balanced",
  [string]$InDir  = "D:\library-ai\pdfs",
  [string]$OutDir = "D:\library-ai\ocr_out",
  [string]$Lang   = "eng",
  [int]$TargetUtilPct = 90,   # target CPU util
  [int]$MaxWorkers    = 0,    # 0 = auto
  [int]$JobsPerContainer = 4  # ocrmypdf --jobs
)

# --- detect cores ---
try {
  $cores = (Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum
} catch { $cores = $env:NUMBER_OF_PROCESSORS }
if (-not $cores) { $cores = 32 }

# --- pick workers to target ~TargetUtilPct ---
if ($MaxWorkers -le 0) {
  $targetThreads = [Math]::Max([Math]::Floor($cores * ($TargetUtilPct/100.0)), 2)
  $MaxWorkers = [Math]::Max([Math]::Floor($targetThreads / [Math]::Max($JobsPerContainer,1)), 2)
  # keep within sane bounds
  if ($MaxWorkers -gt 12) { $MaxWorkers = 12 }   # 6–10 is usually sweet spot
}

Write-Host "Cores: $cores | Mode: $Mode | Workers: $MaxWorkers | --jobs per container: $JobsPerContainer | Lang: $Lang" -ForegroundColor Cyan

# --- choose flags per mode ---
switch ($Mode) {
  "speed" {
    $flags = @("--output-type","pdf","--optimize","0","--skip-text","--jobs",$JobsPerContainer.ToString())
  }
  "balanced" {
    $flags = @("--output-type","pdf","--optimize","1","--deskew","--rotate-pages","--skip-text","--jobs",$JobsPerContainer.ToString())
  }
  "quality" {
    $flags = @("--output-type","pdf","--optimize","3","--deskew","--rotate-pages","--clean","--skip-text","--jobs",$JobsPerContainer.ToString())
  }
}

# --- ensure output folder ---
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }

function Get-Pending {
  Get-ChildItem $InDir -Filter *.pdf | Where-Object {
    -not (Test-Path (Join-Path $OutDir "$($_.BaseName).txt"))
  }
}

$total = (Get-ChildItem $InDir -Filter *.pdf).Count
$swAll = [System.Diagnostics.Stopwatch]::StartNew()
$batchNum = 0

while ($true) {
  $pending = Get-Pending
  if (-not $pending -or $pending.Count -eq 0) { break }

  $batch = $pending | Select-Object -First $MaxWorkers
  $batchNum++
  Write-Host ""
  Write-Host ("==== Batch {0}: {1} file(s) ====" -f $batchNum, $batch.Count) -ForegroundColor Cyan

  $jobs = @()
  foreach ($f in $batch) {
    $jobs += Start-Job -ScriptBlock {
      param($InDir,$OutDir,$F,$Flags,$Lang)
      docker run --rm -v "${InDir}:/in" -v "${OutDir}:/out" `
        myocr `
        $Flags `
        "--language" "$Lang" `
        "--sidecar" "/out/$($F.BaseName).txt" `
        "/in/$($F.Name)" "/out/$($F.Name)"
    } -ArgumentList $InDir,$OutDir,$f,$flags,$Lang
  }

  $swBatch = [System.Diagnostics.Stopwatch]::StartNew()
  $jobs | Wait-Job | Receive-Job | Out-Host
  Remove-Job $jobs
  $swBatch.Stop()

  $done = (Get-ChildItem $OutDir -Filter *.txt).Count
  $remain = $total - $done
  $pct = if ($total -gt 0) { [math]::Round(100*$done/$total,1) } else { 0 }
  $preview = (Get-Pending | Select-Object -First 6 | ForEach-Object {$_.Name}) -join ", "
  if (-not $preview) { $preview = "(none)" }

  Write-Host ("Batch {0} time: {1:mm\:ss} | Done: {2}/{3} ({4}%) | Remaining: {5}" -f $batchNum,$swBatch.Elapsed,$done,$total,$pct,$remain) -ForegroundColor Yellow
  Write-Host ("Pending (up to 6): {0}" -f $preview)
}

$swAll.Stop()
Write-Host ("`n✅ OCR complete in {0:hh\:mm\:ss} | PDFs total: {1}" -f $swAll.Elapsed, $total) -ForegroundColor Green
