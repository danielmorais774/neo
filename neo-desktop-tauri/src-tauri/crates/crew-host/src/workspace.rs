//! The host keeps the origin of a resource in its private journal.
use super::{create_dir, paths, write_private, Config, Host, Repo};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashSet},
    fs,
    io::ErrorKind,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};
use uuid::Uuid;

pub(super) const ORIGINS_DIR: &str = "workspace-origins";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Selection {
    device_id: String,
    resources: Vec<Selected>,
}

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Selected {
    resource_id: Uuid,
    alias: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Composition {
    device_id: String,
    pub resources: Vec<Pinned>,
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Pinned {
    pub resource_id: Uuid,
    pub alias: String,
    pub sha: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct TaskSelection {
    device_id: String,
    edit: Selected,
    #[serde(default)]
    edit_more: Vec<Selected>,
    read: Vec<Selected>,
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct TaskComposition {
    device_id: String,
    pub edit: Pinned,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub edit_more: Vec<Pinned>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub edit_targets: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub composition_checks: Option<paths::ExternalChecks>,
    pub read: Vec<Pinned>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InspectTask {
    selection: TaskSelection,
    planner: bool,
    review: bool,
    correction: Option<crate::coordinator::Profiles>,
}

impl TaskComposition {
    pub fn edits(&self) -> impl Iterator<Item = &Pinned> {
        std::iter::once(&self.edit).chain(&self.edit_more)
    }

    pub fn coordinated(&self) -> bool {
        !self.edit_more.is_empty()
    }

    pub fn edit_repos(&self, root: &Path) -> Result<Vec<Repo>, String> {
        let repos = self.edits().map(|item| repo(root, &self.device_id, item.resource_id))
            .collect::<Result<Vec<_>, _>>()?;
        let mut git_dirs = HashSet::new();
        for repo in &repos {
            let directory = paths::git(&repo.path, &["rev-parse", "--path-format=absolute", "--git-common-dir"])?;
            if !git_dirs.insert(fs::canonicalize(directory).map_err(|_| "Cadastro Git inválido")?) {
                return Err("Escolha só um checkout editável por repositório Git".into());
            }
        }
        Ok(repos)
    }

    pub fn edit_repo(&self, root: &Path) -> Result<Repo, String> {
        validate_selection(
            self.edits().chain(&self.read)
                .map(|item| (item.resource_id, item.alias.as_str())),
        )?;
        if self.coordinated() != self.composition_checks.is_some()
            || self.edit_targets.len() != if self.coordinated() { self.edit_more.len() + 1 } else { 0 }
        {
            return Err("Destinos ou suíte da composição inválidos".into());
        }
        repo(root, &self.device_id, self.edit.resource_id)
    }

    pub fn readonly(&self) -> Composition {
        Composition {
            device_id: self.device_id.clone(),
            resources: self.read.clone(),
        }
    }
}

fn valid_alias(alias: &str) -> bool {
    alias.len() <= 48
        && alias
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
        && alias
            .bytes()
            .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, b'-' | b'_' | b'.'))
}

fn validate_selection<'a>(items: impl Iterator<Item = (Uuid, &'a str)>) -> Result<(), String> {
    let mut resources = HashSet::new();
    let mut aliases = HashSet::new();
    for (id, alias) in items {
        if id.is_nil()
            || !valid_alias(alias)
            || !resources.insert(id)
            || !aliases.insert(alias.to_ascii_lowercase())
        {
            return Err("A composição tem um recurso ou alias inválido".into());
        }
    }
    if resources.is_empty() || resources.len() > 16 {
        return Err("A composição excede o limite de repositórios do host".into());
    }
    Ok(())
}

fn repo(root: &Path, device: &str, id: Uuid) -> Result<Repo, String> {
    load_origin(root, id)?
        .filter(|origin| origin.available(device))
        .map(|origin| origin.repo)
        .ok_or_else(|| "A origem de um recurso está indisponível neste Mac".into())
}

impl Selection {
    pub fn resolve(&self, root: &Path, config: &Config) -> Result<Composition, String> {
        validate_selection(
            self.resources
                .iter()
                .map(|item| (item.resource_id, item.alias.as_str())),
        )?;
        let mut resources = Vec::new();
        for item in &self.resources {
            let repo = repo(root, &self.device_id, item.resource_id)?;
            let sha = config.git_base(&repo, paths::TreeScope::Panel)?;
            resources.push(Pinned {
                resource_id: item.resource_id,
                alias: item.alias.clone(),
                sha,
            });
        }
        Ok(Composition {
            device_id: self.device_id.clone(),
            resources,
        })
    }
}

impl Composition {
    pub fn origins(&self, root: &Path, config: &Config) -> Result<Vec<Repo>, String> {
        if self.resources.is_empty() {
            return Ok(Vec::new());
        }
        validate_selection(
            self.resources
                .iter()
                .map(|item| (item.resource_id, item.alias.as_str())),
        )?;
        self.resources
            .iter()
            .map(|item| {
                if !matches!(item.sha.len(), 40 | 64)
                    || !item.sha.bytes().all(|ch| ch.is_ascii_hexdigit())
                {
                    return Err("SHA do Workspace inválido".into());
                }
                let repo = repo(root, &self.device_id, item.resource_id)?;
                config.git_base(&repo, paths::TreeScope::Panel)?;
                paths::validate_tree(&repo.path, &item.sha, paths::TreeScope::Panel)?;
                Ok(repo)
            })
            .collect()
    }

    pub fn export(&self, origins: &[Repo], work: &Path) -> Result<(), String> {
        for (resource, repo) in self.resources.iter().zip(origins) {
            let temporary = work.join(format!(".export-{}", Uuid::new_v4()));
            create_dir(&temporary)?;
            let exported = paths::export_panel_commit(&repo.path, &resource.sha, &temporary);
            let _ = fs::remove_file(temporary.with_extension("index"));
            exported?;
            fs::rename(&temporary, work.join(&resource.alias))
                .map_err(|_| "Não foi possível publicar a cópia do repositório")?;
        }
        Ok(())
    }

    pub fn read_roots(&self, work: &Path) -> Result<Vec<PathBuf>, String> {
        self.resources
            .iter()
            .map(|item| {
                let folder = work.join(&item.alias);
                if paths::private_dir(&folder)? != folder {
                    return Err("Raiz de leitura do Workspace inválida".into());
                }
                Ok(folder)
            })
            .collect()
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Status {
    device_id: String,
    resource_ids: Vec<Uuid>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Registration {
    device_id: String,
    resource_id: Uuid,
    repo: Repo,
}

#[derive(Deserialize, Serialize, PartialEq, Eq)]
struct Origin {
    device_id: String,
    repo: Repo,
    volume: u64,
    inode: u64,
}

impl Origin {
    fn candidate_id(&self) -> Result<String, String> {
        // Match the sorted JSON descriptor used by workspace.candidates in the Core.
        let descriptor = BTreeMap::from([
            ("domain", self.repo.domain.as_str()),
            ("name", self.repo.name.as_str()),
            (
                "path",
                self.repo
                    .path
                    .to_str()
                    .ok_or("Caminho de repositório inválido")?,
            ),
        ]);
        let encoded =
            serde_json::to_vec(&descriptor).map_err(|_| "Origem do Workspace inválida")?;
        Ok(format!("{:x}", Sha256::digest(encoded)))
    }

    fn available(&self, device_id: &str) -> bool {
        if self.device_id != device_id
            || !self
                .repo
                .path
                .canonicalize()
                .is_ok_and(|path| path == self.repo.path)
        {
            return false;
        }
        fs::metadata(&self.repo.path).is_ok_and(|meta| {
            meta.is_dir() && meta.dev() == self.volume && meta.ino() == self.inode
        })
    }
}

fn load_origin(root: &Path, id: Uuid) -> Result<Option<Origin>, String> {
    let folder = root.join(ORIGINS_DIR);
    if fs::symlink_metadata(&folder).is_err_and(|error| error.kind() == ErrorKind::NotFound) {
        return Ok(None);
    }
    paths::private_dir(&folder)?;
    let file = folder.join(format!("{id}.json"));
    if fs::symlink_metadata(&file).is_err_and(|error| error.kind() == ErrorKind::NotFound) {
        return Ok(None);
    }
    serde_json::from_str(&paths::private_file(&file)?)
        .map(Some)
        .map_err(|_| "Origem do Workspace inválida".into())
}

impl Host {
    pub(super) fn inspect_workspace_task(&self, data: Value) -> Result<Value, String> {
        let request: InspectTask =
            serde_json::from_value(data).map_err(|_| "Workspace da tarefa inválido")?;
        let TaskSelection {
            device_id,
            edit,
            edit_more,
            read,
        } = request.selection;
        validate_selection(
            std::iter::once(&edit)
                .chain(&edit_more).chain(&read)
                .map(|item| (item.resource_id, item.alias.as_str())),
        )?;
        let config = Config::load(&self.root)?;
        let repo = repo(&self.root, &device_id, edit.resource_id)?;
        let mut approval = if let Some(profiles) = request.correction {
            if !request.planner {
                return Err("Escopo de correção incompatível".into());
            }
            crate::coordinator::inspect(&config, &repo, profiles, !edit_more.is_empty())?
        } else if request.planner && edit_more.is_empty() {
            config.inspect_planner(&repo)?
        } else {
            config.inspect(&repo, request.review)?
        };
        let read = if read.is_empty() {
            Vec::new()
        } else {
            Selection {
                device_id: device_id.clone(),
                resources: read,
            }
            .resolve(&self.root, &config)?
            .resources
        };
        let mut scope = TaskComposition {
            device_id,
            edit: Pinned {
                resource_id: edit.resource_id,
                alias: edit.alias,
                sha: approval.base_sha.clone(),
            },
            read,
            edit_more: Vec::new(),
            edit_targets: Vec::new(),
            composition_checks: None,
        };
        if !edit_more.is_empty() {
            scope.edit_targets.push(approval.target.clone().ok_or("A edição coordenada exige revisão")?);
            for selected in edit_more {
                let origin = self::repo(&self.root, &scope.device_id, selected.resource_id)?;
                let sha = config.git_base(&origin, paths::TreeScope::Review)?;
                let target = paths::git(&origin.path, &["symbolic-ref", "--short", "HEAD"])?;
                scope.edit_more.push(Pinned { resource_id: selected.resource_id, alias: selected.alias, sha });
                scope.edit_targets.push(target);
            }
            let mut repos = scope.edit_repos(&self.root)?;
            repos.extend(scope.readonly().origins(&self.root, &config)?);
            let checks = config.workspace_checks(&repos)?.1;
            if request.planner {
                approval.external_checks = Some(checks.clone());
            }
            scope.composition_checks = Some(checks);
        }
        Ok(json!({"workspace_multi_root": true, "workspace_multi_edit": true,
            "task_workspace": scope, "approval": approval}))
    }

    pub(super) async fn workspace_status(&self, data: Value) -> Result<Value, String> {
        let Status {
            device_id,
            resource_ids,
        } = serde_json::from_value(data).map_err(|_| "Consulta de Workspace inválida")?;
        let mut available = Vec::new();
        let mut heads = BTreeMap::new();
        let mut repo_candidates = BTreeMap::new();
        for id in resource_ids {
            let origin = load_origin(&self.root, id)?;
            if let Some(origin) = origin
                .as_ref()
                .filter(|origin| origin.device_id == device_id)
            {
                repo_candidates.insert(id, origin.candidate_id()?);
            }
            if let Some(origin) = origin.filter(|origin| origin.available(&device_id)) {
                available.push(id);
                if let Ok(sha) = paths::git(
                    &origin.repo.path,
                    &["rev-parse", "--verify", "HEAD^{commit}"],
                ) {
                    heads.insert(id, sha);
                }
            } else if crate::live_folder::available(&self.root, id, &device_id) {
                available.push(id);
            }
        }
        Ok(
            json!({"workspace_multi_root": true, "available": available, "heads": heads, "repo_candidates": repo_candidates,
            "providers": ["claude"], "live_folders": true, "live_folder_providers": crate::live_folder::PROVIDERS,
            "workspace_multi_edit": true}),
        )
    }

    pub(super) async fn register_workspace_repo(&self, data: Value) -> Result<Value, String> {
        let Registration {
            device_id,
            resource_id,
            repo,
        } = serde_json::from_value(data).map_err(|_| "Vínculo de repositório inválido")?;
        let _lock = self.workspace_origins.lock().await;
        if let Some(origin) = load_origin(&self.root, resource_id)? {
            if origin.repo == repo && origin.available(&device_id) {
                return Ok(json!({"resource_id": resource_id, "available": true}));
            }
            return Err("Este recurso já tem uma origem diferente no Mac".into());
        }
        Config::load(&self.root)?.git_base(&repo, paths::TreeScope::Panel)?;
        let meta = fs::metadata(&repo.path).map_err(|_| "Repositório indisponível no Mac")?;
        let origin = Origin {
            device_id,
            repo,
            volume: meta.dev(),
            inode: meta.ino(),
        };
        let folder = self.root.join(ORIGINS_DIR);
        if !folder.exists() {
            create_dir(&folder)?;
        }
        let folder = paths::private_dir(&folder)?;
        let file = folder.join(format!("{resource_id}.json"));
        let temp = folder.join(format!("{}.tmp", Uuid::new_v4()));
        let body = serde_json::to_vec(&origin).map_err(|_| "Origem do Workspace inválida")?;
        let saved = write_private(&temp, &body).and_then(|()| {
            // Publish a complete record without replacing an already registered origin.
            fs::hard_link(&temp, &file).map_err(|_| "Não foi possível cadastrar a origem".into())
        });
        let _ = fs::remove_file(temp);
        saved?;
        Ok(json!({"resource_id": resource_id, "available": true}))
    }
}

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use crate::delegation::Snapshot;
    use std::os::unix::fs::PermissionsExt;

    #[test]
    fn origin_candidate_matches_the_core_descriptor() {
        let origin = Origin {
            device_id: "mac".into(),
            repo: Repo {
                domain: "fixture".into(),
                name: "Repositório".into(),
                path: PathBuf::from("/fixture/Código"),
            },
            volume: 1,
            inode: 1,
        };
        assert_eq!(
            origin.candidate_id().unwrap(),
            "c72c47295544e7904152ba44af34d975b9a9e0221fc2e3c97a3f5c8e3ad27bd1"
        );
    }

    #[test]
    fn exports_distinct_commits_under_their_aliases() {
        let root = Snapshot(
            std::env::temp_dir()
                .canonicalize()
                .unwrap()
                .join(format!("workspace-export-{}", Uuid::new_v4())),
        );
        create_dir(&root.0).unwrap();
        let work = root.0.join("turn");
        create_dir(&work).unwrap();
        let mut origins = Vec::new();
        let mut resources = Vec::new();
        for alias in ["app", "biblioteca"] {
            let path = root.0.join(alias);
            create_dir(&path).unwrap();
            paths::git(&path, &["init", "-q"]).unwrap();
            fs::write(path.join("marker.txt"), alias).unwrap();
            fs::write(path.join(".env.example"), "EXAMPLE=1").unwrap();
            paths::git(&path, &["add", "--", "marker.txt", ".env.example"]).unwrap();
            paths::git(
                &path,
                &[
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.com",
                    "commit",
                    "-qm",
                    "Fixture",
                ],
            )
            .unwrap();
            let sha = paths::git(&path, &["rev-parse", "HEAD"]).unwrap();
            fs::write(path.join("marker.txt"), "uncommitted").unwrap();
            origins.push(Repo {
                domain: "fixture".into(),
                name: alias.into(),
                path,
            });
            resources.push(Pinned {
                resource_id: Uuid::new_v4(),
                alias: alias.into(),
                sha,
            });
        }
        let scope = Composition {
            device_id: "mac-a".into(),
            resources,
        };
        scope.export(&origins, &work).unwrap();
        assert_eq!(
            scope.read_roots(&work).unwrap(),
            vec![work.join("app"), work.join("biblioteca")]
        );
        assert_eq!(fs::read_dir(&work).unwrap().count(), 2);
        for alias in ["app", "biblioteca"] {
            assert_eq!(
                fs::read_to_string(work.join(alias).join("marker.txt")).unwrap(),
                alias
            );
            assert!(!work.join(alias).join(".env.example").exists());
        }
    }

    #[tokio::test]
    async fn origin_identity_is_private_and_pinned_to_the_checkout() {
        let home = std::env::temp_dir().canonicalize().unwrap();
        let root = Snapshot(home.join(format!("workspace-{}", Uuid::new_v4())));
        create_dir(&root.0).unwrap();
        let checkout = root.0.join("repo");
        create_dir(&checkout).unwrap();
        paths::git(&checkout, &["init", "-q"]).unwrap();
        paths::git(
            &checkout,
            &[
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.com",
                "commit",
                "-qm",
                "Fixture",
                "--allow-empty",
            ],
        )
        .unwrap();
        let runtime = root.0.join("runtime");
        write_private(&runtime, b"fixture").unwrap();
        let repo = json!({"domain": "fixture", "name": "repo", "path": checkout});
        let config = json!({"node": runtime, "claude": runtime, "adapter": runtime,
            "profile": root.0, "zion_url": "", "repos": [repo]});
        write_private(
            &root.0.join("host.json"),
            &serde_json::to_vec(&config).unwrap(),
        )
        .unwrap();
        let host = Host::new(home, root.0.clone()).unwrap();
        let id = Uuid::new_v4();
        let args = json!({"device_id": "mac-a", "resource_id": id, "repo": repo});
        let registered = host
            .handle("crew.workspace.register_repo", args.clone())
            .await
            .unwrap();
        assert_eq!(registered, json!({"resource_id": id, "available": true}));
        assert_eq!(
            host.handle("crew.workspace.register_repo", args)
                .await
                .unwrap(),
            registered
        );

        let file = root.0.join(ORIGINS_DIR).join(format!("{id}.json"));
        assert_eq!(
            fs::metadata(&file).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let status = host.handle(
            "crew.workspace.status",
            json!({"device_id": "mac-a", "resource_ids": [id]}),
        );
        let status = status.await.unwrap();
        assert_eq!(status["workspace_multi_root"], true);
        assert_eq!(status["available"], json!([id]));
        assert_eq!(status["heads"][id.to_string()].as_str().unwrap().len(), 40);
        let candidate_id = status["repo_candidates"][id.to_string()].as_str().unwrap();
        let other = host.handle(
            "crew.workspace.status",
            json!({"device_id": "mac-b", "resource_ids": [id]}),
        );
        let other = other.await.unwrap();
        assert_eq!(other["available"], json!([]));
        assert_eq!(other["repo_candidates"], json!({}));
        fs::rename(&checkout, root.0.join("original")).unwrap();
        create_dir(&checkout).unwrap();
        let replaced = host.handle(
            "crew.workspace.status",
            json!({"device_id": "mac-a", "resource_ids": [id]}),
        );
        let replaced = replaced.await.unwrap();
        assert_eq!(replaced["available"], json!([]));
        assert_eq!(replaced["repo_candidates"][id.to_string()], candidate_id);
    }
}
