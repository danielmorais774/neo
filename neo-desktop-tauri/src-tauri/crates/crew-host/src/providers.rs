mod auth;

use crate::delegation::Snapshot;
use crate::panel;
use crate::paths::{private_dir, private_file, Config, Runtime};
use crate::{create_dir, needs_login, requests, write_private, Adapter, Host};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Output, Stdio};
use std::sync::atomic::AtomicBool;
use std::time::Duration;
use tokio::process::Command;
use tokio::sync::mpsc;
use tokio::time::timeout;
use uuid::Uuid;

const SCOPE: &str = if option_env!("NEO_DESKTOP_DEV").is_some() {
    "dev"
} else {
    "prod"
};
const CHECK_TIMEOUT: Duration = Duration::from_secs(6);

#[derive(Clone, Copy, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Provider {
    Claude,
    Codex,
}

const PROVIDERS: [Provider; 2] = [Provider::Claude, Provider::Codex];

impl Provider {
    fn cli(self) -> &'static str {
        match self {
            Self::Claude => "@anthropic-ai/claude-code",
            Self::Codex => "@openai/codex",
        }
    }

    fn acp(self) -> &'static str {
        match self {
            Self::Claude => "@agentclientprotocol/claude-agent-acp",
            Self::Codex => "@agentclientprotocol/codex-acp",
        }
    }

    fn profile_var(self) -> &'static str {
        match self {
            Self::Claude => "CLAUDE_CONFIG_DIR",
            Self::Codex => "CODEX_HOME",
        }
    }

    fn catalog(self) -> panel::Provider {
        match self {
            Self::Claude => panel::Provider::Claude,
            Self::Codex => panel::Provider::Codex,
        }
    }

    fn install_files(self, directory: &Path) -> (PathBuf, PathBuf) {
        let modules = directory.join("node_modules");
        let arch = if cfg!(target_arch = "aarch64") {
            "arm64"
        } else {
            "x64"
        };
        let target = if cfg!(target_arch = "aarch64") {
            "aarch64"
        } else {
            "x86_64"
        };
        let binary = match self {
            Self::Claude => {
                let native =
                    modules.join(format!("@anthropic-ai/claude-code-darwin-{arch}/claude"));
                if native.is_file() {
                    native
                } else {
                    modules.join(".bin/claude")
                }
            }
            Self::Codex => modules.join(format!(
                "@openai/codex-darwin-{arch}/vendor/{target}-apple-darwin/bin/codex"
            )),
        };
        (binary, modules.join(self.acp()).join("dist/index.js"))
    }

    fn paths(self, cfg: &Config) -> Option<(&Path, &Path, &Path)> {
        match self {
            Self::Claude => Some((&cfg.claude, &cfg.adapter, &cfg.profile)),
            Self::Codex => cfg.codex_runtime().map(|runtime| {
                (
                    runtime.binary.as_path(),
                    runtime.adapter.as_path(),
                    runtime.profile.as_path(),
                )
            }),
        }
    }
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Action {
    Status,
    Latest {
        provider: Provider,
    },
    Install {
        provider: Provider,
        cli: String,
        adapter: String,
    },
    Authorize {
        provider: Provider,
        flow: Uuid,
    },
    CancelAuthorization {
        flow: Uuid,
    },
    SubmitAuthorizationCode {
        flow: Uuid,
        code: String,
    },
    Disconnect {
        provider: Provider,
    },
    Test {
        provider: Provider,
    },
}

pub(super) struct Login {
    id: Uuid,
    provider: Provider,
    commands: mpsc::Sender<auth::Input>,
}

#[derive(Default, Deserialize, Serialize)]
struct Settings {
    claude: Selection,
    codex: Selection,
}

#[derive(Default, Deserialize, Serialize)]
struct Selection {
    runtime: Option<Uuid>,
    profile: Option<Uuid>,
}

impl Settings {
    fn get(&self, provider: Provider) -> &Selection {
        match provider {
            Provider::Claude => &self.claude,
            Provider::Codex => &self.codex,
        }
    }

    fn get_mut(&mut self, provider: Provider) -> &mut Selection {
        match provider {
            Provider::Claude => &mut self.claude,
            Provider::Codex => &mut self.codex,
        }
    }
}

