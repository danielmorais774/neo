use super::*;
use std::os::unix::fs::{symlink, PermissionsExt};

fn fixture() -> (tempfile::TempDir, Root) {
    let temp = tempfile::tempdir().unwrap();
    let path = fs::canonicalize(temp.path()).unwrap().join("docs");
    fs::create_dir(&path).unwrap();
    (
        temp,
        Root {
            id: "docs".into(),
            path,
            deny: vec!["private".into()],
        },
    )
}

#[test]
fn argv_and_exact_scope_are_local() {
    let (_temp, root) = fixture();
    let child = root.path.join("child");
    fs::create_dir(&child).unwrap();
    let pedido = Busca::new(Pedido {
        nome: Some("--body revisão concluída".into()),
        pasta: Some(root.path.to_str().unwrap().into()),
        tipo: Some(Tipo::Pdf),
        modificado_desde: Some("2026-12-11T00:00:00-03:00".into()),
        ..Default::default()
    })
    .unwrap();
    let roots = select_roots(vec![root.clone()], &pedido.escopo).unwrap();
    let query = query_for(&pedido).unwrap();
    let args = argv_for_query(
        Path::new("/temp/config com espaços.toml"),
        &roots,
        &pedido,
        &query,
        None,
    );
    assert_eq!(
        args,
        [
            "--config",
            "/temp/config com espaços.toml",
            "search",
            "--source",
            "docs",
            "--match",
            "name",
            "--limit",
            "20",
            "--format",
            "json",
            "--ext",
            "pdf",
            "--modified-since",
            "2026-12-11T03:00:00+00:00",
            "--",
            "--body revisão concluída"
        ]
    );
    let child_scope = Escopo::new(child.to_str()).unwrap();
    assert_eq!(
        select_roots(roots, &child_scope).err().unwrap(),
        SCOPE_ERROR
    );
}

#[test]
fn raizes_padrao_podam_projects_so_na_varredura_ampla() {
    let busca = Busca::new(Pedido {
        nome: Some("notas".into()),
        ..Default::default()
    })
    .unwrap();
    let documents = file_ops::real_path(&dirs::document_dir().unwrap());
    let projeto = documents.join("projects/repositorio");
    let roots = default_roots(&busca.escopo);
    for roots in [&roots, &basic_roots(&busca, roots.clone())] {
        let docs = roots.iter().find(|root| root.path == documents).unwrap();
        assert!(docs.denies(&projeto));
        assert!(!docs.denies(&documents.join("projects-archive/notas.md")));
        assert!(roots
            .iter()
            .filter(|root| root.path != documents)
            .all(|root| root.deny.is_empty()));
    }

    let scope = Escopo {
        pasta: Some(projeto.clone()),
        ..busca.escopo
    };
    let roots = default_roots(&scope);
    assert_eq!(roots.len(), 1);
    assert_eq!(roots[0].path, projeto);
    assert!(!roots[0].denies(&projeto.join("notas.md")));
}

#[test]
fn sandbox_carrega_runtime_dentro_de_checkout_excluido() {
    let (_temp, root) = fixture();
    let runtime = root.path.join("private/argus-runtime");
    fs::create_dir_all(&runtime).unwrap();
    let scratch = root.path.with_file_name("scratch");
    fs::create_dir(&scratch).unwrap();
    let profile = sandbox_profile(&runtime, &scratch, std::slice::from_ref(&root));
    for (path, allowed) in [
        (runtime.join("argus.py"), true),
        (runtime.join("controle.PEM"), false),
        (root.path.join("private/notas.md"), false),
    ] {
        fs::write(&path, "fixture").unwrap();
        let result = std::process::Command::new("/usr/bin/sandbox-exec")
            .args(["-p", &profile, "/bin/cat"])
            .arg(&path)
            .output()
            .unwrap();
        assert_eq!(result.status.success(), allowed, "{path:?}");
    }
}

