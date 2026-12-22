// Entrada externa: põe uma mensagem no chat do desktop como se o Daniel tivesse
// digitado, por HTTP local.
//
//   POST http://127.0.0.1:17873/v1/input
//   Authorization: Bearer <conteúdo de ~/Library/Application Support/neo-desktop/input-token>
//   {"text": "...", "sessionId": "<uuid>"}      ← sessionId é opcional
//
// Sem `sessionId` abre uma conversa NOVA e devolve o id dela; com `sessionId`
// manda na conversa existente (o chat troca para ela, como no seletor de sessões).
// Resposta 202 `{"sessionId": "...", "created": true|false}` assim que o chat
// aceitou: o turno roda no chat, e a resposta do Neo aparece lá.
//
// **Por que o turno passa pela tela, e não direto pelo gRPC.** A conversa aberta é
// do ChatPage: é ele que gera o id do "Novo chat", troca de sessão, desenha a bolha
// do usuário e trata os eventos do turno (`agent-event` vai para a conversa ABERTA).
// Rodar o turno daqui, por baixo da tela, desenharia a resposta numa conversa que
// não é a dela. Então este módulo só valida e decide o que é dele (credencial,
// formato, se a conversa existe) e entrega ao chat, que repete os passos de um
// envio digitado e responde se aceitou.
//
// **Regras, todas em código:**
// * turno em andamento → 409, sem tocar no turno (o "Novo chat" PARA o turno; uma
//   entrada externa não tem esse direito);
// * `sessionId` que o core não conhece → 404 (o core criaria uma sessão nova com
//   esse id, e "mandei na conversa X" viraria uma conversa vazia X);
// * conversa de outro dono → 403 (quem decide é o core, pela rota do histórico);
// * chat que não responde (janela carregando) → 503.
//
// **Credencial.** Loopback não é fronteira de confiança (ver `ext_bridge.rs`): toda
// chamada exige o token do arquivo `input-token` (0600), e qualquer `Origin` é
// recusado — esta porta é para processos da máquina (curl, agentes), nunca para
// uma página. `Host` fora de loopback também é recusado (DNS rebinding).
//
// Doc: neo-core/docs/desktop-entrada-externa.md.

use axum::body::{Body, Bytes};
use axum::extract::State;
use axum::http::{header, HeaderMap, StatusCode};
use axum::response::Response;
use axum::routing::post;
use axum::Router;
use log::{error, info, warn};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager};
use tokio::sync::oneshot;

/// Porta loopback da entrada externa (a ponte da extensão é a 17872).
pub const ENTRADA_PORT: u16 = 17873;

/// Quanto o HTTP espera o chat dizer se aceitou. A decisão do chat é síncrona
/// (só olha se há turno); o prazo cobre a janela ainda carregando.
const PRAZO_DO_CHAT: Duration = Duration::from_secs(10);

/// Até quando o chat pode COMEÇAR a tratar um pedido (antes do prazo do HTTP):
/// pedido que chega ao chat depois disso já recebeu 503 e não roda.
const PRAZO_PARA_COMECAR: Duration = Duration::from_secs(8);

/// Teto do texto. O compositor não tem teto, mas aqui o texto vem de programa:
/// um corpo gigante por engano viraria um turno caro.
const MAX_CHARS: usize = 20_000;

/// Teto do corpo HTTP (o texto + JSON). Acima disto nem é lido.
const MAX_CORPO: usize = 256 * 1024;

/// Evento que leva o pedido ao chat (só a janela `main`).
const EVENTO: &str = "external-input";

lazy_static::lazy_static! {
    /// Pedidos esperando o "aceitei/recusei" do chat, por `requestId`.
    static ref PENDENTES: Mutex<HashMap<String, oneshot::Sender<RespostaDoChat>>> =
        Mutex::new(HashMap::new());
}

/// Modos que a entrada externa pode escolher explicitamente.
#[derive(Debug, Clone, Copy, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
enum ModoEntrada {
    Live,
}

