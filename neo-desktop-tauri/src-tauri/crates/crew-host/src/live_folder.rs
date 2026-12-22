use super::{create_dir, paths, write_private, Host};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::ffi::{CStr, CString};
use std::fs::File;
use std::io::Read;
use std::os::fd::{AsRawFd, FromRawFd, IntoRawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use uuid::Uuid;

pub(super) const PROVIDERS: [&str; 2] = ["claude", "codex"];
pub(super) const FOLDERS_DIR: &str = "live-folder-origins";
const PATH_ERROR: &str = "Caminho fora da pasta autorizada ou indisponível";

#[derive(Deserialize, Serialize)]
struct Origin {
    path: PathBuf,
    device_id: String,
    volume: u64,
    inode: u64,
}

#[derive(Deserialize)]
#[serde(tag = "operation", rename_all = "snake_case", deny_unknown_fields)]
enum Operation {
    Read {
        path: String,
        max_bytes: usize,
    },
    List {
        path: String,
        page: usize,
        page_size: usize,
        max_entries: usize,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    resource_id: Uuid,
    device_id: String,
    request: Operation,
}

fn load(root: &Path, id: Uuid) -> Result<Origin, String> {
    let folder = paths::private_dir(&root.join(FOLDERS_DIR))?;
    serde_json::from_str(&paths::private_file(&folder.join(format!("{id}.json")))?)
        .map_err(|_| "Origem da pasta inválida".into())
}

fn open_at(parent: i32, name: &[u8], directory: bool) -> Result<File, String> {
    let name = CString::new(name).map_err(|_| PATH_ERROR)?;
    let flags = libc::O_RDONLY
        | libc::O_NOFOLLOW
        | libc::O_CLOEXEC
        | libc::O_NONBLOCK
        | if directory { libc::O_DIRECTORY } else { 0 };
    let fd = unsafe { libc::openat(parent, name.as_ptr(), flags) };
    if fd < 0 {
        return Err(PATH_ERROR.into());
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}

fn open_origin(origin: &Origin, device: &str) -> Result<File, String> {
    if origin.device_id != device {
        return Err("Origem indisponível neste Mac".into());
    }
    let fd = open_at(libc::AT_FDCWD, origin.path.as_os_str().as_bytes(), true)?;
    if !fd
        .metadata()
        .is_ok_and(|meta| meta.dev() == origin.volume && meta.ino() == origin.inode)
    {
        return Err("A origem da pasta mudou no Mac".into());
    }
    Ok(fd)
}

pub(super) fn available(root: &Path, id: Uuid, device: &str) -> bool {
    load(root, id)
        .and_then(|origin| open_origin(&origin, device))
        .is_ok()
}

fn allowed_component(part: &str) -> bool {
    !part.is_empty()
        && !part.starts_with('.')
        && !part.contains('\\')
        && !part.chars().any(char::is_control)
}

fn open_relative(mut file: File, path: &str, directory: bool) -> Result<File, String> {
    if directory && path.is_empty() {
        return Ok(file);
    }
    if path.len() > 1024 {
        return Err(PATH_ERROR.into());
    }
    let mut parts = path.split('/').peekable();
    while let Some(part) = parts.next() {
        if !allowed_component(part) {
            return Err(PATH_ERROR.into());
        }
        file = open_at(
            file.as_raw_fd(),
            part.as_bytes(),
            directory || parts.peek().is_some(),
        )?;
    }
    Ok(file)
}

fn text_extension(path: &str) -> bool {
    Path::new(path)
        .extension()
        .and_then(|item| item.to_str())
        .is_some_and(|extension| {
            matches!(
                extension.to_ascii_lowercase().as_str(),
                "txt" | "md" | "markdown"
            )
        })
}

fn read(file: File, path: &str, max_bytes: usize) -> Result<Value, String> {
    let metadata = file.metadata().map_err(|_| PATH_ERROR)?;
    if !text_extension(path) || !metadata.is_file() || metadata.nlink() != 1 {
        return Err("A pasta oferece somente arquivos regulares de texto e Markdown".into());
    }
    let cap = max_bytes.clamp(1, 262_144) as u64;
    if metadata.len() > cap {
        return Err("O arquivo excede o limite de leitura da pasta".into());
    }
    let mut bytes = Vec::new();
    (&file)
        .take(cap + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| PATH_ERROR)?;
    let after = file.metadata().map_err(|_| PATH_ERROR)?;
    if bytes.len() as u64 > cap
        || after.len() != bytes.len() as u64
        || after.mtime() != metadata.mtime()
        || after.mtime_nsec() != metadata.mtime_nsec()
        || after.nlink() != 1
    {
        return Err("O arquivo mudou durante a leitura ou excedeu o limite. Use Reler.".into());
    }
    let text = std::str::from_utf8(&bytes).map_err(|_| "O arquivo precisa ser texto UTF-8")?;
    if text
        .chars()
        .any(|ch| ch.is_control() && !matches!(ch, '\n' | '\r' | '\t'))
    {
        return Err("O arquivo precisa ser texto UTF-8".into());
    }
    let mtime: DateTime<Utc> = metadata.modified().map_err(|_| PATH_ERROR)?.into();
    Ok(
        json!({"text":text, "sha256":format!("{:x}", Sha256::digest(&bytes)), "mtime":mtime.to_rfc3339()}),
    )
}

struct Directory(*mut libc::DIR);
impl Drop for Directory {
    fn drop(&mut self) {
        unsafe { libc::closedir(self.0) };
    }
}

fn list(file: File, page: usize, page_size: usize, max_entries: usize) -> Result<Value, String> {
    let fd = file.as_raw_fd();
    let directory = unsafe { libc::fdopendir(fd) };
    if directory.is_null() {
        return Err(PATH_ERROR.into());
    }
    let _ = file.into_raw_fd();
    let directory = Directory(directory);
    let mut visible = Vec::new();
    for _ in 0..=max_entries.clamp(1, 10_000) {
        let entry = unsafe { libc::readdir(directory.0) };
        if entry.is_null() {
            visible.sort_by(|left: &(String, &str), right| left.0.cmp(&right.0));
            let size = page_size.clamp(1, 100);
            let offset = page.saturating_sub(1).saturating_mul(size);
            let next =
                (offset.saturating_add(size) < visible.len()).then_some(page.saturating_add(1));
            let entries: Vec<_> = visible
                .into_iter()
                .skip(offset)
                .take(size)
                .map(|(name, kind)| json!({"name": name, "kind": kind}))
                .collect();
            return Ok(json!({"entries": entries, "next_page": next}));
        }
        let name = unsafe { CStr::from_ptr((*entry).d_name.as_ptr()) };
        let Ok(name) = name.to_str() else { continue };
        if !allowed_component(name) {
            continue;
        }
        if let Ok(meta) = open_at(fd, name.as_bytes(), false)
            .and_then(|entry| entry.metadata().map_err(|_| PATH_ERROR.into()))
        {
            if meta.is_dir() {
                visible.push((name.to_owned(), "directory"));
            } else if meta.is_file() && meta.nlink() == 1 && text_extension(name) {
                visible.push((name.to_owned(), "text"));
            }
        }
    }
    Err("Há entradas demais neste diretório. Escolha uma subpasta.".into())
}

impl Host {
    /// Called by the local Desktop after its native folder chooser.
    pub async fn register_live_folder(
        &self,
        path: PathBuf,
        device_id: String,
    ) -> Result<Uuid, String> {
        let _lock = self.workspace_origins.lock().await;
        let path = path.canonicalize().map_err(|_| PATH_ERROR)?;
        let meta = open_at(libc::AT_FDCWD, path.as_os_str().as_bytes(), true)?
            .metadata()
            .map_err(|_| PATH_ERROR)?;
        let origin = Origin {
            path,
            device_id,
            volume: meta.dev(),
            inode: meta.ino(),
        };
        let journal = self.root.join(FOLDERS_DIR);
        if !journal.exists() {
            create_dir(&journal)?;
        }
        let id = Uuid::new_v4();
        let body = serde_json::to_vec(&origin).map_err(|_| "Origem da pasta inválida")?;
        write_private(
            &paths::private_dir(&journal)?.join(format!("{id}.json")),
            &body,
        )?;
        Ok(id)
    }

    pub(super) fn workspace_folder(&self, data: Value) -> Result<Value, String> {
        let request: Request =
            serde_json::from_value(data).map_err(|_| "Leitura de pasta inválida")?;
        let origin =
            load(&self.root, request.resource_id).map_err(|_| "Pasta indisponível neste Mac")?;
        let file = open_origin(&origin, &request.device_id)?;
        match request.request {
            Operation::Read { path, max_bytes } => {
                read(open_relative(file, &path, false)?, &path, max_bytes)
            }
            Operation::List {
                path,
                page,
                page_size,
                max_entries,
            } => list(
                open_relative(file, &path, true)?,
                page,
                page_size,
                max_entries,
            ),
        }
    }
}

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use crate::delegation::Snapshot;
    use std::fs;
    use std::os::unix::fs::symlink;

    #[tokio::test]
    async fn reads_the_current_content_and_rejects_links_and_non_text() {
        let home = std::env::temp_dir().canonicalize().unwrap();
        let temp = Snapshot(home.join(format!("neo-folder-test-{}", Uuid::new_v4())));
        create_dir(&temp.0).unwrap();
        let folder = temp.0.join("folder");
        create_dir(&folder).unwrap();
        fs::write(folder.join("contrato.md"), "versão 1").unwrap();
        fs::write(folder.join(".env"), "fixture").unwrap();
        fs::write(folder.join("large.txt"), "0".repeat(512)).unwrap();
        fs::write(temp.0.join("external.md"), "fixture").unwrap();
        symlink(temp.0.join("external.md"), folder.join("symlink.md")).unwrap();
        fs::hard_link(temp.0.join("external.md"), folder.join("hard.md")).unwrap();
        let host = Host::new(home, temp.0.clone()).unwrap();
        let id = host
            .register_live_folder(folder.clone(), "mac".into())
            .await
            .unwrap();
        let command = |path: &str| {
            json!({"resource_id":id,"device_id":"mac",
            "request":{"operation":"read","path":path,"max_bytes":128}})
        };
        let first = host.workspace_folder(command("contrato.md")).unwrap();
        fs::write(folder.join("contrato.md"), "versão 2").unwrap();
        let second = host.workspace_folder(command("contrato.md")).unwrap();
        assert_eq!(second["text"], "versão 2");
        assert_ne!(first["sha256"], second["sha256"]);
        for rejected in [
            "../external.md",
            "/contrato.md",
            "symlink.md",
            "hard.md",
            ".env",
            "large.txt",
        ] {
            assert!(
                host.workspace_folder(command(rejected)).is_err(),
                "{}",
                rejected
            );
        }
        let listing = host
            .workspace_folder(json!({"resource_id":id,"device_id":"mac",
            "request":{"operation":"list","path":"","page":1,"page_size":1,"max_entries":100}}))
            .unwrap();
        assert_eq!(
            listing["entries"],
            json!([{"name":"contrato.md","kind":"text"}])
        );
        assert_eq!(listing["next_page"], 2);
    }
}
