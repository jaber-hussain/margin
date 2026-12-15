# Installs the Rust toolchain, retrying when the connection drops.
$rustup = "$env:USERPROFILE\.cargo\bin\rustup.exe"
$env:RUSTUP_CONCURRENT_DOWNLOADS = "1"
for ($i = 1; $i -le 8; $i++) {
    Write-Host "Attempt $i..."
    & $rustup toolchain install stable-x86_64-pc-windows-msvc --profile minimal
    & $rustup default stable-x86_64-pc-windows-msvc | Out-Null
    $v = & "$env:USERPROFILE\.cargo\bin\rustc.exe" --version 2>$null
    if ($LASTEXITCODE -eq 0 -and $v) { Write-Host "RUST_READY $v"; exit 0 }
    Write-Host "Not complete yet, retrying in 15 s..."
    Start-Sleep 15
}
Write-Host "Rust install failed after retries."
exit 1
