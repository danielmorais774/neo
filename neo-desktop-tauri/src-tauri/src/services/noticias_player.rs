//! Tool `player_noticias`: o player do resumo de notícias no notch do Mac.
//!
//! docs/noticias-plan.md §15.7. O SERVIDOR escolhe o que toca
//! (`GET /api/v1/noticias/faixas`); aqui as faixas são baixadas para o cache
//! (`~/Library/Caches/com.neo.desktop/noticias/<file_id>.<ext>`) e o notch toca
//! arquivo local — sem link assinado nem rede no meio da faixa. O resultado da
//! tool é o estado do player (faixa atual + lista numerada de títulos): é dele que
//! sai "repete a do STF" sem o servidor guardar nada sobre este Mac.

use log::warn;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Quanto esperar o `player_state` do notch depois de um comando.
const ESPERA_ESTADO: Duration = Duration::from_secs(3);
/// Faixas baixadas ao mesmo tempo. Uma por vez, as 18 do resumo levavam ~20 s no
/// "Ouvir" (27/11): o áudio só começa depois da última.
const DOWNLOADS_JUNTOS: usize = 6;
/// Uma preparação por vez: o "baixar antes" (`prefetch`) e o "Ouvir" não baixam
/// a mesma faixa duas vezes; quem chega depois só acha o cache pronto.
static PREPARO: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
/// O File Store guarda as faixas por 7 dias (`retention="temp"`); o cache segue.
const VALIDADE_CACHE: Duration = Duration::from_secs(7 * 24 * 3600);
const ACOES: &[&str] = &[
    "tocar", "pausar", "continuar", "proxima", "anterior", "faixa", "categoria", "estado", "parar",
    "enfileirar", "tirar",
];

/// Este cliente tem um player para comandar? (macOS com o notch rodando)
pub fn disponivel() -> bool {
    crate::notch_host::player_disponivel()
}

/// Resumo de uma linha do estado, para o metadata do turno (`noticias_player_estado`).
/// `None` quando não há lista carregada — aí o core nem põe a tool na mesa.
pub fn estado_para_metadata() -> Option<String> {
    let e = crate::notch_host::player_snapshot()?;
    if !e.get("carregado").and_then(Value::as_bool).unwrap_or(false) {
        return None;
    }
    let total = e.get("faixas").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
    let faixa = e.get("faixa").and_then(Value::as_i64).unwrap_or(0);
    let titulo = e.get("titulo").and_then(Value::as_str).unwrap_or("");
    let modo = if e.get("tocando").and_then(Value::as_bool).unwrap_or(false) {
        "tocando"
    } else {
        "pausado"
    };
    let a_seguir: Vec<String> = e
        .get("a_seguir")
        .and_then(Value::as_array)
        .map(|a| a.iter().take(5).filter_map(Value::as_i64).map(|n| n.to_string()).collect())
        .unwrap_or_default();
    let fila = if a_seguir.is_empty() {
        "fila vazia".to_string()
    } else {
        format!("a seguir: {}", a_seguir.join(", "))
    };
    Some(format!("{modo} faixa {faixa} de {total}: {titulo} ({fila})"))
}

/// Executa a tool. Sempre devolve um JSON com `status` (ok | sem_player | erro):
/// quem decide o que dizer ao usuário é o core.
pub async fn run(args: &Value, user_id: &str) -> Value {
    let acao = args.get("acao").and_then(Value::as_str).unwrap_or("estado");
    if !ACOES.contains(&acao) {
        return json!({"status": "erro", "message": format!("ação desconhecida: {acao}")});
    }
    if !disponivel() {
        return json!({"status": "sem_player"});
    }
    let msg = if acao == "tocar" || acao == "categoria" {
        let categorias: Vec<String> = args
            .get("categorias")
            .and_then(Value::as_array)
            .map(|a| a.iter().filter_map(|v| v.as_str().map(str::to_string)).collect())
            .unwrap_or_default();
        match preparar(&categorias, user_id).await {
            // O notch tira da lista o que já foi ouvido e, se a faixa atual é
            // destas categorias, segue nela; `incluir_ouvidas` = "do começo".
            Ok(faixas) => json!({
                "type": "player_load",
                "faixas": faixas,
                "inicio": 0,
                "incluir_ouvidas": args.get("incluir_ouvidas").and_then(Value::as_bool).unwrap_or(false),
            }),
            Err(e) => return json!({"status": "erro", "message": e}),
        }
    } else {
        let mut m = json!({"type": "player_cmd", "acao": acao});
        if let Some(n) = args.get("faixa").and_then(Value::as_i64) {
            m["faixa"] = json!(n);
        }
        // enfileirar/tirar: números do catálogo e onde pôr ("proxima" | "fim").
        if let Some(ns) = args.get("faixas").and_then(Value::as_array) {
            m["faixas"] = json!(ns.iter().filter_map(Value::as_i64).collect::<Vec<_>>());
        }
        if let Some(onde) = args.get("onde").and_then(Value::as_str) {
            m["onde"] = json!(onde);
        }
        m
    };
    match crate::notch_host::player_enviar(msg, ESPERA_ESTADO).await {
        Some(estado) => resultado(&estado),
        None => json!({"status": "erro", "message": "o player do notch não respondeu em 3 s"}),
    }
}

