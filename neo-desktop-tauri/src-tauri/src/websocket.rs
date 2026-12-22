use futures_util::{SinkExt, StreamExt};
use log::{error, info, warn};
use std::sync::Arc;
use tauri::{AppHandle, Emitter, Manager};
use tokio::sync::{mpsc, RwLock};
use tokio_tungstenite::{connect_async, tungstenite::Message};
use crate::AppState;
use crate::notifications;
use crate::notifications::types::NeoNotification;

fn should_show_notification(app_handle: &AppHandle, notification: &NeoNotification) -> bool {
    let Some(main_window) = app_handle.get_webview_window("main") else {
        return true;
    };

    let is_visible = main_window.is_visible().unwrap_or(true);
    let is_minimized = main_window.is_minimized().unwrap_or(false);
    let is_focused = main_window.is_focused().unwrap_or(false);

    let state = app_handle.state::<AppState>();
    let active_tab = state
        .notification_context
        .lock()
        .map(|ctx| ctx.active_tab.clone())
        .unwrap_or_else(|_| "chat".to_string());
    let open_session = state
        .session_id
        .lock()
        .map(|sid| sid.clone())
        .unwrap_or_default();

    // Com o chat na frente, o popup só sobra quando o chat vai MOSTRAR a
    // notificação; o que não vira bolha na conversa aberta precisa do popup.
    !(is_visible
        && !is_minimized
        && is_focused
        && active_tab == "chat"
        && shown_in_open_chat(notification, &open_session))
}

/// O chat aberto mostra esta notificação? Regra da bolha
/// (neo-core/docs/canais-plan.md §10, espelho de `belongsToOpenConversation` no
/// ChatPage): `chat_message` só vira bolha se `payload.session_id` for a
/// conversa aberta. Resultado de outra conversa, de tarefa agendada ou sem dono
/// não aparece no chat, então não pode perder o popup. Os outros tipos seguem
/// como antes (o chat desenha cartões para eles).
fn shown_in_open_chat(notification: &NeoNotification, open_session: &str) -> bool {
    if notification.kind.as_deref().map(str::trim) != Some("chat_message") {
        return true;
    }
    let owner = notification
        .payload
        .as_ref()
        .and_then(|p| p.get("session_id").or_else(|| p.get("sessionId")))
        .and_then(|v| v.as_str())
        .map(str::trim)
        .unwrap_or_default();
    !owner.is_empty() && owner == open_session.trim()
}

/// A fala pronta de um contato da fila de atenção em modo `voice`
/// (`payload.attention_voice.text`, neo-core presence-attention §18). `None` =
/// contato em texto (ou notificação comum).
fn attention_voice_text(notification: &NeoNotification) -> Option<String> {
    notification
        .payload
        .as_ref()?
        .get("attention_voice")?
        .get("text")?
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
}

/// O contato oferece as notícias do dia? (o "Ouvir" da ilha ou o "Ouvir resumo" do popup)
fn offers_news(notification: &NeoNotification) -> bool {
    let island = notification
        .payload
        .as_ref()
        .and_then(|p| p.get("attention_island"))
        .and_then(|i| i.get("action"))
        .and_then(|v| v.as_str())
        == Some("news");
    island || notification.actions.iter().any(|a| a.action_type == "attention_news")
}

/// A confirmação de uma notificação, no formato que o core lê (`_ack_id` em devices.py).
fn ack_text(id: &str) -> String {
    serde_json::json!({"type": "ack", "id": id}).to_string()
}

/// As últimas notificações já tratadas, pelo `id`. O core reenvia a que não foi
/// confirmada quando o canal volta; se ela chegou e só a confirmação se perdeu,
/// isto evita o popup em dobro.
#[derive(Default)]
struct Vistas {
    ids: std::collections::VecDeque<String>,
}

impl Vistas {
    const MAX: usize = 200;

    /// `true` na primeira vez que vê o `id` (e passa a lembrar dele).
    fn primeira_vez(&mut self, id: &str) -> bool {
        if self.ids.iter().any(|v| v == id) {
            return false;
        }
        self.ids.push_back(id.to_string());
        if self.ids.len() > Self::MAX {
            self.ids.pop_front();
        }
        true
    }
}

