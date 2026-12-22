//! Adapter for the bundled Argus CLI. Scope is selected locally before spawning.

use super::*;
use futures_util::{stream, StreamExt};
use std::collections::BTreeMap;
use std::ffi::OsString;
use std::os::unix::fs::MetadataExt;
use std::path::Component;
use std::process::Stdio;
use tauri::Manager;
use tokio::sync::watch;
use unicode_casefold::UnicodeCaseFold;

mod compatibilidade;
pub(super) mod drive;
mod processo;
use compatibilidade::compatibility;

const RUNTIME_DIR: &str = "argus-runtime";
const SETTINGS: &str = "argus-roots.toml";
const MAX_SETTINGS_BYTES: u64 = 64 * 1024;
const MAX_SOURCES: usize = 16;
const FOLGA_CLI: Duration = Duration::from_millis(700);
const PRAZO_CONFERENCIA: Duration = Duration::from_millis(1500);
const SCOPE_ERROR: &str = "a pasta pedida não está entre as raízes locais aprovadas para o Argus";
const UNAVAILABLE: &str = "argus_indisponivel";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Settings {
    enabled: Option<bool>,
    #[serde(default)]
    roots: Vec<Root>,
}

#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
pub(super) struct Root {
    id: String,
    path: PathBuf,
    #[serde(default)]
    deny: Vec<String>,
}

#[derive(Serialize)]
struct CliConfig<'a> {
    config_version: u8,
    ripgrep: &'a Path,
    #[serde(skip_serializing_if = "Option::is_none")]
    pdftotext: Option<&'a Path>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pdf_batch: Option<&'a Path>,
    roots: Vec<CliRoot<'a>>,
}

#[derive(Serialize)]
struct CliRoot<'a> {
    #[serde(flatten)]
    root: &'a Root,
    deny_names: Vec<String>,
}

pub(super) async fn buscar(
    run: ArgusRun<'_>,
    busca: &Busca,
    consultas: &[significado::Consulta],
    deadline: Instant,
) -> Result<Option<Value>, String> {
    let ArgusRun {
        app,
        cancel,
        on_argus,
    } = run;
    let path = app
        .path()
        .app_config_dir()
        .map_err(|_| "configuração local do Argus indisponível")?;
    let settings = read_settings(&path.join(SETTINGS))?;
    let configured = settings.is_some();
    let (roots, enabled) = match settings {
        Some(settings) => (
            select_roots(settings.roots, &busca.escopo)?,
            settings.enabled != Some(false),
        ),
        None => (default_roots(&busca.escopo), true),
    };
    if !enabled {
        return fallback(busca, roots, "argus_desativado", deadline, cancel)
            .await
            .map(Some);
    }
    if roots.is_empty() {
        if consultas.is_empty() && busca.pistas.is_none() && busca.conteudo.is_none() {
            return fallback(
                busca,
                basic_roots(busca, roots),
                "escopo_processado_em_busca_basica",
                deadline,
                cancel,
            )
            .await
            .map(Some);
        }
        return Ok(Some(empty_argus("failed", "nenhuma_raiz_local_disponivel")));
    }
    let money_seed = busca
        .pistas
        .as_ref()
        .and_then(|pistas| pistas.valor.as_ref())
        .map(pistas::Valor::semente_argus);
    let money_query = money_seed
        .as_deref()
        .and_then(|seed| query_for_value(busca, seed));
    let query = if money_query.is_some() {
        money_query
    } else if !consultas.is_empty() {
        None
    } else {
        query_for(busca)
    };
    let runtime = app
        .path()
        .resource_dir()
        .ok()
        .and_then(|dir| fs::canonicalize(dir.join(RUNTIME_DIR)).ok())
        .filter(|dir| {
            ["python/bin/python3.13", "argus.py", "rg"]
                .iter()
                .all(|name| dir.join(name).is_file())
        });
    if runtime.is_none() {
        // Without this line a missing runtime only shows up as `argus_indisponivel`
        // in the Core log (session 67d984d0: runtime nested one folder too deep).
        log::warn!(
            "[busca_arquivos] runtime do Argus ausente em {:?}: faltam python/bin/python3.13, argus.py ou rg",
            app.path().resource_dir().ok().map(|dir| dir.join(RUNTIME_DIR))
        );
    }
    let Some(query) = query else {
        if busca.conteudo_exato {
            return Ok(Some(empty_argus("failed", "filtros_exatos_indisponiveis")));
        }
        if busca.conteudo.is_none() && busca.pistas.is_none() {
            let roots = if configured {
                roots
            } else {
                basic_roots(busca, roots)
            };
            return fallback(
                busca,
                roots,
                "tipo_processado_em_busca_basica",
                deadline,
                cancel,
            )
            .await
            .map(Some);
        }
        return compatibility(
            busca,
            consultas,
            &roots,
            runtime.as_deref(),
            deadline,
            cancel,
            on_argus,
        )
        .await
        .map(Some);
    };
    let Some(runtime) = runtime else {
        if busca.conteudo.is_some() && !busca.conteudo_exato {
            return compatibility(busca, consultas, &roots, None, deadline, cancel, on_argus)
                .await
                .map(Some);
        }
        return fallback(busca, roots, UNAVAILABLE, deadline, cancel)
            .await
            .map(Some);
    };
    let reply = execute_cli(
        &runtime,
        &roots,
        busca,
        consultas,
        &query,
        deadline,
        cancel.clone(),
        on_argus,
    )
    .await?;
    if let Some(mut reply) = reply {
        if reply["parcial"] == true
            && reply["total"] == 0
            && (busca.conteudo.is_some() || busca.pistas.is_some())
            && !busca.conteudo_exato
            && !*cancel.borrow()
            && Instant::now() < deadline
        {
            if let Ok(direct) =
                compatibility(busca, consultas, &roots, None, deadline, cancel, on_argus).await
            {
                if direct["total"].as_u64().unwrap_or(0) > 0 {
                    reply["resultados"] = direct["resultados"].clone();
                    reply["total"] = direct["total"].clone();
                    reply["motor"] = json!("argus+varredura_local");
                }
            }
        }
        return Ok(Some(reply));
    }
    if (busca.conteudo.is_some() || busca.pistas.is_some()) && !busca.conteudo_exato {
        return compatibility(busca, consultas, &roots, None, deadline, cancel, on_argus)
            .await
            .map(Some);
    }
    fallback(busca, roots, UNAVAILABLE, deadline, cancel)
        .await
        .map(Some)
}

