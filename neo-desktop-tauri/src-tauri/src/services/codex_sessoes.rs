//! As conversas do Daniel com o Codex neste Mac: listar e ler a última resposta
//! FINAL de uma, pelo ID (neo-core/docs/progresso-na-retomada-plan.md, F3).
//!
//! Só lê o que o próprio Codex grava:
//! - `~/.codex/sessions/AAAA/MM/DD/rollout-<horário>-<id>.jsonl`: uma conversa
//!   por arquivo, na pasta do dia em que ela NASCEU (uma conversa de ontem que
//!   mexeu hoje continua na pasta de ontem);
//! - `~/.codex/session_index.jsonl`: o nome de cada conversa, uma linha por
//!   renomeação (vale a última).
//!
//! Os `.sqlite` do Codex ficam de fora: são projeções internas, e o `state_5`
//! nem abre em modo só leitura com o app aberto.
//!
//! Formato medido na 0.171–0.173 (VSCode e app do Codex), sem documentação:
//! - a 1ª linha é `session_meta`. `payload.source` é texto (`"vscode"`) numa
//!   conversa do Daniel e objeto (`{"subagent": …}`) num subagente, como os
//!   "Guardian review" que nascem junto com cada conversa;
//! - o que o Daniel escreveu é `event_msg` / `user_message` (as instruções do
//!   AGENTS.md entram como `response_item` de papel `user`, e ficam de fora);
//! - cada fala do assistente é `response_item` / `message` com `phase`:
//!   `commentary` é o progresso ("Vou ler…"), `final_answer` é a resposta;
//! - `task_started` abre o turno; `task_complete` (com `last_agent_message`) e
//!   `turn_aborted` fecham. Sem `phase` (versão antiga), a resposta final é o
//!   `last_agent_message`.

use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const TIPO_ATE: usize = 4096;
const CAUDA_INICIAL: u64 = 512 * 1024;
/// Na lista, o último pedido costuma estar no fim: a janela cresce só até aqui.
const CAUDA_DA_LISTA_MAX: u64 = 8 * 1024 * 1024;
/// A 1ª linha (`session_meta`) leva as instruções de base: até ~29 KB medidos.
const CABECALHO_MAX: u64 = 1024 * 1024;

pub struct Raiz {
    pub home: PathBuf,
    pub sessoes: PathBuf,
    pub indice: PathBuf,
}

impl Raiz {
    pub fn do_usuario() -> Option<Self> {
        Some(Raiz::em(&dirs::home_dir()?))
    }

    pub fn em(home: &Path) -> Self {
        let codex = home.join(".codex");
        Raiz { home: home.to_path_buf(), sessoes: codex.join("sessions"), indice: codex.join("session_index.jsonl") }
    }
}

fn ms_de(t: SystemTime) -> i64 {
    t.duration_since(UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0)
}

fn ms_do_horario(d: &Value) -> Option<i64> {
    let horario = d.get("timestamp").and_then(Value::as_str)?;
    chrono::DateTime::parse_from_rfc3339(horario).ok().map(|t| t.timestamp_millis())
}

fn mexida_ms(caminho: &Path) -> i64 {
    caminho.metadata().ok().and_then(|m| m.modified().ok()).map(ms_de).unwrap_or(0)
}

fn id_valido(id: &str) -> bool {
    (8..=64).contains(&id.len()) && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-')
}

// ── onde estão as conversas ──────────────────────────────────────────────

/// O ID está no fim do nome: `rollout-2026-12-07T17-54-18-<uuid>.jsonl`.
fn id_do_arquivo(caminho: &Path) -> Option<String> {
    let nome = caminho.file_name()?.to_str()?;
    let miolo = nome.strip_prefix("rollout-")?.strip_suffix(".jsonl")?;
    let id = miolo.get(miolo.len().checked_sub(36)?..)?;
    id_valido(id).then(|| id.to_string())
}

