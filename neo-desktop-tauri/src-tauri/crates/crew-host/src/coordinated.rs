use super::*;
use workspace::TaskComposition;

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Delivery {
    pub resource_id: Uuid,
    pub alias: String,
    pub base_sha: String,
    pub head_sha: String,
    pub target: String,
}

fn task_folder(work: &Path) -> Result<&Path, String> {
    work.parent()
        .ok_or_else(|| "Pasta da tarefa ausente".into())
}

pub(super) fn suite<'a>(
    root: &Path,
    config: &'a Config,
    scope: &TaskComposition,
) -> Result<(&'a [String], paths::ExternalChecks), String> {
    let mut repos = scope.edit_repos(root)?;
    repos.extend(scope.readonly().origins(root, config)?);
    config.workspace_checks(&repos)
}

pub(super) fn prepare(
    root: &Path,
    config: &Config,
    scope: &TaskComposition,
    folder: &Path,
    branch: &str,
) -> Result<(), String> {
    let repos = scope.edit_repos(root)?;
    for ((item, target), repo) in scope.edits().zip(&scope.edit_targets).zip(&repos) {
        if config.git_base(repo, paths::TreeScope::Review)? != item.sha
            || paths::git(&repo.path, &["symbolic-ref", "--short", "HEAD"])? != *target
        {
            return Err(format!("A base de {} mudou. Revise o escopo.", item.alias));
        }
    }
    let references = scope.readonly();
    let origins = references.origins(root, config)?;
    create_dir(folder)?;
    let mut prepared = Vec::new();
    let result = (|| {
        references.export(&origins, folder)?;
        for (item, repo) in scope.edits().zip(&repos) {
            let work = folder.join(&item.alias);
            paths::create_worktree(repo, &work, branch, &item.sha)?;
            prepared.push((repo, item, work));
        }
        Ok(())
    })();
    if result.is_err() {
        let mut clean = true;
        for (repo, item, work) in prepared.into_iter().rev() {
            // Git refuses to remove a worktree with changes. Leave it for inspection.
            let removed = paths::check_candidate_branch(&work, branch, &item.sha, &item.sha)
                .is_ok()
                && paths::git(&repo.path, &["worktree", "remove", &work.to_string_lossy()]).is_ok();
            if removed {
                let _ = paths::git(
                    &repo.path,
                    &[
                        "update-ref",
                        "-d",
                        &format!("refs/heads/{branch}"),
                        &item.sha,
                    ],
                );
            }
            clean &= removed;
        }
        if clean && scope.edits().all(|item| !folder.join(&item.alias).exists()) {
            let _ = fs::remove_dir_all(folder);
        }
    }
    result
}

fn save_receipt<T: Serialize>(folder: &Path, name: &str, data: &T) -> Result<(), String> {
    let temporary = folder.join(format!("{}.tmp", Uuid::new_v4()));
    let bytes = serde_json::to_vec(data).map_err(|_| "Recibo inválido")?;
    write_private(&temporary, &bytes)?;
    fs::rename(&temporary, folder.join(name))
        .map_err(|_| "Não foi possível confirmar o recibo".into())
}