async fn execute_cli(
    runtime: &Path,
    roots: &[Root],
    busca: &Busca,
    consultas: &[significado::Consulta],
    query: &Query<'_>,
    deadline: Instant,
    cancel: watch::Receiver<bool>,
    on_argus: &(dyn Fn(bool) + Sync),
) -> Result<Option<Value>, String> {
    let rg = runtime.join("rg");
    let (mut command, _config_file, config_path) = command_for(runtime, &rg, roots)?;
    let cli_deadline = if query.verify_value {
        deadline.checked_sub(PRAZO_CONFERENCIA).unwrap_or(deadline)
    } else {
        deadline
    };
    let cli_budget = cli_deadline
        .saturating_duration_since(Instant::now())
        .saturating_sub(FOLGA_CLI);
    if cli_budget.is_zero() || *cancel.borrow() {
        return Ok(Some(incomplete_argus(roots, "cancelled", "prazo_argus")));
    }
    command.args(argv_for_query(
        &config_path,
        roots,
        busca,
        query,
        Some(cli_budget),
    ));
    let mut started = false;
    let output = processo::execute(command, cli_deadline, cancel.clone(), || {
        started = true;
        on_argus(true);
    })
    .await;
    let mut finish_activity = || {
        if std::mem::take(&mut started) {
            on_argus(false);
        }
    };
    let expired = Instant::now() >= cli_deadline && !*cancel.borrow();
    let response: Result<_, String> = match output {
        processo::Output::Json(2, _) => Ok(Some(empty_argus(
            "failed",
            "configuracao_ou_consulta_argus_invalida",
        ))),
        processo::Output::Json(code, bytes) => {
            match project_candidates(code, &bytes, roots, &busca.escopo, Some((busca, query))) {
                Ok(mut candidates) => {
                    if expired && candidates.wire.status == "cancelled" {
                        candidates.wire.status = "partial".into();
                        candidates.wire.stop_reason = Some("prazo_argus".into());
                        candidates.cuts.insert("prazo_argus");
                    }
                    if query.verify_value {
                        candidates
                            .verify_values(busca, consultas, deadline, cancel)
                            .await;
                    }
                    Ok(Some(candidates.finish(Some((busca, query)))))
                }
                Err(()) => Ok(None),
            }
        }
        processo::Output::Interrupted if expired => {
            Ok(Some(incomplete_argus(roots, "partial", "prazo_argus")))
        }
        processo::Output::Interrupted => Ok(Some(incomplete_argus(
            roots,
            "cancelled",
            "tempo_ou_cancelamento",
        ))),
        processo::Output::Unavailable => Ok(None),
    };
    finish_activity();
    let response = response?;
    if let Some(value) = &response {
        log::info!(
            "[busca_arquivos] motor={} argus_status={} total={} parcial={} trace_id={} duracao_ms={}",
            value["motor"],
            value["argus_status"],
            value["total"],
            value["parcial"],
            value["trace_id"],
            busca.inicio.elapsed().as_millis()
        );
    }
    Ok(response)
}

