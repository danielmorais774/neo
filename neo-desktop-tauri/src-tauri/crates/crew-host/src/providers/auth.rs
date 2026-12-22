use super::{cli_environment, environment, local_command, run, Provider, CHECK_TIMEOUT};
use reqwest::Url;
use serde_json::{json, Value};
use std::path::Path;
use std::process::Stdio;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, Lines};
use tokio::process::{Child, ChildStdin, ChildStdout};
use tokio::sync::mpsc;
use tokio::time::timeout;

const LOGIN_TIMEOUT: Duration = Duration::from_secs(300);
const LOGIN_CANCELLED: &str = "Login cancelado. A conta anterior continua selecionada.";

pub(super) enum Input {
    Cancel,
    ClaudeCode(String),
}

pub(super) async fn authorize(
    provider: Provider,
    binary: &Path,
    profile: &Path,
    home: &Path,
    node: &Path,
    commands: &mut mpsc::Receiver<Input>,
) -> Result<(), String> {
    timeout(LOGIN_TIMEOUT, async {
        match provider {
            Provider::Claude => claude_login(binary, profile, home, node, commands).await,
            Provider::Codex => codex_login(binary, profile, home, node, commands).await,
        }
    })
    .await
    .map_err(|_| "O login expirou. Abra uma nova tentativa pelas configurações.")?
}

pub(super) fn check_cancelled(commands: &mut mpsc::Receiver<Input>) -> Result<(), String> {
    while let Ok(command) = commands.try_recv() {
        if matches!(command, Input::Cancel) {
            return Err(LOGIN_CANCELLED.into());
        }
    }
    Ok(())
}

async fn claude_login(
    binary: &Path,
    profile: &Path,
    home: &Path,
    node: &Path,
    commands: &mut mpsc::Receiver<Input>,
) -> Result<(), String> {
    // The official CLI opens the browser and handles the local callback. Stdin is
    // kept open for the CLI's manual-code fallback, entered locally in Settings.
    let mut child = local_command(
        binary,
        profile,
        cli_environment(home, node, Provider::Claude, profile),
    )
    .args(["auth", "login", "--claudeai"])
    .stdin(Stdio::piped())
    .stdout(Stdio::null())
    .stderr(Stdio::null())
    .spawn()
    .map_err(|_| "Não foi possível iniciar o login do Claude Code.")?;
    let mut input = child
        .stdin
        .take()
        .ok_or("O Claude Code não abriu a entrada do login.")?;
    loop {
        tokio::select! {
            result = child.wait() => {
                return if result.is_ok_and(|status| status.success()) {
                    Ok(())
                } else {
                    Err("O Claude Code não concluiu o login.".into())
                };
            }
            command = commands.recv() => match command {
                Some(Input::ClaudeCode(code)) => {
                    input.write_all(format!("{code}\n").as_bytes()).await
                        .map_err(|_| "O Claude Code encerrou a entrada do login.")?;
                }
                Some(Input::Cancel) | None => {
                    let _ = child.kill().await;
                    return Err(LOGIN_CANCELLED.into());
                }
            }
        }
    }
}

// The app server owns the callback, OAuth token exchange and credential storage.
// Settings uses only its sign-in URL, completion events and account metadata.
struct CodexServer {
    child: Child,
    input: ChildStdin,
    lines: Lines<BufReader<ChildStdout>>,
    request_id: u64,
}

