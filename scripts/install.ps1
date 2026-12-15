# Margin install: start with Windows, Start-menu shortcut, notification name/icon, then launch.
# Run from a normal PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
# Everything is per-user; no admin rights needed. Undo with scripts\uninstall.ps1.
#
# Margin = margin.exe (Tauri window, shell\target\release) which starts the Python core by itself.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tauri = Join-Path $root "shell\target\release\margin.exe"
$icon = Join-Path $root "margin\ui\icon.png"
$ico = Join-Path $root "margin\ui\icon.ico"
if (-not (Test-Path $tauri)) { throw "Build the window first:  cd shell; cargo build --release" }
$target = $tauri; $targs = ""; $cmd = "`"$tauri`""

# Stop any running Margin (old window or Tauri shell) so the new one can start.
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -eq "margin.exe") -or ($_.Name -like "python*.exe" -and $_.CommandLine -match "run\.pyw|-m margin")
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 800

# 1. Start with Windows (HKCU Run key)
Set-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "Margin" -Value $cmd
Write-Host "Autostart: $cmd"

# 2. Notification identity, so toasts say "Margin" with the Margin icon
$aumid = "HKCU:\Software\Classes\AppUserModelId\Margin.Pad"
New-Item -Path $aumid -Force | Out-Null
Set-ItemProperty -Path $aumid -Name "DisplayName" -Value "Margin"
if (Test-Path $icon) { Set-ItemProperty -Path $aumid -Name "IconUri" -Value $icon }
Write-Host "Notifications: registered Margin.Pad"

# 3. Start-menu shortcut (search "Margin" to start it again after quitting)
$lnk = Join-Path ([Environment]::GetFolderPath("Programs")) "Margin.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $target
$s.Arguments = $targs
$s.WorkingDirectory = $root
if (Test-Path $ico) { $s.IconLocation = $ico }
$s.Description = "Margin pad"
$s.Save()
Write-Host "Shortcut: $lnk"

# 4. Launch now
if ($targs) { Start-Process -FilePath $target -ArgumentList $targs -WorkingDirectory $root }
else { Start-Process -FilePath $target -WorkingDirectory $root }
Write-Host "Margin started ($target)."
