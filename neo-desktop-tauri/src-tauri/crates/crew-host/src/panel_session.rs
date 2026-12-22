//! Local state for a read-only conversation. The Core owns the logical lifecycle.

use super::*;
use std::fs::File;
use std::io::ErrorKind;
use std::os::fd::AsRawFd;
use std::os::unix::fs::MetadataExt;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Mode {
    Open,
    Resume,
    Aside,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Key {
    pub id: Uuid,
    pub thread_id: Uuid,
    pub agent_id: Uuid,
}

impl Key {
    fn valid(self) -> bool {
        !self.id.is_nil() && !self.thread_id.is_nil() && !self.agent_id.is_nil()
    }

    fn folder(self) -> String {
        format!(
            "panel-chat-{}-{}-{}",
            self.thread_id, self.agent_id, self.id
        )
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Dispatch {
    pub mode: Mode,
    pub id: Option<Uuid>,
    pub thread_id: Option<Uuid>,
    pub agent_id: Option<Uuid>,
    pub origin_assignment_id: Option<Uuid>,
    pub provider_session_id: Option<String>,
    pub zion_session_id: Option<String>,
    pub workdir: Option<PathBuf>,
    pub previous_base_sha: Option<String>,
    pub model: Option<String>,
}

impl Dispatch {
    pub fn key(&self) -> Option<Key> {
        let key = Key {
            id: self.id?,
            thread_id: self.thread_id?,
            agent_id: self.agent_id?,
        };
        key.valid().then_some(key)
    }

    pub fn valid(&self, assignment: Uuid) -> bool {
        let identified =
            self.key().is_some() && self.origin_assignment_id.is_some_and(|id| !id.is_nil());
        let resumable = self
            .provider_session_id
            .as_deref()
            .is_some_and(|id| bounded(id, 200))
            && self
                .zion_session_id
                .as_deref()
                .is_some_and(|id| bounded(id, 64))
            && self.workdir.as_ref().is_some_and(|path| path.is_absolute())
            && self.previous_base_sha.as_deref().is_none_or(valid_sha);
        let clean = self.provider_session_id.is_none()
            && self.zion_session_id.is_none()
            && self.workdir.is_none()
            && self.previous_base_sha.is_none();
        self.model
            .as_deref()
            .is_none_or(|value| bounded(value, 160))
            && match self.mode {
                Mode::Open => identified && clean && self.origin_assignment_id == Some(assignment),
                Mode::Resume => {
                    identified && resumable && self.origin_assignment_id != Some(assignment)
                }
                Mode::Aside => {
                    clean
                        && self.model.is_none()
                        && self.id.is_none()
                        && self.agent_id.is_none()
                        && self.thread_id.is_none()
                        && self.origin_assignment_id.is_none()
                }
            }
    }
}

fn bounded(value: &str, length: usize) -> bool {
    !value.is_empty() && value.len() <= length && !value.chars().any(char::is_control)
}

fn valid_sha(sha: &str) -> bool {
    matches!(sha.len(), 40 | 64) && sha.bytes().all(|byte| byte.is_ascii_hexdigit())
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Binding {
    pub origin: Uuid,
    pub repo: Option<Repo>,
    pub provider: String,
    pub profile: String,
    pub provider_session_id: String,
    pub zion_session_id: String,
    pub base_sha: Option<String>,
    pub model: Option<String>,
    pub effort: Option<String>,
}

pub(super) struct Lease {
    control: PathBuf,
    pub work: PathBuf,
    _lock: File,
}

fn child_dir(parent: &Path, name: &str) -> Result<PathBuf, String> {
    let path = parent.join(name);
    match fs::symlink_metadata(&path) {
        Ok(_) => {}
        Err(error) if error.kind() == ErrorKind::NotFound => {
            if let Err(error) = DirBuilder::new().mode(0o700).create(&path) {
                if error.kind() != ErrorKind::AlreadyExists {
                    return Err("Pasta da sessão da conversa indisponível".into());
                }
            }
        }
        Err(_) => return Err("Pasta da sessão da conversa indisponível".into()),
    }
    if paths::private_dir(&path)? != path {
        return Err("A pasta da sessão contém um link simbólico".into());
    }
    Ok(path)
}

impl Lease {
    pub fn acquire(root: &Path, domain: &str, key: Key) -> Result<Self, String> {
        if !paths::known_domain(domain) || !key.valid() {
            return Err("Sessão da conversa inválida".into());
        }
        let runs = child_dir(root, "runs")?;
        let sessions = child_dir(&runs, "panel-sessions")?;
        let control = child_dir(&child_dir(&sessions, domain)?, &key.folder())?;
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(control.join("lock"))
            .map_err(|_| "Trava da sessão indisponível")?;
        if !lock.metadata().is_ok_and(|meta| {
            meta.is_file() && meta.uid() == unsafe { libc::geteuid() } && meta.mode() & 0o077 == 0
        }) {
            return Err("Trava da sessão inválida".into());
        }
        if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
            return Err("A sessão da conversa tem um turno em andamento".into());
        }

        let worktrees = root.join("worktrees");
        let parent = worktrees.join(domain);
        for path in [&worktrees, &parent] {
            if let Err(error) = DirBuilder::new().mode(0o700).create(path) {
                if error.kind() != ErrorKind::AlreadyExists {
                    return Err("Pasta de consultas indisponível".into());
                }
            }
            if !path.is_dir() || path.canonicalize().ok().as_ref() != Some(path) {
                return Err("A pasta de consultas contém um link simbólico".into());
            }
        }
        let lease = Self {
            control,
            work: parent.join(key.folder()),
            _lock: lock,
        };
        lease.check_process()?;
        Ok(lease)
    }

    fn check_process(&self) -> Result<(), String> {
        let path = self.control.join("process-group");
        match path.symlink_metadata() {
            Err(error) if error.kind() == ErrorKind::NotFound => return Ok(()),
            Err(_) => return Err("Diário do grupo ACP indisponível".into()),
            Ok(_) => {}
        }
        let group = paths::private_file(&path)?
            .parse::<i32>()
            .ok()
            .filter(|id| *id > 1)
            .ok_or("Diário do grupo ACP inválido")?;
        if unsafe { libc::kill(-group, 0) } == 0
            || std::io::Error::last_os_error().raw_os_error() != Some(libc::ESRCH)
        {
            return Err("O Mac ainda não confirmou o fim do grupo ACP dessa sessão".into());
        }
        self.stopped()
    }

    pub fn started(&self, group: i32) -> Result<(), String> {
        if group <= 1 {
            return Err("Grupo ACP inválido".into());
        }
        write_private(
            &self.control.join("process-group"),
            group.to_string().as_bytes(),
        )
    }

    pub fn stopped(&self) -> Result<(), String> {
        fs::remove_file(self.control.join("process-group"))
            .map_err(|_| "Não foi possível atualizar o diário do grupo ACP".into())
    }

    pub fn credentials_dir(&self) -> PathBuf {
        self.control.join("review-profile")
    }

    pub fn binding(&self) -> Result<Binding, String> {
        self.check_open()?;
        serde_json::from_str(&paths::private_file(&self.control.join("binding.json"))?)
            .map_err(|_| "Vínculo local da sessão inválido".into())
    }

    pub fn save(&self, binding: &Binding) -> Result<(), String> {
        let tmp = self.control.join("binding.tmp");
        let _ = fs::remove_file(&tmp);
        let data = serde_json::to_vec(binding).map_err(|_| "Vínculo local da sessão inválido")?;
        write_private(&tmp, &data)?;
        fs::rename(tmp, self.control.join("binding.json"))
            .map_err(|_| "Não foi possível gravar o vínculo local da sessão".into())
    }

    fn check_open(&self) -> Result<(), String> {
        match self.control.join("closed").symlink_metadata() {
            Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
            _ => Err("A sessão da conversa já foi encerrada".into()),
        }
    }

    pub fn workspace(
        &self,
        repo: Option<&Repo>,
        base: Option<&str>,
        previous: Option<&Binding>,
    ) -> Result<(), String> {
        self.prepare_workspace(base, previous, |path| {
            if let (Some(repo), Some(sha)) = (repo, base) {
                paths::export_panel_commit(&repo.path, sha, path)?;
            }
            Ok(())
        })
    }

    pub fn workspace_resources(
        &self, composition: &workspace::Composition, origins: &[Repo], previous: Option<&Binding>,
    ) -> Result<(), String> {
        self.prepare_workspace(None, previous, |path| composition.export(origins, path))
    }

    fn prepare_workspace(
        &self, base: Option<&str>, previous: Option<&Binding>,
        populate: impl FnOnce(&Path) -> Result<(), String>,
    ) -> Result<(), String> {
        self.check_open()?;
        if let Some(binding) = previous {
            if paths::private_dir(&self.work)? != self.work {
                return Err("Pasta da sessão da conversa inválida".into());
            }
            if binding.base_sha.as_deref() == base {
                return Ok(());
            }
        } else if self.work.symlink_metadata().is_ok() {
            return Err("A sessão da conversa já tem uma cópia local".into());
        }

        // Prepare a complete new tree first. Never overlay the old tree: files deleted from Git must disappear.
        let staging = self.work.with_extension("next");
        let backup = self.work.with_extension("previous");
        create_dir(&staging)?;
        let staged = delegation::Snapshot(staging.clone());
        populate(&staged.0)?;
        if previous.is_some() {
            fs::rename(&self.work, &backup)
                .map_err(|_| "Não foi possível substituir a base da sessão")?;
        }
        if fs::rename(&staging, &self.work).is_err() {
            if previous.is_some() {
                let _ = fs::rename(&backup, &self.work);
            }
            return Err("Não foi possível publicar a nova base na pasta da sessão".into());
        }
        if previous.is_some() {
            remove_directory(&backup)?;
        }
        Ok(())
    }

    fn close(&self) -> Result<(), String> {
        let marker = self.control.join("closed");
        if marker
            .symlink_metadata()
            .is_err_and(|error| error.kind() == ErrorKind::NotFound)
        {
            write_private(&marker, b"closed")?;
        }
        for directory in [
            &self.work,
            &self.work.with_extension("next"),
            &self.work.with_extension("previous"),
            &self.credentials_dir(),
        ] {
            remove_directory(directory)?;
        }
        for file in [
            self.work.with_extension("index"),
            self.control.join("binding.json"),
            self.control.join("binding.tmp"),
        ] {
            match fs::remove_file(file) {
                Ok(()) => {}
                Err(error) if error.kind() == ErrorKind::NotFound => {}
                Err(_) => return Err("Não foi possível remover o diário privado da sessão".into()),
            }
        }
        Ok(())
    }
}

fn remove_directory(path: &Path) -> Result<(), String> {
    match path.symlink_metadata() {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        Ok(meta) if meta.is_dir() && paths::private_dir(path).ok().as_deref() == Some(path) => {
            fs::remove_dir_all(path).map_err(|_| "Não foi possível limpar a pasta da sessão".into())
        }
        _ => Err("Pasta da sessão contém um vínculo inesperado".into()),
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Close {
    protocol: u8,
    domain: String,
    key: Key,
}

pub(super) fn close(root: &Path, data: Value) -> Result<Value, String> {
    let request: Close =
        serde_json::from_value(data).map_err(|_| "Encerramento de sessão inválido")?;
    if request.protocol != PROTOCOL {
        return Err("Versão do protocolo da Oficina incompatível".into());
    }
    Lease::acquire(root, &request.domain, request.key)?.close()?;
    Ok(json!({"closed":true,"id":request.key.id}))
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Fixture(PathBuf);

    impl Fixture {
        fn new() -> Self {
            let root = std::env::temp_dir().join(format!("oficina-session-{}", Uuid::new_v4()));
            create_dir(&root).unwrap();
            Self(root.canonicalize().unwrap())
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn key() -> Key {
        Key {
            id: Uuid::new_v4(),
            agent_id: Uuid::new_v4(),
            thread_id: Uuid::new_v4(),
        }
    }

    #[test]
    fn reexports_at_the_same_path_and_closes_only_this_generation() {
        let fixture = Fixture::new();
        let repo = Repo {
            path: fixture.0.join("repo"),
            name: "fixture".into(),
            domain: "oficina".into(),
        };
        create_dir(&repo.path).unwrap();
        paths::git(&repo.path, &["init", "-q"]).unwrap();
        fs::write(repo.path.join("deleted.txt"), "old").unwrap();
        paths::git(&repo.path, &["add", "."]).unwrap();
        paths::git(&repo.path, &["commit", "-qm", "first"]).unwrap();
        let first = paths::git(&repo.path, &["rev-parse", "HEAD"]).unwrap();

        let key = key();
        let lease = Lease::acquire(&fixture.0, "oficina", key).unwrap();
        let cwd = lease.work.clone();
        lease.workspace(Some(&repo), Some(&first), None).unwrap();
        assert_eq!(fs::read_to_string(cwd.join("deleted.txt")).unwrap(), "old");
        assert!(Lease::acquire(&fixture.0, "oficina", key).is_err());
        lease
            .save(&Binding {
                origin: Uuid::new_v4(),
                repo: Some(repo.clone()),
                provider: "codex".into(),
                profile: "read".into(),
                provider_session_id: "external".into(),
                zion_session_id: "ses_fixture".into(),
                base_sha: Some(first),
                model: None,
                effort: None,
            })
            .unwrap();
        drop(lease);

        fs::remove_file(repo.path.join("deleted.txt")).unwrap();
        fs::write(repo.path.join("added.txt"), "new").unwrap();
        paths::git(&repo.path, &["add", "-A"]).unwrap();
        paths::git(&repo.path, &["commit", "-qm", "next"]).unwrap();
        let next = paths::git(&repo.path, &["rev-parse", "HEAD"]).unwrap();
        let resumed = Lease::acquire(&fixture.0, "oficina", key).unwrap();
        resumed
            .workspace(Some(&repo), Some(&next), Some(&resumed.binding().unwrap()))
            .unwrap();
        assert_eq!(resumed.work, cwd);
        assert!(!cwd.join("deleted.txt").exists());
        assert_eq!(fs::read_to_string(cwd.join("added.txt")).unwrap(), "new");
        assert!(!cwd.with_extension("previous").exists());
        create_dir(&resumed.credentials_dir()).unwrap();
        fs::write(resumed.credentials_dir().join("transcript"), "fixture").unwrap();

        let other_key = Key {
            id: Uuid::new_v4(),
            ..key
        };
        let other = Lease::acquire(&fixture.0, "oficina", other_key).unwrap();
        other.workspace(None, None, None).unwrap();
        let other_cwd = other.work.clone();
        drop(resumed);
        for _ in 0..2 {
            assert_eq!(
                close(
                    &fixture.0,
                    json!({"protocol":1,"domain":"oficina","key":key})
                )
                .unwrap(),
                json!({"closed":true,"id":key.id})
            );
        }
        let closed = Lease::acquire(&fixture.0, "oficina", key).unwrap();
        assert!(!closed.credentials_dir().exists());
        assert!(closed.workspace(None, None, None).is_err());
        assert!(!cwd.exists() && other_cwd.exists());
    }

    #[test]
    fn cleanup_defers_while_the_adapter_group_is_alive() {
        let fixture = Fixture::new();
        let key = key();
        let lease = Lease::acquire(&fixture.0, "oficina", key).unwrap();
        lease.workspace(None, None, None).unwrap();
        let process_record = lease.control.join("process-group");
        let work = lease.work.clone();
        lease.started(unsafe { libc::getpgrp() }).unwrap();
        drop(lease);
        let command = json!({"protocol":1,"domain":"oficina","key":key});
        assert!(close(&fixture.0, command.clone()).is_err());
        assert!(work.exists());
        fs::remove_file(process_record).unwrap();
        assert!(close(&fixture.0, command).is_ok());
    }
}