fn settings_dir(root: &Path) -> PathBuf {
    root.join("providers").join(SCOPE)
}

fn prepare_settings(root: &Path) -> Result<PathBuf, String> {
    let directory = settings_dir(root);
    for path in [root.join("providers"), directory.clone()] {
        match path.symlink_metadata() {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                if let Err(error) = create_dir(&path) {
                    if !path.is_dir() {
                        return Err(error);
                    }
                }
            }
            _ => {}
        }
        private_dir(&path)?;
    }
    Ok(directory)
}

fn read_settings(directory: &Path) -> Result<Settings, String> {
    let path = directory.join("settings.json");
    match path.symlink_metadata() {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(Settings::default()),
        _ => {
            private_dir(directory)?;
            serde_json::from_str(&private_file(&path)?)
                .map_err(|_| "Configuração dos provedores inválida".into())
        }
    }
}

fn save_settings(directory: &Path, settings: &Settings) -> Result<(), String> {
    let temporary = directory.join(format!("settings-{}.tmp", Uuid::new_v4()));
    let data = serde_json::to_vec(settings).map_err(|_| "Configuração dos provedores inválida")?;
    write_private(&temporary, &data)?;
    fs::rename(&temporary, directory.join("settings.json")).map_err(|_| {
        let _ = fs::remove_file(temporary);
        "Não foi possível ativar a configuração dos provedores".into()
    })
}

fn node_path(current: &Path) -> Option<PathBuf> {
    let bin = ["node", "npm"];
    let home = std::env::var_os("HOME").map(PathBuf::from);
    let nvm = home.as_ref().and_then(|home| {
        let versions = fs::read_dir(home.join(".nvm/versions/node")).ok()?;
        versions
            .flatten()
            .filter_map(|entry| {
                let name = entry.file_name();
                let version = parse_version(name.to_str()?.strip_prefix('v')?)?;
                let folder = entry.path().join("bin");
                bin.iter()
                    .all(|file| folder.join(file).is_file())
                    .then_some((version, folder))
            })
            .max_by_key(|(version, _)| *version)
            .map(|(_, folder)| folder)
    });
    [
        current.parent().map(Path::to_path_buf),
        Some("/opt/homebrew/bin".into()),
        Some("/usr/local/bin".into()),
        home.map(|home| home.join(".local/bin")),
        nvm,
    ]
    .into_iter()
    .flatten()
    .find(|folder| folder.is_absolute() && bin.iter().all(|file| folder.join(file).is_file()))
    .map(|folder| folder.join("node"))
}

pub(super) fn apply(root: &Path, cfg: &mut Config) -> Result<(), String> {
    let directory = settings_dir(root);
    let settings = read_settings(&directory)?;
    if !cfg.node.is_file() || settings.claude.runtime.is_some() || settings.codex.runtime.is_some()
    {
        if let Some(path) = node_path(&cfg.node) {
            cfg.node = path;
        }
    }
    for provider in PROVIDERS {
        apply_provider(&directory, provider, settings.get(provider), cfg);
    }
    Ok(())
}

fn apply_provider(directory: &Path, provider: Provider, selection: &Selection, cfg: &mut Config) {
    let mut paths = provider
        .paths(cfg)
        .map(|(binary, adapter, profile)| {
            (binary.to_owned(), adapter.to_owned(), profile.to_owned())
        })
        .unwrap_or_default();
    if let Some(generation) = selection.runtime {
        (paths.0, paths.1) =
            provider.install_files(&directory.join(format!("runtime-{generation}")));
    }
    if let Some(profile) = selection.profile {
        paths.2 = directory.join(format!("profile-{profile}"));
    }
    match provider {
        Provider::Claude => {
            (cfg.claude, cfg.adapter, cfg.profile) = paths;
        }
        Provider::Codex if !paths.0.as_os_str().is_empty() => {
            cfg.set_codex_runtime(Runtime {
                binary: paths.0,
                adapter: paths.1,
                profile: paths.2,
            });
        }
        Provider::Codex => {}
    }
}