/// WebSocket manager for device online/offline signaling, notifications and control
/// A URL sem a credencial, para log.
///
/// Os canais de device recebem o token na QUERY, e estas URLs eram logadas
/// inteiras em nível INFO — ou seja, a credencial ia para o terminal, para o
/// `app.log` em disco e para qualquer screenshot do log. Queimou em 2026-09-27.
///
/// Corta em `token=` e mantém o resto: o que se quer ver no log é o host, o
/// caminho e o `device_id`, nunca o segredo.
fn sem_token(url: &str) -> String {
    match url.find("token=") {
        Some(i) => format!("{}token=<oculto>", &url[..i]),
        None => url.to_string(),
    }
}

// ── Sinal de vida dos canais ──────────────────────────────────────────────
//
// Sessão 66084720 (21/11/2026): o core reiniciou (--reload) várias vezes e, a partir
// das 20:02, NENHUM dos três canais percebeu. A conexão ficou meio-aberta no túnel
// (socat → WireGuard): sem `Close` e sem erro, o `read.next()` esperava para sempre,
// e o laço de reconexão nunca rodava. Para o core, o Mac tinha sumido: o
// `chamado_abrir` respondeu "o desktop do Neo não está aberto em nenhum Mac".
//
// Agora cada canal manda um Ping a cada `PING_S` e desiste se passar `SILENCIO_MAX_S`
// sem receber NADA (o Pong conta). O `connect` também ganha prazo.
const PING_S: u64 = 20;
const SILENCIO_MAX_S: u64 = 45;
const CONECTAR_S: u64 = 15;

type Leitor = futures_util::stream::SplitStream<
    tokio_tungstenite::WebSocketStream<tokio_tungstenite::MaybeTlsStream<tokio::net::TcpStream>>,
>;

/// Um canal aberto: o leitor, por onde mandar mensagens, e as tarefas de escrita e ping.
struct Canal {
    leitor: Leitor,
    saida: mpsc::UnboundedSender<Message>,
    tarefas: Vec<tokio::task::JoinHandle<()>>,
}

impl Canal {
    /// Conecta com prazo e liga o ping periódico. `None` = não conectou (já logado).
    async fn abrir(url: &str, nome: &str) -> Option<Canal> {
        let conectado = tokio::time::timeout(
            tokio::time::Duration::from_secs(CONECTAR_S),
            connect_async(url),
        )
        .await;
        let ws = match conectado {
            Ok(Ok((ws, _))) => ws,
            Ok(Err(e)) => {
                error!("[DeviceWS] Failed to connect {} WS: {}", nome, e);
                return None;
            }
            Err(_) => {
                error!("[DeviceWS] {} WS: o connect passou de {}s", nome, CONECTAR_S);
                return None;
            }
        };
        let (mut escrita, leitor) = ws.split();
        let (saida, mut fila) = mpsc::unbounded_channel::<Message>();
        let nome_escritora = nome.to_string();
        let escritora = tokio::spawn(async move {
            while let Some(msg) = fila.recv().await {
                if let Err(e) = escrita.send(msg).await {
                    warn!("[DeviceWS] {} send failed: {}", nome_escritora, e);
                    break;
                }
            }
        });
        let ping_saida = saida.clone();
        let pinger = tokio::spawn(async move {
            let mut intervalo = tokio::time::interval(tokio::time::Duration::from_secs(PING_S));
            intervalo.tick().await; // o primeiro tick é imediato
            loop {
                intervalo.tick().await;
                if ping_saida.send(Message::Ping(Vec::new().into())).is_err() {
                    break;
                }
            }
        });
        Some(Canal { leitor, saida, tarefas: vec![escritora, pinger] })
    }

    /// A próxima mensagem; `None` = acabou (fechado, erro de leitura ou silêncio demais).
    async fn proxima(&mut self, nome: &str) -> Option<Message> {
        match tokio::time::timeout(
            tokio::time::Duration::from_secs(SILENCIO_MAX_S),
            self.leitor.next(),
        )
        .await
        {
            Err(_) => {
                warn!(
                    "[DeviceWS] {} sem sinal de vida há {}s: conexão morta, reconectando",
                    nome, SILENCIO_MAX_S
                );
                None
            }
            Ok(None) => {
                warn!("[DeviceWS] {} stream ended", nome);
                None
            }
            Ok(Some(Err(e))) => {
                warn!("[DeviceWS] {} read error: {}", nome, e);
                None
            }
            Ok(Some(Ok(msg))) => Some(msg),
        }
    }