/// O corpo do POST.
#[derive(Debug, Deserialize)]
struct Pedido {
    text: String,
    #[serde(default, rename = "sessionId", alias = "session_id")]
    session_id: Option<String>,
    mode: Option<ModoEntrada>,
}

/// O pedido já conferido: texto aparado e id normalizado (uuid minúsculo).
#[derive(Debug, PartialEq)]
struct PedidoValido {
    texto: String,
    sessao: Option<String>,
    modo: Option<ModoEntrada>,
}

/// O que vai para o chat.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct EntradaParaOChat {
    request_id: String,
    text: String,
    session_id: String,
    is_new: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    mode: Option<ModoEntrada>,
    /// epoch ms: depois disto o chat descarta o pedido sem rodar.
    deadline_ms: i64,
}

/// O que o chat responde (comando `external_input_ack`).
#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RespostaDoChat {
    pub ok: bool,
    #[serde(default)]
    pub code: Option<String>,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub open_session_id: Option<String>,
}

#[derive(Clone)]
struct Estado {
    app: AppHandle,
    token: Arc<String>,
    /// Uma entrada por vez: a segunda espera a primeira ser aceita, e aí já vê o
    /// chat ocupado (409) em vez de disputar a troca de conversa.
    vez: Arc<tokio::sync::Mutex<()>>,
}

/// O chat respondeu ao pedido. Chamado pelo front (`lib/externalInput.ts`).
#[tauri::command]
pub fn external_input_ack(request_id: String, ack: RespostaDoChat) -> Result<(), String> {
    let esperando = PENDENTES
        .lock()
        .map_err(|_| "lock dos pedidos envenenado".to_string())?
        .remove(&request_id);
    match esperando {
        Some(tx) => {
            let _ = tx.send(ack);
            Ok(())
        }
        // O HTTP já desistiu (prazo): o chat também descarta pelo `deadlineMs`.
        None => Err("pedido expirado ou desconhecido".to_string()),
    }
}

/// Sobe o servidor. Spawn pelo runtime do Tauri (`tauri::async_runtime::spawn`),
/// como a ponte da extensão. Porta ocupada ou sem token: loga e não sobe.
pub async fn run(app: AppHandle) {
    let token = match crate::input_token() {
        Ok(t) => Arc::new(t),
        Err(e) => {
            error!("[Entrada] sem credencial, a entrada externa NÃO vai subir: {}", e);
            return;
        }
    };
    let addr = format!("127.0.0.1:{}", ENTRADA_PORT);
    let listener = match tokio::net::TcpListener::bind(&addr).await {
        Ok(l) => l,
        Err(e) => {
            error!("[Entrada] não consegui abrir {}: {}", addr, e);
            return;
        }
    };
    info!("[Entrada] ouvindo em http://{}/v1/input", addr);

    let estado = Estado {
        app,
        token,
        vez: Arc::new(tokio::sync::Mutex::new(())),
    };
    let rotas = Router::new()
        .route("/v1/input", post(receber))
        .layer(axum::extract::DefaultBodyLimit::max(MAX_CORPO))
        .with_state(estado);
    if let Err(e) = axum::serve(listener, rotas).await {
        error!("[Entrada] servidor caiu: {}", e);
    }
}