fn parse_version(value: &str) -> Option<[u32; 3]> {
    let parts: Vec<_> = value.split('.').collect();
    if parts.len() != 3
        || parts.iter().any(|part| {
            part.is_empty() || part.len() > 9 || !part.bytes().all(|byte| byte.is_ascii_digit())
        })
    {
        return None;
    }
    Some([
        parts[0].parse().ok()?,
        parts[1].parse().ok()?,
        parts[2].parse().ok()?,
    ])
}

fn version_spec(value: &str) -> bool {
    value == "latest" || parse_version(value).is_some()
}

fn environment(home: &Path, node: &Path) -> Vec<(&'static str, String)> {
    vec![
        ("HOME", home.to_string_lossy().into_owned()),
        (
            "PATH",
            format!(
                "{}:/usr/bin:/bin:/usr/sbin:/sbin",
                node.parent()
                    .unwrap_or_else(|| Path::new("/usr/bin"))
                    .display()
            ),
        ),
        ("DISABLE_AUTOUPDATER", "1".into()),
        ("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1".into()),
    ]
}

fn cli_environment(
    home: &Path,
    node: &Path,
    provider: Provider,
    profile: &Path,
) -> Vec<(&'static str, String)> {
    let mut env = environment(home, node);
    env.push((
        provider.profile_var(),
        profile.to_string_lossy().into_owned(),
    ));
    env
}

fn local_command(binary: &Path, directory: &Path, env: Vec<(&'static str, String)>) -> Command {
    let mut command = std::process::Command::new(binary);
    command
        .current_dir(directory)
        .env_clear()
        .envs(env)
        .process_group(0)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut command = Command::from(command);
    command.kill_on_drop(true);
    command
}

async fn run(mut command: Command, duration: Duration) -> Option<Output> {
    let child = command.spawn().ok()?;
    let pid = child.id();
    match timeout(duration, child.wait_with_output()).await {
        Ok(result) => result.ok(),
        Err(_) => {
            if let Some(pid) = pid {
                unsafe {
                    libc::kill(-(pid as libc::pid_t), libc::SIGKILL);
                }
            }
            None
        }
    }
}

async fn version(binary: &Path, home: &Path, node: &Path) -> Option<String> {
    if !binary.is_absolute() || !binary.is_file() {
        return None;
    }
    let mut process = local_command(binary, home, environment(home, node));
    process.arg("--version");
    let output = run(process, CHECK_TIMEOUT).await?;
    if !output.status.success() {
        return None;
    }
    String::from_utf8_lossy(&output.stdout)
        .lines()
        .find(|line| !line.trim().is_empty())
        .map(|line| line.chars().take(120).collect())
}

fn package_version(package: &Path) -> Option<String> {
    let data: Value = serde_json::from_slice(&fs::read(package.join("package.json")).ok()?).ok()?;
    data["version"]
        .as_str()
        .filter(|value| version_spec(value))
        .map(str::to_owned)
}

async fn account(
    provider: Provider,
    binary: &Path,
    profile: &Path,
    home: &Path,
    node: &Path,
) -> (&'static str, Option<String>) {
    if !profile.is_absolute() || !profile.is_dir() {
        return ("needs_login", None);
    }
    if matches!(provider, Provider::Codex) {
        if let Some(account) = auth::codex_account(binary, profile, home, node).await {
            return account;
        }
    }
    let mut process = local_command(
        binary,
        profile,
        cli_environment(home, node, provider, profile),
    );
    match provider {
        Provider::Claude => process.args(["auth", "status", "--json"]),
        Provider::Codex => {
            process.args(["-c", "cli_auth_credentials_store=file", "login", "status"])
        }
    };
    let Some(output) = run(process, CHECK_TIMEOUT).await else {
        return ("offline", None);
    };
    if !output.status.success() {
        return ("needs_login", None);
    }
    let label = match provider {
        Provider::Claude => {
            let data = serde_json::from_slice::<Value>(&output.stdout).unwrap_or_default();
            match data["loggedIn"].as_bool() {
                Some(true) => data["email"]
                    .as_str()
                    .filter(|email| !email.is_empty())
                    .map(|email| email.chars().take(160).collect()),
                Some(false) => return ("needs_login", None),
                None => return ("offline", None),
            }
        }
        Provider::Codex => {
            let stdout = String::from_utf8_lossy(&output.stdout);
            let stderr = String::from_utf8_lossy(&output.stderr);
            if stdout.contains("ChatGPT") || stderr.contains("ChatGPT") {
                Some("ChatGPT · E-mail indisponível".into())
            } else if stdout.contains("API key") || stderr.contains("API key") {
                Some("Chave de API".into())
            } else {
                None
            }
        }
    };
    ("ready", label)
}

fn account_binary(provider: Provider, configured: &Path, home: &Path) -> Option<PathBuf> {
    if configured.is_absolute() && configured.is_file() {
        return Some(configured.to_owned());
    }
    match provider {
        Provider::Claude => [
            home.join(".local/bin/claude"),
            "/opt/homebrew/bin/claude".into(),
            "/usr/local/bin/claude".into(),
        ]
        .into_iter()
        .find(|path| path.is_file()),
        Provider::Codex => None,
    }
}

async fn latest(package: &str) -> Result<String, String> {
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(12))
        .build()
        .map_err(|_| "Não foi possível consultar o npm")?;
    let response = client
        .get(format!("https://registry.npmjs.org/{package}/latest"))
        .send()
        .await
        .and_then(reqwest::Response::error_for_status)
        .map_err(|_| "Não foi possível consultar as versões no npm")?;
    let data: Value = response
        .json()
        .await
        .map_err(|_| "Versão publicada inválida")?;
    data["version"]
        .as_str()
        .filter(|value| parse_version(value).is_some())
        .map(str::to_owned)
        .ok_or_else(|| "Versão publicada inválida".into())
}

