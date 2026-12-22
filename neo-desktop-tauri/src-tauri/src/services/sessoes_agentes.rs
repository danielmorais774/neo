//! `sessoes.*` do canal de controle: as conversas do Daniel com agentes de
//! código neste Mac, pelo provedor (`claude` ou `codex`). Listar e ler a última
//! resposta FINAL de uma, pelo ID, sem shell exploratório
//! (neo-core/docs/progresso-na-retomada-plan.md, F3). Só leitura.
//!
//! O `claude.sessoes` continua como está: é a ficha que o `claude_enviar` usa.

use crate::services::{claude_sessoes, codex_sessoes};
use serde_json::{json, Value};

pub fn execute(action: &str, args: &Value) -> Result<Value, String> {
    let provedor = args.get("provedor").and_then(Value::as_str).unwrap_or("").trim().to_ascii_lowercase();
    match (action, provedor.as_str()) {
        ("sessoes.listar", "claude") => listar_claude(args),
        ("sessoes.listar", "codex") => codex_sessoes::listar(args),
        ("sessoes.resposta", "claude") => claude_sessoes::resposta_final(args),
        ("sessoes.resposta", "codex") => codex_sessoes::resposta_final(args),
        ("sessoes.listar" | "sessoes.resposta", p) => {
            Err(format!("provedor desconhecido: {:?} (use claude ou codex)", p))
        }
        _ => Err(format!("ação desconhecida: {}", action)),
    }
}

/// A ficha do `claude.sessoes` no formato comum às duas listas.
fn listar_claude(args: &Value) -> Result<Value, String> {
    let r = claude_sessoes::listar(args)?;
    Ok(json!({ "provedor": "claude", "sessoes": fichas_no_formato_comum(&r) }))
}

fn fichas_no_formato_comum(r: &Value) -> Vec<Value> {
    r["sessoes"]
        .as_array()
        .map(|todas| {
            todas
                .iter()
                .map(|s| {
                    json!({
                        "sessionId": s["sessionId"],
                        "titulo": s["titulo"],
                        "pasta": s["pasta"],
                        "origem": s["origem"],
                        "estado": s["status"],
                        "ultimo_uso_min": s["ultimo_uso_min"],
                        "ultimo_pedido": s["ultimos_pedidos"].as_array().and_then(|p| p.last()).cloned(),
                        "turno_aberto": s["status"] == "busy",
                        "tarefa_do_neo": s["tarefa_do_neo"],
                        "vazia": s["vazia"],
                    })
                })
                .collect()
        })
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provedor_e_acao_desconhecidos() {
        let e = execute("sessoes.resposta", &json!({"provedor": "gemini"})).unwrap_err();
        assert!(e.contains("claude ou codex"), "{e}");
        assert!(execute("sessoes.listar", &json!({})).is_err());
        assert!(execute("sessoes.apagar", &json!({"provedor": "codex"})).unwrap_err().contains("desconhecida"));
    }

    #[test]
    fn ficha_do_claude_vira_o_formato_comum() {
        let r = json!({"sessoes": [{"sessionId": "s1", "titulo": "T", "pasta": "~/p", "origem": "cli",
            "status": "busy", "ultimo_uso_min": 3, "ultimos_pedidos": ["a", "b"], "tarefa_do_neo": false,
            "vazia": false, "ultima_resposta": "não vai"}]});
        let f = &fichas_no_formato_comum(&r)[0];
        assert_eq!(f["ultimo_pedido"], "b");
        assert_eq!(f["estado"], "busy");
        assert_eq!(f["turno_aberto"], true);
        assert!(f.get("ultima_resposta").is_none());
    }

    /// No Mac de verdade: `cargo test --lib agentes_reais -- --ignored --nocapture`.
    #[test]
    #[ignore]
    fn agentes_reais() {
        for provedor in ["claude", "codex"] {
            let inicio = std::time::Instant::now();
            let r = execute("sessoes.listar", &json!({"provedor": provedor, "recentes_horas": 24, "max": 5})).unwrap();
            println!("{provedor}: {} sessões em {:?}", r["sessoes"].as_array().unwrap().len(), inicio.elapsed());
            for s in r["sessoes"].as_array().unwrap().iter().take(3) {
                let inicio = std::time::Instant::now();
                let f = execute("sessoes.resposta", &json!({"provedor": provedor, "sessionId": s["sessionId"]})).unwrap();
                println!(
                    "  {} {:?} | pedido={:?} | sem_resposta={:?} | chars={} | {:?}",
                    s["sessionId"], s["titulo"].as_str(), f["pedido"].as_str().map(|p| p.chars().take(50).collect::<String>()),
                    f["pedido_sem_resposta"].as_str().map(|p| p.chars().take(40).collect::<String>()),
                    f["resposta_chars"], inicio.elapsed()
                );
            }
        }
    }
}
