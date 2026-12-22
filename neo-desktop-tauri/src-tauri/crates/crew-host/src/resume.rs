use super::*;

pub(super) struct Source {
    work: PathBuf,
    provider_session: String,
    profile_origin: Uuid,
    head: String,
    branch: String,
}

/// Resume only a session with a stopped process tree in this host's journal.
pub(super) fn source(root: &Path, repo: &Repo, target: &ResumeTarget) -> Result<Source, String> {
    let runs = root.join("runs");
    let mut found = None;
    let mut latest = std::time::SystemTime::UNIX_EPOCH;
    for entry in fs::read_dir(&runs)
        .map_err(|_| "Não há sessões registradas neste Mac")?
        .flatten()
    {
        let folder = entry.path();
        if paths::private_dir(&folder).is_err() {
            continue;
        }
        let Some(original): Option<Run> = paths::private_file(&folder.join("run.json"))
            .ok()
            .and_then(|raw| serde_json::from_str(&raw).ok())
        else {
            continue;
        };
        if original.repo != *repo {
            continue;
        }
        let Ok(state) = load_state(&folder) else {
            continue;
        };
        if original
            .resume
            .as_ref()
            .is_some_and(|resume| resume.session == target.session)
            && matches!(state.status.as_str(), "accepted" | "running" | "unknown")
        {
            return Err("O Mac ainda não confirmou o encerramento da retomada anterior".into());
        }
        let result = state.result.unwrap_or_default();
        if result["zion_session_id"] != target.session || result["tree_stopped"] != true {
            continue;
        }
        let (provider, candidate, profile_origin) = match (&original.step, state.status.as_str()) {
            (Some(Step::Review { candidate, .. }), "reviewed") => {
                ("codex", candidate, original.assignment_id)
            }
            (_, "candidate") => ("claude", &result, original.assignment_id),
            (_, "resumed") => {
                let resume = original
                    .resume
                    .as_ref()
                    .ok_or("Retomada sem sessão de origem")?;
                let origin = serde_json::from_value(result["profile_origin"].clone())
                    .map_err(|_| "A origem do perfil ACP não foi registrada")?;
                (resume.provider.as_str(), &result, origin)
            }
            _ => continue,
        };
        if provider != target.provider {
            continue;
        }
        let modified = fs::metadata(folder.join("state.json"))
            .and_then(|meta| meta.modified())
            .map_err(|_| "Diário ACP indisponível")?;
        if modified < latest {
            continue;
        }
        latest = modified;
        let field = |key: &str| {
            candidate[key]
                .as_str()
                .map(str::to_owned)
                .ok_or("Diário ACP incompleto")
        };
        let session = result["provider_session_id"]
            .as_str()
            .filter(|id| Uuid::parse_str(id).is_ok())
            .ok_or("ID da sessão ACP inválido")?;
        found = Some(Source {
            work: PathBuf::from(field("worktree")?),
            provider_session: session.to_owned(),
            head: field("head_sha")?,
            branch: field("branch")?,
            profile_origin,
        });
    }
    let source = found.ok_or("O Mac não encontrou uma sessão ACP parada deste repositório")?;
    if !source
        .work
        .starts_with(root.join("worktrees").join(&repo.domain))
        || source.work.canonicalize().ok().as_ref() != Some(&source.work)
        || source.head != paths::git(&source.work, &["rev-parse", "HEAD"])?
        || source.branch != paths::git(&source.work, &["symbolic-ref", "--short", "HEAD"])?
        || !paths::git(&source.work, &["status", "--porcelain"])?.is_empty()
    {
        return Err("O worktree da sessão mudou depois de parar".into());
    }
    let processes = std::process::Command::new("/bin/ps")
        .args(["-ax", "-o", "command="])
        .output()
        .map_err(|_| "Não foi possível conferir os processos ACP ativos")?;
    if !processes.status.success()
        || String::from_utf8_lossy(&processes.stdout).contains(&source.provider_session)
    {
        return Err("Ainda há um processo da sessão ACP no Mac".into());
    }
    Ok(source)
}

