# Периодически переносит свежие страницы из _original/site/ в content/, обновляет список
# скачанных архивов (data/sounds.yml) и пересобирает сайт. Нужно потому, что вебархив и
# яндекс.диск качаются часами: без этого пришлось бы вручную гонять импорт и сборку.
#
#   powershell -File scripts\refresh.ps1                 # 24 прохода по 5 минут
#   powershell -File scripts\refresh.ps1 -Rounds 6 -Every 600
param(
    [int]$Rounds = 24,
    [int]$Every = 300
)

Set-Location (Split-Path $PSScriptRoot -Parent)   # можно запускать из любого каталога

$hugo = if (Test-Path "tools\hugo\hugo.exe") { "tools\hugo\hugo.exe" } else { "hugo" }

for ($i = 1; $i -le $Rounds; $i++) {
    Write-Output "=== проход $i/$Rounds, $(Get-Date -Format 'HH:mm:ss') ==="
    python scripts\import_pages.py 2>&1 | Select-Object -Last 1
    # список архивов растёт вместе с вебархивом: новые страницы несут новые ссылки
    python scripts\collect_downloads.py 2>&1 | Select-Object -First 1
    python scripts\fetch_sounds.py links 2>&1 | Select-Object -First 1
    & $hugo --gc 2>&1 | Select-String -Pattern "WARN|ERROR|Pages|Total"
    Start-Sleep -Seconds $Every
}
Write-Output "refresh: проходы закончены"