async fn receber(State(st): State<Estado>, headers: HeaderMap, corpo: Bytes) -> Response {
    if let Err(r) = conferir_chamador(&headers, &st.token) {
        return r;
    }
    let pedido = match ler_pedido(&corpo) {
        Ok(p) => p,
        Err(r) => return r,
    };

    let _vez = st.vez.lock().await;

    let aberta = st
        .app
        .state::<crate::AppState>()
        .session_id
        .lock()
        .map(|s| s.clone())
        .unwrap_or_default();

    let (session_id, nova) = match pedido.sessao {
        None => (uuid::Uuid::new_v4().to_string(), true),
        Some(id) => {
            // A aberta pode estar vazia (chat recém-aberto): ela vale sem perguntar.
            if !mesma_sessao(&id, &aberta) {
                match conversa_existe(&id).await {
                    Ok(true) => {}
                    Ok(false) => {
                        return resposta(
                            StatusCode::NOT_FOUND,
                            "not_found",
                            "conversa não encontrada: sem sessionId para abrir uma nova",
                        )
                    }
                    Err(ConsultaAoCore::Proibida) => {
                        return resposta(StatusCode::FORBIDDEN, "forbidden", "esta conversa não é sua")
                    }
                    Err(ConsultaAoCore::Falhou(e)) => {
                        warn!("[Entrada] não consegui conferir a conversa {}: {}", id, e);
                        return resposta(
                            StatusCode::BAD_GATEWAY,
                            "core_unreachable",
                            &format!("não consegui conferir a conversa no neo-core: {}", e),
                        );
                    }
                }
            }
            (id, false)
        }
    };

    let request_id = uuid::Uuid::new_v4().to_string();
    let (tx, rx) = oneshot::channel();
    if let Ok(mut p) = PENDENTES.lock() {
        p.insert(request_id.clone(), tx);
    }
    let entrada = EntradaParaOChat {
        request_id: request_id.clone(),
        text: pedido.texto,
        session_id: session_id.clone(),
        is_new: nova,
        mode: pedido.modo,
        deadline_ms: chrono::Utc::now().timestamp_millis() + PRAZO_PARA_COMECAR.as_millis() as i64,
    };
    if let Err(e) = st.app.emit_to("main", EVENTO, &entrada) {
        esquecer(&request_id);
        return resposta(
            StatusCode::SERVICE_UNAVAILABLE,
            "ui_unavailable",
            &format!("não consegui falar com o chat: {}", e),
        );
    }

    let ack = match tokio::time::timeout(PRAZO_DO_CHAT, rx).await {
        Ok(Ok(ack)) => ack,
        _ => {
            esquecer(&request_id);
            return resposta(
                StatusCode::SERVICE_UNAVAILABLE,
                "ui_unavailable",
                "o chat não respondeu (janela carregando ou fechada?)",
            );
        }
    };

    if ack.ok {
        info!(
            "[Entrada] aceita: sessão {} ({})",
            session_id,
            if nova { "nova" } else { "existente" }
        );
        return json(
            StatusCode::ACCEPTED,
            serde_json::json!({ "sessionId": session_id, "created": nova }),
        );
    }
    match ack.code.as_deref() {
        Some("busy") => json(
            StatusCode::CONFLICT,
            serde_json::json!({
                "code": "busy",
                "error": "o Neo está no meio de um turno; tente de novo quando terminar",
                "sessionId": ack.open_session_id.unwrap_or(aberta),
            }),
        ),
        _ => resposta(
            StatusCode::INTERNAL_SERVER_ERROR,
            ack.code.as_deref().unwrap_or("ui_error"),
            ack.error.as_deref().unwrap_or("o chat recusou a entrada"),
        ),
    }
}

fn esquecer(request_id: &str) {
    if let Ok(mut p) = PENDENTES.lock() {
        p.remove(request_id);
    }
}

/// Credencial e procedência. Ordem: navegador (403), Host (403), token (401).
fn conferir_chamador(headers: &HeaderMap, token: &str) -> Result<(), Response> {
    // Qualquer Origin, inclusive "null": navegador manda Origin em todo POST, curl
    // e agentes não mandam. Uma página nunca tem o que fazer aqui.
    if headers.contains_key(header::ORIGIN) {
        warn!("[Entrada] recusada: chamada com Origin (navegador)");
        return Err(resposta(
            StatusCode::FORBIDDEN,
            "forbidden",
            "esta porta não aceita chamada de navegador",
        ));
    }
    let host = headers
        .get(header::HOST)
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    if !host_loopback(host) {
        warn!("[Entrada] recusada: Host {:?} não é loopback", host);
        return Err(resposta(StatusCode::FORBIDDEN, "forbidden", "Host não é loopback"));
    }
    let apresentado = headers
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        .map(str::trim);
    match apresentado {
        Some(t) if crate::ext_bridge::tokens_iguais(t, token) => Ok(()),
        // Nunca logar o token apresentado.
        Some(_) => Err(resposta(StatusCode::UNAUTHORIZED, "unauthorized", "token inválido")),
        None => Err(resposta(
            StatusCode::UNAUTHORIZED,
            "unauthorized",
            "falta Authorization: Bearer <token do arquivo input-token>",
        )),
    }
}