/// Uma faixa da lista do servidor no cache local (baixa se faltar). `None` = fica
/// de fora (id estranho, download ou gravação falhou); o resto toca.
async fn faixa_no_cache(dir: &Path, f: Value) -> Option<Value> {
    let id = f.get("file_id").and_then(Value::as_str).unwrap_or_default();
    if !id_seguro(id) {
        return None;
    }
    let nome = f.get("nome").and_then(Value::as_str).unwrap_or_default();
    let caminho = dir.join(format!("{id}.{}", extensao(nome)));
    if !caminho.exists() {
        let bytes = match crate::commands::fetch_generated_file_bytes(id).await {
            Ok(b) => b,
            Err(e) => {
                warn!("[noticias] não baixou a faixa {id}: {e}");
                return None;
            }
        };
        // Grava ao lado e renomeia: o player nunca acha uma faixa pela metade.
        let parcial = dir.join(format!("{id}.part"));
        if let Err(e) = tokio::fs::write(&parcial, bytes).await {
            warn!("[noticias] não gravou a faixa {id}: {e}");
            return None;
        }
        if let Err(e) = tokio::fs::rename(&parcial, &caminho).await {
            warn!("[noticias] não gravou a faixa {id}: {e}");
            return None;
        }
    }
    Some(json!({
        "caminho": caminho.to_string_lossy(),
        "titulo": f.get("titulo").cloned().unwrap_or(json!("")),
        "categoria": f.get("categoria").cloned().unwrap_or(json!("")),
        "segundos": f.get("segundos").cloned().unwrap_or(json!(0)),
    }))
}

fn resultado(e: &Value) -> Value {
    json!({
        "status": "ok",
        "tocando": e.get("tocando").cloned().unwrap_or(json!(false)),
        "repetindo": e.get("repetindo").cloned().unwrap_or(json!(false)),
        "em_andamento": e.get("em_andamento").cloned().unwrap_or(json!(false)),
        "a_seguir": e.get("a_seguir").cloned().unwrap_or(json!([])),
        "faixa": e.get("faixa").cloned().unwrap_or(json!(0)),
        "titulo": e.get("titulo").cloned().unwrap_or(Value::Null),
        "categoria": e.get("categoria").cloned().unwrap_or(Value::Null),
        "posicao_s": e.get("posicao_s").cloned().unwrap_or(json!(0)),
        "faixas": e.get("faixas").cloned().unwrap_or(json!([])),
    })
}

fn cache_dir() -> Result<PathBuf, String> {
    dirs::cache_dir()
        .map(|d| d.join("com.neo.desktop").join("noticias"))
        .ok_or_else(|| "sem pasta de cache neste sistema".to_string())
}

/// O id vira nome de arquivo: só o que um UUID tem (nada de `/` nem `..`).
fn id_seguro(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
}

/// Extensão a partir do nome que o core devolve (mp3 com ffmpeg, wav sem).
fn extensao(nome: &str) -> String {
    Path::new(nome)
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .filter(|e| !e.is_empty() && e.len() <= 5 && e.chars().all(|c| c.is_ascii_alphanumeric()))
        .unwrap_or_else(|| "mp3".to_string())
}

async fn limpar_cache(dir: &Path) {
    let Ok(mut entradas) = tokio::fs::read_dir(dir).await else {
        return;
    };
    while let Ok(Some(e)) = entradas.next_entry().await {
        let velho = e
            .metadata()
            .await
            .ok()
            .and_then(|m| m.modified().ok())
            .and_then(|t| t.elapsed().ok())
            .map(|idade| idade > VALIDADE_CACHE)
            .unwrap_or(false);
        if velho {
            let _ = tokio::fs::remove_file(e.path()).await;
        }
    }
}

