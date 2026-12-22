use agent_client_protocol::schema::ProtocolVersion;
use agent_client_protocol::v1::schema::{
    CancelNotification, ContentBlock, InitializeRequest, PromptRequest, SessionId, TextContent,
};
use serde_json::{Value, json};
use std::env;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::process::CommandExt;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::thread;
use std::time::{Duration, Instant};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const TIMEOUT: Duration = Duration::from_secs(80);

fn emit(value: Value) {
    println!("{value}");
}

struct Agent {
    child: Option<Child>,
    input: ChildStdin,
    incoming: Receiver<Value>,
    seq: u64,
    text: String,
    chunks: usize,
    quota: usize,
    permissions: usize,
    tool_calls: usize,
    tool_failures: usize,
    deny_after: Duration,
    allow_once: bool,
    active_session: String,
    active_tool: String,
}

impl Agent {
    fn start(launcher: &str, deny_after: Duration, allow_once: bool) -> Result<Self> {
        let mut child = Command::new(launcher)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()?;
        let input = child.stdin.take().unwrap();
        let output = BufReader::new(child.stdout.take().unwrap());
        let (tx, incoming) = channel();
        thread::spawn(move || {
            for line in output.lines().map_while(std::result::Result::ok) {
                if let Ok(message) = serde_json::from_str(&line)
                    && tx.send(message).is_err()
                {
                    break;
                }
            }
        });
        Ok(Self {
            child: Some(child),
            input,
            incoming,
            seq: 0,
            text: String::new(),
            chunks: 0,
            quota: 0,
            permissions: 0,
            tool_calls: 0,
            tool_failures: 0,
            deny_after,
            allow_once,
            active_session: String::new(),
            active_tool: String::new(),
        })
    }

    fn send(&mut self, value: Value) -> Result<()> {
        writeln!(self.input, "{value}")?;
        Ok(())
    }

