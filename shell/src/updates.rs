//! Native-only update selection and verification. The webview never supplies
//! a download URL, signature, installer path or command line.
use super::Shell;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::{Update, UpdaterExt};

#[derive(Default)]
pub struct Pending(Mutex<Option<(Update, Vec<u8>)>>);

pub fn enabled(app: &AppHandle) -> bool {
    app.state::<Shell>().core_exe.is_some()
        && app
            .config()
            .plugins
            .0
            .get("updater")
            .and_then(|p| p["pubkey"].as_str())
            .is_some_and(|key| !key.trim().is_empty())
}

fn asset(version: &str, os: &str, arch: &str) -> Option<String> {
    let name = match (os, arch) {
        ("windows", "x86_64") => format!("Margin-Setup-v{version}.exe"),
        ("macos", "aarch64") => format!("Margin-macOS-arm64-v{version}.app.tar.gz"),
        ("macos", "x86_64") => format!("Margin-macOS-x86_64-v{version}.app.tar.gz"),
        _ => return None,
    };
    Some(format!(
        "https://github.com/jaber-hussain/margin/releases/download/v{version}/{name}"
    ))
}

async fn latest(app: &AppHandle) -> Result<Option<Update>, &'static str> {
    if !enabled(app) {
        return Err("Updates are unavailable in this build.");
    }
    let updater = app
        .updater_builder()
        .timeout(Duration::from_secs(120))
        .restart_after_install(true)
        .build()
        .map_err(|_| "Update setup is incomplete.")?;
    let result = updater
        .check()
        .await
        .map_err(|_| "Could not check GitHub. Try again later.")?;
    if let Some(u) = &result {
        let expected = asset(&u.version, std::env::consts::OS, std::env::consts::ARCH);
        if expected.as_deref() != Some(u.download_url.as_str()) || u.signature.is_empty() {
            return Err("This update does not match your device.");
        }
    }
    Ok(result)
}

#[tauri::command]
pub async fn check_update(app: AppHandle) -> Result<Option<String>, &'static str> {
    Ok(latest(&app).await?.map(|u| u.version))
}

#[tauri::command]
pub async fn download_update(app: AppHandle, version: String) -> Result<(), &'static str> {
    let update = latest(&app)
        .await?
        .filter(|u| u.version == version)
        .ok_or("The available version changed. Check again.")?;
    // Keep the verified bytes in native memory only until the UI rechecks drafts.
    let bytes = update
        .download(|_, _| {}, || {})
        .await
        .map_err(|_| "Download or signature verification failed. Nothing was installed.")?;
    *app.state::<Pending>().0.lock().unwrap() = Some((update, bytes));
    Ok(())
}

fn request_shutdown(shell: &Shell) -> std::io::Result<bool> {
    let addr: SocketAddr = ([127, 0, 0, 1], shell.port).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(2))?;
    stream.set_read_timeout(Some(Duration::from_secs(3)))?;
    write!(stream, "POST /api/update/quit HTTP/1.1\r\nHost: {addr}\r\nX-Margin-Token: {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", shell.token)?;
    let mut response = String::new();
    stream.read_to_string(&mut response)?;
    Ok(response
        .lines()
        .next()
        .and_then(|s| s.split_whitespace().nth(1))
        == Some("200"))
}

fn install(app: &AppHandle, update: Update, bytes: Vec<u8>) -> Result<(), &'static str> {
    let shell = app.state::<Shell>();
    // Hold the child lock to stop the watchdog from restarting the core
    // during the snapshot. On failure it resumes normal crash recovery.
    let mut guard = shell.core.lock().unwrap();
    let child = guard
        .as_mut()
        .ok_or("Margin is restarting. Try again later.")?;
    if !request_shutdown(&shell).unwrap_or(false) {
        return Err("Finish recordings, restores and pending saves before updating.");
    }
    let until = Instant::now() + Duration::from_secs(15);
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(None) if Instant::now() < until => std::thread::sleep(Duration::from_millis(100)),
            _ => return Err("Margin could not close safely. Update cancelled."),
        }
    }
    // Windows takes the same snapshot in its NSIS pre-install hook.
    #[cfg(target_os = "macos")]
    super::upgrade::snapshot(&shell.data)
        .map_err(|_| "Backup failed. Check disk space and permissions.")?;
    update
        .install(bytes)
        .map_err(|_| "Installation failed. Restart Margin and try again.")?;
    *shell.quitting.lock().unwrap() = true;
    drop(guard);
    app.restart()
}

#[tauri::command]
pub async fn finish_update(app: AppHandle, install_now: bool) -> Result<(), &'static str> {
    let pending = app.state::<Pending>().0.lock().unwrap().take();
    if !install_now {
        return Ok(());
    }
    let (update, bytes) = pending.ok_or("Check for updates again.")?;
    tauri::async_runtime::spawn_blocking(move || install(&app, update, bytes))
        .await
        .map_err(|_| "Update interrupted. Please restart Margin.")?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn installer_targets() {
        for (os, arch, name) in [
            ("windows", "x86_64", "Margin-Setup-v1.2.3.exe"),
            ("macos", "aarch64", "Margin-macOS-arm64-v1.2.3.app.tar.gz"),
            ("macos", "x86_64", "Margin-macOS-x86_64-v1.2.3.app.tar.gz"),
        ] {
            assert!(asset("1.2.3", os, arch)
                .unwrap()
                .ends_with(&format!("/v1.2.3/{name}")));
        }
        assert!(asset("1.2.3", "linux", "x86_64").is_none());
    }
}
