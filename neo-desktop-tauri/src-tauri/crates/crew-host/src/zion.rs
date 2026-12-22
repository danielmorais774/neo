use reqwest::header::{ACCEPT, CONTENT_TYPE};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::time::Duration;

pub struct Zion {
    http: reqwest::Client,
    url: reqwest::Url,
    token: String,
    session: Option<String>,
    seq: u64,
}

pub enum Scope {
    Writer,
    PlanWriter,
    Reader,
    Host,
}

pub(super) const READER_TOKEN_ENV: &str = "NEO_OFFICE_ZION_READ_TOKEN";

impl Zion {
    pub async fn open(
        url: &str,
        token: String,
        expected: &str,
        agent: &str,
        read_only: bool,
    ) -> Result<Self, String> {
        let scope = if read_only {
            Scope::Reader
        } else {
            Scope::Writer
        };
        Self::open_scoped(url, token, expected, agent, scope).await
    }

    pub async fn host(url: &str, token: String, expected: &str) -> Result<Self, String> {
        Self::open_scoped(url, token, expected, "host", Scope::Host).await
    }

    pub(super) async fn plan_writer(url: &str, token: String, expected: &str) -> Result<Self, String> {
        Self::open_scoped(url, token, expected, "planejador", Scope::PlanWriter).await
    }

    async fn open_scoped(
        url: &str,
        token: String,
        expected: &str,
        agent: &str,
        scope: Scope,
    ) -> Result<Self, String> {
        let url = reqwest::Url::parse(url).map_err(|_| "URL do Zion inválida")?;
        if !matches!(url.scheme(), "http" | "https")
            || url.path() != "/mcp"
            || url.query().is_some()
            || url.fragment().is_some()
            || !url.username().is_empty()
            || url.password().is_some()
        {
            return Err("Configure o endpoint MCP do Zion sem credenciais na URL".into());
        }
        let mut client = Self {
            http: reqwest::Client::builder()
                .redirect(reqwest::redirect::Policy::none())
                .pool_idle_timeout(Duration::from_secs(2))
                .timeout(Duration::from_secs(15))
                .build()
                .map_err(|_| "Cliente Zion indisponível")?,
            url,
            token,
            session: None,
            seq: 0,
        };
        client
            .rpc(
                "initialize",
                json!({
                    "protocolVersion": "2025-03-26", "capabilities": {},
                    "clientInfo": {"name": format!("oficina-{agent}"), "version": "1"}
                }),
            )
            .await?;
        client
            .post(json!({"jsonrpc":"2.0","method":"notifications/initialized"}))
            .await?;
        let tools = client.rpc("tools/list", json!({})).await?;
        let names: BTreeSet<&str> = tools["tools"]
            .as_array()
            .ok_or("Lista de tools do Zion inválida")?
            .iter()
            .filter_map(|tool| tool["name"].as_str())
            .collect();
        let mut required = BTreeSet::from([
            "domain_list",
            "domain_resolve",
            "memory_search",
            "record_get",
        ]);
        if matches!(scope, Scope::Host) {
            required.extend([
                "session_resume",
                "office_implement",
                "office_finish",
                "office_resume",
                "office_pause",
            ]);
        } else if matches!(scope, Scope::Reader) {
            required.insert("session_resume");
        } else {
            required.extend(["session_start", "session_checkpoint"]);
            // Servidores anteriores podem oferecer apenas as ferramentas de sessão.
            for name in ["session_resume", "office_claim", "office_plan_save"] {
                if names.contains(name) {
                    required.insert(name);
                }
            }
        }
        if names != required {
            return Err("O token da Oficina não tem o escopo esperado para esta execução".into());
        }
        if matches!(scope, Scope::PlanWriter) && !names.contains("office_plan_save") {
            return Err("O Zion desta sala não oferece a gravação de planos".into());
        }
        let domains = client.tool("domain_list", json!({})).await?;
        let assigned = domains["domains"]
            .as_array()
            .ok_or("Domínio do Zion ausente")?;
        if assigned.len() != 1 || assigned[0]["slug"].as_str() != Some(expected) {
            return Err("O token do Zion não corresponde ao domínio da sala".into());
        }
        Ok(client)
    }

    async fn post(&mut self, data: Value) -> Result<String, String> {
        let mut req = self
            .http
            .post(self.url.clone())
            .header(ACCEPT, "application/json, text/event-stream")
            .header(CONTENT_TYPE, "application/json")
            .bearer_auth(&self.token)
            .json(&data);
        if let Some(session) = &self.session {
            req = req.header("Mcp-Session-Id", session);
        }
        let response = req.send().await.map_err(|_| "Zion inacessível")?;
        if !response.status().is_success() {
            return Err(format!(
                "Zion respondeu HTTP {}",
                response.status().as_u16()
            ));
        }
        if self.session.is_none() {
            self.session = response
                .headers()
                .get("mcp-session-id")
                .and_then(|id| id.to_str().ok())
                .map(str::to_owned);
        }
        response
            .text()
            .await
            .map_err(|_| "Resposta do Zion interrompida".into())
    }