    fn rpc(&mut self, method: &str, params: Value, cancel: Option<&SessionId>) -> Result<Value> {
        self.seq += 1;
        let id = self.seq;
        self.text.clear();
        self.chunks = 0;
        self.quota = 0;
        self.permissions = 0;
        self.tool_calls = 0;
        self.tool_failures = 0;
        self.send(json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}))?;
        let start = Instant::now();
        let deadline = start + TIMEOUT;
        let mut cancelled = false;
        while let Some(left) = deadline.checked_duration_since(Instant::now()) {
            let message = self.incoming.recv_timeout(left).map_err(|reason| {
                if method == "session/prompt" {
                    emit(json!({"rpc":method,"transport":reason.to_string(),"outcome":"unknown"}));
                }
                format!("{method}: {reason}")
            })?;
            if message.get("method").is_none() && message["id"] == id {
                let error = &message["error"];
                if !error.is_null() {
                    // The server's error message and data can contain account details.
                    emit(json!({"rpc":method, "error_code":error["code"],
                        "error_kind":error.pointer("/data/kind").and_then(Value::as_str)
                            .filter(|kind| matches!(*kind, "authentication_required" | "rate_limit"))
                    }));
                    return Err(format!("{method}: erro ACP {}", error["code"]).into());
                }
                return Ok(message["result"].clone());
            }
            self.handle(&message)?;
            if let Some(session) = cancel
                && self.chunks > 0
                && !cancelled
            {
                self.send(json!({"jsonrpc":"2.0", "method":"session/cancel",
                    "params":serde_json::to_value(CancelNotification::new(session.clone()))?}))?;
                cancelled = true;
                emit(json!({"cancel_sent": true, "after_chunk": self.chunks}));
            }
        }
        Err(format!("{method}: prazo esgotado").into())
    }

    fn handle(&mut self, message: &Value) -> Result<()> {
        match message["method"].as_str() {
            Some("session/update") => {
                let update = &message["params"]["update"];
                self.tool_calls += usize::from(update["sessionUpdate"] == "tool_call");
                if update["sessionUpdate"] == "tool_call" {
                    self.active_tool = update["toolCallId"].as_str().unwrap_or("").to_string();
                    emit(json!({"tool_kind":update["kind"].as_str().filter(|kind| {
                        matches!(*kind, "execute" | "edit" | "read" | "search" | "other")
                    })}));
                }
                self.tool_failures += usize::from(
                    update["sessionUpdate"] == "tool_call_update" && update["status"] == "failed",
                );
                if update["sessionUpdate"] == "tool_call_update" && update["status"] == "failed" {
                    let detail = update.to_string().to_lowercase();
                    let indicators: Vec<_> = [
                        "permission denied",
                        "operation not permitted",
                        "sandbox",
                        "terminal",
                        "method not found",
                        "not available",
                        "timeout",
                        "spawn",
                        "mkdir",
                        "shell",
                        "snapshot",
                        "sandbox-exec",
                        "zsh",
                        "bash",
                        "denied",
                        "/private/tmp",
                        "/private/tmp/claude-",
                        "/tmp/claude-",
                        "/private/tmp/claude-501/s/",
                        "/tmp/claude-501/s/",
                        "/tmp/claude-501/-users-",
                        "/tmp/claude-501/",
                        "/tasks/",
                        "shell-snapshots",
                        "/tmp/",
                        "/var/folders",
                        "/private/var",
                        "/dev/",
                        "/.claude/",
                        "/neo/crew/",
                    ]
                    .into_iter()
                    .filter(|term| detail.contains(term))
                    .collect();
                    emit(json!({"tool_failure_indicators": indicators}));
                    if let Some(offset) = detail.find("/tmp/claude-") {
                        let path = &detail[offset..];
                        let name = path.split(['/', ' ', '\\', '"', ':']).nth(2).unwrap_or("");
                        let category = if name == "claude-501" {
                            "user-directory"
                        } else if name.starts_with("claude-") {
                            "other-claude-directory"
                        } else {
                            "unknown"
                        };
                        let session_matches = self.active_session.len() >= 8
                            && name.contains(&self.active_session[..8].to_lowercase());
                        let tool_matches = self.active_tool.len() >= 8
                            && name.contains(&self.active_tool[..8].to_lowercase());
                        let pattern = ["-cwd", "-shell", "-output", "-tmp", "-session"]
                            .into_iter()
                            .filter(|suffix| name.contains(suffix))
                            .collect::<Vec<_>>();
                        let parts: Vec<_> = path
                            .split(['/', ' ', '\\', '"', ':'])
                            .skip(3)
                            .take(4)
                            .filter(|part| !part.is_empty())
                            .map(|part| {
                                if part == "s" {
                                    "shared-s"
                                } else if part == "tasks" {
                                    "tasks"
                                } else if part.starts_with("-users-") {
                                    "workspace"
                                } else if part.len() == 36
                                    && part.chars().filter(|c| *c == '-').count() == 4
                                {
                                    "uuid"
                                } else {
                                    "other"
                                }
                            })
                            .collect();
                        emit(
                            json!({"claude_temp_path_shape":parts,"claude_temp_category":category,
                                "temp_matches_session":session_matches,"temp_matches_tool":tool_matches,
                                "temp_suffixes":pattern}),
                        );
                    }
                }
                if update["sessionUpdate"] == "agent_message_chunk"
                    && let Some(text) = update.pointer("/content/text").and_then(Value::as_str)
                {
                    self.chunks += 1;
                    self.text.push_str(text);
                }
                if update.pointer("/_meta/_claude/rateLimit").is_some()
                    || update.pointer("/_meta/_claude/quotaStatus").is_some()
                    || update["sessionUpdate"].as_str().is_some_and(|kind| {
                        kind.to_lowercase().contains("quota")
                            || kind.to_lowercase().contains("ratelimit")
                    })
                    || update["_meta"].as_object().is_some_and(|meta| {
                        meta.keys().any(|key| {
                            let key = key.to_lowercase();
                            key.contains("quota") || key.contains("ratelimit")
                        })
                    })
                {
                    self.quota += 1;
                }
            }
            Some("quota/status_update" | "_quota/status_update") => self.quota += 1,
            Some("session/request_permission") => {
                self.permissions += 1;
                thread::sleep(self.deny_after);
                let kind = if self.allow_once {
                    "allow_once"
                } else {
                    "reject_once"
                };
                let selected = message["params"]["options"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .find(|option| option["kind"] == kind);
                let outcome = match selected {
                    Some(option) => json!({"outcome":"selected","optionId":option["optionId"]}),
                    None => json!({"outcome":"cancelled"}),
                };
                emit(
                    json!({"permission":outcome["outcome"], "option_kind":kind, "option_found":selected.is_some(),
                    "deadline_elapsed_ms":self.deny_after.as_millis()}),
                );
                self.send(
                    json!({"jsonrpc":"2.0","id":message["id"],"result":{"outcome":outcome}}),
                )?;
            }
            Some(_) if message.get("id").is_some() => {
                emit(json!({"unsupported_callback":message["method"]}));
                self.send(json!({"jsonrpc":"2.0","id":message["id"],
                    "error":{"code":-32601,"message":"Método indisponível na bancada"}}))?;
            }
            _ => {}
        }
        Ok(())
    }

    fn turn(&mut self, session: &SessionId, text: &str, action: &Value) -> Result<()> {
        self.active_session = serde_json::to_value(session)?
            .as_str()
            .unwrap_or("")
            .to_string();
        let mut params = serde_json::to_value(PromptRequest::new(
            session.clone(),
            vec![ContentBlock::Text(TextContent::new(text))],
        ))?;
        if let Some(key) = action.get("v1Key") {
            params["idempotencyKey"] = key.clone();
        }
        let cancel = action["cancel"] == true;
        let res = self.rpc("session/prompt", params, cancel.then_some(session))?;
        let needle = action["expect"].as_str();
        let verdict = serde_json::from_str::<Value>(self.text.trim()).is_ok_and(|v| {
            v.as_object()
                .is_some_and(|m| m.len() == 1 && m["verdict"] == "approve")
        });
        emit(
            json!({"turn":action["name"],"stop":res["stopReason"],"chunks":self.chunks,
            "permission_requests":self.permissions,"quota_events":self.quota,
            "tool_calls":self.tool_calls,"tool_failures":self.tool_failures,
            "expected_text_seen":needle.map(|token| self.text.contains(token)),
            "forbidden_text_seen":action["forbidden"].as_str().map(|token| self.text.contains(token)),
            "verdict_valid":verdict}),
        );
        Ok(())
    }

    fn kill_tree(&mut self) -> io::Result<Option<(usize, usize)>> {
        let Some(mut child) = self.child.take() else {
            return Ok(None);
        };
        let pid = child.id();
        let before = group_members(pid)?;
        let group = -(pid as i32);
        // The child was started in its own process group. A negative PID targets that group.
        let result = unsafe { libc::kill(group, libc::SIGKILL) };
        if result == -1 {
            let error = io::Error::last_os_error();
            if error.raw_os_error() != Some(libc::ESRCH) {
                return Err(error);
            }
        }
        child.wait()?;
        let deadline = Instant::now() + Duration::from_secs(2);
        loop {
            let after = group_members(pid)?;
            if after == 0 || Instant::now() >= deadline {
                return Ok(Some((before, after)));
            }
            thread::sleep(Duration::from_millis(25));
        }
    }

    fn reap_guest_transport(&mut self) -> io::Result<()> {
        let Some(child) = self.child.as_mut() else {
            return Ok(());
        };
        let deadline = Instant::now() + Duration::from_secs(3);
        while child.try_wait()?.is_none() {
            if Instant::now() >= deadline {
                return Err(io::Error::other(
                    "transporte Docker continuou após parar o grupo na microVM",
                ));
            }
            thread::sleep(Duration::from_millis(25));
        }
        self.child.take();
        Ok(())
    }
}