#[test]
fn projection_keeps_coverage_and_verified_evidence() {
    let (_temp, root) = fixture();
    let file = root.path.join("notas da versão.md");
    fs::write(&file, "Notas da versão\nRevisão concluída\n").unwrap();
    let scope = Escopo::new(root.path.to_str()).unwrap();
    let revision = revision_of(&fs::metadata(&file).unwrap());
    let hit = json!({"result_id": "result_1", "title": "notas da versão.md", "verification_status": "verified",
        "reference": {"provider_id": "local", "connection_id": "docs", "locator": "notas da versão.md",
            "source_native_id": "opaque", "revision": revision},
        "evidence": [{"origin": "local", "verified": true, "revision": revision, "kind": "original_text",
            "excerpt": "Revisão concluída", "locator": {"coordinate": "line_one_based", "line": 2}}]});
    for (code, status, outcome, n) in [
        (0, "completed", "completed", 1),
        (3, "partial", "truncated", 1),
        (130, "cancelled", "cancelled", 1),
        (4, "failed", "failed", 0),
    ] {
        let wire = json!({"schema_version": "v1alpha1", "status": status,
            "results": vec![hit.clone(); n], "trace_id": "trace_1", "stop_reason": "test",
            "coverage": [{"connection_id": "docs", "outcome": outcome,
                "error": {"code": "budget_exhausted"}, "work_units": [{"id": "work"}]}]});
        let projected = project(
            code,
            &serde_json::to_vec(&wire).unwrap(),
            std::slice::from_ref(&root),
            &scope,
            None,
        )
        .unwrap();
        assert_eq!(projected["parcial"], code != 0);
        assert_eq!(projected["argus_status"], status);
        assert_eq!(
            projected["cobertura"][0]["error"]["code"],
            "budget_exhausted"
        );
        assert_eq!(projected["trace_id"], "trace_1");
        assert_eq!(projected["total"], n);
        if n > 0 {
            assert_eq!(projected["resultados"][0]["caminho"], json!(file));
            assert_eq!(projected["resultados"][0]["trecho"], "Revisão concluída");
            assert_eq!(projected["resultados"][0]["trecho_locator"]["line"], 2);
        }
    }
    let mut opaque = hit.clone();
    opaque["reference"]["locator"] = json!("opaque");
    let projected = serde_json::from_value::<Hit>(opaque)
        .unwrap()
        .project(std::slice::from_ref(&root), &scope)
        .unwrap();
    assert!(projected.get("caminho").is_none());
    fs::write(&file, "Versão alterada\n").unwrap();
    let stale = serde_json::from_value::<Hit>(hit)
        .unwrap()
        .project(std::slice::from_ref(&root), &scope)
        .unwrap();
    assert!(stale.get("caminho").is_none());
    assert!(stale.get("trecho").is_none());
}

fn runtime() -> PathBuf {
    fs::canonicalize(Path::new(env!("CARGO_MANIFEST_DIR")).join(RUNTIME_DIR)).unwrap()
}

#[tokio::test]
async fn fallback_tem_so_nome_e_metadados_e_poda_exclusoes() {
    let (_temp, root) = fixture();
    fs::create_dir(root.path.join("private")).unwrap();
    fs::write(root.path.join("private/notas.md"), "fixture").unwrap();
    let visible = root.path.join("notas.md");
    fs::write(&visible, "fixture").unwrap();
    let pedido = Busca::new(Pedido {
        nome: Some("notas".into()),
        ..Default::default()
    })
    .unwrap();
    let (_stop, cancel) = watch::channel(false);
    let result = fallback(
        &pedido,
        vec![root],
        UNAVAILABLE,
        Instant::now() + PRAZO_BUSCA,
        cancel,
    )
    .await
    .unwrap();
    assert_eq!(result["motor"], "varredura_local");
    assert_eq!(result["fallback"], UNAVAILABLE);
    assert_eq!(result["total"], 1);
    assert_eq!(result["resultados"][0]["caminho"], json!(visible));
}

async fn execute_query(
    runtime: &Path,
    rg: &Path,
    roots: &[Root],
    busca: &Busca,
    query: &Query<'_>,
) -> (i32, Vec<u8>) {
    let (mut command, _config_file, config) = command_for(runtime, rg, roots).unwrap();
    command.args(argv_for_query(&config, roots, busca, query, None));
    let (_stop, cancel) = watch::channel(false);
    match processo::execute(command, Instant::now() + PRAZO_BUSCA, cancel, || {}).await {
        processo::Output::Json(code, stdout) => (code, stdout),
        _ => panic!("a CLI empacotada não produziu JSON"),
    }
}

