//! Run the real updater against the staged release without contacting a server
//! or launching the installer. Only the app runtime is simulated.
use serde_json::json;
use std::{env, fs};
use tauri::test::{mock_builder, mock_context, noop_assets};
use tauri_plugin_updater::UpdaterExt;

#[test]
#[ignore = "requires a signed installer and release public key"]
fn release_signature() {
    let path = env::var("MARGIN_UPDATE_FILE").unwrap();
    let mut bytes = fs::read(&path).unwrap();
    let signature = fs::read_to_string(format!("{path}.sig")).unwrap();
    let mut context = mock_context(noop_assets());
    context.package_info_mut().version = "0.0.1".parse().unwrap();
    let mut config: serde_json::Value =
        serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
    let updater = &mut config["plugins"]["updater"];
    updater["pubkey"] = json!(env::var("MARGIN_UPDATER_PUBLIC_KEY").unwrap().trim());
    context
        .config_mut()
        .plugins
        .0
        .insert("updater".into(), updater.take());
    let app = mock_builder()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .build(context)
        .unwrap();
    let client = app.updater().unwrap();
    let platform = match (env::consts::OS, env::consts::ARCH) {
        ("windows", "x86_64") => "windows-x86_64",
        ("macos", "aarch64") => "darwin-aarch64",
        ("macos", "x86_64") => "darwin-x86_64",
        _ => panic!("unsupported build target"),
    };
    let manifest = |version: &str| {
        json!({
            "version": version,
            "platforms": { (platform): {"signature": signature.trim(), "url": "https://example.org/update"} }
        })
    };
    assert!(client.restore_update(manifest("0.0.1")).unwrap().is_none());
    let update = client
        .restore_update(manifest(env!("CARGO_PKG_VERSION")))
        .unwrap()
        .unwrap();
    update.verify(&bytes).unwrap();
    let mismatch = client.restore_update(manifest("999.0.0")).unwrap().unwrap();
    assert!(mismatch.verify(&bytes).is_err());
    bytes[0] ^= 1;
    assert!(update.verify(&bytes).is_err());
}