/// `127.0.0.1`, `localhost` ou `[::1]`, com ou sem porta.
fn host_loopback(host: &str) -> bool {
    let h = host.trim().to_ascii_lowercase();
    let sem_porta = if let Some(resto) = h.strip_prefix('[') {
        // [::1]:17873
        resto.split(']').next().unwrap_or("")
    } else {
        h.rsplit_once(':').map_or(h.as_str(), |(nome, _)| nome)
    };
    matches!(sem_porta, "127.0.0.1" | "localhost" | "::1")
}

fn ler_pedido(corpo: &[u8]) -> Result<PedidoValido, Response> {
    let pedido: Pedido = serde_json::from_slice(corpo).map_err(|e| {
        resposta(
            StatusCode::BAD_REQUEST,
            "bad_request",
            &format!("corpo inválido (esperado {{\"text\": \"...\", \"sessionId\"?: \"uuid\", \"mode\"?: \"live\"}}): {}", e),
        )
    })?;
    let texto = pedido.text.trim().to_string();
    if texto.is_empty() {
        return Err(resposta(StatusCode::BAD_REQUEST, "bad_request", "text vazio"));
    }
    if texto.chars().count() > MAX_CHARS {
        return Err(resposta(
            StatusCode::PAYLOAD_TOO_LARGE,
            "too_large",
            &format!("text passa de {} caracteres", MAX_CHARS),
        ));
    }
    let sessao = match pedido.session_id.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        None => None,
        Some(s) => match uuid::Uuid::parse_str(s) {
            Ok(u) => Some(u.to_string()),
            Err(_) => {
                return Err(resposta(
                    StatusCode::BAD_REQUEST,
                    "bad_request",
                    "sessionId não é um UUID",
                ))
            }
        },
    };
    Ok(PedidoValido {
        texto,
        sessao,
        modo: pedido.mode,
    })
}

/// Compara como UUID (maiúscula, sem hífen); se a aberta não for UUID, como texto.
fn mesma_sessao(a: &str, b: &str) -> bool {
    match (uuid::Uuid::parse_str(a.trim()), uuid::Uuid::parse_str(b.trim())) {
        (Ok(x), Ok(y)) => x == y,
        _ => a.trim().eq_ignore_ascii_case(b.trim()),
    }
}

enum ConsultaAoCore {
    Proibida,
    Falhou(String),
}

/// A conversa existe no core e é deste dono? Pela rota do histórico, que já
/// confere o dono (403). Histórico vazio = conversa que nunca recebeu mensagem
/// (o core a criaria agora): para "mandar numa existente", não existe.
async fn conversa_existe(session_id: &str) -> Result<bool, ConsultaAoCore> {
    let url = format!(
        "{}/api/v1/desktop/session/{}/history?limit=20",
        crate::commands::neo_core_http_url(),
        session_id
    );
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(8))
        .build()
        .map_err(|e| ConsultaAoCore::Falhou(crate::erro_sem_url(e)))?;
    let resp = crate::with_device_token(client.get(url))
        .send()
        .await
        .map_err(|e| ConsultaAoCore::Falhou(crate::erro_sem_url(e)))?;
    match resp.status().as_u16() {
        200..=299 => {
            let corpo: serde_json::Value = resp
                .json()
                .await
                .map_err(|e| ConsultaAoCore::Falhou(crate::erro_sem_url(e)))?;
            Ok(corpo
                .get("messages")
                .and_then(|m| m.as_array())
                .is_some_and(|m| !m.is_empty()))
        }
        401 | 403 => Err(ConsultaAoCore::Proibida),
        404 => Ok(false),
        s => Err(ConsultaAoCore::Falhou(format!("neo-core respondeu {}", s))),
    }
}

