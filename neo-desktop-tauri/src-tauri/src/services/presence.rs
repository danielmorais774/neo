//! Sinais de presença do Mac → neo-core (docs/presence-attention-plan.md §3.2, F0).
//!
//! O `NeoNotchHost.swift` observa o macOS (unlock, lock, tela, sono, ociosidade,
//! mic, tela cheia) e manda `{"type":"presence","event":…}` pelo stdout; o
//! `notch_host.rs` entrega aqui. Este módulo:
//!
//! - manda `app_opened` no boot (abrir o app também é presença);
//! - descarta o sinal IDÊNTICO (mesmo evento, mesmo contexto) repetido dentro de
//!   `debounce_s` — e só ele. Na F0 `screen_wake` + `unlocked` NÃO viram um
//!   sinal só: a ordem crua é justamente o que se quer medir ("existe
//!   `screen_wake` sem unlock?"). Juntar é trabalho da máquina de estados (F1);
//! - faz `POST /api/v1/presence/signal` em lote, com o token do aparelho;
//! - guarda em memória o que falhou (até `buffer_max`, o mais velho sai) e
//!   reenvia. Depois do sono, a rede volta segundos depois do `system_wake`: é o
//!   caso comum. Quem marca o sinal atrasado como `late` é o core;
//! - aplica a config que volta em cada resposta (o core lê `[presence]` do
//!   `neo.toml`) e repassa ao notch a parte da amostragem.
//!
//! Com a flag desligada no core (`enabled=false`), descarta e só volta a
//! perguntar depois de `heartbeat_s`. Aparelho não pareado: descarta calado.

use std::collections::VecDeque;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use log::{info, warn};
use serde_json::{json, Value};
use tokio::sync::mpsc;

/// Os números de `[presence]`. Os padrões são os mesmos do `neo.toml`: valem
/// até a primeira resposta do core.
#[derive(Clone, Debug, PartialEq)]
struct Config {
    sample_s: f64,
    idle_sample_s: f64,
    idle_emit_s: f64,
    heartbeat_s: f64,
    debounce_s: f64,
    buffer_max: usize,
    /// Uso de apps (§20.8): sem input há mais que isto, o tempo para de contar.
    usage_idle_s: f64,
    /// De quanto em quanto tempo o notch manda o `app_usage`; 0 = desligado.
    usage_flush_s: f64,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            sample_s: 30.0,
            idle_sample_s: 2.0,
            idle_emit_s: 60.0,
            heartbeat_s: 600.0,
            debounce_s: 2.0,
            buffer_max: 50,
            usage_idle_s: 120.0,
            // Desligado até o core dizer o contrário (core sem a V2 não grava o balde).
            usage_flush_s: 0.0,
        }
    }
}

impl Config {
    fn merged(&self, raw: &Value) -> Self {
        let num = |key: &str, atual: f64| {
            raw.get(key)
                .and_then(Value::as_f64)
                .filter(|v| v.is_finite() && *v >= 0.0)
                .unwrap_or(atual)
        };
        Self {
            sample_s: num("sample_s", self.sample_s),
            idle_sample_s: num("idle_sample_s", self.idle_sample_s),
            idle_emit_s: num("idle_emit_s", self.idle_emit_s),
            heartbeat_s: num("heartbeat_s", self.heartbeat_s),
            debounce_s: num("debounce_s", self.debounce_s),
            buffer_max: raw
                .get("buffer_max")
                .and_then(Value::as_u64)
                .filter(|v| *v > 0)
                .map(|v| v as usize)
                .unwrap_or(self.buffer_max),
            usage_idle_s: num("usage_idle_s", self.usage_idle_s),
            usage_flush_s: num("usage_flush_s", self.usage_flush_s),
        }
    }

    /// A parte que o notch usa (amostragem). Debounce e buffer ficam aqui.
    fn notch_message(&self) -> Value {
        json!({
            "type": "presence_config",
            "sample_s": self.sample_s,
            "idle_sample_s": self.idle_sample_s,
            "idle_emit_s": self.idle_emit_s,
            "heartbeat_s": self.heartbeat_s,
            "usage_idle_s": self.usage_idle_s,
            "usage_flush_s": self.usage_flush_s,
        })
    }
}

/// Primeiro reenvio depois de uma falha; dobra a cada falha seguida até o teto.
const RETRY_FIRST: Duration = Duration::from_secs(15);
const RETRY_MAX: Duration = Duration::from_secs(120);
const HTTP_TIMEOUT: Duration = Duration::from_secs(10);

static TX: OnceLock<mpsc::UnboundedSender<Value>> = OnceLock::new();
/// Última config mandada ao notch: reenviada quando ele (re)sobe.
static NOTCH_CONFIG: Mutex<Option<Value>> = Mutex::new(None);

fn now_s() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