/// Todos os `rollout-*.jsonl` debaixo de `sessions/` (ano/mês/dia), com o
/// horário em que mexeram.
fn rollouts(raiz: &Raiz) -> Vec<(i64, String, PathBuf)> {
    let mut achados = Vec::new();
    let mut pastas = vec![(raiz.sessoes.clone(), 0)];
    while let Some((pasta, nivel)) = pastas.pop() {
        for entrada in fs::read_dir(&pasta).into_iter().flatten().flatten() {
            let caminho = entrada.path();
            let Ok(tipo) = entrada.file_type() else { continue };
            if tipo.is_dir() && nivel < 4 {
                pastas.push((caminho, nivel + 1));
            } else if tipo.is_file() {
                if let Some(id) = id_do_arquivo(&caminho) {
                    achados.push((mexida_ms(&caminho), id, caminho));
                }
            }
        }
    }
    achados
}

fn arquivo_da_conversa(raiz: &Raiz, id: &str) -> Option<PathBuf> {
    rollouts(raiz).into_iter().find(|(_, i, _)| i == id).map(|(.., c)| c)
}

/// O nome de cada conversa (a última renomeação vale).
fn nomes(raiz: &Raiz) -> HashMap<String, String> {
    let Ok(texto) = fs::read_to_string(&raiz.indice) else { return HashMap::new() };
    let mut nomes = HashMap::new();
    for linha in texto.lines() {
        let Ok(d) = serde_json::from_str::<Value>(linha) else { continue };
        let id = d.get("id").and_then(Value::as_str);
        let nome = d.get("thread_name").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
        if let (Some(id), Some(nome)) = (id, nome) {
            nomes.insert(id.to_string(), nome.to_string());
        }
    }
    nomes
}

/// A `session_meta` da 1ª linha.
#[derive(Debug, Default)]
struct Cabecalho {
    cwd: Option<String>,
    origem: Option<String>,
    do_daniel: bool,
}

fn cabecalho(arquivo: &Path) -> Option<Cabecalho> {
    let mut linha = Vec::new();
    BufReader::new(File::open(arquivo).ok()?).take(CABECALHO_MAX).read_until(b'\n', &mut linha).ok()?;
    let d: Value = serde_json::from_slice(&linha).ok()?;
    if d.get("type").and_then(Value::as_str) != Some("session_meta") {
        return None;
    }
    let p = d.get("payload")?;
    Some(Cabecalho {
        cwd: p.get("cwd").and_then(Value::as_str).map(String::from),
        origem: p.get("originator").and_then(Value::as_str).map(String::from),
        // Texto = aberta por ele (vscode, cli, exec…); objeto = subagente.
        do_daniel: p.get("source").is_some_and(Value::is_string),
    })
}

// ── a leitura do fim ─────────────────────────────────────────────────────

/// O que o fim da conversa diz.
#[derive(Debug, Default, PartialEq)]
pub struct Fim {
    pub resposta: Option<String>,
    pub horario_ms: Option<i64>,
    /// O último pedido do Daniel antes da resposta final.
    pub pedido: Option<String>,
    /// Pedido dele DEPOIS da última resposta final: ainda sem resposta.
    pub pedido_sem_resposta: Option<String>,
    pub ultimo_pedido: Option<String>,
    /// Um `task_started` sem `task_complete`/`turn_aborted` depois.
    pub turno_aberto: bool,
}

#[derive(Default)]
struct Leitura {
    fim: Fim,
    ultimo_pedido: Option<String>,
    /// Alguma fala do assistente trouxe `phase`? Sem isso (versão antiga), vale
    /// o `last_agent_message` do fim do turno.
    viu_fase: bool,
    por_fase: Option<(String, Option<i64>, Option<String>)>,
    por_fim_de_turno: Option<(String, Option<i64>, Option<String>)>,
}