impl Host {
    pub async fn provider_status(&self) -> Result<Value, String> {
        let cfg = Config::load(&self.root)?;
        let settings = read_settings(&settings_dir(&self.root))?;
        let mut providers = Vec::new();
        for provider in PROVIDERS {
            let selection = settings.get(provider);
            let state = match provider.paths(&cfg) {
                Some((binary, adapter, profile)) => {
                    let active = version(binary, &self.home, &cfg.node).await;
                    let adapter_version = adapter
                        .parent()
                        .and_then(Path::parent)
                        .and_then(package_version);
                    let auth_binary = account_binary(provider, binary, &self.home);
                    let (auth_status, label) = match auth_binary.as_deref() {
                        Some(path) => account(provider, path, profile, &self.home, &cfg.node).await,
                        None => ("offline", None),
                    };
                    let status = if active.is_some() && adapter.is_file() {
                        auth_status
                    } else {
                        "offline"
                    };
                    json!({"provider": provider, "status": status, "version": active, "adapter_version": adapter_version,
                           "account": label, "auth_status": auth_status,
                           "auth_available": auth_binary.is_some() && profile.is_absolute(),
                           "managed_runtime": selection.runtime.is_some(),
                           "managed_profile": selection.profile.is_some(), "configured": binary.is_absolute()})
                }
                None => json!({"provider": provider, "status": "offline", "configured": false}),
            };
            providers.push(state);
        }
        Ok(json!(providers))
    }

    pub async fn provider_action(&self, action: Action) -> Result<Value, String> {
        let action = match action {
            Action::Status => return self.provider_status().await,
            Action::Latest { provider } => {
                let (cli, adapter) = tokio::join!(latest(provider.cli()), latest(provider.acp()));
                return Ok(json!({"cli": cli?, "adapter": adapter?}));
            }
            Action::CancelAuthorization { flow } => {
                self.signal_login(flow, auth::Input::Cancel).await?;
                return Ok(Value::Null);
            }
            Action::SubmitAuthorizationCode { flow, code } => {
                let code = code.trim();
                if code.is_empty()
                    || code.len() > 2048
                    || !code.bytes().all(|byte| byte.is_ascii_graphic())
                {
                    return Err("Informe o código de autorização exibido pelo Claude.".into());
                }
                self.signal_login(flow, auth::Input::ClaudeCode(code.into()))
                    .await?;
                return Ok(Value::Null);
            }
            action => action,
        };
        let _lock = self
            .provider_settings
            .try_lock()
            .map_err(|_| "Já há uma alteração em andamento nos provedores")?;
        let mut cfg = Config::load(&self.root)?;
        match action {
            Action::Test { provider } => {
                let choices = self
                    .inspect_panel_models(json!({"provider": provider}))
                    .await?;
                let count = choices["models"].as_array().map_or(0, Vec::len);
                Ok(json!({"models": count}))
            }
            Action::Install {
                provider,
                cli,
                adapter,
            } => {
                self.install_provider(&mut cfg, provider, &cli, &adapter)
                    .await?;
                Ok(Value::Null)
            }
            Action::Authorize { provider, flow } => {
                self.authorize_provider(&cfg, provider, flow).await?;
                Ok(Value::Null)
            }
            Action::Disconnect { provider } => {
                self.disconnect_provider(&cfg, provider).await?;
                Ok(Value::Null)
            }
            Action::Status
            | Action::Latest { .. }
            | Action::CancelAuthorization { .. }
            | Action::SubmitAuthorizationCode { .. } => unreachable!(),
        }
    }