    fn fechar(self) {
        for t in self.tarefas {
            t.abort();
        }
    }
}

pub struct DeviceWsManager {
    device_id: String,
    api_url: String,
    app_handle: AppHandle,
    online_task: Arc<RwLock<Option<tokio::task::JoinHandle<()>>>>,
    notif_task: Arc<RwLock<Option<tokio::task::JoinHandle<()>>>>,
    control_task: Arc<RwLock<Option<tokio::task::JoinHandle<()>>>>,
    shutdown_tx: Arc<RwLock<Option<mpsc::Sender<()>>>>,
}

impl DeviceWsManager {
    pub fn new(device_id: String, app_handle: AppHandle) -> Self {
        let api_url = crate::core_url::neo_core_http_url();
        
        Self {
            device_id,
            api_url,
            app_handle,
            online_task: Arc::new(RwLock::new(None)),
            notif_task: Arc::new(RwLock::new(None)),
            control_task: Arc::new(RwLock::new(None)),
            shutdown_tx: Arc::new(RwLock::new(None)),
        }
    }

    /// Start both WebSocket connections: online status and notifications
    pub async fn connect(&self) {
        info!("[DeviceWS] Starting connections for device: {}", self.device_id);
        
        // Create shutdown channel
        let (shutdown_tx, _shutdown_rx) = mpsc::channel::<()>(1);
        *self.shutdown_tx.write().await = Some(shutdown_tx);

        // Clone handles for tasks
        let device_id = self.device_id.clone();
        let api_url = self.api_url.clone();
        let app_handle = self.app_handle.clone();

        // Token de pareamento nos canais antigos (F5). Enquanto
        // `neo_device_auth_required` estiver OFF no core, mandar o token é
        // inofensivo; quando for ligada, é o que mantém estes canais de pé.
        let token_qs = crate::device_token()
            .map(|t| format!("&token={}", urlencoding::encode(&t)))
            .unwrap_or_default();

        // Online status WebSocket
        let online_url = format!(
            "{}/api/v1/ws/devices/online?device_id={}{}",
            api_url.replace("http", "ws"),
            urlencoding::encode(&device_id),
            token_qs
        );
        info!("[DeviceWS] Online URL: {}", sem_token(&online_url));

        let online_task = tokio::spawn(async move {
            Self::connect_online_ws(&online_url).await;
        });
        *self.online_task.write().await = Some(online_task);

        // Notifications WebSocket
        // `ack=1`: este app confirma cada notificação e recebe de novo, ao
        // reconectar, a que não confirmou (neo-core device_notif_broadcaster.py).
        let notif_url = format!(
            "{}/api/v1/ws/devices/notifications/{}?ack=1{}",
            api_url.replace("http", "ws"),
            urlencoding::encode(&device_id),
            token_qs
        );
        info!("[DeviceWS] Notifications URL: {}", sem_token(&notif_url));

        let notif_task = tokio::spawn(async move {
            Self::connect_notifications_ws(&notif_url, app_handle).await;
        });
        *self.notif_task.write().await = Some(notif_task);

        // Canal de CONTROLE (volume, mídia, energia). Só sobe se este device
        // estiver pareado — sem token o core recusa a conexão, e ficar tentando
        // seria um loop de 4401 a cada 5s.
        match crate::device_token() {
            Some(token) => {
                let control_url = format!(
                    "{}/api/v1/ws/devices/control/{}?token={}",
                    self.api_url.replace("http", "ws"),
                    urlencoding::encode(&self.device_id),
                    urlencoding::encode(&token)
                );
                let control_app = self.app_handle.clone();
                let core_url = self.api_url.clone();
                let control_task = tokio::spawn(async move {
                    #[cfg(target_os = "macos")]
                    tokio::select! {
                        _ = Self::connect_control_ws(&control_url, &core_url, control_app) => {}
                        _ = crate::notch_host::poll_crew_inbox() => {}
                    }
                    #[cfg(not(target_os = "macos"))]
                    Self::connect_control_ws(&control_url, &core_url, control_app).await;
                });
                *self.control_task.write().await = Some(control_task);
                info!("[DeviceWS] Control channel initiated");
            }
            None => {
                warn!(
                    "[DeviceWS] Sem token de pareamento — canal de controle NÃO subiu. \
                     Gere um código no painel e pareie este dispositivo."
                );
            }
        }

        info!("[DeviceWS] WebSocket connections initiated");
    }