/// Bring the profile of the original review up to the current policy before loading its session.
fn refresh_policy(
    root: &Path,
    home: &Path,
    cfg: &Config,
    reviewer: &paths::Reviewer<'_>,
    origin: &Path,
) -> Result<(), String> {
    let review: Run = serde_json::from_str(&paths::private_file(&origin.join("run.json"))?)
        .map_err(|_| "A revisão de origem não pôde ser lida")?;
    // These reviews deny the whole disk except their own copy. The general policy would widen them.
    if review.task_workspace.is_some() || review.correction().is_some() {
        return Ok(());
    }
    let settings = reviewer.settings(cfg, root, home, origin, !review.domain().is_empty());
    update_codex_config(&origin.join("review-profile"), &settings)
}

pub(super) async fn run(
    root: &Path,
    home: &Path,
    journal: &Path,
    cfg: &Config,
    run: &Run,
    source: Source,
    stop: &AtomicBool,
    state: &mut State,
) -> Result<Value, RunError> {
    let failed = |reason| ("failed", reason);
    let partial = |reason| ("partial", reason);
    let target = run
        .resume
        .as_ref()
        .ok_or_else(|| failed("Sessão de origem ausente".into()))?;
    let codex = target.provider == "codex";
    let agent = if codex { "codex" } else { "claude_code" };
    let domain = &run.repo.domain;
    let mut host = phase_client(root, cfg, domain).await.map_err(failed)?;
    let mut zion = Zion::open(
        &cfg.zion_url,
        cfg.token(root, domain, false).map_err(failed)?,
        domain,
        agent,
        false,
    )
    .await
    .map_err(failed)?;
    let reader = if codex {
        Some(
            Zion::open(
                &cfg.zion_url,
                cfg.token(root, domain, true).map_err(failed)?,
                domain,
                agent,
                true,
            )
            .await
            .map_err(failed)?,
        )
    } else {
        None
    };
    let record = zion
        .tool("record_get", json!({"id":target.session,"full":true}))
        .await
        .map_err(failed)?;
    if record["agent"] != agent
        || record["agent_session_id"] != source.provider_session
        || record["domain"] != *domain
        || record["cwd"].as_str() != source.work.to_str()
    {
        return Err(failed(
            "O Zion não confirmou a identidade da sessão parada".into(),
        ));
    }
    let checkpoint_version = record["checkpoints"]
        .as_array()
        .and_then(|items| items.last())
        .cloned();
    let task = record["task"].as_str();
    let tmp = journal.join("tmp");
    create_dir(&tmp).map_err(failed)?;
    let guard = journal.join("guard.py");
    let binding = journal.join("session");
    write_private(&guard, HOOK.as_bytes()).map_err(failed)?;
    write_private(&binding, target.session.as_bytes()).map_err(failed)?;
    write_private(
        &journal.join("review_commands"),
        requests::COMMANDS.as_bytes(),
    )
    .map_err(failed)?;
    let reviewer = if codex {
        Some(cfg.reviewer().map_err(failed)?)
    } else {
        None
    };
    let origin = root.join("runs").join(source.profile_origin.to_string());
    let profile = origin.join("review-profile");
    let mut credentials = None;
    if let Some(reviewer) = &reviewer {
        paths::private_dir(&profile).map_err(failed)?;
        refresh_policy(root, home, cfg, reviewer, &origin).map_err(failed)?;
        let auth =
            paths::private_file(&reviewer.runtime.profile.join("auth.json")).map_err(failed)?;
        write_private(&profile.join("auth.json"), auth.as_bytes()).map_err(failed)?;
        credentials = Some(ReviewCredentials(profile.join("auth.json")));
    }
    let mut adapter = Adapter::spawn(
        cfg,
        home,
        &source.work,
        &tmp,
        domain,
        reviewer
            .as_ref()
            .map(|reviewer| (reviewer, profile.as_path())),
        request_settings(run, journal),
        None,
        None,
        None,
    )
    .map_err(failure)?;
    let mut locked = false;
    let turn = async {
        host.tool("office_resume", json!({"session":target.session,"version":record["version"]}))
            .await.map_err(Failure::Transport)?;
        locked = true;
        let existing = &source.provider_session;
        if let (Some(reviewer), Some(reader)) = (&reviewer, &reader) {
            adapter.load_session("session/load", existing,
                json!({"cwd":source.work,"mcpServers":[reader.acp_mcp()]}), stop).await?;
            adapter.set_mode(existing, &reviewer.policy.mode, stop).await?;
        } else {
            adapter.claude_session(&source.work, &cfg.profile, &guard, &binding,
                vec![zion.acp_mcp()], Some(existing), stop).await?;
        }
        advance(journal, state, "running", None).map_err(Failure::Transport)?;
        adapter.quota(stop).await;
        let ending = if codex {
            "Trabalhe em leitura. Ao concluir, dê a resposta ao pedido."
        } else {
            "Ao concluir, salve um checkpoint semântico novo no Zion com status paused, done e verify preenchidos."
        };
        let mut answer = String::new();
        let prompt = format!("Retomada aprovada da Oficina. Sessão Zion {}.\n{}\n\n{}",
            target.session, run.request, ending);
        let call = adapter.prompt(existing, prompt, stop, activity::Journal::new(journal, state),
            |update| collect_answer(update, &mut answer));
        let result = if let Some(task) = task {
            tokio::select! {
                result = call => result?,
                reason = monitor_lease(&mut zion, task, &target.session) => return Err(Failure::Transport(reason))
            }
        } else { call.await? };
        Ok::<_, Failure>((result, answer))
    }.await;
    if !adapter.terminate().await {
        return Err((
            "unknown",
            "O Mac não confirmou o fim da sessão ACP retomada".into(),
        ));
    }
    drop(credentials);
    let result = async {
        let (result, answer) = turn.map_err(failure)?;
        if stop.load(Ordering::Acquire) || result["stopReason"] == "cancelled" {
            return Err(("cancelled", "Encerramento da árvore ACP confirmado".into()));
        }
        if result["stopReason"] != "end_turn" {
            return Err(partial("O turno ACP retomado não concluiu".into()));
        }
        if let Some(task) = task {
            check_lease(&mut zion, task, &target.session).await.map_err(partial)?;
        }
        if codex {
            if answer.trim().is_empty() || !paths::git(&source.work, &["status", "--porcelain"]).map_err(partial)?.is_empty()
                || paths::git(&source.work, &["rev-parse", "HEAD"]).map_err(partial)? != source.head
            {
                return Err(partial("A retomada em leitura não produziu resposta válida".into()));
            }
            let token = cfg.token(root, domain, false).map_err(partial)?;
            zion = Zion::open(&cfg.zion_url, token, domain, agent, false)
                .await.map_err(|reason| partial(format!("Zion após o turno do Codex: {reason}")))?;
            zion.tool("session_checkpoint", json!({
                "session":target.session, "goal":"Retomada ACP da Oficina", "status":"paused",
                "done":["Turno do Codex concluído na sessão original"],
                "verify":[format!("O host conferiu a árvore e o SHA {}", source.head)]
            })).await.map_err(|reason| partial(format!("Checkpoint da retomada do Codex: {reason}")))?;
        }
        let record = zion.tool("record_get", json!({"id":target.session,"full":true})).await
            .map_err(|reason| partial(format!("Conferência do checkpoint da retomada: {reason}")))?;
        let cp = record["checkpoints"].as_array().and_then(|items| items.last())
            .filter(|cp| Some(*cp) != checkpoint_version.as_ref() && cp["type"] == "semantic"
                && cp["done"].as_array().is_some_and(|items| !items.is_empty())
                && cp["verify"].as_array().is_some_and(|items| !items.is_empty()))
            .ok_or_else(|| partial("A retomada não produziu um checkpoint novo".into()))?;
        if !matches!(record["status"].as_str(), Some("paused" | "done")) {
            return Err(partial("A sessão retomada não foi registrada como parada".into()));
        }
        let head = if codex { source.head.clone() } else {
            paths::commit(&source.work, &source.branch, &source.head)
                .map_err(partial)?.unwrap_or_else(|| source.head.clone())
        };
        Ok(json!({
            "zion_session_id":target.session,"provider_session_id":source.provider_session,"tree_stopped":true,
            "worktree":source.work,"branch":source.branch,"head_sha":head,"base_sha":source.head,
            "checkpoint_at":cp["at"],"profile_origin":source.profile_origin,
            "answer": answer.chars().take(1000).collect::<String>()
        }))
    }.await;
    if locked && result.is_err() {
        let _ = host
            .tool("office_pause", json!({"session":target.session}))
            .await;
    }
    result
}