    async fn install_provider(
        &self,
        cfg: &mut Config,
        provider: Provider,
        cli: &str,
        adapter: &str,
    ) -> Result<(), String> {
        if !version_spec(cli) || !version_spec(adapter) {
            return Err("Use uma versão no formato 1.2.3 ou latest.".into());
        }
        cfg.node = node_path(&cfg.node)
            .ok_or("Instale Node.js e npm neste Mac para instalar os provedores.")?;
        let npm = cfg.node.with_file_name("npm");
        let directory = prepare_settings(&self.root)?;
        let mut settings = read_settings(&directory)?;
        let generation = Uuid::new_v4();
        let install = directory.join(format!("runtime-{generation}"));
        create_dir(&install)?;
        let staged = Snapshot(install.clone());
        let npm_config = install.join("npm-user.conf");
        write_private(&npm_config, b"")?;
        let mut process = local_command(&npm, &install, environment(&self.home, &cfg.node));
        process
            .args([
                "install",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--no-update-notifier",
                "--globalconfig=/dev/null",
                "--registry=https://registry.npmjs.org",
                "--save-exact",
            ])
            .arg("--prefix")
            .arg(&install)
            .arg("--userconfig")
            .arg(npm_config)
            .arg(format!("{}@{cli}", provider.cli()))
            .arg(format!("{}@{adapter}", provider.acp()));
        if !run(process, Duration::from_secs(240))
            .await
            .is_some_and(|result| result.status.success())
        {
            return Err(
                "O npm não instalou essa combinação de versões. Confira as versões e a conexão."
                    .into(),
            );
        }
        let (binary, adapter_path) = provider.install_files(&install);
        if version(&binary, &self.home, &cfg.node).await.is_none() || !adapter_path.is_file() {
            return Err("A CLI ou o adaptador desta versão não abriu neste Mac.".into());
        }
        let selection = settings.get_mut(provider);
        selection.runtime = Some(generation);
        let new_profile = if provider
            .paths(cfg)
            .is_none_or(|(_, _, profile)| !profile.is_dir())
        {
            let (id, candidate) = new_profile_dir(&directory)?;
            selection.profile = Some(id);
            Some(candidate)
        } else {
            None
        };
        apply_provider(&directory, provider, selection, cfg);
        let (_, _, profile) = provider
            .paths(cfg)
            .ok_or("Perfil do provedor indisponível")?;
        if account(provider, &binary, profile, &self.home, &cfg.node)
            .await
            .0
            == "ready"
        {
            let catalog = self
                .probe_panel(cfg, provider.catalog(), None, None, false)
                .await;
            match catalog {
                Ok(data)
                    if data["models"]
                        .as_array()
                        .is_some_and(|models| !models.is_empty()) => {}
                Ok(_) => {
                    return Err(
                        "O adaptador não anunciou modelos com essa combinação de versões.".into(),
                    )
                }
                Err(error)
                    if [needs_login("Codex").1, needs_login("Claude Code").1].contains(&error) => {}
                Err(error) => return Err(error),
            }
        } else {
            self.test_adapter(cfg, provider, &directory).await?;
        }
        save_settings(&directory, &settings)?;
        std::mem::forget(staged);
        if let Some(profile) = new_profile {
            std::mem::forget(profile);
        }
        Ok(())
    }