fn texto_da_fala(p: &Value) -> Option<String> {
    let partes: Vec<&str> = p
        .get("content")?
        .as_array()?
        .iter()
        .filter(|b| matches!(b.get("type").and_then(Value::as_str), Some("output_text" | "text")))
        .filter_map(|b| b.get("text").and_then(Value::as_str))
        .map(str::trim)
        .filter(|t| !t.is_empty())
        .collect();
    (!partes.is_empty()).then(|| partes.join("\n\n"))
}

impl Leitura {
    fn absorver(&mut self, linha: &[u8]) {
        // Saída de ferramenta e raciocínio são a maior parte do arquivo: só o
        // começo da linha decide se ela vale o parse.
        let comeco = String::from_utf8_lossy(&linha[..linha.len().min(TIPO_ATE)]);
        // O tipo do `payload` é a 1ª chave dele (`"type":"message"`); o `role` vem
        // antes do conteúdo (até a posição ~1.300), e a `phase`, depois.
        let interessa = (comeco.contains("\"type\":\"response_item\"") && comeco.contains("\"type\":\"message\""))
            || (comeco.contains("\"type\":\"event_msg\"")
                && ["user_message", "task_started", "task_complete", "turn_aborted"]
                    .iter()
                    .any(|t| comeco.contains(&format!("\"type\":\"{}\"", t))));
        if !interessa {
            return;
        }
        let Ok(d) = serde_json::from_slice::<Value>(linha) else { return };
        let Some(p) = d.get("payload") else { return };
        let horario = ms_do_horario(&d);
        match (d.get("type").and_then(Value::as_str), p.get("type").and_then(Value::as_str)) {
            (Some("event_msg"), Some("user_message")) => {
                let texto = p.get("message").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
                if let Some(t) = texto {
                    self.ultimo_pedido = Some(t.to_string());
                    self.fim.ultimo_pedido = Some(t.to_string());
                    self.fim.pedido_sem_resposta = Some(t.to_string());
                }
            }
            (Some("event_msg"), Some("task_started")) => self.fim.turno_aberto = true,
            (Some("event_msg"), Some("turn_aborted")) => self.fim.turno_aberto = false,
            (Some("event_msg"), Some("task_complete")) => {
                self.fim.turno_aberto = false;
                let texto = p.get("last_agent_message").and_then(Value::as_str).map(str::trim);
                if let Some(t) = texto.filter(|t| !t.is_empty()) {
                    self.por_fim_de_turno = Some((t.to_string(), horario, self.ultimo_pedido.clone()));
                    if !self.viu_fase {
                        self.fim.pedido_sem_resposta = None;
                    }
                }
            }
            (Some("response_item"), Some("message")) if p.get("role").and_then(Value::as_str) == Some("assistant") => {
                let Some(fase) = p.get("phase").and_then(Value::as_str) else { return };
                self.viu_fase = true;
                if fase != "final_answer" {
                    return;
                }
                if let Some(t) = texto_da_fala(p) {
                    self.por_fase = Some((t, horario, self.ultimo_pedido.clone()));
                    self.fim.pedido_sem_resposta = None;
                }
            }
            _ => {}
        }
    }

    fn concluir(mut self) -> Fim {
        let escolhida = if self.viu_fase { self.por_fase } else { self.por_fim_de_turno };
        if let Some((resposta, horario, pedido)) = escolhida {
            self.fim.resposta = Some(resposta);
            self.fim.horario_ms = horario;
            self.fim.pedido = pedido;
        }
        self.fim
    }
}

/// Cada linha inteira de `[inicio, tamanho)`: a 1ª, cortada, fica de fora.
fn ler_trecho(arquivo: &Path, inicio: u64, tamanho: u64) -> Fim {
    let mut leitura = Leitura::default();
    let Ok(mut f) = File::open(arquivo) else { return leitura.concluir() };
    if f.seek(SeekFrom::Start(inicio)).is_err() {
        return leitura.concluir();
    }
    let mut bytes = Vec::new();
    if f.take(tamanho - inicio).read_to_end(&mut bytes).is_err() {
        return leitura.concluir();
    }
    let mut linhas: Vec<&[u8]> = bytes.split(|b| *b == b'\n').collect();
    if inicio > 0 && !linhas.is_empty() {
        linhas.remove(0);
    }
    for linha in linhas.into_iter().filter(|l| !l.is_empty()) {
        leitura.absorver(linha);
    }
    leitura.concluir()
}

