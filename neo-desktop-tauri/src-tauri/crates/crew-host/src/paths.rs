use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::Command;
use uuid::Uuid;

const PROFILE_VERSION: &str = "claude-acp-seatbelt-f4-1";

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum TreeScope {
    Work,
    Review,
    Panel,
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    #[serde(skip)]
    root: PathBuf,
    /// Logins declared in host.json. They keep credentials on disk after another account is selected.
    #[serde(skip)]
    host_profiles: Vec<PathBuf>,
    pub claude: PathBuf,
    pub node: PathBuf,
    pub adapter: PathBuf,
    pub profile: PathBuf,
    pub zion_url: String,
    pub repos: Vec<Repo>,
    #[serde(default)]
    reviewers: BTreeMap<String, Runtime>,
    #[serde(default)]
    external_verifications: Vec<VerificationSuite>,
    #[serde(default)]
    planner_verifications: Vec<VerificationSuite>,
    #[serde(default)]
    workspace_verifications: Vec<WorkspaceSuite>,
}

const DESCRIPTORS: &[&str] = &[include_str!("../../../crew/providers/codex.toml")];

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Runtime {
    pub binary: PathBuf,
    pub adapter: PathBuf,
    pub profile: PathBuf,
}

#[derive(Deserialize)]
struct Provider {
    provider: String,
    profile_env: String,
    review: ReviewPolicy,
}

#[derive(Deserialize)]
pub struct ReviewPolicy {
    pub agent: String,
    pub binary_env: String,
    pub mode: String,
    permission: String,
    pub extends: String,
}

pub struct Reviewer<'a> {
    pub runtime: &'a Runtime,
    pub profile_env: String,
    pub policy: ReviewPolicy,
    descriptor: &'static str,
}

impl Reviewer<'_> {
    pub fn limit_workspace(&self, settings: &mut Value, folder: &Path) -> Result<(), String> {
        let folder = folder.to_str().ok_or("Pasta da revisão precisa de caminho UTF-8")?;
        settings["permissions"][&self.policy.permission] = json!({
            "filesystem": {":root": "deny", ":minimal": "read", (folder): "read"}
        });
        Ok(())
    }

    pub fn settings(&self, cfg: &Config, root: &Path, home: &Path, journal: &Path, project_context: bool) -> Value {
        let mut paths = serde_json::Map::new();
        for path in [
            cfg.profile.clone(),
            self.runtime.profile.clone(),
            root.join("providers"),
            root.join("zion-tokens"),
            root.join("zion-read-tokens"),
            root.join("zion-host-tokens"),
            root.join("host.json"),
            root.join(crate::workspace::ORIGINS_DIR),
            root.join(crate::live_folder::FOLDERS_DIR),
            root.join("runs"),
            home.join(".ssh"),
            home.join(".codex"),
            home.join(".agents"),
            home.join(".claude"),
            home.join(".config"),
            home.join(".neo"),
            home.join(".git-credentials"),
            home.join("Library/Keychains"),
            PathBuf::from("/private/tmp"),
        ]
        .into_iter()
        .chain(
            cfg.reviewers
                .values()
                .map(|runtime| runtime.profile.clone()),
        )
        .chain(cfg.host_profiles.iter().cloned())
        // A provider that was never configured has no profile, and Codex refuses an empty path.
        .filter(|path| !path.as_os_str().is_empty())
        {
            paths.insert(path.to_string_lossy().into_owned(), json!("deny"));
        }
        paths.insert(journal.to_string_lossy().into_owned(), json!("deny"));
        if !project_context {
            let worktrees = fs::read_dir(root.join("worktrees")).into_iter().flatten()
                .filter_map(Result::ok).filter(|entry| entry.file_name() != "~direct");
            for path in [home.join("Documents"), home.join("Desktop"), home.join("Downloads")]
                .into_iter().chain(cfg.repos.iter().map(|repo| repo.path.clone()))
                .chain(worktrees.map(|entry| entry.path()))
            {
                paths.insert(path.to_string_lossy().into_owned(), json!("deny"));
            }
        }
        json!({
            "default_permissions":self.policy.permission, "approval_policy":"never",
            "permissions":{(self.policy.permission.clone()):{
                "extends":self.policy.extends, "filesystem":paths
            }},
        })
    }

    pub fn fingerprint(&self) -> Result<String, String> {
        let runtime = self.runtime;
        let versions = versions(&[&runtime.binary, &runtime.adapter])?;
        let bytes = serde_json::to_vec(&(
            self.descriptor,
            &runtime.binary,
            &runtime.adapter,
            &runtime.profile,
            versions,
        ))
        .map_err(|_| "Perfil de revisão inválido")?;
        Ok(format!("{:x}", Sha256::digest(bytes)))
    }
}