fn default_roots(scope: &Escopo) -> Vec<Root> {
    let documents = dirs::document_dir().map(|path| file_ops::real_path(&path));
    let mut seen = HashSet::new();
    file_ops::allowed_roots()
        .into_iter()
        .enumerate()
        .filter_map(|(index, path)| {
            let path = match &scope.pasta {
                Some(folder) if folder.starts_with(&path) => folder.clone(),
                Some(_) => return None,
                None => path,
            };
            if !seen.insert(path.clone()) {
                return None;
            }
            let deny = if documents.as_ref() == Some(&path) {
                vec!["projects".into()]
            } else {
                Vec::new()
            };
            let root = Root {
                id: format!("neo-local-{index}"),
                path,
                deny,
            };
            select_roots(vec![root], scope).ok()?.pop()
        })
        .collect()
}

fn basic_roots(busca: &Busca, mut roots: Vec<Root>) -> Vec<Root> {
    let extra = match &busca.escopo.pasta {
        Some(path) if roots.is_empty() => Some(path.clone()),
        None if busca.tipo == Some(Tipo::App) => Some(PathBuf::from("/Applications")),
        _ => None,
    };
    if let Some(path) = extra {
        roots.insert(
            0,
            Root {
                id: String::new(),
                path,
                deny: Vec::new(),
            },
        );
    }
    roots
}

fn command_for(
    runtime: &Path,
    rg: &Path,
    roots: &[Root],
) -> Result<(tokio::process::Command, tempfile::TempDir, PathBuf), String> {
    let pdf = runtime.join("argus-pdf-text");
    let batch = runtime.join("argus-pdf-batch");
    let deny_names = || {
        file_ops::SECRET_SUFFIXES
            .iter()
            .map(|s| format!("*{s}"))
            .chain(file_ops::SECRET_PREFIXES.iter().map(|p| format!("{p}*")))
            .chain([".env".into(), ".env.*".into()])
            .collect()
    };
    let config = CliConfig {
        config_version: 1,
        ripgrep: rg,
        pdftotext: pdf.is_file().then_some(pdf.as_path()),
        pdf_batch: (pdf.is_file() && batch.is_file()).then_some(batch.as_path()),
        roots: roots
            .iter()
            .map(|root| CliRoot {
                root,
                deny_names: deny_names(),
            })
            .collect(),
    };
    let data = toml::to_string(&config).map_err(|_| "configuração local do Argus inválida")?;
    let work = tempfile::Builder::new()
        .prefix("neo-argus-")
        .tempdir()
        .map_err(|_| "não consegui preparar a configuração do Argus")?;
    let scratch =
        fs::canonicalize(work.path()).map_err(|_| "configuração local do Argus indisponível")?;
    let config_path = scratch.join("argus.toml");
    fs::write(&config_path, data).map_err(|_| "não consegui preparar a configuração do Argus")?;
    let profile = sandbox_profile(runtime, &scratch, roots);
    let mut command = tokio::process::Command::new("/usr/bin/sandbox-exec");
    command
        .arg("-p")
        .arg(profile)
        .arg(runtime.join("python/bin/python3.13"))
        .arg("-IBS")
        .arg(runtime.join("argus.py"))
        .current_dir(runtime)
        .env_clear()
        .env("LC_ALL", "en_US.UTF-8")
        .env("TMPDIR", scratch)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    Ok((command, work, config_path))
}

fn read_settings(path: &Path) -> Result<Option<Settings>, String> {
    let invalid = || "configuração local do Argus inválida".to_string();
    let file = match File::open(path) {
        Ok(file) => file,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(invalid()),
    };
    if !file.metadata().map_err(|_| invalid())?.is_file() {
        return Err(invalid());
    }
    let mut data = String::new();
    file.take(MAX_SETTINGS_BYTES + 1)
        .read_to_string(&mut data)
        .map_err(|_| invalid())?;
    if data.len() as u64 > MAX_SETTINGS_BYTES {
        return Err(invalid());
    }
    let settings: Settings = toml::from_str(&data).map_err(|_| invalid())?;
    Ok(Some(settings))
}

struct Query<'a> {
    mode: &'static str,
    literal: Option<&'a str>,
    extensions: &'static [&'static str],
    extract: bool,
    filter_name: bool,
    filter_type: Option<Tipo>,
    limited_formats: bool,
    verify_value: bool,
}

impl Query<'_> {
    fn filtra_candidatos(&self) -> bool {
        self.filter_name || self.filter_type.is_some() || self.verify_value
    }
}

