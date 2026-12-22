//! Explicit Drive sources for the paired Desktop. Each route owns its credential.

use super::{processo, RUNTIME_DIR};
use crate::services::busca_arquivos::{desde, termo, Pedido, TIPOS_POR_EXTENSAO};
use futures_util::{stream, StreamExt};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::Manager;
use tokio::process::Command;
use tokio::sync::watch;

const SETTINGS: &str = "argus-drive-permissions.json";
const MAX_PERMISSION_BYTES: u64 = 32 * 1024;
const MAX_RESPONSE_BYTES: usize = 2 * 1024 * 1024;
const TIMEOUT: Duration = Duration::from_secs(6);
const MAX_SOURCES: usize = 8;
static PERMISSIONS_WRITE: Mutex<()> = Mutex::new(());

#[derive(Clone, Copy, Eq, Ord, PartialEq, PartialOrd)]
enum Route {
    Local,
    Hosted,
}

#[derive(Clone, Eq, Ord, PartialEq, PartialOrd)]
struct Source {
    route: Route,
    id: String,
}

impl Source {
    fn parse(value: &str) -> Result<Self, String> {
        let (prefix, id) = value
            .split_once(':')
            .ok_or("indique a origem e o ID do Drive")?;
        let route = match prefix {
            "drive-local" => Route::Local,
            "drive-hospedado" => Route::Hosted,
            _ => return Err("origem de Drive inválida".into()),
        };
        if id.len() > 128
            || !id.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
            || !id
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'-'))
        {
            return Err("identificador de Drive inválido".into());
        }
        Ok(Self {
            route,
            id: id.to_owned(),
        })
    }

    fn selector(&self) -> String {
        format!(
            "{}:{}",
            if self.route == Route::Local {
                "drive-local"
            } else {
                "drive-hospedado"
            },
            self.id
        )
    }
}

pub(crate) struct SelectedSources {
    pub(crate) local: bool,
    drives: Vec<Source>,
}

impl SelectedSources {
    pub(crate) fn parse(value: Value) -> Result<Self, String> {
        let selectors: Vec<String> =
            serde_json::from_value(value).map_err(|_| "seleção de fontes inválida")?;
        if selectors.is_empty() || selectors.len() > MAX_SOURCES {
            return Err("escolha de uma a oito fontes".into());
        }
        let mut local = false;
        let mut drives = Vec::new();
        let mut seen = BTreeSet::new();
        for selector in selectors {
            if !seen.insert(selector.clone()) {
                return Err("fontes repetidas na mesma busca".into());
            }
            if selector == "local" {
                local = true;
            } else {
                drives.push(Source::parse(&selector)?);
            }
        }
        Ok(Self { local, drives })
    }
}

#[derive(Deserialize, Serialize, Default)]
#[serde(deny_unknown_fields)]
struct Permissions {
    paired_device: String,
    accounts: BTreeMap<String, String>,
}

fn current_device() -> Result<String, String> {
    let credential =
        crate::device_token().ok_or("pareie este aparelho antes de compartilhar contas locais")?;
    Ok(format!("{:x}", Sha256::digest(credential.as_bytes())))
}

fn permissions_path(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_config_dir()
        .map(|path| path.join(SETTINGS))
        .map_err(|_| "configuração local do Neo indisponível".into())
}

fn read_permissions(app: &tauri::AppHandle, device: &str) -> Result<Permissions, String> {
    read_permissions_file(&permissions_path(app)?, device)
}

fn read_permissions_file(path: &Path, device: &str) -> Result<Permissions, String> {
    let file = match File::open(path) {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Ok(Permissions {
                paired_device: device.to_string(),
                ..Permissions::default()
            });
        }
        Err(_) => return Err("permissões do Drive local indisponíveis".into()),
    };
    let mut data = Vec::new();
    file.take(MAX_PERMISSION_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|_| "permissões do Drive local indisponíveis")?;
    if data.len() as u64 > MAX_PERMISSION_BYTES {
        return Err("permissões do Drive local excederam o limite".into());
    }
    let permissions: Permissions =
        serde_json::from_slice(&data).map_err(|_| "permissões do Drive local inválidas")?;
    if permissions.paired_device != device {
        return Ok(Permissions {
            paired_device: device.to_string(),
            ..Permissions::default()
        });
    }
    Ok(permissions)
}

