$in  = "D:\library-ai\pdfs"
$out = "D:\library-ai\ocr_out"
$batchSize = 6   # Number of PDFs processed in parallel

# Get only PDFs that haven't been OCRed yet
$files = Get-ChildItem $in -Filter *.pdf | Where-Object {
    -not (Test-Path "$out\$($_.BaseName).txt")
}

while ($files.Count -gt 0) {
    $batch = $files | Select-Object -First $batchSize

    Write-Host "Processing batch of $($batch.Count) files..."
    
    $jobs = @()
    foreach ($file in $batch) {
        $jobs += Start-Job -ScriptBlock {
            param($in, $out, $filename)
            docker run --rm -v ${in}:/in -v ${out}:/out `
                myocr `
                --optimize 0 --deskew --clean --rotate-pages `
                --language eng `
                --sidecar /out/$($filename.BaseName).txt `
                "/in/$($filename.Name)" "/out/$($filename.Name)"
        } -ArgumentList $in, $out, $file
    }

    # Wait for all jobs in this batch to finish
    $jobs | Wait-Job | Receive-Job
    Remove-Job $jobs

    # Update remaining files
    $files = Get-ChildItem $in -Filter *.pdf | Where-Object {
        -not (Test-Path "$out\$($_.BaseName).txt")
    }
}

Write-Host "✅ All OCR batches completed."