fn resposta(status: StatusCode, code: &str, error: &str) -> Response {
    json(status, serde_json::json!({ "code": code, "error": error }))
}

fn json(status: StatusCode, corpo: serde_json::Value) -> Response {
    Response::builder()
        .status(status)
        .header(header::CONTENT_TYPE, "application/json; charset=utf-8")
        .body(Body::from(corpo.to_string()))
        .unwrap_or_else(|_| Response::new(Body::empty()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderValue;

    const TOKEN: &str = "abc123";

    fn cabecalhos(pares: &[(&'static str, &str)]) -> HeaderMap {
        let mut h = HeaderMap::new();
        for (k, v) in pares {
            h.insert(*k, HeaderValue::from_str(v).unwrap());
        }
        h
    }

    fn status_de(r: Result<(), Response>) -> Option<u16> {
        r.err().map(|resp| resp.status().as_u16())
    }

    #[test]
    fn chamada_de_curl_com_token_passa() {
        let h = cabecalhos(&[("host", "127.0.0.1:17873"), ("authorization", "Bearer abc123")]);
        assert_eq!(status_de(conferir_chamador(&h, TOKEN)), None);
    }

    #[test]
    fn qualquer_origin_e_recusado_mesmo_com_token() {
        for origin in ["https://exemplo.com", "null", "chrome-extension://x"] {
            let h = cabecalhos(&[
                ("host", "127.0.0.1:17873"),
                ("authorization", "Bearer abc123"),
                ("origin", origin),
            ]);
            assert_eq!(status_de(conferir_chamador(&h, TOKEN)), Some(403), "{origin}");
        }
    }

    #[test]
    fn host_de_fora_e_recusado() {
        let h = cabecalhos(&[("host", "evil.example:17873"), ("authorization", "Bearer abc123")]);
        assert_eq!(status_de(conferir_chamador(&h, TOKEN)), Some(403));
        let sem_host = cabecalhos(&[("authorization", "Bearer abc123")]);
        assert_eq!(status_de(conferir_chamador(&sem_host, TOKEN)), Some(403));
    }

    #[test]
    fn sem_token_ou_token_errado_e_401() {
        let sem = cabecalhos(&[("host", "localhost:17873")]);
        assert_eq!(status_de(conferir_chamador(&sem, TOKEN)), Some(401));
        let errado = cabecalhos(&[("host", "localhost:17873"), ("authorization", "Bearer abc124")]);
        assert_eq!(status_de(conferir_chamador(&errado, TOKEN)), Some(401));
        let sem_bearer = cabecalhos(&[("host", "localhost:17873"), ("authorization", "abc123")]);
        assert_eq!(status_de(conferir_chamador(&sem_bearer, TOKEN)), Some(401));
    }

    #[test]
    fn hosts_de_loopback() {
        for h in ["127.0.0.1:17873", "localhost:17873", "LOCALHOST", "[::1]:17873", "127.0.0.1"] {
            assert!(host_loopback(h), "{h}");
        }
        for h in ["", "0.0.0.0:17873", "192.168.0.10:17873", "localhost.evil.com:17873", "127.0.0.1.nip.io:17873"] {
            assert!(!host_loopback(h), "{h}");
        }
    }

    #[test]
    fn pedido_sem_sessao_abre_conversa_nova() {
        let p = ler_pedido(br#"{"text": "  oi Neo  "}"#).unwrap();
        assert_eq!(
            p,
            PedidoValido {
                texto: "oi Neo".into(),
                sessao: None,
                modo: None,
            }
        );
        let vazio = ler_pedido(br#"{"text": "oi", "sessionId": "  "}"#).unwrap();
        assert_eq!(vazio.sessao, None);
    }

    #[test]
    fn modo_live_e_opcional_e_chega_ao_chat() {
        let p = ler_pedido(br#"{"text":"oi","mode":"live"}"#).unwrap();
        assert_eq!(p.modo, Some(ModoEntrada::Live));
        let mut entrada = EntradaParaOChat {
            request_id: "pedido".into(),
            text: p.texto,
            session_id: "sessao".into(),
            is_new: true,
            mode: p.modo,
            deadline_ms: 1000,
        };
        assert_eq!(serde_json::to_value(&entrada).unwrap()["mode"], "live");
        entrada.mode = None;
        assert!(serde_json::to_value(&entrada).unwrap().get("mode").is_none());
        for corpo in [br#"{"text":"oi","mode":"voice"}"#, br#"{"text":"oi","mode":"agent"}"#] {
            assert_eq!(ler_pedido(corpo).unwrap_err().status(), StatusCode::BAD_REQUEST);
        }
    }

    #[test]
    fn sessao_e_normalizada_e_aceita_snake_case() {
        let p = ler_pedido(br#"{"text": "oi", "sessionId": "A1B2C3D4-0000-4000-8000-00000000000F"}"#).unwrap();
        assert_eq!(p.sessao.as_deref(), Some("a1b2c3d4-0000-4000-8000-00000000000f"));
        let s = ler_pedido(br#"{"text": "oi", "session_id": "a1b2c3d4000040008000000000000000"}"#).unwrap();
        assert_eq!(s.sessao.as_deref(), Some("a1b2c3d4-0000-4000-8000-000000000000"));
    }

    #[test]
    fn pedidos_invalidos() {
        let st = |c: &[u8]| ler_pedido(c).err().map(|r| r.status().as_u16());
        assert_eq!(st(b"nao e json"), Some(400));
        assert_eq!(st(br#"{"sessionId": "x"}"#), Some(400));
        assert_eq!(st(br#"{"text": "   "}"#), Some(400));
        assert_eq!(st(br#"{"text": "oi", "sessionId": "nao-e-uuid"}"#), Some(400));
        let grande = format!(r#"{{"text": "{}"}}"#, "a".repeat(MAX_CHARS + 1));
        assert_eq!(st(grande.as_bytes()), Some(413));
        let no_teto = format!(r#"{{"text": "{}"}}"#, "a".repeat(MAX_CHARS));
        assert_eq!(st(no_teto.as_bytes()), None);
    }

    #[test]
    fn mesma_sessao_ignora_caixa_e_hifen() {
        assert!(mesma_sessao(
            "a1b2c3d4-0000-4000-8000-00000000000f",
            "A1B2C3D400004000800000000000000F"
        ));
        assert!(mesma_sessao(
            "a1b2c3d4-0000-4000-8000-00000000000f",
            "A1B2C3D4-0000-4000-8000-00000000000F"
        ));
        assert!(!mesma_sessao("a1b2c3d4-0000-4000-8000-00000000000f", ""));
    }

    #[test]
    fn ack_sem_pedido_esperando_e_erro() {
        let ack = RespostaDoChat { ok: true, code: None, error: None, open_session_id: None };
        assert!(external_input_ack("nao-existe".into(), ack).is_err());
    }

    #[test]
    fn ack_entrega_ao_pedido_esperando() {
        let (tx, mut rx) = oneshot::channel();
        PENDENTES.lock().unwrap().insert("r1".into(), tx);
        let ack = RespostaDoChat {
            ok: false,
            code: Some("busy".into()),
            error: None,
            open_session_id: Some("s".into()),
        };
        external_input_ack("r1".into(), ack).unwrap();
        let recebido = rx.try_recv().unwrap();
        assert_eq!(recebido.code.as_deref(), Some("busy"));
        assert!(!PENDENTES.lock().unwrap().contains_key("r1"));
    }
}
