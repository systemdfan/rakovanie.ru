# -*- coding: utf-8 -*-
# Единная точка входа в перенос сайта. Скрипты друг друга не вызывают — вызывает только
# этот, и порядок в нём описан один раз.
#
#   powershell -File scripts\run.ps1                 # один полный проход и выход
#   powershell -File scripts\run.ps1 -What images    # только картинки
#   powershell -File scripts\run.ps1 -What sounds    # только архивы звуков
#   powershell -File scripts\run.ps1 -What build     # только перенос в content/ и сборка
#   powershell -File scripts\run.ps1 -Background     # разложить закачки по фонам и уйти
#   powershell -File scripts\status.ps1              # что докачано, чего не хватает
#
# Проход можно запускать сколько угодно раз и прерывать когда угодно: скачанное
# пропускается, начатое продолжается. Запускать можно из любого каталога — корень
# находится сам (из-за этого раньше ломался путь до scripts\scripts\fetch_site.py).
#
# Порядок прохода:
#   1  fetch_site.py pages    html страниц из вебархива
#   2  fetch_site.py cdx      индекс архива: какие картинки лежат и по каким снимкам
#   3  fetch_site.py assets   сами картинки
#   4  collect_downloads.py   ссылки на архивы звуков из скачанных страниц
#   5  fetch_sounds.py get    архивы с яндекс.диска
#   6  import_pages.py        html -> content/ + data/menu.yml
#   7  fetch_sounds.py links  data/sounds.yml: что из архивов лежит локально
#   8  hugo --gc              сборка
param(
    [ValidateSet("all", "site", "images", "sounds", "build")]
    [string]$What = "all",
    [switch]$Background,
    [int]$Rounds = 3,
    [int]$Pause = 60
)

$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force -Path _original | Out-Null

$Hugo = if (Test-Path "tools\hugo\hugo.exe") { "tools\hugo\hugo.exe" } else { "hugo" }

# python scripts\<скрипт> <аргументы> — одной строкой, с тем же счётом шагов.
function Py([string]$script, [string[]]$scriptArgs = @()) {
    Write-Host (">> python scripts\{0} {1}" -f $script, ($scriptArgs -join " ")) -ForegroundColor DarkGray
    & python (Join-Path "scripts" $script) @scriptArgs
}

# Индекс архива устаревает медленно: перечитывать его каждый проход — платить 503-ми.
function Test-CdxStale {
    -not (Test-Path _original\cdx-imgs.json) -or
    ((Get-Item _original\cdx-imgs.json).LastWriteTime -lt (Get-Date).AddHours(-24))
}

function Invoke-Site {
    Py "fetch_site.py" @("pages", "--rounds", $Rounds, "--pause", $Pause)
    if (Test-CdxStale) { Py "fetch_site.py" @("cdx") }
    Py "fetch_site.py" @("assets", "--rounds", $Rounds, "--pause", $Pause)
    # то, чего в архиве нет, вычитается из задания — иначе каждый следующий проход
    # заново долбит ~120 скриншотов инструкций, которых не сохраняли
    Py "missing_images.py" @("--mark")
}

function Invoke-Sounds {
    Py "collect_downloads.py"
    Py "fetch_sounds.py" @("get", "--rounds", $Rounds, "--round-pause", $Pause)
}

function Invoke-Build {
    Py "import_pages.py"
    Py "fetch_sounds.py" @("links")
    Write-Host ">> $Hugo --gc" -ForegroundColor DarkGray
    & $Hugo --gc 2>&1 | Select-String -Pattern "WARN|ERROR|Pages|Total"
}

# Что запускать в фоне: имя -> (чем, аргументы). Логи ложатся в _original\<имя>.out.
function Get-BackgroundJobs {
    @(
        @{ name = "fetch-pages";  exe = "python";     args = @("scripts\fetch_site.py", "pages", "--rounds", 12, "--pause", $Pause) },
        @{ name = "fetch-assets"; exe = "python";     args = @("scripts\fetch_site.py", "assets", "--rounds", 12, "--pause", $Pause) },
        @{ name = "fetch-cdx";    exe = "python";     args = @("scripts\fetch_site.py", "cdx") },
        @{ name = "sounds-get";   exe = "python";     args = @("scripts\fetch_sounds.py", "get", "--rounds", 12, "--round-pause", $Pause) },
        @{ name = "refresh";      exe = "powershell"; args = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                                               "scripts\refresh.ps1", "-Rounds", 60, "-Every", ($Pause * 4)) }
    )
}

if ($Background) {
    foreach ($job in Get-BackgroundJobs) {
        $running = Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='powershell.exe'" |
            Where-Object { $_.CommandLine -like "*$($job.args[-1])*" -and $_.CommandLine -like "*$($job.args[0])*" }
        if ($running) {
            Write-Host ("  {0,-13} уже работает, pid {1}" -f $job.name, ($running.ProcessId -join ", "))
            continue
        }
        $p = Start-Process -FilePath $job.exe -ArgumentList $job.args -WorkingDirectory (Get-Location) `
            -WindowStyle Hidden -RedirectStandardOutput "_original\$($job.name).out" `
            -RedirectStandardError "_original\$($job.name).err" -PassThru
        Write-Host ("  {0,-13} pid {1}" -f $job.name, $p.Id)
    }
    Write-Host ""
    Write-Host "прогресс:  powershell -File scripts\status.ps1"
    Write-Host "пересобрать: powershell -File scripts\run.ps1 -What build"
    return
}

switch ($What) {
    "site"   { Invoke-Site }
    "images" { if (Test-CdxStale) { Py "fetch_site.py" @("cdx") }; Py "fetch_site.py" @("assets", "--rounds", $Rounds, "--pause", $Pause) }
    "sounds" { Invoke-Sounds }
    "build"  { Invoke-Build }
    "all"    { Invoke-Site; Invoke-Sounds; Invoke-Build }
}

if ($What -ne "build") { Invoke-Build }
& powershell -NoProfile -ExecutionPolicy Bypass -File scripts\status.ps1