fn query_for(busca: &Busca) -> Option<Query<'_>> {
    if busca.pistas.is_some()
        || busca
            .nome
            .as_deref()
            .is_some_and(|name| name.starts_with('.'))
    {
        return None;
    }
    let (mode, literal, extensions, extract) = match (busca.conteudo.as_deref(), busca.tipo) {
        (Some(text), None) if busca.conteudo_exato => ("text", Some(text), &[][..], true),
        (Some(text), None | Some(Tipo::Codigo)) => (
            if busca.conteudo_exato {
                "text"
            } else {
                "text-tolerant"
            },
            Some(text),
            &[][..],
            false,
        ),
        (Some(text), Some(Tipo::Pdf)) if busca.conteudo_exato => {
            ("text", Some(text), &["pdf"][..], true)
        }
        (Some(text), Some(Tipo::Documento)) if busca.conteudo_exato => (
            "text",
            Some(text),
            &["pdf", "docx", "txt", "md", "markdown"][..],
            true,
        ),
        (None, None) => ("name", busca.nome.as_deref(), &[][..], false),
        (
            None,
            Some(tipo @ (Tipo::Pdf | Tipo::Imagem | Tipo::Video | Tipo::Audio | Tipo::Planilha)),
        ) => {
            let extensions = TIPOS_POR_EXTENSAO
                .iter()
                .find_map(|(kind, exts)| (*kind == tipo).then_some(*exts))?;
            ("name", busca.nome.as_deref(), extensions, false)
        }
        _ => return None,
    };
    Some(Query {
        mode,
        literal,
        extensions,
        extract,
        filter_name: mode != "name" && busca.nome.is_some(),
        filter_type: (busca.tipo == Some(Tipo::Codigo)).then_some(Tipo::Codigo),
        limited_formats: extract && busca.tipo == Some(Tipo::Documento),
        verify_value: false,
    })
}

fn query_for_value<'a>(busca: &Busca, seed: &'a str) -> Option<Query<'a>> {
    // Primeiro o Argus localiza PDFs pela extração do texto. A segunda etapa
    // confere cada quantia inteira com a mesma regra usada pela busca local.
    (busca.tipo == Some(Tipo::Pdf)).then_some(Query {
        mode: "text",
        literal: Some(seed),
        extensions: &["pdf"],
        extract: true,
        filter_name: busca.nome.is_some(),
        filter_type: None,
        limited_formats: false,
        verify_value: true,
    })
}

fn select_roots(roots: Vec<Root>, scope: &Escopo) -> Result<Vec<Root>, String> {
    if roots.is_empty() || roots.len() > MAX_SOURCES {
        return Err("configure entre 1 e 16 raízes locais aprovadas para o Argus".into());
    }
    let mut seen_ids = HashSet::new();
    let mut seen_paths = HashSet::new();
    for root in &roots {
        let path = &root.path;
        let mut for_root = scope.clone();
        for_root.pasta = Some(path.clone());
        if !valid_id(&root.id)
            || !seen_ids.insert(root.id.as_str())
            || !seen_paths.insert(path)
            || !path
                .to_str()
                .is_some_and(|s| !s.chars().any(char::is_control))
            || path
                .components()
                .any(|part| matches!(part, Component::ParentDir))
            || !(path.starts_with(&scope.home) && path != &scope.home
                || scope
                    .temporario
                    .as_ref()
                    .is_some_and(|temp| path.starts_with(temp) && path != temp))
            || !for_root.permite(path, false)
            || !matches!(file_ops::access_for(path, false), Access::Allow)
            || file_ops::real_path(path) != *path
            || fs::metadata(path).is_ok_and(|metadata| !metadata.is_dir())
            || root.deny.len() > 64
            || root.deny.iter().any(|deny| !valid_deny(deny))
        {
            return Err("raiz ou exclusão inválida na configuração local do Argus".into());
        }
    }
    if let Some(path) = &scope.pasta {
        return roots
            .into_iter()
            .find(|root| root.path == *path)
            .map(|root| vec![root])
            .ok_or_else(|| SCOPE_ERROR.into());
    }
    Ok(roots)
}

fn valid_id(id: &str) -> bool {
    (1..=128).contains(&id.len())
        && id.as_bytes()[0].is_ascii_alphanumeric()
        && id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}

fn relative_parts(path: &str) -> bool {
    path.split('/').all(|part| !matches!(part, "" | "." | ".."))
        && !path.chars().any(char::is_control)
}

fn valid_deny(path: &str) -> bool {
    path.chars().count() <= 256
        && relative_parts(path)
        && !path.contains(['\\', ':', '*', '?', '[', ']', '{', '}'])
}

fn argv_for_query(
    config: &Path,
    roots: &[Root],
    busca: &Busca,
    query: &Query<'_>,
    budget: Option<Duration>,
) -> Vec<OsString> {
    let mut args = vec!["--config".into(), config.into(), "search".into()];
    for root in roots {
        args.extend(["--source".into(), root.id.as_str().into()]);
    }
    let limit = if query.filtra_candidatos() {
        LIMITE_MAX
    } else {
        busca.limite
    };
    args.extend([
        "--match".into(),
        query.mode.into(),
        "--limit".into(),
        limit.to_string().into(),
        "--format".into(),
        "json".into(),
    ]);
    if query.extract {
        args.push("--extract".into());
    }
    for ext in query.extensions {
        args.extend(["--ext".into(), (*ext).into()]);
    }
    if let Some(date) = busca.desde {
        args.extend(["--modified-since".into(), date.to_rfc3339().into()]);
    }
    if let Some(budget) = budget {
        args.extend([
            "--timeout-ms".into(),
            budget.as_millis().max(1).to_string().into(),
        ]);
    }
    if query.verify_value
        && query.literal.is_some_and(|literal| {
            literal.starts_with(|c: char| c.is_ascii_digit())
                && literal.ends_with(|c: char| c.is_ascii_digit())
        })
    {
        args.push("--numeric-boundary".into());
    }
    if query.mode == "name"
        && query.literal.is_some_and(|literal| {
            !literal.starts_with('-') && literal.split_whitespace().count() >= 2
        })
    {
        args.push("--expand".into());
    }
    if let Some(literal) = query.literal {
        args.extend(["--".into(), literal.into()]);
    }
    args
}