    async fn test_adapter(
        &self,
        cfg: &Config,
        provider: Provider,
        directory: &Path,
    ) -> Result<(), String> {
        let temporary = directory.join(format!("probe-{}", Uuid::new_v4()));
        create_dir(&temporary)?;
        let temporary = Snapshot(temporary);
        let reviewer = matches!(provider, Provider::Codex)
            .then(|| cfg.reviewer())
            .transpose()?;
        let requests = requests::Requests {
            journal: temporary.0.clone(),
            window: Duration::ZERO,
        };
        let mut adapter = Adapter::spawn(
            cfg,
            &self.home,
            &temporary.0,
            &temporary.0,
            "",
            reviewer
                .as_ref()
                .map(|reviewer| (reviewer, temporary.0.as_path())),
            requests,
            None,
            None,
            Some(&temporary.0),
        )
        .map_err(|_| "Não foi possível iniciar o adaptador ACP instalado.")?;
        let stop = AtomicBool::new(false);
        let probe = timeout(CHECK_TIMEOUT, adapter.initialize(false, &stop)).await;
        if !adapter.terminate().await || !matches!(probe, Ok(Ok(()))) {
            return Err("A combinação instalada não confirmou a conexão ACP.".into());
        }
        Ok(())
    }

    async fn signal_login(&self, flow: Uuid, command: auth::Input) -> Result<(), String> {
        let login = self.provider_login.lock().await;
        let login = login
            .as_ref()
            .filter(|login| login.id == flow)
            .ok_or("Esta tentativa de login já terminou.")?;
        if matches!(command, auth::Input::ClaudeCode(_)) && login.provider != Provider::Claude {
            return Err("Este login não aceita código manual.".into());
        }
        login
            .commands
            .try_send(command)
            .map_err(|_| "A tentativa de login não está recebendo comandos.".into())
    }

    async fn authorize_provider(
        &self,
        cfg: &Config,
        provider: Provider,
        flow: Uuid,
    ) -> Result<(), String> {
        let (binary, _, _) = provider
            .paths(cfg)
            .ok_or("Cadastre a CLI antes de conectar uma conta.")?;
        let binary = account_binary(provider, binary, &self.home)
            .ok_or("Instale a CLI antes de conectar uma conta.")?;
        let directory = prepare_settings(&self.root)?;
        let mut settings = read_settings(&directory)?;
        let (id, candidate) = new_profile_dir(&directory)?;
        let (sender, mut commands) = mpsc::channel(2);
        *self.provider_login.lock().await = Some(Login {
            id: flow,
            provider,
            commands: sender,
        });
        let result = async {
            auth::authorize(
                provider,
                &binary,
                &candidate.0,
                &self.home,
                &cfg.node,
                &mut commands,
            )
            .await?;
            if account(provider, &binary, &candidate.0, &self.home, &cfg.node)
                .await
                .0
                != "ready"
            {
                return Err("A CLI não confirmou o login da nova conta.".into());
            }
            let mut login = self.provider_login.lock().await;
            auth::check_cancelled(&mut commands)?;
            settings.get_mut(provider).profile = Some(id);
            save_settings(&directory, &settings)?;
            *login = None;
            std::mem::forget(candidate);
            Ok(())
        }
        .await;
        if result.is_err() {
            self.provider_login.lock().await.take();
        }
        result
    }

    async fn disconnect_provider(&self, cfg: &Config, provider: Provider) -> Result<(), String> {
        let directory = prepare_settings(&self.root)?;
        let mut settings = read_settings(&directory)?;
        if settings.get(provider).profile.is_some() {
            let (binary, _, profile) = provider
                .paths(cfg)
                .ok_or("Instale a CLI para desconectar a conta.")?;
            let binary = account_binary(provider, binary, &self.home)
                .ok_or("Instale a CLI para desconectar a conta.")?;
            let mut process = local_command(
                &binary,
                profile,
                cli_environment(&self.home, &cfg.node, provider, profile),
            );
            match provider {
                Provider::Claude => process.args(["auth", "logout"]),
                Provider::Codex => {
                    process.args(["-c", "cli_auth_credentials_store=file", "logout"])
                }
            };
            if !run(process, CHECK_TIMEOUT)
                .await
                .is_some_and(|output| output.status.success())
            {
                return Err("A CLI não conseguiu desconectar a conta.".into());
            }
        } else {
            // The previous profile can still be used by the other Desktop.
            let (id, profile) = new_profile_dir(&directory)?;
            settings.get_mut(provider).profile = Some(id);
            save_settings(&directory, &settings)?;
            std::mem::forget(profile);
        }
        Ok(())
    }
}

