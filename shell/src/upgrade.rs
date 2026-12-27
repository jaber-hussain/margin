//! Offline profile snapshots for the Windows installer and macOS updater.
use std::fs::{self, File, OpenOptions};
use std::io;
#[cfg(windows)]
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

#[cfg(windows)]
pub fn pending() -> bool {
    use windows_sys::Win32::{Foundation::CloseHandle, System::Threading::OpenMutexW};
    let name: Vec<_> = "Local\\dev.margin.pad.upgrade\0".encode_utf16().collect();
    unsafe {
        let handle = OpenMutexW(0x00100000, 0, name.as_ptr()); // SYNCHRONIZE
        if handle.is_null() {
            return false;
        }
        CloseHandle(handle);
        true
    }
}

#[cfg(windows)]
pub fn prepare() -> i32 {
    let Some(dir) = std::env::args_os().nth(2) else {
        return 1;
    };
    // A mapped executable cannot be opened for writing. Never truncate it or
    // let the installer's default force-close path interrupt a recording.
    for name in ["margin.exe", "core\\margin-core.exe"] {
        let path = Path::new(&dir).join(name);
        if let Err(e) = OpenOptions::new().write(true).share_mode(0).open(path) {
            if e.kind() != io::ErrorKind::NotFound {
                return 20;
            }
        }
    }
    let data = super::data_dir(true, &super::root_dir());
    if !data.is_absolute() || snapshot(&data).is_err() {
        return 1;
    }
    0
}

fn open_source(path: &Path) -> io::Result<File> {
    let mut options = OpenOptions::new();
    #[cfg(windows)]
    options.share_mode(1);
    options.read(true).open(path)
}

pub fn snapshot(data: &Path) -> io::Result<()> {
    if !data.try_exists()? {
        return Ok(());
    }
    // The core is offline. On Windows also deny writes through the entire copy,
    // including any uncheckpointed WAL and rollback journal.
    let db = data.join("margin.db");
    let _guard = if db.try_exists()? {
        Some(open_source(&db)?)
    } else {
        None
    };
    let folder = data.join("backups").join("upgrades");
    fs::create_dir_all(&folder)?;
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(io::Error::other)?
        .as_nanos();
    let stage = folder.join(format!(".partial-{stamp}"));
    fs::create_dir(&stage)?;
    copy_profile(data, &stage, true)?;
    fs::rename(stage, folder.join(format!("profile-{stamp}")))
}

fn copy_profile(src: &Path, dst: &Path, root: bool) -> io::Result<()> {
    #[cfg(windows)]
    use windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT;
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let name = entry.file_name();
        let info = entry.metadata()?;
        // Exclude backup history, logs and downloaded models.
        if root
            && info.is_dir()
            && !matches!(name.to_str(), Some("meetings" | "invoices" | "timesheets"))
        {
            continue;
        }
        #[cfg(windows)]
        let linked = info.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0;
        #[cfg(not(windows))]
        let linked = info.is_symlink();
        if linked {
            return Err(io::Error::other("linked profile entry"));
        }
        let target = dst.join(name);
        if info.is_dir() {
            fs::create_dir(&target)?;
            copy_profile(&entry.path(), &target, false)?;
        } else {
            let mut source = open_source(&entry.path())?;
            let mut out = File::create_new(target)?;
            if io::copy(&mut source, &mut out)? != info.len() {
                return Err(io::Error::other("incomplete profile copy"));
            }
            out.sync_all()?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snapshot_keeps_profile_and_omits_previous_backups() {
        let folder = tempfile::tempdir().unwrap();
        let data = folder.path();
        fs::create_dir(data.join("meetings")).unwrap();
        let files = [
            "margin.db",
            "margin.db-wal",
            "config.json",
            "pad_mode.txt",
            "autostart_decided",
            "meetings/call.wav",
        ];
        for name in files {
            fs::write(data.join(name), name).unwrap();
        }
        snapshot(data).unwrap();
        snapshot(data).unwrap();
        let copies = fs::read_dir(data.join("backups/upgrades"))
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .collect::<Vec<_>>();
        assert_eq!(copies.len(), 2);
        for copy in copies {
            assert!(!copy.join("backups").exists());
            for name in files {
                assert_eq!(fs::read_to_string(data.join(name)).unwrap(), name);
                assert_eq!(fs::read_to_string(copy.join(name)).unwrap(), name);
            }
        }
    }
}