    /// Connect to online status WebSocket
    async fn connect_online_ws(url: &str) {
        loop {
            if let Some(mut canal) = Canal::abrir(url, "Online").await {
                info!("[DeviceWS] Online connection established");
                while let Some(msg) = canal.proxima("Online").await {
                    if let Message::Close(_) = msg {
                        warn!("[DeviceWS] Online connection closed by server");
                        break;
                    }
                }
                canal.fechar();
            }
            tokio::time::sleep(tokio::time::Duration::from_secs(5)).await;
        }
    }

    /// Connect to notifications WebSocket
    async fn connect_notifications_ws(url: &str, app_handle: AppHandle) {
        // Sobrevive às reconexões: é o que reconhece o reenvio do core.
        let mut vistas = Vistas::default();
        loop {
            if let Some(mut canal) = Canal::abrir(url, "Notifications").await {
                info!("[DeviceWS] Notifications connection established");
                while let Some(msg) = canal.proxima("Notifications").await {
                    match msg {
                        Message::Text(text) => match serde_json::from_str::<NeoNotification>(&text) {
                            Ok(notification) => {
                                let id = notification
                                    .id
                                    .as_deref()
                                    .map(str::trim)
                                    .filter(|s| !s.is_empty())
                                    .map(str::to_string);
                                if let Some(id) = id.as_deref() {
                                    if !vistas.primeira_vez(id) {
                                        // O core reenviou porque a confirmação não chegou:
                                        // confirma de novo e não mostra duas vezes.
                                        info!("[DeviceWS] Notification {} already shown: confirming again", id);
                                        let _ = canal.saida.send(Message::Text(ack_text(id).into()));
                                        continue;
                                    }
                                }
                                info!("[DeviceWS] Notification received: {:?}", notification.title);
                                if let Err(e) = app_handle.emit_to("main", "notification", &notification) {
                                    error!("[DeviceWS] Failed to emit notification to main window: {}", e);
                                }
                                // Fila de atenção (neo-core/docs/presence-attention-plan.md §16):
                                // na volta, o que o portão segurou chega com `attention_quiet`
                                // — entra no chat (acima), mas sem popup nem notch: o resumo
                                // da volta já avisou, um popup por item seria a enxurrada que
                                // a fila existe para evitar.
                                let quiet = notification
                                    .payload
                                    .as_ref()
                                    .and_then(|p| p.get("attention_quiet"))
                                    .and_then(|v| v.as_bool())
                                    .unwrap_or(false);
                                // Modo `voice` (§18, F3c): o contato traz a fala pronta;
                                // o notch abre o Live falando e já escuta. O popup sai
                                // também — tem os botões, e fica se a voz falhar.
                                if !quiet {
                                    if let Some(text) = attention_voice_text(&notification) {
                                        info!("[DeviceWS] Attention contact in voice mode: opening Live");
                                        // O bloco do contato no #geral: a resposta cai nele.
                                        let block = notification
                                            .payload
                                            .as_ref()
                                            .and_then(|p| p.get("session_id"))
                                            .and_then(|v| v.as_str());
                                        crate::notch_host::live_greet(&text, block);
                                    }
                                }
                                if quiet {
                                    info!("[DeviceWS] Notification delivered quietly (attention queue)");
                                } else if should_show_notification(&app_handle, &notification) {
                                    // O contato oferece as notícias: as faixas já começam a
                                    // descer, e o "Ouvir" toca na hora (27/11: ~20 s de download).
                                    if offers_news(&notification) {
                                        let user_id = app_handle.state::<AppState>().user_id.clone();
                                        crate::services::noticias_player::prefetch(user_id);
                                    }
                                    // Saudação curta (presence-attention §22): na ilha;
                                    // sem ilha viva, o popup de sempre.
                                    if crate::notch_host::island_greet(&notification) {
                                        info!("[DeviceWS] Attention greeting sent to the island");
                                    } else {
                                        notifications::show_notification(&notification);
                                    }
                                } else {
                                    info!("[DeviceWS] Notification suppressed by desktop context");
                                }
                                // Confirmada depois de tratada: se o app cair no meio, o core reenvia.
                                if let Some(id) = id.as_deref() {
                                    let _ = canal.saida.send(Message::Text(ack_text(id).into()));
                                }
                            }
                            Err(e) => {
                                warn!("[DeviceWS] Failed to parse notification: {} - text: {}", e, text);
                            }
                        },
                        Message::Close(_) => {
                            warn!("[DeviceWS] Notifications connection closed by server");
                            break;
                        }
                        _ => {}
                    }
                }
                canal.fechar();
            }
            tokio::time::sleep(tokio::time::Duration::from_secs(5)).await;
        }
    }