    async fn rpc(&mut self, method: &str, params: Value) -> Result<Value, String> {
        self.seq += 1;
        let id = self.seq;
        let body = self
            .post(json!({
                "jsonrpc":"2.0", "id":id, "method":method,"params":params
            }))
            .await?;
        let message = serde_json::from_str::<Value>(&body)
            .ok()
            .filter(|message| message["id"] == id)
            .or_else(|| {
                body.lines()
                    .filter_map(|line| line.strip_prefix("data:"))
                    .filter_map(|line| serde_json::from_str::<Value>(line).ok())
                    .find(|message| message["id"] == id)
            })
            .ok_or("Resposta MCP inválida")?;
        message
            .get("result")
            .cloned()
            .ok_or_else(|| format!("Zion recusou {method}"))
    }

    pub async fn tool(&mut self, name: &str, args: Value) -> Result<Value, String> {
        let data = self.tool_result(name, args).await?;
        if let Some(code) = data["error"].as_str() {
            if code == "lease_conflict" {
                if let (Some(holder), Some(until)) = (
                    data["lease"]["session"].as_str(),
                    data["lease"]["until"].as_str(),
                ) {
                    return Err(format!("Tarefa com lease de {holder} até {until}"));
                }
                return Err("Lease da tarefa indisponível no Zion".into());
            }
            return Err(format!("Zion recusou {name} ({code})"));
        }
        Ok(data)
    }

    pub async fn tool_result(&mut self, name: &str, args: Value) -> Result<Value, String> {
        let result = self
            .rpc("tools/call", json!({"name":name,"arguments":args}))
            .await?;
        let data = result
            .get("structuredContent")
            .ok_or("Resposta estruturada do Zion ausente")?;
        if result["isError"] == true {
            return Err(format!("Zion recusou {name}"));
        }
        Ok(data.clone())
    }

    pub(super) fn codex_settings(&self, settings: &mut Value) {
        self.codex_tools(settings, &crate::panel_skills::ZION_TOOLS);
    }

    pub(super) fn codex_work_settings(&self, settings: &mut Value) {
        self.codex_tools(settings, &[
            "domain_resolve", "memory_search", "record_get", "session_start", "session_resume", "session_checkpoint",
        ]);
    }

    fn codex_tools(&self, settings: &mut Value, names: &[&str]) {
        let tools: serde_json::Map<String, Value> = names.iter()
            .map(|name| ((*name).to_owned(), json!({"approval_mode": "approve"})))
            .collect();
        settings["mcp_servers"]["zion"] = json!({
            "url": self.url.as_str(), "bearer_token_env_var": READER_TOKEN_ENV,
            "enabled_tools": names, "tools": tools,
        });
        let exclude = &mut settings["shell_environment_policy"]["exclude"];
        if let Some(exclude) = exclude.as_array_mut() {
            exclude.push(json!(READER_TOKEN_ENV));
        } else {
            *exclude = json!([READER_TOKEN_ENV]);
        }
    }

    pub(super) fn reader_token(&self) -> &str {
        &self.token
    }

    pub fn acp_mcp(&self) -> Value {
        json!({
            "type": "http", "name": "zion", "url": self.url.as_str(),
            "headers": [{"name":"Authorization","value":format!("Bearer {}", self.token)}]
        })
    }
}

impl Drop for Zion {
    fn drop(&mut self) {
        let Some(session) = self.session.take() else {
            return;
        };
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        let request = self
            .http
            .delete(self.url.clone())
            .header("Mcp-Session-Id", session)
            .bearer_auth(&self.token);
        runtime.spawn(async move {
            let _ = request.send().await;
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codex_profile_allows_only_the_scoped_zion_reads() {
        let zion = Zion {
            http: reqwest::Client::new(),
            url: reqwest::Url::parse("http://127.0.0.1:7077/mcp").unwrap(),
            token: "fixture-reader-token".into(),
            session: None,
            seq: 0,
        };
        let mut settings = json!({"approval_policy":"never"});
        zion.codex_settings(&mut settings);
        let server = &settings["mcp_servers"]["zion"];
        assert_eq!(settings["approval_policy"], "never");
        assert_eq!(server["enabled_tools"], json!(["domain_list", "memory_search", "record_get"]));
        assert_eq!(server["tools"]["memory_search"]["approval_mode"], "approve");
        assert!(server["tools"].get("session_checkpoint").is_none());
        assert_eq!(settings["shell_environment_policy"]["exclude"], json!([READER_TOKEN_ENV]));
        assert!(!settings.to_string().contains("fixture-reader-token"));
    }
}
