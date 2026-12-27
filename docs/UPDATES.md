# Margin updates

Users of v0.5.11 and earlier install the first updater-enabled build manually. On Windows, quit Margin from the tray before running setup. On Mac, quit the app and replace Margin.app in Applications. Keep the existing profile folder.

Open Settings → Updates to check for a release. Daily checks are opt-in. GitHub receives a request for the public release manifest. No notes, activity history, tokens or settings are attached. Reminders and skipped versions are stored in the local webview. Manually checking shows skipped releases again.

Only **Update now** requests an installer. Margin rechecks the version, verifies its signature and checks for drafts and active work again before closing. Windows uses the in-place installer. On Mac, Tauri replaces the app bundle and restarts. A failed check or download leaves the running app intact.

## Profiles and recovery

Windows stores the installed profile under `%APPDATA%\Margin`. Mac uses `~/Library/Application Support/Margin`. An explicit `MARGIN_DATA_DIR` overrides those locations.

A completed upgrade snapshot is under `backups/upgrades/profile-<timestamp>` in the profile. It includes root files, SQLite sidecars, meetings, invoices and timesheets. It excludes backup history, logs and downloaded models. These local copies can include private settings. Treat them as sensitive. They are separate from the database-only Restore list.

If recovery is needed, quit Margin and keep a separate copy of the entire current profile. Recover into a clean profile directory from one complete snapshot. Keep the SQLite database and its associated journal or WAL files together. Never mix files from different snapshots or use a partial snapshot.

## Stable release setup

Use a dedicated [Tauri updater key pair](https://v2.tauri.app/plugin/updater/#signing-updates). This signature is independent of Windows publisher signing and Apple notarization. Generate the key once outside the repository with `cargo tauri signer generate -w <private-key-path>`. Protect it with a password and keep a secure offline backup. Changing the public key without a transition build breaks updates for existing installations.

Configure GitHub Actions for this repository.

| Setting | Type | Value |
| --- | --- | --- |
| MARGIN_UPDATER_PUBLIC_KEY | Variable | Contents of the public .pub file |
| TAURI_SIGNING_PRIVATE_KEY | Secret | Contents of the private key file |
| TAURI_SIGNING_PRIVATE_KEY_PASSWORD | Secret | Private key password |

Keep private keys and passwords out of the repository, logs and chat. The checked-in app config has no production key. Ordinary local builds disable in-app updates.

For a stable tag matching the app version, the release workflow embeds the public key and signs the Windows setup executable and both Mac app archives. Each platform tests its signed package before upload. The publish job requires all three builds, creates `latest.json` and publishes the manifest with the installers and archives. The DMGs are for manual installation. Mac-only prereleases do not update the stable feed.

## Validation

- Run `python -m pytest -q` and `node --test tests/updates.test.cjs` at the repository root.
- Run `cargo test --locked --bin margin` in `shell` to check platform selection and profile snapshots.
- On Windows run `python scripts/check_upgrade.py` after building the release shell.
- With `MARGIN_UPDATE_FILE` pointing to a staged package, its adjacent `.sig` file present and the public key variable set, run `cargo test --locked --test signature -- --ignored` in `shell`. The test uses Tauri to verify the package and reject altered bytes and an incorrect version. It never launches the installer.
