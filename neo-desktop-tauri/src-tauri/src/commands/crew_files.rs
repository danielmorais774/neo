use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs,
    io::{Read, Write},
    path::{Component, Path, PathBuf},
    sync::{LazyLock, Mutex},
};
use tauri::{AppHandle, Manager};
use uuid::Uuid;

const MAX_BYTES: usize = 1024 * 1024;
static OPEN_FILES: LazyLock<Mutex<HashMap<Uuid, PathBuf>>> =
    LazyLock::new(|| Mutex::new(HashMap::new()));

#[derive(Deserialize)]
pub struct TextLink {
    domain: String,
    repo: Option<String>,
    path: PathBuf,
}

#[derive(Serialize)]
pub struct TextDocument {
    id: Uuid,
    path: PathBuf,
    text: String,
    revision: String,
}

fn is_text(path: &Path) -> bool {
    path.extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| {
            ["md", "markdown", "txt", "text"]
                .iter()
                .any(|kind| ext.eq_ignore_ascii_case(kind))
        })
}

fn read_text(path: &Path) -> Result<(String, String), String> {
    if !is_text(path) || !path.is_file() {
        return Err("Selecione um arquivo de texto ou Markdown.".into());
    }
    let mut bytes = Vec::new();
    fs::File::open(path)
        .and_then(|file| file.take(MAX_BYTES as u64 + 1).read_to_end(&mut bytes))
        .map_err(|error| format!("Não foi possível ler o arquivo: {error}"))?;
    if bytes.len() > MAX_BYTES {
        return Err("O editor aceita arquivos de até 1 MiB.".into());
    }
    let revision = format!("{:x}", Sha256::digest(&bytes));
    let text = String::from_utf8(bytes)
        .ok()
        .filter(|text| !text.contains('\0'))
        .ok_or("O arquivo precisa ser texto em UTF-8.")?;
    Ok((text, revision))
}

fn open_document(path: PathBuf) -> Result<TextDocument, String> {
    let (text, revision) = read_text(&path)?;
    let mut files = OPEN_FILES.lock().map_err(|_| "Editor indisponível.")?;
    let id = files
        .iter()
        .find_map(|(id, entry)| (entry == &path).then_some(*id))
        .unwrap_or_else(Uuid::new_v4);
    files.insert(id, path.clone());
    let text = text
        .strip_prefix('\u{feff}')
        .unwrap_or(&text)
        .replace("\r\n", "\n");
    Ok(TextDocument {
        id,
        path,
        text,
        revision,
    })
}

#[cfg(unix)]
fn resolve_link(link: TextLink, repos: Vec<(String, PathBuf)>) -> Result<PathBuf, String> {
    let target = match link.path.strip_prefix("~") {
        Ok(tail) => dirs::home_dir()
            .ok_or("Pasta do usuário indisponível.")?
            .join(tail),
        Err(_) => link.path,
    };
    let relative = target.is_relative();
    let mut matches = Vec::new();
    for (name, root) in repos {
        if relative && link.repo.as_ref().is_some_and(|wanted| wanted != &name) {
            continue;
        }
        let Ok(root) = root.canonicalize() else {
            continue;
        };
        let Ok(path) = root.join(&target).canonicalize() else {
            continue;
        };
        let Ok(part) = path.strip_prefix(&root) else {
            continue;
        };
        if part
            .components()
            .any(|component| matches!(component, Component::Normal(name) if name == ".git"))
        {
            continue;
        }
        if path.is_file() && !matches.contains(&path) {
            matches.push(path);
        }
    }
    match matches.as_slice() {
        [path] => Ok(path.clone()),
        [] => Err("Arquivo fora das pastas locais cadastradas para esta sala ou indisponível. Use Abrir arquivo para selecioná-lo no Mac.".into()),
        _ => Err("O caminho existe em mais de uma pasta. Selecione o arquivo no Mac.".into()),
    }
}