/// Sobe o worker e manda `app_opened`. Chamar uma vez, no `setup` do app.
pub fn start() {
    let (tx, rx) = mpsc::unbounded_channel();
    if TX.set(tx).is_err() {
        return;
    }
    tauri::async_runtime::spawn(worker(rx));
    submit(json!({ "event": "app_opened", "ts": now_s() }));
}

/// Um sinal do notch (`{"type":"presence","event":…}`) ou do próprio app.
pub fn submit(signal: Value) {
    // A saída tira a foto das sessões de agente; a volta rearma (§20.5).
    crate::services::retomada::observar(&signal);
    if let Some(tx) = TX.get() {
        let _ = tx.send(signal);
    }
}

/// O notch (re)subiu: devolve a ele a config que o core mandou por último.
pub fn on_notch_ready() {
    let msg = NOTCH_CONFIG.lock().ok().and_then(|g| g.clone());
    if let Some(msg) = msg {
        crate::notch_host::send_presence_config(&msg);
    }
}

enum Flush {
    /// Entregue (ou descartado de propósito). Buffer já atualizado.
    Done,
    /// Rede ou core fora: tenta de novo depois.
    Retry,
}

struct Worker {
    client: reqwest::Client,
    cfg: Config,
    buffer: VecDeque<Value>,
    last: Option<(String, Instant)>,
    retry_at: Option<Instant>,
    backoff: Duration,
    disabled_until: Option<Instant>,
    warned_unpaired: bool,
    warned_disabled: bool,
}

impl Worker {
    /// Entra no buffer, salvo se for repetição imediata do anterior.
    fn accept(&mut self, mut signal: Value) -> bool {
        let Some(event) = signal.get("event").and_then(Value::as_str).map(str::to_string) else {
            return false;
        };
        if event.is_empty() {
            return false;
        }
        if self.disabled_until.is_some_and(|at| Instant::now() < at) {
            return false;
        }
        let context = signal.get("context").map(Value::to_string).unwrap_or_default();
        let key = format!("{event}|{context}");
        let janela = Duration::from_secs_f64(self.cfg.debounce_s);
        if let Some((anterior, quando)) = &self.last {
            if *anterior == key && quando.elapsed() < janela {
                return false;
            }
        }
        self.last = Some((key, Instant::now()));
        if let Some(obj) = signal.as_object_mut() {
            obj.remove("type");
        }
        self.buffer.push_back(signal);
        let mut descartados = 0;
        while self.buffer.len() > self.cfg.buffer_max {
            self.buffer.pop_front();
            descartados += 1;
        }
        if descartados > 0 {
            warn!("[presence] buffer cheio: {descartados} sinal(is) mais velho(s) descartado(s)");
        }
        true
    }

    fn apply_config(&mut self, raw: &Value) {
        let novo = self.cfg.merged(raw);
        if novo == self.cfg && NOTCH_CONFIG.lock().map(|g| g.is_some()).unwrap_or(false) {
            return;
        }
        self.cfg = novo;
        let msg = self.cfg.notch_message();
        if let Ok(mut slot) = NOTCH_CONFIG.lock() {
            *slot = Some(msg.clone());
        }
        crate::notch_host::send_presence_config(&msg);
    }

    async fn flush(&mut self) -> Flush {
        if self.buffer.is_empty() {
            return Flush::Done;
        }
        if crate::device_token().is_none() {
            if !self.warned_unpaired {
                info!("[presence] aparelho não pareado: sinais descartados");
                self.warned_unpaired = true;
            }
            self.buffer.clear();
            return Flush::Done;
        }
        let n = self.buffer.len().min(self.cfg.buffer_max);
        let batch: Vec<Value> = self.buffer.iter().take(n).cloned().collect();
        let url = format!("{}/api/v1/presence/signal", crate::commands::neo_core_http_url());
        let req = crate::with_device_token(self.client.post(url)).json(&json!({ "signals": batch }));
        let resp = match req.send().await {
            Ok(r) => r,
            Err(err) => {
                warn!("[presence] core fora ({} na fila): {}", self.buffer.len(), crate::erro_sem_url(err));
                return Flush::Retry;
            }
        };
        let status = resp.status();
        if status.is_server_error() || status.as_u16() == 429 {
            warn!("[presence] core respondeu {status} ({} na fila)", self.buffer.len());
            return Flush::Retry;
        }
        if !status.is_success() {
            // 401 = token recusado; 4xx = lote que o core nunca vai aceitar.
            // Reenviar seria laço: descarta o lote e segue.
            warn!("[presence] core recusou o lote ({status}): {n} sinal(is) descartado(s)");
            self.buffer.drain(..n);
            return Flush::Done;
        }
        let body: Value = resp.json().await.unwrap_or(Value::Null);
        self.buffer.drain(..n);
        if let Some(cfg) = body.get("config") {
            self.apply_config(cfg);
        }
        if body.get("enabled").and_then(Value::as_bool) == Some(false) {
            if !self.warned_disabled {
                info!("[presence] NEO_PRESENCE_ENABLED desligado no core: descartando sinais");
                self.warned_disabled = true;
            }
            self.buffer.clear();
            self.disabled_until =
                Some(Instant::now() + Duration::from_secs_f64(self.cfg.heartbeat_s));
        } else {
            self.disabled_until = None;
            self.warned_disabled = false;
        }
        Flush::Done
    }
}

