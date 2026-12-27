//! Margin's window shell (Tauri).
//!
//! It owns everything about the window: docking on the screen edge, tray icon, global shortcut,
//! single instance, start with Windows. It starts the Python core, which serves the pad page and does
//! the real work (notes, reminders, timeline, local AI, phone push), and stops it on quit.
//!
//! Installed (Margin-Setup.exe): core = <install dir>/core/margin-core.exe, data = %APPDATA%\Margin
//! (never inside the install folder, so updating or uninstalling can't touch your data)
//! From source:                  core = .venv python -m margin,           data = <project>/data

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(target_os = "windows")]
mod dock;
#[cfg(target_os = "macos")]
#[path = "dock_macos.rs"]
mod dock;

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::window::{Color, Effect, EffectsBuilder};
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const VOICE_HOTKEY: &str = "ctrl+alt+r";
const HOTKEYS: [&str; 4] = ["ctrl+alt+space", "ctrl+alt+m", "ctrl+shift+space", "alt+`"];

struct Shell {
    root: PathBuf,
    data: PathBuf,
    core_exe: Option<PathBuf>,
    follow_windows: Mutex<bool>, // theme "System"
    glass: Mutex<bool>,
    glass_level: Mutex<u8>, // 0 = clear (most see-through) .. 100 = tinted (most solid), like iOS
    dark: Mutex<bool>,
    port: u16,
    token: String,
    hotkey_label: Mutex<String>,
    core: Mutex<Option<Child>>,
    dock: Mutex<Option<dock::Dock>>,
    quitting: Mutex<bool>,
}

// ------------------------------------------------------------------ helpers
fn root_dir() -> PathBuf {
    if let Ok(p) = std::env::var("MARGIN_ROOT") {
        return PathBuf::from(p);
    }
    // shell/ lives inside the project folder
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf()
}

/// The packed core shipped by the installer, if this is an installed copy.
fn installed_core() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    #[cfg(target_os = "windows")]
    {
        let core = exe.parent()?.join("core").join("margin-core.exe");
        return core.exists().then_some(core);
    }
    #[cfg(target_os = "macos")]
    {
        if let Some(resources) = exe.parent().and_then(|p| p.parent()).map(|p| p.join("Resources")) {
            let core = resources.join("core").join("margin-core");
            if core.exists() {
                return Some(core);
            }
        }
        let core = exe.parent()?.join("core").join("margin-core");
        return core.exists().then_some(core);
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        let core = exe.parent()?.join("core").join("margin-core");
        return core.exists().then_some(core);
    }
}

fn data_dir(installed: bool, root: &PathBuf) -> PathBuf {
    if let Ok(p) = std::env::var("MARGIN_DATA_DIR") {
        return PathBuf::from(p);
    }
    if installed {
        #[cfg(target_os = "windows")]
        {
            let base = std::env::var("APPDATA").map(PathBuf::from).unwrap_or_else(|_| root.clone());
            return base.join("Margin");
        }
        #[cfg(target_os = "macos")]
        {
            let base = std::env::var("HOME")
                .map(|h| PathBuf::from(h).join("Library").join("Application Support"))
                .unwrap_or_else(|_| root.clone());
            return base.join("Margin");
        }
        #[cfg(not(any(target_os = "windows", target_os = "macos")))]
        {
            return root.clone();
        }
    }
    root.join("data")
}

fn config(data: &PathBuf) -> serde_json::Value {
    std::fs::read_to_string(data.join("config.json"))
        .ok()
        .and_then(|s| serde_json::from_str(s.trim_start_matches('\u{feff}')).ok())
        .unwrap_or(serde_json::json!({}))
}

fn new_token() -> String {
    let mut buf = [0u8; 24];
    getrandom::getrandom(&mut buf).expect("random");
    buf.iter().map(|b| format!("{b:02x}")).collect()
}

fn pad(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("pad")
}