fn allowed_profile(app: &tauri::AppHandle, source: &Source) -> Result<String, &'static str> {
    let device = current_device().map_err(|_| "scope_denied")?;
    let mut permissions = read_permissions(app, &device).map_err(|_| "source_unavailable")?;
    permissions
        .accounts
        .remove(&source.id)
        .ok_or("scope_denied")
}

fn profile_root() -> Result<PathBuf, &'static str> {
    let path = std::env::var_os("NEO_ARGUS_PROFILE_DIR")
        .map(PathBuf::from)
        .or_else(|| dirs::config_dir().map(|path| path.join("Argus")))
        .ok_or("source_unavailable")?;
    if !path.is_absolute() {
        return Err("scope_denied");
    }
    let accounts = path.join("accounts");
    match fs::symlink_metadata(&accounts) {
        Ok(info) if info.is_dir() && !info.file_type().is_symlink() => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Err("needs_reauth"),
        _ => return Err("source_unavailable"),
    }
    let root = fs::canonicalize(&path).map_err(|_| "source_unavailable")?;
    if accounts.canonicalize().ok().as_ref() != Some(&root.join("accounts")) {
        return Err("scope_denied");
    }
    Ok(root)
}

fn local_command(app: &tauri::AppHandle, network: bool) -> Result<Command, &'static str> {
    let profile = profile_root()?;
    let runtime = app
        .path()
        .resource_dir()
        .ok()
        .and_then(|path| path.join(RUNTIME_DIR).canonicalize().ok())
        .ok_or("source_unavailable")?;
    sandbox_command(runtime, profile, network)
}

#[derive(Deserialize)]
struct ProfileSource {
    connection_id: String,
    provider_id: String,
    account_label: Option<String>,
    profile_ref: Option<String>,
    state: String,
}

#[derive(Deserialize)]
struct ProfileCatalog {
    schema_version: String,
    sources: Vec<ProfileSource>,
}

async fn local_catalog(app: &tauri::AppHandle) -> Result<Vec<ProfileSource>, String> {
    let mut command = match local_command(app, false) {
        Ok(command) => command,
        Err("needs_reauth") => return Ok(Vec::new()),
        Err(_) => return Err("Não foi possível acessar o perfil local do Argus.".into()),
    };
    command.args(["sources", "--accounts-only", "--format", "json"]);
    let (_sender, cancel) = watch::channel(false);
    let bytes = match processo::execute(command, Instant::now() + TIMEOUT, cancel, || {}).await {
        processo::Output::Json(0, bytes) if bytes.len() <= MAX_RESPONSE_BYTES => bytes,
        _ => return Err("Não foi possível listar as contas locais do Argus.".into()),
    };
    decode_local_catalog(&bytes)
}

fn decode_local_catalog(bytes: &[u8]) -> Result<Vec<ProfileSource>, String> {
    let catalog: ProfileCatalog = serde_json::from_slice(bytes)
        .map_err(|_| "O Argus retornou um catálogo de contas inválido.")?;
    if catalog.schema_version != "v1alpha1" {
        return Err("O catálogo de contas do Argus é incompatível com este Neo.".into());
    }
    Ok(catalog
        .sources
        .into_iter()
        .filter(|source| source.provider_id == "drive" && source.state != "connection_revoked")
        .collect())
}

pub(crate) async fn local_accounts(app: &tauri::AppHandle) -> Result<Value, String> {
    let accounts = local_catalog(app).await?;
    let device = current_device().ok();
    let permissions = match &device {
        Some(device) => read_permissions(app, device)?,
        None => Permissions::default(),
    };
    let accounts: Vec<_> = accounts
        .into_iter()
        .map(|source| {
            let allowed = permissions.accounts.get(&source.connection_id);
            json!({
                "id": source.connection_id,
                "label": source.account_label,
                "state": source.state,
                "binding": source.profile_ref,
                "allowed": allowed.is_some() && allowed == source.profile_ref.as_ref(),
            })
        })
        .collect();
    Ok(json!({"paired": device.is_some(), "accounts": accounts}))
}