    /// Canal de controle: recebe comandos do core, executa e devolve o resultado.
    ///
    /// Envelope (docs/device-control-plan.md §3):
    ///   core → device   {"id":"c-7f3a","action":"volume_set","args":{"level":30}}
    ///   device → core   {"id":"c-7f3a","ok":true,"result":{"level":30,"muted":false}}
    ///
    /// O `result` carrega o estado REAL medido depois de agir — é o que permite
    /// ao Neo reportar o volume que ficou, e não o que foi pedido.
    async fn connect_control_ws(url: &str, core_url: &str, app_handle: AppHandle) {
        loop {
            if let Some(mut canal) = Canal::abrir(url, "Control").await {
                info!("[DeviceWS] Control connection established");
                // Cada comando roda na SUA tarefa, e as respostas saem pela escritora do
                // canal. Em fila, um `navigate` (até 20 s esperando a página) numa aba
                // segurava o snapshot de qualquer outra — e o `paralelo` do neo-core
                // (docs/browser-multi-aba-plan.md §5.3) virava fila. O core casa a
                // resposta pelo `id`, não pela ordem.
                while let Some(msg) = canal.proxima("Control").await {
                    match msg {
                        Message::Text(text) => {
                            let app = app_handle.clone();
                            let saida = canal.saida.clone();
                            let texto = text.to_string();
                            let core_url = core_url.to_owned();
                            tokio::spawn(async move {
                                if let Some(reply) = Self::handle_control_command(&app, &texto, &core_url).await {
                                    let _ = saida.send(Message::Text(reply.into()));
                                }
                            });
                        }
                        Message::Close(frame) => {
                            // 4401 = "não pareado". Reconectar em loop só
                            // geraria um 4401 a cada 5s para sempre — o
                            // conserto é parear, não insistir.
                            if frame.as_ref().map(|f| u16::from(f.code)) == Some(4401) {
                                error!(
                                    "[DeviceWS] Controle recusado: dispositivo não pareado. \
                                     Gere um código no painel e pareie."
                                );
                                canal.fechar();
                                return;
                            }
                            warn!("[DeviceWS] Control connection closed by server");
                            break;
                        }
                        _ => {}
                    }
                }
                canal.fechar();
            }
            tokio::time::sleep(tokio::time::Duration::from_secs(5)).await;
        }
    }

