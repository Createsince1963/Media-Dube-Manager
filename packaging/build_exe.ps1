# Builds one portable Windows exe with PyInstaller.
# Only the packages the app needs go into a clean build environment.
# The release folder is never emptied: data\ next to the exe stays.
#   -NoOpenCV : much smaller exe, but videos can then only be analysed with FFmpeg
param([switch]$NoOpenCV)
$ErrorActionPreference = 'Stop'
$root    = Split-Path -Parent $PSScriptRoot
$version = (Get-Content -LiteralPath (Join-Path $root 'VERSION') -Raw).Trim()
$python  = Join-Path $env:USERPROFILE 'AI_Coworker_Claude\Tools_Central\Python\python\python.exe'
$work    = Join-Path $root 'build'
$venv    = Join-Path $work ($(if ($NoOpenCV) { 'venv-nocv' } else { 'venv-slim' }))
$release = Join-Path $root "release\MediaDuplicateManager-$version-portable"
$name    = 'MediaDuplicateManager'

function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

try {
    if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python).Source }
    Write-Host "Version $version, Python: $python" -ForegroundColor Cyan

    # Clean environment: no system site packages, so nothing unneeded can slip in
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        & $python -m venv $venv; Assert-Ok 'venv'
    }

    # Same package versions as the Python the app is developed with, where installed
    $installed = & $python -m pip list --format=freeze 2>$null
    $wanted = 'PySide6', 'Pillow', 'numpy', 'requests'
    if (-not $NoOpenCV) { $wanted += 'opencv-python-headless' }
    $packages = foreach ($package in $wanted) {
        $lookup = $package -replace '-headless$', ''
        $line = $installed | Where-Object { $_ -match "^($package|$lookup)==" } | Select-Object -First 1
        if ($line) { "$package==" + ($line -split '==')[1] } else { $package }
    }
    Write-Host "Packages: $($packages -join ', ')"
    & $venvPython -m pip install --quiet @packages pyinstaller; Assert-Ok 'pip install'

    $excludes = @('tkinter', 'pytest', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtWebEngineCore',
                  'PySide6.QtWebEngineWidgets', 'PySide6.Qt3DCore', 'PySide6.QtCharts',
                  'PySide6.QtDataVisualization', 'PySide6.QtPdf', 'PySide6.QtSql', 'PySide6.QtTest')
    if ($NoOpenCV) { $excludes += 'cv2' }
    $excludeArgs = $excludes | ForEach-Object { '--exclude-module'; $_ }

    # Licence texts of exactly the packaged versions
    $licenses = Join-Path $work 'licenses'
    & $venvPython (Join-Path $root 'packaging\collect_licenses.py') $licenses; Assert-Ok 'collect licenses'
    $extra = @('--add-data', "$licenses;licenses", '--add-data', "$root\docs\licenses;docs\licenses")
    if (Test-Path -LiteralPath "$root\LICENSE") { $extra += '--add-data', "$root\LICENSE;." }

    Push-Location -LiteralPath $root
    & $venvPython -m PyInstaller --noconfirm --clean --onefile --windowed --name $name `
        --paths $root `
        --distpath (Join-Path $work 'dist') --workpath (Join-Path $work 'work') --specpath $work `
        --add-data "$root\VERSION;." `
        --add-data "$root\docs\help.html;docs" `
        --add-data "$root\docs\help_de.html;docs" `
        --add-data "$root\app\database\migrations;app\database\migrations" `
        @excludeArgs `
        @extra `
        (Join-Path $root 'packaging\launcher.py')
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { throw "PyInstaller failed (exit code $code)" }

    New-Item -ItemType Directory -Force -Path $release | Out-Null
    Copy-Item -LiteralPath (Join-Path $work "dist\$name.exe") -Destination $release -Force

    $oldDb = Join-Path $root 'data\app.db'
    if ((Test-Path -LiteralPath $oldDb) -and -not (Test-Path -LiteralPath (Join-Path $release 'data\app.db'))) {
        $answer = Read-Host 'Vorhandene Datenbank und Einstellungen in die EXE-Version kopieren? App vorher schliessen. (j/n)'
        if ($answer -eq 'j') {
            foreach ($folder in 'data', 'config') {
                $source = Join-Path $root $folder
                if (Test-Path -LiteralPath $source) {
                    New-Item -ItemType Directory -Force -Path (Join-Path $release $folder) | Out-Null
                    Copy-Item -Path (Join-Path $source '*') -Destination (Join-Path $release $folder) -Recurse -Force
                }
            }
        }
    }
    $size = [math]::Round((Get-Item -LiteralPath (Join-Path $release "$name.exe")).Length / 1MB)
    Write-Host "`nFertig: $release\$name.exe ($size MB)" -ForegroundColor Green
}
catch {
    Write-Host "`nFEHLER: $($_.Exception.Message)" -ForegroundColor Red
}
Read-Host "`nEnter zum Schliessen"