impl CodexServer {
    async fn start(binary: &Path, profile: &Path, home: &Path, node: &Path) -> Option<Self> {
        let mut child = local_command(
            binary,
            profile,
            cli_environment(home, node, Provider::Codex, profile),
        )
        .args(["-c", "cli_auth_credentials_store=file", "app-server"])
        .stdin(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
        let input = child.stdin.take()?;
        let lines = BufReader::new(child.stdout.take()?).lines();
        let mut server = Self {
            child,
            input,
            lines,
            request_id: 0,
        };
        server
            .request(
                "initialize",
                json!({"clientInfo":{"name":"neo","version":"0.1.0"}}),
            )
            .await?;
        server.send(json!({"method":"initialized"})).await?;
        Some(server)
    }

    async fn send(&mut self, message: Value) -> Option<()> {
        self.input
            .write_all(format!("{message}\n").as_bytes())
            .await
            .ok()
    }

    async fn next(&mut self) -> Option<Value> {
        serde_json::from_str(&self.lines.next_line().await.ok()??).ok()
    }

    async fn request(&mut self, method: &str, params: Value) -> Option<Value> {
        self.request_id += 1;
        let id = self.request_id;
        timeout(CHECK_TIMEOUT, async {
            self.send(json!({"id":id,"method":method,"params":params}))
                .await?;
            while let Some(mut event) = self.next().await {
                if event["id"] == id {
                    return event.as_object_mut()?.remove("result");
                }
            }
            None
        })
        .await
        .ok()
        .flatten()
    }
}

pub(super) async fn codex_account(
    binary: &Path,
    profile: &Path,
    home: &Path,
    node: &Path,
) -> Option<(&'static str, Option<String>)> {
    let mut server = CodexServer::start(binary, profile, home, node).await?;
    let response = server
        .request("account/read", json!({"refreshToken":false}))
        .await;
    let _ = server.child.kill().await;
    let result = response?;
    let account = result.get("account")?;
    match account["type"].as_str() {
        Some("chatgpt") => Some((
            "ready",
            Some(
                account["email"]
                    .as_str()
                    .filter(|email| !email.is_empty())
                    .map(|email| email.chars().take(160).collect())
                    .unwrap_or_else(|| "ChatGPT · E-mail indisponível".into()),
            ),
        )),
        Some("apiKey") => Some(("ready", Some("Chave de API".into()))),
        _ if account.is_null() => Some(("needs_login", None)),
        _ => None,
    }
}

async fn codex_login(
    binary: &Path,
    profile: &Path,
    home: &Path,
    node: &Path,
    commands: &mut mpsc::Receiver<Input>,
) -> Result<(), String> {
    let mut server = CodexServer::start(binary, profile, home, node)
        .await
        .ok_or("O servidor local do Codex não respondeu.")?;
    let start = server
        .request("account/login/start", json!({"type":"chatgpt"}))
        .await
        .ok_or("O Codex não conseguiu iniciar o login pelo navegador.")?;
    let address = start["authUrl"]
        .as_str()
        .and_then(|value| Url::parse(value).ok())
        .filter(is_codex_login_url)
        .ok_or("O Codex devolveu um endereço de login inesperado.")?;
    let id = start["loginId"]
        .as_str()
        .ok_or("O Codex não confirmou a tentativa de login.")?;
    check_cancelled(commands)?;
    let mut browser = local_command(Path::new("/usr/bin/open"), profile, environment(home, node));
    browser.arg(address.as_str());
    if !run(browser, CHECK_TIMEOUT)
        .await
        .is_some_and(|output| output.status.success())
    {
        return Err("Não foi possível abrir o navegador para conectar o Codex.".into());
    }
    loop {
        tokio::select! {
            event = server.next() => {
                let event = event.ok_or("O servidor local do Codex encerrou o login.")?;
                if event["method"] == "account/login/completed" && event["params"]["loginId"] == id {
                    let _ = server.child.kill().await;
                    return if event["params"]["success"] == true {
                        Ok(())
                    } else {
                        Err("O Codex não concluiu o login no navegador.".into())
                    };
                }
            }
            command = commands.recv() => match command {
                Some(Input::ClaudeCode(_)) => {}
                Some(Input::Cancel) | None => {
                    let _ = server.request("account/login/cancel", json!({"loginId":id})).await;
                    let _ = server.child.kill().await;
                    return Err(LOGIN_CANCELLED.into());
                }
            }
        }
    }
}

fn is_codex_login_url(address: &Url) -> bool {
    address.scheme() == "https"
        && address.host_str() == Some("auth.openai.com")
        && address.path() == "/oauth/authorize"
        && address.port().is_none()
        && address.username().is_empty()
        && address.password().is_none()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opens_only_the_official_codex_authorization_address() {
        assert!(is_codex_login_url(
            &Url::parse("https://auth.openai.com/oauth/authorize?response_type=code").unwrap()
        ));
        for value in [
            "http://auth.openai.com/oauth/authorize",
            "https://auth.openai.com.evil.test/oauth/authorize",
            "https://auth.openai.com:8443/oauth/authorize",
            "https://name@auth.openai.com/oauth/authorize",
            "https://auth.openai.com/another",
        ] {
            assert!(!is_codex_login_url(&Url::parse(value).unwrap()));
        }
    }
}
