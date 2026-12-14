# Export QA: open the Word and Excel samples in Microsoft Office (in the background, read-only)
# and save each one as PDF, so the pages can be looked at (render_pages.py turns them into PNGs).
# Needs Microsoft Word and Excel on Windows. Only the synthetic samples in qa/exports/samples.
#
#   powershell -ExecutionPolicy Bypass -File qa/exports/render_office.ps1

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$samples = Join-Path $here 'samples'
$out = Join-Path $here 'screenshots\office-pdf'
New-Item -ItemType Directory -Force $out | Out-Null

$docx = Get-ChildItem $samples -Recurse -Filter *.docx
$xlsx = Get-ChildItem $samples -Recurse -Filter *.xlsx

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
  foreach ($file in $docx) {
    $pdf = Join-Path $out ($file.BaseName + '.docx.pdf')
    # Open(FileName, ConfirmConversions, ReadOnly, AddToRecentFiles)
    $doc = $word.Documents.Open($file.FullName, $false, $true, $false)
    try {
      $doc.ExportAsFixedFormat([string]$pdf, 17)  # 17 = wdExportFormatPDF
      "word ok    $($file.Name)  pages=$($doc.ComputeStatistics(2))"
    } finally {
      $doc.Close([ref]0)
    }
  }
} finally {
  $word.Quit()
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}

$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false
# Excel's PDF export lays pages out through a printer driver, and an office printer may only offer
# Letter. Use Windows' own PDF printer for this Excel session only (the default printer is
# unchanged), so each sheet's own paper size (A4) is used.
$device = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows NT\CurrentVersion\Devices' -ErrorAction SilentlyContinue).'Microsoft Print to PDF'
$printerSet = $false
try {
  foreach ($file in $xlsx) {
    $pdf = Join-Path $out ($file.BaseName + '.xlsx.pdf')
    # Open(Filename, UpdateLinks, ReadOnly)
    $book = $excel.Workbooks.Open($file.FullName, 0, $true)
    if (-not $printerSet) {
      $printerSet = $true  # Excel only takes a printer once a workbook is open
      try { $excel.ActivePrinter = "Microsoft Print to PDF on $(($device -split ',')[1])"; "excel printer: $($excel.ActivePrinter)" }
      catch { Write-Warning "Could not use Microsoft Print to PDF; pages use the default printer's paper" }
    }
    try {
      $book.ExportAsFixedFormat(0, [string]$pdf)  # 0 = xlTypePDF, every sheet
      "excel ok   $($file.Name)  sheets=$($book.Worksheets.Count)"
    } finally {
      $book.Close($false)
    }
  }
} finally {
  $excel.Quit()
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
}