    /// Executa um comando e monta a resposta. `None` = não responder (ações de
    /// energia: a máquina cai, e o core confirma pela desconexão).
    async fn handle_control_command(app_handle: &AppHandle, text: &str, core_url: &str) -> Option<String> {
        use crate::services::device_control;

        let command: serde_json::Value = match serde_json::from_str(text) {
            Ok(v) => v,
            Err(e) => {
                warn!("[DeviceWS] Control command inválido: {}", e);
                return None;
            }
        };

        let id = command.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let action = command.get("action").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let args = command.get("args").cloned().unwrap_or(serde_json::Value::Null);

        // `claude.read` e `tarefa.status` chegam a cada poucos segundos: fora do info.
        if !matches!(action.as_str(), "claude.read" | "tarefa.status" | "crew.status") {
            info!("[DeviceWS] Control command: {} (id={})", action, id);
        }

        // Energia pede confirmação NESTA máquina — quem está na frente dela é
        // quem decide. Recusar mantém o canal aberto, e o core lê "continua
        // conectado" como cancelamento (§4).
        if matches!(action.as_str(), "suspend" | "shutdown" | "restart") {
            if !Self::confirm_power_action(app_handle, &action).await {
                info!("[DeviceWS] Ação de energia '{}' recusada pelo usuário", action);
                return None;
            }
            let act = action.clone();
            let _ = tauri::async_runtime::spawn_blocking(move || device_control::power(&act)).await;
            return None;
        }

        // Navegador local: assíncrono (socket do open-browser-use + CDP) e fora
        // do spawn_blocking. Ver services/browser_local.rs e
        // neo-core/docs/browser-local-plan.md §3.2.
        if action.starts_with("browser.") {
            let reply = match crate::services::browser_local::execute(&action, &args).await {
                Ok(result) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Err(e) => {
                    warn!("[DeviceWS] {} falhou: {}", action, e);
                    serde_json::json!({ "id": id, "ok": false, "error": e })
                }
            };
            return Some(reply.to_string());
        }

        if action.starts_with("crew.") {
            let reply = match crate::services::crew::execute(&action, args, core_url).await {
                Ok(result) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Err(error) => serde_json::json!({ "id": id, "ok": false, "error": error }),
            };
            return Some(reply.to_string());
        }

        // Claude Code nesta máquina: o core orquestra, aqui só se lança, lê e
        // para. Ver services/claude_cli.rs e neo-core/docs/claude-code-delegation-plan.md §4.
        if action.starts_with("claude.") {
            let reply = match crate::services::claude_cli::execute(app_handle, &action, &args).await {
                Ok(result) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Err(e) => {
                    warn!("[DeviceWS] {} falhou: {}", action, e);
                    serde_json::json!({ "id": id, "ok": false, "error": e })
                }
            };
            return Some(reply.to_string());
        }

        // As conversas do Daniel com o Claude Code e o Codex: listar e ler a
        // última resposta final pelo ID. Só leitura (services/sessoes_agentes.rs,
        // neo-core/docs/progresso-na-retomada-plan.md F3).
        if action.starts_with("sessoes.") {
            let act = action.clone();
            let a = args.clone();
            let outcome = tauri::async_runtime::spawn_blocking(move || {
                crate::services::sessoes_agentes::execute(&act, &a)
            })
            .await;
            let reply = match outcome {
                Ok(Ok(result)) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Ok(Err(e)) => serde_json::json!({ "id": id, "ok": false, "error": e }),
                Err(e) => serde_json::json!({ "id": id, "ok": false, "error": format!("falha: {}", e) }),
            };
            return Some(reply.to_string());
        }

        // Tarefas em segundo plano deste Mac (services/local_jobs.rs): o core só LÊ
        // o estado e PARA. Iniciar não existe por aqui — só vira tarefa o comando que
        // já passou pela política ou pelo card dentro de um turno.
        if action.starts_with("tarefa.") {
            let act = action.clone();
            let a = args.clone();
            let outcome = tauri::async_runtime::spawn_blocking(move || {
                crate::services::local_jobs::execute(&act, &a)
            })
            .await;
            let reply = match outcome {
                Ok(Ok(result)) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Ok(Err(e)) => serde_json::json!({ "id": id, "ok": false, "error": e }),
                Err(e) => serde_json::json!({ "id": id, "ok": false, "error": format!("falha: {}", e) }),
            };
            return Some(reply.to_string());
        }

        // Retrato do trabalho (janelas do VSCode, sessões do Claude): só leitura,
        // pedido pelo core em turno de trabalho. Ver services/trabalho.rs e
        // neo-core/docs/ambiente-de-trabalho-plan.md §6.
        if action.starts_with("trabalho.") {
            let reply = match crate::services::trabalho::execute(&action, &args).await {
                Ok(result) => serde_json::json!({ "id": id, "ok": true, "result": result }),
                Err(e) => {
                    warn!("[DeviceWS] {} falhou: {}", action, e);
                    serde_json::json!({ "id": id, "ok": false, "error": e })
                }
            };
            return Some(reply.to_string());
        }

        let act = action.clone();
        let outcome = tauri::async_runtime::spawn_blocking(move || {
            device_control::execute(&act, &args)
        })
        .await;

        let reply = match outcome {
            Ok(Ok(result)) => serde_json::json!({ "id": id, "ok": true, "result": result }),
            Ok(Err(e)) => serde_json::json!({ "id": id, "ok": false, "error": e }),
            Err(e) => serde_json::json!({
                "id": id,
                "ok": false,
                "error": format!("falha ao executar: {}", e)
            }),
        };
        Some(reply.to_string())
    }

