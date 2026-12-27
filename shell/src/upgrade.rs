//! Offline preparation for the Windows installer. Never start the core here.
use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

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

pub fn prepare() -> i32 {
    let Some(dir) = std::env::args_os().nth(2) else {
        return 1;
    };
    // A mapped executable cannot be opened for writing. Never truncate it or
    // let the installer's default force-close path interrupt a recording.
    for name in ["margin.exe", "core\\margin-core.exe"] {
        let path = Path::new(&dir).join(name);
        if let Err(e) = OpenOptions::new().write(true).share_mode(0).open(path) {
            if e.kind() != ErrorKind::NotFound {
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

fn snapshot(data: &Path) -> io::Result<()> {
    if !data.try_exists()? {
        return Ok(());
    }
    // Lock the database through the entire copy, including any uncheckpointed
    // WAL and rollback journal. Keep all root settings and pending restores.
    let db = data.join("margin.db");
    let _guard = if db.try_exists()? {
        Some(OpenOptions::new().read(true).share_mode(1).open(db)?)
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
        if info.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(io::Error::other("linked profile entry"));
        }
        let target = dst.join(name);
        if info.is_dir() {
            fs::create_dir(&target)?;
            copy_profile(&entry.path(), &target, false)?;
        } else {
            let mut source = OpenOptions::new()
                .read(true)
                .share_mode(1)
                .open(entry.path())?;
            let mut out = File::create_new(target)?;
            if io::copy(&mut source, &mut out)? != info.len() {
                return Err(io::Error::other("incomplete profile copy"));
            }
            out.sync_all()?;
        }
    }
    Ok(())
}