fn mode_file(data: &PathBuf) -> PathBuf {
    data.join("pad_mode.txt")
}

// ------------------------------------------------------ start with Windows / macOS
#[cfg(target_os = "windows")]
const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";

#[cfg(target_os = "windows")]
fn autostart_enabled() -> bool {
    use winreg::{enums::HKEY_CURRENT_USER, RegKey};
    let Ok(exe) = std::env::current_exe() else { return false };
    RegKey::predef(HKEY_CURRENT_USER)
        .open_subkey(RUN_KEY)
        .and_then(|k| k.get_value::<String, _>("Margin"))
        .map(|v| v.trim_matches('"').eq_ignore_ascii_case(&exe.to_string_lossy()))
        .unwrap_or(false)
}

#[cfg(target_os = "windows")]
fn set_autostart_value(on: bool) -> Result<(), String> {
    use winreg::{enums::HKEY_CURRENT_USER, RegKey};
    let (key, _) = RegKey::predef(HKEY_CURRENT_USER).create_subkey(RUN_KEY).map_err(|e| e.to_string())?;
    if on {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        key.set_value("Margin", &format!("\"{}\"", exe.display())).map_err(|e| e.to_string())
    } else {
        match key.delete_value("Margin") {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }
}

#[cfg(target_os = "macos")]
fn launch_agent_path() -> Option<PathBuf> {
    std::env::var("HOME")
        .ok()
        .map(|h| PathBuf::from(h).join("Library").join("LaunchAgents").join("dev.margin.pad.plist"))
}

#[cfg(target_os = "macos")]
fn autostart_enabled() -> bool {
    let (Some(plist), Ok(exe)) = (launch_agent_path(), std::env::current_exe()) else {
        return false;
    };
    std::fs::read_to_string(plist)
        .map(|s| s.contains(&exe.to_string_lossy().to_string()))
        .unwrap_or(false)
}

#[cfg(target_os = "macos")]
fn set_autostart_value(on: bool) -> Result<(), String> {
    let plist = launch_agent_path().ok_or("HOME not set")?;
    if on {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        let escaped = exe
            .to_string_lossy()
            .replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;");
        if let Some(parent) = plist.parent() {
            std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let body = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
             <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
             <plist version=\"1.0\"><dict>\n\
             <key>Label</key><string>dev.margin.pad</string>\n\
             <key>ProgramArguments</key><array><string>{escaped}</string></array>\n\
             <key>RunAtLoad</key><true/>\n\
             </dict></plist>\n"
        );
        std::fs::write(plist, body).map_err(|e| e.to_string())
    } else {
        match std::fs::remove_file(plist) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }
}

/// Accepts "ctrl+alt+space", "ctrl+alt+m", "alt+`" …
fn parse_hotkey(spec: &str) -> Option<Shortcut> {
    let parts: Vec<String> = spec
        .split('+')
        .map(|p| {
            let p = p.trim().to_lowercase();
            match p.as_str() {
                "ctrl" | "control" => "Control".to_string(),
                "alt" => "Alt".to_string(),
                "shift" => "Shift".to_string(),
                "win" | "super" | "cmd" | "command" => "Super".to_string(),
                "space" => "Space".to_string(),
                "`" => "Backquote".to_string(),
                s if s.len() == 1 && s.chars().all(|c| c.is_ascii_alphabetic()) => format!("Key{}", s.to_uppercase()),
                s if s.len() == 1 && s.chars().all(|c| c.is_ascii_digit()) => format!("Digit{s}"),
                s => s.to_string(),
            }
        })
        .collect();
    parts.join("+").parse::<Shortcut>().ok()
}

fn label(spec: &str) -> String {
    spec.split('+')
        .map(|p| if p == "`" { p.to_string() } else { let mut c = p.chars(); c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default() })
        .collect::<Vec<_>>()
        .join("+")
}

// --------------------------------------------------------------- the core
fn start_core(app: &AppHandle) {
    let s = app.state::<Shell>();
    let port = s.port.to_string();
    let (py, mut cmd) = match &s.core_exe {
        Some(core) => {
            let mut c = Command::new(core);
            c.args(["--headless", "--port", &port]).current_dir(core.parent().unwrap());
            (core.clone(), c)
        }
        None => {
            #[cfg(target_os = "windows")]
            let py = s.root.join(".venv").join("Scripts").join("pythonw.exe");
            #[cfg(not(target_os = "windows"))]
            let py = s.root.join(".venv").join("bin").join("python3");
            let mut c = Command::new(&py);
            c.args(["-m", "margin", "--headless", "--port", &port]).current_dir(&s.root);
            (py, c)
        }
    };
    cmd.env("MARGIN_DATA_DIR", &s.data)
        .env("MARGIN_TOKEN", &s.token)
        .env("MARGIN_PARENT_PID", std::process::id().to_string())
        .env("MARGIN_HOTKEY", s.hotkey_label.lock().unwrap().clone());
    #[cfg(target_os = "windows")]
    cmd.creation_flags(CREATE_NO_WINDOW);
    let child = cmd.spawn();
    match child {
        Ok(c) => *s.core.lock().unwrap() = Some(c),
        Err(e) => eprintln!("could not start the Python core ({}): {e}", py.display()),
    }
}

fn core_ready(port: u16) -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

/// Ask the core to shut down cleanly (it closes the open timeline entry), then make sure it's gone.
fn stop_core(app: &AppHandle) {
    let s = app.state::<Shell>();
    let addr: SocketAddr = ([127, 0, 0, 1], s.port).into();
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(500)) {
        let req = format!(
            "POST /api/quit HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nX-Margin-Token: {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
            s.port, s.token
        );
        let _ = stream.write_all(req.as_bytes());
        let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
        let mut sink = Vec::new();
        let _ = stream.read_to_end(&mut sink);
    }
    let child = s.core.lock().unwrap().take();
    if let Some(mut child) = child {
        let until = Instant::now() + Duration::from_secs(3);
        while Instant::now() < until {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = child.kill();
    }
}

/// Restart the core if it crashes; load the pad page once it answers.
fn watch_core(app: AppHandle) {
    std::thread::spawn(move || {
        let mut loaded = false;
        let mut restarts = 0;
        loop {
            let s = app.state::<Shell>();
            if *s.quitting.lock().unwrap() {
                return;
            }
            if !loaded && core_ready(s.port) {
                if let Some(w) = pad(&app) {
                    let url = format!("http://127.0.0.1:{}/{}", s.port, if *s.glass.lock().unwrap() { "?glass=1" } else { "" });
                    if let Ok(u) = tauri::Url::parse(&url) {
                        let _ = w.navigate(u);
                        loaded = true;
                    }
                }
            }
            let exited = match s.core.lock().unwrap().as_mut() {
                Some(c) => matches!(c.try_wait(), Ok(Some(_))),
                None => true,
            };
            if exited && restarts < 20 {
                restarts += 1;
                std::thread::sleep(Duration::from_secs(2));
                if *s.quitting.lock().unwrap() {
                    return;
                }
                start_core(&app);
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    });
}

// ------------------------------------------------------------- the window
fn apply_mode(app: &AppHandle, mode: &str) -> Result<String, String> {
    let s = app.state::<Shell>();
    {
        let mut d = s.dock.lock().unwrap();
        let d = d.as_mut().ok_or("pad not ready")?;
        d.set_mode(mode)?;
    }
    if mode == "strip" || mode == "docked" {
        let _ = std::fs::write(mode_file(&s.data), mode);
    }
    refresh_effects(app);
    if let Some(w) = pad(app) {
        let _ = w.eval(&format!("window.margin && margin.onMode({mode:?})"));
    }
    Ok(mode.to_string())
}

/// Frosted glass on the open pad and the side strip; the top island draws its own shape on a clear window.
fn refresh_effects(app: &AppHandle) {
    let s = app.state::<Shell>();
    let (glass, level) = (*s.glass.lock().unwrap(), *s.glass_level.lock().unwrap());
    let (island, mode) = {
        let d = s.dock.lock().unwrap();
        match d.as_ref() {
            Some(d) => (d.top, d.mode.clone()),
            None => return,
        }
    };
    let dark = *s.dark.lock().unwrap();
    if let Some(w) = pad(app) {
        // Windows 11 draws its own frosted material behind the window (it ignores a custom tint colour) and
        // picks the light or dark version from the window's theme: keep that in step with Margin's theme, or
        // a dark pad sits on light frost and turns muddy grey. The Clear..Tinted strength lives in the page.
        // With "System" the window must stay unset: the page reads Windows' light/dark through it, and a fixed
        // theme would hide the real one.
        let fixed = if *s.follow_windows.lock().unwrap() { None } else { Some(if dark { tauri::Theme::Dark } else { tauri::Theme::Light }) };
        let _ = w.set_theme(fixed);
        if !glass || (island && (mode == "strip" || mode == "tucked")) {
            let _ = w.set_effects(None::<tauri::utils::config::WindowEffectsConfig>);
        } else {
            let _ = w.set_effects(glass_effect(dark, level));
        }
    }
}

fn current_mode(app: &AppHandle) -> String {
    app.state::<Shell>().dock.lock().unwrap().as_ref().map(|d| d.mode.clone()).unwrap_or_else(|| "strip".into())
}

fn open_pad(app: &AppHandle, capture: bool) {
    let m = current_mode(app);
    if m == "strip" || m == "tucked" || m == "hidden" {
        let _ = apply_mode(app, "peek");
    }
    if let Some(w) = pad(app) {
        let _ = w.show();
        let _ = w.set_focus();
        if capture {
            let _ = w.eval("window.margin && margin.focusCapture()");
        }
    }
}

fn quit(app: &AppHandle) {
    {
        let s = app.state::<Shell>();
        *s.quitting.lock().unwrap() = true;
        let mut dock = s.dock.lock().unwrap();
        if let Some(d) = dock.as_mut() {
            d.unregister();
        }
    }
    stop_core(app);
    app.exit(0);
}

// --------------------------------------------------------------- commands
#[tauri::command]
fn set_mode(app: AppHandle, mode: String) -> Result<String, String> {
    apply_mode(&app, &mode)
}

#[tauri::command]
fn get_mode(app: AppHandle) -> String {
    current_mode(&app)
}

#[tauri::command]
fn focus_pad(app: AppHandle, capture: bool) {
    open_pad(&app, capture);
}

#[tauri::command]
fn open_data(app: AppHandle) {
    let dir = app.state::<Shell>().data.clone();
    #[cfg(target_os = "windows")]
    let _ = Command::new("explorer").arg(dir).spawn();
    #[cfg(target_os = "macos")]
    let _ = Command::new("open").arg(dir).spawn();
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    let _ = Command::new("xdg-open").arg(dir).spawn();
}

/// The page tells us light/dark so the frosted-glass tint matches.
#[tauri::command]
fn set_theme(app: AppHandle, dark: bool, system: bool) {
    *app.state::<Shell>().dark.lock().unwrap() = dark;
    *app.state::<Shell>().follow_windows.lock().unwrap() = system;
    refresh_effects(&app);
}

/// "top", "right" or "left" (from Settings); the page saves it, we move the window.
#[tauri::command]
fn set_placement(app: AppHandle, placement: String) -> Result<String, String> {
    {
        let s = app.state::<Shell>();
        let mut d = s.dock.lock().unwrap();
        d.as_mut().ok_or("pad not ready")?.set_placement(&placement)?;
    }
    refresh_effects(&app);
    let m = current_mode(&app);
    if let Some(w) = pad(&app) {
        let _ = w.eval(&format!("window.margin && margin.onMode({m:?})"));
    }
    Ok(placement)
}

/// Frosted glass behind the pad. The tint's strength follows the Clear..Tinted slider (like iOS 26.1):
/// clear lets the desktop show through, tinted is nearly solid and easiest to read.
fn glass_effect(dark: bool, level: u8) -> tauri::utils::config::WindowEffectsConfig {
    let a = (25.0 + (level.min(100) as f32) * 2.05) as u8; // 25..230
    let tint = if dark { Color(14, 14, 18, a) } else { Color(244, 244, 247, a) };
    #[cfg(target_os = "windows")]
    {
        return EffectsBuilder::new().effect(Effect::Acrylic).color(tint).build();
    }
    #[cfg(target_os = "macos")]
    {
        let eff = if dark { Effect::HudWindow } else { Effect::Popover };
        return EffectsBuilder::new().effect(eff).color(tint).build();
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        return EffectsBuilder::new().effect(Effect::Acrylic).color(tint).build();
    }
}

/// Settings: glass on/off and its strength, applied at once.
#[tauri::command]
fn set_glass(app: AppHandle, on: bool, level: u8) {
    {
        let s = app.state::<Shell>();
        *s.glass.lock().unwrap() = on;
        *s.glass_level.lock().unwrap() = level.min(100);
    }
    refresh_effects(&app);
}

/// Tasks › Board: draw the open pad wide while the board is showing, then go back.
#[tauri::command]
fn set_wide(app: AppHandle, wide: bool) -> Result<(), String> {
    let s = app.state::<Shell>();
    let mut dock = s.dock.lock().unwrap();
    let d = dock.as_mut().ok_or("pad not ready")?;
    if d.wide == wide {
        return Ok(());
    }
    d.wide = wide;
    let mode = d.mode.clone();
    if mode == "peek" || mode == "docked" {
        d.set_mode(&mode)?;
    }
    Ok(())
}

#[tauri::command]
fn get_autostart() -> bool {
    autostart_enabled()
}

#[tauri::command]
fn set_autostart(app: AppHandle, on: bool) -> Result<bool, String> {
    set_autostart_value(on)?;
    // Remember the choice in the data folder (it survives reinstalls) so startup can repair the entry.
    let _ = std::fs::write(app.state::<Shell>().data.join("autostart_decided"), if on { "on" } else { "off" });
    Ok(autostart_enabled())
}

#[tauri::command]
fn app_info(app: AppHandle) -> serde_json::Value {
    let s = app.state::<Shell>();
    serde_json::json!({
        "version": app.package_info().version.to_string(),
        "installed": s.core_exe.is_some(),
        "updates": updates::enabled(&app),
        "data": s.data.display().to_string(),
    })
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    quit(&app);
}

mod upgrade;
mod updates;

// ------------------------------------------------------------------- main
fn main() {
    #[cfg(windows)]
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--prepare-upgrade")) {
        std::process::exit(upgrade::prepare());
    }
    #[cfg(windows)]
    if upgrade::pending() {
        return;
    }

    let root = root_dir();
    let core_exe = installed_core();
    let data = data_dir(core_exe.is_some(), &root);
    let _ = std::fs::create_dir_all(&data);
    let cfg = config(&data);
    // An installed copy starts with Windows unless you turned that off in Settings. Re-check on every
    // start: uninstalling removes the Windows entry, and a reinstall must put it back (pointing at this exe).
    let marker = data.join("autostart_decided");
    let choice = std::fs::read_to_string(&marker).unwrap_or_default();
    if core_exe.is_some() && choice.trim() != "off" && !autostart_enabled() {
        if set_autostart_value(true).is_ok() {
            let _ = std::fs::write(&marker, "on");
        }
    }
    let port = cfg.get("port").and_then(|v| v.as_u64()).unwrap_or(47821) as u16;
    let strip = cfg.get("strip_width").and_then(|v| v.as_i64()).unwrap_or(56) as i32;
    let open = cfg.get("open_width").and_then(|v| v.as_i64()).filter(|w| *w != 380).unwrap_or(420) as i32; // 380 = before the redesign
    let placement = cfg.get("placement").and_then(|v| v.as_str()).unwrap_or("top").to_string();
    let theme = cfg.get("theme").and_then(|v| v.as_str()).unwrap_or("system").to_string();
    let autohide = cfg.get("island_autohide").and_then(|v| v.as_bool()).unwrap_or(false);
    let glass = cfg.get("glass").and_then(|v| v.as_bool()).unwrap_or(false);
    let glass_level = cfg.get("glass_intensity").and_then(|v| v.as_u64()).unwrap_or(55).min(100) as u8;
    let first_hotkey = cfg.get("hotkey").and_then(|v| v.as_str()).unwrap_or("ctrl+alt+space").to_string();

    let shell = Shell {
        root: root.clone(),
        data: data.clone(),
        core_exe,
        follow_windows: Mutex::new(theme == "system"),
        glass: Mutex::new(glass),
        glass_level: Mutex::new(glass_level),
        port,
        token: new_token(),
        hotkey_label: Mutex::new(String::new()),
        core: Mutex::new(None),
        dock: Mutex::new(None),
        quitting: Mutex::new(false),
        dark: Mutex::new(true),
    };

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| open_pad(app, false)))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(updates::Pending::default())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    // Hold Ctrl+Alt+R to talk: pressed starts recording, released transcribes and saves.
                    if parse_hotkey(VOICE_HOTKEY).as_ref() == Some(shortcut) {
                        let on = event.state() == ShortcutState::Pressed;
                        if let Some(w) = pad(app) {
                            let _ = w.eval(&format!("window.margin && margin.voiceKey && margin.voiceKey({on})"));
                        }
                        return;
                    }
                    if event.state() == ShortcutState::Pressed {
                        open_pad(app, true);
                    }
                })
                .build(),
        )
        .manage(shell)
        .invoke_handler(tauri::generate_handler![
            set_mode, get_mode, focus_pad, open_data, quit_app, set_theme, set_glass, set_wide, set_placement, get_autostart, set_autostart,
            app_info, updates::check_update, updates::download_update, updates::finish_update
        ])
        .setup(move |app| {
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory);

            let handle = app.handle().clone();

            // 1. Global shortcut: first one that's free.
            let mut choices = vec![first_hotkey.clone()];
            choices.extend(HOTKEYS.iter().map(|s| s.to_string()).filter(|s| *s != first_hotkey));
            let mut primary: Option<String> = None;
            for spec in choices {
                if let Some(sc) = parse_hotkey(&spec) {
                    if app.global_shortcut().register(sc).is_ok() {
                        *app.state::<Shell>().hotkey_label.lock().unwrap() = label(&spec);
                        primary = Some(spec);
                        break;
                    }
                }
            }
            // Hold-to-talk voice capture.
            if let Some(sc) = parse_hotkey(VOICE_HOTKEY) {
                if app.global_shortcut().register(sc).is_err() {
                    eprintln!("voice shortcut {VOICE_HOTKEY} is taken by another app");
                }
            }
            // Ctrl+Alt+M always works too (the shortcut Margin started with).
            if primary.as_deref() != Some("ctrl+alt+m") {
                if let Some(sc) = parse_hotkey("ctrl+alt+m") {
                    let _ = app.global_shortcut().register(sc);
                }
            }

            // 2. The pad window, docked to the screen edge.
            let mut builder = WebviewWindowBuilder::new(app, "pad", WebviewUrl::App("index.html".into()))
                .title("Margin Pad")
                .transparent(true)
                .initialization_script(&format!("window.__MARGIN_THEME = {theme:?};"))
                .decorations(false)
                .always_on_top(true)
                .skip_taskbar(true)
                .resizable(false)
                .shadow(false)
                .inner_size(strip as f64, 800.0)
                .min_inner_size(strip as f64, 200.0)
                .focused(false);
            if glass {
                // Windows acrylic: the pad blurs whatever is behind it (frosted glass).
                builder = builder.effects(glass_effect(true, glass_level));
            }
            let window = builder.build()?;
            #[cfg(target_os = "windows")]
            let d = {
                let hwnd = window.hwnd()?.0 as isize;
                dock::Dock::new(hwnd, &placement, strip, open)
            };
            #[cfg(target_os = "macos")]
            let d = dock::Dock::new(window.clone(), &placement, strip, open);
            d.tool_window();
            *app.state::<Shell>().dock.lock().unwrap() = Some(d);
            let saved = std::fs::read_to_string(mode_file(&data)).unwrap_or_default();
            let start = if saved.trim() == "docked" {
                "docked"
            } else if autohide && placement == "top" {
                "tucked"
            } else {
                "strip"
            };
            let _ = apply_mode(&handle, start);

            // Alt+F4 must not kill the pad; quit from the tray.
            let h2 = handle.clone();
            window.on_window_event(move |e| {
                if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                    if !*h2.state::<Shell>().quitting.lock().unwrap() {
                        api.prevent_close();
                    }
                }
            });

            // 3. Fullscreen apps / resolution changes.
            let h3 = handle.clone();
            std::thread::spawn(move || loop {
                std::thread::sleep(Duration::from_millis(1500));
                let s = h3.state::<Shell>();
                if *s.quitting.lock().unwrap() {
                    return;
                }
                let redone = s.dock.lock().unwrap().as_mut().map(|d| d.tick()).unwrap_or(false);
                if redone {
                    let m = current_mode(&h3);
                    if let Some(w) = pad(&h3) {
                        let _ = w.eval(&format!("window.margin && margin.onMode({m:?})"));
                    }
                }
            });

            // 4. Tray icon.
            let hk = app.state::<Shell>().hotkey_label.lock().unwrap().clone();
            let open_i = MenuItem::with_id(app, "open", "Open pad", true, None::<&str>)?;
            let cap_i = MenuItem::with_id(app, "capture", format!("Quick capture  ({hk})"), true, None::<&str>)?;
            let toggle_i = MenuItem::with_id(app, "toggle", "Hide / show pad", true, None::<&str>)?;
            let data_i = MenuItem::with_id(app, "data", "Open data folder", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "Quit Margin", true, None::<&str>)?;
            let sep1 = PredefinedMenuItem::separator(app)?;
            let sep2 = PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(app, &[&open_i, &cap_i, &toggle_i, &sep1, &data_i, &sep2, &quit_i])?;
            TrayIconBuilder::with_id("margin")
                .icon(Image::from_bytes(include_bytes!("../icons/tray.png"))?)
                .tooltip("Margin")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => open_pad(app, false),
                    "capture" => open_pad(app, true),
                    "toggle" => {
                        let next = if current_mode(app) == "hidden" { "strip" } else { "hidden" };
                        let _ = apply_mode(app, next);
                    }
                    "data" => open_data(app.clone()),
                    "quit" => quit(app),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        open_pad(tray.app_handle(), false);
                    }
                })
                .build(app)?;

            // 5. The Python core.
            start_core(&handle);
            watch_core(handle);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Margin");

    app.run(|app, event| {
        if let RunEvent::ExitRequested { api, code, .. } = event {
            // Closing the last window must not quit; only the tray's Quit does (code is set then).
            if code.is_none() && !*app.state::<Shell>().quitting.lock().unwrap() {
                api.prevent_exit();
            }
        }
    });
}
