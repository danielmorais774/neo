//! Extração pontual de texto no Mac, incluindo PDFs e documentos do Office.

use super::*;
use futures_util::future::join_all;
use std::io::Cursor;
use std::process::Stdio;
use tokio::io::AsyncReadExt;
use tokio::process::Command;

pub(super) const MAX_ARQUIVO: u64 = 32 * 1024 * 1024;
const MAX_PLIST_DECODIFICADO: u64 = MAX_TEXTO_BYTES * 4;
const PRAZO_EXTRACAO: Duration = Duration::from_millis(1250);
const DOCUMENTOS_POR_LOTE: usize = 4;

pub(super) fn suporta(tipo: Tipo) -> bool {
    matches!(tipo, Tipo::Pdf | Tipo::Documento | Tipo::Planilha)
}

async fn saida_limitada(mut cmd: Command, limite: u64, fim: Instant) -> Option<Vec<u8>> {
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    let mut child = cmd.spawn().ok()?;
    let mut leitura = child.stdout.take()?.take(limite + 1);
    tokio::time::timeout(fim.saturating_duration_since(Instant::now()), async {
        let mut bytes = Vec::new();
        leitura.read_to_end(&mut bytes).await.ok()?;
        if bytes.len() as u64 > limite || !child.wait().await.ok()?.success() {
            return None;
        }
        Some(bytes)
    })
    .await
    .ok()?
}

pub(super) async fn extrair(path: &Path, deadline: Instant) -> Option<String> {
    let fim = deadline.min(Instant::now() + PRAZO_EXTRACAO);
    if Instant::now() >= fim || fs::canonicalize(path).ok()?.as_path() != path {
        return None;
    }
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if ext == "pdf" {
        // A versão do Homebrew é nativa no Apple Silicon; o importador do
        // macOS continua disponível quando o Poppler não está instalado.
        let pdftotext = ["/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext"]
            .into_iter()
            .find(|p| Path::new(p).is_file());
        if let Some(pdftotext) = pdftotext {
            let mut cmd = Command::new(pdftotext);
            cmd.args(["-layout", "-enc", "UTF-8"]).arg(path).arg("-");
            if let Some(bytes) = saida_limitada(cmd, MAX_TEXTO_BYTES, fim).await {
                return String::from_utf8(bytes).ok();
            }
        }
    }
    if matches!(ext.as_str(), "doc" | "docx" | "odt" | "rtf") {
        let mut cmd = Command::new("/usr/bin/textutil");
        cmd.args([
            "-convert",
            "txt",
            "-stdout",
            "-encoding",
            "UTF-8",
            "-noload",
            "-nostore",
            "--",
        ])
        .arg(path);
        if let Some(bytes) = saida_limitada(cmd, MAX_TEXTO_BYTES, fim).await {
            return String::from_utf8(bytes).ok();
        }
    }
    if Instant::now() >= fim {
        return None;
    }

    // -t extrai deste arquivo e -o guarda os atributos no temporário.
    // O resultado dessa chamada não é enviado ao índice do Spotlight.
    let temporario = tempfile::tempdir().ok()?;
    let atributos_extraidos = temporario.path().join("metadata.plist");
    let mut cmd = Command::new("/usr/bin/mdimport");
    cmd.args(["-t", "-o"]).arg(&atributos_extraidos).arg(path);
    saida_limitada(cmd, MAX_TEXTO_BYTES, fim).await?;
    if fs::metadata(&atributos_extraidos).ok()?.len() > MAX_TEXTO_BYTES {
        return None;
    }
    // Em algumas versões do macOS a propriedade é gravada como plist OpenStep.
    let mut cmd = Command::new("/usr/bin/plutil");
    cmd.args(["-convert", "xml1", "-o", "-"])
        .arg(atributos_extraidos);
    let bytes = saida_limitada(cmd, MAX_PLIST_DECODIFICADO, fim).await?;
    let valor = plist::Value::from_reader(Cursor::new(bytes)).ok()?;
    let mapa = valor.as_dictionary()?;
    let atributos = mapa
        .get("attributes")
        .and_then(plist::Value::as_dictionary)
        .unwrap_or(mapa);
    atributos
        .get("kMDItemTextContent")?
        .as_string()
        .map(str::to_owned)
}

pub(super) fn procurar(texto: &str, consulta: &str, por_significado: bool) -> Option<String> {
    if por_significado {
        return significado::Assunto::new(consulta).procurar(texto);
    }
    let normalizada = dobrar(consulta);
    let casa = |linha: &str| dobrar(linha).contains(&normalizada);
    let montar_trecho = |linha: &str| {
        let inicial = normalizada.split_whitespace().next().unwrap_or("");
        let palavra = linha
            .split_whitespace()
            .find(|p| dobrar(p).starts_with(inicial));
        trecho(linha, palavra.unwrap_or(consulta))
    };
    if let Some(linha) = texto.lines().find(|linha| casa(linha)) {
        return Some(montar_trecho(linha));
    }
    // Importadores podem quebrar uma expressão entre duas linhas.
    texto.lines().zip(texto.lines().skip(1)).find_map(|(a, b)| {
        let linhas = format!("{} {}", a.trim_end(), b.trim_start());
        casa(&linhas).then(|| montar_trecho(&linhas))
    })
}