pub(crate) async fn set_local_account(
    app: &tauri::AppHandle,
    id: String,
    binding: String,
    allowed: bool,
) -> Result<(), String> {
    let device = current_device()?;
    if allowed
        && !local_catalog(app).await?.iter().any(|source| {
            source.connection_id == id
                && source.profile_ref.as_deref() == Some(binding.as_str())
                && source.state == "ready"
        })
    {
        return Err("A conta mudou ou precisa ser reconectada no Argus. Atualize a lista.".into());
    }
    let _guard = PERMISSIONS_WRITE
        .lock()
        .map_err(|_| "Permissões locais indisponíveis.")?;
    if current_device()? != device {
        return Err("O pareamento mudou. Atualize a lista de contas.".into());
    }
    let mut permissions = read_permissions(app, &device)?;
    if allowed {
        permissions.accounts.insert(id, binding);
    } else if permissions.accounts.get(&id) == Some(&binding) {
        permissions.accounts.remove(&id);
    }
    write_permissions(&permissions_path(app)?, &permissions)
}

fn write_permissions(path: &Path, permissions: &Permissions) -> Result<(), String> {
    let dir = path
        .parent()
        .ok_or("Configuração local do Neo indisponível.")?;
    let data = serde_json::to_vec(permissions).map_err(|_| "Permissões locais inválidas.")?;
    if data.len() as u64 > MAX_PERMISSION_BYTES {
        return Err("As permissões locais excederam o limite.".into());
    }
    fs::create_dir_all(dir).map_err(|_| "Não foi possível criar a configuração local.")?;
    let mut file = tempfile::NamedTempFile::new_in(dir)
        .map_err(|_| "Não foi possível salvar as permissões locais.")?;
    file.write_all(&data)
        .map_err(|_| "Não foi possível salvar as permissões locais.")?;
    file.persist(path)
        .map_err(|_| "Não foi possível salvar as permissões locais.")?;
    Ok(())
}

fn sandbox_command(
    runtime: PathBuf,
    profile: PathBuf,
    network: bool,
) -> Result<Command, &'static str> {
    let python = runtime.join("python/bin/python3.13");
    let launcher = runtime.join("argus.py");
    if !python.is_file() || !launcher.is_file() {
        return Err("source_unavailable");
    }
    let vault = json!(profile.join("accounts"));
    let read_rules = format!(
        "(allow file-read-data (literal \"/\") (literal \"/dev/null\") (subpath \"/System/Library\") (subpath \"/usr/lib\") \
         (subpath \"/usr/share/icu\") (literal \"/private/etc/resolv.conf\") (literal \"/private/etc/hosts\") \
         (subpath {}) (subpath {vault})) (allow file-write* (subpath {vault}))",
        json!(runtime)
    );
    let network_rule = if network { "" } else { "(deny network*)" };
    let policy = format!("(version 1) (allow default) (deny file-read-data) (deny file-write*) {network_rule} {read_rules}");
    let mut command = Command::new("/usr/bin/sandbox-exec");
    command
        .arg("-p")
        .arg(policy)
        .arg(python)
        .arg("-IBS")
        .arg(launcher)
        .current_dir(&runtime)
        .env_clear()
        .env("LC_ALL", "en_US.UTF-8")
        .env("ARGUS_CONFIG_DIR", profile)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    Ok(command)
}