async fn cli(runtime: &Path, rg: &Path, roots: &[Root], query: &str, mode: &str) -> (i32, Vec<u8>) {
    let busca = Busca::new(Pedido {
        nome: Some(query.into()),
        ..Default::default()
    })
    .unwrap();
    let query = Query {
        mode: if mode == "name" {
            "name"
        } else {
            "text-tolerant"
        },
        literal: Some(query),
        extensions: &[],
        extract: false,
        filter_name: false,
        filter_type: None,
        limited_formats: false,
        verify_value: false,
    };
    execute_query(runtime, rg, roots, &busca, &query).await
}

#[tokio::test]
#[ignore = "Requer npm run argus:bundle na máquina macOS"]
async fn wheel_bundle_busca_preserva_escopo_e_retorna_parcial() {
    let (temp, root) = fixture();
    let scope = Escopo::new(root.path.to_str()).unwrap();
    let outside = fs::canonicalize(temp.path()).unwrap().join("outside.md");
    fs::write(&outside, "Revisão concluída\n").unwrap();
    symlink(&outside, root.path.join("linked.md")).unwrap();
    fs::create_dir(root.path.join("private")).unwrap();
    fs::write(root.path.join("private/controle.md"), "Revisão concluída\n").unwrap();
    let file = root.path.join("notas da versão.md");
    fs::write(&file, "Notas da versão\nRevisão concluída\n").unwrap();
    fs::write(root.path.join("--body.md"), "argumento\n").unwrap();
    let runtime = runtime();
    let rg = runtime.join("rg");
    let roots = std::slice::from_ref(&root);
    for (query, mode, count) in [
        ("notas da versão", "name", 1),
        ("revisao concluida", "text-tolerant", 1),
        ("--body", "name", 1),
        ("unmatched-fixture-token", "name", 0),
    ] {
        let (code, wire) = cli(&runtime, &rg, roots, query, mode).await;
        let output = project(code, &wire, roots, &scope, None).unwrap();
        assert_eq!(code, 0, "{output}");
        assert_eq!(output["total"], count, "{output}");
        if mode == "text-tolerant" {
            assert_eq!(output["resultados"][0]["caminho"], json!(file));
            assert_eq!(output["resultados"][0]["trecho"], "Revisão concluída");
        }
    }

    // The extra guard must refuse content introduced after the TOML was created.
    let dynamic_secret = root.path.join("controle.PEM");
    fs::write(&dynamic_secret, "Sonda privada sintética\n").unwrap();
    let profile = sandbox_profile(&runtime, &root.path, roots);
    for blocked in [
        &dynamic_secret,
        &outside,
        &root.path.join("linked.md"),
        &root.path.join("private/controle.md"),
    ] {
        let probe = std::process::Command::new("/usr/bin/sandbox-exec")
            .args(["-p", &profile, "/bin/cat"])
            .arg(blocked)
            .output()
            .unwrap();
        assert_eq!(probe.status.code(), Some(1), "{blocked:?}");
        assert!(probe.stdout.is_empty());
    }
    let archive = Root {
        id: "archive".into(),
        path: root.path.with_file_name("missing"),
        deny: vec![],
    };
    let roots = [root, archive];
    let (code, wire) = cli(&runtime, &rg, &roots, "revisao concluida", "text-tolerant").await;
    let output = project(code, &wire, &roots, &scope, None).unwrap();
    assert_eq!(code, 3, "{output}");
    assert_eq!(output["parcial"], true);
    assert_eq!(output["resultados"][0]["caminho"], json!(file));
    assert_eq!(
        output["cobertura"][1]["error"]["code"],
        "source_unavailable"
    );
}

