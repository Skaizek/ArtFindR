# Builds the ArtFindR desktop installer (desktop\dist\ArtFindR-Setup-<version>.exe) on Windows.
#
# Needs: Docker Desktop (running) and Node.js 20 or newer. Internet for the first build.
# Run from the project folder:
#     powershell -ExecutionPolicy Bypass -File desktop\build.ps1
# Options:
#     -SkipRuntime   reuse desktop\runtime from an earlier build (only the app's own files changed)
#     -NoInstaller   build only the runtime, then start the app from the project folder with: cd desktop; npm start
param([switch]$SkipRuntime, [switch]$NoInstaller)
$ErrorActionPreference = "Stop"
$desktop = $PSScriptRoot
$root = Split-Path $desktop -Parent

function Need($cmd, $hint) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { throw "$cmd was not found. $hint" }
}

if ($SkipRuntime -and (Test-Path "$desktop\runtime\python\python.exe")) {
    Write-Host "Using the existing desktop\runtime" -ForegroundColor Cyan
} else {
    Need docker "Install Docker Desktop and start it."
    Write-Host "1/2  Building the Windows runtime (Python + PSD/SAI/GIMP readers) in Docker..." -ForegroundColor Cyan
    Push-Location $root
    try {
        if (Test-Path "$desktop\runtime") { Remove-Item "$desktop\runtime" -Recurse -Force }
        docker build -f desktop/runtime.Dockerfile --output "type=local,dest=desktop/runtime" .
        if ($LASTEXITCODE -ne 0) { throw "The runtime build failed (see the Docker output above)." }
    } finally { Pop-Location }
}
if ($NoInstaller) { Write-Host "Runtime ready. Start the app with:  cd desktop; npm install; npm start" -ForegroundColor Green; exit 0 }

Need npm "Install Node.js (LTS) from nodejs.org."
Write-Host "2/2  Building the installer with Electron..." -ForegroundColor Cyan
Push-Location $desktop
try {
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "npm install failed." }
    npm run dist
    if ($LASTEXITCODE -ne 0) { throw "electron-builder failed." }
} finally { Pop-Location }
$setup = Get-ChildItem "$desktop\dist\ArtFindR-Setup-*.exe" | Sort-Object LastWriteTime | Select-Object -Last 1
Write-Host "Done: $($setup.FullName)" -ForegroundColor Green
