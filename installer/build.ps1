$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$BuildDir = Join-Path $RepoRoot "build\installer"
$DistDir = Join-Path $RepoRoot "dist"
$PyInstallerDist = Join-Path $BuildDir "pyinstaller_dist"
$PyInstallerWork = Join-Path $BuildDir "pyinstaller_work"
$PayloadDir = Join-Path $PyInstallerDist "AnkiClipboardAgent"
$PayloadZip = Join-Path $BuildDir "payload.zip"
$SetupExe = Join-Path $DistDir "AnkiAgentSetup.exe"
$CscExe = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Project virtualenv Python not found at $PythonExe"
}
if (-not (Test-Path $CscExe)) {
    throw ".NET Framework C# compiler not found at $CscExe"
}

Write-Host "[1/4] Cleaning previous installer build artifacts..."
if (Test-Path $BuildDir) { Remove-Item -Recurse -Force $BuildDir }
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

Write-Host "[2/4] Building standalone AnkiClipboardAgent.exe with PyInstaller..."
$AssetArg = (Join-Path $RepoRoot "assets\toast_img.jpg") + ";assets"
$EntryScript = Join-Path $PSScriptRoot "worker_entry.py"

& $PythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --onedir `
    --name AnkiClipboardAgent `
    --paths (Join-Path $RepoRoot "src") `
    --add-data $AssetArg `
    --distpath $PyInstallerDist `
    --workpath $PyInstallerWork `
    --specpath $BuildDir `
    --collect-all win11toast `
    --collect-submodules winrt `
    --exclude-module mcp `
    --exclude-module uvicorn `
    --exclude-module starlette `
    --exclude-module ruff `
    --exclude-module typer `
    --exclude-module rich `
    --exclude-module smart_commit_tool `
    $EntryScript

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

Write-Host "[3/4] Compressing application payload..."
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path $PayloadZip) { Remove-Item -Force $PayloadZip }
[System.IO.Compression.ZipFile]::CreateFromDirectory($PayloadDir, $PayloadZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

Write-Host "[4/4] Compiling single-file Windows installer AnkiAgentSetup.exe..."
$CsFile = Join-Path $PSScriptRoot "AnkiAgentSetup.cs"
$ResourceArg = "/resource:$PayloadZip,AnkiAgentSetup.payload.zip"

& $CscExe `
    /nologo `
    /target:winexe `
    /optimize+ `
    /platform:x64 `
    /out:$SetupExe `
    /reference:System.dll `
    /reference:System.Drawing.dll `
    /reference:System.Windows.Forms.dll `
    /reference:System.IO.Compression.dll `
    /reference:System.IO.Compression.FileSystem.dll `
    $ResourceArg `
    $CsFile

if ($LASTEXITCODE -ne 0) {
    throw "C# installer compilation failed with exit code $LASTEXITCODE"
}

$SizeMB = [Math]::Round((Get-Item $SetupExe).Length / 1MB, 2)
Write-Host ""
Write-Host "Build complete: $SetupExe ($SizeMB MB)"
