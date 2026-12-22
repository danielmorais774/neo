use super::*;
use reqwest::Url;

pub(super) const TOKEN_ENV: &str = "NEO_CREW_ASSIGNMENT_TOKEN";

pub(super) struct CrewMcp {
    url: Url,
    token: String,
}

impl CrewMcp {
    pub fn new(core_url: &str, token: String) -> Result<Self, String> {
        let mut url = Url::parse(core_url).map_err(|_| "Endereço do Core indisponível")?;
        let loopback = url
            .host_str()
            .is_some_and(|host| host == "localhost" || host == "127.0.0.1" || host == "[::1]");
        if (url.scheme() != "https" && !(url.scheme() == "http" && loopback))
            || url.host_str().is_none()
            || !url.username().is_empty()
            || url.password().is_some()
            || url.query().is_some()
            || url.fragment().is_some()
            || token.len() != 43
            || !token
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_')
        {
            return Err("Endereço ou credencial MCP da Oficina inválido".into());
        }
        url.set_path(&format!(
            "{}/api/v1/crew/mcp",
            url.path().trim_end_matches('/')
        ));
        Ok(Self { url, token })
    }

    pub fn acp(&self) -> Value {
        json!({
            "type":"http","name":"neo-crew","url":self.url.as_str(),
            "headers":[{"name":"Authorization","value":format!("Bearer {}", self.token)}]
        })
    }

    pub fn codex_settings(&self, settings: &mut Value, live_folders: bool) {
        let names: &[&str] = if live_folders {
            &["crew_folder_list", "crew_folder_read"]
        } else {
            &["crew_reply"]
        };
        let tools: serde_json::Map<String, Value> = names.iter()
            .map(|name| ((*name).to_owned(), json!({"approval_mode": "approve"})))
            .collect();
        settings["mcp_servers"]["neo-crew"] = json!({
            "url": self.url.as_str(), "bearer_token_env_var": TOKEN_ENV,
            "enabled_tools": names, "tools": tools,
        });
        let exclude = &mut settings["shell_environment_policy"]["exclude"];
        if let Some(exclude) = exclude.as_array_mut() {
            exclude.push(json!(TOKEN_ENV));
        } else {
            *exclude = json!([TOKEN_ENV]);
        }
    }

    pub fn token(&self) -> &str {
        &self.token
    }

    pub async fn close(self) {
        if let Ok(http) = reqwest::Client::builder()
            .timeout(Duration::from_secs(3))
            .redirect(reqwest::redirect::Policy::none())
            .build()
        {
            let _ = http.delete(self.url).bearer_auth(self.token).send().await;
        }
    }
}

