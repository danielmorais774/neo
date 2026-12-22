//! Canais em blocos (neo-core/docs/canais-plan.md §8, §9).
//!
//! O webview não tem o token do aparelho, então as rotas dos canais passam por
//! aqui: `channels_request` faz GET/POST/PATCH/DELETE nas rotas dos canais (ler,
//! prévia do "Vai para", mover, medida, criar, renomear e apagar,
//! `/api/v1/channels…`). Só esse prefixo passa.
//!
//! MANDAR a mensagem no canal não é daqui: vai pelo gRPC do chat com `channel`
//! (`execute_with_loop`, `GrpcClient::set_channel`), o mesmo do Live por canal.
//! Na C3 ia pelo stream HTTP, e um turno que pedia `run_command` ficava parado
//! esperando um desktop que aquele caminho não tem (bloco cdb33d2e, 25/11).

const CHANNELS_PREFIX: &str = "/api/v1/channels";

fn core_url() -> String {
    super::neo_core_http_url()
}

/// O caminho pedido é uma rota de canal (sem `..`, sem host, sem esquema)?
pub(crate) fn channel_path_ok(path: &str) -> bool {
    let p = path.trim();
    (p == CHANNELS_PREFIX || p.starts_with(&format!("{}/", CHANNELS_PREFIX)) || p.starts_with(&format!("{}?", CHANNELS_PREFIX)))
        && !p.contains("..")
        && !p.contains("://")
        && !p.contains('#')
}

/// Lê ou age nas rotas dos canais com o token deste aparelho.
#[tauri::command]
pub async fn channels_request(
    method: String,
    path: String,
    body: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    if !channel_path_ok(&path) {
        return Err(format!("rota fora dos canais: {}", path));
    }
    core_json_request(&method, path.trim(), body).await
}

pub(super) async fn core_json_request(
    method: &str,
    path: &str,
    body: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    core_json_request_with_timeout(method, path, body, 20).await
}

pub(super) async fn core_json_request_with_timeout(
    method: &str,
    path: &str,
    body: Option<serde_json::Value>,
    timeout_s: u64,
) -> Result<serde_json::Value, String> {
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(timeout_s))
        .build()
        .map_err(|e| format!("Failed to create client: {}", e))?;
    let url = format!("{}{}", core_url(), path.trim());
    let req = match method.to_ascii_uppercase().as_str() {
        "GET" => client.get(url),
        "POST" => client.post(url).json(&body.unwrap_or(serde_json::json!({}))),
        "PATCH" => client.patch(url).json(&body.unwrap_or(serde_json::json!({}))),
        "DELETE" => client.delete(url),
        other => return Err(format!("método não suportado: {}", other)),
    };
    let resp = crate::with_device_token(req)
        .send()
        .await
        .map_err(|e| format!("Falha ao contatar o neo-core: {}", crate::erro_sem_url(e)))?;
    let status = resp.status();
    let text = resp.text().await.unwrap_or_default();
    if !status.is_success() {
        // A frase do core (`detail`) volta como está para a UI mostrar.
        let detail = serde_json::from_str::<serde_json::Value>(&text)
            .ok()
            .and_then(|v| v.get("detail").and_then(|d| d.as_str()).map(str::to_string))
            .unwrap_or(text);
        return Err(format!("neo-core respondeu {}: {}", status, detail));
    }
    serde_json::from_str(&text).map_err(|e| format!("Resposta inválida do neo-core: {}", e))
}

#[cfg(test)]
mod tests {
    use super::channel_path_ok;

    #[test]
    fn so_rotas_de_canal_passam() {
        assert!(channel_path_ok("/api/v1/channels"));
        assert!(channel_path_ok("/api/v1/channels/geral/blocks?limit=20"));
        assert!(channel_path_ok("/api/v1/channels/messages/abc/move"));
        assert!(channel_path_ok("/api/v1/channels?user_id=x"));
        assert!(!channel_path_ok("/api/v1/channelsx"));
        assert!(!channel_path_ok("/api/v1/desktop/sessions"));
        assert!(!channel_path_ok("/api/v1/channels/../desktop/sessions"));
        assert!(!channel_path_ok("http://evil/api/v1/channels"));
    }
}