fn new_profile_dir(directory: &Path) -> Result<(Uuid, Snapshot), String> {
    let id = Uuid::new_v4();
    let path = directory.join(format!("profile-{id}"));
    create_dir(&path)?;
    Ok((id, Snapshot(path)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_claude_runtime_does_not_disable_codex() {
        let root = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(Uuid::new_v4().to_string());
        create_dir(&root).unwrap();
        let root = Snapshot(root);
        let profile = root.0.join("codex");
        create_dir(&profile).unwrap();
        let local_binary = "/usr/bin/true";
        let config = json!({
            "claude": root.0.join("claude-version-removed"),
            "node": local_binary,
            "adapter": local_binary,
            "profile": root.0.join("claude"),
            "zion_url": "",
            "repos": [],
            "reviewers": { "codex": { "binary": local_binary, "adapter": local_binary, "profile": profile } }
        });
        write_private(
            &root.0.join("host.json"),
            &serde_json::to_vec(&config).unwrap(),
        )
        .unwrap();

        let loaded = Config::load(&root.0).unwrap();
        assert!(loaded.validate_claude().is_err());
        assert!(loaded.reviewer().unwrap().fingerprint().is_ok());
    }

    #[test]
    fn provider_versions_only_accept_registry_tags_and_release_numbers() {
        for version in ["latest", "0.179.0", "2.1.355"] {
            assert!(version_spec(version));
        }
        for version in [
            "",
            "file:foo",
            "https://npm.example/pkg",
            "git+ssh://example",
            "2.*",
            "².1.0",
        ] {
            assert!(!version_spec(version));
        }
    }

    #[cfg(target_os = "macos")]
    #[tokio::test]
    async fn browser_login_preserves_the_old_profile_until_the_cli_confirms_the_new_account() {
        use std::os::unix::fs::PermissionsExt;

        let root = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(Uuid::new_v4().to_string());
        create_dir(&root).unwrap();
        let root = Snapshot(root);
        let old_profile = root.0.join("claude");
        create_dir(&old_profile).unwrap();
        let binary = root.0.join("fake-claude");
        write_private(
            &binary,
            br#"#!/bin/sh
case "$*" in
  "auth login --claudeai")
    IFS= read -r code
    [ "$code" = fixture-code ] || exit 1
    touch "$CLAUDE_CONFIG_DIR/authenticated"
    ;;
  "auth status --json")
    if [ -f "$CLAUDE_CONFIG_DIR/authenticated" ]; then
      printf '%s\n' '{"loggedIn":true,"email":"new@example.test"}'
    else
      printf '%s\n' '{"loggedIn":true,"email":"previous@example.test"}'
    fi
    ;;
esac
"#,
        )
        .unwrap();
        fs::set_permissions(&binary, fs::Permissions::from_mode(0o700)).unwrap();
        let config = json!({
            "claude": binary, "node": "/usr/bin/true", "adapter": "/usr/bin/true",
            "profile": old_profile, "repos": [], "zion_url": ""
        });
        write_private(
            &root.0.join("host.json"),
            &serde_json::to_vec(&config).unwrap(),
        )
        .unwrap();
        let host = Host::new(root.0.clone(), root.0.clone()).unwrap();

        for cancel in [true, false] {
            let flow = Uuid::new_v4();
            let authorize = host.provider_action(Action::Authorize {
                provider: Provider::Claude,
                flow,
            });
            let interact = async {
                timeout(CHECK_TIMEOUT, async {
                    while host.provider_login.lock().await.is_none() {
                        tokio::task::yield_now().await;
                    }
                })
                .await
                .unwrap();
                assert_eq!(Config::load(&root.0).unwrap().profile, old_profile);
                let action = if cancel {
                    Action::CancelAuthorization { flow }
                } else {
                    Action::SubmitAuthorizationCode {
                        flow,
                        code: "fixture-code".into(),
                    }
                };
                host.provider_action(action).await.unwrap();
            };
            let (outcome, _) = tokio::join!(authorize, interact);
            assert_eq!(outcome.is_err(), cancel);
            assert!(host.provider_login.lock().await.is_none());
            let effective = Config::load(&root.0).unwrap();
            assert_eq!(effective.profile == old_profile, cancel);
            if !cancel {
                assert!(effective.profile.join("authenticated").is_file());
            }
        }
    }

    #[test]
    fn codex_policy_has_no_empty_path_without_claude() {
        let root = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(Uuid::new_v4().to_string());
        create_dir(&root).unwrap();
        let root = Snapshot(root);
        let profile = root.0.join("codex");
        create_dir(&profile).unwrap();
        let mut cfg = Config::load(&root.0).unwrap();
        cfg.set_codex_runtime(Runtime {
            binary: "/usr/bin/true".into(),
            adapter: "/usr/bin/true".into(),
            profile: profile.clone(),
        });

        let settings = cfg.reviewer().unwrap().settings(
            &cfg,
            &root.0,
            &root.0,
            &root.0.join("journal"),
            true,
        );
        let denied = settings["permissions"]["oficina-review"]["filesystem"]
            .as_object()
            .unwrap();
        assert!(denied.keys().all(|path| path.starts_with('/')));
        assert_eq!(denied[profile.to_str().unwrap()], "deny");
    }

    #[cfg(target_os = "macos")]
    #[tokio::test]
    async fn codex_session_resumes_with_the_current_policy_after_the_accounts_change() {
        let root = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(Uuid::new_v4().to_string());
        create_dir(&root).unwrap();
        let root = Snapshot(root);
        for name in ["claude", "codex", "work"] {
            create_dir(&root.0.join(name)).unwrap();
        }
        write_private(&root.0.join("codex/auth.json"), b"{}").unwrap();
        let binary = "/usr/bin/true";
        let config = json!({
            "claude": binary, "node": binary, "adapter": binary,
            "profile": root.0.join("claude"), "repos": [], "zion_url": "",
            "reviewers": { "codex": { "binary": binary, "adapter": binary, "profile": root.0.join("codex") } }
        });
        write_private(
            &root.0.join("host.json"),
            &serde_json::to_vec(&config).unwrap(),
        )
        .unwrap();
        let session = root.0.join("session");
        let open = |journal: &str| {
            let journal = root.0.join(journal);
            create_dir(&journal).unwrap();
            let cfg = Config::load(&root.0).unwrap();
            let reviewer = cfg.reviewer().unwrap();
            let requests = requests::Requests {
                journal,
                window: Duration::ZERO,
            };
            let spawned = crate::spawn_reviewer_in(
                &root.0,
                &root.0,
                &cfg,
                "sala",
                &root.0.join("work"),
                &reviewer,
                requests,
                None,
                &session,
                None,
                None,
                None,
            );
            assert!(spawned.is_ok(), "{:?}", spawned.err());
            private_file(&session.join("config.toml")).unwrap()
        };

        let before = open("first");
        write_private(&session.join("rollout"), b"transcript").unwrap();
        let directory = prepare_settings(&root.0).unwrap();
        let (id, candidate) = new_profile_dir(&directory).unwrap();
        let mut settings = Settings::default();
        settings.claude.profile = Some(id);
        let (id, codex) = new_profile_dir(&directory).unwrap();
        write_private(&codex.0.join("auth.json"), b"{}").unwrap();
        settings.codex.profile = Some(id);
        save_settings(&directory, &settings).unwrap();

        let after = open("second");
        assert_ne!(before, after);
        let policy: Value = toml::from_str(&after).unwrap();
        let denied = &policy["permissions"]["oficina-review"]["filesystem"];
        // The logins from host.json still hold credentials after the switch.
        for profile in [&candidate.0, &codex.0, &root.0.join("claude"), &root.0.join("codex")] {
            assert_eq!(denied[profile.to_str().unwrap()], "deny", "{}", profile.display());
        }
        assert_eq!(
            private_file(&session.join("rollout")).unwrap(),
            "transcript"
        );
        assert!(fs::read_dir(&session)
            .unwrap()
            .flatten()
            .all(|entry| entry.path().extension().is_none_or(|kind| kind != "tmp")));
    }
}