pub(super) fn commit(
    journal: &Path,
    run: &Run,
    work: &Path,
    proof: &mut Value,
    stop: &AtomicBool,
) -> Result<(), String> {
    let scope = run.task_workspace.as_ref().ok_or("Workspace ausente")?;
    let folder = task_folder(work)?;
    let previous = if let Some(Step::Correct { candidate, .. }) = &run.step {
        Some(deliveries(run, candidate)?)
    } else {
        None
    };
    save_receipt(journal, "composition-proof.json", proof)?;
    for (i, (item, target)) in scope.edits().zip(&scope.edit_targets).enumerate() {
        if stop.load(Ordering::Acquire) {
            return Err("Parada solicitada antes do commit da composição".into());
        }
        planner_current(run).map_err(|(_, reason)| reason)?;
        let path = folder.join(&item.alias);
        let parent = previous
            .as_ref()
            .map_or(item.sha.as_str(), |items| items[i].head_sha.as_str());
        let pending = format!("composition-{}.pending.json", item.resource_id);
        let head = paths::commit_with_receipt(&path, &run.branch(), parent, |tree| {
            if stop.load(Ordering::Acquire) {
                return Err("Parada solicitada antes de gravar o commit".into());
            }
            planner_current(run).map_err(|(_, reason)| reason)?;
            paths::validate_tree(&path, tree, paths::TreeScope::Review)?;
            save_receipt(journal, &pending, &json!({"parent": parent, "tree": tree}))
        })?
        .unwrap_or_else(|| parent.to_owned());
        paths::check_candidate_branch(&path, &run.branch(), &item.sha, &head)?;
        save_receipt(
            journal,
            &format!("composition-{}.json", item.resource_id),
            &Delivery {
                resource_id: item.resource_id,
                alias: item.alias.clone(),
                base_sha: item.sha.clone(),
                head_sha: head,
                target: target.clone(),
            },
        )?;
    }
    *proof = recover(journal, run, work)
        .ok_or("A composição não produziu alterações válidas para entregar")?;
    Ok(())
}

pub(super) fn recover(journal: &Path, run: &Run, work: &Path) -> Option<Value> {
    let scope = run.task_workspace.as_ref()?;
    let folder = task_folder(work).ok()?;
    let read = |name: &str| -> Option<Value> {
        serde_json::from_str(&paths::private_file(&journal.join(name)).ok()?).ok()
    };
    let mut proof = read("composition-proof.json")?;
    let mut items = Vec::new();
    for (item, target) in scope.edits().zip(&scope.edit_targets) {
        let path = folder.join(&item.alias);
        let receipt = if let Some(receipt) = read(&format!("composition-{}.json", item.resource_id))
        {
            serde_json::from_value::<Delivery>(receipt).ok()?
        } else {
            let pending = read(&format!("composition-{}.pending.json", item.resource_id))?;
            let head = paths::git(&path, &["rev-parse", "HEAD"]).ok()?;
            if paths::git(&path, &["show", "-s", "--format=%P", &head]).ok()?
                != pending["parent"].as_str()?
                || paths::git(&path, &["rev-parse", "HEAD^{tree}"]).ok()?
                    != pending["tree"].as_str()?
            {
                return None;
            }
            Delivery {
                resource_id: item.resource_id,
                alias: item.alias.clone(),
                base_sha: item.sha.clone(),
                head_sha: head,
                target: target.clone(),
            }
        };
        items.push(receipt);
    }
    proof["head_sha"] = json!(items.first()?.head_sha);
    proof["deliveries"] = json!(items);
    check_worktrees(run, work, &proof).ok()?;
    Some(proof)
}

pub(super) fn deliveries(run: &Run, candidate: &Value) -> Result<Vec<Delivery>, String> {
    let scope = run.task_workspace.as_ref().ok_or("Workspace ausente")?;
    let items: Vec<Delivery> = serde_json::from_value(candidate["deliveries"].clone())
        .map_err(|_| "Recibo da composição inválido")?;
    if items.len() != scope.edits().count()
        || items
            .first()
            .is_none_or(|item| candidate["head_sha"] != item.head_sha)
        || items.iter().all(|item| item.head_sha == item.base_sha)
        || items
            .iter()
            .zip(scope.edits().zip(&scope.edit_targets))
            .any(|(item, (expected, target))| {
                item.resource_id != expected.resource_id
                    || item.alias != expected.alias
                    || item.base_sha != expected.sha
                    || item.target != *target
                    || !valid_sha(&item.head_sha)
            })
    {
        return Err("O recibo não corresponde à composição aprovada".into());
    }
    Ok(items)
}

fn valid_sha(text: &str) -> bool {
    matches!(text.len(), 40 | 64) && text.bytes().all(|byte| byte.is_ascii_hexdigit())
}