async fn worker(mut rx: mpsc::UnboundedReceiver<Value>) {
    let client = match reqwest::Client::builder().timeout(HTTP_TIMEOUT).build() {
        Ok(c) => c,
        Err(err) => {
            warn!("[presence] sem cliente HTTP: {err}");
            return;
        }
    };
    let mut w = Worker {
        client,
        cfg: Config::default(),
        buffer: VecDeque::new(),
        last: None,
        retry_at: None,
        backoff: RETRY_FIRST,
        disabled_until: None,
        warned_unpaired: false,
        warned_disabled: false,
    };

    loop {
        let espera = w.retry_at.filter(|_| !w.buffer.is_empty());
        let chegou = match espera {
            Some(at) => tokio::select! {
                m = rx.recv() => match m { Some(s) => Some(s), None => break },
                _ = tokio::time::sleep_until(at.into()) => None,
            },
            None => match rx.recv().await {
                Some(s) => Some(s),
                None => break,
            },
        };

        if let Some(signal) = chegou {
            if !w.accept(signal) {
                continue;
            }
            // Junta o que já está na fila do canal num lote só.
            while let Ok(mais) = rx.try_recv() {
                w.accept(mais);
            }
            // Em backoff, o sinal novo só espera a vez: martelar o core fora
            // do ar (ou a rede que ainda não voltou do sono) não adianta.
            if w.retry_at.is_some_and(|at| Instant::now() < at) {
                continue;
            }
        }

        match w.flush().await {
            Flush::Done => {
                w.retry_at = None;
                w.backoff = RETRY_FIRST;
            }
            Flush::Retry => {
                w.retry_at = Some(Instant::now() + w.backoff);
                w.backoff = (w.backoff * 2).min(RETRY_MAX);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn worker_de_teste() -> Worker {
        Worker {
            client: reqwest::Client::new(),
            cfg: Config::default(),
            buffer: VecDeque::new(),
            last: None,
            retry_at: None,
            backoff: RETRY_FIRST,
            disabled_until: None,
            warned_unpaired: false,
            warned_disabled: false,
        }
    }

    #[test]
    fn repeticao_imediata_identica_cai_mas_contexto_novo_passa() {
        let mut w = worker_de_teste();
        let ctx = json!({"fullscreen": false});
        assert!(w.accept(json!({"type": "presence", "event": "unlocked", "context": ctx})));
        assert!(!w.accept(json!({"type": "presence", "event": "unlocked", "context": ctx})));
        assert!(w.accept(json!({"type": "presence", "event": "unlocked", "context": {"fullscreen": true}})));
        assert!(w.accept(json!({"type": "presence", "event": "screen_wake"})));
        assert_eq!(w.buffer.len(), 3);
        assert!(w.buffer[0].get("type").is_none(), "o tipo do IPC não vai para o core");
    }

    #[test]
    fn buffer_cheio_descarta_o_mais_velho() {
        let mut w = worker_de_teste();
        w.cfg.buffer_max = 2;
        w.cfg.debounce_s = 0.0;
        for ev in ["locked", "unlocked", "idle"] {
            w.accept(json!({"event": ev}));
        }
        let eventos: Vec<_> = w.buffer.iter().map(|s| s["event"].as_str().unwrap()).collect();
        assert_eq!(eventos, ["unlocked", "idle"]);
    }

    #[test]
    fn sem_evento_ou_com_flag_desligada_nao_entra() {
        let mut w = worker_de_teste();
        assert!(!w.accept(json!({"type": "presence"})));
        w.disabled_until = Some(Instant::now() + Duration::from_secs(60));
        assert!(!w.accept(json!({"event": "unlocked"})));
        assert!(w.buffer.is_empty());
    }

    #[test]
    fn config_do_core_mescla_e_ignora_lixo() {
        let cfg = Config::default().merged(&json!({
            "sample_s": 15.0, "buffer_max": 80, "debounce_s": -1, "heartbeat_s": "x"
        }));
        assert_eq!(cfg.sample_s, 15.0);
        assert_eq!(cfg.buffer_max, 80);
        assert_eq!(cfg.debounce_s, 2.0);
        assert_eq!(cfg.heartbeat_s, 600.0);
        // Uso de apps: desligado até o core mandar o passo; depois vai ao notch.
        assert_eq!(cfg.usage_flush_s, 0.0);
        let usado = cfg.merged(&json!({"usage_idle_s": 90.0, "usage_flush_s": 300.0}));
        assert_eq!((usado.usage_idle_s, usado.usage_flush_s), (90.0, 300.0));
        assert_eq!(usado.notch_message()["usage_flush_s"], 300.0);
    }
}