pub(super) struct Lote<'a> {
    busca: &'a Busca,
    deadline: Instant,
    itens: Vec<Item>,
}

impl<'a> Lote<'a> {
    pub(super) fn new(busca: &'a Busca, deadline: Instant) -> Self {
        Self {
            busca,
            deadline,
            itens: Vec::new(),
        }
    }

    pub(super) fn adicionar(&mut self, item: Item, achados: &mut Achados) {
        if item.tamanho > MAX_ARQUIVO {
            achados.cortes.insert("teto_tamanho_de_arquivo");
            return;
        }
        self.itens.push(item);
    }

    pub(super) fn concluir(&mut self, achados: &mut Achados) {
        // O walker verifica texto simples antes de pagar o custo dos extratores.
        // Use a ordem de recência nos documentos que ainda cabem no prazo.
        self.itens.sort_by_key(|item| item.modificado);
        while !self.itens.is_empty() && Instant::now() < self.deadline && !self.busca.cancelada() {
            let inicio = self.itens.len().saturating_sub(DOCUMENTOS_POR_LOTE);
            self.extrair_lote(inicio, achados);
        }
        if !self.itens.is_empty() && !self.busca.cancelada() {
            achados.cortes.insert("tempo");
        }
    }

    fn extrair_lote(&mut self, inicio: usize, achados: &mut Achados) {
        let deadline = self.deadline;
        let busca = self.busca;
        achados.candidatos += self.itens.len() - inicio;
        let lote = self.itens.drain(inicio..).map(|mut item| async move {
            let texto = extrair(&item.caminho, deadline).await;
            if let Some(texto) = texto.as_deref() {
                if let Some(pistas) = &busca.pistas {
                    if !busca.conteudo_exato || busca.conteudo.as_deref().is_none_or(|termo| texto.contains(termo)) {
                        pistas.aplicar(&mut item, texto, "varredura_local");
                    }
                } else if let Some(consulta) = busca.conteudo.as_deref() {
                    item.trecho = if busca.conteudo_exato {
                        trecho_exato(texto, consulta)
                    } else {
                        procurar(texto, consulta, busca.por_significado)
                    };
                    item.origem = item.trecho.as_ref().map(|_| "varredura_local");
                }
            }
            (item, texto.is_some())
        });
        // O walker roda em spawn_blocking. As extrações compartilham o prazo
        // da busca e o timeout cancela o processo de cada arquivo.
        let resultados = tokio::runtime::Handle::current().block_on(async {
            if let Some(mut cancel) = busca.cancelamento.clone() {
                tokio::select! {
                    biased;
                    _ = cancel.wait_for(|stop| *stop) => Vec::new(),
                    itens = join_all(lote) => itens,
                }
            } else {
                join_all(lote).await
            }
        });
        for (item, extraido) in resultados {
            achados.verificados += usize::from(extraido);
            if item.trecho.is_some() {
                if busca.recursivo || !achados.vistos.contains(&item.caminho) {
                    achados.adicionar(item);
                } else if let Some(anterior) = achados.itens.iter_mut()
                    .find(|anterior| anterior.caminho == item.caminho) {
                    *anterior = item;
                }
            } else if !extraido {
                achados.cortes.insert("documentos_sem_texto_extraivel");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn varredura_le_documento_fora_do_indice_e_aplica_nome_e_tipo() {
        let pasta = tempfile::tempdir().unwrap();
        fs::write(
            pasta.path().join("Comprovante Agosto.rtf"),
            r"{\rtf1\ansi comprovante jade de viagem}",
        )
        .unwrap();
        fs::write(
            pasta.path().join("Comprovante Agosto.txt"),
            "comprovante jade de viagem",
        )
        .unwrap();
        let resposta = run(json!({
            "pasta": pasta.path(), "tipo": "documento", "sem_indice": true,
            "nome": "comprovante agosto rtf", "conteudo": "jade de viagem",
        }))
        .await
        .unwrap();
        assert_eq!(resposta["motor"], "varredura_local", "{resposta}");
        assert_eq!(resposta["total"], 1, "{resposta}");
        assert_eq!(
            resposta["resultados"][0]["trecho"],
            "comprovante jade de viagem"
        );
    }

    #[test]
    fn pesquisa_texto_extraido_com_acento_e_quebra_de_linha() {
        assert_eq!(
            procurar(
                "Outros assuntos\nPró-labore\nmensal para o sócio",
                "pro-labore mensal",
                false
            ),
            Some("Pró-labore mensal para o sócio".into()),
        );
        assert_eq!(
            procurar("pró-labore anual", "pro-labore mensal", false),
            None
        );
    }
}
