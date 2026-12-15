# Removes autostart, the Start-menu shortcut and the notification registration.
# Your notes and tasks in data\ are NOT touched.
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "Margin" -ErrorAction SilentlyContinue
Remove-Item -Path "HKCU:\Software\Classes\AppUserModelId\Margin.Pad" -Recurse -ErrorAction SilentlyContinue
Remove-Item -Path (Join-Path ([Environment]::GetFolderPath("Programs")) "Margin.lnk") -ErrorAction SilentlyContinue
Write-Host "Margin autostart, shortcut and notification registration removed. Quit it from the tray icon."