async fn hosted_request(
    path: &str,
    body: Option<&Value>,
    mut cancel: watch::Receiver<bool>,
) -> Result<Vec<u8>, &'static str> {
    if *cancel.borrow_and_update() {
        return Err("cancelled");
    }
    let mut endpoint =
        reqwest::Url::parse(&crate::neo_core_http_url()).map_err(|_| "source_unavailable")?;
    let trusted = endpoint.scheme() == "https"
        || endpoint.scheme() == "http"
            && matches!(endpoint.host_str(), Some("127.0.0.1" | "[::1]"));
    if !trusted
        || !endpoint.username().is_empty()
        || endpoint.password().is_some()
        || endpoint.path() != "/"
        || endpoint.query().is_some()
        || endpoint.fragment().is_some()
    {
        return Err("source_unavailable");
    }
    let credential = crate::device_token().ok_or("scope_denied")?;
    endpoint.set_path(path);
    let client = reqwest::Client::builder()
        .timeout(TIMEOUT)
        .redirect(reqwest::redirect::Policy::none())
        .no_proxy()
        .build()
        .map_err(|_| "source_unavailable")?;
    let request = match body {
        Some(body) => client.post(endpoint).json(body),
        None => client.get(endpoint),
    };
    let result = async {
        let mut response = request
            .header("X-Device-Token", credential)
            .send()
            .await
            .map_err(|error| {
                if error.is_timeout() {
                    "deadline_exceeded"
                } else {
                    "source_unavailable"
                }
            })?;
        let status = response.status();
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(|_| "source_unavailable")? {
            if bytes.len() + chunk.len() > MAX_RESPONSE_BYTES {
                return Err("budget_exhausted");
            }
            bytes.extend_from_slice(&chunk);
        }
        if status.is_success()
            || serde_json::from_slice::<Value>(&bytes)
                .is_ok_and(|value| value.get("error").is_some())
        {
            return Ok(bytes);
        }
        Err(if matches!(status.as_u16(), 401 | 403) {
            "scope_denied"
        } else {
            "source_unavailable"
        })
    };
    tokio::select! {
        biased;
        _ = cancel.changed() => Err("cancelled"),
        result = result => result,
    }
}

#[derive(Deserialize)]
struct HostedBrowser {
    panel_url: String,
}

fn drive_consent_url(panel_url: &str) -> Result<reqwest::Url, String> {
    let error = "O serviço retornou um endereço inválido para o Neo Panel.";
    let mut url = reqwest::Url::parse(panel_url).map_err(|_| error)?;
    if url.scheme() != "https"
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.port() == Some(0)
        || url.path() != "/integracoes"
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(error.into());
    }
    url.query_pairs_mut()
        .append_pair("app", "google-drive")
        .append_pair("from", "argus-desktop");
    Ok(url)
}

pub(crate) async fn open_hosted_drive() -> Result<(), String> {
    let (_sender, cancel) = watch::channel(false);
    let body = hosted_request("/api/v1/argus/drive/browser", None, cancel).await
        .map_err(|_| "Não foi possível localizar o Neo Panel. Verifique o pareamento e o serviço de integrações na VPS.")?;
    let panel: HostedBrowser = serde_json::from_slice(&body).map_err(|_| {
        "O serviço de integrações na VPS não informou um endereço para o Neo Panel."
    })?;
    let url = drive_consent_url(&panel.panel_url)?;
    crate::commands::open_external_url(url.to_string()).await
}

struct DriveQuery {
    text: String,
    mode: &'static str,
    name: Option<String>,
    extensions: Vec<String>,
    since: Option<String>,
    limit: usize,
}

