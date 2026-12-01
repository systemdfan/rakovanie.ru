# One-line status of the three downloads and of the build.
#
#   powershell -File scripts\status.ps1
#
# Pages/images come from _original\site, archives from sounds\ (state in
# _original\sounds-state.json), and the last round of each fetcher from its .out log.

$ErrorActionPreference = "SilentlyContinue"

function Count-Files($path, $filter) {
    $items = Get-ChildItem -Recurse $path -File -Include $filter
    [pscustomobject]@{ count = @($items).Count; size = [math]::Round((($items | Measure-Object Length -Sum).Sum) / 1MB, 1) }
}

$pages = Get-ChildItem -Recurse _original\site -Filter *.html
$want = Get-Content _original\docs.json -Raw | ConvertFrom-Json
$total = @($want.packs).Count + @($want.pages).Count
$imgs = Count-Files _original\site @("*.jpg", "*.jpeg", "*.png", "*.gif")
$contentImgs = Count-Files content @("*.jpg", "*.jpeg", "*.png", "*.gif")
$sounds = Count-Files sounds @("*")

Write-Output ("страниц : {0} / {1}" -f @($pages).Count, $total)
Write-Output ("картинки: {0} на диске, {1} МБ; в content {2}" -f $imgs.count, $imgs.size, $contentImgs.count)
Write-Output ("архивы  : {0} файлов, {1} ГБ" -f $sounds.count, [math]::Round($sounds.size / 1024, 2))

# What the index knows we should have (0 if 'fetch_site.py cdx' was never run).
if (Test-Path _original\cdx-imgs.json) {
    $cdx = @((Get-Content _original\cdx-imgs.json -Raw | ConvertFrom-Json).PSObject.Properties).Count
    Write-Output ("          индекс архива знает {0} картинок, не хватает {1}" -f $cdx, ($cdx - $imgs.count))
}

# What the archive link list contains vs what is marked done.
if (Test-Path _original\downloads.json) {
    $links = @((Get-Content _original\downloads.json -Raw | ConvertFrom-Json).items).Count
    $state = Get-Content _original\sounds-state.json -Raw | ConvertFrom-Json
    $done = @($state.PSObject.Properties | Where-Object { $_.Value.status -eq "done" }).Count
    $gone = @($state.PSObject.Properties | Where-Object { $_.Value.status -eq "gone" }).Count
    $fail = @($state.PSObject.Properties | Where-Object { $_.Value.status -eq "error" }).Count
    Write-Output ("          ссылок {0}, скачано {1}, мертво {2}, ошибок {3}" -f $links, $done, $gone, $fail)
}

# Whose pages are still without a photo in content/ (the grid on the main page).
# NB: -Include only works with -Recurse or a wildcard path, so the path gets the '*'.
$noPhoto = @(Get-ChildItem -Recurse content\main -Filter index.md |
    Where-Object { -not @(Get-ChildItem -Path (Join-Path $_.Directory.FullName '*') -Include "*.jpg", "*.png" -File) }).Count
Write-Output ("паков без фото в content: {0} из {1}" -f $noPhoto, @(Get-ChildItem -Recurse content\main -Filter index.md).Count)

Write-Output ("процессы: " + ((Get-Process python, hugo -ErrorAction SilentlyContinue |
        ForEach-Object { "$($_.ProcessName):$($_.Id)" }) -join "  "))
foreach ($log in "fetch-pages", "fetch-assets", "fetch-cdx", "sounds-get", "refresh") {
    $line = Get-Content "_original\$log.out" -Tail 1
    if ($line) { Write-Output ("{0,-12}: {1}" -f $log, $line.Trim()) }
}