#[tokio::test]
#[ignore = "Requer npm run argus:bundle na máquina macOS"]
async fn wheel_bundle_cancela_o_worker_e_permite_a_proxima_busca() {
    let (_temp, root) = fixture();
    let runtime = runtime();
    let worker = root.path.join(".slow-rg");
    let pid_path = root.path.join(".worker-pid");
    fs::write(&worker, "#!/bin/sh\nif [ \"$1\" = --version ]; then echo 'ripgrep 15.2.0'; exit 0; fi\necho $$ > .worker-pid\nexec /bin/sleep 60\n").unwrap();
    fs::set_permissions(&worker, fs::Permissions::from_mode(0o700)).unwrap();
    fs::write(root.path.join("notas.md"), "Revisão concluída\n").unwrap();
    let roots = std::slice::from_ref(&root);
    let busca = Busca::new(Pedido {
        nome: Some("notas".into()),
        ..Default::default()
    })
    .unwrap();
    let scope = Escopo::new(root.path.to_str()).unwrap();
    let (mut command, _config_file, config) = command_for(&runtime, &worker, roots).unwrap();
    command.args(argv_for_query(
        &config,
        roots,
        &busca,
        &query_for(&busca).unwrap(),
        None,
    ));
    let (stop, cancel) = watch::channel(false);
    let search = tokio::spawn(processo::execute(
        command,
        Instant::now() + PRAZO_BUSCA,
        cancel,
        || {},
    ));
    let pid = tokio::time::timeout(Duration::from_secs(3), async {
        loop {
            if let Some(pid) = fs::read_to_string(&pid_path)
                .ok()
                .and_then(|value| value.trim().parse::<libc::pid_t>().ok())
            {
                break pid;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .expect("o worker chegou a iniciar");
    stop.send(true).unwrap();
    let processo::Output::Json(130, wire) = search.await.unwrap() else {
        panic!("o Argus precisa finalizar o cancelamento")
    };
    let output = project(130, &wire, roots, &scope, None).unwrap();
    assert_eq!(output["argus_status"], "cancelled");
    assert_eq!(unsafe { libc::kill(pid, 0) }, -1);
    let (code, _) = cli(&runtime, &runtime.join("rg"), roots, "notas", "name").await;
    assert_eq!(code, 0);
}

#[tokio::test]
#[ignore = "Requer npm run argus:bundle na máquina macOS"]
async fn wheel_bundle_extrai_pdf_docx_e_combina_nome_com_conteudo() {
    let (_temp, root) = fixture();
    let runtime = runtime();
    let rg = runtime.join("rg");
    let roots = std::slice::from_ref(&root);
    let scope = Escopo::new(root.path.to_str()).unwrap();
    let pdf = root.path.join("Certidão fiscal.pdf");
    fs::write(&pdf, pdf_em_duas_paginas()).unwrap();
    let docx = root.path.join("Certidão fiscal.docx");
    let generated = std::process::Command::new(runtime.join("python/bin/python3.13"))
        .args(["-IBS", "-c", r#"
import sys
from zipfile import ZipFile
with ZipFile(sys.argv[1], 'w') as archive:
    archive.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p/><w:p><w:r><w:t>Revisão concluída</w:t></w:r></w:p></w:body></w:document>')
"#])
        .arg(&docx).status().unwrap();
    assert!(generated.success());

    let busca = Busca::new(Pedido {
        conteudo: Some("Revisão concluída".into()),
        conteudo_exato: true,
        tipo: Some(Tipo::Documento),
        ..Default::default()
    })
    .unwrap();
    let query = query_for(&busca).unwrap();
    let (code, wire) = execute_query(&runtime, &rg, roots, &busca, &query).await;
    let output = project(code, &wire, roots, &scope, Some((&busca, &query))).unwrap();
    assert_eq!(code, 0, "{output}");
    assert_eq!(output["total"], 2, "{output}");
    assert_eq!(output["comparacao"], "literal_exata");
    assert_eq!(
        output["parcial"], true,
        "documento inclui outros formatos no Neo"
    );
    for (path, coordinate, field) in [
        (pdf, "page_one_based", "page"),
        (docx, "paragraph_one_based", "paragraph"),
    ] {
        let items = output["resultados"].as_array().unwrap();
        let item = items
            .iter()
            .find(|item| item["caminho"] == json!(path))
            .unwrap();
        assert_eq!(item["trecho"], "Revisão concluída");
        assert_eq!(item["trecho_locator"]["coordinate"], coordinate);
        assert_eq!(item["trecho_locator"][field], 2);
    }

    let (_text_temp, text_root) = fixture();
    let scope = Escopo::new(text_root.path.to_str()).unwrap();
    let correct = text_root.path.join("Certidão_fiscal.md");
    fs::write(&correct, "Revisão concluída\n").unwrap();
    fs::write(text_root.path.join("Outro.md"), "Revisão concluída\n").unwrap();
    fs::write(
        text_root.path.join("Certidão fiscal de ontem.md"),
        "sem correspondência\n",
    )
    .unwrap();
    let roots = std::slice::from_ref(&text_root);
    let busca = Busca::new(Pedido {
        nome: Some("certidao fiscal".into()),
        conteudo: Some("revisao concluida".into()),
        limite: Some(1),
        ..Default::default()
    })
    .unwrap();
    let query = query_for(&busca).unwrap();
    let (code, wire) = execute_query(&runtime, &rg, roots, &busca, &query).await;
    let output = project(code, &wire, roots, &scope, Some((&busca, &query))).unwrap();
    assert_eq!(code, 0, "{output}");
    assert_eq!(output["total"], 1, "{output}");
    assert_eq!(output["resultados"][0]["caminho"], json!(correct));
    assert_eq!(output["resultados"][0]["trecho"], "Revisão concluída");

    let code_file = text_root.path.join("Certidão_fiscal.lua");
    fs::write(&code_file, "-- Revisão concluída\n").unwrap();
    let busca = Busca::new(Pedido {
        nome: Some("certidao fiscal".into()),
        conteudo: Some("revisao concluida".into()),
        tipo: Some(Tipo::Codigo),
        limite: Some(1),
        ..Default::default()
    })
    .unwrap();
    let query = query_for(&busca).unwrap();
    let (code, wire) = execute_query(&runtime, &rg, roots, &busca, &query).await;
    let output = project(code, &wire, roots, &scope, Some((&busca, &query))).unwrap();
    assert_eq!(code, 0, "{output}");
    assert_eq!(output["total"], 1, "{output}");
    assert_eq!(output["resultados"][0]["caminho"], json!(code_file));
}

#[tokio::test]
#[ignore = "Requer npm run argus:bundle na máquina macOS"]
async fn argus_confere_valor_e_pistas_no_mesmo_pdf() {
    let (_temp, root) = fixture();
    let correct = root.path.join("A.pdf");
    fs::write(
        &correct,
        pdf_com_texto("Prestador Nome Teste", "Tomadora Exemplo - R$ 2.537,42"),
    )
    .unwrap();
    fs::write(
        root.path.join("B.pdf"),
        pdf_com_texto("Prestador Nome Teste", "Tomadora Exemplo - R$ 12.537,42"),
    )
    .unwrap();
    let mut pedido = Pedido {
        tipo: Some(Tipo::Pdf),
        valor: Some("2537".into()),
        significado: Some("prestador nome teste tomadora pontual".into()),
        pasta: root.path.to_str().map(str::to_owned),
        ..Default::default()
    };
    let consultas = significado::consultas(&mut pedido).unwrap();
    let busca = Busca::new(pedido).unwrap();
    let seed = busca
        .pistas
        .as_ref()
        .unwrap()
        .valor
        .as_ref()
        .unwrap()
        .semente_argus();
    let query = query_for_value(&busca, &seed).unwrap();
    let runtime = runtime();
    let roots = std::slice::from_ref(&root);
    let (code, wire) = execute_query(&runtime, &runtime.join("rg"), roots, &busca, &query).await;
    let planned = Some((&busca, &query));
    let mut projection = project_candidates(code, &wire, roots, &busca.escopo, planned).unwrap();
    assert_eq!(projection.hits.len(), 2);
    let (_stop, cancel) = watch::channel(false);
    projection
        .verify_values(&busca, &consultas, Instant::now() + PRAZO_BUSCA, cancel)
        .await;
    let output = projection.finish(planned);
    assert_eq!(output["total"], 1, "{output}");
    let item = &output["resultados"][0];
    assert_eq!(item["caminho"], json!(correct));
    assert_eq!(
        item["cabecalho"],
        "Prestador Nome Teste\nTomadora Exemplo - R$ 2.537,42"
    );
    assert!(item["conferencia"]
        .to_string()
        .contains("Prestador Nome Teste"));
    assert!(item["conferencia"].to_string().contains("Tomadora Exemplo"));
}

fn pdf_em_duas_paginas() -> Vec<u8> {
    pdf_com_texto("Abertura", r"Revis\343o conclu\355da")
}

fn pdf_com_texto(primeira: &str, segunda: &str) -> Vec<u8> {
    let mut pdf = String::from("%PDF-1.4\n");
    let pagina = |objeto| {
        format!("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {objeto} 0 R >>")
    };
    let texto = |frase: &str| {
        let conteudo = format!("BT /F1 12 Tf 72 720 Td ({frase}) Tj ET\n");
        format!(
            "<< /Length {} >>\nstream\n{conteudo}endstream",
            conteudo.len()
        )
    };
    let objetos = [
        "<< /Type /Catalog /Pages 2 0 R >>".into(),
        "<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>".into(),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>".into(),
        pagina(5),
        texto(primeira),
        pagina(7),
        texto(segunda),
    ];
    let mut offsets = String::new();
    for (index, objeto) in objetos.iter().enumerate() {
        offsets.push_str(&format!("{:010} 00000 n \n", pdf.len()));
        pdf.push_str(&format!("{} 0 obj\n{objeto}\nendobj\n", index + 1));
    }
    let xref = pdf.len();
    let total = objetos.len() + 1;
    pdf.push_str(&format!("xref\n0 {total}\n0000000000 65535 f \n{offsets}trailer\n<< /Size {total} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"));
    pdf.into_bytes()
}
#[tokio::test]
async fn compatibilidade_usa_varias_raizes_com_as_exclusoes_de_cada_uma() {
    let (_temp_a, a) = fixture();
    let (_temp_b, mut b) = fixture();
    b.id = "outros".into();
    let primeiro = a.path.join("parecer.txt");
    let segundo = b.path.join("anexo.txt");
    let texto = "O parecer confirma a recuperação estrutural da ponte Juriti.";
    fs::write(&primeiro, texto).unwrap();
    fs::write(&segundo, texto).unwrap();
    fs::create_dir(b.path.join("private")).unwrap();
    fs::write(b.path.join("private/fora.txt"), texto).unwrap();

    let mut pedido = Pedido {
        significado: Some("recuperação estrutural da ponte Juriti".into()),
        sem_indice: Some(true),
        ..Default::default()
    };
    let consultas = significado::consultas(&mut pedido).unwrap();
    let busca = Busca::new(pedido).unwrap();
    let roots = select_roots(vec![a, b], &busca.escopo).unwrap();
    let (_stop, cancel) = watch::channel(false);
    let output = compatibility(
        &busca,
        &consultas,
        &roots,
        None,
        Instant::now() + PRAZO_BUSCA,
        cancel,
        &|_| {},
    )
    .await
    .unwrap();
    let caminhos: HashSet<_> = output["resultados"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|item| item["caminho"].as_str())
        .map(Path::new)
        .collect();
    assert_eq!(
        caminhos,
        HashSet::from([primeiro.as_path(), segundo.as_path()])
    );
    assert_eq!(output["cobertura"][0]["outcome"], "completed");
    assert_eq!(output["cobertura"][1]["outcome"], "completed");
}

#[tokio::test]
#[ignore = "Requer npm run argus:bundle na máquina macOS"]
async fn sondagens_de_imagem_descartam_iscas_e_preservam_t09() {
    let (_temp, root) = fixture();
    let foto = root.path.join("foto-viagem-gramado-canela.jpg");
    for arquivo in ["image-capa.png", "download.png", "pato.jpg", "IMG_0001.jpg"] {
        fs::write(root.path.join(arquivo), b"fixture de nome").unwrap();
    }
    fs::write(&foto, b"fixture de nome").unwrap();

    for (assunto, tem_acerto) in [("gato", false), ("viagem Gramado Canela", true)] {
        let mut pedido = Pedido {
            significado: Some(assunto.into()),
            tipo: Some(Tipo::Imagem),
            pasta: Some(root.path.to_str().unwrap().into()),
            sem_indice: Some(true),
            ..Default::default()
        };
        let consultas = significado::consultas(&mut pedido).unwrap();
        let busca = Busca::new(pedido).unwrap();
        let (_stop, cancel) = watch::channel(false);
        let output = compatibility(
            &busca,
            &consultas,
            std::slice::from_ref(&root),
            Some(&runtime()),
            Instant::now() + PRAZO_BUSCA,
            cancel,
            &|_| {},
        )
        .await
        .unwrap();
        let resultados = output["resultados"].as_array().unwrap();
        assert_eq!(resultados.len(), usize::from(tem_acerto), "{output}");
        if tem_acerto {
            assert_eq!(resultados[0]["caminho"], json!(foto));
            assert_eq!(resultados[0]["evidencia"], "nome");
        }
    }
}