/// Baixa as faixas do resumo para o cache em segundo plano, sem tocar nada.
/// Chamado quando chega um contato que oferece as notícias (o bom dia): no
/// "Ouvir", o cache já está pronto e o áudio começa na hora.
pub fn prefetch(user_id: String) {
    if !disponivel() {
        return;
    }
    tauri::async_runtime::spawn(async move {
        let t0 = std::time::Instant::now();
        match preparar(&[], &user_id).await {
            Ok(f) => log::info!("[noticias] {} faixa(s) no cache em {} ms (antes do Ouvir)", f.len(), t0.elapsed().as_millis()),
            Err(e) => warn!("[noticias] baixar antes falhou: {e}"),
        }
    });
}

/// Lista do servidor → faixas no cache local, na ordem dele.
async fn preparar(categorias: &[String], user_id: &str) -> Result<Vec<Value>, String> {
    let _vez = PREPARO.lock().await;
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|e| format!("cliente HTTP: {e}"))?;
    let mut query: Vec<(&str, String)> = Vec::new();
    if !categorias.is_empty() {
        query.push(("categorias", categorias.join(",")));
    }
    if !user_id.is_empty() {
        query.push(("user_id", user_id.to_string()));
    }
    let url = format!("{}/api/v1/noticias/faixas", crate::commands::neo_core_http_url());
    let resp = crate::with_device_token(client.get(url).query(&query))
        .send()
        .await
        .map_err(|e| format!("não consegui falar com o Neo: {e}"))?;
    let status = resp.status();
    let corpo: Value = resp.json().await.unwrap_or(Value::Null);
    if !status.is_success() {
        // 404 do core traz o motivo ("nenhum resumo guardado…", "expiraram").
        let motivo = corpo
            .get("detail")
            .and_then(Value::as_str)
            .map(str::to_string)
            .unwrap_or_else(|| format!("HTTP {status}"));
        return Err(motivo);
    }

    let dir = cache_dir()?;
    tokio::fs::create_dir_all(&dir)
        .await
        .map_err(|e| format!("cache: {e}"))?;
    limpar_cache(&dir).await;

    use futures_util::stream::{self, StreamExt};
    let lista = corpo.get("faixas").and_then(Value::as_array).cloned().unwrap_or_default();
    // `buffered` mantém a ordem do servidor com até DOWNLOADS_JUNTOS em andamento.
    let faixas: Vec<Value> = stream::iter(lista.into_iter().map(|f| {
        let dir = dir.clone();
        async move { faixa_no_cache(&dir, f).await }
    }))
    .buffered(DOWNLOADS_JUNTOS)
    .filter_map(|f| async move { f })
    .collect()
    .await;
    if faixas.is_empty() {
        return Err("nenhuma faixa pôde ser baixada".to_string());
    }
    Ok(faixas)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn id_que_vira_nome_de_arquivo_nao_escapa_da_pasta() {
        assert!(id_seguro("557c111d-252e-44d1-b420-577e0e54a015"));
        assert!(!id_seguro("../../etc/passwd"));
        assert!(!id_seguro("a/b"));
        assert!(!id_seguro(""));
    }

    #[test]
    fn extensao_vem_do_nome_do_core() {
        assert_eq!(extensao("noticias-ia-01-2026-11-22-13h52.mp3"), "mp3");
        assert_eq!(extensao("noticias-ia-01.WAV"), "wav");
        assert_eq!(extensao("sem-extensao"), "mp3");
        assert_eq!(extensao("x.m/p3"), "mp3");
    }

    #[test]
    fn resultado_traz_o_estado_do_notch() {
        let e = json!({"type": "player_state", "carregado": true, "tocando": true, "faixa": 3,
                       "titulo": "STF julga", "categoria": "politica", "posicao_s": 4.2,
                       "repetindo": true, "a_seguir": [4, 5],
                       "faixas": [{"n": 1, "titulo": "Abertura", "categoria": "abertura", "ouvida": true}]});
        let r = resultado(&e);
        assert_eq!(r["status"], "ok");
        assert_eq!(r["faixa"], 3);
        assert_eq!(r["titulo"], "STF julga");
        assert_eq!(r["faixas"][0]["n"], 1);
        assert_eq!(r["faixas"][0]["ouvida"], true);
        assert_eq!(r["repetindo"], true);
        assert_eq!(r["a_seguir"], json!([4, 5]));
    }

    #[tokio::test]
    async fn acao_desconhecida_e_sem_player() {
        assert_eq!(run(&json!({"acao": "dançar"}), "").await["status"], "erro");
        // Em teste não há notch rodando.
        assert_eq!(run(&json!({"acao": "pausar"}), "").await["status"], "sem_player");
    }
}