#[tauri::command]
pub async fn crew_open_text(
    app: AppHandle,
    link: Option<TextLink>,
) -> Result<Option<TextDocument>, String> {
    use tauri_plugin_dialog::DialogExt;

    #[cfg(unix)]
    let host = if link.is_some() {
        Some(crate::services::crew::host().await?)
    } else {
        None
    };
    tauri::async_runtime::spawn_blocking(move || {
        let path = if let Some(link) = link {
            #[cfg(unix)]
            {
                let repos = host
                    .ok_or("Host local indisponível.")?
                    .local_repo_paths(&link.domain)?;
                resolve_link(link, repos)?
            }
            #[cfg(not(unix))]
            {
                let _ = link;
                return Err("Selecione o arquivo pelo botão Abrir arquivo.".into());
            }
        } else {
            let Some(picked) = app
                .dialog()
                .file()
                .add_filter("Texto e Markdown", &["md", "markdown", "txt", "text"])
                .blocking_pick_file()
            else {
                return Ok(None);
            };
            picked
                .into_path()
                .map_err(|_| "Caminho de arquivo inválido.")?
                .canonicalize()
                .map_err(|_| "O arquivo selecionado não está mais disponível.")?
        };
        open_document(path).map(Some)
    })
    .await
    .map_err(|_| "A abertura do arquivo foi interrompida.")?
}

#[tauri::command]
pub async fn crew_open_plan_copy(
    app: AppHandle,
    id: Uuid,
    name: String,
    text: String,
) -> Result<TextDocument, String> {
    let root = app
        .path()
        .app_local_data_dir()
        .map_err(|error| error.to_string())?
        .join("oficina")
        .join("planos");
    tauri::async_runtime::spawn_blocking(move || open_plan_copy(&root, id, &name, &text))
        .await
        .map_err(|_| "A abertura do plano foi interrompida.")?
}

fn open_plan_copy(root: &Path, id: Uuid, name: &str, text: &str) -> Result<TextDocument, String> {
    let valid_name = name.strip_suffix(".md").is_some_and(|stem| {
        (1..=64).contains(&stem.len())
            && stem
                .bytes()
                .all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == b'-')
    });
    if !valid_name || text.is_empty() || text.len() > MAX_BYTES || text.contains('\0') {
        return Err("O plano não pode ser aberto como Markdown.".into());
    }
    let error =
        |error: std::io::Error| format!("Não foi possível abrir a cópia local do plano: {error}");
    fs::create_dir_all(root).map_err(error)?;
    let root = root.canonicalize().map_err(error)?;
    let revision = format!("{:x}", Sha256::digest(text.as_bytes()));
    let mut folder = root;
    for part in [id.to_string(), revision] {
        folder.push(part);
        match fs::create_dir(&folder) {
            Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => (),
            result => result.map_err(error)?,
        }
        if folder.canonicalize().map_err(error)? != folder || !folder.is_dir() {
            return Err("Pasta local do plano inválida.".into());
        }
    }
    let path = folder.join(name);
    if !path.exists() {
        // Publica a cópia inteira de uma vez, sem substituir uma cópia já editada.
        let temp = folder.join(format!(".neo-{}.tmp", Uuid::new_v4()));
        let file = private_temp(&temp).map_err(error)?;
        let result = (|| {
            let mut file = file;
            file.write_all(text.as_bytes())?;
            file.sync_all()?;
            match fs::hard_link(&temp, &path) {
                Err(err) if err.kind() == std::io::ErrorKind::AlreadyExists => Ok(()),
                result => result,
            }
        })();
        let _ = fs::remove_file(temp);
        result.map_err(error)?;
    }
    if path.canonicalize().map_err(error)? != path {
        return Err("Caminho local do plano inválido.".into());
    }
    open_document(path)
}

#[tauri::command]
pub async fn crew_open_in_vscode(id: Uuid) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = OPEN_FILES
            .lock()
            .map_err(|_| "Editor indisponível.")?
            .get(&id)
            .cloned()
            .ok_or("Abra o arquivo novamente antes de enviá-lo ao VS Code.")?;
        if !is_text(&path) || !path.is_file() || path.canonicalize().ok().as_ref() != Some(&path) {
            return Err("O arquivo local foi movido ou está indisponível.".into());
        }
        #[cfg(unix)]
        {
            crew_host::open_in_vscode(&path)
        }
        #[cfg(not(unix))]
        {
            std::process::Command::new("Code.exe")
                .env_remove("ELECTRON_RUN_AS_NODE")
                .arg(&path)
                .spawn()
                .map(|_| ())
                .map_err(|_| "Não foi possível abrir o Visual Studio Code.".into())
        }
    })
    .await
    .map_err(|_| "A abertura no VS Code foi interrompida.")?
}