// The generated TOML and Seatbelt independently enforce local exclusions,
// including for paths created after launch.
fn sandbox_profile(runtime: &Path, scratch: &Path, roots: &[Root]) -> String {
    let mut profile =
        String::from("(version 1) (allow default) (deny network*) (deny file-read-data) ");
    // dyld needs the root directory itself and its system libraries to start.
    profile.push_str("(allow file-read-data (literal \"/\") (literal \"/dev/null\") (subpath \"/System/Library\") (subpath \"/usr/lib\") ");
    let scratch = json!(scratch);
    profile.push_str(&format!("(subpath {scratch}) "));
    for root in roots {
        let path = json!(root.path);
        profile.push_str(&format!("(subpath {path}) "));
    }
    profile.push(')');
    for root in roots {
        for deny in &root.deny {
            let path = json!(root.path.join(deny));
            profile.push_str(&format!(" (deny file-read-data (subpath {path}))"));
        }
    }
    // In Tauri dev, the bundled runtime may live inside an excluded checkout.
    // Argus still prunes the excluded subtree from the search via the TOML.
    let runtime = json!(runtime);
    profile.push_str(&format!(" (allow file-read-data (subpath {runtime}))"));
    // Seatbelt regexes use POSIX ERE. Spell out case equivalence for these
    // ASCII rules, including the Kelvin sign which the Neo folds to 'k'.
    let escaped = |value: &str| -> String {
        value
            .chars()
            .map(|c| match c {
                '.' => "[.]".into(),
                'k' | 'K' => "[kKK]".into(),
                _ if c.is_ascii_alphabetic() => {
                    format!("[{}{}]", c.to_ascii_lowercase(), c.to_ascii_uppercase())
                }
                _ => c.to_string(),
            })
            .collect()
    };
    let suffixes: Vec<_> = file_ops::SECRET_SUFFIXES
        .iter()
        .map(|suffix| escaped(suffix))
        .collect();
    let prefixes: Vec<_> = file_ops::SECRET_PREFIXES
        .iter()
        .map(|prefix| escaped(prefix))
        .collect();
    profile.push_str(&format!(
        r#" (deny file-read-data (regex #"(^|/)([^/]*({})|({})[^/]*|[.][eE][nN][vV]([.][^/]*)?)(/|$)"))"#,
        suffixes.join("|"), prefixes.join("|"),
    ));
    for path in file_ops::SENSITIVE_HOME {
        profile.push_str(&format!(
            r#" (deny file-read-data (regex #"(^|/){}(/|$)"))"#,
            escaped(path)
        ));
    }
    profile
}

async fn fallback(
    busca: &Busca,
    roots: Vec<Root>,
    motivo: &'static str,
    deadline: Instant,
    mut cancel: watch::Receiver<bool>,
) -> Result<Value, String> {
    if *cancel.borrow_and_update() || cancel.has_changed().is_err() || Instant::now() >= deadline {
        return Ok(empty_argus("cancelled", "tempo_ou_cancelamento"));
    }
    if busca.conteudo.is_some() || busca.pistas.is_some() {
        return Ok(empty_argus("failed", motivo));
    }
    if roots.is_empty() {
        return Ok(empty_argus("failed", "nenhuma_raiz_local_disponivel"));
    }
    log::info!("[busca_arquivos] motor=varredura_local fallback={motivo}");
    let mut busca = busca.clone();
    busca.sem_indice = true;
    tokio::task::spawn_blocking(move || {
        let mut achados = Achados::default();
        for root in roots {
            if *cancel.borrow() || cancel.has_changed().is_err() || Instant::now() >= deadline {
                achados.cortes.insert("tempo_ou_cancelamento");
                break;
            }
            let Some(scope) = root.into_scope() else {
                achados.cortes.insert("raiz_indisponivel");
                continue;
            };
            busca.escopo = scope;
            achados.unir(varrer(&busca, deadline, None)?);
        }
        achados.ordenar(busca.nome_normalizado.as_deref());
        let mut response = achados.resposta("varredura_local", busca.limite, false);
        response["fallback"] = json!(motivo);
        Ok(response)
    })
    .await
    .map_err(|_| "busca básica indisponível")?
}