pub(super) fn check_worktrees(
    run: &Run,
    work: &Path,
    candidate: &Value,
) -> Result<Vec<Delivery>, String> {
    let items = deliveries(run, candidate)?;
    let folder = task_folder(work)?;
    for item in &items {
        paths::check_candidate_branch(
            &folder.join(&item.alias),
            &run.branch(),
            &item.base_sha,
            &item.head_sha,
        )?;
    }
    Ok(items)
}

pub(super) fn export(
    root: &Path,
    config: &Config,
    run: &Run,
    work: &Path,
    candidate: &Value,
    snapshot: &Path,
) -> Result<(), String> {
    let scope = run.task_workspace.as_ref().ok_or("Workspace ausente")?;
    let folder = task_folder(work)?;
    let items = check_worktrees(run, work, candidate)?;
    for item in &items {
        let temporary = snapshot.join(format!(".export-{}", Uuid::new_v4()));
        create_dir(&temporary)?;
        paths::export_commit(&folder.join(&item.alias), &item.head_sha, &temporary)?;
        fs::remove_file(temporary.with_extension("index"))
            .map_err(|_| "Índice temporário indisponível")?;
        fs::rename(temporary, snapshot.join(&item.alias))
            .map_err(|_| "Cópia da entrega indisponível")?;
    }
    let readonly = scope.readonly();
    readonly.export(&readonly.origins(root, config)?, snapshot)
}

pub(super) fn diff(
    work: &Path,
    items: &[Delivery],
    redact_example: bool,
) -> Result<String, String> {
    let folder = task_folder(work)?;
    let mut result = String::new();
    for item in items {
        let mut args = vec![
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            &item.base_sha,
            &item.head_sha,
            "--",
        ];
        if redact_example {
            args.push(":(exclude,glob,icase)**/.env.example");
        }
        let diff = paths::git(&folder.join(&item.alias), &args)?;
        result.push_str(&format!(
            "### {} · {} → {}\n{}\n\n",
            item.alias, item.base_sha, item.head_sha, diff
        ));
    }
    Ok(result)
}

pub(super) fn integrate(
    root: &Path,
    journal: &Path,
    config: &Config,
    run: &Run,
    items: &[Delivery],
) -> Result<Value, String> {
    let scope = run.task_workspace.as_ref().ok_or("Workspace ausente")?;
    let repos = scope.edit_repos(root)?;
    let mut integrated = serde_json::Map::new();
    let mut errors = serde_json::Map::new();
    for (repo, item) in repos.iter().zip(items) {
        if item.head_sha == item.base_sha {
            continue;
        }
        let id = item.resource_id.to_string();
        let name = format!("integration-{id}.json");
        let result = (|| {
            if journal.join(&name).exists() {
                let receipt: Value =
                    serde_json::from_str(&paths::private_file(&journal.join(&name))?)
                        .map_err(|_| "Recibo da integração inválido")?;
                let sha = receipt["merged_sha"]
                    .as_str()
                    .filter(|value| valid_sha(value))
                    .ok_or("SHA da integração inválido")?;
                if receipt["delivery"] != json!(item) {
                    return Err("O recibo pertence a outra entrega".into());
                }
                return Ok(sha.to_owned());
            }
            if repo.name == "neo" && item.target == "local/contabo-sync" {
                return Err("A integração no checkout de produção do Neo é manual".into());
            }
            config.git_base(repo, paths::TreeScope::Review)?;
            let sha = paths::merge(repo, &item.target, &item.base_sha, &item.head_sha)?;
            save_receipt(
                journal,
                &name,
                &json!({"delivery": item, "merged_sha": sha}),
            )?;
            Ok::<_, String>(sha)
        })();
        match result {
            Ok(sha) => {
                integrated.insert(id, json!(sha));
            }
            Err(reason) => {
                errors.insert(id, json!(reason));
                // The configured order is the order shown in the approval. Leave later repos pending.
                break;
            }
        }
    }
    Ok(json!({"integrated": integrated, "errors": errors}))
}