#[tauri::command]
pub async fn crew_save_text(id: Uuid, revision: String, text: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let files = OPEN_FILES.lock().map_err(|_| "Editor indisponível.")?;
        let path = files
            .get(&id)
            .ok_or("Abra o arquivo novamente antes de salvar.")?;
        let conflict =
            "O arquivo mudou no disco. Copie suas alterações e reabra o arquivo antes de salvar.";
        if path.canonicalize().ok().as_ref() != Some(path) {
            return Err(conflict.into());
        }
        let (original, current_revision) = read_text(path)?;
        if current_revision != revision {
            return Err(conflict.into());
        }
        let mut text = if original.contains("\r\n") && !original.replace("\r\n", "").contains('\n')
        {
            text.replace('\n', "\r\n")
        } else {
            text
        };
        if original.starts_with('\u{feff}') {
            text.insert(0, '\u{feff}');
        }
        if text.len() > MAX_BYTES || text.contains('\0') {
            return Err("O editor aceita texto UTF-8 de até 1 MiB.".into());
        }
        replace_text(path, text.as_bytes())?;
        Ok(format!("{:x}", Sha256::digest(text.as_bytes())))
    })
    .await
    .map_err(|_| "A gravação do arquivo foi interrompida.")?
}

fn replace_text(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let parent = path.parent().ok_or("Pasta do arquivo inválida.")?;
    let temp = parent.join(format!(".neo-{}.tmp", Uuid::new_v4()));
    let permissions = fs::metadata(path)
        .map_err(|error| error.to_string())?
        .permissions();
    let mut file = private_temp(&temp)
        .map_err(|error| format!("Não foi possível salvar o arquivo: {error}"))?;
    let result = file
        .write_all(bytes)
        .and_then(|_| file.set_permissions(permissions))
        .and_then(|_| file.sync_all())
        .and_then(|_| fs::rename(&temp, path));
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result.map_err(|error| format!("Não foi possível salvar o arquivo: {error}"))
}

fn private_temp(path: &Path) -> std::io::Result<fs::File> {
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(path)
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    #[test]
    fn plan_copy_keeps_local_edits_and_separates_revisions() {
        let root = tempfile::tempdir().unwrap();
        let id = Uuid::new_v4();
        let name = "plano.md";
        let first = open_plan_copy(root.path(), id, name, "# Primeiro plano").unwrap();
        assert_eq!(first.text, "# Primeiro plano");
        fs::write(&first.path, "# Ajustado no editor").unwrap();
        let reopened = open_plan_copy(root.path(), id, name, "# Primeiro plano").unwrap();
        assert_eq!(reopened.path, first.path);
        assert_eq!(reopened.text, "# Ajustado no editor");
        let next = open_plan_copy(root.path(), id, name, "# Nova revisão").unwrap();
        assert_ne!(next.path, first.path);
        assert_eq!(next.text, "# Nova revisão");
        assert!(open_plan_copy(root.path(), id, "../fora.md", "inválido").is_err());
    }

    #[test]
    fn room_links_resolve_inside_registered_repos_without_guessing() {
        let fixture = tempfile::tempdir().unwrap();
        let first = fixture.path().join("first");
        let second = fixture.path().join("second");
        fs::create_dir(&first).unwrap();
        fs::create_dir(&second).unwrap();
        fs::write(first.join("README.md"), "first").unwrap();
        fs::write(second.join("README.md"), "second").unwrap();
        let outside = fixture.path().join("outside.md");
        fs::write(&outside, "outside").unwrap();
        symlink(&outside, first.join("redirect.md")).unwrap();
        let repos = vec![("first".into(), first.clone()), ("second".into(), second)];
        let link = |path: PathBuf, repo: Option<&str>| TextLink {
            domain: "test".into(),
            repo: repo.map(str::to_owned),
            path,
        };
        let readme = first.join("README.md").canonicalize().unwrap();

        assert_eq!(
            resolve_link(link("README.md".into(), Some("first")), repos.clone()).unwrap(),
            readme
        );
        assert_eq!(
            resolve_link(link(readme.clone(), None), repos.clone()).unwrap(),
            readme
        );
        assert!(resolve_link(link("README.md".into(), None), repos.clone()).is_err());
        assert!(resolve_link(link("redirect.md".into(), Some("first")), repos.clone()).is_err());
        assert!(resolve_link(link(outside, None), repos).is_err());
    }
}