impl Root {
    fn label(&self) -> String {
        for (path, label) in [
            (dirs::desktop_dir(), "Mesa"),
            (dirs::document_dir(), "Documentos"),
            (dirs::download_dir(), "Downloads"),
        ] {
            if path.is_some_and(|path| file_ops::real_path(&path) == self.path) {
                return label.into();
            }
        }
        self.path.to_string_lossy().into_owned()
    }

    fn into_scope(self) -> Option<Escopo> {
        let mut scope = Escopo::new(self.path.to_str()).ok()?;
        if scope.pasta.as_ref() != Some(&self.path) {
            return None;
        }
        scope.argus_raiz = Some(self);
        Some(scope)
    }

    pub(super) fn denies(&self, path: &Path) -> bool {
        let Some(relative) = path.strip_prefix(&self.path).ok().and_then(Path::to_str) else {
            return true;
        };
        // Argus folds case and normalization for these literal path components.
        let relative: String = relative.nfc().case_fold().collect();
        self.deny.iter().any(|deny| {
            let deny: String = deny.nfc().case_fold().collect();
            relative == deny
                || relative
                    .strip_prefix(&deny)
                    .is_some_and(|tail| tail.starts_with('/'))
        })
    }
}

fn incomplete_argus(roots: &[Root], status: &str, reason: &str) -> Value {
    let mut response = empty_argus(status, reason);
    response["stop_reason"] = json!(reason);
    response["cobertura"] = json!(roots
        .iter()
        .map(|root| json!({
            "connection_id": root.id, "pasta": root.label(), "outcome": "cancelled",
            "error": {"code": reason, "retryable": false},
        }))
        .collect::<Vec<_>>());
    response
}

fn empty_argus(status: &str, cut: &str) -> Value {
    json!({"status": "ok", "motor": "argus", "argus_status": status,
        "resultados": [], "total": 0, "parcial": true, "cortes": [cut]})
}

#[derive(Deserialize)]
struct Response {
    schema_version: String,
    status: String,
    results: Vec<Hit>,
    coverage: Vec<Coverage>,
    stop_reason: Option<String>,
    trace_id: Option<String>,
}

#[derive(Deserialize, Serialize)]
struct Coverage {
    connection_id: String,
    outcome: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<CoverageError>,
    #[serde(skip_serializing_if = "Option::is_none")]
    work_units: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    scan: Option<Scan>,
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pasta: Option<String>,
}

#[derive(Deserialize, Serialize)]
struct Scan {
    entries_listed: u64,
    files_read: u64,
    files_searched: u64,
    listing_completed: bool,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    ignored: BTreeMap<String, u64>,
}

#[derive(Deserialize, Serialize)]
struct CoverageError {
    code: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    retryable: Option<bool>,
}

#[derive(Deserialize)]
struct Hit {
    result_id: String,
    title: String,
    reference: Reference,
    verification_status: String,
    evidence: Vec<Value>,
    metadata: Option<Value>,
}

#[derive(Deserialize, Serialize)]
struct Reference {
    provider_id: String,
    connection_id: String,
    source_native_id: String,
    locator: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    revision: Option<String>,
}

