//! Consultas locais de versão, login e raiz Git para o esqueleto da Oficina.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::{Output, Stdio};
use std::time::Duration;
use tokio::process::Command;
use uuid::Uuid;

const PROBE_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Deserialize, Serialize)]
pub struct AgentProbe {
    provider: String,
    version: Option<String>,
    status: String,
}

async fn run(command: &mut Command) -> Option<Output> {
    tokio::time::timeout(
        PROBE_TIMEOUT,
        command.kill_on_drop(true).stdin(Stdio::null()).output(),
    )
    .await
    .ok()?
    .ok()
}

async fn is_git_root(path: &Path) -> bool {
    if !path.is_absolute() {
        return false;
    }
    let Ok(root) = tokio::fs::canonicalize(path).await else {
        return false;
    };
    let mut git = Command::new("/usr/bin/git");
    git.arg("-C")
        .arg(&root)
        .args(["rev-parse", "--show-toplevel"])
        .env_remove("GIT_DIR")
        .env_remove("GIT_WORK_TREE")
        .env_remove("GIT_COMMON_DIR");
    let Some(output) = run(&mut git).await.filter(|output| output.status.success()) else {
        return false;
    };
    let reported = String::from_utf8_lossy(&output.stdout);
    tokio::fs::canonicalize(reported.trim_end())
        .await
        .is_ok_and(|actual| actual == root)
}

#[derive(Serialize)]
pub struct HostProbe {
    agents: Vec<AgentProbe>,
    git_roots: Vec<PathBuf>,
}

#[tauri::command]
pub async fn crew_probe(repo_paths: Vec<PathBuf>) -> Result<HostProbe, String> {
    if repo_paths.len() > 250 {
        return Err("Quantidade de repositórios acima do limite da sondagem.".into());
    }

    let agent_checks = async {
        #[cfg(unix)]
        {
            let host = crate::services::crew::host().await?;
            let statuses = host.provider_status().await?;
            serde_json::from_value(statuses).map_err(|_| "A sondagem dos provedores falhou".to_owned())
        }
        #[cfg(not(unix))]
        Ok::<_, String>(Vec::new())
    };
    let git_checks = async {
        let mut git_roots = Vec::new();
        for path in repo_paths {
            if is_git_root(&path).await {
                git_roots.push(path);
            }
        }
        git_roots
    };
    let (agents, git_roots) = tokio::join!(agent_checks, git_checks);
    Ok(HostProbe {
        agents: agents?,
        git_roots,
    })
}

#[cfg(unix)]
#[tauri::command]
pub async fn crew_provider_settings(
    window: tauri::WebviewWindow,
    action: crew_host::providers::Action,
) -> Result<Value, String> {
    if window.label() != "main" {
        return Err("Abra as configurações na janela principal do Neo.".into());
    }
    crate::services::crew::host().await?.provider_action(action).await
}

#[cfg(not(unix))]
#[tauri::command]
pub async fn crew_provider_settings(_action: Value) -> Result<Value, String> {
    Err("Os provedores da Oficina estão disponíveis no macOS.".into())
}

#[tauri::command]
pub async fn crew_request(
    app: tauri::AppHandle,
    operation: String,
    room_id: Option<String>,
    task_id: Option<String>,
    body: Option<Value>,
) -> Result<Value, String> {
    #[cfg(unix)]
    if operation == "pick_workspace_folder" {
        use tauri_plugin_dialog::DialogExt;

        let chosen = tauri::async_runtime::spawn_blocking(move || app.dialog().file().blocking_pick_folder())
            .await.map_err(|_| "O seletor de pasta foi interrompido")?;
        let Some(folder) = chosen else { return Ok(Value::Null) };
        let path = folder.into_path().map_err(|_| "Escolha uma pasta local")?;
        let device = std::fs::read_to_string(crate::device_config_dir().join("device-id"))
            .map_err(|_| "O Desktop precisa estar pareado")?;
        let name = path.file_name().and_then(|item| item.to_str()).unwrap_or("Pasta").to_owned();
        let host = crate::services::crew::host().await?;
        let id = host.register_live_folder(path, device.trim().to_owned()).await?;
        return Ok(serde_json::json!({"id":id, "name":name}));
    }
    crew_api_request(operation, room_id, task_id, body).await
}

