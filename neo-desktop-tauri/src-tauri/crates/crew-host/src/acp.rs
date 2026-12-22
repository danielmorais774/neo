use crate::delegation::{CrewMcp, TOKEN_ENV};
use crate::paths::{Config, Reviewer};
use crate::requests::{Form, Requests, COMMANDS};
use crate::zion::{Zion, READER_TOKEN_ENV};
use agent_client_protocol::schema::ProtocolVersion;
use agent_client_protocol::v1::schema::{
    ContentBlock, InitializeRequest, PromptRequest, SessionId, TextContent,
};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, Lines};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};
use tokio::time::{sleep, timeout};

const RPC_TIMEOUT: Duration = Duration::from_secs(90);

pub enum Failure {
    Stopped,
    ExitedDuringRequest,
    Transport(String),
    AuthenticationRequired(&'static str),
}

type Result<T> = std::result::Result<T, Failure>;

fn transport(message: impl Into<String>) -> Failure {
    Failure::Transport(message.into())
}

fn authentication_required(error: &Value) -> bool {
    error["code"].as_i64() == Some(-32000)
        && error["message"].as_str().is_some_and(|message|
            message == "Authentication required" || message.starts_with("Authentication required:"))
}

fn quota_refusal(error: &Value) -> Option<String> {
    let data = &error["data"];
    // codex-acp uses ACP QuotaExceeded for plan and spending limits.
    // A generic HTTP 429 can also be a temporary rate limit.
    if error["code"].as_i64() == Some(-32003)
        || data["codexErrorInfo"].as_str() == Some("usageLimitExceeded")
        || data["code"].as_str() == Some("insufficient_quota")
    {
        return Some(data["resetsAt"].as_str().filter(|value| value.len() <= 40)
            .unwrap_or_default().to_owned());
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn distinguishes_required_login_from_a_generic_adapter_failure() {
        assert!(authentication_required(&json!({"code": -32000, "message": "Authentication required"})));
        assert!(!authentication_required(&json!({"code": -32000, "message": "Internal error"})));
    }

    #[test]
    fn codex_quota_refusal_is_distinct_from_temporary_rate_limiting() {
        let reset = "2026-12-17T22:23:00Z";
        assert_eq!(quota_refusal(&json!({"code": -32003, "data": {"resetsAt": reset}})),
                   Some(reset.into()));
        assert_eq!(quota_refusal(&json!({"code": -32003})), Some(String::new()));
        assert_eq!(quota_refusal(&json!({"code": -32603, "data": {"status": 429,
                                                               "code": "rate_limit_exceeded"}})), None);
    }
}

fn shell_path(path: &Path) -> String {
    format!("'{}'", path.to_string_lossy().replace('\'', "'\"'\"'"))
}

#[derive(Clone)]
struct CodexActivity {
    temp: PathBuf,
    prefix: String,
}

impl CodexActivity {
    fn message_phase(&self, event: &Value) -> Option<&'static str> {
        if event["sessionUpdate"] != "agent_message_chunk" {
            return None;
        }
        let id = event["messageId"].as_str().filter(|id| {
            !id.is_empty() && id.len() <= 100
                && id.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
        })?;
        let phase = std::fs::read_to_string(self.temp.join(format!("phase-{id}"))).ok()?;
        match phase.strip_prefix(&self.prefix)? {
            "commentary" => Some("commentary"),
            "final_answer" => Some("final_answer"),
            _ => None,
        }
    }
}

pub struct Adapter {
    child: Child,
    input: ChildStdin,
    output: Lines<BufReader<ChildStdout>>,
    next_id: u64,
    group: Option<i32>,
    session: Option<String>,
    options: Vec<Value>,
    model_unavailable: bool,
    quota_refusal: Option<String>,
    workspace: PathBuf,
    extra_writes: Vec<PathBuf>,
    read_only: bool,
    codex_activity: Option<CodexActivity>,
    panel: bool,
    full_access: bool,
    inspect_skills: bool,
    skill_commands: Vec<Value>,
    requests: Requests,
}

impl Adapter {
    pub fn spawn(
        config: &Config,
        home: &Path,
        work: &Path,
        tmp: &Path,
        domain: &str,
        review: Option<(&Reviewer<'_>, &Path)>,
        requests: Requests,
        crew_mcp: Option<&CrewMcp>,
        zion_reader: Option<&Zion>,
        isolated_home: Option<&Path>,
    ) -> Result<Self> {
        if review.is_none() {
            config.validate_claude().map_err(transport)?;
        }
        if !config.node.is_absolute() || !config.node.is_file() {
            return Err(transport("Node.js não encontrado no caminho configurado"));
        }
        let mut command = std::process::Command::new(&config.node);
        let node_dir = config
            .node
            .parent()
            .ok_or_else(|| transport("Pasta do Node ausente"))?;
        let user = home
            .file_name()
            .ok_or_else(|| transport("Conta local indisponível"))?;
        command
            .env_clear()
            .env("HOME", home)
            .env(
                "PATH",
                format!("{}:/usr/bin:/bin:/usr/sbin:/sbin", node_dir.display()),
            )
            .env("USER", user)
            .env("LOGNAME", user)
            .env("SHELL", "/bin/sh")
            .env("TMPDIR", format!("{}/", tmp.display()))
            .env("ZION_DOMAIN", domain)
            .env("GIT_CONFIG_GLOBAL", "/dev/null")
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_TERMINAL_PROMPT", "0")
            .current_dir(work)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .process_group(0);
        let read_only = review.is_some();
        let mut codex_activity = None;
        if let Some(mcp) = crew_mcp {
            command.env(TOKEN_ENV, mcp.token());
        }
        if let Some(zion) = zion_reader {
            command.env(READER_TOKEN_ENV, zion.reader_token());
        }
        if let Some((reviewer, profile)) = review {
            command
                .arg(&reviewer.runtime.adapter)
                .env(&reviewer.profile_env, profile)
                .env(&reviewer.policy.binary_env, &reviewer.runtime.binary);
            if reviewer.policy.agent == "codex" {
                let proxy = tmp.join("codex-output");
                crate::write_private(&tmp.join("codex-output.mjs"), include_bytes!("codex-output.mjs"))
                    .map_err(transport)?;
                crate::write_private(&proxy, b"#!/bin/sh\nexec \"$NEO_CODEX_NODE\" \"${0}.mjs\" \"$@\"\n")
                    .map_err(transport)?;
                std::fs::set_permissions(&proxy, std::fs::Permissions::from_mode(0o700))
                    .map_err(|_| transport("Não foi possível preparar a captura de saída do Codex"))?;
                let prefix = format!("neo-output:{}\n", uuid::Uuid::new_v4());
                command
                    .env(&reviewer.policy.binary_env, proxy)
                    .env("NEO_CODEX_NODE", &config.node)
                    .env("NEO_CODEX_BINARY", &reviewer.runtime.binary)
                    .env("NEO_CODEX_OUTPUT_PREFIX", &prefix);
                codex_activity = Some(CodexActivity { temp: tmp.to_owned(), prefix });
            }
            if let Some(isolated_home) = isolated_home {
                command.env("HOME", isolated_home);
            }
        } else {
            command
                .arg(&config.adapter)
                .env("CLAUDE_CONFIG_DIR", &config.profile)
                .env("CLAUDE_CODE_EXECUTABLE", &config.claude)
                .env("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
                .env("DISABLE_AUTOUPDATER", "1")
                .env("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "1");
        }
        let mut child = Command::from(command)
            .kill_on_drop(true)
            .spawn()
            .map_err(|_| transport("Não foi possível iniciar o adaptador ACP"))?;
        let group = child.id().map(|pid| pid as i32);
        let input = child
            .stdin
            .take()
            .ok_or_else(|| transport("Entrada ACP indisponível"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| transport("Saída ACP indisponível"))?;
        Ok(Self {
            child,
            input,
            output: BufReader::new(stdout).lines(),
            next_id: 0,
            group,
            session: None,
            options: Vec::new(),
            model_unavailable: false,
            quota_refusal: None,
            workspace: work.to_path_buf(),
            extra_writes: Vec::new(),
            read_only,
            codex_activity,
            panel: false,
            full_access: false,
            inspect_skills: false,
            skill_commands: Vec::new(),
            requests,
        })
    }

    async fn send(&mut self, data: Value) -> Result<()> {
        let mut buf = serde_json::to_vec(&data).map_err(|_| transport("Mensagem ACP inválida"))?;
        buf.push(b'\n');
        timeout(Duration::from_secs(5), self.input.write_all(&buf))
            .await
            .map_err(|_| transport("Prazo de escrita ACP excedido"))?
            .map_err(|_| transport("Conexão ACP interrompida"))
    }

    async fn response(
        &mut self,
        id: u64,
        stop: &AtomicBool,
        mut update: impl FnMut(Option<&Value>) -> Result<()> + Send,
    ) -> Result<Value> {
        let mut calls = HashMap::new();
        loop {
            if stop.load(Ordering::Acquire) {
                return Err(Failure::Stopped);
            }
            let line = tokio::select! {
                line = self.output.next_line() => line.map_err(|_| transport("Saída ACP inválida"))?,
                _ = sleep(Duration::from_millis(80)) => {
                    update(None)?;
                    continue;
                },
            };
            let line = line.ok_or_else(|| transport("O adaptador encerrou sem resposta"))?;
            if line.len() > 1024 * 1024 {
                return Err(transport("Mensagem ACP excedeu o limite"));
            }
            let msg: Value =
                serde_json::from_str(&line).map_err(|_| transport("Resposta ACP inválida"))?;
            if let Some(method) = msg["method"].as_str() {
                if method == "session/update"
                    && msg["params"]["sessionId"].as_str() == self.session.as_deref()
                {
                    let event = &msg["params"]["update"];
                    if self.inspect_skills && event["sessionUpdate"] == "available_commands_update" {
                        if let Some(commands) = event["availableCommands"].as_array() {
                            self.skill_commands.clone_from(commands);
                        }
                    }
                    if event["sessionUpdate"] == "tool_call" && calls.len() < 1024 {
                        if let (Some(id), Some(name), Some(kind)) = (
                            event["toolCallId"].as_str(),
                            event["name"].as_str(),
                            event["kind"].as_str(),
                        ) {
                            calls.insert(id.to_owned(), (name.to_owned(), kind.to_owned()));
                        }
                    }
                    update(Some(event))?;
                }
                if matches!(method, "quota/status_update" | "_quota/status_update") {
                    self.store_quota(&msg["params"]);
                }
                if let Some(request_id) = msg.get("id") {
                    let params = &msg["params"];
                    let active = self.session.is_some()
                        && self.session.as_deref() == params["sessionId"].as_str();
                    let result = match method {
                        "session/request_permission" => {
                            let call = &params["toolCall"];
                            let cached = call["toolCallId"].as_str().and_then(|id| calls.get(id));
                            let allow = active && self.permission(params, cached, stop).await?;
                            let kind = if allow { "allow_once" } else { "reject_once" };
                            let option = params["options"]
                                .as_array()
                                .into_iter()
                                .flatten()
                                .find(|option| option["kind"] == kind)
                                .and_then(|option| option["optionId"].as_str());
                            let outcome = match option {
                                Some(option) => json!({"outcome":"selected","optionId":option}),
                                None => json!({"outcome":"cancelled"}),
                            };
                            json!({"jsonrpc":"2.0","id":request_id,"result":{"outcome":outcome}})
                        }
                        "elicitation/create" => {
                            let answer = if active {
                                self.elicit(params, stop).await?
                            } else {
                                None
                            };
                            let result = match answer {
                                Some(content) => json!({"action":"accept","content":content}),
                                None => json!({"action":"decline"}),
                            };
                            json!({"jsonrpc":"2.0","id":request_id,"result":result})
                        }
                        _ => {
                            json!({"jsonrpc":"2.0","id":request_id,"error":{"code":-32601,"message":"Tool not available"}})
                        }
                    };
                    self.send(result).await?;
                }
            } else if msg["id"] == id {
                let error = &msg["error"];
                if authentication_required(error) {
                    return Err(Failure::AuthenticationRequired(if self.codex_activity.is_some() { "Codex" } else { "Claude" }));
                }
                self.quota_refusal = quota_refusal(error);
                let detail = &error["data"];
                self.model_unavailable = ["status", "status_code", "httpStatus"]
                    .iter()
                    .filter_map(|field| detail[*field].as_u64())
                    .any(|status| matches!(status, 402 | 404 | 408 | 429 | 500 | 502 | 503 | 504))
                    || matches!(
                        detail["code"].as_str(),
                        Some("model_not_found" | "insufficient_quota" | "rate_limit_exceeded")
                    );
                return msg.get("result").cloned().ok_or_else(|| {
                    if self.quota_refusal.is_some() {
                        transport("A cota de uso da conta acabou")
                    } else if detail["code"].as_str() == Some("rate_limit_exceeded") {
                        transport("O provedor limitou a frequência de pedidos. Tente novamente em instantes.")
                    } else {
                        transport("O adaptador recusou a operação ACP")
                    }
                });
            }
        }
    }

    pub(super) async fn decision(
        &mut self,
        kind: &str,
        message: &str,
        fields: Value,
        stop: &AtomicBool,
    ) -> Result<Option<Value>> {
        let request = self
            .requests
            .open(kind, message, fields)
            .map_err(transport)?;
        let deadline = tokio::time::Instant::now() + self.requests.window;
        loop {
            if stop.load(Ordering::Acquire) {
                return Err(Failure::Stopped);
            }
            if self
                .child
                .try_wait()
                .map_err(|_| transport("O estado do adaptador ficou indisponível"))?
                .is_some()
            {
                return Err(Failure::ExitedDuringRequest);
            }
            if tokio::time::Instant::now() >= deadline {
                return Ok(None);
            }
            if let Some(answer) = request.read() {
                return Ok(Some(answer));
            }
            sleep(Duration::from_millis(80)).await;
        }
    }

    async fn permission(
        &mut self,
        params: &Value,
        cached: Option<&(String, String)>,
        stop: &AtomicBool,
    ) -> Result<bool> {
        if self.full_access {
            return Ok(true);
        }
        if self.read_only || self.panel {
            return Ok(false);
        }
        let call = &params["toolCall"];
        // AIR permission requests refer to the preceding tool_call for name and kind.
        let name = call["name"]
            .as_str()
            .or_else(|| cached.map(|(name, _)| name.as_str()));
        let kind = call["kind"]
            .as_str()
            .or_else(|| cached.map(|(_, kind)| kind.as_str()));
        let input = &call["rawInput"];
        if matches!(name, Some("Edit" | "Write"))
            && kind == Some("edit")
            && input["file_path"]
                .as_str()
                .is_some_and(|file| std::iter::once(&self.workspace).chain(&self.extra_writes)
                    .any(|root| crate::paths::editable(root, Path::new(file))))
        {
            return Ok(true);
        }
        let Some(command) = input["command"]
            .as_str()
            .filter(|cmd| COMMANDS.lines().any(|allowed| allowed == *cmd))
        else {
            return Ok(false);
        };
        if name != Some("Bash")
            || input["dangerouslyDisableSandbox"] == true
            || input["run_in_background"] == true
            || !params["options"]
                .as_array()
                .is_some_and(|options| options.iter().any(|option| option["kind"] == "allow_once"))
        {
            return Ok(false);
        }
        let answer = self
            .decision("permission", command, json!([]), stop)
            .await?;
        Ok(answer.is_some_and(|value| value["decision"] == "allow"))
    }

    async fn elicit(&mut self, params: &Value, stop: &AtomicBool) -> Result<Option<Value>> {
        let Some(form) = Form::parse(params) else {
            return Ok(None);
        };
        let message: String = params["message"]
            .as_str()
            .unwrap_or("Pergunta do agente")
            .chars()
            .take(600)
            .collect();
        let answer = self
            .decision("question", &message, form.describe(), stop)
            .await?;
        Ok(answer
            .filter(|value| value["decision"] == "allow")
            .and_then(|value| form.fill(&value["values"])))
    }

    fn store_quota(&self, snapshot: &Value) {
        let Some(pools) = snapshot["pools"].as_array() else {
            return;
        };
        let meters: Vec<Value> = pools.iter().take(32).flat_map(|pool| {
            pool["meters"].as_array().into_iter().flatten().take(16).filter_map(|meter| {
                let used = meter["usedPercent"].as_f64()?;
                if !used.is_finite() || !(0.0..=100.0).contains(&used) {
                    return None;
                }
                Some(json!({"used_pct":used,"resets_at":meter["resetsAt"].as_str().filter(|s| s.len() <= 40)}))
            })
        }).collect();
        let path = self.requests.journal.join("quota.json");
        let draft = self
            .requests
            .journal
            .join(format!("quota-{}.tmp", uuid::Uuid::new_v4()));
        let sampled = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        if let Ok(body) = serde_json::to_vec(&json!({"meters":meters,"epoch":sampled})) {
            if crate::write_private(&draft, &body).is_ok() {
                let _ = std::fs::rename(draft, path);
            }
        }
    }

    pub async fn quota(&mut self, stop: &AtomicBool) {
        if let Ok(snapshot) = self.rpc("quota/status", json!({}), stop).await {
            self.store_quota(&snapshot);
        }
    }

    async fn rpc_with_updates(
        &mut self,
        method: &str,
        params: Value,
        stop: &AtomicBool,
        update: impl FnMut(Option<&Value>) -> Result<()> + Send,
    ) -> Result<Value> {
        self.model_unavailable = false;
        self.quota_refusal = None;
        self.next_id += 1;
        let id = self.next_id;
        self.send(json!({"jsonrpc":"2.0","id":id,"method":method,"params":params}))
            .await?;
        let wait = if method == "session/prompt" {
            RPC_TIMEOUT + self.requests.window
        } else {
            RPC_TIMEOUT
        };
        timeout(wait, self.response(id, stop, update))
            .await
            .map_err(|_| transport("O adaptador não respondeu no prazo"))?
    }

    async fn rpc(&mut self, method: &str, params: Value, stop: &AtomicBool) -> Result<Value> {
        self.rpc_with_updates(method, params, stop, |_| Ok(()))
            .await
    }

    pub(super) async fn initialize(&mut self, writer_guard: bool, stop: &AtomicBool) -> Result<()> {
        let mut init = serde_json::to_value(InitializeRequest::new(ProtocolVersion::V1))
            .map_err(|_| transport("Inicialização ACP inválida"))?;
        init["clientCapabilities"]["elicitation"] = json!({"form":{}});
        init["clientCapabilities"]["plan"] = json!({});
        init["clientCapabilities"]["_meta"] = json!({"terminal_output_delta":true});
        if writer_guard || self.inspect_skills {
            let capabilities = if writer_guard { vec!["sessionWriterGuard"] } else { Vec::new() };
            init["clientCapabilities"]["_meta"]["jetbrains"] =
                json!({"air":{"version":1,"capabilities":capabilities}});
        }
        let ack = self.rpc("initialize", init, stop).await?;
        if ack["protocolVersion"] != 1 {
            return Err(transport("O adaptador não confirmou ACP v1"));
        }
        Ok(())
    }

    async fn create_session(&mut self, params: Value, stop: &AtomicBool) -> Result<String> {
        self.initialize(false, stop).await?;
        let result = self.rpc("session/new", params, stop).await?;
        let session = result["sessionId"]
            .as_str()
            .ok_or_else(|| transport("Sessão ACP ausente"))?
            .to_owned();
        self.session = Some(session.clone());
        if self.inspect_skills {
            if let Some(commands) = result["availableCommands"].as_array() {
                self.skill_commands.clone_from(commands);
            }
        }
        self.options = result["configOptions"]
            .as_array()
            .cloned()
            .unwrap_or_default();
        Ok(session)
    }

    pub async fn review_session(
        &mut self,
        work: &Path,
        servers: Vec<Value>,
        mode: &str,
        stop: &AtomicBool,
    ) -> Result<String> {
        let session = self
            .create_session(json!({"cwd":work,"mcpServers":servers}), stop)
            .await?;
        self.set_mode(&session, mode, stop).await?;
        Ok(session)
    }

    pub(super) fn inspect_skills(&mut self) {
        self.inspect_skills = true;
    }

    pub(super) async fn announced_skills(&mut self, stop: &AtomicBool) -> Vec<String> {
        // Claude announces commands after session/new and can add skill metadata in a later update.
        let _ = timeout(Duration::from_millis(1600), self.response(u64::MAX, stop, |_| Ok(()))).await;
        let mut names: Vec<_> = self.skill_commands.iter().filter_map(|command| {
            let name = command["name"].as_str()?;
            let air = &command["_meta"]["jetbrains"]["air"];
            if air["kind"] != "skill" && !air["skillPath"].is_string()
                && !name.starts_with('$') && name != crate::panel_skills::CLAUDE_SKILL
            {
                return None;
            }
            let name = name.trim_start_matches('$');
            (!name.is_empty() && name.len() <= 120 && !name.chars().any(char::is_control))
                .then(|| name.to_owned())
        }).collect();
        names.sort_unstable();
        names.dedup();
        names.truncate(100);
        names
    }

    pub async fn panel_turn(
        &mut self,
        guard: &Path,
        servers: Vec<Value>,
        codex_mode: Option<&str>,
        zion_plugin: Option<&Path>,
        catalog: Option<&crate::panel_skills::CatalogProfile>,
        existing: Option<&str>,
        full_access: bool,
        read_roots: Option<&[PathBuf]>,
        checkpoint_binding: Option<&Path>,
        stop: &AtomicBool,
    ) -> Result<String> {
        self.panel = true;
        self.full_access = full_access;
        let work = &self.workspace;
        let (params, mode, resume_method) = if let Some(mode) = codex_mode {
            let mode = if full_access { "agent-full-access" } else { mode };
            (json!({"cwd":work,"mcpServers":servers}), mode, "session/load")
        } else {
            let mut hook = format!("/usr/bin/python3 {} {} --readonly", shell_path(guard), shell_path(work));
            let mut tools = vec!["Read", "Glob", "Grep", "AskUserQuestion"];
            let mut reads: Vec<String> = tools.iter().map(|tool| (*tool).to_owned()).collect();
            if servers.iter().any(|server| server["name"] == "zion") {
                reads.extend(crate::panel_skills::ZION_TOOLS.map(|name| format!("mcp__zion__{name}")));
                if let Some(path) = checkpoint_binding {
                    reads.push("mcp__zion__session_checkpoint".into());
                    hook.push_str(" --checkpoint-binding ");
                    hook.push_str(&shell_path(path));
                }
            }
            if servers.iter().any(|server| server["name"] == "neo-crew") {
                reads.extend(["mcp__neo-crew__crew_folder_list".into(), "mcp__neo-crew__crew_folder_read".into()]);
            }
            let mut plugins = Vec::new();
            if zion_plugin.is_some() || catalog.is_some() {
                tools.push("Skill");
            }
            if let Some(path) = zion_plugin {
                reads.push(format!("Skill({})", crate::panel_skills::CLAUDE_SKILL));
                plugins.push(json!({"type":"local","path":path}));
            }
            if let Some(catalog) = catalog {
                plugins.push(json!({"type":"local","path":catalog.path()}));
                reads.extend(catalog.allowed.iter().map(|name| format!("Skill({name})")));
                hook.push(' ');
                hook.push_str(&shell_path(&catalog.path().join("allowed-skills")));
            }
            for root in read_roots.into_iter().flatten() {
                hook.push_str(" --read-root ");
                hook.push_str(&shell_path(root));
            }
            let mut options = json!({"settingSources":[],"strictMcpConfig":true,"plugins":plugins,"allowedTools":reads});
            let mode = if full_access {
                options["tools"] = json!({"type":"preset","preset":"claude_code"});
                options["allowDangerouslySkipPermissions"] = json!(true);
                options["settings"] = json!({"sandbox":{"enabled":false}});
                if read_roots.is_some() {
                    options["settings"]["hooks"] = json!({"PreToolUse":[{
                        "matcher":"Read|Glob|Grep|Edit|Write",
                        "hooks":[{"type":"command","command":hook}]
                    }]});
                }
                "bypassPermissions"
            } else {
                options["tools"] = json!(tools);
                options["settings"] = json!({
                    "disableSkillShellExecution":true,"permissions":{"deny":["Bash","PowerShell"]},
                    "hooks":{"PreToolUse":[{"hooks":[{"type":"command","command":hook}]}]}
                });
                options["sandbox"] = json!({"enabled":true,"failIfUnavailable":true,
                    "allowUnsandboxedCommands":false,"filesystem":{"denyWrite":[work]}});
                "default"
            };
            (json!({"cwd":work,"mcpServers":servers,"_meta":{"claudeCode":{"options":options}}}), mode, "session/resume")
        };
        let session = if let Some(existing) = existing {
            self.load_session(resume_method, existing, params, stop).await?
        } else {
            self.create_session(params, stop).await?
        };
        self.set_mode(&session, mode, stop).await?;
        Ok(session)
    }

    pub fn process_group(&self) -> Option<i32> {
        self.group
    }

    pub async fn new_session(
        &mut self,
        work: &Path,
        profile: &Path,
        guard: &Path,
        binding: &Path,
        servers: Vec<Value>,
        stop: &AtomicBool,
    ) -> Result<String> {
        self.claude_session_scoped(work, profile, guard, binding, servers, None, None, &[], stop)
            .await
    }

    pub async fn new_session_with_roots(
        &mut self, work: &Path, profile: &Path, guard: &Path, binding: &Path, servers: Vec<Value>,
        read_roots: Option<&[PathBuf]>, extra_writes: &[PathBuf], stop: &AtomicBool,
    ) -> Result<String> {
        self.claude_session_scoped(work, profile, guard, binding, servers, None, read_roots, extra_writes, stop).await
    }

    pub async fn claude_session(
        &mut self,
        work: &Path,
        profile: &Path,
        guard: &Path,
        binding: &Path,
        servers: Vec<Value>,
        existing: Option<&str>,
        stop: &AtomicBool,
    ) -> Result<String> {
        self.claude_session_scoped(work, profile, guard, binding, servers, existing, None, &[], stop).await
    }

    async fn claude_session_scoped(
        &mut self, work: &Path, profile: &Path, guard: &Path, binding: &Path, servers: Vec<Value>,
        existing: Option<&str>, read_roots: Option<&[PathBuf]>, extra_writes: &[PathBuf], stop: &AtomicBool,
    ) -> Result<String> {
        self.extra_writes = extra_writes.to_vec();
        let mut hook = format!(
            "/usr/bin/python3 {} {} {} {}",
            shell_path(guard),
            shell_path(work),
            shell_path(binding),
            shell_path(&self.requests.journal.join("review_commands"))
        );
        if let Some(roots) = read_roots {
            for root in std::iter::once(work).chain(roots.iter().chain(extra_writes).map(PathBuf::as_path)) {
                hook.push_str(" --read-root ");
                hook.push_str(&shell_path(root));
            }
            for root in std::iter::once(work).chain(extra_writes.iter().map(PathBuf::as_path)) {
                hook.push_str(" --write-root ");
                hook.push_str(&shell_path(root));
            }
        }
        let mut allowed = Vec::new();
        if servers.iter().any(|mcp| mcp["name"] == "zion") {
            allowed.extend(["mcp__zion__domain_list", "mcp__zion__memory_search",
                "mcp__zion__record_get", "mcp__zion__session_checkpoint"]);
        }
        if servers.iter().any(|mcp| mcp["name"] == "neo-crew") {
            allowed.extend(["mcp__neo-crew__crew_assign", "mcp__neo-crew__crew_result",
                "mcp__neo-crew__crew_history"]);
        }
        let mut deny_write = vec![profile, guard, binding];
        deny_write.extend(read_roots.into_iter().flatten().map(PathBuf::as_path));
        let allow_write: Vec<_> = std::iter::once(work).chain(extra_writes.iter().map(PathBuf::as_path)).collect();
        let additional: Vec<_> = read_roots.unwrap_or_default().iter().chain(extra_writes).collect();
        let params = json!({
            "additionalDirectories": additional,
            "cwd": work, "mcpServers": servers, "_meta": {"claudeCode":{"options":{
                "tools":["Read","Write","Edit","Glob","Grep","Bash","AskUserQuestion"], "settingSources": [],
                "strictMcpConfig":true, "plugins":[],
                "allowedTools":allowed,
                "settings":{"permissions":{"ask":["Bash"]},"hooks":{"PreToolUse":[{"hooks":[{"type":"command","command":hook}]}]}},
                "sandbox":{"enabled":true,"failIfUnavailable":true,"allowUnsandboxedCommands":false,
                    "autoAllowBashIfSandboxed":false,
                    "filesystem":{"allowWrite":allow_write,"denyWrite":deny_write}}
            }}}
        });
        let session = if let Some(existing) = existing {
            self.load_session("session/resume", existing, params, stop)
                .await?
        } else {
            self.create_session(params, stop).await?
        };
        self.set_mode(&session, "default", stop).await?;
        Ok(session)
    }

    pub async fn load_session(
        &mut self,
        method: &str,
        session: &str,
        mut params: Value,
        stop: &AtomicBool,
    ) -> Result<String> {
        self.initialize(method == "session/resume", stop).await?;
        params["sessionId"] = json!(session);
        self.session = Some(session.to_owned());
        let result = self.rpc(method, params, stop).await?;
        if !result["sessionId"].is_null() && result["sessionId"] != session {
            return Err(transport(
                "O adaptador devolveu outro ID ao retomar a sessão",
            ));
        }
        self.merge_options(&result);
        Ok(session.to_owned())
    }

    pub async fn set_mode(&mut self, session: &str, mode: &str, stop: &AtomicBool) -> Result<()> {
        let options = self
            .rpc(
                "session/set_config_option",
                json!({
                    "sessionId":session,"configId":"mode","value":mode
                }),
                stop,
            )
            .await?;
        if !options["configOptions"].as_array().is_some_and(|choices| {
            choices
                .iter()
                .any(|choice| choice["id"] == "mode" && choice["currentValue"] == mode)
        }) {
            return Err(transport(
                "O adaptador não confirmou o perfil de permissão exigido",
            ));
        }
        self.merge_options(&options);
        Ok(())
    }

    fn merge_options(&mut self, response: &Value) {
        for option in response["configOptions"].as_array().into_iter().flatten() {
            self.options.retain(|old| old["id"] != option["id"]);
            self.options.push(option.clone());
        }
    }

    fn model_option(&self, effort: bool) -> Option<&Value> {
        self.options.iter().find(|item| {
            if effort {
                item["category"] == "thought_level"
                    || matches!(
                        item["id"].as_str(),
                        Some("thought_level" | "reasoning_effort" | "effort")
                    )
            } else {
                item["category"] == "model" || item["id"] == "model"
            }
        })
    }

    pub fn current_model_option(&self, effort: bool) -> Option<&str> {
        self.model_option(effort)?.get("currentValue")?.as_str()
    }

    pub fn model_unavailable(&self) -> bool {
        self.model_unavailable
    }

    pub fn take_quota_refusal(&mut self) -> Option<String> {
        self.quota_refusal.take()
    }

    pub fn model_options(&self, effort: bool) -> Vec<Value> {
        self.model_option(effort)
            .and_then(|option| option["options"].as_array())
            .into_iter()
            .flatten()
            .flat_map(|entry| {
                entry["options"]
                    .as_array()
                    .map_or_else(|| vec![entry], |group| group.iter().collect())
            })
            .filter_map(|entry| {
                let value = entry["value"].as_str()?;
                let label = entry["name"].as_str().unwrap_or(value);
                Some(json!({"value":value,"label":label}))
            })
            .collect()
    }

    pub async fn choose_model_option(
        &mut self,
        session: &str,
        value: &str,
        effort: bool,
        stop: &AtomicBool,
    ) -> Result<()> {
        let id = self
            .model_option(effort)
            .and_then(|option| option["id"].as_str())
            .ok_or_else(|| transport("O adaptador não oferece este ajuste de modelo"))?
            .to_owned();
        if !self
            .model_options(effort)
            .iter()
            .any(|option| option["value"] == value)
        {
            return Err(transport(
                "A opção de modelo não está disponível no adaptador",
            ));
        }
        if self.current_model_option(effort) == Some(value) {
            return Ok(());
        }
        let reply = self
            .rpc(
                "session/set_config_option",
                json!({
                    "sessionId":session, "configId":id, "value":value,
                }),
                stop,
            )
            .await?;
        if !reply["configOptions"].as_array().is_some_and(|options| {
            options
                .iter()
                .any(|option| option["id"] == id && option["currentValue"] == value)
        }) {
            return Err(transport("O adaptador não confirmou a opção selecionada"));
        }
        self.merge_options(&reply);
        Ok(())
    }

    pub async fn prompt(
        &mut self,
        session: &str,
        prompt: String,
        stop: &AtomicBool,
        mut activity: super::activity::Journal<'_>,
        mut update: impl FnMut(&Value) -> Result<()> + Send,
    ) -> Result<Value> {
        let request = PromptRequest::new(
            SessionId::new(session.to_owned()),
            vec![ContentBlock::Text(TextContent::new(prompt))],
        );
        let params = serde_json::to_value(request).map_err(|_| transport("Prompt ACP inválido"))?;
        let codex_activity = self.codex_activity.clone();
        let prefix = codex_activity.as_ref().map(|activity| activity.prefix.as_str());
        let result = self.rpc_with_updates("session/prompt", params, stop, |event| {
            if let Some(event) = event {
                let phase = codex_activity.as_ref().and_then(|codex| codex.message_phase(event));
                activity.observe(event, prefix, phase);
                if phase != Some("commentary") {
                    update(event)?;
                }
            }
            activity.flush(false)
        }).await;
        let saved = activity.flush(true);
        let result = result?;
        saved?;
        Ok(result)
    }

    pub async fn terminate(&mut self) -> bool {
        let Some(group) = self.group else {
            return false;
        };
        // The adapter was started in its own process group.
        let _ = unsafe { libc::kill(-group, libc::SIGKILL) };
        if timeout(Duration::from_secs(4), self.child.wait())
            .await
            .is_err()
        {
            return false;
        }
        for _ in 0..40 {
            if unsafe { libc::kill(-group, 0) } == -1
                && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
            {
                self.group = None;
                return true;
            }
            sleep(Duration::from_millis(50)).await;
        }
        false
    }
}

impl Drop for Adapter {
    fn drop(&mut self) {
        if let Some(group) = self.group {
            let _ = unsafe { libc::kill(-group, libc::SIGKILL) };
        }
    }
}
