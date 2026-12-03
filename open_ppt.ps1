$src = 'C:\Users\1\CampusErrand\pre2_evidence\CampusErrand-Group3-Pre2-v1.pptx'
$ppt = New-Object -ComObject PowerPoint.Application
$ppt.Visible = 1
$pres = $ppt.Presentations.Open($src, $false, $false, $true)
Write-Output ("OPENED slides=" + $pres.Slides.Count)