#[cfg(test)]
fn project(
    code: i32,
    stdout: &[u8],
    roots: &[Root],
    scope: &Escopo,
    planned: Option<(&Busca, &Query<'_>)>,
) -> Result<Value, ()> {
    Ok(project_candidates(code, stdout, roots, scope, planned)?.finish(planned))
}

struct Projection {
    wire: Response,
    cuts: BTreeSet<&'static str>,
    hits: Vec<Value>,
}

fn project_candidates(
    code: i32,
    stdout: &[u8],
    roots: &[Root],
    scope: &Escopo,
    planned: Option<(&Busca, &Query<'_>)>,
) -> Result<Projection, ()> {
    let mut wire: Response = serde_json::from_slice(stdout).map_err(|_| ())?;
    if wire.schema_version != "v1alpha1"
        || !matches!(
            (code, wire.status.as_str()),
            (0, "completed") | (3, "partial") | (4, "failed") | (130, "cancelled")
        )
        || wire.results.len() > LIMITE_MAX
        || wire.trace_id.as_deref().is_some_and(|id| !valid_id(id))
        || wire
            .stop_reason
            .as_deref()
            .is_some_and(|reason| !valid_id(reason))
        || wire.coverage.iter().any(|entry| {
            !valid_id(&entry.outcome)
                || entry
                    .error
                    .as_ref()
                    .is_some_and(|error| !valid_id(&error.code))
        })
    {
        return Err(());
    }
    let selected: HashSet<_> = roots.iter().map(|root| root.id.as_str()).collect();
    let covered: HashSet<_> = wire
        .coverage
        .iter()
        .map(|item| item.connection_id.as_str())
        .collect();
    if selected != covered || wire.coverage.len() != roots.len() {
        return Err(());
    }
    for entry in &mut wire.coverage {
        let root = roots
            .iter()
            .find(|root| root.id == entry.connection_id)
            .ok_or(())?;
        entry.pasta = Some(root.label());
        if let Some(scan) = &mut entry.scan {
            scan.ignored
                .retain(|code, count| *count > 0 && valid_id(code));
        }
    }
    let mut cuts = BTreeSet::new();
    if wire.status != "completed"
        || wire
            .coverage
            .iter()
            .any(|entry| entry.outcome != "completed")
    {
        cuts.insert("cobertura_argus");
    }
    let post_filter = planned.filter(|(_, query)| query.filtra_candidatos());
    if post_filter.is_some() && wire.results.len() == LIMITE_MAX {
        cuts.insert("limite_candidatos_argus");
    }
    if planned.is_some_and(|(_, query)| query.limited_formats) {
        cuts.insert("formatos_documentais_limitados");
    }
    let mut hits = Vec::new();
    for hit in std::mem::take(&mut wire.results) {
        if post_filter.is_some_and(|(busca, query)| {
            (query.filter_name && !busca.nome_permite(Path::new(&hit.title)))
                || query
                    .filter_type
                    .is_some_and(|tipo| !hit.extension_matches(tipo))
        }) {
            continue;
        }
        if let Some(hit) = hit.project(roots, scope) {
            hits.push(hit);
        } else {
            cuts.insert("referencia_fora_do_escopo");
        }
    }
    Ok(Projection { wire, cuts, hits })
}

impl Projection {
    async fn verify_values(
        &mut self,
        busca: &Busca,
        consultas: &[significado::Consulta],
        deadline: Instant,
        mut cancel: watch::Receiver<bool>,
    ) {
        let checks = stream::iter(std::mem::take(&mut self.hits))
            .map(|hit| verify_value(hit, busca, consultas, deadline))
            .buffered(4);
        tokio::pin!(checks);
        let mut verified = Vec::new();
        while !*cancel.borrow() {
            let result = tokio::select! {
                biased;
                _ = cancel.changed() => break,
                _ = tokio::time::sleep_until(deadline.into()) => {
                    self.cuts.insert("tempo_conferencia_argus");
                    break;
                }
                result = checks.next() => result,
            };
            match result {
                Some(Ok(Some(hit))) => verified.push(hit),
                Some(Ok(None)) => (),
                Some(Err(())) => {
                    self.cuts.insert("pdf_sem_conferencia_argus");
                }
                None => break,
            }
        }
        if *cancel.borrow() {
            self.cuts.insert("tempo_ou_cancelamento");
        }
        verified.sort_by_key(|(score, _)| std::cmp::Reverse(*score));
        self.hits = verified.into_iter().map(|(_, hit)| hit).collect();
    }

    fn finish(self, planned: Option<(&Busca, &Query<'_>)>) -> Value {
        let Self {
            mut wire,
            mut cuts,
            mut hits,
        } = self;
        let mut response = json!({"status": "ok", "motor": "argus", "argus_status": wire.status,
        "stop_reason": wire.stop_reason, "trace_id": wire.trace_id, "total": hits.len(),
        "parcial": !cuts.is_empty(), "cobertura": wire.coverage, "resultados": [], "cortes": cuts});
        if let Some((busca, query)) = planned {
            if query.extract {
                response["formatos"] = json!(query.extensions);
            }
            if query.verify_value {
                response["comparacao"] = json!("valor_conferido");
            } else if busca.conteudo_exato && busca.conteudo.is_some() {
                response["comparacao"] = json!("literal_exata");
            }
            if hits.len() > busca.limite {
                hits.truncate(busca.limite);
                cuts.insert("limite_resultados");
            }
        }
        if response.to_string().len() > MAX_RESULTADO_BYTES / 2 {
            for entry in &mut wire.coverage {
                entry.work_units = None;
            }
            response["cobertura"] = json!(wire.coverage);
            cuts.insert("limite_bytes");
        }
        let mut size = response.to_string().len() + 32;
        let mut listed = Vec::new();
        for hit in hits {
            size += hit.to_string().len() + 1;
            if size > MAX_RESULTADO_BYTES {
                cuts.insert("limite_bytes");
                break;
            }
            listed.push(hit);
        }
        response["resultados"] = json!(listed);
        response["parcial"] = json!(!cuts.is_empty());
        response["cortes"] = json!(cuts);
        response
    }
}

async fn verify_value(
    mut hit: Value,
    busca: &Busca,
    consultas: &[significado::Consulta],
    deadline: Instant,
) -> Result<Option<(usize, Value)>, ()> {
    let path = PathBuf::from(hit["caminho"].as_str().ok_or(())?);
    let (mut item, metadata) = busca.item(&path, false).ok_or(())?;
    let revision = revision_of(&metadata);
    if item.caminho != path || hit["reference"]["revision"].as_str() != Some(&revision) {
        return Err(());
    }
    let texto = documentos::extrair(&path, deadline).await.ok_or(())?;
    let (current, metadata) = busca.item(&path, false).ok_or(())?;
    if current.caminho != path || revision_of(&metadata) != revision {
        return Err(());
    }
    let pistas = busca.pistas.as_ref().ok_or(())?;
    if busca.conteudo_exato && pistas.conteudo.as_ref().is_some_and(|s| !texto.contains(s)) {
        return Ok(None);
    }
    if !pistas.aplicar(&mut item, &texto, "argus") {
        return Ok(None);
    }
    let mut termos_vistos = HashSet::new();
    let mut trechos = HashSet::new();
    let mut extras = Vec::new();
    let mut score = 0;
    for termo in consultas
        .iter()
        .flat_map(|c| significado::palavras(&c.termos))
    {
        let normalizado = dobrar(termo);
        if normalizado == "ou" || !termos_vistos.insert(normalizado.clone()) {
            continue;
        }
        let Some(linha) = texto
            .lines()
            .find(|linha| significado::ancora_no_texto(&[normalizado.as_str()], linha))
        else {
            continue;
        };
        score += 1;
        if extras.len() < 8 && trechos.insert(linha) {
            extras.push(pistas::Evidencia {
                pista: termo.to_owned(),
                trecho: trecho(linha.trim(), termo),
            });
        }
    }
    item.evidencias.extend(extras);
    let cabecalho = texto
        .lines()
        .map(str::trim)
        .filter(|linha| !linha.is_empty())
        .take(2)
        .collect::<Vec<_>>()
        .join("\n");
    hit["cabecalho"] = json!(cabecalho.chars().take(MAX_TRECHO_CHARS).collect::<String>());
    hit["conferencia"] = json!(item.evidencias);
    Ok(Some((score, hit)))
}

impl Hit {
    fn extension_matches(&self, tipo: Tipo) -> bool {
        let ext = self
            .metadata
            .as_ref()
            .and_then(|metadata| metadata["extension"].as_str())
            .or_else(|| {
                Path::new(&self.title)
                    .extension()
                    .and_then(|ext| ext.to_str())
            });
        let Some(ext) = ext else {
            return false;
        };
        let ext = ext.trim_start_matches('.').to_ascii_lowercase();
        TIPOS_POR_EXTENSAO
            .iter()
            .any(|(kind, extensions)| tipo.inclui(*kind) && extensions.contains(&ext.as_str()))
    }

    fn project(self, roots: &[Root], scope: &Escopo) -> Option<Value> {
        let reference = &self.reference;
        if reference.provider_id != "local" {
            return None;
        }
        let root = roots
            .iter()
            .find(|root| root.id == reference.connection_id)?;
        let mut item = json!({"result_id": self.result_id, "titulo": self.title,
            "reference": reference, "verification_status": self.verification_status,
            "evidencias": self.evidence, "origem": "argus"});
        if let Some(metadata) = self.metadata {
            item["metadata"] = metadata;
        }
        if reference.locator == reference.source_native_id {
            return Some(item);
        }
        if !relative_parts(&reference.locator)
            || reference.locator.contains(['\\', ':', '?', '#', '%'])
        {
            return None;
        }
        let path = root.path.join(&reference.locator);
        if root.denies(&path)
            || reference
                .locator
                .split('/')
                .any(|part| part.starts_with('.'))
        {
            return None;
        }
        let mut scope = scope.clone();
        scope.pasta = Some(root.path.clone());
        let (real, metadata) = scope.resolver_item(&path)?;
        if !metadata.is_file() || real != path || !real.starts_with(&root.path) {
            return None;
        }
        if reference
            .revision
            .as_ref()
            .is_some_and(|revision| *revision != revision_of(&metadata))
        {
            item["referencia_desatualizada"] = json!(true);
            return Some(item);
        }
        item["caminho"] = json!(real);
        item["tipo"] = json!(tipo_local(&path, &metadata));
        if let Some(evidence) = self.evidence.iter().find(|evidence| {
            evidence["verified"] == true
                && matches!(
                    evidence["kind"].as_str(),
                    Some("original_text" | "derived_text")
                )
                && evidence["origin"] == "local"
                && evidence["locator"].is_object()
                && evidence["excerpt"].is_string()
                && (evidence["revision"].is_null()
                    || evidence["revision"].as_str() == reference.revision.as_deref())
        }) {
            item["trecho"] = evidence["excerpt"].clone();
            item["trecho_locator"] = evidence["locator"].clone();
        }
        Some(item)
    }
}

fn revision_of(metadata: &Metadata) -> String {
    // Argus a5's local revision hashes the filesystem identity and times in ns.
    let mtime = i128::from(metadata.mtime()) * 1_000_000_000 + i128::from(metadata.mtime_nsec());
    let ctime = i128::from(metadata.ctime()) * 1_000_000_000 + i128::from(metadata.ctime_nsec());
    let identity = format!(
        "{}:{}:{}:{mtime}:{ctime}",
        metadata.dev(),
        metadata.ino(),
        metadata.size()
    );
    file_ops::sha256_hex(identity.as_bytes())
}

#[cfg(test)]
mod tests;