    /// Diálogo nativo de confirmação para desligar/suspender/reiniciar.
    async fn confirm_power_action(app_handle: &AppHandle, action: &str) -> bool {
        use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};

        let (title, body) = match action {
            "suspend" => ("Suspender este computador?", "O Neo pediu para suspender esta máquina."),
            "restart" => ("Reiniciar este computador?", "O Neo pediu para reiniciar esta máquina."),
            _ => ("Desligar este computador?", "O Neo pediu para desligar esta máquina."),
        };

        let app = app_handle.clone();
        // blocking_show trava se rodar na thread principal — mesmo padrão do
        // seletor de arquivos em commands/mod.rs.
        tauri::async_runtime::spawn_blocking(move || {
            app.dialog()
                .message(body)
                .title(title)
                .buttons(MessageDialogButtons::OkCancelCustom(
                    "Confirmar".to_string(),
                    "Cancelar".to_string(),
                ))
                .blocking_show()
        })
        .await
        .unwrap_or(false)
    }

    /// Stop all WebSocket connections
    pub async fn disconnect(&self) {
        info!("[DeviceWS] Disconnecting all connections");

        if let Some(tx) = self.shutdown_tx.write().await.take() {
            let _ = tx.send(()).await;
        }

        if let Some(task) = self.online_task.write().await.take() {
            task.abort();
        }

        if let Some(task) = self.notif_task.write().await.take() {
            task.abort();
        }

        if let Some(task) = self.control_task.write().await.take() {
            task.abort();
        }

        info!("[DeviceWS] All connections stopped");
    }
}

#[cfg(test)]
mod log_sem_credencial_tests {
    use super::sem_token;

    /// Os canais de device recebem o token na QUERY, e estas URLs iam para o log
    /// em nível INFO — terminal, `app.log` em disco, e qualquer screenshot.
    /// Queimou em 2026-09-27, junto com o vazamento pela mensagem de erro.
    #[test]
    fn a_url_logada_nao_carrega_o_token() {
        let com = "ws://127.0.0.1:8000/api/v1/ws/devices/online?device_id=abc&token=SEGREDO";
        let limpo = sem_token(com);
        assert!(!limpo.contains("SEGREDO"));
        // O que serve para diagnosticar CONTINUA no log.
        assert!(limpo.contains("device_id=abc"));
        assert!(limpo.contains("/ws/devices/online"));
    }

    #[test]
    fn token_como_primeiro_parametro_tambem_e_cortado() {
        let com = "ws://127.0.0.1:8000/api/v1/ws/devices/notifications/abc?token=SEGREDO";
        assert!(!sem_token(com).contains("SEGREDO"));
    }

    #[test]
    fn url_sem_token_passa_intacta() {
        let sem = "ws://127.0.0.1:8000/api/v1/ws/devices/online?device_id=abc";
        assert_eq!(sem_token(sem), sem);
    }
}

#[cfg(test)]
mod attention_voice_tests {
    use super::attention_voice_text;
    use crate::notifications::types::NeoNotification;

    fn notif(payload: serde_json::Value) -> NeoNotification {
        serde_json::from_value(serde_json::json!({
            "id": "n1", "kind": "chat_message", "title": "Neo", "body": "Bom dia!",
            "payload": payload,
        }))
        .unwrap()
    }

    /// O contato em `voice` traz a fala pronta; em texto (ou notificação comum),
    /// nada de abrir o Live.
    #[test]
    fn so_o_contato_em_voice_abre_o_live() {
        let voz = notif(serde_json::json!({
            "kind_detail": "attention",
            "attention_voice": {"text": "  Bom dia! Quer ouvir as notícias?  ", "contact_id": "c1"},
        }));
        assert_eq!(attention_voice_text(&voz).as_deref(), Some("Bom dia! Quer ouvir as notícias?"));
        let texto = notif(serde_json::json!({"kind_detail": "attention"}));
        assert_eq!(attention_voice_text(&texto), None);
        let vazio = notif(serde_json::json!({"attention_voice": {"text": "   "}}));
        assert_eq!(attention_voice_text(&vazio), None);
    }
}