fn failure(error: Failure) -> RunError {
    match error {
        Failure::Stopped => ("cancelled", "Encerramento da árvore ACP confirmado".into()),
        Failure::ExitedDuringRequest => {
            ("partial", "Sessão ACP interrompida durante o pedido".into())
        }
        Failure::Transport(reason) => ("partial", reason),
        Failure::AuthenticationRequired(provider) => crate::needs_login(provider),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resumed_review_takes_the_current_policy_and_keeps_a_limited_scope() {
        let root = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(Uuid::new_v4().to_string());
        create_dir(&root).unwrap();
        let root = delegation::Snapshot(root);
        for name in ["claude", "codex"] {
            create_dir(&root.0.join(name)).unwrap();
        }
        let binary = "/usr/bin/true";
        let config = json!({
            "claude": binary, "node": binary, "adapter": binary,
            "profile": root.0.join("claude"), "repos": [], "zion_url": "",
            "reviewers": {"codex": {"binary": binary, "adapter": binary, "profile": root.0.join("codex")}}
        });
        write_private(&root.0.join("host.json"), config.to_string().as_bytes()).unwrap();
        let cfg = Config::load(&root.0).unwrap();
        let reviewer = cfg.reviewer().unwrap();
        let old = "approval_policy = \"never\"\n";
        let refresh = |name: &str, scope: Value| {
            let origin = root.0.join(name);
            let profile = origin.join("review-profile");
            create_dir(&origin).unwrap();
            create_dir(&profile).unwrap();
            let mut run = json!({
                "protocol": PROTOCOL, "assignment_id": Uuid::new_v4(), "task_id": Uuid::new_v4(),
                "revision": 1, "attempt": 1, "request": "Revisar",
                "repo": {"domain": "sala", "name": "app", "path": "/tmp/app"},
                "approval": {"base_sha": "a", "profile": "b"}, "zion_refs": []
            });
            if !scope.is_null() {
                run["task_workspace"] = scope;
            }
            write_private(&origin.join("run.json"), run.to_string().as_bytes()).unwrap();
            write_private(&profile.join("config.toml"), old.as_bytes()).unwrap();
            write_private(&profile.join("rollout"), b"transcript").unwrap();
            refresh_policy(&root.0, &root.0, &cfg, &reviewer, &origin).unwrap();
            assert_eq!(paths::private_file(&profile.join("rollout")).unwrap(), "transcript");
            paths::private_file(&profile.join("config.toml")).unwrap()
        };

        let updated: Value = toml::from_str(&refresh("general", Value::Null)).unwrap();
        let denied = &updated["permissions"]["oficina-review"]["filesystem"];
        for path in ["providers", "general", "codex"] {
            assert_eq!(denied[root.0.join(path).to_str().unwrap()], "deny");
        }
        let workspace = json!({
            "device_id": "mac", "edit": {"resource_id": Uuid::new_v4(), "alias": "app", "sha": "a"}, "read": []
        });
        assert_eq!(refresh("limited", workspace), old);
    }
}
