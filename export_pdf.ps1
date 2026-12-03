$ErrorActionPreference = 'Stop'
$src = 'C:\Users\1\CampusErrand\pre2_evidence\CampusErrand-Group3-Pre2-v1.pptx'
$dst = 'C:\Users\1\CampusErrand\pre2_evidence\CampusErrand-Group3-Pre2-v1.pdf'
$ppt = New-Object -ComObject PowerPoint.Application
$pres = $ppt.Presentations.Open($src, $true, $false, $false)
Write-Output ("slides: " + $pres.Slides.Count)
$pres.SaveAs($dst, 32)
$pres.Close()
$ppt.Quit()
if (Test-Path $dst) { Write-Output ("PDF_OK " + (Get-Item $dst).Length) } else { Write-Output 'PDF_MISSING' }
