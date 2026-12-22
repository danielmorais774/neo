//! A volta do Daniel ao Mac: onde ele parou e o que ficou rodando
//! (neo-core/docs/presence-attention-plan.md §20.5, V3).
//!
//! **Foto na saída, comparação na volta, tudo aqui no Mac.** Quando a presença
//! diz que ele saiu (lock, sono, ou o 1º `idle` de uma pausa), tira uma foto das
//! sessões de agente abertas (Claude Code e Antigravity). Na volta, o core pede
//! `trabalho.retomada` e recebe, por sessão, o que mudou: `finished` (rodava na
//! saída e parou), `running` (ainda roda) ou `last_driven` (a sessão em que ele
//! mexeu por último antes de sair).
//!
//! Sai daqui só título, nome da pasta, fonte e minutos — nunca pedido nem
//! resposta. A foto não sai do Mac: fica em memória e num arquivo do app.

use crate::services::claude_sessoes::{self, Raiz};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

/// Título maior que isto é cortado (o do Claude envelhece e cresce).
const TITULO_MAX: usize = 80;
/// Conversa do Antigravity mexida há mais que isto não entra na foto.
const RECENTE_H: i64 = 12;
/// A foto vale para a volta se foi tirada até isto antes da saída que o core diz.
const FOTO_FOLGA_MS: i64 = 20 * 60 * 1000;
/// "Onde parou" só conta sessão mexida até isto antes da saída.
const DIRIGIDA_MAX_MS: i64 = 3 * 3600 * 1000;

