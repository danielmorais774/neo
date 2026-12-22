use super::*;
use std::collections::HashSet;
use std::time::Instant;
use crate::panel_session::{Binding, Dispatch, Lease, Mode};

const CLAUDE_READ_PROFILE: &str = "claude-panel-read-2";
const BOT_PERMISSIONS_FILE: &str = "bot-host-access.json";
/// Teto absoluto, em bytes, da resposta de um passo da etapa de planejamento. É o mesmo do `collect_answer`:
/// acima dele, pedaços da resposta podem ter sido descartados. O core pede menos, por passo, em caracteres.
const STAGE_ANSWER_CEILING: usize = 64_000;

#[derive(Clone, Copy, Debug, Eq, Hash, PartialEq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Provider {
    Claude,
    Codex,
}

impl Provider {
    fn zion_agent(self) -> &'static str {
        match self {
            Self::Claude => "claude_code",
            Self::Codex => "codex",
        }
    }

    fn profile(self, cfg: &Config) -> Result<String, String> {
        match self {
            Self::Claude => cfg.claude_fingerprint(&format!(
                "{CLAUDE_READ_PROFILE}:{}",
                panel_skills::VERSION
            )),
            Self::Codex => {
                let reviewer = cfg.reviewer()?;
                if reviewer.policy.extends != ":read-only" || reviewer.policy.agent != "codex" {
                    return Err("Perfil nativo de leitura do Codex indisponível".into());
                }
                paths::private_file(&reviewer.runtime.profile.join("auth.json"))
                    .map_err(|_| "Login do Codex indisponível no perfil da Oficina")?;
                let fingerprint = reviewer.fingerprint()?;
                Ok(format!("{:x}", Sha256::digest(format!("{fingerprint}:{}", panel_skills::VERSION))))
            }
        }
    }
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct HostGrant {
    provider: Provider,
    revision: Uuid,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct FullAccess {
    bot: Uuid,
    revision: Uuid,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReadHostGrant {
    bot: Uuid,
    provider: Provider,
}

fn host_grants(root: &Path) -> Result<HashMap<Uuid, HostGrant>, String> {
    let file = root.join(BOT_PERMISSIONS_FILE);
    if fs::symlink_metadata(&file).is_err_and(|error| error.kind() == std::io::ErrorKind::NotFound) {
        return Ok(HashMap::new());
    }
    serde_json::from_str(&paths::private_file(&file)?)
        .map_err(|_| "Permissões locais dos bots inválidas".into())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InspectPanel {
    domain: Option<String>,
    repo: Option<Repo>,
    agents: Vec<Provider>,
    workspace: Option<workspace::Selection>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Choice {
    provider: String,
    model: String,
    effort: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct ModelSelection {
    primary: Option<Choice>,
    reserves: Vec<Choice>,
    policy: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InspectModels {
    provider: Provider,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct InspectCapabilities {
    provider: Provider,
    domain: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct PanelRun {
    protocol: u8,
    assignment_id: Uuid,
    task_id: Uuid,
    revision: u32,
    attempt: u32,
    repo: Option<Repo>,
    approval: PanelBase,
    step: PanelStep,
    request: String,
    #[serde(default, skip_serializing)]
    crew_token: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct LiveFolder {
    resource_id: Uuid,
    alias: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct PanelBase {
    base_sha: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    workspace: Option<workspace::Composition>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    live_folders: Vec<LiveFolder>,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum PanelStep {
    PanelAnswer {
        provider: Provider,
        domain: Option<String>,
        profile: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        model_settings: Option<ModelSelection>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        decision_seconds: Option<u64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        zion_read: Option<bool>,
        /// Passo da etapa de planejamento: a resposta segue o formato pedido e nunca é cortada.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        answer_max_chars: Option<usize>,
        /// P6: contas que o Core conferiu para o nó, cada uma com a autorização derivada que a libera.
        /// Só nome da conexão e id; o segredo nunca vem ao Mac por aqui.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        contas: Option<Vec<AccountGrant>>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        conversation_session: Option<Dispatch>,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        catalog_skills: Vec<panel_skills::CatalogSkill>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        full_access: Option<FullAccess>,
    },
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct AccountGrant {
    conexao: String,
    autorizacao: Uuid,
}

fn valid_accounts(accounts: &Option<Vec<AccountGrant>>) -> bool {
    accounts.as_ref().is_none_or(|accounts| {
        accounts.len() <= 4
            && accounts.iter().all(|account| {
                !account.conexao.is_empty()
                    && account.conexao.len() <= 120
                    && account
                        .conexao
                        .chars()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
            })
    })
}

fn base(cfg: &Config, domain: Option<&str>, repo: Option<&Repo>) -> Result<Option<String>, String> {
    if domain.is_some_and(|domain| !paths::known_domain(domain))
        || repo.is_some_and(|repo| Some(repo.domain.as_str()) != domain)
    {
        return Err("Domínio incompatível com a consulta".into());
    }
    repo.map(|repo| cfg.git_base(repo, paths::TreeScope::Panel)).transpose()
}

impl Host {
    pub(super) async fn workspace_bot_grant(&self, data: Value) -> Result<Value, String> {
        let request: ReadHostGrant = serde_json::from_value(data).map_err(|_| "Bot inválido")?;
        let _lock = self.bot_permissions.lock().await;
        let enabled = host_grants(&self.root)?.get(&request.bot)
            .is_some_and(|grant| grant.provider == request.provider);
        Ok(json!({"full_access": enabled}))
    }

    // Only the local Desktop command calls this. It is not a device-control action.
    pub async fn bot_full_access(&self, bot: Uuid, provider: &str, enabled: Option<bool>) -> Result<bool, String> {
        let provider = match provider {
            "claude" => Provider::Claude,
            "codex" => Provider::Codex,
            _ => return Err("Acesso ao Mac disponível para Claude e Codex".into()),
        };
        let _guard = self.bot_permissions.lock().await;
        let mut grants = host_grants(&self.root)?;
        let current = grants.get(&bot).is_some_and(|grant| grant.provider == provider);
        let Some(enabled) = enabled.filter(|enabled| *enabled != current) else {
            return Ok(current);
        };
        if enabled {
            provider.profile(&Config::load(&self.root)?)?;
            grants.insert(bot, HostGrant { provider, revision: Uuid::new_v4() });
        } else {
            grants.remove(&bot);
        }
        let body = serde_json::to_vec(&grants).map_err(|_| "Permissões locais dos bots inválidas")?;
        let tmp = self.root.join(format!("bot-host-access-{}.tmp", Uuid::new_v4()));
        write_private(&tmp, &body)?;
        if fs::rename(&tmp, self.root.join(BOT_PERMISSIONS_FILE)).is_err() {
            let _ = fs::remove_file(&tmp);
            return Err("Não foi possível salvar a permissão local do bot".into());
        }
        if !enabled {
            let stopped = {
                let access = self.full_access_runs.lock().await;
                let running = self.running.lock().await;
                let ids = access.iter().filter_map(|(id, owner)| (*owner == bot).then_some(*id)).collect::<Vec<_>>();
                for id in &ids {
                    if let Some(stop) = running.get(id) {
                        stop.store(true, Ordering::Release);
                    }
                }
                ids
            };
            for id in stopped {
                let waited = tokio::time::timeout(Duration::from_secs(20), async {
                    while self.full_access_runs.lock().await.contains_key(&id) {
                        tokio::time::sleep(Duration::from_millis(100)).await;
                    }
                }).await;
                if waited.is_err() || !load_state(&self.root.join("runs").join(id.to_string()))
                    .is_ok_and(|state| state.status != "unknown")
                {
                    return Err("A permissão foi revogada. O Mac ainda não confirmou o encerramento do turno.".into());
                }
            }
        }
        Ok(enabled)
    }

    pub(super) async fn inspect_panel_capabilities(&self, data: Value) -> Result<Value, String> {
        let InspectCapabilities { provider, domain } =
            serde_json::from_value(data).map_err(|_| "Perfil de leitura inválido")?;
        let cfg = Config::load(&self.root)?;
        provider.profile(&cfg)?;
        let zion = if let Some(domain) = &domain {
            match cfg.token(&self.root, domain, true) {
                Ok(token) => tokio::time::timeout(
                    Duration::from_secs(4), Zion::open(&cfg.zion_url, token, domain, provider.zion_agent(), true),
                ).await.ok().and_then(Result::ok),
                Err(_) => None,
            }
        } else {
            None
        };
        let probe = self.probe_panel(&cfg, provider, domain.as_deref(), zion.as_ref(), true).await?;
        let mut native_skills = Vec::new();
        let mut zion_announced = false;
        if let Some(skills) = probe["skills"].as_array() {
            for name in skills.iter().filter_map(Value::as_str) {
                if name == "zion" && provider == Provider::Codex
                    || name == panel_skills::CLAUDE_SKILL && provider == Provider::Claude
                {
                    zion_announced = true;
                } else {
                    native_skills.push(json!({"name":name,"origin":"Adaptador","state":
                        if provider == Provider::Codex {"available"} else {"off"}}));
                }
            }
        }
        let tools = match provider {
            Provider::Claude => ["Read", "Glob", "Grep"]
                .map(|name| json!({"name":name,"scope":"Cópia de trabalho","state":"available"})).to_vec(),
            Provider::Codex => vec![json!({"name":"Comandos de leitura","scope":"Sandbox nativo do Codex","state":"available"})],
        };
        let zion_state = if domain.is_none() { "off" } else if zion.is_some() { "available" } else { "unavailable" };
        let skill_state = if zion_announced { zion_state } else if domain.is_none() { "off" } else { "unavailable" };
        let mut skills = vec![json!({
            "name":"Zion","version":panel_skills::VERSION,"origin":"Oficina","state":skill_state,
        })];
        skills.extend(native_skills);
        Ok(json!({
            "skills":skills,"tools":tools,
            "zion_tools":panel_skills::ZION_TOOLS.map(|name| json!({"name":name,"scope":"Zion da sala","state":zion_state})),
        }))
    }

    pub(super) async fn inspect_panel_models(&self, data: Value) -> Result<Value, String> {
        let InspectModels { provider } =
            serde_json::from_value(data).map_err(|_| "Agente de leitura inválido")?;
        let cfg = Config::load(&self.root)?;
        provider.profile(&cfg)?;
        self.probe_panel(&cfg, provider, None, None, false).await
    }

    pub(super) async fn probe_panel(
        &self, cfg: &Config, provider: Provider, domain: Option<&str>, zion: Option<&Zion>, inspect_skills: bool,
    ) -> Result<Value, String> {
        let parent = self.root.join("worktrees").join("~direct");
        fs::create_dir_all(&parent).map_err(|_| "Pasta de consultas indisponível")?;
        if parent.canonicalize().ok().as_ref() != Some(&parent) {
            return Err("A pasta de consultas contém um link simbólico".into());
        }
        let directory = parent.join(format!("models-{}", Uuid::new_v4()));
        create_dir(&directory)?;
        let tmp = delegation::Snapshot(directory);
        let work = tmp.0.join("work");
        create_dir(&work)?;
        let reviewer = (provider == Provider::Codex)
            .then(|| cfg.reviewer())
            .transpose()?;
        let guard = tmp.0.join("guard.py");
        write_private(&guard, HOOK.as_bytes())?;
        let window = requests::Requests {
            journal: tmp.0.clone(),
            window: Duration::ZERO,
        };
        let (mut adapter, _credentials) = if let Some(reviewer) = &reviewer {
            let profile = tmp.0.join("review-profile");
            let (adapter, credentials) = spawn_reviewer_in(
                &self.root, &self.home, cfg, domain.unwrap_or_default(), &work, reviewer, window, None,
                &profile, Some(PanelReview { zion, catalog: None, full_access: false }), None, None,
            )
            .map_err(|(_, reason)| reason)?;
            (adapter, Some(credentials))
        } else {
            let adapter = Adapter::spawn(cfg, &self.home, &work, &tmp.0, domain.unwrap_or_default(), None, window, None, None, None)
                .map_err(|_| "Adaptador Claude indisponível")?;
            (adapter, None)
        };
        let stop = AtomicBool::new(false);
        if inspect_skills {
            adapter.inspect_skills();
        }
        let plugin = (provider == Provider::Claude && zion.is_some())
            .then(|| panel_skills::claude(&self.root)).transpose();
        let ready = match plugin {
            Ok(plugin) => {
                let servers = if provider == Provider::Claude {
                    zion.map(Zion::acp_mcp).into_iter().collect()
                } else {
                    Vec::new()
                };
                tokio::time::timeout(Duration::from_secs(if inspect_skills { 10 } else { 5 }), adapter.panel_turn(
                    &guard, servers, reviewer.as_ref().map(|item| item.policy.mode.as_str()),
                    plugin.as_deref(), None, None, false, None, None, &stop,
                )).await.unwrap_or_else(|_| Err(Failure::Transport("O perfil ACP não respondeu no prazo".into())))
            }
            Err(error) => Err(Failure::Transport(error)),
        };
        let skills = if ready.is_ok() && inspect_skills { adapter.announced_skills(&stop).await } else { Vec::new() };
        let result = json!({"models":adapter.model_options(false),"efforts":adapter.model_options(true),
                            "default_model":adapter.current_model_option(false),"skills":skills});
        if !adapter.terminate().await {
            std::mem::forget(tmp);
            return Err("O Mac não confirmou o fim da sondagem de modelos".into());
        }
        ready.map(|_| result).map_err(|error| match error {
            Failure::Transport(reason) => reason,
            Failure::AuthenticationRequired(provider) => needs_login(provider).1,
            _ => "O adaptador encerrou antes de anunciar os modelos".into(),
        })
    }

    pub(super) async fn inspect_panel(&self, data: Value) -> Result<Value, String> {
        let scope: InspectPanel = serde_json::from_value(data).map_err(|_| "Consulta inválida")?;
        if scope.agents.is_empty() || scope.agents.len() > 2 {
            return Err("Escolha os agentes de leitura".into());
        }
        let cfg = Config::load(&self.root)?;
        let workspace = if let Some(selection) = &scope.workspace {
            if scope.repo.is_some() || scope.agents.iter().any(|provider| *provider != Provider::Claude) {
                return Err("Workspace de leitura indisponível para este perfil de execução".into());
            }
            Some(selection.resolve(&self.root, &cfg)?)
        } else {
            None
        };
        let base_sha = base(&cfg, scope.domain.as_deref(), scope.repo.as_ref())?;
        let mut profiles = HashMap::new();
        for provider in scope.agents {
            let fingerprint = provider.profile(&cfg)?;
            if profiles.insert(provider, fingerprint).is_some() {
                return Err("Agente repetido na consulta".into());
            }
            if let Some(domain) = &scope.domain {
                for reader in [true, false] {
                    Zion::open(&cfg.zion_url, cfg.token(&self.root, domain, reader)?,
                        domain, provider.zion_agent(), reader).await?;
                }
            }
        }
        Ok(json!({"base_sha":base_sha,"workspace":workspace,"profiles":profiles,"conversation_sessions":true,"catalog_skills":true,
            "workspace_multi_root":true,"live_folders":true,"live_folder_providers":crate::live_folder::PROVIDERS,
            "catalog_skill_max_bytes":panel_skills::CATALOG_BODY_LIMIT,"bot_host_grants":host_grants(&self.root)?}))
    }

    pub(super) async fn start_panel(&self, data: Value, core_url: &str) -> Result<Value, String> {
        let mut run: PanelRun =
            serde_json::from_value(data).map_err(|_| "Despacho da consulta inválido")?;
        if run.protocol != PROTOCOL
            || run.attempt != 1
            || run.revision == 0
            || run.request.trim().is_empty()
            || run.request.len() > 80_000
            || matches!(&run.step, PanelStep::PanelAnswer { answer_max_chars: Some(limit), .. }
                if *limit == 0 || *limit > STAGE_ANSWER_CEILING)
            || matches!(&run.step, PanelStep::PanelAnswer { contas, .. } if !valid_accounts(contas))
            || matches!(&run.step, PanelStep::PanelAnswer { catalog_skills, .. } if !panel_skills::valid_catalog(catalog_skills))
            || matches!(&run.step, PanelStep::PanelAnswer { conversation_session: Some(session), domain, answer_max_chars, contas, .. }
                if !session.valid(run.assignment_id) || domain.is_none() || answer_max_chars.is_some() || contas.is_some())
            || matches!(&run.step, PanelStep::PanelAnswer { full_access: Some(access), answer_max_chars, contas, conversation_session, .. }
                if answer_max_chars.is_some() || contas.is_some()
                    || conversation_session.as_ref().is_some_and(|session| session.agent_id != Some(access.bot)))
        {
            return Err("Despacho da consulta incompatível".into());
        }
        let payload = serde_json::to_vec(&run).map_err(|_| "Despacho da consulta inválido")?;
        let fingerprint = format!("{:x}", Sha256::digest(&payload));
        let id = run.assignment_id;
        let PanelStep::PanelAnswer { provider, full_access, .. } = &run.step;
        let mcp = run.crew_token.take().map(|token| CrewMcp::new(core_url, token)).transpose()?;
        if mcp.is_some() == run.approval.live_folders.is_empty() {
            return Err("A credencial de leitura das pastas não corresponde ao despacho".into());
        }
        let _permissions = self.bot_permissions.lock().await;
        if let Some(access) = full_access {
            if !host_grants(&self.root)?.get(&access.bot).is_some_and(|grant|
                grant.provider == *provider && grant.revision == access.revision
            ) {
                return Err("O acesso total deste bot foi revogado ou mudou neste Mac".into());
            }
        }
        let mut access_runs = self.full_access_runs.lock().await;
        let mut running = self.running.lock().await;
        let runs = self.root.join("runs");
        if !runs.exists() {
            create_dir(&runs)?;
        }
        paths::private_dir(&runs)?;
        if super::stopped_before_start(&runs, id).exists() {
            return Err("A parada desta atribuição chegou antes do início".into());
        }
        let folder = runs.join(id.to_string());
        if folder.exists() {
            let state = load_state(&folder)?;
            return if state.fingerprint == fingerprint {
                Ok(response(&state, 0))
            } else {
                Err("A atribuição já foi recebida com outro escopo".into())
            };
        }
        let cfg = Config::load(&self.root)?;
        create_dir(&folder)?;
        let mut state = State {
            fingerprint,
            status: String::new(),
            events: Vec::new(),
            result: None,
        };
        advance(&folder, &mut state, "accepted", None)?;
        let accepted = response(&state, 0);
        let root = self.root.clone();
        let home = self.home.clone();
        let table = self.running.clone();
        let full_access_runs = self.full_access_runs.clone();
        let stop = Arc::new(AtomicBool::new(false));
        running.insert(id, stop.clone());
        if let Some(access) = full_access {
            access_runs.insert(id, access.bot);
        }
        tokio::spawn(async move {
            let (status, result) =
                match answer(&root, &home, &folder, &cfg, &run, &stop, &mut state, mcp.as_ref()).await {
                    Ok(result) => ("panel_answered", result),
                    Err(("quota_exhausted", reset)) => ("partial", json!({
                        "quota_exhausted": true, "quota_resets_at": (!reset.is_empty()).then_some(reset),
                    })),
                    Err(error) => failed_run_result(error),
                };
            let _ = advance(&folder, &mut state, status, Some(result));
            full_access_runs.lock().await.remove(&id);
            table.lock().await.remove(&id);
            if let Some(mcp) = mcp {
                mcp.close().await;
            }
        });
        Ok(accepted)
    }
}

async fn answer(
    root: &Path,
    home: &Path,
    journal: &Path,
    cfg: &Config,
    run: &PanelRun,
    stop: &AtomicBool,
    state: &mut State,
    mcp: Option<&CrewMcp>,
) -> Result<Value, RunError> {
    let started = Instant::now();
    let failed = |reason| ("failed", reason);
    let partial = |reason| ("partial", reason);
    let stopped = || ("cancelled", "Encerramento da consulta confirmado".into());
    let PanelStep::PanelAnswer {
        provider, domain, profile, model_settings, decision_seconds, zion_read, answer_max_chars,
        conversation_session, catalog_skills, full_access, contas: _,
    } = &run.step;
    let mut binding_profile = full_access.as_ref().map_or_else(
        || profile.clone(), |grant| format!("{profile}:{}", grant.revision),
    );
    let dispatch = conversation_session.as_ref();
    let resume = dispatch.is_some_and(|session| session.mode == Mode::Resume);
    let aside = dispatch.is_some_and(|session| session.mode == Mode::Aside);
    let setup_error = |reason| (if resume { "lost" } else { "failed" }, reason);
    let composition = run.approval.workspace.as_ref();
    let origins = if let Some(composition) = composition {
        if run.repo.is_some() || *provider != Provider::Claude || domain.is_none() {
            return Err(setup_error("Workspace de leitura incompatível com o despacho".into()));
        }
        let scope = serde_json::to_vec(composition).map_err(|_| setup_error("Workspace inválido".into()))?;
        binding_profile.push_str(&format!(":{:x}", Sha256::digest(scope)));
        composition.origins(root, cfg).map_err(setup_error)?
    } else {
        Vec::new()
    };
    let base_sha = base(cfg, domain.as_deref(), run.repo.as_ref()).map_err(setup_error)?;
    if (!resume && base_sha != run.approval.base_sha) || provider.profile(cfg).map_err(setup_error)? != *profile {
        return Err(setup_error("A base ou o perfil mudou após a proposta".into()));
    }

    let lease = dispatch.and_then(Dispatch::key)
        .map(|key| Lease::acquire(root, domain.as_deref().unwrap_or_default(), key))
        .transpose().map_err(setup_error)?;
    let previous = if resume {
        let request = dispatch.ok_or_else(|| setup_error("Retomada sem vínculo da conversa".into()))?;
        let lease = lease.as_ref().ok_or_else(|| setup_error("Pasta da sessão ausente".into()))?;
        let binding = lease.binding().map_err(setup_error)?;
        if request.origin_assignment_id != Some(binding.origin)
            || request.workdir.as_deref() != Some(lease.work.as_path())
            || request.provider_session_id.as_deref() != Some(binding.provider_session_id.as_str())
            || request.zion_session_id.as_deref() != Some(binding.zion_session_id.as_str())
            || request.previous_base_sha != binding.base_sha || request.model != binding.model
            || binding.repo != run.repo || binding.provider != provider.zion_agent() || binding.profile != binding_profile
        {
            return Err(setup_error("O vínculo da sessão não corresponde ao despacho".into()));
        }
        Some(binding)
    } else {
        None
    };

    // A dúvida roda com uma sessão avulsa e sem registrar ou enviar o conteúdo ao Zion.
    let mut zion = if let Some(domain) = domain.as_deref().filter(|_| !aside) {
        let mut writer = Zion::open(&cfg.zion_url, cfg.token(root, domain, false).map_err(setup_error)?,
            domain, provider.zion_agent(), false).await.map_err(setup_error)?;
        if let Some(binding) = &previous {
            let record = writer.tool("record_get", json!({"id":binding.zion_session_id,"checkpoints":1}))
                .await.map_err(setup_error)?;
            if record["id"] != binding.zion_session_id || record["kind"] != "session"
                || record["domain"] != domain || record["agent"] != provider.zion_agent()
                || record["agent_session_id"] != binding.provider_session_id
                || record["origin"] != format!("crew:{}", binding.origin) || record["status"] != "done"
            {
                return Err(setup_error("O Zion não confirmou a sessão original da conversa".into()));
            }
        }
        let reader = if zion_read.unwrap_or(true) {
            let token = cfg.token(root, domain, true).map_err(setup_error)?;
            Some(Zion::open(&cfg.zion_url, token, domain, provider.zion_agent(), true)
                .await.map_err(setup_error)?)
        } else {
            None
        };
        Some((writer, reader))
    } else {
        None
    };

    if stop.load(Ordering::Acquire) {
        return Err(stopped());
    }
    let mut temporary = None;
    let work = if let Some(lease) = &lease {
        if let Some(composition) = composition {
            lease.workspace_resources(composition, &origins, previous.as_ref()).map_err(setup_error)?;
        } else {
            lease.workspace(run.repo.as_ref(), base_sha.as_deref(), previous.as_ref()).map_err(setup_error)?;
        }
        lease.work.as_path()
    } else {
        // Keep the export separate from the journal denied by the Codex sandbox.
        let parent = root.join("worktrees").join(domain.as_deref().unwrap_or("~direct"));
        fs::create_dir_all(&parent).map_err(|_| failed("Pasta de consultas indisponível".into()))?;
        if parent.canonicalize().ok().as_ref() != Some(&parent) {
            return Err(failed("A pasta de consultas contém um link simbólico".into()));
        }
        let snapshot = parent.join(format!("panel-{}", run.assignment_id));
        create_dir(&snapshot).map_err(failed)?;
        let snapshot = temporary.insert(delegation::Snapshot(snapshot));
        if let (Some(repo), Some(sha)) = (&run.repo, &base_sha) {
            paths::export_panel_commit(&repo.path, sha, &snapshot.0).map_err(failed)?;
        }
        if let Some(composition) = composition {
            composition.export(&origins, &snapshot.0).map_err(failed)?;
        }
        snapshot.0.as_path()
    };

    let read_roots = composition.map(|scope| scope.read_roots(work)).transpose().map_err(setup_error)?
        .or_else(|| (!run.approval.live_folders.is_empty()).then(|| vec![work.to_owned()]));
    let guard = journal.join("panel-guard.py");
    let window = requests::Requests {
        journal: journal.to_owned(),
        window: Duration::from_secs(decision_seconds.unwrap_or(0)),
    };
    let zion_reader = zion.as_ref().and_then(|(_, reader)| reader.as_ref());
    let zion_plugin = (*provider == Provider::Claude && zion_reader.is_some())
        .then(|| panel_skills::claude(root)).transpose().map_err(setup_error)?;
    let catalog = panel_skills::CatalogProfile::create(
        root, catalog_skills, *provider == Provider::Claude, zion_reader.is_some(),
    ).map_err(setup_error)?;
    let reviewer = (*provider == Provider::Codex).then(|| cfg.reviewer())
        .transpose().map_err(setup_error)?;
    if let Some(access) = full_access {
        let grants = host_grants(root).map_err(setup_error)?;
        if !grants.get(&access.bot).is_some_and(|grant|
            grant.provider == *provider && grant.revision == access.revision
        ) {
            return Err(setup_error("O acesso total deste bot foi alterado neste Mac. Envie a mensagem novamente.".into()));
        }
    }
    let full_access = full_access.is_some();
    let (mut adapter, _credentials) = if let Some(reviewer) = &reviewer {
        let profile = lease.as_ref().map(Lease::credentials_dir)
            .unwrap_or_else(|| journal.join("review-profile"));
        let folder_sandbox = (mcp.is_some() && !full_access).then_some(work);
        let result = spawn_reviewer_in(
            root, home, cfg, domain.as_deref().unwrap_or_default(), work, reviewer, window, mcp,
            &profile, Some(PanelReview { zion: zion_reader, catalog: catalog.as_ref(), full_access }), folder_sandbox, None,
        );
        let (adapter, credentials) = result.map_err(|(_, reason)| setup_error(reason))?;
        (adapter, Some(credentials))
    } else {
        let tmp = journal.join("tmp");
        create_dir(&tmp).map_err(setup_error)?;
        if !full_access || read_roots.is_some() {
            write_private(&guard, HOOK.as_bytes()).map_err(setup_error)?;
        }
        let adapter = Adapter::spawn(cfg, home, work, &tmp, domain.as_deref().unwrap_or_default(), None, window, None, None, None)
            .map_err(|_| setup_error("Adaptador Claude indisponível".into()))?;
        (adapter, None)
    };
    if let Some(lease) = &lease {
        let mark = adapter.process_group().ok_or_else(|| "Grupo ACP não identificado".to_string())
            .and_then(|group| lease.started(group));
        if let Err(error) = mark {
            return if adapter.terminate().await {
                Err(setup_error(error))
            } else {
                Err(("unknown", "O Mac não confirmou o fim da consulta".into()))
            };
        }
    }
    let claude_servers = if *provider == Provider::Claude {
        zion_reader.map(Zion::acp_mcp).into_iter().chain(mcp.map(CrewMcp::acp)).collect()
    } else {
        Vec::new()
    };
    // Both adapters may call the MCP without loading the advertised skill.
    let zion_guide = zion_reader
        .filter(|_| answer_max_chars.is_none())
        .map(|_| format!("{}\n\n", panel_skills::ZION_SKILL))
        .unwrap_or_default();
    let mut text = String::new();
    let mut cost = None;
    let mut quota_reset = None;
    let turn = async {
        let session = adapter.panel_turn(
            &guard, claude_servers, reviewer.as_ref().map(|r| r.policy.mode.as_str()),
            zion_plugin.as_deref(), catalog.as_ref(),
            previous.as_ref().map(|binding| binding.provider_session_id.as_str()), full_access,
            read_roots.as_deref(), None, stop,
        ).await?;
        let id = if let Some(binding) = &previous {
            Some(binding.zion_session_id.clone())
        } else if let Some((writer, _)) = &mut zion {
            let bound = writer.tool("session_start", json!({
                "cwd":work,"agent_session_id":session,"origin":format!("crew:{}",run.assignment_id)
            })).await.map_err(Failure::Transport)?;
            Some(bound["session"].as_str().filter(|_| bound["domain"].as_str() == domain.as_deref()
                && bound["created"] == true).ok_or_else(|| Failure::Transport(
                    "O Zion não confirmou a sessão da consulta".into()))?.to_owned())
        } else {
            None
        };
        let provider_name = match provider { Provider::Claude => "claude", Provider::Codex => "codex" };
        let mut tried = HashSet::new();
        let mut used_reserve = if let Some(binding) = &previous {
            restore_model(&mut adapter, &session, binding, stop).await?;
            false
        } else {
            choose_model(&mut adapter, &session, provider_name, model_settings.as_ref(), &mut tried, stop).await?
        };
        advance(journal, state, "running", None).map_err(Failure::Transport)?;
        if reviewer.is_some() {
            adapter.quota(stop).await;
        }
        let mut source = match (previous.as_ref().and_then(|binding| binding.base_sha.as_deref()), base_sha.as_deref()) {
            (Some(old), Some(new)) if old != new =>
                format!("A base da cópia mudou do commit {old} para {new}. Releia os arquivos que usar."),
            (_, Some(sha)) => format!("A pasta contém uma cópia do commit {sha}."),
            _ => "Nenhum repositório foi fornecido.".to_owned(),
        };
        if let Some(repo) = run.repo.as_ref().filter(|_| full_access) {
            source.push_str(&format!(" Para alterações solicitadas no repositório, use a pasta local {}.", repo.path.display()));
        }
        if let Some(composition) = composition {
            source = format!("Workspace de leitura: {}", composition.resources.iter().map(|item| {
                format!("./{} no commit {}", item.alias, item.sha)
            }).collect::<Vec<_>>().join(", "));
        }
        if !run.approval.live_folders.is_empty() {
            let folders = run.approval.live_folders.iter().map(|folder| {
                format!("{} ({})", folder.alias, folder.resource_id)
            }).collect::<Vec<_>>().join(", ");
            source.push_str(&format!(" Pastas ao vivo: {folders}. Use crew_folder_list e crew_folder_read por ID."));
        }
        let prompt = match answer_max_chars {
            Some(limit) => format!(
                "Responda de forma independente na Oficina, no formato pedido abaixo, em até {limit} caracteres. \
                 A conversa é somente leitura. {source} Sua resposta final começa com {{ e termina com }}, \
                 sem cercas Markdown.\n\n{}", run.request,
            ),
            None if full_access => format!(
                "Você tem acesso aos arquivos, aplicativos e terminal deste Mac com as permissões da conta local. \
                 Use as ferramentas para executar o que o usuário pediu. A pasta pessoal é {}. \
                 {source} Entregue sua resposta final em até 1.500 caracteres.\n\n{zion_guide}{}", home.display(), run.request,
            ),
            None => format!(
                "Responda de forma independente em até 1.500 caracteres na Oficina. \
                 A conversa é somente leitura. {source} Quando precisar de uma escolha ou informação do usuário +                 para continuar, use a ferramenta de pergunta disponível e aguarde a resposta antes de prosseguir. +                 Entregue sua resposta final.\n\n{zion_guide}{}", run.request,
            ),
        };
        let result = loop {
            match adapter.prompt(&session, prompt.clone(), stop, activity::Journal::new(journal, state), |update| {
                if let Some(observed) = observed_cost(update) {
                    cost = Some(observed);
                }
                collect_answer(update, &mut text)
            }).await {
                Ok(result) => break result,
                Err(error) => {
                    quota_reset = adapter.take_quota_refusal().filter(|_| *provider == Provider::Codex);
                    if quota_reset.is_some() {
                        return Err(error);
                    }
                    let allow_reserve = model_settings.as_ref().filter(|settings| !resume
                        && (settings.policy == "automatic" || settings.policy == "ask" && !used_reserve));
                    let Some(settings) = allow_reserve.filter(|_| adapter.model_unavailable() && text.trim().is_empty()) else {
                        return Err(error);
                    };
                    choose_reserve(&mut adapter, &session, provider_name, settings, &mut tried, stop).await?;
                    used_reserve = true;
                }
            }
        };
        let chosen = json!({"provider":provider_name,"model":adapter.current_model_option(false),
                            "effort":adapter.current_model_option(true),"reserve":used_reserve});
        Ok::<_, Failure>((session, id, result, chosen))
    }.await;
    if !adapter.terminate().await {
        std::mem::forget(temporary);
        return Err(("unknown", "O Mac não confirmou o fim da consulta".into()));
    }
    if let Some(lease) = &lease {
        lease.stopped().map_err(partial)?;
    }
    if let Some(reset) = quota_reset {
        return Err(if stop.load(Ordering::Acquire) { stopped() } else { ("quota_exhausted", reset) });
    }
    let (session, zion_session, result, chosen) = match turn {
        Ok(value) => value,
        Err(Failure::Stopped) => return Err(stopped()),
        Err(Failure::AuthenticationRequired(provider)) => return Err(needs_login(provider)),
        Err(error) => {
            let reason = match error {
                Failure::Transport(reason) => reason,
                _ => "O adaptador encerrou durante a consulta".into(),
            };
            return Err(if resume { ("lost", reason) } else { partial(reason) });
        }
    };
    if stop.load(Ordering::Acquire) || result["stopReason"] == "cancelled" {
        return Err(stopped());
    }
    if result["stopReason"] != "end_turn" || text.trim().is_empty() {
        let reason = "O agente encerrou sem um parecer completo".into();
        return Err(if resume { ("lost", reason) } else { partial(reason) });
    }
    if let Some((writer, _)) = &mut zion {
        writer.tool("session_checkpoint", json!({
            "session":zion_session,"goal":"Responder ao painel da Oficina","status":"done",
            "done":["Resposta recebida"],"verify":["Perfil de permissão e encerramento do ACP confirmados pelo host"]
        })).await.map_err(partial)?;
    }
    let answer: String = match answer_max_chars {
        Some(_) if text.len() > STAGE_ANSWER_CEILING => {
            return Err(partial(format!(
                "A resposta passou do teto absoluto de {STAGE_ANSWER_CEILING} bytes. Nada foi cortado."
            )))
        }
        Some(_) => text.trim().to_owned(),
        None => text.trim().chars().take(4000).collect(),
    };
    let mut reply = json!({"tree_stopped":true,"zion_session_id":zion_session,"provider_session_id":session,
                           "base_sha":base_sha,"profile":profile,"answer":answer,"model":chosen});
    if let Some(composition) = composition {
        reply["workspace"] = json!(composition.resources);
    }
    if full_access {
        reply["full_access"] = json!(true);
    }
    if let Some(request) = dispatch {
        if let Some(lease) = &lease {
            lease.save(&Binding {
                origin: request.origin_assignment_id.ok_or_else(|| partial("Origem da sessão ausente".into()))?,
                provider: provider.zion_agent().into(), profile: binding_profile, repo: run.repo.clone(),
                provider_session_id: session, zion_session_id: zion_session
                    .ok_or_else(|| partial("Sessão do Zion ausente".into()))?,
                base_sha,
                model: chosen["model"].as_str().map(str::to_owned),
                effort: chosen["effort"].as_str().map(str::to_owned),
            }).map_err(partial)?;
        }
        reply["conversation_session"] = json!({
            "id":request.id,"mode":request.mode,"workdir":lease.as_ref().map(|lease| &lease.work),
            "previous_base_sha":previous.as_ref().and_then(|binding| binding.base_sha.as_ref()),
            "elapsed_ms":started.elapsed().as_millis() as u64,
            "usage":turn_usage(&result),"reported_cost":cost,
        });
    }
    Ok(reply)
}

async fn restore_model(
    adapter: &mut Adapter,
    session: &str,
    binding: &Binding,
    stop: &AtomicBool,
) -> Result<(), Failure> {
    for (value, effort) in [(binding.model.as_deref(), false), (binding.effort.as_deref(), true)] {
        if let Some(value) = value {
            if adapter.current_model_option(effort).as_deref() != Some(value) {
                adapter.choose_model_option(session, value, effort, stop).await?;
            }
        }
    }
    Ok(())
}

fn turn_usage(result: &Value) -> Value {
    let usage = &result["usage"];
    let quota = &result["_meta"]["quota"]["token_count"];
    let count = |normal: &str, extension: &str| usage[normal].as_u64().or_else(|| quota[extension].as_u64());
    let counts = [
        ("input_tokens", count("inputTokens", "inputTokens")),
        ("output_tokens", count("outputTokens", "outputTokens")),
        ("cache_read_tokens", count("cachedReadTokens", "cachedInputTokens")),
        ("cache_write_tokens", count("cachedWriteTokens", "cachedWriteTokens")
            .or_else(|| quota["cacheWriteInputTokens"].as_u64())),
        ("total_tokens", count("totalTokens", "totalTokens")),
    ];
    let reported: serde_json::Map<String, Value> = counts.into_iter()
        .filter_map(|(name, number)| number.map(|value| (name.into(), json!(value))))
        .collect();
    if reported.is_empty() { Value::Null } else { Value::Object(reported) }
}

fn observed_cost(update: &Value) -> Option<Value> {
    let amount = update["cost"]["amount"].as_f64()?;
    let currency = update["cost"]["currency"].as_str()?;
    (update["sessionUpdate"] == "usage_update" && amount.is_finite() && amount >= 0.0
        && currency.len() == 3 && currency.bytes().all(|c| c.is_ascii_uppercase()))
        .then(|| json!({"amount":amount,"currency":currency}))
}

async fn choose_model(
    adapter: &mut Adapter,
    session: &str,
    provider: &str,
    settings: Option<&ModelSelection>,
    tried: &mut HashSet<String>,
    stop: &AtomicBool,
) -> Result<bool, Failure> {
    let Some(settings) = settings else {
        return Ok(false);
    };
    let Some(primary) = &settings.primary else {
        return Ok(false);
    };
    if primary.provider != provider {
        return Err(Failure::Transport(
            "O modelo pertence a outro adaptador".into(),
        ));
    }
    tried.insert(primary.model.clone());
    match adapter
        .choose_model_option(session, &primary.model, false, stop)
        .await
    {
        Ok(()) => {
            if let Some(effort) = &primary.effort {
                adapter
                    .choose_model_option(session, effort, true, stop)
                    .await?;
            }
            Ok(false)
        }
        Err(Failure::Transport(_)) if matches!(settings.policy.as_str(), "automatic" | "ask") => {
            choose_reserve(adapter, session, provider, settings, tried, stop).await?;
            Ok(true)
        }
        Err(error) => Err(error),
    }
}

async fn choose_reserve(
    adapter: &mut Adapter,
    session: &str,
    provider: &str,
    settings: &ModelSelection,
    tried: &mut HashSet<String>,
    stop: &AtomicBool,
) -> Result<(), Failure> {
    let available = adapter.model_options(false);
    let mut choices: Vec<_> = settings
        .reserves
        .iter()
        .filter(|choice| {
            choice.provider == provider
                && !tried.contains(&choice.model)
                && available.iter().any(|model| model["value"] == choice.model)
        })
        .collect();
    let no_choice = "Os modelos de reserva estão indisponíveis";
    if choices.is_empty() {
        return Err(Failure::Transport(no_choice.into()));
    }
    if settings.policy == "ask" {
        let fields = json!([{"id":"0","label":"Modelo de reserva","choices":
            choices.iter().map(|choice| &choice.model).collect::<Vec<_>>(),"multiple":false,"boolean":false}]);
        let decision = adapter
            .decision(
                "question",
                "O modelo principal está indisponível. Qual modelo de reserva pode responder?",
                fields,
                stop,
            )
            .await?;
        let index = decision
            .as_ref()
            .filter(|answer| answer["decision"] == "allow")
            .and_then(|answer| answer["values"]["0"].as_u64())
            .and_then(|index| usize::try_from(index).ok())
            .filter(|index| *index < choices.len());
        let Some(index) = index else {
            return Err(Failure::Transport(
                "A troca de modelo não foi autorizada".into(),
            ));
        };
        choices = vec![choices[index]];
    }
    let mut result = Err(Failure::Transport(no_choice.into()));
    for choice in choices {
        tried.insert(choice.model.clone());
        result = apply_choice(adapter, session, choice, stop).await;
        if result.is_ok() || !matches!(result, Err(Failure::Transport(_))) {
            break;
        }
    }
    result
}

async fn apply_choice(
    adapter: &mut Adapter,
    session: &str,
    choice: &Choice,
    stop: &AtomicBool,
) -> Result<(), Failure> {
    adapter
        .choose_model_option(session, &choice.model, false, stop)
        .await?;
    if let Some(effort) = &choice.effort {
        adapter
            .choose_model_option(session, effort, true, stop)
            .await?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(step: Value) -> Result<PanelRun, serde_json::Error> {
        serde_json::from_value(json!({
            "protocol": 1, "assignment_id": Uuid::nil(), "task_id": Uuid::nil(), "revision": 1, "attempt": 1,
            "repo": null, "approval": {"base_sha": null}, "request": "pedido", "step": step,
        }))
    }

    #[cfg(target_os = "macos")]
    #[tokio::test]
    async fn bot_access_is_local_and_reenabling_creates_a_new_grant() {
        let home = std::env::temp_dir().canonicalize().unwrap();
        let root = delegation::Snapshot(home.join(format!("bot-access-{}", Uuid::new_v4())));
        create_dir(&root.0).unwrap();
        let runtime = root.0.join("runtime");
        write_private(&runtime, b"fixture").unwrap();
        let config = json!({"node":runtime,"claude":runtime,"adapter":runtime,
            "profile":root.0,"zion_url":"","repos":[]});
        write_private(&root.0.join("host.json"), &serde_json::to_vec(&config).unwrap()).unwrap();
        let host = Host::new(home.clone(), root.0.clone()).unwrap();
        let bot = Uuid::new_v4();

        assert!(!host.bot_full_access(bot, "claude", None).await.unwrap());
        assert!(host.handle("crew.bot_full_access", json!({"bot":bot,"enabled":true})).await.is_err());
        assert!(host.bot_full_access(bot, "claude", Some(true)).await.unwrap());
        let first = host_grants(&root.0).unwrap()[&bot].revision;
        assert!(host.bot_full_access(bot, "claude", Some(true)).await.unwrap());
        assert_eq!(host_grants(&root.0).unwrap()[&bot].revision, first);

        let host = Host::new(home, root.0.clone()).unwrap();
        assert!(host.bot_full_access(bot, "claude", None).await.unwrap());
        assert!(!host.bot_full_access(bot, "codex", None).await.unwrap());
        let assignment = Uuid::new_v4();
        let runs = root.0.join("runs");
        create_dir(&runs).unwrap();
        let journal = runs.join(assignment.to_string());
        create_dir(&journal).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        host.running.lock().await.insert(assignment, stop.clone());
        host.full_access_runs.lock().await.insert(assignment, bot);
        let finish = async {
            while !stop.load(Ordering::Acquire) {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            let mut state = State { fingerprint: String::new(), status: "running".into(),
                events: vec![], result: None };
            advance(&journal, &mut state, "cancelled", None).unwrap();
            host.full_access_runs.lock().await.remove(&assignment);
        };
        let (revoked, ()) = tokio::time::timeout(Duration::from_secs(2), async {
            tokio::join!(host.bot_full_access(bot, "claude", Some(false)), finish)
        }).await.unwrap();
        assert!(!revoked.unwrap());
        assert_eq!(load_state(&journal).unwrap().status, "cancelled");
        assert!(host_grants(&root.0).unwrap().is_empty());
        assert!(host.bot_full_access(bot, "claude", Some(true)).await.unwrap());
        assert_ne!(host_grants(&root.0).unwrap()[&bot].revision, first);
    }

    #[test]
    fn conversation_dispatch_distinguishes_open_resume_and_aside() {
        let assignment = Uuid::new_v4();
        let mut request = json!({
            "mode":"open", "id":Uuid::new_v4(), "thread_id":Uuid::new_v4(), "agent_id":Uuid::new_v4(),
            "origin_assignment_id":assignment, "provider_session_id":null, "zion_session_id":null,
            "workdir":null, "previous_base_sha":null, "model":null,
        });
        let parse = |value| serde_json::from_value::<Dispatch>(value).unwrap();
        assert!(parse(request.clone()).valid(assignment));
        assert!(!parse(request.clone()).valid(Uuid::new_v4()));
        request["mode"] = json!("resume");
        assert!(!parse(request.clone()).valid(Uuid::new_v4()));
        request["provider_session_id"] = json!("provider");
        request["zion_session_id"] = json!("ses_fixture");
        request["workdir"] = json!("/tmp/oficina/path");
        assert!(parse(request.clone()).valid(Uuid::new_v4()));
        assert!(!parse(request).valid(assignment));
        assert!(parse(json!({"mode":"aside"})).valid(Uuid::new_v4()));
        assert!(!parse(json!({"mode":"aside", "id":Uuid::new_v4()})).valid(Uuid::new_v4()));
    }

    #[test]
    fn turn_usage_keeps_cache_counts_and_allows_unreported_metrics() {
        let result = json!({"usage":{"inputTokens":13,"outputTokens":4,"cachedReadTokens":105,"totalTokens":122},
                            "_meta":{"quota":{"token_count":{"cachedInputTokens":999,"cachedWriteTokens":0}}}});
        assert_eq!(turn_usage(&result),
                   json!({"input_tokens":13,"output_tokens":4,"cache_read_tokens":105,
                          "cache_write_tokens":0,"total_tokens":122}));
        assert_eq!(turn_usage(&json!({"stopReason":"end_turn"})), Value::Null);
        assert_eq!(observed_cost(&json!({"sessionUpdate":"usage_update","used":345,"size":1000})), None);
        assert_eq!(observed_cost(&json!({"sessionUpdate":"usage_update","cost":{"amount":0.01,"currency":"USD"}})),
                   Some(json!({"amount":0.01,"currency":"USD"})));
    }

    #[test]
    fn stage_collects_final_chunks_without_rewriting_their_format() {
        let mut text = String::new();
        for update in [
            json!({"sessionUpdate":"agent_message_chunk","content":{"text":"Vou ler a fonte."}}),
            json!({"sessionUpdate":"tool_call","toolCallId":"read"}),
            json!({"sessionUpdate":"tool_call_update","toolCallId":"read","status":"completed"}),
            json!({"sessionUpdate":"agent_message_chunk","content":{"text":"```json\n"}}),
            json!({"sessionUpdate":"agent_message_chunk","content":{"text":"{}\n```"}}),
        ] {
            assert!(collect_answer(&update, &mut text).is_ok());
        }
        assert_eq!(text, "```json\n{}\n```");
    }

    #[test]
    fn stage_step_carries_its_answer_ceiling_and_old_steps_still_parse() {
        let base = json!({"kind": "panel_answer", "provider": "claude", "domain": "neo", "profile": "p"});
        let PanelStep::PanelAnswer { answer_max_chars, .. } = run(base.clone()).unwrap().step;
        assert_eq!(answer_max_chars, None);
        let mut stage = base.clone();
        stage["answer_max_chars"] = json!(15_000);
        stage["zion_read"] = json!(false);
        let PanelStep::PanelAnswer { answer_max_chars, zion_read, .. } = run(stage).unwrap().step;
        assert_eq!((answer_max_chars, zion_read), (Some(15_000), Some(false)));
        let mut unknown = base;
        unknown["answer_cut"] = json!(true);
        assert!(run(unknown).is_err());
    }

    #[test]
    fn step_with_accounts_from_the_core_parses_and_is_checked() {
        // P6 (E2E nativo, 16/12): o Core mandava contas e o Mac recusava o despacho inteiro.
        let mut step = json!({"kind": "panel_answer", "provider": "claude", "domain": "neo", "profile": "p",
            "contas": [{"conexao": "servico-e2e", "autorizacao": Uuid::nil()}]});
        let PanelStep::PanelAnswer { contas, .. } = run(step.clone()).unwrap().step;
        assert!(valid_accounts(&contas));
        assert_eq!(contas.unwrap()[0].conexao, "servico-e2e");
        step["contas"][0]["segredo"] = json!("x");
        assert!(run(step.clone()).is_err(), "campo além de conexão e autorização é recusado");
        step["contas"] = json!([{"conexao": "../fora", "autorizacao": Uuid::nil()}]);
        let PanelStep::PanelAnswer { contas, .. } = run(step).unwrap().step;
        assert!(!valid_accounts(&contas));
    }
}