fn versions(files: &[&Path]) -> Result<Vec<(u64, i64, i64, u64)>, String> {
    files
        .iter()
        .map(|file| {
            fs::metadata(file).map(|meta| (meta.ino(), meta.mtime(), meta.mtime_nsec(), meta.len()))
        })
        .collect::<std::io::Result<_>>()
        .map_err(|_| "Runtime alterado durante a aprovação".into())
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Repo {
    pub domain: String,
    pub name: String,
    #[serde(default)]
    pub path: PathBuf,
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
pub struct Preview {
    pub base_sha: String,
    pub profile: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reviewer: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub external_checks: Option<ExternalChecks>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct VerificationSuite {
    domain: String,
    repo: String,
    commands: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WorkspaceSuite {
    // Names of the Mac registrations, including read-only inputs.
    repos: Vec<String>,
    commands: Vec<String>,
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ExternalChecks {
    pub suite_sha: String,
    pub count: usize,
}

pub fn private_dir(path: &Path) -> Result<PathBuf, String> {
    let meta = fs::symlink_metadata(path).map_err(|_| "Diretório privado indisponível")?;
    if !meta.is_dir()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.permissions().mode() & 0o077 != 0
    {
        return Err("O diretório de execução precisa pertencer ao usuário e ter modo 0700".into());
    }
    path.canonicalize()
        .map_err(|_| "Diretório privado inválido".into())
}

pub fn private_file(path: &Path) -> Result<String, String> {
    let meta = fs::symlink_metadata(path).map_err(|_| "Arquivo privado indisponível")?;
    if !meta.is_file()
        || meta.uid() != unsafe { libc::geteuid() }
        || meta.permissions().mode() & 0o077 != 0
    {
        return Err("O arquivo precisa pertencer ao usuário e ter modo 0600".into());
    }
    fs::read_to_string(path).map_err(|_| "Falha ao ler arquivo privado".into())
}

pub fn known_domain(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 41
        && value
            .bytes()
            .all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == b'-')
        && !value.starts_with('-')
        && value != "global"
}

impl Config {
    pub fn load(home: &Path) -> Result<Self, String> {
        let path = home.join("host.json");
        let mut cfg: Self = match path.symlink_metadata() {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Self::default(),
            _ => serde_json::from_str(&private_file(&path)?)
                .map_err(|_| "Configuração do host da Oficina inválida")?,
        };
        cfg.root = home.to_owned();
        cfg.host_profiles = std::iter::once(&cfg.profile)
            .chain(cfg.reviewers.values().map(|runtime| &runtime.profile))
            .cloned()
            .collect();
        crate::providers::apply(home, &mut cfg)?;
        Ok(cfg)
    }

    pub(super) fn codex_runtime(&self) -> Option<&Runtime> {
        self.reviewers.get("codex")
    }

    pub(super) fn set_codex_runtime(&mut self, runtime: Runtime) {
        self.reviewers.insert("codex".into(), runtime);
    }

    pub(super) fn validate_claude(&self) -> Result<(), String> {
        for executable in [&self.claude, &self.node, &self.adapter] {
            if !executable.is_absolute() || !executable.is_file() {
                return Err("Runtime Claude ACP não encontrado no caminho configurado".into());
            }
        }
        if !self.profile.is_absolute()
            || !self.profile.is_dir()
            || self.profile.starts_with(self.root.join("runs"))
        {
            return Err("Configure um perfil dedicado do Claude fora dos worktrees".into());
        }
        Ok(())
    }

    pub fn token(&self, home: &Path, domain: &str, read_only: bool) -> Result<String, String> {
        let (directory, purpose) = if read_only {
            ("zion-read-tokens", "leitura")
        } else {
            ("zion-tokens", "registro de sessões")
        };
        self.scoped_token(home, domain, directory, purpose)
    }

    pub fn host_token(&self, root: &Path, domain: &str) -> Result<String, String> {
        self.scoped_token(root, domain, "zion-host-tokens", "verificação")
    }

    fn scoped_token(
        &self,
        home: &Path,
        domain: &str,
        directory: &str,
        purpose: &str,
    ) -> Result<String, String> {
        if !known_domain(domain) {
            return Err("Domínio inválido".into());
        }
        let context = |error| format!("Credencial do Zion para {purpose} na sala #{domain}: {error}.");
        let path = private_dir(&home.join(directory)).map_err(context)?;
        let token = private_file(&path.join(domain))
            .map_err(context)?
            .trim()
            .to_owned();
        if token.len() < 32 || !token.bytes().all(|b| b.is_ascii_graphic()) {
            return Err(context("Token inválido".into()));
        }
        Ok(token)
    }

    pub fn reviewer(&self) -> Result<Reviewer<'_>, String> {
        let (name, runtime) = self
            .reviewers
            .iter()
            .next()
            .ok_or("Configure o runtime de revisão no Mac")?;
        if self.reviewers.len() != 1 {
            return Err("Configure um perfil de revisão para a Oficina".into());
        }
        let (descriptor, provider) = DESCRIPTORS
            .iter()
            .find_map(|descriptor| {
                let provider: Provider = toml::from_str(descriptor).ok()?;
                (provider.provider == *name).then_some((*descriptor, provider))
            })
            .ok_or("Descritor de revisão indisponível")?;
        if [&runtime.binary, &runtime.adapter]
            .iter()
            .any(|path| !path.is_absolute() || !path.is_file())
            || !runtime.profile.is_absolute()
            || private_dir(&runtime.profile)? != runtime.profile
            || self.profile.canonicalize().ok().as_ref() == Some(&runtime.profile)
        {
            return Err("Runtime ou perfil dedicado de revisão inválido".into());
        }
        Ok(Reviewer {
            runtime,
            profile_env: provider.profile_env,
            policy: provider.review,
            descriptor,
        })
    }

    pub(super) fn git_base(&self, repo: &Repo, scope: TreeScope) -> Result<String, String> {
        if !known_domain(&repo.domain) || !self.repos.contains(repo) || !repo.path.is_absolute() {
            return Err("Repositório não consta no cadastro local da sala".into());
        }
        let canonical = repo
            .path
            .canonicalize()
            .map_err(|_| "Repositório indisponível")?;
        if canonical != repo.path
            || git(&canonical, &["rev-parse", "--show-toplevel"])? != canonical.to_string_lossy()
        {
            return Err("A raiz Git precisa corresponder exatamente ao cadastro local".into());
        }
        let no_filter = git_status(
            &canonical,
            &[
                "config",
                "--local",
                "--includes",
                "--get-regexp",
                r"^(filter\.|core\.fsmonitor$|diff\.external$|diff\..*\.command$|merge\..*\.driver$)",
            ],
        )?;
        if no_filter.code() != Some(1) {
            return Err(
                "Revise filtros de Git e fsmonitor antes de habilitar este repositório".into(),
            );
        }
        let base_sha = git(&canonical, &["rev-parse", "--verify", "HEAD^{commit}"])?;
        validate_tree(&canonical, &base_sha, scope)?;
        Ok(base_sha)
    }

    pub fn inspect(&self, repo: &Repo, review: bool) -> Result<Preview, String> {
        let scope = if review { TreeScope::Review } else { TreeScope::Work };
        let base_sha = self.git_base(repo, scope)?;
        let (reviewer, target) = if review {
            (
                Some(self.reviewer()?.fingerprint()?),
                Some(git(&repo.path, &["symbolic-ref", "--short", "HEAD"])?),
            )
        } else {
            (None, None)
        };
        Ok(Preview {
            base_sha, profile: self.claude_fingerprint(PROFILE_VERSION)?,
            reviewer, target, external_checks: None,
        })
    }

    pub fn external_checks(&self, repo: &Repo) -> Result<(&[String], ExternalChecks), String> {
        Self::verification_suite(&self.external_verifications, repo)
    }

    pub fn planner_checks(&self, repo: &Repo) -> Result<(&[String], ExternalChecks), String> {
        Self::verification_suite(&self.planner_verifications, repo)
    }

    pub fn correction_checks(&self, repo: &Repo, optional: bool) -> Result<Option<ExternalChecks>, String> {
        if optional && !self.planner_verifications.iter().any(|suite| suite.domain == repo.domain && suite.repo == repo.name) {
            return Ok(None);
        }
        self.planner_checks(repo).map(|(_, checks)| Some(checks))
    }

    fn verification_suite<'a>(
        suites: &'a [VerificationSuite], repo: &Repo,
    ) -> Result<(&'a [String], ExternalChecks), String> {
        let mut matching = suites.iter()
            .filter(|suite| suite.domain == repo.domain && suite.repo == repo.name);
        let suite = matching.next().ok_or("Configure os testes deste repositório no Mac")?;
        if matching.next().is_some() {
            return Err("Há mais de uma suíte para o repositório".into());
        }
        Self::describe_suite(&suite.commands)
    }

    pub fn workspace_checks(&self, repos: &[Repo]) -> Result<(&[String], ExternalChecks), String> {
        let mut names: Vec<_> = repos.iter().map(|repo| repo.name.as_str()).collect();
        names.sort_unstable();
        let mut matches = self.workspace_verifications.iter().filter(|suite| {
            let mut configured: Vec<_> = suite.repos.iter().map(String::as_str).collect();
            configured.sort_unstable();
            configured == names
        });
        let suite = matches.next().ok_or("Configure a suíte desta composição no Mac")?;
        if matches.next().is_some() {
            return Err("Há mais de uma suíte para a composição".into());
        }
        Self::describe_suite(&suite.commands)
    }

    fn describe_suite(commands: &[String]) -> Result<(&[String], ExternalChecks), String> {
        if commands.is_empty() || commands.len() > 20
            || commands.iter().any(|cmd| cmd.trim().is_empty() || cmd.len() > 950
                || cmd.contains(['\0', '\n', '\r']))
        {
            return Err("Configuração dos testes inválida".into());
        }
        let bytes = serde_json::to_vec(commands).map_err(|_| "Testes inválidos")?;
        let checks = ExternalChecks {
            suite_sha: format!("{:x}", Sha256::digest(bytes)),
            count: commands.len(),
        };
        Ok((commands, checks))
    }

    pub fn inspect_external(&self, repo: &Repo) -> Result<Preview, String> {
        let mut scope = self.inspect(repo, true)?;
        scope.external_checks = Some(self.external_checks(repo)?.1);
        Ok(scope)
    }

    pub fn inspect_planner(&self, repo: &Repo) -> Result<Preview, String> {
        let mut scope = self.inspect(repo, true)?;
        scope.external_checks = Some(self.planner_checks(repo)?.1);
        Ok(scope)
    }

    pub fn claude_fingerprint(&self, version: &str) -> Result<String, String> {
        self.validate_claude()?;
        let versions = versions(&[&self.claude, &self.node, &self.adapter])?;
        let build = serde_json::to_vec(&(
            version,
            &self.claude,
            &self.node,
            &self.adapter,
            &self.profile,
            &self.zion_url,
            versions,
        ))
        .map_err(|_| "Perfil inválido")?;
        Ok(format!("{:x}", Sha256::digest(build)))
    }
}

pub(super) fn validate_tree(work: &Path, head: &str, scope: TreeScope) -> Result<(), String> {
    let tree = git(work, &["ls-tree", "-r", "-z", "--full-tree", head])?;
    for entry in tree.split_terminator('\0') {
        let (meta, path) = entry.split_once('\t').ok_or("Árvore Git inválida")?;
        if meta.starts_with("120000 ")
            || meta.starts_with("160000 ")
            || path.rsplit('/').enumerate().any(|(depth, name)| {
                let name = name.to_ascii_lowercase();
                let omitted_example = scope == TreeScope::Panel && depth == 0 && name == ".env.example";
                (name.starts_with(".env") && !omitted_example)
                    || (scope != TreeScope::Work && name == ".codex")
            })
        {
            return Err(
                "Árvore com links, submódulos ou configurações locais fora do escopo".into(),
            );
        }
    }
    Ok(())
}

pub fn check_candidate(work: &Path, task: Uuid, base: &str, head: &str) -> Result<(), String> {
    check_candidate_branch(work, &format!("crew/{task}"), base, head)
}

pub(super) fn check_candidate_branch(work: &Path, branch: &str, base: &str, head: &str) -> Result<(), String> {
    if work.canonicalize().ok().as_deref() != Some(work)
        || git(work, &["symbolic-ref", "--short", "HEAD"])? != branch
        || git(work, &["rev-parse", "HEAD"])? != head
        || !git(
            work,
            &[
                "status",
                "--porcelain",
                "--untracked-files=all",
                "--ignored=matching",
            ],
        )?
        .is_empty()
    {
        return Err("O worktree ou o SHA mudou depois da entrega".into());
    }
    git(work, &["merge-base", "--is-ancestor", base, head])?;
    validate_tree(work, head, TreeScope::Review)
}

pub fn merge(repo: &Repo, target: &str, base: &str, head: &str) -> Result<String, String> {
    let current = git(&repo.path, &["rev-parse", "HEAD"])?;
    if git(&repo.path, &["symbolic-ref", "--short", "HEAD"])? != target
        || !git(&repo.path, &["status", "--porcelain"])?.is_empty()
    {
        return Err("O checkout de destino mudou ou tem alterações locais".into());
    }
    if current != base {
        let parents = git(&repo.path, &["show", "-s", "--format=%P", "HEAD"])?;
        if parents == format!("{base} {head}") {
            return Ok(current);
        }
        return Err("A base do checkout mudou. É necessária uma nova revisão.".into());
    }
    git(&repo.path, &["merge-tree", "--write-tree", base, head])
        .map_err(|_| "Conflito na conferência do merge".to_owned())?;
    if git(&repo.path, &["rev-parse", "HEAD"])? != base
        || git(&repo.path, &["symbolic-ref", "--short", "HEAD"])? != target
        || !git(&repo.path, &["status", "--porcelain"])?.is_empty()
    {
        return Err("O checkout mudou durante a conferência do merge".into());
    }
    git(
        &repo.path,
        &[
            "merge",
            "--no-ff",
            "--no-edit",
            "--no-overwrite-ignore",
            head,
        ],
    )?;
    let merged = git(&repo.path, &["rev-parse", "HEAD"])?;
    if git(&repo.path, &["show", "-s", "--format=%P", &merged])? != format!("{base} {head}") {
        return Err("O Git não confirmou os pais esperados no merge".into());
    }
    Ok(merged)
}

fn git_command(dir: &Path, args: &[&str]) -> Command {
    let mut command = Command::new("/usr/bin/git");
    command
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_TERMINAL_PROMPT", "0")
        .args([
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=Neo Oficina",
            "-c",
            "user.email=oficina@localhost",
            "-c",
            "core.quotePath=false",
        ])
        .current_dir(dir)
        .args(args);
    command
}

pub fn git(dir: &Path, args: &[&str]) -> Result<String, String> {
    let output = git_command(dir, args)
        .output()
        .map_err(|_| "Git indisponível")?;
    if !output.status.success() {
        return Err(format!("Operação Git recusada ({})", args[0]));
    }
    let text = String::from_utf8(output.stdout).map_err(|_| "Resposta Git inválida")?;
    Ok(text.trim_end().to_owned())
}

pub fn migration_blob(work: &Path, base: &str, head: &str, path: &str) -> Result<String, String> {
    let entry = git(work, &["ls-tree", head, "--", path])?;
    if !entry.starts_with("100644 blob ") || entry == git(work, &["ls-tree", base, "--", path])? {
        return Err("O SQL precisa ser um arquivo regular alterado no commit revisado".into());
    }
    let object = format!("{head}:{path}");
    let size = git(work, &["cat-file", "-s", &object])?.parse::<usize>()
        .map_err(|_| "Tamanho de SQL inválido")?;
    if !(1..=16_384).contains(&size) {
        return Err("O SQL revisado excede o limite ou está vazio".into());
    }
    let output = git_command(work, &["cat-file", "blob", &object]).output()
        .map_err(|_| "SQL revisado indisponível")?;
    if !output.status.success() || output.stdout.len() != size {
        return Err("Não foi possível ler o SQL do commit revisado".into());
    }
    String::from_utf8(output.stdout).map_err(|_| "O SQL precisa estar em UTF-8".into())
}

fn git_status(dir: &Path, args: &[&str]) -> Result<std::process::ExitStatus, String> {
    git_command(dir, args)
        .output()
        .map(|result| result.status)
        .map_err(|_| "Git indisponível".into())
}

pub fn export_commit(work: &Path, head: &str, snapshot: &Path) -> Result<(), String> {
    export_tree(work, head, snapshot, false)
}

pub(super) fn export_panel_commit(work: &Path, head: &str, snapshot: &Path) -> Result<(), String> {
    export_tree(work, head, snapshot, true)
}

fn export_tree(work: &Path, head: &str, snapshot: &Path, omit_env_examples: bool) -> Result<(), String> {
    let prefix = format!("{}/", snapshot.display());
    let index = snapshot.with_extension("index");
    let mut read = git_command(work, &["read-tree", head]);
    read.env("GIT_INDEX_FILE", &index);
    if !read.status().is_ok_and(|status| status.success()) {
        return Err("Não foi possível ler a árvore do SHA revisado".into());
    }
    if omit_env_examples {
        let mut omit = git_command(work, &[
            "rm", "--cached", "--force", "--ignore-unmatch", "--quiet", "--",
            ":(glob,icase)**/.env.example",
        ]);
        omit.env("GIT_INDEX_FILE", &index);
        if !omit.status().is_ok_and(|status| status.success()) {
            return Err("Não foi possível excluir os modelos de ambiente da consulta".into());
        }
    }
    let mut checkout = git_command(
        work,
        &[
            "checkout-index",
            "--all",
            "--ignore-skip-worktree-bits",
            "--prefix",
            &prefix,
        ],
    );
    checkout.env("GIT_INDEX_FILE", &index);
    if !checkout.status().is_ok_and(|status| status.success()) {
        return Err("Não foi possível copiar a árvore do SHA revisado".into());
    }
    Ok(())
}

pub fn workspace(
    home: &Path,
    repo: &Repo,
    task: Uuid,
    base: &str,
) -> Result<(PathBuf, String), String> {
    let root = home.join("worktrees").join(&repo.domain);
    fs::create_dir_all(&root).map_err(|_| "Não foi possível criar a pasta dos worktrees")?;
    if root.canonicalize().ok().as_ref() != Some(&root) {
        return Err("A pasta dos worktrees contém um link simbólico".into());
    }
    let worktree = root.join(task.to_string());
    let branch = format!("crew/{task}");
    create_worktree(repo, &worktree, &branch, base)?;
    Ok((worktree, branch))
}

pub(super) fn create_worktree(repo: &Repo, worktree: &Path, branch: &str, base: &str) -> Result<(), String> {
    let location = worktree
        .to_str()
        .ok_or("Workspace precisa de caminho UTF-8")?;
    git(
        &repo.path,
        &["worktree", "add", "-b", branch, location, base],
    )?;
    Ok(())
}

pub fn commit(work: &Path, branch: &str, base: &str) -> Result<Option<String>, String> {
    commit_with_receipt(work, branch, base, |_| Ok(()))
}

pub fn commit_with_receipt(
    work: &Path, branch: &str, base: &str, prepare: impl FnOnce(&str) -> Result<(), String>,
) -> Result<Option<String>, String> {
    if git(work, &["symbolic-ref", "--short", "HEAD"])? != branch
        || git(work, &["rev-parse", "HEAD"])? != base
    {
        return Err("A base ou o branch da tarefa mudou".into());
    }
    git(work, &["add", "--all", "--", "."])?;
    git(work, &["diff", "--cached", "--check", "--no-ext-diff"])?;
    if git(work, &["diff", "--cached", "--name-only", "--no-ext-diff"])?.is_empty() {
        return Ok(None);
    }
    let tree = git(work, &["write-tree"])?;
    prepare(&tree)?;
    git(
        work,
        &["commit", "--no-verify", "-m", "Oficina: alteração aprovada"],
    )?;
    let head = git(work, &["rev-parse", "HEAD"])?;
    git(work, &["merge-base", "--is-ancestor", base, &head])?;
    if head == base || git(work, &["rev-parse", "HEAD^{tree}"])? != tree
        || !git(work, &["status", "--porcelain"])?.is_empty()
    {
        return Err("Não foi possível comprovar commit limpo no branch da tarefa".into());
    }
    Ok(Some(head))
}

pub fn editable(root: &Path, target: &Path) -> bool {
    let Ok(relative) = target.strip_prefix(root) else {
        return false;
    };
    if relative.as_os_str().is_empty() {
        return false;
    }
    let mut current = root.to_owned();
    for name in relative.components() {
        let std::path::Component::Normal(name) = name else {
            return false;
        };
        let lower = name.to_string_lossy().to_ascii_lowercase();
        if matches!(lower.as_str(), ".git" | ".claude" | ".codex" | ".mcp.json")
            || lower.starts_with(".env")
        {
            return false;
        }
        current.push(name);
        match fs::symlink_metadata(&current) {
            Ok(meta) if current == target && (!meta.is_file() || meta.nlink() != 1) => {
                return false
            }
            Ok(meta) if current != target && !meta.is_dir() => return false,
            Ok(_) => (),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
            Err(_) => return false,
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Fixture(PathBuf);
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn panel_exports_source_without_environment_examples() -> Result<(), String> {
        let root = Fixture(std::env::temp_dir().join(Uuid::new_v4().to_string()));
        let repo = root.0.join("repo");
        let snapshot = root.0.join("snapshot");
        fs::create_dir_all(repo.join("src")).map_err(|error| error.to_string())?;
        fs::create_dir(&snapshot).map_err(|error| error.to_string())?;
        git(&repo, &["init", "-b", "main"])?;
        for (path, contents) in [
            (".env.example", "template"),
            ("src/.ENV.Example", "another template"),
            ("src/app.py", "committed"),
        ] {
            fs::write(repo.join(path), contents).map_err(|error| error.to_string())?;
        }
        git(&repo, &["add", "--all"])?;
        git(&repo, &["commit", "-m", "templates and source"])?;
        let head = git(&repo, &["rev-parse", "HEAD"])?;
        assert!(validate_tree(&repo, &head, TreeScope::Review).is_err());
        assert!(validate_tree(&repo, &head, TreeScope::Work).is_err());
        validate_tree(&repo, &head, TreeScope::Panel)?;
        fs::write(repo.join("src/app.py"), "uncommitted").map_err(|error| error.to_string())?;
        export_panel_commit(&repo, &head, &snapshot)?;
        assert_eq!(fs::read_to_string(snapshot.join("src/app.py")).unwrap(), "committed");
        assert!(!snapshot.join(".env.example").exists());
        assert!(!snapshot.join("src/.ENV.Example").exists());
        assert_eq!(git(&repo, &["status", "--porcelain"])?.trim_start(), "M src/app.py");

        fs::write(repo.join("src/.env.local"), "fixture").map_err(|error| error.to_string())?;
        git(&repo, &["add", "src/.env.local"])?;
        git(&repo, &["commit", "-m", "local configuration"])?;
        let head = git(&repo, &["rev-parse", "HEAD"])?;
        assert!(validate_tree(&repo, &head, TreeScope::Panel).is_err());
        Ok(())
    }

    #[test]
    fn conflict_preflight_leaves_checkout_clean() -> Result<(), String> {
        let root = Fixture(std::env::temp_dir().join(Uuid::new_v4().to_string()));
        fs::create_dir(&root.0).map_err(|error| error.to_string())?;
        let dir = &root.0;
        git(dir, &["init", "-b", "main"])?;
        let change = |contents: &str| -> Result<String, String> {
            fs::write(dir.join("rule"), contents).map_err(|error| error.to_string())?;
            git(dir, &["add", "rule"])?;
            git(dir, &["commit", "-m", contents])?;
            git(dir, &["rev-parse", "HEAD"])
        };
        change("original")?;
        git(dir, &["checkout", "-b", "candidate"])?;
        let head = change("candidate")?;
        git(dir, &["checkout", "main"])?;
        let target = change("destination")?;
        let repo = Repo {
            domain: "fixture".into(),
            name: "fixture".into(),
            path: dir.clone(),
        };

        assert!(merge(&repo, "main", &target, &head).is_err());
        assert_eq!(git(dir, &["rev-parse", "HEAD"])?, target);
        assert_eq!(fs::read_to_string(dir.join("rule")).unwrap(), "destination");
        assert!(git(dir, &["status", "--porcelain"])?.is_empty());
        Ok(())
    }
}