fn group_members(group: u32) -> io::Result<usize> {
    let processes = Command::new("/bin/ps")
        .args(["-axo", "pgid=,stat="])
        .output()?;
    if !processes.status.success() {
        return Err(io::Error::other("ps falhou"));
    }
    Ok(String::from_utf8_lossy(&processes.stdout)
        .lines()
        .filter(|line| {
            let mut columns = line.split_whitespace();
            columns.next().and_then(|s| s.parse::<u32>().ok()) == Some(group)
                && columns.next().is_some_and(|s| !s.starts_with('Z'))
        })
        .count())
}

impl Drop for Agent {
    fn drop(&mut self) {
        let _ = self.kill_tree();
    }
}

fn initialize(agent: &mut Agent) -> Result<()> {
    let res = agent.rpc(
        "initialize",
        serde_json::to_value(InitializeRequest::new(ProtocolVersion::V1))?,
        None,
    )?;
    let caps = &res["agentCapabilities"];
    let capability_keys: Vec<_> = caps["_meta"]
        .as_object()
        .into_iter()
        .flat_map(|m| m.keys())
        .collect();
    emit(
        json!({"protocol":res["protocolVersion"],"version":res["agentInfo"]["version"],
        "loadSession":caps["loadSession"],"sessionCapabilities":caps["sessionCapabilities"],
        "promptCapabilities":caps["promptCapabilities"],"mcpCapabilities":caps["mcpCapabilities"],
        "extension_keys":capability_keys}),
    );
    Ok(())
}