/// A janela do fim cresce ×4 até `pronto` ou até o começo do arquivo (ou `teto`).
fn ler_fim(arquivo: &Path, cauda_inicial: u64, teto: u64, pronto: impl Fn(&Fim) -> bool) -> Fim {
    let tamanho = arquivo.metadata().map(|m| m.len()).unwrap_or(0);
    let mut janela = cauda_inicial;
    loop {
        let inicio = tamanho.saturating_sub(janela);
        let fim = ler_trecho(arquivo, inicio, tamanho);
        if pronto(&fim) || inicio == 0 || janela >= teto {
            return fim;
        }
        janela *= 4;
    }
}

/// A resposta final e o pedido dela, nem que seja preciso ler o arquivo todo.
pub fn final_da_conversa(arquivo: &Path) -> Fim {
    ler_fim(arquivo, CAUDA_INICIAL, u64::MAX, |f| f.resposta.is_some() && f.pedido.is_some())
}

// ── as ações ─────────────────────────────────────────────────────────────

fn corta(texto: &str, max: usize) -> String {
    let limpo = texto.split_whitespace().collect::<Vec<_>>().join(" ");
    if limpo.chars().count() <= max {
        return limpo;
    }
    let mut curto: String = limpo.chars().take(max.saturating_sub(1)).collect();
    curto.push('…');
    curto
}

/// Corta sem desmanchar as linhas: a resposta é markdown.
fn corta_mantendo(texto: &str, max: usize) -> String {
    if texto.chars().count() <= max {
        return texto.to_string();
    }
    let mut curto: String = texto.chars().take(max.saturating_sub(1)).collect();
    curto.push('…');
    curto
}

fn n(args: &Value, chave: &str, padrao: u64) -> usize {
    args.get(chave).and_then(Value::as_u64).unwrap_or(padrao) as usize
}

/// `sessoes.listar` do Codex: as conversas do Daniel (sem subagentes) que
/// mexeram nas últimas `recentes_horas`, da mais recente para a mais antiga.
pub fn listar(args: &Value) -> Result<Value, String> {
    let raiz = Raiz::do_usuario().ok_or("sem home")?;
    Ok(listar_em(&raiz, args, ms_de(SystemTime::now())))
}

fn listar_em(raiz: &Raiz, args: &Value, agora: i64) -> Value {
    let horas = args.get("recentes_horas").and_then(Value::as_f64).unwrap_or(72.0);
    let max = n(args, "max", 15);
    let pedido_max = n(args, "pedido_max", 160);
    let limite = agora - (horas * 3_600_000.0) as i64;
    let mut candidatas: Vec<(i64, String, PathBuf)> =
        rollouts(raiz).into_iter().filter(|(mexida, ..)| *mexida >= limite).collect();
    candidatas.sort_by_key(|(mexida, ..)| std::cmp::Reverse(*mexida));
    let nomes = nomes(raiz);
    let mut sessoes = Vec::new();
    for (mexida, id, caminho) in candidatas {
        if sessoes.len() >= max {
            break;
        }
        let Some(cab) = cabecalho(&caminho) else { continue };
        if !cab.do_daniel {
            continue;
        }
        let fim = ler_fim(&caminho, CAUDA_INICIAL, CAUDA_DA_LISTA_MAX, |f| f.ultimo_pedido.is_some());
        sessoes.push(json!({
            "sessionId": id,
            "titulo": nomes.get(&id),
            "pasta": cab.cwd.as_deref().map(|p| super::claude_sessoes::abreviar(p, &raiz.home)),
            "origem": cab.origem,
            "ultimo_uso_min": ((agora - mexida) / 60_000).max(0),
            "ultimo_pedido": fim.ultimo_pedido.as_deref().map(|p| corta(p, pedido_max)),
            "turno_aberto": fim.turno_aberto,
        }));
    }
    json!({ "provedor": "codex", "sessoes": sessoes })
}