#[cfg(test)]
mod bubble_rule_tests {
    use super::shown_in_open_chat;
    use crate::notifications::types::NeoNotification;

    fn notif(kind: &str, payload: serde_json::Value) -> NeoNotification {
        serde_json::from_value(serde_json::json!({
            "id": "n1", "kind": kind, "title": "Neo", "body": "Pronto.", "payload": payload,
        }))
        .unwrap()
    }

    /// Resultado da conversa aberta vira bolha: o popup pode sair com o chat na frente.
    #[test]
    fn resultado_da_conversa_aberta_aparece_no_chat() {
        let n = notif("chat_message", serde_json::json!({"session_id": "s-aberta"}));
        assert!(shown_in_open_chat(&n, "s-aberta"));
    }

    /// De outra conversa (ou tarefa agendada), sem dono ou sem conversa aberta
    /// conhecida: não vira bolha, então o popup não pode ser escondido.
    #[test]
    fn resultado_de_outra_conversa_nao_aparece_no_chat() {
        let outra = notif("chat_message", serde_json::json!({"session_id": "s-outra"}));
        assert!(!shown_in_open_chat(&outra, "s-aberta"));
        let sem_dono = notif("chat_message", serde_json::json!({"session_id": ""}));
        assert!(!shown_in_open_chat(&sem_dono, "s-aberta"));
        let sem_payload = notif("chat_message", serde_json::Value::Null);
        assert!(!shown_in_open_chat(&sem_payload, "s-aberta"));
        let sem_aberta = notif("chat_message", serde_json::json!({"session_id": "s-outra"}));
        assert!(!shown_in_open_chat(&sem_aberta, ""));
    }

    /// Os outros tipos (cartões de missão, WhatsApp) seguem a regra antiga.
    #[test]
    fn outros_tipos_seguem_como_antes() {
        let n = notif("mission_update", serde_json::json!({"session_id": "s-outra"}));
        assert!(shown_in_open_chat(&n, "s-aberta"));
    }
}

#[cfg(test)]
mod entrega_confirmada_tests {
    use super::{ack_text, offers_news, Vistas};
    use crate::notifications::types::NeoNotification;

    #[test]
    fn so_o_contato_com_noticias_baixa_antes() {
        let n = |v: serde_json::Value| -> NeoNotification { serde_json::from_value(v).unwrap() };
        assert!(offers_news(&n(serde_json::json!({"id": "a", "payload": {"attention_island": {"text": "x", "action": "news"}}}))));
        assert!(offers_news(&n(serde_json::json!({"id": "b", "actions": [{"label": "Ouvir resumo", "action_type": "attention_news"}]}))));
        assert!(!offers_news(&n(serde_json::json!({"id": "c", "payload": {"attention_island": {"text": "x"}}}))));
    }

    #[test]
    fn a_confirmacao_tem_o_formato_que_o_core_le() {
        let v: serde_json::Value = serde_json::from_str(&ack_text("a8dac1b0")).unwrap();
        assert_eq!(v, serde_json::json!({"type": "ack", "id": "a8dac1b0"}));
    }

    /// O reenvio do core de algo que já apareceu não vira popup de novo.
    #[test]
    fn reenvio_do_que_ja_apareceu_e_reconhecido() {
        let mut vistas = Vistas::default();
        assert!(vistas.primeira_vez("n1"));
        assert!(vistas.primeira_vez("n2"));
        assert!(!vistas.primeira_vez("n1"));
    }

    #[test]
    fn lembra_so_das_ultimas() {
        let mut vistas = Vistas::default();
        for i in 0..=Vistas::MAX {
            assert!(vistas.primeira_vez(&format!("n{i}")));
        }
        assert!(vistas.primeira_vez("n0")); // a mais velha saiu
        assert!(!vistas.primeira_vez(&format!("n{}", Vistas::MAX)));
    }
}
