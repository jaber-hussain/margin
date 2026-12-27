fn main() {
    // The pad page is served by the local Python core (http://127.0.0.1:47821), a "remote" URL to
    // Tauri, so the commands it may call are listed here and granted in capabilities/default.json.
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&["set_mode", "get_mode", "focus_pad", "open_data", "quit_app", "set_theme", "set_glass", "set_wide", "set_placement", "get_autostart", "set_autostart", "app_info",
                "check_update", "download_update", "finish_update"]),
        ),
    )
    .expect("failed to run tauri-build");
}
