use super::*;

struct Fixture(PathBuf);

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn close_writer(root: &Path, run: &Run, work: &Path, parent: &str) -> String {
    let journal = root.join("runs").join(run.assignment_id.to_string());
    create_dir(&journal).unwrap();
    write_private(&journal.join("run.json"), &serde_json::to_vec(run).unwrap()).unwrap();
    let mut running = State {
        fingerprint: String::new(),
        status: String::new(),
        events: Vec::new(),
        result: None,
    };
    advance(&journal, &mut running, "running", None).unwrap();
    let branch = run.branch();
    let proof = json!({"worktree": work, "base_sha": run.approval.base_sha, "branch": branch,
        "provider_session_id": "writer", "zion_session_id": null, "checkpoint_at": null,
        "tree_stopped": true, "git_diff_check": true});
    paths::commit_with_receipt(work, &branch, parent, |tree| {
        let prepared = json!({"tree": tree, "parent": parent, "proof": proof});
        write_private(
            &journal.join("commit-prepared.json"),
            &serde_json::to_vec(&prepared).unwrap(),
        )
    })
    .unwrap()
    .unwrap()
}

async fn settled(host: &Host, assignment: Uuid) -> Value {
    settled_within(host, assignment, Duration::from_secs(10)).await
}

async fn settled_within(host: &Host, assignment: Uuid, timeout: Duration) -> Value {
    tokio::time::timeout(timeout, async {
        loop {
            let reply = host
                .handle(
                    "crew.status",
                    json!({
                        "protocol": PROTOCOL, "assignment_id": assignment, "after": 0
                    }),
                )
                .await
                .unwrap();
            if !matches!(reply["status"].as_str(), Some("accepted" | "running")) {
                return reply;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .unwrap()
}

fn next(original: &Run, attempt: u32, step: Step) -> Run {
    let mut run = original.clone();
    run.assignment_id = Uuid::new_v4();
    run.attempt = attempt;
    run.step = Some(step);
    run.planner.as_mut().unwrap().grant = Uuid::new_v4();
    run
}

#[tokio::test]
async fn recovers_the_exact_commit_and_tests_the_isolated_tree() {
    review_delivered_commit(false, false).await;
}

#[tokio::test]
async fn reviews_a_workspace_commit_with_the_pinned_reference() {
    review_delivered_commit(true, false).await;
}

#[tokio::test]
async fn reviews_the_composition_and_resumes_partial_integration() {
    review_delivered_commit(true, true).await;
}

#[tokio::test]
async fn room_correction_writes_with_codex_and_reviews_with_claude() {
    room_correction(None, true).await;
}

#[tokio::test]
#[ignore = "usa as contas locais Claude e Codex em um repositório sintético"]
async fn room_correction_with_live_adapters() {
    let config = std::env::var_os("NEO_OFICINA_TEST_HOST_CONFIG").expect("Informe o host.json local");
    room_correction(Some(Path::new(&config)), true).await;
    room_correction(Some(Path::new(&config)), false).await;
}

async fn room_correction(live: Option<&Path>, review: bool) {
    let fixture = Fixture(std::env::temp_dir().join(Uuid::new_v4().to_string()));
    create_dir(&fixture.0).unwrap();
    let root = fixture.0.canonicalize().unwrap();
    let repo = Repo { path: root.join("repo"), name: "fixture".into(), domain: "etapa".into() };
    create_dir(&repo.path).unwrap();
    paths::git(&repo.path, &["init", "-q"]).unwrap();
    fs::write(repo.path.join("answer.txt"), "base\n").unwrap();
    paths::git(&repo.path, &["add", "answer.txt"]).unwrap();
    paths::git(&repo.path, &["commit", "-qm", "fixture"]).unwrap();
    for dir in ["claude", "codex", "runs"] {
        create_dir(&root.join(dir)).unwrap();
    }
    let adapter = root.join("adapter.py");
    write_private(&adapter, include_bytes!("planner_test_adapter.py")).unwrap();
    write_private(&root.join("codex/auth.json"), b"{}").unwrap();
    let mut config = json!({
        "claude": "/usr/bin/true", "node": "/usr/bin/python3", "adapter": adapter,
        "profile": root.join("claude"), "zion_url": "http://127.0.0.1:1",
        "repos": [&repo], "reviewers": {"codex": {
            "binary": "/usr/bin/true", "adapter": adapter, "profile": root.join("codex")
        }},
        "planner_verifications": [{"domain": "etapa", "repo": "fixture",
            "commands": ["/usr/bin/grep -Fx correto answer.txt"]}],
    });
    if let Some(path) = live {
        let installed: Value = serde_json::from_str(&paths::private_file(path).unwrap()).unwrap();
        for key in ["claude", "node", "adapter", "profile", "reviewers"] {
            config[key] = installed[key].clone();
        }
    }
    write_private(&root.join("host.json"), &serde_json::to_vec(&config).unwrap()).unwrap();
    let cfg = Config::load(&root).unwrap();
    let native = |provider| coordinator::Role { id: Uuid::new_v4(), provider, revision: 1, zion: false };
    let correction = coordinator::Correction {
        ticket: "tsk_20261220_caso".into(), review, tests_optional: false,
        roles: coordinator::Roles {
            writer: native(if review { coordinator::Native::Codex } else { coordinator::Native::Claude }),
            reviewer: review.then(|| native(coordinator::Native::Claude)),
        },
    };
    let approval = coordinator::inspect(&cfg, &repo, correction.profiles(), false).unwrap();
    let run: Run = serde_json::from_value(json!({
        "protocol": PROTOCOL, "assignment_id": Uuid::new_v4(), "task_id": Uuid::new_v4(),
        "revision": 1, "attempt": 1, "repo": repo, "approval": approval,
        "request": "Corrija answer.txt para conter só a palavra correto seguida de quebra de linha. \
            C1: answer.txt deve conter somente essa linha. Referência do ticket: tsk_20261220_caso.",
        "planner": {"root": Uuid::new_v4(), "graph_revision": 1, "plan_hash": "a".repeat(64),
            "grant": Uuid::new_v4(), "agreement_hash": "b".repeat(64), "criteria": ["C1"],
            "expires_at": (chrono::Utc::now() + chrono::TimeDelta::minutes(2)).to_rfc3339(),
            "correction": correction},
    })).unwrap();
    let home = live.and_then(|_| std::env::var_os("HOME")).map_or_else(|| root.clone(), PathBuf::from);
    let timeout = Duration::from_secs(if live.is_some() { 100 } else { 10 });
    let host = Host::new(home, root.clone()).unwrap();
    host.handle("crew.start", json!(run)).await.unwrap();
    let written = settled_within(&host, run.assignment_id, timeout).await;
    assert_eq!(written["status"], "candidate", "{written}");
    assert_eq!(written["result"]["zion_session_id"], Value::Null);
    assert_eq!(fs::read_to_string(run.repo.path.join("answer.txt")).unwrap(), "base\n");

    let test = next(&run, 2, Step::Verify { candidate: written["result"].clone(), source: run.assignment_id });
    host.handle("crew.start", json!(test)).await.unwrap();
    let verified = settled_within(&host, test.assignment_id, timeout).await;
    assert_eq!(verified["result"]["passed"], 1, "{verified}");
    if !review {
        return;
    }

    let mut review = next(&run, 3, Step::Review { candidate: written["result"].clone(), source: run.assignment_id });
    review.planner.as_mut().unwrap().test_source = Some(test.assignment_id);
    host.handle("crew.start", json!(review)).await.unwrap();
    let result = settled_within(&host, review.assignment_id, timeout).await;
    assert_eq!(result["status"], "reviewed", "{result}");
    let verdict: Value = serde_json::from_str(result["result"]["verdict_json"].as_str().unwrap()).unwrap();
    assert_eq!(verdict["head_sha"], written["result"]["head_sha"]);
    assert_eq!(verdict["verdict"], "approve");
}

async fn review_delivered_commit(scoped: bool, coordinated: bool) {
    let fixture = Fixture(std::env::temp_dir().join(Uuid::new_v4().to_string()));
    create_dir(&fixture.0).unwrap();
    let root = fixture.0.canonicalize().unwrap();
    let repo = Repo {
        path: root.join("repo"),
        name: "fixture".into(),
        domain: "etapa".into(),
    };
    create_dir(&repo.path).unwrap();
    paths::git(&repo.path, &["init", "-q"]).unwrap();
    fs::write(repo.path.join("answer.txt"), "base\n").unwrap();
    paths::git(&repo.path, &["add", "answer.txt"]).unwrap();
    paths::git(&repo.path, &["commit", "-qm", "fixture"]).unwrap();
    let reference = Repo {
        path: root.join("reference"),
        name: "reference".into(),
        domain: repo.domain.clone(),
    };
    create_dir(&reference.path).unwrap();
    paths::git(&reference.path, &["init", "-q"]).unwrap();
    fs::write(reference.path.join("reference.txt"), "referência fixada\n").unwrap();
    paths::git(&reference.path, &["add", "reference.txt"]).unwrap();
    paths::git(&reference.path, &["commit", "-qm", "fixture de referência"]).unwrap();
    for dir in ["claude", "codex", "runs"] {
        create_dir(&root.join(dir)).unwrap();
    }
    let adapter = root.join("adapter.py");
    write_private(&adapter, include_bytes!("planner_test_adapter.py")).unwrap();
    write_private(&root.join("codex/auth.json"), b"{}").unwrap();
    let config = json!({
        "claude": "/usr/bin/true", "node": "/usr/bin/python3", "adapter": adapter,
        "profile": root.join("claude"), "zion_url": "http://127.0.0.1:1",
        "repos": [&repo, &reference],
        "reviewers": {"codex": {"binary": "/usr/bin/true", "adapter": adapter,
            "profile": root.join("codex")}},
        "planner_verifications": [{"domain": "etapa", "repo": "fixture",
            "commands": ["/usr/bin/grep -Fx correto answer.txt"]}],
        "workspace_verifications": [{"repos": ["fixture", "reference"],
            "commands": ["/usr/bin/cmp edit/answer.txt reference/reference.txt"]}]
    });
    write_private(
        &root.join("host.json"),
        &serde_json::to_vec(&config).unwrap(),
    )
    .unwrap();
    let cfg = Config::load(&root).unwrap();
    let mut approval = cfg.inspect_planner(&repo).unwrap();
    let base = approval.base_sha.clone();
    let host = Host::new(root.clone(), root.clone()).unwrap();
    let scope = if scoped {
        let edit = Uuid::new_v4();
        let read = Uuid::new_v4();
        for (id, source) in [(edit, &repo), (read, &reference)] {
            host.handle(
                "crew.workspace.register_repo",
                json!({"device_id": "bancada", "resource_id": id, "repo": source}),
            ).await.unwrap();
        }
        let inspection = host.handle("crew.workspace.inspect_task", json!({
            "selection": {
                "device_id": "bancada", "edit": {"resource_id": edit, "alias": "edit"},
                "read": if coordinated { json!([]) } else { json!([{"resource_id": read, "alias": "reference"}]) },
                "edit_more": if coordinated { json!([{"resource_id": read, "alias": "reference"}]) } else { json!([]) },
            },
            "planner": true, "review": true,
        })).await.unwrap();
        approval = serde_json::from_value(inspection["approval"].clone()).unwrap();
        Some(serde_json::from_value::<workspace::TaskComposition>(
            inspection["task_workspace"].clone()
        ).unwrap())
    } else {
        None
    };
    let original = Run {
        protocol: PROTOCOL,
        assignment_id: Uuid::new_v4(),
        task_id: Uuid::new_v4(),
        revision: 1,
        attempt: 1,
        repo: repo.clone(),
        approval,
        task_workspace: scope.clone(),
        room_domain: scope.as_ref().map(|_| repo.domain.clone()),
        workspace_grant: None,
        request: "Implementação isolada".into(),
        zion_refs: Vec::new(),
        crew_token: None,
        delegation: false,
        step: None,
        request_timeout_s: None,
        phase_target: None,
        resume: None,
        planner: Some(PlannerGrant {
            root: Uuid::new_v4(),
            graph_revision: 1,
            plan_hash: "a".repeat(64),
            grant: Uuid::new_v4(),
            agreement_hash: "b".repeat(64),
            test_source: None,
            task_workspace: scope.clone(),
            correction: None,
            criteria: vec!["C1".into()],
            expires_at: (chrono::Utc::now() + chrono::TimeDelta::minutes(2)).to_rfc3339(),
        }),
    };
    let work = if let Some(scope) = &scope {
        let work = original.work_path(&root);
        let folder = work.parent().unwrap();
        fs::create_dir_all(folder.parent().unwrap()).unwrap();
        if coordinated {
            paths::git(&reference.path, &["branch", &original.branch()]).unwrap();
            assert!(coordinated::prepare(&root, &cfg, scope, folder, &original.branch()).is_err());
            assert!(!folder.exists());
            assert!(paths::git(&repo.path, &["rev-parse", "--verify", &original.branch()]).is_err());
            paths::git(&reference.path, &["branch", "-d", &original.branch()]).unwrap();
            coordinated::prepare(&root, &cfg, scope, folder, &original.branch()).unwrap();
        } else {
            create_dir(folder).unwrap();
            let copy = scope.readonly();
            copy.export(&copy.origins(&root, &cfg).unwrap(), folder).unwrap();
            paths::create_worktree(&repo, &work, &original.branch(), &base).unwrap();
        }
        work
    } else {
        paths::workspace(&root, &repo, original.task_id, &base).unwrap().0
    };
    let path = work.join("answer.txt");
    let first_head = if coordinated {
        fs::write(&path, "correto\n").unwrap();
        fs::write(work.parent().unwrap().join("reference/reference.txt"), "errado\n").unwrap();
        let journal = root.join("runs").join(original.assignment_id.to_string());
        create_dir(&journal).unwrap();
        write_private(&journal.join("run.json"), &serde_json::to_vec(&original).unwrap()).unwrap();
        let mut state = State { fingerprint: String::new(), status: String::new(), events: vec![], result: None };
        advance(&journal, &mut state, "running", None).unwrap();
        let mut proof = json!({"worktree": work, "base_sha": base, "branch": original.branch(),
            "provider_session_id": "writer", "zion_session_id": null, "checkpoint_at": null,
            "tree_stopped": true, "git_diff_check": true});
        coordinated::commit(&journal, &original, &work, &mut proof, &AtomicBool::new(false)).unwrap();
        let additional = &scope.as_ref().unwrap().edit_more[0];
        fs::remove_file(journal.join(format!("composition-{}.json", additional.resource_id))).unwrap();
        proof["head_sha"].as_str().unwrap().to_owned()
    } else {
        fs::write(&path, "errado\n").unwrap();
        close_writer(&root, &original, &work, &base)
    };
    let first = settled(&host, original.assignment_id).await;
    assert_eq!(first["status"], "candidate");
    assert_eq!(first["result"]["head_sha"], first_head);
    assert_eq!(settled(&host, original.assignment_id).await, first);

    if scoped && !coordinated {
        paths::git(&repo.path, &["commit", "--allow-empty", "-qm", "checkout avançou"]).unwrap();
    }
    let checkout_head = paths::git(&repo.path, &["rev-parse", "HEAD"]).unwrap();
    let file = first["result"].clone();
    let denied = next(
        &original,
        2,
        Step::Verify {
            candidate: file.clone(),
            source: original.assignment_id,
        },
    );
    host.handle(
        "crew.stop",
        json!({"protocol": PROTOCOL, "assignment_id": denied.assignment_id, "after": 0}),
    )
    .await
    .unwrap();
    assert!(host
        .handle("crew.start", serde_json::to_value(&denied).unwrap())
        .await
        .is_err());

    let test = next(
        &original,
        2,
        Step::Verify {
            candidate: file.clone(),
            source: original.assignment_id,
        },
    );
    host.handle("crew.start", serde_json::to_value(&test).unwrap())
        .await
        .unwrap();
    let failed = settled(&host, test.assignment_id).await;
    assert_eq!(failed["status"], "tested");
    assert_eq!(failed["result"]["failed_command"], 1);
    assert_eq!(failed["result"]["head_sha"], first_head);

    let correction = next(
        &original,
        3,
        Step::Correct {
            candidate: file,
            source: original.assignment_id,
            changes: vec!["Corrija answer.txt".into()],
        },
    );
    host.handle("crew.start", serde_json::to_value(&correction).unwrap())
        .await
        .unwrap();
    let repaired = settled(&host, correction.assignment_id).await;
    assert_eq!(repaired["status"], "candidate", "{repaired}");
    let head = repaired["result"]["head_sha"].as_str().unwrap();
    if coordinated {
        assert_eq!(head, first_head);
        assert_ne!(first["result"]["deliveries"][1]["head_sha"], repaired["result"]["deliveries"][1]["head_sha"]);
    } else {
        assert_ne!(head, first_head);
    }
    let test = next(
        &original,
        4,
        Step::Verify {
            candidate: repaired["result"].clone(),
            source: correction.assignment_id,
        },
    );
    host.handle("crew.start", serde_json::to_value(&test).unwrap())
        .await
        .unwrap();
    let passed = settled(&host, test.assignment_id).await;
    assert_eq!(passed["result"]["passed"], 1);
    assert_eq!(passed["result"]["head_sha"], head);
    let mut review = next(
        &original,
        5,
        Step::Review {
            candidate: repaired["result"].clone(),
            source: correction.assignment_id,
        },
    );
    review.planner.as_mut().unwrap().test_source = Some(test.assignment_id);
    assert!(check_planner_tests(&root, &review, correction.assignment_id, &head).is_ok());
    assert!(check_planner_tests(&root, &review, original.assignment_id, &first_head).is_err());
    host.handle("crew.start", serde_json::to_value(&review).unwrap())
        .await
        .unwrap();
    let reviewed = settled(&host, review.assignment_id).await;
    assert_eq!(reviewed["status"], "reviewed", "{reviewed}");
    let verdict: Value =
        serde_json::from_str(reviewed["result"]["verdict_json"].as_str().unwrap()).unwrap();
    assert_eq!(verdict["head_sha"], head);
    assert_eq!(verdict["verdict"], "approve");
    if coordinated {
        let items = coordinated::deliveries(&review, &repaired["result"]).unwrap();
        assert_eq!(passed["result"]["deliveries"], json!(items));
        let heads: HashMap<_, _> = items.iter().map(|item| (item.resource_id, item.head_sha.clone())).collect();
        let request = json!({"assignment_id": review.assignment_id, "head_sha": head, "heads": heads});
        let primary = items[0].resource_id.to_string();
        let second = items[1].resource_id.to_string();
        fs::write(reference.path.join("local.txt"), "alteração local").unwrap();
        let partial = host.handle("crew.merge", request.clone()).await.unwrap();
        assert!(partial["integrated"][&primary].is_string());
        assert!(partial["errors"][&second].is_string());
        assert_eq!(paths::git(&reference.path, &["rev-parse", "HEAD"]).unwrap(), items[1].base_sha);
        fs::remove_file(reference.path.join("local.txt")).unwrap();
        let completed = host.handle("crew.merge", request.clone()).await.unwrap();
        assert_eq!(completed["integrated"][&primary], partial["integrated"][&primary]);
        assert!(completed["integrated"][&second].is_string());
        assert_eq!(host.handle("crew.merge", request).await.unwrap(), completed);
        assert_eq!(fs::read_to_string(repo.path.join("answer.txt")).unwrap(), "correto\n");
        assert_eq!(fs::read_to_string(reference.path.join("reference.txt")).unwrap(), "correto\n");
        return;
    }
    assert!(host
        .handle(
            "crew.merge",
            json!({"assignment_id": review.assignment_id, "head_sha": head})
        )
        .await
        .is_err());
    assert_eq!(
        paths::git(&repo.path, &["rev-parse", "HEAD"]).unwrap(),
        checkout_head
    );
    assert_eq!(
        fs::read_to_string(repo.path.join("answer.txt")).unwrap(),
        "base\n"
    );
}