/// `sessoes.resposta` do Codex: a última resposta final da conversa `sessionId`.
pub fn resposta_final(args: &Value) -> Result<Value, String> {
    let raiz = Raiz::do_usuario().ok_or("sem home")?;
    resposta_final_em(&raiz, args, ms_de(SystemTime::now()))
}

fn resposta_final_em(raiz: &Raiz, args: &Value, agora: i64) -> Result<Value, String> {
    let id = args.get("sessionId").and_then(Value::as_str).unwrap_or("").trim().to_ascii_lowercase();
    if !id_valido(&id) {
        return Err(format!("sessão inválida: {:?}", id));
    }
    let max = n(args, "resposta_max", 12_000);
    let pedido_max = n(args, "pedido_max", 300);
    let arquivo = arquivo_da_conversa(raiz, &id).ok_or("essa conversa do Codex não está neste Mac")?;
    let cab = cabecalho(&arquivo).unwrap_or_default();
    let fim = final_da_conversa(&arquivo);
    Ok(json!({
        "provedor": "codex",
        "sessionId": id,
        "titulo": nomes(raiz).remove(&id),
        "pasta": cab.cwd.as_deref().map(|p| super::claude_sessoes::abreviar(p, &raiz.home)),
        "origem": cab.origem,
        "subagente": !cab.do_daniel,
        "turno_aberto": fim.turno_aberto,
        "ultimo_registro_min": ((agora - mexida_ms(&arquivo)) / 60_000).max(0),
        "resposta": fim.resposta.as_deref().map(|r| corta_mantendo(r, max)),
        "resposta_chars": fim.resposta.as_deref().map(|r| r.chars().count()),
        "respondida_em_ms": fim.horario_ms,
        "pedido": fim.pedido.as_deref().map(|p| corta(p, pedido_max)),
        "pedido_sem_resposta": fim.pedido_sem_resposta.as_deref().map(|p| corta(p, pedido_max)),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    const ID_A: &str = "01a25249-31ac-7640-90fb-5a6286c81d77";
    const ID_B: &str = "01a2523e-5a97-7f03-a6ac-490f14d170ef";
    const ID_SUB: &str = "01a25249-3417-76e2-8f48-a1135ced622e";

    fn pasta_de_teste(nome: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("neo-teste-codex-{}-{}", nome, std::process::id()));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }

    // Na ordem de chaves do Codex: `timestamp`, `type`, `payload` (com o tipo dele primeiro).
    fn meta(id: &str, source: Value) -> String {
        format!(
            "{{\"timestamp\":\"2026-12-07T20:54:00.000Z\",\"type\":\"session_meta\",\"payload\":{{\"id\":\"{id}\",\
             \"cwd\":\"/Users/d/proj\",\"originator\":\"codex_vscode\",\"source\":{source},\
             \"base_instructions\":{{\"text\":\"{}\"}}}}}}\n",
            "x".repeat(20_000)
        )
    }

    /// O tipo do payload vai primeiro, como o Codex grava.
    fn evento(horario: &str, mut corpo: Value) -> String {
        let tipo = corpo.as_object_mut().unwrap().remove("type").unwrap();
        let resto = corpo.to_string();
        let resto = &resto[1..resto.len() - 1];
        let sep = if resto.is_empty() { "" } else { "," };
        format!("{{\"timestamp\":\"{horario}\",\"type\":\"event_msg\",\"payload\":{{\"type\":{tipo}{sep}{resto}}}}}\n")
    }

    fn pedido(horario: &str, texto: &str) -> String {
        evento(horario, json!({"type": "user_message", "message": texto, "images": []}))
    }

    /// Na ordem do Codex (o `json!` ordenaria as chaves e poria o `role` depois
    /// do conteúdo): `type`, `status`, `id`, `role`, `content`, `phase`.
    fn fala(horario: &str, fase: Option<&str>, texto: &str) -> String {
        let conteudo = json!([{"type": "output_text", "text": texto}]);
        let fase = fase.map(|f| format!(",\"phase\":\"{f}\"")).unwrap_or_default();
        format!(
            "{{\"timestamp\":\"{horario}\",\"type\":\"response_item\",\"payload\":{{\"type\":\"message\",\
             \"status\":\"completed\",\"id\":\"msg_1\",\"role\":\"assistant\",\"content\":{conteudo}{fase}}}}}\n"
        )
    }

    fn saida_de_ferramenta(tamanho: usize) -> String {
        format!(
            "{{\"timestamp\":\"2026-12-07T20:55:00.000Z\",\"type\":\"response_item\",\"payload\":\
             {{\"type\":\"function_call_output\",\"call_id\":\"c\",\"output\":\"{}\"}}}}\n",
            "y".repeat(tamanho)
        )
    }

    fn turno(n: u32, pedido_txt: &str, final_txt: &str) -> String {
        let h = |s: u32| format!("2026-12-07T2{n}:00:{s:02}.000Z");
        [
            evento(&h(0), json!({"type": "task_started", "turn_id": format!("t{n}")})),
            // As instruções do AGENTS.md: papel `user`, mas não é pedido dele.
            format!("{{\"timestamp\":\"{}\",\"type\":\"response_item\",\"payload\":{}}}\n", h(1),
                json!({"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md"}]})),
            pedido(&h(1), pedido_txt),
            fala(&h(2), Some("commentary"), "Vou ler o código."),
            saida_de_ferramenta(2_000),
            fala(&h(3), Some("commentary"), "Achei o ponto; agora o teste."),
            fala(&h(4), Some("final_answer"), final_txt),
            evento(&h(5), json!({"type": "task_complete", "turn_id": format!("t{n}"), "last_agent_message": final_txt})),
        ]
        .concat()
    }

    fn montar(home: &Path, dia: &str, id: &str, conteudo: &str) -> PathBuf {
        let pasta = home.join(".codex/sessions").join(dia);
        fs::create_dir_all(&pasta).unwrap();
        let arquivo = pasta.join(format!("rollout-2026-12-07T17-54-18-{id}.jsonl"));
        fs::write(&arquivo, conteudo).unwrap();
        arquivo
    }

    #[test]
    fn resposta_final_nao_e_comentario_de_progresso() {
        let home = pasta_de_teste("final");
        let longa = format!("**Resumo.**\n\n- item 1\n- item 2\n\n{}", "linha longa ".repeat(800));
        let conteudo = [meta(ID_A, json!("vscode")), turno(0, "o que houve?", "Resposta velha."), turno(1, "e agora?", &longa)].concat();
        let arquivo = montar(&home, "2026/12/07", ID_A, &conteudo);
        let f = final_da_conversa(&arquivo);
        assert_eq!(f.resposta.as_deref(), Some(longa.trim()), "inteira, com as linhas");
        assert_eq!(f.pedido.as_deref(), Some("e agora?"));
        assert_eq!(f.pedido_sem_resposta, None);
        assert!(!f.turno_aberto);
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn turno_em_andamento_fica_sem_resposta_e_devolve_a_anterior() {
        let home = pasta_de_teste("aberto");
        let conteudo = [
            meta(ID_A, json!("vscode")),
            turno(0, "primeiro", "Feito o primeiro."),
            evento("2026-12-07T22:00:00.000Z", json!({"type": "task_started"})),
            pedido("2026-12-07T22:00:01.000Z", "segundo"),
            fala("2026-12-07T22:00:02.000Z", Some("commentary"), "Vou começar."),
        ]
        .concat();
        let arquivo = montar(&home, "2026/12/07", ID_A, &conteudo);
        let f = final_da_conversa(&arquivo);
        assert_eq!(f.resposta.as_deref(), Some("Feito o primeiro."));
        assert_eq!(f.pedido.as_deref(), Some("primeiro"));
        assert_eq!(f.pedido_sem_resposta.as_deref(), Some("segundo"));
        assert!(f.turno_aberto);

        // Interrompido: fecha o turno, e o pedido continua sem resposta.
        let interrompida = format!("{conteudo}{}", evento("2026-12-07T22:00:03.000Z", json!({"type": "turn_aborted", "reason": "interrupted"})));
        fs::write(&arquivo, interrompida).unwrap();
        let f = final_da_conversa(&arquivo);
        assert!(!f.turno_aberto);
        assert_eq!(f.pedido_sem_resposta.as_deref(), Some("segundo"));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn conversa_sem_resposta_final_nenhuma() {
        let home = pasta_de_teste("sem");
        let conteudo = [
            meta(ID_A, json!("vscode")),
            evento("2026-12-07T22:00:00.000Z", json!({"type": "task_started"})),
            pedido("2026-12-07T22:00:01.000Z", "só comecei"),
            fala("2026-12-07T22:00:02.000Z", Some("commentary"), "Vou começar."),
        ]
        .concat();
        let arquivo = montar(&home, "2026/12/07", ID_A, &conteudo);
        let f = final_da_conversa(&arquivo);
        assert_eq!((f.resposta, f.pedido), (None, None));
        assert_eq!(f.pedido_sem_resposta.as_deref(), Some("só comecei"));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn versao_sem_phase_usa_o_fim_do_turno() {
        let home = pasta_de_teste("antiga");
        let conteudo = [
            meta(ID_A, json!("cli")),
            pedido("2026-12-07T22:00:01.000Z", "faz"),
            fala("2026-12-07T22:00:02.000Z", None, "Vou fazer."),
            fala("2026-12-07T22:00:04.000Z", None, "Fiz."),
            evento("2026-12-07T22:00:05.000Z", json!({"type": "task_complete", "last_agent_message": "Fiz."})),
        ]
        .concat();
        let arquivo = montar(&home, "2026/12/07", ID_A, &conteudo);
        let f = final_da_conversa(&arquivo);
        assert_eq!(f.resposta.as_deref(), Some("Fiz."));
        assert_eq!(f.pedido.as_deref(), Some("faz"));
        let _ = fs::remove_dir_all(&home);
    }

    /// Entre o pedido e a resposta, megabytes de ferramenta: a janela cresce
    /// até achar o pedido, sem parsear as saídas.
    #[test]
    fn pedido_longe_da_resposta() {
        let home = pasta_de_teste("longe");
        let mut conteudo = vec![meta(ID_A, json!("vscode")), pedido("2026-12-07T22:00:01.000Z", "roda tudo")];
        for _ in 0..40 {
            conteudo.push(saida_de_ferramenta(50_000));
        }
        conteudo.push(fala("2026-12-07T22:30:00.000Z", Some("final_answer"), "Rodou."));
        let arquivo = montar(&home, "2026/12/07", ID_A, &conteudo.concat());
        let f = ler_fim(&arquivo, 4_096, u64::MAX, |f| f.resposta.is_some() && f.pedido.is_some());
        assert_eq!((f.resposta.as_deref(), f.pedido.as_deref()), (Some("Rodou."), Some("roda tudo")));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn lista_so_as_do_daniel_com_nome_e_id_mesmo_com_titulo_igual() {
        let home = pasta_de_teste("lista");
        let raiz = Raiz::em(&home);
        // A conversa de ontem que mexeu hoje continua na pasta de ontem.
        montar(&home, "2026/12/06", ID_A, &[meta(ID_A, json!("vscode")), turno(0, "pedido A", "fim A")].concat());
        montar(&home, "2026/12/07", ID_B, &[meta(ID_B, json!("vscode")), turno(1, "pedido B", "fim B")].concat());
        montar(&home, "2026/12/07", ID_SUB, &[meta(ID_SUB, json!({"subagent": {"other": "guardian"}})), turno(2, "revisa", "ok")].concat());
        fs::write(home.join(".codex/sessions/2026/12/07/lixo.txt"), "x").unwrap();
        fs::write(
            &raiz.indice,
            [
                json!({"id": ID_A, "thread_name": "Nome velho"}).to_string(),
                json!({"id": ID_A, "thread_name": "Revisar sessão"}).to_string(),
                json!({"id": ID_B, "thread_name": "Revisar sessão"}).to_string(),
                json!({"id": ID_SUB, "thread_name": "Guardian review"}).to_string(),
            ]
            .join("\n"),
        )
        .unwrap();
        let agora = ms_de(SystemTime::now());
        let r = listar_em(&raiz, &json!({}), agora);
        let sessoes = r["sessoes"].as_array().unwrap();
        let ids: Vec<&str> = sessoes.iter().map(|s| s["sessionId"].as_str().unwrap()).collect();
        assert_eq!(ids.len(), 2, "o subagente fica de fora: {r}");
        assert!(ids.contains(&ID_A) && ids.contains(&ID_B));
        for s in sessoes {
            assert_eq!(s["titulo"], "Revisar sessão", "a última renomeação vale");
            assert_eq!(s["pasta"], "/Users/d/proj");
        }
        let a = sessoes.iter().find(|s| s["sessionId"] == ID_A).unwrap();
        assert_eq!(a["ultimo_pedido"], "pedido A");
        assert_eq!(a["turno_aberto"], false);

        // Pelo ID: a certa, mesmo com o título repetido.
        let r = resposta_final_em(&raiz, &json!({"sessionId": ID_B}), agora).unwrap();
        assert_eq!((r["resposta"].as_str(), r["pedido"].as_str()), (Some("fim B"), Some("pedido B")));
        assert_eq!(r["subagente"], false);
        let r = resposta_final_em(&raiz, &json!({"sessionId": ID_A, "resposta_max": 3}), agora).unwrap();
        assert_eq!(r["resposta"], "fi…");
        assert_eq!(r["resposta_chars"], 5);

        // Janela de horas: nada mexeu nas últimas 2 h daqui a dois dias.
        let r = listar_em(&raiz, &json!({"recentes_horas": 2}), agora + 48 * 3_600_000);
        assert_eq!(r["sessoes"].as_array().unwrap().len(), 0);
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn id_invalido_ou_ausente() {
        let home = pasta_de_teste("id");
        let raiz = Raiz::em(&home);
        let agora = ms_de(SystemTime::now());
        assert!(resposta_final_em(&raiz, &json!({"sessionId": "../../etc/passwd"}), agora).is_err());
        assert!(resposta_final_em(&raiz, &json!({}), agora).is_err());
        let e = resposta_final_em(&raiz, &json!({"sessionId": ID_A}), agora).unwrap_err();
        assert!(e.contains("não está neste Mac"), "{e}");
        assert_eq!(id_do_arquivo(Path::new("rollout-2026-12-07T17-54-18-01a25249-31ac-7640-90fb-5a6286c81d77.jsonl")).as_deref(), Some(ID_A));
        assert_eq!(id_do_arquivo(Path::new("rollout-x.jsonl")), None);
        let _ = fs::remove_dir_all(&home);
    }

    /// No Mac de verdade. `cargo test --lib codex_reais -- --ignored --nocapture`.
    #[test]
    #[ignore]
    fn codex_reais() {
        let inicio = std::time::Instant::now();
        let r = listar(&json!({ "recentes_horas": 48 })).unwrap();
        println!("{}", serde_json::to_string_pretty(&r).unwrap());
        println!("lista em {:?}", inicio.elapsed());
        if let Some(id) = r["sessoes"][0]["sessionId"].as_str() {
            let inicio = std::time::Instant::now();
            let f = resposta_final(&json!({ "sessionId": id })).unwrap();
            println!("{}", serde_json::to_string_pretty(&f).unwrap());
            println!("resposta em {:?}", inicio.elapsed());
        }
    }
}