impl DriveQuery {
    fn parse(args: Value, local: bool) -> Result<Self, &'static str> {
        let pedido: Pedido = serde_json::from_value(args).map_err(|_| "invalid_request")?;
        if pedido.conteudo_exato
            || pedido.valor.is_some()
            || pedido.visual.is_some()
            || pedido.recursivo == Some(false)
            || !local && pedido.pasta.is_some()
        {
            return Err("unsupported_constraint");
        }
        let name = termo(pedido.nome).map_err(|_| "invalid_request")?;
        let content =
            termo(pedido.conteudo.or(pedido.significado)).map_err(|_| "invalid_request")?;
        let extensions = if let Some(tip) = pedido.tipo {
            let (_, extensions) = TIPOS_POR_EXTENSAO
                .iter()
                .find(|(item, _)| *item == tip)
                .ok_or("unsupported_constraint")?;
            extensions.iter().map(|ext| format!(".{ext}")).collect()
        } else {
            Vec::new()
        };
        if name.is_none() && content.is_none() && extensions.is_empty() {
            return Err("invalid_request");
        }
        let (text, mode, name) = match content {
            Some(content) => (content, "text", name),
            None => (name.unwrap_or_default(), "name", None),
        };
        let since = desde(pedido.modificado_desde.as_deref())
            .map_err(|_| "invalid_request")?
            .map(|instant| instant.to_rfc3339_opts(chrono::SecondsFormat::Secs, true));
        Ok(Self {
            text,
            mode,
            name,
            extensions,
            since,
            limit: pedido.limite.unwrap_or(10).clamp(1, 12),
        })
    }

    fn request(&self, source: &Source) -> Value {
        let mut filters = json!({"extensions": self.extensions});
        if let Some(since) = &self.since {
            filters["modified_since"] = json!(since);
        }
        let mut body = json!({"schema_version": "v1alpha1", "source_refs": [source.id],
            "text": self.text, "match": self.mode, "filters": filters,
            "mode": "deterministic", "effort": "low", "limit": self.limit, "budget": {"wall_time_ms": 4400}});
        if let Some(name) = &self.name {
            body["where"] = json!({"name": name});
        }
        body
    }
}

async fn search_one(
    app: &tauri::AppHandle,
    source: &Source,
    query: &DriveQuery,
    cancel: watch::Receiver<bool>,
) -> Result<Value, &'static str> {
    let bytes = if source.route == Route::Hosted {
        hosted_request(
            "/api/v1/argus/drive/search",
            Some(&query.request(source)),
            cancel,
        )
        .await?
    } else {
        let profile = allowed_profile(app, source)?;
        let mut command = local_command(app, true)?;
        command.args([
            "search",
            "--accounts-only",
            "--format",
            "json",
            "--source",
            &source.id,
            "--profile-ref",
            &profile,
            "--match",
            query.mode,
            "--timeout-ms",
            "4400",
        ]);
        command.arg("--limit").arg(query.limit.to_string());
        if let Some(name) = &query.name {
            command
                .arg("--where")
                .arg(json!({"name": name}).to_string());
        }
        if let Some(since) = &query.since {
            command.arg("--modified-since").arg(since);
        }
        for extension in &query.extensions {
            command.arg("--ext").arg(extension);
        }
        command.arg("--").arg(&query.text);
        match processo::execute(command, Instant::now() + TIMEOUT, cancel, || {}).await {
            processo::Output::Json(0 | 3 | 4 | 130, bytes) => bytes,
            processo::Output::Json(2, _) => return Err("scope_denied"),
            processo::Output::Interrupted => return Err("cancelled"),
            _ => return Err("source_unavailable"),
        }
    };
    serde_json::from_slice(&bytes).map_err(|_| "source_unavailable")
}

fn public_search_result(source: &Source, result: Result<Value, &'static str>) -> Value {
    match result {
        Ok(value) if value["schema_version"] == "v1alpha1" && value["results"].is_array() => {
            let mut hits: Vec<_> = value["results"].as_array().into_iter().flatten().map(|item| json!({
                "title": item["title"], "reference": item["reference"], "evidence": item["evidence"],
                "verification_status": item["verification_status"], "result_id": item["result_id"],
            })).collect();
            while serde_json::to_vec(&hits).is_ok_and(|data| data.len() > 4_000) {
                hits.pop();
            }
            let clipped = hits.len() < value["results"].as_array().map_or(0, Vec::len);
            json!({"source": source.selector(), "status": value["status"], "stop_reason": value["stop_reason"],
                "trace_id": value["trace_id"], "coverage": value["coverage"], "results": hits, "limited": clipped})
        }
        Ok(value) => {
            json!({"source": source.selector(), "status": "failed", "error": value.get("error").cloned()
            .unwrap_or_else(|| json!({"code": "source_unavailable"})), "results": []})
        }
        Err(code) => {
            json!({"source": source.selector(), "status": if code == "cancelled" { "cancelled" } else { "failed" },
            "error": {"code": code}, "results": []})
        }
    }
}