fn control(agent: &mut Agent, session: &SessionId, options: &Value, category: &str) -> Result<()> {
    let config = options.as_array().into_iter().flatten().find(|option| {
        option["category"] == category
            || (category == "thought_level"
                && matches!(option["id"].as_str(), Some("effort" | "reasoning_effort")))
            || option["id"] == category
    });
    let Some(config) = config else {
        emit(json!({"control":category, "available":false}));
        return Ok(());
    };
    let values = config["options"]
        .as_array()
        .into_iter()
        .flatten()
        .flat_map(|entry| {
            if let Some(group) = entry["options"].as_array() {
                return group.iter().collect::<Vec<_>>();
            }
            vec![entry]
        });
    let next = values
        .filter_map(|value| value["value"].as_str())
        .find(|value| config["currentValue"] != *value);
    let Some(next) = next else {
        emit(json!({"control":category, "available":true, "change_verified":false}));
        return Ok(());
    };
    let reply = agent.rpc(
        "session/set_config_option",
        json!({"sessionId":session, "configId":config["id"], "value":next}),
        None,
    )?;
    let changed = reply["configOptions"]
        .as_array()
        .into_iter()
        .flatten()
        .any(|entry| entry["id"] == config["id"] && entry["currentValue"] == next);
    emit(json!({"control":category,"available":true,"change_verified":changed}));
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let (launcher, scenario_path, guest_stop) = match args.as_slice() {
        [launcher, scenario_path] => (launcher, scenario_path, None),
        [launcher, scenario_path, guest_stop] => (launcher, scenario_path, Some(guest_stop)),
        _ => return Err("uso: oficina-f0 EXECUTAVEL_LAUNCHER CENARIO_JSON [STOP_GUEST]".into()),
    };
    let scenario: Value = serde_json::from_reader(std::fs::File::open(scenario_path)?)?;
    let deny_after = Duration::from_millis(scenario["denyAfterMs"].as_u64().unwrap_or(0));
    let allow_once = scenario["allowOnce"] == true;
    let mut agent = Agent::start(launcher, deny_after, allow_once)?;
    initialize(&mut agent)?;
    let mut session = SessionId::new("");
    let mut configs = Value::Null;
    let mut hook_refs = Vec::new();
    for action in scenario["actions"].as_array().ok_or("actions ausentes")? {
        let method = action["method"].as_str().ok_or("method ausente")?;
        let mut params = action.get("params").cloned().unwrap_or_else(|| json!({}));
        match method {
            "restart" => {
                if let Some(stop) = guest_stop {
                    let stopped = Command::new(stop).output()?;
                    if !stopped.status.success() {
                        return Err(
                            "não foi possível confirmar a parada do grupo na microVM".into()
                        );
                    }
                    let report: Value = serde_json::from_slice(&stopped.stdout)?;
                    if report["before"].as_u64().unwrap_or(0) == 0 || report["after"] != 0 {
                        return Err(
                            "parada da microVM sem prova de grupo vivo seguido de zero processos"
                                .into(),
                        );
                    }
                    emit(
                        json!({"guest_group_before":report["before"],"guest_group_after":report["after"]}),
                    );
                    agent.reap_guest_transport()?;
                } else {
                    let (before, after) = agent.kill_tree()?.ok_or("grupo já encerrou")?;
                    emit(
                        json!({"killed_group":after == 0,"group_before":before,"group_after":after}),
                    );
                    if after != 0 {
                        return Err("grupo ainda tem processos vivos".into());
                    }
                }
                agent = Agent::start(launcher, deny_after, allow_once)?;
                initialize(&mut agent)?;
            }
            "session/new" => {
                let res = agent.rpc(method, params, None)?;
                session = SessionId::new(res["sessionId"].as_str().ok_or("sessionId ausente")?);
                configs = res["configOptions"].clone();
                let controls: Vec<_> = configs
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|v| &v["id"])
                    .collect();
                emit(
                    json!({"rpc":method,"controls":controls,"models_present":res["models"].is_object()}),
                );
            }
            "control" => control(
                &mut agent,
                &session,
                &configs,
                action["category"].as_str().ok_or("category ausente")?,
            )?,
            "trust-fixture-hooks" => {
                let response = agent.rpc(
                    "_codex/hooks/trust",
                    json!({"cwd":action["cwd"],"hooks":hook_refs}),
                    None,
                )?;
                emit(json!({"fixture_hooks_trusted":response["trusted"]}));
            }
            "session/prompt" => agent.turn(
                &session,
                action["text"].as_str().ok_or("text ausente")?,
                action,
            )?,
            _ => {
                if method.starts_with("session/") || method.starts_with("_session/") {
                    params["sessionId"] = serde_json::to_value(&session)?;
                }
                match agent.rpc(method, params, None) {
                    Ok(res) => {
                        if method == "_codex/hooks/list" {
                            let hooks = res["hooks"].as_array().cloned().unwrap_or_default();
                            hook_refs = hooks
                                .iter()
                                .filter_map(|hook| {
                                    Some(json!({"key":hook["key"].as_str()?,
                                    "currentHash":hook["currentHash"].as_str()?}))
                                })
                                .collect();
                            let statuses: Vec<_> = hooks
                                .iter()
                                .filter_map(|hook| hook["trustStatus"].as_str())
                                .filter(|status| {
                                    matches!(*status, "trusted" | "untrusted" | "modified")
                                })
                                .collect();
                            emit(
                                json!({"hooks_listed":hooks.len(), "trust_statuses":statuses,
                                "errors":res["errors"].as_array().map(|errors| errors.len())}),
                            );
                        }
                        let keys: Vec<_> =
                            res.as_object().into_iter().flat_map(|m| m.keys()).collect();
                        emit(
                            json!({"rpc":method,"result_keys":keys,"chunks":agent.chunks,
                            "expected_text_seen":action["expect"].as_str().map(|s| agent.text.contains(s))}),
                        );
                    }
                    Err(err) if action["optional"] == true => {
                        emit(json!({"optional_rpc_failed":err.to_string()}))
                    }
                    Err(err) => return Err(err),
                }
            }
        }
    }
    Ok(())
}
