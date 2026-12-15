# Installs what Tauri needs to build Margin's window: Rust (per-user) and the
# Microsoft C++ build tools. The build tools installer asks Windows for admin rights once (UAC prompt).
$ErrorActionPreference = "Continue"

if (-not (Get-Command cargo -ErrorAction SilentlyContinue) -and -not (Test-Path "$env:USERPROFILE\.cargo\bin\cargo.exe")) {
    Write-Host "Installing Rust (rustup)..."
    winget install -e --id Rustlang.Rustup --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$hasVC = (Test-Path $vswhere) -and (& $vswhere -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath)
if (-not $hasVC) {
    Write-Host "Installing Microsoft C++ Build Tools (about 3-6 GB). Approve the Windows admin prompt when it appears..."
    winget install -e --id Microsoft.VisualStudio.2022.BuildTools --silent --accept-package-agreements --accept-source-agreements --disable-interactivity --override "--wait --quiet --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
}

$cargo = "$env:USERPROFILE\.cargo\bin\cargo.exe"
$rustup = "$env:USERPROFILE\.cargo\bin\rustup.exe"
if (Test-Path $rustup) { & $rustup default stable-msvc | Out-Null }
if (Test-Path $cargo) { & $cargo --version } else { Write-Host "cargo not found" }
if (Test-Path $vswhere) { & $vswhere -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
Write-Host "TAURI_TOOLS_DONE"