pub(crate) async fn search(
    app: &tauri::AppHandle,
    sources: &SelectedSources,
    args: Value,
    cancel: watch::Receiver<bool>,
    on_argus: &(dyn Fn(bool) + Sync),
) -> Vec<Value> {
    if sources.drives.is_empty() {
        return Vec::new();
    }
    let query = match DriveQuery::parse(args, sources.local) {
        Ok(query) => Arc::new(query),
        Err(error) => {
            return sources
                .drives
                .iter()
                .map(|source| public_search_result(source, Err(error)))
                .collect()
        }
    };
    on_argus(true);
    let app = app.clone();
    let jobs = sources.drives.clone().into_iter().map(move |source| {
        let cancel = cancel.clone();
        let query = Arc::clone(&query);
        let app = app.clone();
        async move { public_search_result(&source, search_one(&app, &source, &query, cancel).await) }
    });
    let results = stream::iter(jobs).buffered(4).collect().await;
    on_argus(false);
    results
}

pub(crate) fn combine(
    local: Option<Result<Value, String>>,
    drive: Vec<Value>,
) -> Result<Value, String> {
    let has_local = local.is_some();
    let mut reply = match local {
        Some(result) if drive.is_empty() => return result,
        Some(Ok(reply)) => reply,
        Some(Err(error)) => {
            json!({"status": "ok", "resultados": [], "total": 0, "parcial": true, "erro_local": error})
        }
        None => json!({"status": "ok", "resultados": [], "total": 0, "parcial": false}),
    };
    let drive_total: usize = drive
        .iter()
        .map(|item| item["results"].as_array().map_or(0, Vec::len))
        .sum();
    let incomplete = drive
        .iter()
        .any(|item| item["status"] != "completed" || item["limited"] == true);
    let local_total = reply["total"].as_u64().unwrap_or(0);
    let partial = reply["parcial"].as_bool().unwrap_or(false) || incomplete;
    let useful =
        (has_local && reply.get("erro_local").is_none() && reply["argus_status"] != "failed")
            || drive
                .iter()
                .any(|item| matches!(item["status"].as_str(), Some("completed" | "partial")));
    let status = if !partial {
        "completed"
    } else if useful || local_total + drive_total as u64 > 0 {
        "partial"
    } else if drive.iter().all(|item| item["status"] == "cancelled") {
        "cancelled"
    } else {
        "failed"
    };
    reply["motor"] = json!("argus");
    reply["argus_status"] = json!(status);
    reply["total"] = json!(local_total + drive_total as u64);
    reply["total_drive"] = json!(drive_total);
    reply["parcial"] = json!(partial);
    reply["fontes_drive"] = json!(drive);
    Ok(reply)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::DirBuilderExt;

    #[test]
    fn browser_handoff_accepts_only_the_https_panel_integrations_page() {
        assert_eq!(
            drive_consent_url("https://neo.example.test/integracoes")
                .unwrap()
                .as_str(),
            "https://neo.example.test/integracoes?app=google-drive&from=argus-desktop"
        );
        for invalid in [
            "http://neo.example.test/integracoes",
            "https://neo.example.test/api/v1/argus/drive/callback",
            "https://neo.example.test/integracoes?app=gmail",
            "https://neo.example.test/integracoes#argus-client=fixture",
            "https://user@neo.example.test/integracoes",
        ] {
            assert!(drive_consent_url(invalid).is_err(), "{invalid}");
        }
    }

    #[test]
    fn persisted_account_permissions_disappear_when_the_device_is_paired_again() {
        let scratch = tempfile::tempdir().unwrap();
        let path = scratch.path().join(SETTINGS);
        let mut permissions = read_permissions_file(&path, "device-before").unwrap();
        permissions
            .accounts
            .insert("work".into(), "profile-a".into());
        write_permissions(&path, &permissions).unwrap();

        let mut loaded = read_permissions_file(&path, "device-before").unwrap();
        assert_eq!(
            loaded.accounts.get("work").map(String::as_str),
            Some("profile-a")
        );
        assert!(read_permissions_file(&path, "device-after")
            .unwrap()
            .accounts
            .is_empty());

        loaded.accounts.remove("work");
        write_permissions(&path, &loaded).unwrap();
        assert!(read_permissions_file(&path, "device-before")
            .unwrap()
            .accounts
            .is_empty());
    }

    #[test]
    fn combine_keeps_useful_local_work_when_hosted_drive_is_offline() {
        let selected = SelectedSources::parse(json!([
            "local",
            "drive-local:projects",
            "drive-hospedado:account"
        ]))
        .unwrap();
        let unavailable = public_search_result(&selected.drives[1], Err("source_unavailable"));
        let own = public_search_result(
            &selected.drives[0],
            Ok(json!({
                "schema_version": "v1alpha1", "status": "completed", "trace_id": "own-trace",
                "results": [{"title": "Own fixture", "reference": {"source_native_id": "own-document"}}],
            })),
        );
        let local = json!({"status": "ok", "argus_status": "completed", "total": 1, "parcial": false,
                           "resultados": [{"caminho": "/fixture/local.txt"}]});
        let response = combine(Some(Ok(local)), vec![own, unavailable]).unwrap();
        assert_eq!(response["total"], 2);
        assert_eq!(response["argus_status"], "partial");
        assert_eq!(response["fontes_drive"][0]["trace_id"], "own-trace");
        assert_eq!(
            response["fontes_drive"][1]["error"]["code"],
            "source_unavailable"
        );
        assert!(SelectedSources::parse(json!(["drive-local:a", "drive-local:a"])).is_err());
        assert!(SelectedSources::parse(json!(["drive-local:../accounts"])).is_err());
    }

    #[tokio::test]
    async fn bundled_cli_discovers_the_profile_under_seatbelt_and_rejects_a_stale_share() {
        let runtime = std::env::var_os("NEO_TEST_ARGUS_RUNTIME")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(RUNTIME_DIR));
        if !runtime.join("bundle-version").is_file() {
            eprintln!("Run npm run argus:bundle before the Seatbelt replay");
            return;
        }
        let runtime = runtime.canonicalize().unwrap();
        let scratch = tempfile::tempdir().unwrap();
        let profile = scratch.path().canonicalize().unwrap();
        let directory = profile.join("accounts");
        fs::DirBuilder::new()
            .mode(0o700)
            .create(&directory)
            .unwrap();
        fs::write(
            directory.join("connections.toml"),
            r#"
config_version = 1
[[connections]]
id = "fixture"
owner = "operator"
provider = "drive"
binding = { grant = "synthetic", method = "oauth" }
[[connections]]
id = "mail"
owner = "operator"
provider = "gmail-imap"
binding = { grant = "synthetic-mail", method = "app_password" }
"#,
        )
        .unwrap();
        let (_sender, cancel) = watch::channel(false);
        let mut command = sandbox_command(runtime.clone(), profile.clone(), false).unwrap();
        command.args(["sources", "--accounts-only", "--format", "json"]);
        let processo::Output::Json(0, bytes) =
            processo::execute(command, Instant::now() + TIMEOUT, cancel.clone(), || {}).await
        else {
            panic!("bundled account discovery failed under Seatbelt");
        };
        let catalog = decode_local_catalog(&bytes).unwrap();
        assert_eq!(catalog.len(), 1);
        assert_eq!(catalog[0].connection_id, "fixture");
        assert_eq!(catalog[0].state, "needs_reauth");
        assert!(catalog[0].profile_ref.is_some());
        let mut command = sandbox_command(runtime, profile, true).unwrap();
        command.args([
            "search",
            "--accounts-only",
            "--source",
            "fixture",
            "--profile-ref",
            "stale",
            "fixture",
        ]);
        assert!(
            matches!(processo::execute(command, Instant::now() + TIMEOUT, cancel, || {}).await,
                         processo::Output::Json(2, bytes) if bytes.is_empty())
        );
    }
}