async fn crew_api_request(
    operation: String, room_id: Option<String>, task_id: Option<String>, body: Option<Value>,
) -> Result<Value, String> {
    if matches!(operation.as_str(), "bot_full_access" | "set_bot_full_access") {
        #[cfg(unix)]
        {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            let body = body.as_ref().ok_or("Permissão do bot ausente")?;
            let provider = body["provider"].as_str().ok_or("Agente inválido")?;
            let enabled = if operation == "set_bot_full_access" {
                Some(body["enabled"].as_bool().ok_or("Permissão do bot inválida")?)
            } else {
                None
            };
            let host = crate::services::crew::host().await?;
            return Ok(Value::Bool(host.bot_full_access(bot, provider, enabled).await?));
        }
        #[cfg(not(unix))]
        return Err("A execução local da Oficina requer macOS".into());
    }
    let send_chat = matches!(operation.as_str(), "send_chat" | "send_direct_conversation");
    let compact_history = operation == "room_history"
        && body.as_ref().and_then(|v| v["action"].as_str()) == Some("compact");
    let (method, route) = match operation.as_str() {
        "status" | "domains" | "rooms" | "agents" | "accounts" | "inbox" => ("GET", operation),
        "sync_rooms" => ("POST", "rooms/sync".into()),
        "create_room" => ("POST", "rooms".into()),
        "create_bot" => ("POST", "bots".into()),
        "edit_bot" | "bot_avatar" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            if operation == "edit_bot" {
                ("PATCH", format!("bots/{bot}"))
            } else {
                let file = body.as_ref().and_then(|value| value["file"].as_str())
                    .and_then(|value| Uuid::parse_str(value).ok()).ok_or("ID do arquivo inválido")?;
                ("GET", format!("bots/{bot}/avatar?file={file}"))
            }
        }
        "bot_model_options" => {
            let provider = body
                .as_ref()
                .and_then(|value| value["provider"].as_str())
                .filter(|value| matches!(*value, "neo" | "claude" | "codex"))
                .ok_or("Agente inválido")?;
            ("GET", format!("bots/model-options?provider={provider}"))
        }
        "bot_access_sources" => ("GET", "bots/access-sources".into()),
        "set_permission_profile" | "bot_workspace_access" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default()).map_err(|_| "ID do bot inválido")?;
            if operation == "set_permission_profile" {
                ("PATCH", format!("bots/{bot}/permission-profile"))
            } else {
                let room = Uuid::parse_str(room_id.as_deref().unwrap_or_default()).map_err(|_| "ID da sala inválido")?;
                ("GET", format!("bots/{bot}/workspace-access?room_id={room}"))
            }
        }
        "bot_capabilities" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            let room = room_id.as_deref().map(Uuid::parse_str).transpose()
                .map_err(|_| "ID da sala inválido")?;
            let query = room.map(|id| format!("?room_id={id}")).unwrap_or_default();
            ("GET", format!("bots/{bot}/capabilities{query}"))
        }
        "bot_skills" | "bot_skill_catalog" | "bot_skill_catalog_home" | "install_bot_skill" | "remove_bot_skill" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            let base = format!("bots/{bot}/skills");
            match operation.as_str() {
                "bot_skill_catalog_home" => ("GET", format!("{base}/catalog/home")),
                "bot_skill_catalog" => {
                    let body = body.as_ref().ok_or("Busca de skills ausente")?;
                    let query = body["query"].as_str().ok_or("Termo de busca ausente")?;
                    let page = body["page"].as_u64().filter(|page| *page > 0).ok_or("Página inválida")?;
                    ("GET", format!("{base}/catalog?q={}&page={page}", urlencoding::encode(query)))
                }
                "install_bot_skill" => ("POST", base),
                "remove_bot_skill" => {
                    let id = room_id.as_deref().filter(|id| {
                        id.len() == 64 && id.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
                    }).ok_or("ID da skill inválido")?;
                    ("DELETE", format!("{base}/{id}"))
                }
                _ => ("GET", base),
            }
        }
        "bot_routines" | "create_routine" | "bot_publications" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            match operation.as_str() {
                "create_routine" => ("POST", format!("bots/{bot}/routines")),
                "bot_publications" => ("GET", format!("bots/{bot}/publications")),
                _ => ("GET", format!("bots/{bot}/routines")),
            }
        }
        "edit_routine" | "delete_routine" | "routine_history" | "publish_bot" | "revoke_bot" => {
            let bot = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do bot inválido")?;
            let related = Uuid::parse_str(room_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da rotina ou da sala inválido")?;
            match operation.as_str() {
                "edit_routine" => ("PATCH", format!("bots/{bot}/routines/{related}")),
                "delete_routine" => ("DELETE", format!("bots/{bot}/routines/{related}")),
                "routine_history" => ("GET", format!("bots/{bot}/routines/{related}/history")),
                "publish_bot" => ("POST", format!("bots/{bot}/publications/{related}")),
                _ => ("DELETE", format!("bots/{bot}/publications/{related}")),
            }
        }
        "room_workspace" | "link_workspace" | "link_live_folder" | "edit_workspace_link" | "remove_workspace_link" => {
            let room = Uuid::parse_str(room_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da sala inválido")?;
            let base = format!("rooms/{room}/workspace");
            match operation.as_str() {
                "room_workspace" => ("GET", base),
                "link_workspace" => ("POST", format!("{base}/links")),
                "link_live_folder" => ("POST", format!("{base}/folders")),
                _ => {
                    let id = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                        .map_err(|_| "ID do recurso inválido")?;
                    let path = format!("{base}/links/{id}");
                    if operation == "edit_workspace_link" {
                        ("PATCH", path)
                    } else {
                        let revision = body.as_ref().and_then(|value| value["revision"].as_u64())
                            .filter(|revision| *revision > 0).ok_or("Revisão do vínculo inválida")?;
                        ("DELETE", format!("{path}?revision={revision}"))
                    }
                }
            }
        }
        "direct_chat" => ("POST", "direct/chat".into()),
        "direct_conversations" => ("GET", "direct/conversations".into()),
        "create_direct_conversation" => ("POST", "direct/conversations".into()),
        "rename_direct_conversation" | "direct_conversation_tasks" | "send_direct_conversation" => {
            let id = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da conversa direta inválido")?;
            let base = format!("direct/conversations/{id}");
            match operation.as_str() {
                "rename_direct_conversation" => ("PATCH", base),
                "direct_conversation_tasks" => ("GET", format!("{base}/tasks")),
                _ => ("POST", format!("{base}/chat")),
            }
        }
        "direct_tasks" => {
            let bot = body.as_ref().and_then(|value| value["bot"].as_str()).unwrap_or_default();
            let bot = Uuid::parse_str(bot).map_err(|_| "ID do bot inválido")?;
            ("GET", format!("direct/tasks?bot={bot}"))
        }
        "plan_phase" | "resume_details" => {
            let room = Uuid::parse_str(room_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da sala inválido")?;
            let params = body.as_ref().ok_or("Parâmetros ausentes")?;
            let safe = |key: &str, prefix: &str| -> Result<String, String> {
                let value = params[key].as_str().ok_or("Identificador ausente")?;
                if value.len() > 80 || !value.starts_with(prefix)
                    || !value.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-') {
                    return Err("Identificador inválido".into());
                }
                Ok(value.to_owned())
            };
            let route = if operation == "plan_phase" {
                let plan = safe("plan", "pln_")?;
                let phase = safe("phase", "F")?;
                format!("rooms/{room}/plans/{plan}/phases/{phase}")
            } else {
                let session = safe("session", "ses_")?;
                format!("rooms/{room}/sessions/{session}/resume")
            };
            ("GET", route)
        }
        "stage" | "stage_revise" | "stage_carta_approve" | "stage_approve" | "stage_cancel"
        | "stage_diff" | "stage_item" | "stage_step" | "stage_unblock" => {
            let stage = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da etapa inválido")?;
            match operation.as_str() {
                "stage" => ("GET", format!("stages/{stage}")),
                "stage_revise" => ("POST", format!("stages/{stage}/revisions")),
                "stage_carta_approve" => ("POST", format!("stages/{stage}/carta/approve")),
                "stage_approve" => ("POST", format!("stages/{stage}/approve")),
                "stage_cancel" => ("POST", format!("stages/{stage}/cancel")),
                "stage_step" => ("POST", format!("stages/{stage}/steps")),
                "stage_unblock" => ("POST", format!("stages/{stage}/unblock")),
                "stage_diff" => {
                    let params = body.as_ref().ok_or("Parâmetros ausentes")?;
                    let from = params["from"].as_u64().ok_or("Revisão inválida")?;
                    let to = params["to"].as_u64().ok_or("Revisão inválida")?;
                    ("GET", format!("stages/{stage}/diff?from={from}&to={to}"))
                }
                _ => {
                    let item = Uuid::parse_str(room_id.as_deref().unwrap_or_default())
                        .map_err(|_| "ID do item inválido")?;
                    ("PATCH", format!("stages/{stage}/items/{item}"))
                }
            }
        }
        "panel" | "tasks" | "propose" | "start_panel" | "send_chat" | "room_bots"
        | "room_settings" | "room_history" | "stages" | "create_stage" | "threads"
        | "create_thread" | "rename_thread" | "thread_notices" | "asides" | "promote_aside" => {
            let room = Uuid::parse_str(room_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da sala inválido")?;
            let base = format!("rooms/{room}");
            let param = |key: &str| -> Result<Option<Uuid>, String> {
                body.as_ref().and_then(|value| value[key].as_str())
                    .map(|value| Uuid::parse_str(value).map_err(|_| format!("Parâmetro inválido: {key}")))
                    .transpose()
            };
            match operation.as_str() {
                "tasks" | "stages" | "asides" => {
                    let mut query = Vec::new();
                    if operation == "tasks" {
                        if let Some(bot) = param("bot")? {
                            query.push(format!("bot={bot}"));
                        }
                    }
                    if let Some(thread) = param("thread_id")? {
                        query.push(format!("thread_id={thread}"));
                    }
                    let query = query.join("&");
                    let path = format!("{base}/{operation}");
                    ("GET", if query.is_empty() { path } else { format!("{path}?{query}") })
                }
                "threads" => ("GET", format!("{base}/threads")),
                "create_thread" => ("POST", format!("{base}/threads")),
                "rename_thread" | "thread_notices" => {
                    let thread = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                        .map_err(|_| "ID da conversa inválido")?;
                    let path = format!("{base}/threads/{thread}");
                    if operation == "rename_thread" { ("PATCH", path) }
                    else { ("GET", format!("{path}/notices")) }
                }
                "promote_aside" => {
                    let task = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                        .map_err(|_| "ID da dúvida inválido")?;
                    ("POST", format!("{base}/asides/{task}/promote"))
                }
                "create_stage" => ("POST", format!("{base}/stages")),
                "panel" => ("GET", format!("{base}/zion")),
                "start_panel" => ("POST", format!("{base}/panel")),
                "send_chat" => ("POST", format!("{base}/chat")),
                "room_bots" => ("PATCH", format!("{base}/bots")),
                "room_settings" => ("PATCH", format!("{base}/settings")),
                "room_history" => ("POST", format!("{base}/history")),
                _ => ("POST", format!("{base}/tasks")),
            }
        }
        "decide" => {
            let request = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID do pedido inválido")?;
            ("POST", format!("requests/{request}/decide"))
        }
        "planner_pending" => {
            let task = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da tarefa inválido")?;
            ("POST", format!("tasks/{task}/planner/pending"))
        }
        "task_details" | "task_details_zion" => {
            let task = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da tarefa inválido")?;
            let thread = body.as_ref().and_then(|value| value["thread_id"].as_str())
                .and_then(|value| Uuid::parse_str(value).ok()).ok_or("ID da conversa inválido")?;
            if operation == "task_details" {
                ("GET", format!("tasks/{task}/details?thread_id={thread}"))
            } else {
                ("POST", format!("tasks/{task}/details/zion"))
            }
        }
        "execution" | "preview" | "approve" | "stop" | "merge" | "quota_resume" |
        "review_workspace" | "planner_workspace" | "reread" => {
            let task = Uuid::parse_str(task_id.as_deref().unwrap_or_default())
                .map_err(|_| "ID da tarefa inválido")?;
            let method = if operation == "execution" {
                "GET"
            } else {
                "POST"
            };
            let endpoint = match operation.as_str() {
                "review_workspace" => "review-workspace",
                "planner_workspace" => "planner/workspace",
                _ => &operation,
            };
            (method, format!("tasks/{task}/{endpoint}"))
        }
        _ => return Err("Consulta desconhecida da Oficina".into()),
    };
    let path = format!("/api/v1/crew/{route}");
    if send_chat {
        return super::channels::core_json_request_with_timeout(method, &path, body, 150).await;
    }
    if compact_history {
        return super::channels::core_json_request_with_timeout(method, &path, body, 130).await;
    }
    if path.ends_with("/workspace/links") && method == "POST" {
        return super::channels::core_json_request_with_timeout(method, &path, body, 45).await;
    }
    super::channels::core_json_request(method, &path, body).await
}

#[tauri::command]
pub async fn crew_local_task(operation: String, assignment_id: String) -> Result<String, String> {
    #[cfg(unix)]
    {
        let id = Uuid::parse_str(&assignment_id).map_err(|_| "Atribuição inválida")?;
        let host = crate::services::crew::host().await?;
        tauri::async_runtime::spawn_blocking(move || host.local_artifact(id, &operation))
            .await
            .map_err(|_| "A ação local da Oficina foi interrompida".to_owned())?
    }
    #[cfg(not(unix))]
    {
        let _ = (operation, assignment_id);
        Err("A execução da Oficina nesta fase requer macOS".into())
    }
}

#[cfg(target_os = "macos")]
pub(crate) async fn notch_inbox() -> Result<Value, String> {
    super::channels::core_json_request("GET", "/api/v1/crew/inbox", None).await
}

#[cfg(target_os = "macos")]
pub(crate) async fn notch_decide(action: &str, payload: &Value) -> Result<(), String> {
    let id = payload["id"].as_str().ok_or("Pedido da Oficina ausente")?.to_owned();
    let revision = payload["revision"].as_u64().ok_or("Revisão da Oficina ausente")?;
    if action == "crew_approve" {
        crew_api_request("approve".into(), None, Some(id), Some(serde_json::json!({
            "revision":revision,"repo":payload["repo"],"fingerprint":payload["fingerprint"]
        }))).await?;
    } else {
        crew_api_request("decide".into(), None, Some(id), Some(serde_json::json!({
            "revision":revision,"decision":if action == "crew_allow" { "allow" } else { "deny" }
        }))).await?;
    }
    Ok(())
}