/// Eventos de presença que marcam a saída (o 1º da pausa tira a foto).
const SAIDAS: &[&str] = &[
    "locked", "screen_sleep", "system_sleep", "session_inactive", "screensaver_start", "idle",
];
/// Eventos que mostram que ele voltou: rearmam a foto para a próxima saída.
const VOLTAS: &[&str] = &["unlocked", "resumed", "session_active", "app_opened"];

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Sessao {
    pub fonte: String,
    pub id: String,
    pub titulo: String,
    pub projeto: String,
    pub rodando: bool,
    /// Última atividade (ms): mudança de status no Claude, `last_modified_time` no Antigravity.
    pub atividade_ms: i64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Foto {
    pub em_ms: i64,
    pub sessoes: Vec<Sessao>,
}

static FOTO: Mutex<Option<Foto>> = Mutex::new(None);
static ARMADA: AtomicBool = AtomicBool::new(true);

/// Cada sinal de presença passa por aqui (`presence::submit`). Nunca bloqueia: a
/// foto é tirada numa thread à parte.
pub fn observar(signal: &Value) {
    let Some(ev) = signal.get("event").and_then(Value::as_str) else { return };
    if VOLTAS.contains(&ev) {
        ARMADA.store(true, Ordering::SeqCst);
        return;
    }
    if SAIDAS.contains(&ev) && ARMADA.swap(false, Ordering::SeqCst) {
        tauri::async_runtime::spawn_blocking(|| {
            let foto = tirar_foto(claude_sessoes::agora_ms());
            log::info!("[retomada] foto da saída: {} sessão(ões)", foto.sessoes.len());
            guardar(foto);
        });
    }
}

/// `trabalho.retomada {since_ms}`: o que mudou desde a saída.
pub fn retomada(args: &Value) -> Result<Value, String> {
    let saida = args.get("since_ms").and_then(Value::as_i64).unwrap_or(0);
    let agora = claude_sessoes::agora_ms();
    let atual = tirar_foto(agora);
    let foto = carregar().filter(|f| f.em_ms >= saida - FOTO_FOLGA_MS && f.em_ms <= agora);
    let sessoes = comparar(foto.as_ref(), &atual.sessoes, saida, agora);
    Ok(json!({"ok": true, "foto": foto.is_some(), "sessoes": sessoes}))
}

/// Puro: as sessões da volta, cada uma com o que mudou.
pub fn comparar(foto: Option<&Foto>, atual: &[Sessao], saida_ms: i64, agora_ms: i64) -> Vec<Value> {
    let antes = foto.map(|f| f.sessoes.as_slice()).unwrap_or(atual);
    let rodava = |s: &Sessao| antes.iter().any(|a| a.fonte == s.fonte && a.id == s.id && a.rodando);
    let mut out: Vec<Value> = Vec::new();
    let mut vistas: Vec<(String, String)> = Vec::new();
    let item = |s: &Sessao, change: &str, out: &mut Vec<Value>| {
        out.push(json!({
            "fonte": s.fonte,
            "titulo": s.titulo,
            "projeto": s.projeto,
            "change": change,
            "minutos": ((agora_ms - s.atividade_ms).max(0) / 60_000),
        }));
    };
    for s in atual {
        let change = if foto.is_some() && rodava(s) && !s.rodando {
            "finished"
        } else if s.rodando {
            "running"
        } else {
            continue;
        };
        item(s, change, &mut out);
        vistas.push((s.fonte.clone(), s.id.clone()));
    }
    // Onde ele parou: a sessão mexida por último antes da saída (e não muito antes).
    let dirigida = antes
        .iter()
        .filter(|s| s.atividade_ms <= saida_ms + 120_000 && saida_ms - s.atividade_ms <= DIRIGIDA_MAX_MS)
        .max_by_key(|s| s.atividade_ms);
    if let Some(s) = dirigida {
        if !vistas.iter().any(|(f, i)| *f == s.fonte && *i == s.id) {
            item(s, "last_driven", &mut out);
        }
    }
    out
}

// ── a foto ───────────────────────────────────────────────────────────────

pub fn tirar_foto(agora: i64) -> Foto {
    let mut sessoes = claude_code(agora);
    sessoes.extend(antigravity(agora));
    Foto { em_ms: agora, sessoes }
}

fn corta(texto: &str) -> String {
    let limpo = texto.split_whitespace().collect::<Vec<_>>().join(" ");
    if limpo.chars().count() <= TITULO_MAX {
        return limpo;
    }
    let mut curto: String = limpo.chars().take(TITULO_MAX - 1).collect();
    curto.push('…');
    curto
}

fn nome_da_pasta(caminho: &str) -> String {
    Path::new(caminho.trim_end_matches('/'))
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or_default()
        .to_string()
}

/// As sessões VIVAS do Claude Code, fora as tarefas do próprio Neo e as vazias.
fn claude_code(agora: i64) -> Vec<Sessao> {
    let Some(raiz) = Raiz::do_usuario() else { return Vec::new() };
    claude_sessoes::fichas_vivas(&raiz, &Value::Null, agora)
        .into_iter()
        .filter(|f| !f.tarefa_do_neo && !f.vazia())
        .map(|f| Sessao {
            fonte: "claude_code".into(),
            titulo: corta(f.titulo.as_deref().or(f.ultimos_pedidos.last().map(String::as_str)).unwrap_or("")),
            projeto: f.pasta.as_deref().map(nome_da_pasta).unwrap_or_default(),
            rodando: f.status == "busy",
            atividade_ms: agora - f.ultimo_uso_min * 60_000,
            id: f.session_id,
        })
        .filter(|s| !s.titulo.is_empty())
        .collect()
}

fn banco_do_antigravity() -> Option<PathBuf> {
    let p = dirs::home_dir()?.join(".gemini").join("antigravity").join("conversation_summaries.db");
    p.exists().then_some(p)
}

/// "2026-11-25 23:34:46.23685+00:00" → ms.
fn ms_da_data(texto: &str) -> Option<i64> {
    chrono::DateTime::parse_from_str(texto, "%Y-%m-%d %H:%M:%S%.f%:z")
        .ok()
        .map(|d| d.timestamp_millis())
}

/// As conversas do Antigravity mexidas nas últimas `RECENTE_H` horas. Pelo
/// `sqlite3` do sistema (sem dependência nova no app), aberto como IMUTÁVEL: com
/// o Antigravity aberto, `-readonly` dá "unable to open database file (14)" —
/// a trava é dele (medido 26/11, `journal_mode=delete`). Imutável não trava nem
/// escreve nada; ler no meio de uma escrita no máximo devolve lixo, e aí a lista
/// sai vazia.
fn antigravity(agora: i64) -> Vec<Sessao> {
    let Some(banco) = banco_do_antigravity() else { return Vec::new() };
    let sql = "SELECT conversation_id, title, workspace_uris, status, not_fully_idle, last_modified_time \
               FROM conversation_summaries WHERE killed = 0 AND title != '' \
               ORDER BY last_modified_time DESC LIMIT 15";
    let saida = Command::new("/usr/bin/sqlite3")
        .arg("-json")
        .arg(format!("file:{}?immutable=1", banco.display()))
        .arg(sql)
        .stdin(Stdio::null())
        .output();
    let Ok(saida) = saida else { return Vec::new() };
    if !saida.status.success() {
        return Vec::new();
    }
    let linhas: Vec<Value> = serde_json::from_slice(&saida.stdout).unwrap_or_default();
    linhas_do_antigravity(&linhas, agora)
}

/// Puro: as linhas do `sqlite3 -json` → sessões.
pub fn linhas_do_antigravity(linhas: &[Value], agora: i64) -> Vec<Sessao> {
    linhas
        .iter()
        .filter_map(|l| {
            let mexida = ms_da_data(l.get("last_modified_time")?.as_str()?)?;
            if agora - mexida > RECENTE_H * 3600 * 1000 {
                return None;
            }
            let uris: Vec<String> = l
                .get("workspace_uris")
                .and_then(Value::as_str)
                .and_then(|t| serde_json::from_str(t).ok())
                .unwrap_or_default();
            let projeto = uris
                .first()
                .map(|u| nome_da_pasta(u.trim_start_matches("file://")))
                .unwrap_or_default();
            let parado = l.get("status").and_then(Value::as_str) == Some("CASCADE_RUN_STATUS_IDLE")
                && l.get("not_fully_idle").and_then(Value::as_i64).unwrap_or(0) == 0;
            Some(Sessao {
                fonte: "antigravity".into(),
                id: l.get("conversation_id")?.as_str()?.to_string(),
                titulo: corta(l.get("title")?.as_str()?),
                projeto,
                rodando: !parado,
                atividade_ms: mexida,
            })
        })
        .collect()
}

// ── guardar e ler ────────────────────────────────────────────────────────

fn arquivo() -> Option<PathBuf> {
    Some(dirs::data_local_dir()?.join("com.neo.desktop").join("work_snapshot.json"))
}

fn guardar(foto: Foto) {
    if let Some(p) = arquivo() {
        let _ = p.parent().map(std::fs::create_dir_all);
        if let Ok(texto) = serde_json::to_string(&foto) {
            let _ = std::fs::write(&p, texto);
        }
    }
    if let Ok(mut slot) = FOTO.lock() {
        *slot = Some(foto);
    }
}

/// A foto da memória; sem ela (o app reiniciou durante a ausência), a do arquivo.
fn carregar() -> Option<Foto> {
    if let Some(f) = FOTO.lock().ok().and_then(|g| g.clone()) {
        return Some(f);
    }
    let texto = std::fs::read_to_string(arquivo()?).ok()?;
    serde_json::from_str(&texto).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(fonte: &str, id: &str, rodando: bool, atividade_ms: i64) -> Sessao {
        Sessao {
            fonte: fonte.into(),
            id: id.into(),
            titulo: format!("sessão {id}"),
            projeto: "neo".into(),
            rodando,
            atividade_ms,
        }
    }

    const SAIDA: i64 = 1_000_000_000;
    const AGORA: i64 = SAIDA + 2 * 3600 * 1000;

    fn changes(v: &[Value]) -> Vec<(String, String)> {
        v.iter()
            .map(|x| (x["titulo"].as_str().unwrap().to_string(), x["change"].as_str().unwrap().to_string()))
            .collect()
    }

    #[test]
    fn terminou_enquanto_ele_estava_fora_e_onde_parou() {
        let foto = Foto {
            em_ms: SAIDA,
            sessoes: vec![
                s("claude_code", "a", true, SAIDA - 60_000),
                s("claude_code", "b", false, SAIDA - 30_000),
                s("antigravity", "c", false, SAIDA - 5 * 3600 * 1000),
            ],
        };
        let atual = vec![
            s("claude_code", "a", false, SAIDA + 3_600_000),
            s("claude_code", "b", false, SAIDA - 30_000),
            s("antigravity", "c", false, SAIDA - 5 * 3600 * 1000),
        ];
        let out = comparar(Some(&foto), &atual, SAIDA, AGORA);
        assert_eq!(
            changes(&out),
            vec![("sessão a".into(), "finished".into()), ("sessão b".into(), "last_driven".into())]
        );
        assert_eq!(out[0]["minutos"], 60);
    }

    #[test]
    fn ainda_rodando_e_sem_foto_nao_inventa_terminou() {
        let atual = vec![s("claude_code", "a", true, AGORA - 60_000), s("claude_code", "b", false, SAIDA - 10_000)];
        let out = comparar(None, &atual, SAIDA, AGORA);
        assert_eq!(
            changes(&out),
            vec![("sessão a".into(), "running".into()), ("sessão b".into(), "last_driven".into())]
        );
    }

    #[test]
    fn sessao_antiga_nao_e_onde_ele_parou() {
        let atual = vec![s("claude_code", "x", false, SAIDA - 4 * 3600 * 1000)];
        assert!(comparar(None, &atual, SAIDA, AGORA).is_empty());
    }

    #[test]
    fn linhas_do_antigravity_viram_sessoes() {
        let agora = ms_da_data("2026-11-26 01:00:00.0+00:00").unwrap();
        let linhas = vec![
            json!({"conversation_id": "fc75", "title": "Prototipagem de Novos Temas para Notch Island",
                   "workspace_uris": "[\"file:///Users/usuario/Documents/projects/neo\"]",
                   "status": "CASCADE_RUN_STATUS_IDLE", "not_fully_idle": 0,
                   "last_modified_time": "2026-11-25 23:34:46.23685+00:00"}),
            json!({"conversation_id": "old", "title": "Antiga", "workspace_uris": "[]",
                   "status": "CASCADE_RUN_STATUS_IDLE", "not_fully_idle": 0,
                   "last_modified_time": "2026-11-20 10:00:00.0+00:00"}),
            json!({"conversation_id": "run", "title": "Rodando", "workspace_uris": "[]",
                   "status": "CASCADE_RUN_STATUS_RUNNING", "not_fully_idle": 1,
                   "last_modified_time": "2026-11-26 00:59:00.0+00:00"}),
        ];
        let out = linhas_do_antigravity(&linhas, agora);
        assert_eq!(out.len(), 2);
        assert_eq!((out[0].projeto.as_str(), out[0].rodando), ("neo", false));
        assert!(out[1].rodando);
    }

    /// Mede a foto DESTE Mac (à mão: `cargo test --lib foto_real -- --ignored --nocapture`).
    #[test]
    #[ignore]
    fn foto_real_do_mac() {
        let t = std::time::Instant::now();
        let agora = claude_sessoes::agora_ms();
        let foto = tirar_foto(agora);
        eprintln!("foto em {:?}: {} sessão(ões)", t.elapsed(), foto.sessoes.len());
        for s in &foto.sessoes {
            eprintln!("  {} | {} | rodando={} | {} min | {}", s.fonte, s.projeto, s.rodando,
                      (agora - s.atividade_ms) / 60_000, s.titulo);
        }
        let saida = agora - 10 * 60_000;
        eprintln!("retomada (saída há 10 min, sem foto): {:?}", comparar(None, &foto.sessoes, saida, agora));
    }

    #[test]
    fn observar_tira_uma_foto_por_saida() {
        ARMADA.store(true, Ordering::SeqCst);
        assert!(ARMADA.swap(false, Ordering::SeqCst));
        assert!(!ARMADA.load(Ordering::SeqCst));
        observar(&json!({"event": "resumed"}));
        assert!(ARMADA.load(Ordering::SeqCst));
    }
}