pub(super) async fn consult(
    root: &Path,
    home: &Path,
    journal: &Path,
    cfg: &Config,
    run: &Run,
    stop: &AtomicBool,
    state: &mut State,
    mcp: &CrewMcp,
) -> Result<Value, RunError> {
    let failed = |reason| ("failed", reason);
    let partial = |reason| ("partial", reason);
    if cfg.inspect(&run.repo, true).map_err(failed)? != run.approval {
        return Err(failed("A base ou o perfil mudou antes da consulta".into()));
    }
    if stop.load(Ordering::Acquire) {
        return Err(("cancelled", "Consulta parada antes de iniciar".into()));
    }
    let reviewer = cfg.reviewer().map_err(failed)?;
    let domain = &run.repo.domain;
    let mut zion = Zion::open(
        &cfg.zion_url,
        cfg.token(root, domain, false).map_err(failed)?,
        domain,
        &reviewer.policy.agent,
        false,
    )
    .await
    .map_err(failed)?;
    let reader = Zion::open(
        &cfg.zion_url,
        cfg.token(root, domain, true).map_err(failed)?,
        domain,
        &reviewer.policy.agent,
        true,
    )
    .await
    .map_err(failed)?;

    let parent = root.join("worktrees").join(domain);
    fs::create_dir_all(&parent).map_err(|_| failed("Pasta de consultas indisponível".into()))?;
    if parent.canonicalize().ok().as_ref() != Some(&parent) {
        return Err(failed(
            "A pasta de consultas contém um link simbólico".into(),
        ));
    }
    let work = parent.join(format!("consulta-{}", run.assignment_id));
    create_dir(&work).map_err(failed)?;
    let snapshot = Snapshot(work);
    paths::export_commit(&run.repo.path, &run.approval.base_sha, &snapshot.0).map_err(failed)?;
    let (mut adapter, _credentials) = spawn_reviewer(
        root,
        home,
        cfg,
        domain,
        &snapshot.0,
        &reviewer,
        request_settings(run, journal),
        Some(mcp),
    )?;
    let turn = async {
        let session = adapter.review_session(&snapshot.0, vec![reader.acp_mcp()],
                                             &reviewer.policy.mode, stop).await?;
        let bound = zion.tool("session_start", json!({
            "cwd":snapshot.0,"agent_session_id":session,"origin":format!("crew:{}",run.assignment_id)
        })).await.map_err(Failure::Transport)?;
        let id = bound["session"].as_str().filter(|_| bound["domain"] == *domain && bound["created"] == true)
            .ok_or_else(|| Failure::Transport("O Zion não confirmou a sessão da consulta".into()))?;
        advance(journal, state, "running", None).map_err(Failure::Transport)?;
        adapter.quota(stop).await;
        let prompt = format!(
            "Responda a uma consulta da Oficina em modo somente leitura. O diretório atual contém o commit base {}. Use crew_reply do MCP neo-crew para enviar uma única resposta em texto ao coder. Encerre o turno após registrar a resposta. A consulta não é uma revisão de entrega.\n\nPergunta:\n{}",
            run.approval.base_sha, run.request,
        );
        let result = adapter.prompt(&session, prompt, stop, activity::Journal::new(journal, state),
            |_| Ok(())).await?;
        Ok::<_, Failure>((session, id.to_owned(), result))
    }.await;
    if !adapter.terminate().await {
        // Preserve the snapshot while confirmation of process exit is unavailable.
        std::mem::forget(snapshot);
        return Err((
            "unknown",
            "O Mac não conseguiu confirmar o fim da consulta".into(),
        ));
    }
    let (session, zion_session, result) = match turn {
        Ok(value) => value,
        Err(Failure::Stopped) => {
            return Err(("cancelled", "Encerramento da árvore ACP confirmado".into()))
        }
        Err(Failure::Transport(reason)) => return Err(partial(reason)),
        Err(Failure::AuthenticationRequired(provider)) => return Err(crate::needs_login(provider)),
        Err(Failure::ExitedDuringRequest) => {
            return Err(partial("O adaptador encerrou durante a consulta".into()))
        }
    };
    if stop.load(Ordering::Acquire) || result["stopReason"] == "cancelled" {
        return Err(("cancelled", "Encerramento da árvore ACP confirmado".into()));
    }
    if result["stopReason"] != "end_turn" {
        return Err(partial("O revisor não concluiu o turno da consulta".into()));
    }
    zion.tool("session_checkpoint", json!({
        "session":zion_session,"goal":"Responder a uma consulta da Oficina","status":"done",
        "done":["Turno da consulta encerrado"],"verify":["Commit base exportado e encerramento do ACP confirmados pelo host"]
    })).await.map_err(partial)?;
    Ok(json!({"tree_stopped":true,"zion_session_id":zion_session,"provider_session_id":session}))
}

pub(super) struct Snapshot(pub PathBuf);

impl Drop for Snapshot {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
        let _ = fs::remove_file(self.0.with_extension("index"));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codex_profile_exposes_only_tools_from_the_assignment_scope() {
        let token = "a".repeat(43);
        let mcp = CrewMcp::new("http://127.0.0.1:3000", token.clone()).unwrap();
        for (live_folders, expected) in [
            (false, &["crew_reply"][..]),
            (true, &["crew_folder_list", "crew_folder_read"][..]),
        ] {
            let mut settings = json!({"shell_environment_policy":{"exclude":["OTHER_TOKEN"]}});
            mcp.codex_settings(&mut settings, live_folders);
            let server = &settings["mcp_servers"]["neo-crew"];
            assert_eq!(server["enabled_tools"], json!(expected));
            assert_eq!(server["bearer_token_env_var"], TOKEN_ENV);
            assert_eq!(server["tools"].as_object().unwrap().len(), expected.len());
            for name in expected {
                assert_eq!(server["tools"][name]["approval_mode"], "approve");
            }
            assert_eq!(settings["shell_environment_policy"]["exclude"], json!(["OTHER_TOKEN", TOKEN_ENV]));
            assert!(!settings.to_string().contains(&token));
        }
    }
}
